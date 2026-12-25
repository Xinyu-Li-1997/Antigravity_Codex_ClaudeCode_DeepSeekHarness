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
        self.assertEqual(state["concept_count"], 141)
        self.assertEqual(state["active_count"], 141)
        self.assertNotIn("rejected_count", state)
        self.assertEqual(state["max_topo_depth"], 7)
        self.assertEqual(len(state["mutex_hypotheses"]), 6)
        self.assertEqual(len(state["epistemic_gaps"]), 4)
        self.assertEqual(len(state["proven_non_entailments"]), 6)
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
        self.assertIn(by_name["异类量词次序单向蕴涵定理"]["cid"], by_name["索引族一致逆稳定收敛界定理"]["conditions"])
        self.assertIn(by_name["检验子空间残差正交"]["cid"], by_name["常数检验模态局部守恒定理"]["conditions"])
        self.assertIn(by_name["检验子空间残差正交"]["cid"], by_name["分片边界跳跃配对恒等式"]["conditions"])
        self.assertIn(by_name["检验子空间残差正交"]["cid"], by_name["逼近子空间最佳误差下界定理"]["conditions"])
        self.assertIn(by_name["算子复合交换子余项"]["cid"], by_name["步后算子分裂不动点偏移定理"]["conditions"])

        # 纯逻辑根零具体算术载体，词表不收录 Core.Int，且全部 12 个非离散载体上游扇区零反向依赖离散载体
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

        # 近似解误差上界定理完全属于纯数学结论，零物理假设依赖
        err_cid = by_name["近似解误差上界定理"]["cid"]
        self.assertEqual(closure[err_cid]["inherited_hypotheses"], [])
        self.assertEqual(closure[err_cid]["inherited_unspecified"], [])

        # 相邻控制体界面通量抵消定理彻底去除伽利略伪依赖，仅传递继承正体积控制区域与不交剖分广延量可加 2 条假设与 3 项待定项
        flux_cid = by_name["相邻控制体界面通量抵消定理"]["cid"]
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

        # 网格求积载体延迟至深层 Z>=4 才出现（且零超累加器虚假依赖），严禁早绑
        self.assertGreaterEqual(closure[by_name["正权离散求积载体假设"]["cid"]]["topo_depth"], 4)
        self.assertGreaterEqual(closure[by_name["全局连续参考空间同残差投影对照定理"]["cid"]]["topo_depth"], 5)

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
            l1_err_cid = by_name["近似解误差上界定理"]["cid"]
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
                elif n["name_zh"] == "相邻控制体界面通量抵消定理":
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
            for target_name in ("集合", "不交剖分控制体广延量可加平衡假设", "近似解误差上界定理"):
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
        prose = "合并相邻控制体时可获得分块收支抵消；配合算子逆稳定与残差上界即可确保近似误差受控。"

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
                                "b1": "左区域净收支",
                                "b2": "右区域净收支",
                                "Q": "广延量泛函",
                                "s1": "左区域外边界与体积源供给",
                                "s2": "右区域外边界与体积源供给",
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
                            {"span": span_of("分块收支抵消"), "surface": "分块收支抵消", "cid": by_name["相邻控制体界面通量抵消定理"]},
                            {"span": span_of("算子逆稳定"), "surface": "算子逆稳定", "cid": by_name["算子逆有界性"]},
                            {"span": span_of("残差上界"), "surface": "残差上界", "cid": by_name["算子残差界"]},
                            {"span": span_of("近似误差受控"), "surface": "近似误差受控", "cid": by_name["近似解误差上界定理"]},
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
            err_entry = next(r for r in report["resolved"] if r["name_zh"] == "近似解误差上界定理")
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
                            "s1": "s1", "s2": "s2",
                            "d": "L2", "g": "g", "r": "r", "u": "u", "u0": "u0", "b": "b",
                        },
                        "hypotheses": [
                            by_name["正体积有限控制区域假设"],
                            by_name["不交剖分控制体广延量可加平衡假设"],
                        ],
                    },
                    "bindings": [
                        {"span": span_of("分块收支抵消"), "surface": "分块收支抵消", "cid": by_name["相邻控制体界面通量抵消定理"]},
                        {"span": span_of("算子逆稳定"), "surface": "算子逆稳定", "cid": by_name["算子逆有界性"]},
                        {"span": span_of("残差上界"), "surface": "残差上界", "cid": by_name["算子残差界"]},
                        {"span": span_of("近似误差受控"), "surface": "近似误差受控", "cid": by_name["近似解误差上界定理"]},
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
            bare_doc.write_text("讨论相等与近似解误差上界定理。", encoding="utf-8")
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

        # 基线计数测试显式隔离本地池（Schema v2 五元十分册单源派生，零警告）
        expected_base_cases = [
            json.loads(line) for line in CASES_PATH.read_text(encoding="utf-8-sig").splitlines() if line.strip()
        ]
        self.assertEqual(len(expected_base_cases), 162)
        res = lexicon_engine.verify_cases(LEXICON_DIR, CASES_PATH, lean_dir=LEAN_DIR, include_local=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["case_count"], 162)
        self.assertEqual(len(res["by_facet"]), 14)
        self.assertEqual(len(res["by_throughline"]), 4)
        self.assertEqual(
            set(res["by_kind"].keys()),
            {"positive", "counterexample", "fallacy", "paradox", "carrier_erratum"},
        )
        self.assertEqual(sum(res["by_kind"].values()), len(expected_base_cases))
        self.assertEqual(len(res["by_pack"]), 10)
        self.assertEqual(len(res["by_axis"]), 13)
        self.assertEqual(res["warnings"], [])

        # 多维 slice 过滤与 export-cases --check 验证
        paradox_slice = lexicon_engine.slice_lexicon(
            LEXICON_DIR, "", cases_path=CASES_PATH, lean_dir=LEAN_DIR,
            kind_filter="paradox", limit=max(50, len(expected_base_cases)),
        )
        self.assertTrue(paradox_slice["ok"], paradox_slice)
        self.assertEqual(len(paradox_slice["matched_cases"]), res["by_kind"]["paradox"])
        axis_slice = lexicon_engine.slice_lexicon(
            LEXICON_DIR, "", cases_path=CASES_PATH, lean_dir=LEAN_DIR, axis_filter="limit_exchange", limit=50
        )
        self.assertTrue(axis_slice["ok"])
        self.assertIn("CAE-AX-0057", [c["case_id"] for c in axis_slice["matched_cases"]])

        exp_cases_chk = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime/axioms/cae_axioms.py"), "export-cases", "--check"],
            cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(exp_cases_chk.returncode, 0, exp_cases_chk.stdout + exp_cases_chk.stderr)

        by_case_id = {r["case_id"]: r for r in res["cases"]}
        self.assertIn("CaeAxioms.Core.sourceless_nonzero_flux_pressure_jump", by_case_id["CAE-AX-0050"]["lean_theorems"])
        self.assertIn("CaeAxioms.Core.per_index_bound_not_uniform_family_convergence", by_case_id["CAE-AX-0038"]["lean_theorems"])

        # SKILL.md 遵循 sync -> status -> since 顺序，允许有效空时间窗推进水位并拦截截断与目录失配
        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertLess(skill_md.index("{{HISTORY_CMD}} sync"), skill_md.index("{{HISTORY_CMD}} status"))
        self.assertLess(skill_md.index("{{HISTORY_CMD}} status"), skill_md.index("{{HISTORY_CMD}} since"))
        self.assertIn("no_match", skill_md)
        self.assertIn("`truncated: false`", skill_md)
        self.assertIn("`omitted_sessions: 0`", skill_md)
        self.assertIn("cwd_unmatched", skill_md)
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
            self.assertEqual(tpl_res["warnings"], [])

            # V6.5.1: 规范化正文 <= 2048 字符合规活档案零警告且恢复零折叠；> 2048 字符发出 ANCHOR_RECOVERY_TRUNCATION_WARNING 且 ok 保持 True
            from runtime.l1_continuity import recovery

            base_valid = _make_valid_anchor_text()
            base_stripped_len = len(base_valid.strip())
            for exact_len, expect_warn in ((1900, False), (2048, False), (2049, True), (2500, True)):
                pad_delta = exact_len - base_stripped_len
                self.assertGreater(pad_delta, 10)
                filler = ("；边界通量局部配对说明" * ((pad_delta // 9) + 3))[:pad_delta]
                sized_text = _make_valid_anchor_text(
                    sec3="- 局部坐标选图仅属于本层表示约定，不代表上位母理论存在障碍" + filler + "。\n"
                    "> ## 引用块内伪标题不应破坏四节结构\n\n"
                    "<!--\n## 多行注释内伪标题不应破坏四节结构\n-->\n\n"
                    "```text\n## 围栏代码块内伪标题不应破坏四节结构\n```"
                )
                self.assertEqual(len(sized_text.strip()), exact_len)
                anchors.write_text(sized_text, encoding="utf-8")
                sized_res = lexicon_engine.audit_project_anchors(anchors, repo_root=repo, lexicon_dir=LEXICON_DIR)
                self.assertTrue(sized_res["ok"], (exact_len, sized_res["violations"]))
                loaded_anc = recovery.load_project_anchors(repo)
                warn_codes = [w["code"] for w in sized_res["warnings"]]
                if expect_warn:
                    self.assertIn("ANCHOR_RECOVERY_TRUNCATION_WARNING", warn_codes, exact_len)
                    self.assertIn("中段已折叠", loaded_anc, exact_len)
                else:
                    self.assertEqual(sized_res["warnings"], [], exact_len)
                    self.assertNotIn("中段已折叠", loaded_anc, exact_len)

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
                "dead_struct_fields": [], "unused_premise_decls": [],
                "unreferenced_prop_fields": [], "decl_used_constants": {},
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
            ("unreferenced_prop_fields", ["S.unref_prop"]),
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
        self.assertEqual(mods_by_name["CoreSignatures"]["theorem_count"], 248)
        self.assertEqual(mods_by_name["GeneratedLexicon"]["theorem_count"], 105)
        self.assertEqual(mods_by_name["CaseWitnesses"]["theorem_count"], 98)
        # F1.1: 纯逻辑根在三模块中均保持严格零算术/机器/Bool 载体污染
        core_arith = mods_by_name["CoreSignatures"]["decl_used_arith_carriers"]
        for dname, dfacet in lexicon_engine.CORE_DECL_FACETS.items():
            if dfacet == "logic_identifiability":
                self.assertEqual(core_arith.get(dname, []), [], (dname, core_arith.get(dname)))
        wit_arith = mods_by_name["CaseWitnesses"]["decl_used_arith_carriers"]
        for dname in lexicon_engine.LOGIC_ROOT_WITNESS_DECLS:
            self.assertEqual(wit_arith.get(dname, []), [], (dname, wit_arith.get(dname)))
        self.assertTrue(live_res["dependency_alignment"]["ok"], live_res["dependency_alignment"])
        self.assertEqual(live_res["dependency_alignment"]["checked_declarations"], 141)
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
            "CaeAxioms.Core.continuous_c0_reference_exposes_jump_and_decomposes_finest_shift",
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

            # 8d) F1.1 与 AX-HOOK-4：公开辅助函数间接引用 Bool（定理签名不带 Bool 参数）、Fin、String 字面量与结构体字段均被捕获
            rc_f11, out_f11 = _compile_and_audit(
                "HasLogicCarriers",
                "\n".join([
                    "set_option autoImplicit false",
                    "def pubBoolPred (P : Prop) : Prop := (true = true) ∧ P",
                    "theorem leak_via_helper (P : Prop) (h : pubBoolPred P) : P := h.2",
                    "theorem leak_fin (x : Fin 2) (y : Fin 2) (h : x = y) : y = x := Eq.symm h",
                    "theorem leak_str_lit (s : String) (h : s = \"abc\") : \"abc\" = s := Eq.symm h",
                    "structure BoolFieldStruct where",
                    "  flag : Bool",
                    "  h_flag : flag = true",
                    "theorem boolFieldStruct_nonempty : Nonempty BoolFieldStruct := ⟨{ flag := true, h_flag := rfl }⟩",
                    "theorem boolFieldStruct_flag_true (s : BoolFieldStruct) : s.flag = true := s.h_flag",
                    "",
                ]),
            )
            self.assertEqual(rc_f11, 0, out_f11)
            self.assertEqual(out_f11["unreferenced_prop_fields"], [], out_f11)
            f11_map = out_f11["decl_used_arith_carriers"]
            self.assertTrue(any("Bool" in c for c in f11_map.get("leak_via_helper", [])), f11_map)
            self.assertTrue(any("Fin" in c for c in f11_map.get("leak_fin", [])), f11_map)
            self.assertTrue(any("String" in c or "Literal" in c for c in f11_map.get("leak_str_lit", [])), f11_map)
            self.assertTrue(any("Bool" in c for c in f11_map.get("BoolFieldStruct", [])), f11_map)

            # 8e) AX-HOOK-4 六类 KernelAudit 绕过负向回归：私有定理隐藏算术、外部公共辅助泄漏、死 let/beta/eta 未使用前提、恒真合取/存在/不等式、手写 injEq 与 Empty 见证
            shutil.copy2(LEAN_DIR / "CoreSignatures.lean", tdir / "CoreSignatures.lean")
            comp_core = subprocess.run(
                [str(lean_exe), "-o", str(tdir / "CoreSignatures.olean"), str(tdir / "CoreSignatures.lean")],
                cwd=tdir, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(comp_core.returncode, 0, comp_core.stdout + comp_core.stderr)

            rc_opaq, out_opaq = _compile_and_audit(
                "AdvOpaqueAndHelperLeak",
                "\n".join([
                    "import CoreSignatures",
                    "set_option autoImplicit false",
                    "private theorem priv_int_bridge (P : Prop) (h : P) : (0 : Int) = 0 ∧ P := ⟨rfl, h⟩",
                    "theorem leak_via_private_thm (P : Prop) (Q : Prop) (hp : P) (hpq : P → Q) : Q :=",
                    "  hpq (priv_int_bridge P hp).2",
                    "def extHelperWithCae (α : Type) (A : α → Prop) : Prop := CaeAxioms.Core.Satisfiable α A ∧ (1 : Nat) = 1",
                    "theorem leak_via_ext_helper (α : Type) (A : α → Prop) (h : extHelperWithCae α A) : ∃ (x : α), A x := h.1",
                    "",
                ]),
            )
            self.assertEqual(rc_opaq, 0, out_opaq)
            opaq_arith = out_opaq["decl_used_arith_carriers"]
            opaq_consts = out_opaq["decl_used_constants"]
            self.assertTrue(any("Int" in c for c in opaq_arith.get("leak_via_private_thm", [])), opaq_arith)
            self.assertTrue(any("Nat" in c for c in opaq_arith.get("leak_via_ext_helper", [])), opaq_arith)
            self.assertIn("CaeAxioms.Core.Satisfiable", opaq_consts.get("leak_via_ext_helper", []), opaq_consts)

            rc_eta, out_eta = _compile_and_audit(
                "AdvUnusedPremiseBypasses",
                "\n".join([
                    "set_option autoImplicit false",
                    "def etaDropSecond (P : Prop) (Q : Prop) (hp : P) (_hq : Q) (hpq : P → Q) : Q := hpq hp",
                    "theorem bypass_dead_let (P : Prop) (Q : Prop) (hp : P) (hq : Q) (hpq : P → Q) : Q :=",
                    "  let _ : hq = hq := rfl",
                    "  hpq hp",
                    "theorem bypass_beta_redex (P : Prop) (Q : Prop) (hp : P) (hq : Q) (hpq : P → Q) : Q :=",
                    "  (fun (_ : Q) => hpq hp) hq",
                    "theorem bypass_eta_contracted (P : Prop) (Q : Prop) : P → Q → (P → Q) → Q :=",
                    "  etaDropSecond P Q",
                    "",
                ]),
            )
            self.assertEqual(rc_eta, 2, out_eta)
            for expected_unused in ("bypass_dead_let", "bypass_beta_redex", "bypass_eta_contracted"):
                self.assertIn(expected_unused, out_eta["unused_premise_decls"], out_eta)

            rc_vac6, out_vac6 = _compile_and_audit(
                "AdvVacuousAndHandInjEq",
                "\n".join([
                    "set_option autoImplicit false",
                    "inductive FakeTag where",
                    "  | unit : FakeTag",
                    "theorem FakeTag.unit.injEq (x : Int) : x = x := rfl",
                    "theorem fakeTag_nonempty : Nonempty FakeTag := ⟨FakeTag.unit⟩",
                    "theorem triv_conj_sneak (P : Prop) (Q : Prop) (hp : P) (hpq : P → Q) : Q ∧ True := ⟨hpq hp, trivial⟩",
                    "theorem triv_exists_sneak (α : Type) (x : α) : ∃ (_ : α), True := ⟨x, trivial⟩",
                    "theorem triv_ne_sneak (α : Type) (x : α) (Q : Prop) (h : x ≠ x) : Q := False.elim (h rfl)",
                    "",
                ]),
            )
            self.assertEqual(rc_vac6, 2, out_vac6)
            for expected_vac in ("FakeTag.unit.injEq", "triv_conj_sneak", "triv_ne_sneak"):
                self.assertIn(expected_vac, out_vac6["vacuous_decls"], out_vac6)
            self.assertNotIn("triv_exists_sneak", out_vac6["vacuous_decls"], out_vac6)

            rc_unref, out_unref = _compile_and_audit(
                "AdvUnrefPropField",
                "\n".join([
                    "set_option autoImplicit false",
                    "structure UnrefPropStruct where",
                    "  val : Int",
                    "  h_pos : 0 < val",
                    "theorem unrefPropStruct_nonempty : Nonempty UnrefPropStruct := ⟨{ val := 1, h_pos := by decide }⟩",
                    "theorem project_data_only (s : UnrefPropStruct) : s.val = s.val + 0 := by omega",
                    "",
                ]),
            )
            self.assertEqual(rc_unref, 2, out_unref)
            self.assertFalse(out_unref["ok"], out_unref)
            self.assertIn("UnrefPropStruct.h_pos", out_unref["unreferenced_prop_fields"], out_unref)

            rc_emp, out_emp = _compile_and_audit(
                "AdvEmptyNonempty",
                "\n".join([
                    "set_option autoImplicit false",
                    "structure VacuousOnEmpty (α : Type) where",
                    "  fn : α → False",
                    "theorem vacuousOnEmpty_nonempty : Nonempty (VacuousOnEmpty Empty) := ⟨{ fn := fun e => Empty.elim e }⟩",
                    "",
                ]),
            )
            self.assertEqual(rc_emp, 2, out_emp)
            self.assertFalse(out_emp["ok"], out_emp)
            self.assertEqual(out_emp["nonempty_targets"], [], out_emp)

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
            self.assertEqual(result["case_row_count"], 162)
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
        expected_case_rows = [
            json.loads(line) for line in CASES_PATH.read_text(encoding="utf-8-sig").splitlines() if line.strip()
        ]
        self.assertEqual(len(expected_case_rows), 162)
        payload = panorama.build_panorama_payload(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
        s = payload["summary"]
        self.assertEqual(payload["schema"], "cae_axiom_panorama_3d_v3")
        self.assertEqual(s["concept_count"], 141)
        self.assertEqual(s["active_count"], 141)
        self.assertNotIn("rejected_count", s)
        self.assertNotIn("rejected_nodes", payload)
        self.assertEqual(s["facet_count"], 14)
        self.assertEqual(s["throughline_count"], 4)
        self.assertEqual(s["logic_edge_count"] + s["param_edge_count"], s["edge_count"])
        self.assertEqual(s["mutex_count"], 6)
        self.assertEqual(s["gap_count"], 4)
        self.assertEqual(s["non_entailment_count"], 6)
        self.assertEqual(s["lean_theorem_count"], 451)
        self.assertEqual(s["lean_struct_count"], 108)
        self.assertEqual(s["case_count"], len(expected_case_rows))
        self.assertEqual(len(payload["presets"]), 12)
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
        repo_html_path = REPO_ROOT / "docs" / "assets" / "axiom-machine-panorama.html"
        repo_html_14_synced = repo_html_path.is_file() and ("14 学科扇区" in repo_html_path.read_text(encoding="utf-8"))
        check_repo = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama", "--check"],
            cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        if repo_html_14_synced:
            self.assertEqual(check_repo.returncode, 0, check_repo.stdout + check_repo.stderr)
            self.assertTrue(json.loads(check_repo.stdout)["ok"])
        else:
            self.assertEqual(check_repo.returncode, 1, check_repo.stdout + check_repo.stderr)
            self.assertFalse(json.loads(check_repo.stdout)["ok"])

        # --check 与 --include-local 禁止联用，必须返回退出码 2
        bad_combo = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama", "--check", "--include-local"],
            cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(bad_combo.returncode, 2, bad_combo.stdout + bad_combo.stderr)

        # 沙箱副本验证失步差异拦截与本地 cases.local.jsonl 导出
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

            # 3) 同源极简结构 SVG 导出、XML 合法性与失步差异拦截校验
            import xml.etree.ElementTree as _ET
            rendered_svg = panorama.render_panorama_svg(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
            svg_root = _ET.fromstring(rendered_svg)
            self.assertIn(svg_root.tag, ("svg", "{http://www.w3.org/2000/svg}svg"))
            self.assertIn("141 现役概念", rendered_svg)
            self.assertIn("451 公开定理", rendered_svg)
            self.assertIn("14 学科扇区", rendered_svg)
            self.assertEqual(rendered_svg.count("…"), 0)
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

        # 4. panorama 载荷准确纳入 14 个学科扇区、6 组互斥前提、4 处认识论断口与 6 处已证非蕴涵
        payload = panorama.build_panorama_payload(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
        self.assertEqual(len(payload["facets"]), 14)
        self.assertEqual(len(payload["mutex_hypotheses"]), 6)
        self.assertEqual(len(payload["epistemic_gaps"]), 4)
        self.assertEqual(len(payload["proven_non_entailments"]), 6)

    def test_installed_skill_upstream_detection_and_cli_error_json(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-axioms-inst-") as tmp:
            tdir = Path(tmp).resolve()
            sim_skill = tdir / "installed_copy" / "skills" / "cae-axioms"
            (sim_skill / "scripts").mkdir(parents=True)
            for src in (
                REPO_ROOT / "runtime" / "l0_core" / "core.py",
                *(p for p in sorted((REPO_ROOT / "runtime" / "axioms").glob("*.py")) if p.name != "__init__.py"),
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
        self.assertEqual(state["concept_count"], 141)
        self.assertEqual(state["active_count"], 141)
        self.assertNotIn("rejected_count", state)
        self.assertEqual(state["max_topo_depth"], 7)
        self.assertEqual(len(state["mutex_hypotheses"]), 6)
        self.assertEqual(len(state["epistemic_gaps"]), 4)
        self.assertEqual(len(state["proven_non_entailments"]), 6)

        by_name = {n["name_zh"]: n["cid"] for n in state["nodes"]}
        gr_cid = by_name["动态时空度规曲率响应假设"]
        gal_cid = by_name["正质量伽利略平行轴变换假设"]
        qm_cid = by_name["量子非对易投影测量反作用假设"]
        c0_cid = by_name["全局连续参考空间同残差投影对照定理"]
        dom_cid = by_name["集合"]
        carrier_cid = by_name["正权离散求积载体假设"]
        gr_thm_cid = by_name["有源动态度规偏离平直背景定理"]
        smooth_qv_cid = by_name["光滑有界变差零二次变差路径假设"]
        brownian_qv_cid = by_name["布朗粗糙路径非零二次变差假设"]
        bilinear_metric_cid = by_name["双线性度规张量"]
        riemann_cid = by_name["黎曼正定度规零锥排除定理"]
        add_grp_cid = by_name["可消去交换加法群"]
        synth_cid = by_name["局部层斯托克斯与全局连续参考空间汇合定理"]
        marginal_cid = by_name["有限维边缘投影测度同像不可分定理"]
        ito_cid = by_name["布朗非零二次变差伊藤二阶修正定理"]

        # 1. 全局连续参考空间节点具备高单向拓扑深度与跨扇区依赖（依赖逻辑根、代数与求积载体）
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

        antisym_cid = by_name["反对称对偶项求和抵消恒等式"]
        res_synth = lexicon_engine.analyze_pair_paths(state, antisym_cid, synth_cid)
        self.assertEqual(res_synth["status"], "CONSISTENT_MULTI_PATH", res_synth)
        self.assertGreaterEqual(len(res_synth["consistent_paths"]), 2)
        self.assertEqual(res_synth["joint_conflicts"], [])

        # 参数类型引用边（非逻辑前提边）不得误判为逻辑蕴涵路径
        res_param_only = lexicon_engine.analyze_pair_paths(state, add_grp_cid, synth_cid)
        self.assertEqual(res_param_only["status"], "UNPROVEN_NO_GRAPH_PATH", res_param_only)
        self.assertEqual(res_param_only["consistent_paths"], [])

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

            # 3b. 12 扇区全域防倒灌：纯数学代数算子 T 节点依赖离散载体同样触发 ANTI_BACKFLOW_VIOLATION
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
        c0_cid = by_name["全局连续参考空间同残差投影对照定理"]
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

    def test_wave1b_atomic_cid_kernel_and_four_state_hardening(self) -> None:
        """覆盖 Wave 1B 单批 CID 锁、F1.1/F1.2 纯逻辑隔离、P0-1..3 耦合、F2.2..F2.6 四态统一与缺失目录关闭。"""
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"], state["errors"])
        by_name = {n["name_zh"]: n["cid"] for n in state["nodes"]}
        by_cid = state["by_cid"]
        closure = state["closure"]

        # 1. F1.2: #083 纯逻辑单扇区纯度 + 全库零混合 logic_identifiability 概念 + 负向拦截 LOGIC_ROOT_MIXED_FACET
        bridge_cid = by_name["跨体系未闭合统一边界待定定理"]
        self.assertEqual(by_cid[bridge_cid]["facets"], ["logic_identifiability"])
        for node in state["nodes"]:
            if "logic_identifiability" in node["facets"]:
                self.assertEqual(node["facets"], ["logic_identifiability"], node["name_zh"])

        # 2. P0-1: Mutex #2 完整修复（#057/#070/#124 均继承 #091 零反作用只读假设，与 QM 共现均触发爆炸原理）
        ro_hyp = by_name["零反作用只读观测通道假设"]
        ro_thm = by_name["只读观测通道零回灌轨迹不变定理"]
        cost_thm = by_name["无泄漏强基线全周期摊销达标定理"]
        ro_sched_thm = by_name["零反作用只读观测调度不变定理"]
        qm_hyp = by_name["量子非对易投影测量反作用假设"]
        qm_thm = by_name["量子投影测量改变演化轨线定理"]
        for c in (ro_thm, cost_thm, ro_sched_thm):
            self.assertIn(ro_hyp, closure[c]["inherited_hypotheses"], by_cid[c]["name_zh"])
        self.assertEqual(lexicon_engine.analyze_pair_paths(state, ro_thm, qm_hyp)["status"], "CONTRADICTION_EXPLOSION")
        self.assertEqual(lexicon_engine.analyze_pair_paths(state, cost_thm, qm_thm)["status"], "CONTRADICTION_EXPLOSION")

        # 3. P0-2 / P0-3 / P2-2: 真实三方耦合、双线性左加性及非预载宏观越界字段校验
        core_src = (LEAN_DIR / "CoreSignatures.lean").read_text(encoding="utf-8")
        self.assertIn("hStokesFluxLink", core_src)
        self.assertIn("pair_add_left", core_src)
        self.assertIn("horizon_covers", core_src)
        self.assertNotIn("reaches_macro :", core_src)
        synth_node = by_cid[by_name["局部层斯托克斯与全局连续参考空间汇合定理"]]
        self.assertGreaterEqual(len(synth_node["params"]), 3)

        # 4. F2.4 / F2.5: proven_non_entailments 非自指替代证书、严格单向非蕴涵、后代锥匹配、无上游误报与独立无路径
        for pne in state["proven_non_entailments"]:
            alt = pne.get("alternative_cid", "")
            self.assertNotEqual(alt, pne["to_cid"])
            self.assertNotEqual(alt, pne["from_cid"])

        quad_hyp = by_name["正权离散求积载体假设"]
        quad_thm = by_name["正权离散求积总测度非负定理"]
        jensen_thm = by_name["连通凸域泛函组合上界定理"]
        entropy_hyp = by_name["凸数学熵对单步耗散假设"]
        region_cid = by_name["抽象点集区域"]
        smooth_thm = by_name["光滑零二次变差消除二阶伊藤漂移定理"]
        gr_thm = by_name["有源动态度规偏离平直背景定理"]

        r_fwd = lexicon_engine.analyze_pair_paths(state, quad_hyp, jensen_thm)
        self.assertEqual(r_fwd["status"], "PROVEN_NON_ENTAILMENT", r_fwd)
        r_rev = lexicon_engine.analyze_pair_paths(state, jensen_thm, quad_hyp)
        self.assertEqual(r_rev["status"], "UNPROVEN_NO_GRAPH_PATH", r_rev)
        self.assertGreaterEqual(len(r_rev["reverse_non_entailments"]), 1)

        # 后代锥仅作上游背景提示，不越级继承弱前提断口或非蕴涵，且不误报共同祖先
        r_gr_qm_desc = lexicon_engine.analyze_pair_paths(state, gr_thm, qm_thm)
        self.assertEqual(r_gr_qm_desc["status"], "UNPROVEN_NO_GRAPH_PATH")
        self.assertGreaterEqual(len(r_gr_qm_desc["epistemic_gaps"]), 1)
        r_quad_ent_desc = lexicon_engine.analyze_pair_paths(state, quad_thm, entropy_hyp)
        self.assertEqual(r_quad_ent_desc["status"], "UNPROVEN_NO_GRAPH_PATH")
        self.assertGreaterEqual(len(r_quad_ent_desc["proven_non_entailments"]), 1)
        self.assertEqual(lexicon_engine.analyze_pair_paths(state, entropy_hyp, quad_thm)["status"], "UNPROVEN_NO_GRAPH_PATH")
        self.assertEqual(lexicon_engine.analyze_pair_paths(state, region_cid, jensen_thm)["status"], "UNPROVEN_NO_GRAPH_PATH")
        self.assertEqual(lexicon_engine.analyze_pair_paths(state, region_cid, smooth_thm)["status"], "UNPROVEN_NO_GRAPH_PATH")
        r_refl_region = lexicon_engine.analyze_pair_paths(state, region_cid, region_cid)
        self.assertEqual(r_refl_region["status"], "CONSISTENT_MULTI_PATH")
        self.assertEqual(r_refl_region["reverse_paths"], [])
        self.assertEqual(r_refl_region["epistemic_gaps"], [])
        self.assertEqual(r_refl_region["proven_non_entailments"], [])

        # 5. F2.3: expand_hypothesis_cone 在 audit_document 中的传递闭包语义（子假设 #061 自动覆盖父假设 #063 并与 GR 互斥）
        gal_hyp = by_name["正质量伽利略平行轴变换假设"]
        flat_hyp = by_name["无源刚性平直时空背景假设"]
        gr_hyp = by_name["动态时空度规曲率响应假设"]
        self.assertEqual(
            set(lexicon_engine.expand_hypothesis_cone([gal_hyp], closure)),
            {gal_hyp, flat_hyp},
        )
        with tempfile.TemporaryDirectory(prefix="test-w1b-cone-") as tmp:
            td = Path(tmp).resolve()
            doc_flat = td / "flat.md"
            doc_flat.write_text("在正质量伽利略平行轴变换假设下讨论无源刚性平直时空背景假设。\n", encoding="utf-8")
            lock_gal_only = td / "flat.lexlock.json"
            lock_gal_only.write_text(
                json.dumps({
                    "doc_sha256": hashlib.sha256(doc_flat.read_bytes()).hexdigest(),
                    "scope": {
                        "hypotheses": [gal_hyp],
                        "params": {"R": "整环", "M": "质量", "Q": "动量", "E": "能量", "v": "速度", "g0": "平直度规", "C": "曲率算子"},
                    },
                    "bindings": [],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            rep_gal = lexicon_engine.audit_document(LEXICON_DIR, doc_flat, lock_gal_only)
            self.assertNotIn("UNDECLARED_HYPOTHESIS", {v["code"] for v in rep_gal["violations"]}, rep_gal["violations"])
            self.assertNotIn("CHAIN_HYPOTHESIS_CONTRADICTION", {v["code"] for v in rep_gal["violations"]}, rep_gal["violations"])

            # 同时在 scope.hypotheses 中声明子假设 gal_hyp 与 gr_hyp -> 经传递展开触发互斥爆炸
            lock_boom = td / "boom.lexlock.json"
            lock_boom.write_text(
                json.dumps({
                    "doc_sha256": hashlib.sha256(doc_flat.read_bytes()).hexdigest(),
                    "scope": {"hypotheses": [gal_hyp, gr_hyp], "params": {}},
                    "bindings": [],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            rep_boom = lexicon_engine.audit_document(LEXICON_DIR, doc_flat, lock_boom)
            self.assertFalse(rep_boom["ok"])
            self.assertIn("CHAIN_HYPOTHESIS_CONTRADICTION", {v["code"] for v in rep_boom["violations"]}, rep_boom["violations"])

            # 6. F2.2 & F2.3 in sequent_engine: 未登记辅助引理传递假设锥 + allowed_hypotheses 自身互斥与传递展开
            base_ir = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Elem"}],
                "operators": [{"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"}],
                "claimed_premises": [{"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]}],
                "steps": [
                    {"id": "p1", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "open_premise"},
                    {
                        "id": "s1",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [["app", "P", [["var", "x"]]]],
                        "output": ["app", "P", [["var", "x"]]],
                        "source": "object_proof",
                        "input_steps": ["p1"],
                        "proof": {"kind": "builtin_lean_theorem", "theorem": "CaeAxioms.Core.source_free_rigid_flat_spacetime_zero_curvature"},
                    },
                ],
                "target_step_id": "s1",
            }
            r_pm_leak = sequent_engine.evaluate_sequent_ir(
                {**base_ir, "pure_math_only": True}, td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(r_pm_leak["error_code"], "PURE_MATH_HYPOTHESIS_LEAK", r_pm_leak)

            r_helper_boom = sequent_engine.evaluate_sequent_ir(
                {**base_ir, "concept_cids": [gr_hyp]}, td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(r_helper_boom["error_code"], "CHAIN_HYPOTHESIS_CONTRADICTION", r_helper_boom)

            # positive_lyapunov_step_inc 同样传递继承正李雅普诺夫假设，与全域一致收缩互斥
            lyap_ir = json.loads(json.dumps(base_ir))
            lyap_ir["steps"][1]["proof"]["theorem"] = "CaeAxioms.Core.positive_lyapunov_step_inc"
            r_lyap_boom = sequent_engine.evaluate_sequent_ir(
                {**lyap_ir, "concept_cids": [by_name["全域无视界一致收缩假设"]]},
                td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(r_lyap_boom["error_code"], "CHAIN_HYPOTHESIS_CONTRADICTION", r_lyap_boom)

            # allowed_hypotheses 展开：声明 gal_hyp 自动允许 flat_hyp；声明互斥 allowed_hypotheses 直接阻断
            r_cone_ok = sequent_engine.evaluate_sequent_ir(
                {**base_ir, "allowed_hypotheses": [gal_hyp], "concept_cids": [flat_hyp]},
                td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertNotEqual(r_cone_ok.get("error_code"), "UNDECLARED_HYPOTHESIS_CONE", r_cone_ok)

            r_allow_boom = sequent_engine.evaluate_sequent_ir(
                {**base_ir, "steps": base_ir["steps"][:1], "target_step_id": "p1", "allowed_hypotheses": [gal_hyp, gr_hyp]},
                td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(r_allow_boom["error_code"], "CHAIN_HYPOTHESIS_CONTRADICTION", r_allow_boom)

            # Mutex #2 在 sequent_engine 中同样阻断 ro_thm/cost_thm 与 QM 共现
            r_m2_boom = sequent_engine.evaluate_sequent_ir(
                {**base_ir, "steps": base_ir["steps"][:1], "target_step_id": "p1", "concept_cids": [cost_thm, qm_thm]},
                td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(r_m2_boom["error_code"], "CHAIN_HYPOTHESIS_CONTRADICTION", r_m2_boom)

            # 7. 新防线负向单测：LOGIC_ROOT_MIXED_FACET、PROVEN_NON_ENTAILMENT_SELF_ALTERNATIVE、
            #    UNUSED_G1_LOGIC_TOKEN、G1_HYPOTHESIS_NAME_LEAK、LEAN_CORE_CONCEPT_DEP_MISSING、
            #    F1.1 扩展载体正则与 CaseWitnesses LOGIC_ROOT_KERNEL_ARITH_POLLUTION、MISSING_REFERENCES_DIR
            lex_copy = td / "lex_neg"
            shutil.copytree(LEXICON_DIR, lex_copy)
            c_path = lex_copy / "concepts.jsonl"
            g_path = lex_copy / "grammar_core.json"
            rows = [json.loads(ln) for ln in c_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            g_obj = json.loads(g_path.read_text(encoding="utf-8"))

            mut_rows = json.loads(json.dumps(rows))
            for r in mut_rows:
                if r["cid"] == bridge_cid:
                    r["facets"] = ["logic_identifiability", "relativity_spacetime"]
                elif r["name_zh"] == "相等":
                    r["lean_sig"]["binders"][0]["type"] = "Fin 2"
                    r["cid"] = lexicon_engine.compute_concept_cid(r)
                elif r["cid"] == ro_thm:
                    r["lean_sig"]["core_refs"] = list(r["lean_sig"]["core_refs"]) + ["CaeAxioms.Core.AdditiveCancelGroup"]
                    r["cid"] = lexicon_engine.compute_concept_cid(r)
            c_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in mut_rows) + "\n", encoding="utf-8")

            g_obj["g1_logic_tokens"].extend(["未使用幽灵逻辑词", "正体积有限控制区域假设"])
            g_obj["proven_non_entailments"][0]["alternative_cid"] = g_obj["proven_non_entailments"][0]["to_cid"]
            g_path.write_text(json.dumps(g_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            neg_res = lexicon_engine.verify_lexicon(lex_copy)
            self.assertFalse(neg_res["ok"])
            neg_codes = {e["code"] for e in neg_res["errors"]}
            for expected_code in (
                "LOGIC_ROOT_MIXED_FACET",
                "LOGIC_ROOT_CARRIER_POLLUTION",
                "PROVEN_NON_ENTAILMENT_SELF_ALTERNATIVE",
                "UNUSED_G1_LOGIC_TOKEN",
                "G1_HYPOTHESIS_NAME_LEAK",
                "LEAN_CORE_CONCEPT_DEP_MISSING",
            ):
                self.assertIn(expected_code, neg_codes, neg_res["errors"])

            # CaseWitnesses LOGIC_ROOT_WITNESS_DECLS 算术污染拦截
            wit_decl = next(iter(sorted(lexicon_engine.LOGIC_ROOT_WITNESS_DECLS)))
            wit_bad = lexicon_engine.verify_lean_dependency_alignment(
                LEXICON_DIR,
                {
                    "mode": "audit-batch",
                    "ok": True,
                    "modules": [
                        {"module": "CoreSignatures", "decl_used_constants": {}, "decl_used_arith_carriers": {}},
                        {"module": "GeneratedLexicon", "decl_used_constants": {}, "decl_used_arith_carriers": {}},
                        {"module": "CaseWitnesses", "decl_used_constants": {}, "decl_used_arith_carriers": {wit_decl: ["Bool"]}},
                    ],
                },
                LEAN_DIR,
            )
            self.assertFalse(wit_bad["ok"])
            self.assertTrue(
                any(e["code"] == "LOGIC_ROOT_KERNEL_ARITH_POLLUTION" and e.get("decl") == wit_decl for e in wit_bad["errors"]),
                wit_bad["errors"],
            )

            # cae_axioms.py verify 缺失 references/ 目录时必须失效关闭（MISSING_REFERENCES_DIR）
            iso_noref = td / "iso_noref"
            shutil.copytree(LEXICON_DIR, iso_noref / "lexicon")
            shutil.copytree(SKILL_ROOT / "cases", iso_noref / "cases")
            shutil.copytree(LEAN_DIR, iso_noref / "lean")
            p_noref = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime/axioms/cae_axioms.py"),
                 "verify", "--lexicon-dir", str(iso_noref / "lexicon")],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_noref.returncode, 1, p_noref.stdout + p_noref.stderr)
            noref_json = json.loads(p_noref.stdout)
            self.assertIn("MISSING_REFERENCES_DIR", {e["code"] for e in noref_json.get("reference_errors", [])}, noref_json)

        # 8. F2.6 与 AX-BP-P0-04 / P1-10: panorama.py HTML 反向切换按钮修复、19,881 全序偶状态与路径次序零差异实测
        rendered = panorama.render_panorama_html(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
        for token in (
            "UNPROVEN_NO_GRAPH_PATH",
            ".verdict.indep",
            "btn-swap-pair",
            "adjLogicDown",
            "upstreamCone",
            "focusPair(state.endCid, state.startCid);",
            "点击展开或收起",
            "活跃锥折叠根节点",
        ):
            self.assertIn(token, rendered)
        self.assertNotIn("syncPairInputs(", rendered)

        node_exe = shutil.which("node")
        if node_exe:
            import re as _re
            m_data = _re.search(r'<script id="axiom-data" type="application/json">([\s\S]*?)</script>', rendered)
            m_fn = _re.search(r"(const byCid = new Map[\s\S]*?function evalCustomGroup\(members\) \{[\s\S]*?\n  \})", rendered)
            self.assertIsNotNone(m_data)
            self.assertIsNotNone(m_fn)
            data_json = m_data.group(1) if m_data else "{}"
            js_core = m_fn.group(1) if m_fn else ""
            all_cids = [n["cid"] for n in state["nodes"]]
            self.assertEqual(len(all_cids), 141)

            js_script = (
                f"const DATA = {data_json};\n"
                + js_core
                + "\n"
                + f"const CIDS = {json.dumps(all_cids)};\n"
                + "const out = [];\n"
                + "for (const a of CIDS) {\n"
                + "  for (const b of CIDS) {\n"
                + "    const r = analyzePair(a, b);\n"
                + "    out.push([r.status, r.paths || [], r.reversePaths || [], (r.reverseNonEntailments || []).length]);\n"
                + "  }\n"
                + "}\n"
                + "// 附加构造两条阻断路径分别命中不同互斥对，验证 allConf 去重并集\n"
                + "DATA.nodes.push(\n"
                + "  {cid:'h_syn_s',cat:'T',topo_depth:0,upstream_cids:[],inherited_hypotheses:[]},\n"
                + "  {cid:'h_syn_h1a',cat:'H',topo_depth:1,upstream_cids:['h_syn_s'],inherited_hypotheses:['h_syn_h1a']},\n"
                + "  {cid:'h_syn_h1b',cat:'H',topo_depth:2,upstream_cids:['h_syn_s','h_syn_h1a'],inherited_hypotheses:['h_syn_h1a','h_syn_h1b']},\n"
                + "  {cid:'h_syn_h2a',cat:'H',topo_depth:1,upstream_cids:['h_syn_s'],inherited_hypotheses:['h_syn_h2a']},\n"
                + "  {cid:'h_syn_h2b',cat:'H',topo_depth:2,upstream_cids:['h_syn_s','h_syn_h2a'],inherited_hypotheses:['h_syn_h2a','h_syn_h2b']},\n"
                + "  {cid:'h_syn_t',cat:'T',topo_depth:3,upstream_cids:['h_syn_s','h_syn_h1a','h_syn_h1b','h_syn_h2a','h_syn_h2b'],inherited_hypotheses:[]}\n"
                + ");\n"
                + "for (const n of DATA.nodes.slice(-6)) { byCid.set(n.cid, n); adjLogicDown.set(n.cid, []); }\n"
                + "adjLogicDown.get('h_syn_s').push('h_syn_h1a', 'h_syn_h2a');\n"
                + "adjLogicDown.get('h_syn_h1a').push('h_syn_h1b');\n"
                + "adjLogicDown.get('h_syn_h1b').push('h_syn_t');\n"
                + "adjLogicDown.get('h_syn_h2a').push('h_syn_h2b');\n"
                + "adjLogicDown.get('h_syn_h2b').push('h_syn_t');\n"
                + "DATA.mutex_hypotheses.push({cid_a:'h_syn_h1a',cid_b:'h_syn_h1b'},{cid_a:'h_syn_h2a',cid_b:'h_syn_h2b'});\n"
                + "const synRes = analyzePair('h_syn_s', 'h_syn_t');\n"
                + "console.log(JSON.stringify({pairs: out, syn_conf: (synRes.conflicts || []).map(c => c.cid_a + '|' + c.cid_b)}));\n"
            )
            node_proc = subprocess.run(
                [node_exe, "-"], input=js_script, capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(node_proc.returncode, 0, node_proc.stdout + node_proc.stderr)
            parsed_js = json.loads(node_proc.stdout)
            self.assertEqual(
                set(parsed_js["syn_conf"]),
                {"h_syn_h1a|h_syn_h1b", "h_syn_h2a|h_syn_h2b"},
                parsed_js["syn_conf"],
            )
            js_rows = parsed_js["pairs"]
            self.assertEqual(len(js_rows), 19881)
            idx = 0
            for a_cid in all_cids:
                for b_cid in all_cids:
                    prow = lexicon_engine.analyze_pair_paths(state, a_cid, b_cid)
                    jst, jpaths, jrev, jrev_ne = js_rows[idx]
                    idx += 1
                    self.assertEqual(
                        (
                            prow["status"],
                            [p["nodes"] for p in prow["consistent_paths"]],
                            [p["nodes"] for p in prow["reverse_paths"]],
                            len(prow["reverse_non_entailments"]),
                        ),
                        (jst, jpaths, jrev, jrev_ne),
                        f"{a_cid}->{b_cid}",
                    )

    def test_stage2b_lexicon_auditors_and_panorama_cli_contracts(self) -> None:
        """覆盖 AX-BP-P1-03..09、AX-BP-P2-01..03 与 AX-HOOK-2/3 的词表、文稿、案例、活档案与全景 CLI 回归。"""
        from unittest import mock

        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"], state["errors"])

        # 1. AX-BP-P1-04 & AX-HOOK-2/3: 7 项纯逻辑见证与 WITNESS_DECL_FACETS 1:1 校验
        self.assertEqual(len(lexicon_engine.LOGIC_ROOT_WITNESS_DECLS), 7)
        self.assertIn(
            "CaeAxioms.Witnesses.necessary_only_branch_countermodel_witness",
            lexicon_engine.LOGIC_ROOT_WITNESS_DECLS,
        )
        for vv_wit in (
            "CaeAxioms.Witnesses.scalar_sum_obs_collapses_component_fiber",
            "CaeAxioms.Witnesses.product_slice_extrapolation_orthogonal_unidentifiable_witness",
        ):
            self.assertEqual(lexicon_engine.WITNESS_DECL_FACETS.get(vv_wit), "carrier_poly_vv")
            self.assertNotIn(vv_wit, lexicon_engine.LOGIC_ROOT_WITNESS_DECLS)

        with mock.patch.dict(lexicon_engine.WITNESS_DECL_FACETS, {"CaeAxioms.Witnesses.StaleGhost": "algebra_operator"}):
            w_res = lexicon_engine.verify_lean_dependency_alignment(
                LEXICON_DIR,
                {"mode": "audit-batch", "ok": True, "modules": [{"module": "GeneratedLexicon", "decl_used_constants": {}}]},
                lean_dir=LEAN_DIR,
            )
            self.assertIn("STALE_WITNESS_FACET", {e["code"] for e in w_res["errors"]}, w_res["errors"])

        # 2. AX-BP-P1-03: audit_document 围栏/行内代码/货币符号 $10..$20 防遮蔽与跨句否定隔离
        with tempfile.TemporaryDirectory(prefix="test-s2b-doc-") as tmp:
            td = Path(tmp).resolve()
            doc_p = td / "currency_and_neg.md"
            doc_text = (
                "````markdown\r\n"
                "围栏内忽略显然与动态时空度规曲率响应假设\r\n"
                "`````\r\n"
                "行内代码 `显然动态时空度规曲率响应假设` 同样忽略。\r\n"
                "本文预算 $10引入动态时空度规曲率响应假设与无源刚性平直时空背景假设，并且显然共计$20。\r\n"
                "前句并不涉及该前提。因此可直接由线性近似推出动态时空度规曲率响应假设。\r\n"
            )
            doc_p.write_bytes(doc_text.encode("utf-8"))
            lock_p = td / "currency_and_neg.lexlock.json"
            lock_p.write_text(
                json.dumps({
                    "doc_sha256": hashlib.sha256(doc_p.read_bytes()).hexdigest(),
                    "scope": {"hypotheses": [], "params": {}},
                    "bindings": [],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            aud_res = lexicon_engine.audit_document(LEXICON_DIR, doc_p, lock_p)
            self.assertFalse(aud_res["ok"])
            aud_codes = {v["code"] for v in aud_res["violations"]}
            self.assertIn("CHAIN_HYPOTHESIS_CONTRADICTION", aud_codes, aud_res["violations"])
            self.assertIn("UNDECLARED_HYPOTHESIS", aud_codes, aud_res["violations"])
            self.assertIn("BANNED_DEGREE_MODIFIER", aud_codes, aud_res["violations"])
            self.assertIn("ILLEGAL_HYPOTHESIS_DERIVATION", aud_codes, aud_res["violations"])

            # 3. AX-BP-P1-05 & AX-BP-P1-06: 四段 Struct.field、驼峰标识符校验与零回显脱敏
            refs_copy = td / "refs"
            shutil.copytree(SKILL_ROOT / "references", refs_copy)
            ref01 = sorted(refs_copy.glob("*.md"))[0]
            base_ref01 = ref01.read_text(encoding="utf-8")
            ref01.write_text(base_ref01 + "\n合法四段字段 `CaeAxioms.Core.OrderedValueDomain.le`。\n", encoding="utf-8")
            self.assertTrue(lexicon_engine.verify_reference_manuals(refs_copy, LEXICON_DIR, LEAN_DIR)["ok"])

            ref01.write_text(
                base_ref01
                + "\n非法字段 `CaeAxioms.Core.OrderedValueDomain.noSuchField`、"
                + "`CaeAxioms.Core.forall_domain_antitone.le` 与未知驼峰 `unknownCamelHelper`。\n",
                encoding="utf-8",
            )
            bad_ref = lexicon_engine.verify_reference_manuals(refs_copy, LEXICON_DIR, LEAN_DIR)
            self.assertFalse(bad_ref["ok"])
            bad_syms = {e.get("symbol") for e in bad_ref["errors"] if e.get("code") == "REFERENCE_UNKNOWN_LEAN_SYMBOL"}
            self.assertIn("CaeAxioms.Core.OrderedValueDomain.noSuchField", bad_syms, bad_ref["errors"])
            self.assertIn("CaeAxioms.Core.forall_domain_antitone.le", bad_syms, bad_ref["errors"])
            self.assertIn("unknownCamelHelper", bad_syms, bad_ref["errors"])

            deny_f = td / "deny.json"
            deny_f.write_text(json.dumps({"regex_patterns": [r"SECRET-PAT-\d+"]}), encoding="utf-8")
            sample_email = "researcher" + "@lab.invalid"
            rhits = lexicon_engine.verify_redaction(f"联系 {sample_email}，内部号 SECRET-PAT-42", deny_f)
            email_hit = next(h for h in rhits if h["code"] == "REDACTION_EMAIL")
            self.assertNotIn("match", email_hit)
            self.assertEqual(email_hit["match_len"], len(sample_email))
            rx_hit = next(h for h in rhits if h["code"] == "REDACTION_DENYLIST_REGEX")
            self.assertNotIn("pattern", rx_hit)
            self.assertEqual(rx_hit["pattern_index"], 0)
            self.assertGreater(rx_hit["pattern_len"], 0)

            # 4. AX-BP-P1-07, P1-08 & P2-02: GFM 表格数学竖线、链接目标退役批次、第一节单次告警与盘符相对路径阻断
            proj = td / "proj"
            (proj / "docs" / "BATCH-2026-11-OLD").mkdir(parents=True)
            (proj / "docs" / "spec.md").write_text("ok\n", encoding="utf-8")
            (proj / "docs" / "BATCH-2026-11-OLD" / "out.md").write_text("old\n", encoding="utf-8")
            (proj / ".cae").mkdir()
            anc_p = proj / ".cae" / "project_anchors.md"
            anc_p.write_text(
                _make_valid_anchor_text(
                    sec2=(
                        "- 现役批次：`BATCH-2026-12-A`，规范见 [课题规范](../docs/spec.md)。\n\n"
                        "| 指标表达式 | 阈值说明 |\n"
                        "| --- | --- |\n"
                        "| 能量模 $|u| \\le 1$ 与 `a|b` 及转义 \\| | 一致有界 |\n"
                    ),
                ),
                encoding="utf-8",
            )
            anc_ok = lexicon_engine.audit_project_anchors(anc_p, proj, LEXICON_DIR)
            self.assertTrue(anc_ok["ok"], anc_ok["violations"])

            anc_p.write_text(
                _make_valid_anchor_text(
                    sec1="- 代码围栏与行号测试 solver.py:42\n```python\nx = 1\n```",
                    sec2=(
                        "- 现役批次：`BATCH-2026-12-A`，混引退役链接 [报告](../docs/BATCH-2026-11-OLD/out.md)、"
                        "[盘符相对](C:foo.md) 与 [双编码](%252e%252e/docs/spec.md)。"
                    ),
                    sec4="- [已否决] 退役批次 `BATCH-2026-11-OLD`：旧结果见 [记录](../docs/spec.md)。",
                ),
                encoding="utf-8",
            )
            anc_bad = lexicon_engine.audit_project_anchors(anc_p, proj, LEXICON_DIR)
            self.assertFalse(anc_bad["ok"])
            v_list = anc_bad["violations"]
            self.assertEqual(
                sum(1 for v in v_list if v["code"] == "ANCHOR_SEC1_CLI_COMMAND" and v.get("detail") == "fenced_code_in_sec1"),
                1,
                v_list,
            )
            self.assertEqual(
                sum(1 for v in v_list if v["code"] == "ANCHOR_SEC1_CODE_LINE_CITATION"),
                1,
                v_list,
            )
            self.assertIn("ANCHOR_SEC2_MIXES_RETIRED_BATCH", {v["code"] for v in v_list}, v_list)
            non_rel_targets = {v.get("target") for v in v_list if v["code"] == "ANCHOR_SEC2_NON_RELATIVE_LINK"}
            self.assertIn("C:foo.md", non_rel_targets, v_list)
            self.assertIn("%252e%252e/docs/spec.md", non_rel_targets, v_list)

            # 5. AX-BP-P1-09, P2-01 & P2-03: INVALID_GRAMMAR_CORE、export-panorama 结构化错误、payload 复用、UID 隔离目录与 audit-lean 路径校验
            bad_lex = td / "bad_lex"
            bad_lex.mkdir()
            (bad_lex / "grammar_core.json").write_text("{corrupt-json", encoding="utf-8")
            bad_g_res = lexicon_engine.verify_lexicon(bad_lex)
            self.assertFalse(bad_g_res["ok"])
            self.assertEqual(bad_g_res["errors"][0]["code"], "INVALID_GRAMMAR_CORE")

            lex_p2 = td / "lex_p2"
            shutil.copytree(LEXICON_DIR, lex_p2)
            crows = [json.loads(ln) for ln in (lex_p2 / "concepts.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
            crows[0]["facets"] = []
            crows[0]["throughlines"] = []
            (lex_p2 / "concepts.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in crows) + "\n", encoding="utf-8"
            )
            g2 = json.loads((lex_p2 / "grammar_core.json").read_text(encoding="utf-8"))
            g2["epistemic_gaps"][0]["alternative_cid"] = g2["epistemic_gaps"][0]["from_cid"]
            (lex_p2 / "grammar_core.json").write_text(json.dumps(g2, ensure_ascii=False), encoding="utf-8")
            p2_res = lexicon_engine.verify_lexicon(lex_p2)
            p2_codes = {e["code"] for e in p2_res["errors"]}
            self.assertIn("INVALID_FACETS", p2_codes, p2_res["errors"])
            self.assertIn("INVALID_THROUGHLINES", p2_codes, p2_res["errors"])
            self.assertIn("EPISTEMIC_GAP_SELF_ALTERNATIVE", p2_codes, p2_res["errors"])

            pre_payload = panorama.build_panorama_payload(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
            with mock.patch.object(panorama, "build_panorama_payload", side_effect=AssertionError("should not rebuild")):
                h_once = panorama.render_panorama_html(LEXICON_DIR, CASES_PATH, LEAN_DIR, payload=pre_payload)
                s_once = panorama.render_panorama_svg(LEXICON_DIR, CASES_PATH, LEAN_DIR, payload=pre_payload)
            self.assertIn("cae-axioms", h_once)
            self.assertIn("<svg", s_once)

            corrupt_html = td / "corrupt.html"
            corrupt_html.write_bytes(b"\xff\xfe\x80\x81")
            cli_path = str(REPO_ROOT / "runtime" / "axioms" / "cae_axioms.py")
            p_corrupt = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama", "--check", "--output", str(corrupt_html)],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_corrupt.returncode, 1, p_corrupt.stdout + p_corrupt.stderr)
            self.assertEqual(p_corrupt.stderr.strip(), "")
            self.assertFalse(json.loads(p_corrupt.stdout)["ok"])

            with mock.patch.object(cae_axioms, "detect_upstream_repo_root", return_value=None):
                fb_html = cae_axioms.default_panorama_output()
                fb_svg = cae_axioms.default_panorama_svg_output()
            expected_sub = f"cae-axioms-{os.getuid()}" if hasattr(os, "getuid") else "cae-axioms"
            self.assertEqual(fb_html.parent.name, expected_sub)
            self.assertEqual(fb_svg.parent.name, expected_sub)

            unsafe_unc = "\\\\" + "127.0.0.1\\share\\UnsafeTarget.lean"
            p_bad_tgt = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", cli_path, "audit-lean", "--target", f"ExtMod={unsafe_unc}"],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_bad_tgt.returncode, 1, p_bad_tgt.stdout + p_bad_tgt.stderr)
            self.assertFalse(json.loads(p_bad_tgt.stdout)["ok"])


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
            ctx4 = [
                {"var": "m1", "sort": "M"},
                {"var": "m2", "sort": "M"},
                {"var": "m3", "sort": "M"},
                {"var": "m4", "sort": "M"},
            ]
            f_fac = ["forall", "m", "M", None, ["iff", ["app", "T", [["var", "m"]]], ["app", "ST", [["app", "SP", [["var", "m"]]]]]]]
            f_quad = [
                "and",
                ["eq", ["app", "SP", [["var", "m1"]]], ["app", "SP", [["var", "m2"]]]],
                ["eq", ["app", "SP", [["var", "m3"]]], ["app", "SP", [["var", "m4"]]]],
                ["app", "ST", [["app", "SP", [["var", "m2"]]]]],
                ["not", ["app", "ST", [["app", "SP", [["var", "m4"]]]]]],
                ["app", "E", [["var", "m1"]]],
                ["not", ["app", "E", [["var", "m2"]]]],
                ["app", "E", [["var", "m3"]]],
                ["not", ["app", "E", [["var", "m4"]]]],
            ]
            f_not_pos = ["not", ["forall", "m", "M", None, ["imp", ["app", "E", [["var", "m"]]], ["app", "T", [["var", "m"]]]]]]
            f_not_neg = ["not", ["forall", "m", "M", None, ["imp", ["app", "E", [["var", "m"]]], ["not", ["app", "T", [["var", "m"]]]]]]]
            f_undet = ["and", f_not_pos, f_not_neg]
            ir_mixed = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "M"}, {"name": "Sem"}],
                "operators": [
                    {"name": "E", "params": [{"var": "m", "sort": "M"}], "ret_sort": "Prop"},
                    {"name": "T", "params": [{"var": "m", "sort": "M"}], "ret_sort": "Prop"},
                    {"name": "SP", "params": [{"var": "m", "sort": "M"}], "ret_sort": "Sem"},
                    {"name": "ST", "params": [{"var": "s", "sort": "Sem"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [
                    {"context": [], "formula": f_fac},
                    {"context": ctx4, "formula": f_quad},
                ],
                "steps": [
                    {"id": "p_fac", "context": [], "inputs": [], "output": f_fac, "source": "open_premise"},
                    {"id": "p_quad", "context": ctx4, "inputs": [], "output": f_quad, "source": "open_premise"},
                    {
                        "id": "s_core",
                        "context": ctx4,
                        "inputs": [f_fac, f_quad],
                        "output": f_undet,
                        "source": "object_proof",
                        "proof": {
                            "kind": "builtin_lean_theorem",
                            "theorem": "CaeAxioms.Core.carrier_erratum_not_refutes_target",
                            "lean_adapter": (
                                "fun hFac hQ => "
                                "({theorem} {sort:M} {sort:Sem} { "
                                "semProj := {op:SP}, hasErratum := {op:E}, semTruth := {op:ST}, targetHolds := {op:T}, "
                                "target_factors_sem := hFac, "
                                "mErrTrue := {var:m1}, mCleanTrue := {var:m2}, mErrFalse := {var:m3}, mCleanFalse := {var:m4}, "
                                "same_sem_true := hQ.1, same_sem_false := hQ.2.1, "
                                "sem_pos := hQ.2.2.1, sem_neg := hQ.2.2.2.1, quad_erratum := hQ.2.2.2.2 }).2.1"
                            ),
                        },
                        "input_steps": ["p_fac", "p_quad"],
                    },
                    {
                        "id": "s_elim",
                        "context": ctx4,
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

            # 4. 非退化 3 元 and_intro 与见证变元仅在目标语境/witness_term 出现的 exists_intro 均须编译达成 KERNEL_VERIFIED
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
                    {"context": [{"var": "x", "sort": "Elem"}], "formula": ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]]},
                    {"context": [{"var": "x", "sort": "Elem"}], "formula": ["imp", ["app", "P", [["var", "x"]]], ["app", "R", [["var", "x"]]]]},
                ],
                "steps": [
                    {"id": "p1", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "open_premise"},
                    {"id": "p2", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]], "source": "open_premise"},
                    {"id": "p3", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["imp", ["app", "P", [["var", "x"]]], ["app", "R", [["var", "x"]]]], "source": "open_premise"},
                    {
                        "id": "s_q",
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
                        "id": "s_r",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [
                            ["app", "P", [["var", "x"]]],
                            ["imp", ["app", "P", [["var", "x"]]], ["app", "R", [["var", "x"]]]],
                        ],
                        "output": ["app", "R", [["var", "x"]]],
                        "source": "standard_sig",
                        "rule": "modus_ponens",
                        "input_steps": ["p1", "p3"],
                    },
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
                        "input_steps": ["p1", "s_q", "s_r"],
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

    def test_flat_11_module_dag_and_isolated_deployed_imports(self) -> None:
        import ast
        from unittest import mock
        from runtime.axioms import lean_registry, lexicon_core, sequent_ast

        axioms_dir = REPO_ROOT / "runtime" / "axioms"
        subdirs = [p.name for p in axioms_dir.iterdir() if p.is_dir() and p.name != "__pycache__"]
        self.assertEqual(subdirs, [])

        topo_order = (
            "lean_registry",
            "lexicon_core",
            "sequent_ast",
            "anchor_audit",
            "case_audit",
            "sequent_finite",
            "lexicon_engine",
            "sequent_lean",
            "panorama",
            "sequent_engine",
            "cae_axioms",
        )
        topo_idx = {stem: idx for idx, stem in enumerate(topo_order)}
        actual_stems = sorted(p.stem for p in axioms_dir.glob("*.py") if p.name != "__init__.py")
        self.assertEqual(actual_stems, sorted(topo_order))

        strip_defs: list[str] = []
        for stem in topo_order:
            py_file = axioms_dir / f"{stem}.py"
            src = py_file.read_text(encoding="utf-8")
            self.assertNotIn("\r", src, f"{py_file.name} 必须保持 LF 行尾")
            header_lines = [ln for ln in src.splitlines()[:4] if not ln.startswith("#!")]
            self.assertEqual(header_lines[0], "# Copyright 2026 Xinyu Li (Xinyu-Li-1997)", py_file.name)
            self.assertEqual(header_lines[1], "# SPDX-License-Identifier: Apache-2.0", py_file.name)
            self.assertIn("sys.dont_write_bytecode = True", src, py_file.name)
            self.assertIn('except ModuleNotFoundError as _exc:', src, py_file.name)
            self.assertIn('.startswith("runtime.")', src, py_file.name)

            tree = ast.parse(src, filename=str(py_file))
            self.assertTrue((ast.get_docstring(tree) or "").strip(), f"{py_file.name} 缺少模块文档字符串")
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and node.name == "_strip_lean_comments_and_strings":
                    strip_defs.append(stem)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module == "runtime.axioms":
                    for alias in node.names:
                        self.assertIn(alias.name, topo_idx, f"{stem} 导入未知同层模块 {alias.name}")
                        self.assertLess(
                            topo_idx[alias.name],
                            topo_idx[stem],
                            f"{stem} -> {alias.name} 违反 11 模块单向无环拓扑序",
                        )

        self.assertEqual(strip_defs, ["lean_registry"])

        for pass_fn in (
            "_validate_nodes_schema_and_cid",
            "_validate_node_lean_sig",
            "_validate_nodes_semantics_and_defs",
            "_build_surface_index_and_polysemy",
            "_build_dep_graph_and_topo_depths",
            "_validate_mutex_and_compute_closures",
            "_validate_epistemic_gaps_and_non_entailments",
            "_validate_g1_tokens_and_core_ref_deps",
        ):
            self.assertTrue(callable(getattr(lexicon_core, pass_fn, None)), pass_fn)

        # 确认仓库模式下不存在双实例 SequentError 分裂
        self.assertIs(sequent_engine.SequentError, sequent_ast.SequentError)
        self.assertNotIn("sequent_ast", sys.modules)

        # 确认 unittest.mock.patch.dict(lexicon_engine.CORE_DECL_FACETS, ...) 在跨模块调用中生效
        fake_decl = "CaeAxioms.Core.SyntheticPatchCheckDecl"
        with mock.patch.dict(lexicon_engine.CORE_DECL_FACETS, {fake_decl: "algebra_operator"}):
            self.assertEqual(lean_registry._resolve_theorem_facet(fake_decl, {}), "algebra_operator")
            fake_report = {
                "modules": [
                    {
                        "module": "GeneratedLexicon",
                        "decl_used_constants": {
                            (
                                f"CaeAxioms.Generated.Concept_{n['cid'].replace('-', '_')}"
                                if n["cat"] in ("P", "D")
                                else (
                                    f"CaeAxioms.Generated.Hyp_{n['cid'].replace('-', '_')}"
                                    if n["cat"] == "H"
                                    else f"CaeAxioms.Generated.thm_{n['cid'].replace('-', '_')}"
                                )
                            ): list((n.get("lean_sig") or {}).get("core_refs") or [])
                            for n in lexicon_engine.load_concepts_raw(LEXICON_DIR)
                        },
                    }
                ]
            }
            align_res = lexicon_engine.verify_lean_dependency_alignment(LEXICON_DIR, fake_report, lean_dir=LEAN_DIR)
            stale_hits = [
                e for e in align_res.get("errors", [])
                if e.get("code") == "STALE_CORE_FACET" and e.get("decl") == fake_decl
            ]
            self.assertEqual(len(stale_hits), 1, align_res)

        # 在仓库外独立临时目录以 python -I -B -X utf8 模拟已部署平铺 scripts/ 目录运行
        with tempfile.TemporaryDirectory(prefix="cae-axioms-flat-deploy-") as tmp:
            troot = Path(tmp).resolve()
            scripts_dir = troot / "scripts"
            scripts_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / "runtime" / "l0_core" / "core.py", scripts_dir / "core.py")
            for stem in topo_order:
                shutil.copy2(axioms_dir / f"{stem}.py", scripts_dir / f"{stem}.py")
            for asset_dir in ("lexicon", "cases", "lean", "references"):
                shutil.copytree(SKILL_ROOT / asset_dir, troot / asset_dir)

            for subcmd in (["verify"], ["check-ir", "--self-test"]):
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", "-X", "utf8", str(scripts_dir / "cae_axioms.py"), *subcmd],
                    cwd=str(troot),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=60,
                )
                self.assertEqual(proc.returncode, 0, f"{subcmd} stderr={proc.stderr}\nstdout={proc.stdout}")
                payload = json.loads(proc.stdout)
                self.assertTrue(payload.get("ok"), payload)

            self.assertEqual(list(troot.rglob("__pycache__")), [])

    def test_stage2b_sequent_adapter_vacuity_carrier_and_dag_compiler(self) -> None:
        """覆盖 AX-BP-P0-01..03、AX-BP-P1-01..02 与 AX-BP-P2-04 的适配器加固、德摩根空真阻断、算术泄漏拦截与四类 DAG 编译回归。"""
        from runtime.axioms import sequent_ast, sequent_finite, sequent_lean

        # 1. AX-BP-P0-01: lean_adapter 撇号变元放行，多声明/字符串/书名号/丢弃 lambda/未知占位符均被拒绝
        ok_rendered = sequent_lean._validate_and_render_lean_adapter(
            "fun h => {theorem} {sort:S} {op:P} {var:x'} h",
            theorem="CaeAxioms.Core.forall_domain_antitone",
            sort_names={"S": "s0"},
            operator_names={"P": "op0"},
            def_names={},
            variable_names={"x'": "v0"},
        )
        self.assertIn("_root_.CaeAxioms.Core.forall_domain_antitone", ok_rendered)

        for bad_adapter in (
            "trivial\nexample : True := trivial",
            '"{theorem}"',
            "«{theorem}»",
            "let _ := {theorem}; trivial",
            "(fun _ => trivial) {theorem}",
            "fun _ => {theorem}",
            "fun h => {theorem} {unknown:x} h",
        ):
            with self.assertRaises(sequent_ast.SequentError, msg=bad_adapter):
                sequent_lean._validate_and_render_lean_adapter(
                    bad_adapter,
                    theorem="CaeAxioms.Core.forall_domain_antitone",
                    sort_names={"S": "s0"},
                    operator_names={"P": "op0"},
                    def_names={},
                    variable_names={"x": "v0"},
                )

        # 2. AX-BP-P0-03: FiniteModel 德摩根空论域空真检测、前提顺序交换不变性与非空真析取不污染
        raw_fm = {
            "domains": {"S": ["a", "b"]},
            "operators": {
                "G": {"table": [{"args": ["a"], "value": False}, {"args": ["b"], "value": False}]},
                "Q": {"table": [{"args": ["a"], "value": False}, {"args": ["b"], "value": False}]},
                "A": {"table": [{"args": ["a"], "value": False}, {"args": ["b"], "value": True}]},
                "R": {"table": [{"args": ["a"], "value": True}, {"args": ["b"], "value": True}]},
            },
        }
        ops_spec = {
            k: {"arg_sorts": ["S"], "ret_sort": "Prop", "param_vars": ["u"], "expanded_domain_conditions": []}
            for k in ("G", "Q", "A", "R")
        }
        fm = sequent_finite.FiniteModel(raw_fm, sorts=["S"], operators=ops_spec)
        demorgan_vac = ["not", ["exists", "y", "S", ["app", "G", [["var", "y"]]], ["not", ["app", "Q", [["var", "y"]]]]]]
        self.assertEqual(fm.evaluate_with_vacuity(demorgan_vac, {"x": "a"}), (True, True))

        vac_forall = ["forall", "y", "S", ["app", "G", [["var", "y"]]], ["app", "Q", [["var", "y"]]]]
        disj_expr = ["or", ["not", vac_forall], ["app", "R", [["var", "x"]]]]
        self.assertEqual(fm.evaluate_with_vacuity(disj_expr, {"x": "a"}), (True, False))

        raw_fm2 = {
            "domains": {"S": ["a", "b"]},
            "operators": {
                "G2": {
                    "table": [
                        {"args": ["a", "a"], "value": False},
                        {"args": ["a", "b"], "value": False},
                        {"args": ["b", "a"], "value": True},
                        {"args": ["b", "b"], "value": False},
                    ]
                },
                "Q": {"table": [{"args": ["a"], "value": True}, {"args": ["b"], "value": False}]},
                "A": {"table": [{"args": ["a"], "value": False}, {"args": ["b"], "value": True}]},
                "R": {"table": [{"args": ["a"], "value": True}, {"args": ["b"], "value": True}]},
            },
        }
        ops_spec2 = {
            "G2": {"arg_sorts": ["S", "S"], "ret_sort": "Prop", "param_vars": ["u", "v"], "expanded_domain_conditions": []},
            **{
                k: {"arg_sorts": ["S"], "ret_sort": "Prop", "param_vars": ["u"], "expanded_domain_conditions": []}
                for k in ("Q", "A", "R")
            },
        }
        cond_forall = ["forall", "y", "S", ["app", "G2", [["var", "x"], ["var", "y"]]], ["app", "Q", [["var", "y"]]]]
        rec_order_1 = {
            "sorts": ["S"],
            "operators": ops_spec2,
            "ctx": {"x": "S"},
            "in_exps": [["app", "A", [["var", "x"]]], cond_forall],
            "out_exp": ["app", "R", [["var", "x"]]],
        }
        rec_order_2 = {**rec_order_1, "in_exps": list(reversed(rec_order_1["in_exps"]))}
        ev1 = sequent_finite.evaluate_finite_sequent(raw_fm2, rec_order_1, exhaustive=True)
        ev2 = sequent_finite.evaluate_finite_sequent(raw_fm2, rec_order_2, exhaustive=True)
        self.assertEqual((ev1["sequent_holds"], ev1["vacuous"]), (True, False), ev1)
        self.assertEqual((ev2["sequent_holds"], ev2["vacuous"]), (True, False), ev2)

        ir_demorgan = {
            "schema": "typed_sequent_dag_ir_v1",
            "logic_root_only": True,
            "sorts": [{"name": "S"}],
            "operators": [
                {"name": "G", "params": [{"var": "u", "sort": "S"}], "ret_sort": "Prop"},
                {"name": "Q", "params": [{"var": "u", "sort": "S"}], "ret_sort": "Prop"},
            ],
            "claimed_premises": [{"context": [], "formula": demorgan_vac}],
            "steps": [
                {"id": "s_vac", "context": [], "inputs": [], "output": demorgan_vac, "source": "open_premise"},
            ],
            "target_step_id": "s_vac",
            "finite_model": {
                "domains": {"S": ["a"]},
                "operators": {
                    "G": {"table": [{"args": ["a"], "value": False}]},
                    "Q": {"table": [{"args": ["a"], "value": False}]},
                },
            },
        }
        res_demorgan = sequent_engine.evaluate_sequent_ir(ir_demorgan, REPO_ROOT)
        self.assertNotEqual(res_demorgan.get("verdict"), "VERIFIED_IN_FINITE_MODEL", res_demorgan)
        self.assertTrue((res_demorgan.get("finite_target_check") or {}).get("vacuous"), res_demorgan)
        self.assertFalse((res_demorgan.get("finite_target_check") or {}).get("positive_verified"), res_demorgan)

        # 3. AX-BP-P2-04: export_faithfulness_packet 拒绝夹带未知顶层字段或 finite_model 非法子键
        with tempfile.TemporaryDirectory(prefix="test-s2b-seq-") as tmp:
            proj = Path(tmp).resolve()
            bad_ir_path = proj / "smuggled.ir.json"
            smuggled_ir = dict(self._base_mp_ir())
            smuggled_ir["finite_model"] = {"domains": {"Elem": ["a"]}, "operators": {}, "extra_secret": 123}
            bad_ir_path.write_text(json.dumps(smuggled_ir, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(sequent_ast.SequentError):
                sequent_engine.export_faithfulness_packet(bad_ir_path, proj, proj.parent / f"{proj.name}_pkt")

            # 4. AX-BP-P0-01/02 & AX-BP-P1-01/02: Lean 4.36.0 实机检验 example/书名号阻断、隐式字面量算术污染拦截及四类变量捕获与嵌套合取 DAG 编译
            lean_exe = cae_axioms.find_lean_executable()
            self.assertIsNotNone(lean_exe, "测试环境必须安装固定版本 Lean 4.36.0 编译器")

            def _lean_runner(*, run_lean: bool = False, extra_targets: list[tuple[str, Path]] | None = None) -> dict[str, object]:
                return cae_axioms.run_lean_kernel_audit(
                    LEAN_DIR, LEXICON_DIR, run_lean=run_lean, lean_cmd=lean_exe or "", extra_targets=extra_targets,
                )

            bad_ex_lean = proj / "BadExampleFile.lean"
            bad_ex_lean.write_text(
                "set_option autoImplicit false\n"
                "example : True := trivial\n"
                "theorem t_ok (S : Type) (P : S → Prop) (Q : S → Prop) (x : S) (hp : P x) (hpq : P x → Q x) : Q x := hpq hp\n",
                encoding="utf-8",
            )
            ir_bad_ex = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "S"}],
                "operators": [
                    {"name": "P", "params": [{"var": "x", "sort": "S"}], "ret_sort": "Prop"},
                    {"name": "Q", "params": [{"var": "x", "sort": "S"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [
                    {"context": [{"var": "x", "sort": "S"}], "formula": ["app", "P", [["var", "x"]]]},
                    {"context": [{"var": "x", "sort": "S"}], "formula": ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]]},
                ],
                "steps": [
                    {"id": "p1", "context": [{"var": "x", "sort": "S"}], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "open_premise"},
                    {"id": "p2", "context": [{"var": "x", "sort": "S"}], "inputs": [], "output": ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]], "source": "open_premise"},
                    {
                        "id": "s1",
                        "context": [{"var": "x", "sort": "S"}],
                        "inputs": [["app", "P", [["var", "x"]]], ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]]],
                        "output": ["app", "Q", [["var", "x"]]],
                        "source": "object_proof",
                        "input_steps": ["p1", "p2"],
                        "proof": {"kind": "lean_file", "file": "BadExampleFile.lean", "theorem": "t_ok"},
                    },
                ],
                "target_step_id": "s1",
            }
            res_bad_ex = sequent_engine.evaluate_sequent_ir(
                ir_bad_ex, proj, run_lean=False, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(res_bad_ex.get("error_code"), "INVALID_PROOF_FILE", res_bad_ex)

            stealth_nat = proj / "StealthNatLit.lean"
            stealth_nat.write_text(
                "universe u\n"
                "set_option autoImplicit false\n"
                "private def hiddenZeroEq : Prop := ((0 : _) = 0)\n"
                "theorem stealth_thm (S : Type u) (P : S → Prop) (Q : S → Prop) (x : S) (h : _root_.And (P x) (P x → Q x)) : Q x :=\n"
                "  (@And.intro hiddenZeroEq (Q x) rfl (h.2 h.1)).2\n",
                encoding="utf-8",
            )
            ir_stealth = json.loads(json.dumps(ir_bad_ex))
            ir_stealth["logic_root_only"] = True
            ir_stealth["steps"][2]["proof"] = {
                "kind": "lean_file",
                "file": "StealthNatLit.lean",
                "theorem": "stealth_thm",
            }
            res_stealth = sequent_engine.evaluate_sequent_ir(
                ir_stealth, proj, run_lean=True, lean_runner=_lean_runner, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertFalse(res_stealth["ok"], res_stealth)
            self.assertEqual(res_stealth.get("error_code"), "LOGIC_ROOT_CARRIER_LEAK", res_stealth)

            # 4a) AX-BP-P1-01 & P1-02: forall_intro 同名特征变元、跨步异类同名变元、多实例化 instantiations、保守函数 def_spec_intro 与右结合嵌套合取解包均达成 KERNEL_VERIFIED
            uniq_lean = proj / "UniqIdProof.lean"
            uniq_lean.write_text(
                "universe u\n"
                "set_option autoImplicit false\n"
                "theorem uniq_id (S1 : Type u) (x : S1) :\n"
                "    _root_.Exists (fun (value : S1) => _root_.And (_root_.Eq value x) "
                "(∀ (other : S1), _root_.Eq other x → (_root_.Eq other value))) :=\n"
                "  ⟨x, ⟨rfl, fun _ ho => ho⟩⟩\n",
                encoding="utf-8",
            )
            f_pq = ["and", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]]
            f_imp_r = ["imp", ["and", ["eq", ["var", "x"], ["var", "x"]], ["eq", ["var", "y"], ["var", "y"]]], ["app", "R", [["var", "y"]]]]
            f_imp_t = ["imp", ["eq", ["var", "y"], ["var", "y"]], ["app", "T", [["var", "y"]]]]
            f_all_s1 = ["forall", "z", "S1", None, ["eq", ["var", "z"], ["var", "z"]]]
            f_all_s2 = ["forall", "z", "S2", None, ["eq", ["var", "z"], ["var", "z"]]]
            f_imp_u = ["imp", ["and", f_all_s1, f_all_s2], ["app", "U", [["var", "x"]]]]
            ir_dag_all = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "S1"}, {"name": "S2"}],
                "operators": [
                    {"name": "P", "params": [{"var": "u", "sort": "S1"}], "ret_sort": "Prop"},
                    {"name": "Q", "params": [{"var": "u", "sort": "S1"}], "ret_sort": "Prop"},
                    {"name": "R", "params": [{"var": "u", "sort": "S1"}], "ret_sort": "Prop"},
                    {"name": "T", "params": [{"var": "u", "sort": "S1"}], "ret_sort": "Prop"},
                    {"name": "U", "params": [{"var": "u", "sort": "S1"}], "ret_sort": "Prop"},
                ],
                "definitions": [
                    {
                        "kind": "function",
                        "name": "idF",
                        "params": [{"var": "x", "sort": "S1"}],
                        "ret_sort": "S1",
                        "result_var": "r",
                        "spec_body": ["eq", ["var", "r"], ["var", "x"]],
                        "uniqueness_step_id": "u_id",
                    },
                ],
                "claimed_premises": [
                    {"context": [{"var": "x", "sort": "S1"}], "formula": f_pq},
                    {"context": [{"var": "x", "sort": "S1"}, {"var": "y", "sort": "S1"}], "formula": f_imp_r},
                    {"context": [{"var": "y", "sort": "S1"}], "formula": f_imp_t},
                    {"context": [{"var": "x", "sort": "S1"}], "formula": f_imp_u},
                ],
                "steps": [
                    {
                        "id": "u_id",
                        "context": [{"var": "x", "sort": "S1"}],
                        "inputs": [],
                        "output": ["exists_unique", "r", "S1", None, ["eq", ["var", "r"], ["var", "x"]]],
                        "source": "object_proof",
                        "proof": {"kind": "lean_file", "file": "UniqIdProof.lean", "theorem": "uniq_id"},
                    },
                    {
                        "id": "s_s1_refl",
                        "context": [{"var": "x", "sort": "S1"}],
                        "inputs": [],
                        "output": ["eq", ["var", "x"], ["var", "x"]],
                        "source": "standard_sig",
                        "rule": "eq_refl",
                    },
                    {
                        "id": "s_s1_all",
                        "context": [],
                        "inputs": [],
                        "output": ["forall", "z", "S1", None, ["eq", ["var", "z"], ["var", "z"]]],
                        "source": "standard_sig",
                        "rule": "forall_intro",
                        "input_steps": ["s_s1_refl"],
                    },
                    {
                        "id": "s_s2_refl",
                        "context": [{"var": "x", "sort": "S2"}],
                        "inputs": [],
                        "output": ["eq", ["var", "x"], ["var", "x"]],
                        "source": "standard_sig",
                        "rule": "eq_refl",
                    },
                    {
                        "id": "s_s2_all",
                        "context": [],
                        "inputs": [],
                        "output": ["forall", "z", "S2", None, ["eq", ["var", "z"], ["var", "z"]]],
                        "source": "standard_sig",
                        "rule": "forall_intro",
                        "input_steps": ["s_s2_refl"],
                    },
                    {"id": "p_pq", "context": [{"var": "x", "sort": "S1"}], "inputs": [], "output": f_pq, "source": "open_premise"},
                    {"id": "p_imp_r", "context": [{"var": "x", "sort": "S1"}, {"var": "y", "sort": "S1"}], "inputs": [], "output": f_imp_r, "source": "open_premise"},
                    {"id": "p_imp_t", "context": [{"var": "y", "sort": "S1"}], "inputs": [], "output": f_imp_t, "source": "open_premise"},
                    {
                        "id": "s_xx_yy",
                        "context": [{"var": "x", "sort": "S1"}, {"var": "y", "sort": "S1"}],
                        "inputs": [["eq", ["var", "x"], ["var", "x"]], ["eq", ["var", "y"], ["var", "y"]]],
                        "output": ["and", ["eq", ["var", "x"], ["var", "x"]], ["eq", ["var", "y"], ["var", "y"]]],
                        "source": "standard_sig",
                        "rule": "and_intro",
                        "input_steps": ["s_s1_refl", "s_s1_refl"],
                        "instantiations": [{"x": ["var", "x"]}, {"x": ["var", "y"]}],
                    },
                    {
                        "id": "s_ry",
                        "context": [{"var": "x", "sort": "S1"}, {"var": "y", "sort": "S1"}],
                        "inputs": [["and", ["eq", ["var", "x"], ["var", "x"]], ["eq", ["var", "y"], ["var", "y"]]], f_imp_r],
                        "output": ["app", "R", [["var", "y"]]],
                        "source": "standard_sig",
                        "rule": "modus_ponens",
                        "input_steps": ["s_xx_yy", "p_imp_r"],
                    },
                    {
                        "id": "s_def_y",
                        "context": [{"var": "x", "sort": "S1"}, {"var": "y", "sort": "S1"}],
                        "inputs": [],
                        "output": ["eq", ["app", "idF", [["var", "y"]]], ["var", "y"]],
                        "source": "standard_sig",
                        "rule": "def_spec_intro",
                        "def_name": "idF",
                        "def_args": [["var", "y"]],
                        "input_steps": ["u_id"],
                    },
                    {
                        "id": "s_def_sym",
                        "context": [{"var": "x", "sort": "S1"}, {"var": "y", "sort": "S1"}],
                        "inputs": [["eq", ["app", "idF", [["var", "y"]]], ["var", "y"]]],
                        "output": ["eq", ["var", "y"], ["app", "idF", [["var", "y"]]]],
                        "source": "standard_sig",
                        "rule": "eq_symm",
                        "input_steps": ["s_def_y"],
                    },
                    {
                        "id": "s_yy_from_def",
                        "context": [{"var": "x", "sort": "S1"}, {"var": "y", "sort": "S1"}],
                        "inputs": [["eq", ["var", "y"], ["app", "idF", [["var", "y"]]]], ["eq", ["app", "idF", [["var", "y"]]], ["var", "y"]]],
                        "output": ["eq", ["var", "y"], ["var", "y"]],
                        "source": "standard_sig",
                        "rule": "eq_trans",
                        "input_steps": ["s_def_sym", "s_def_y"],
                    },
                    {
                        "id": "s_ty",
                        "context": [{"var": "x", "sort": "S1"}, {"var": "y", "sort": "S1"}],
                        "inputs": [["eq", ["var", "y"], ["var", "y"]], f_imp_t],
                        "output": ["app", "T", [["var", "y"]]],
                        "source": "standard_sig",
                        "rule": "modus_ponens",
                        "input_steps": ["s_yy_from_def", "p_imp_t"],
                    },
                    {"id": "p_imp_u", "context": [{"var": "x", "sort": "S1"}], "inputs": [], "output": f_imp_u, "source": "open_premise"},
                    {
                        "id": "s_all_pair",
                        "context": [],
                        "inputs": [f_all_s1, f_all_s2],
                        "output": ["and", f_all_s1, f_all_s2],
                        "source": "standard_sig",
                        "rule": "and_intro",
                        "input_steps": ["s_s1_all", "s_s2_all"],
                    },
                    {
                        "id": "s_ux",
                        "context": [{"var": "x", "sort": "S1"}],
                        "inputs": [["and", f_all_s1, f_all_s2], f_imp_u],
                        "output": ["app", "U", [["var", "x"]]],
                        "source": "standard_sig",
                        "rule": "modus_ponens",
                        "input_steps": ["s_all_pair", "p_imp_u"],
                    },
                    {
                        "id": "s_target",
                        "context": [{"var": "x", "sort": "S1"}, {"var": "y", "sort": "S1"}],
                        "inputs": [
                            f_pq,
                            ["app", "R", [["var", "y"]]],
                            ["app", "T", [["var", "y"]]],
                            ["app", "U", [["var", "x"]]],
                        ],
                        "output": [
                            "and",
                            ["app", "P", [["var", "x"]]],
                            ["app", "Q", [["var", "x"]]],
                            ["app", "R", [["var", "y"]]],
                            ["app", "T", [["var", "y"]]],
                            ["app", "U", [["var", "x"]]],
                        ],
                        "source": "standard_sig",
                        "rule": "and_intro",
                        "input_steps": ["p_pq", "s_ry", "s_ty", "s_ux"],
                    },
                ],
                "target_step_id": "s_target",
            }
            res_dag_all = sequent_engine.evaluate_sequent_ir(
                ir_dag_all, proj, run_lean=True, lean_runner=_lean_runner, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertTrue(res_dag_all["ok"], res_dag_all)
            self.assertEqual(res_dag_all["verdict"], "KERNEL_VERIFIED", res_dag_all)

    def test_v650_14_sectors_three_tier_anti_backflow_and_pure_math_guards(self) -> None:
        import math
        from runtime.axioms import sequent_lean

        # 1. 14 扇区 1+5+6+2 四环几何对称性、预设按钮单源样式与四态新规则实测
        self.assertEqual(len(lexicon_engine.VALID_ACTIVE_FACETS), 14)
        self.assertIn("statistical_thermodynamics", lexicon_engine.VALID_ACTIVE_FACETS)
        self.assertEqual(len(lexicon_engine.PURE_MATH_CORE_FACETS), 4)
        self.assertEqual(len(lexicon_engine.PURE_MATH_FORBIDDEN_FACETS), 8)
        self.assertEqual(len(lexicon_engine.STAT_THERMO_FORBIDDEN_FACETS), 7)
        self.assertEqual(len(lexicon_engine.UPSTREAM_NON_CARRIER_FACETS), 12)
        self.assertEqual(set(panorama._FACET_ORDER), set(lexicon_engine.VALID_ACTIVE_FACETS))
        self.assertEqual(len(panorama._FACET_ORDER), 14)
        self.assertEqual(panorama._FACET_RING_POS[lexicon_engine.LOGIC_ROOT_FACET], (0.0, 0.0))
        ring_coords = set(panorama._FACET_RING_POS.values())
        self.assertEqual(ring_coords, {(-x, y) for x, y in ring_coords})
        f_list = list(panorama._FACET_ORDER)
        for idx_a, fa in enumerate(f_list):
            xa, ya = panorama._FACET_RING_POS[fa]
            self.assertLessEqual(math.hypot(xa, ya), 305.0, fa)
            for fb in f_list[idx_a + 1:]:
                xb, yb = panorama._FACET_RING_POS[fb]
                self.assertGreaterEqual(math.hypot(xa - xb, ya - yb), 90.0, (fa, fb))

        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"], state["errors"])
        by_name = {n["name_zh"]: n["cid"] for n in state["nodes"]}

        rendered_html = panorama.render_panorama_html(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
        self.assertIn('const pStatus = (analyzePair(pr.start_cid, pr.end_cid) || {}).status;', rendered_html)
        payload = panorama.build_panorama_payload(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
        presets_by_id = {p["id"]: p for p in payload["presets"]}
        self.assertEqual(
            lexicon_engine.analyze_pair_paths(
                state,
                presets_by_id["branch_b_stat_thermo_mutex"]["start_cid"],
                presets_by_id["branch_b_stat_thermo_mutex"]["end_cid"],
            )["status"],
            "CONTRADICTION_EXPLOSION",
        )
        self.assertEqual(
            lexicon_engine.analyze_pair_paths(
                state,
                presets_by_id["identifiable_discrepancy_nonentailment"]["start_cid"],
                presets_by_id["identifiable_discrepancy_nonentailment"]["end_cid"],
            )["status"],
            "PROVEN_NON_ENTAILMENT",
        )

        # 正向四环流向与双支线上游正交核验
        meas_cid = by_name["非负有限可加测度不交单调定理"]
        ens_hyp_cid = by_name["静态平衡统计系综正样本测度假设"]
        int_pot_cid = by_name["零阶齐次强度势保测剪切不变与凹熵对偶定理"]
        bal_hyp_cid = by_name["不交剖分控制体广延量可加平衡假设"]
        macro_hyp_cid = by_name["宏观正测度闭合连续框架相对完备价值取舍假设"]
        self.assertEqual(lexicon_engine.analyze_pair_paths(state, meas_cid, int_pot_cid)["status"], "CONSISTENT_MULTI_PATH")
        self.assertEqual(lexicon_engine.analyze_pair_paths(state, bal_hyp_cid, ens_hyp_cid)["status"], "UNPROVEN_NO_GRAPH_PATH")
        self.assertEqual(lexicon_engine.analyze_pair_paths(state, ens_hyp_cid, bal_hyp_cid)["status"], "UNPROVEN_NO_GRAPH_PATH")
        self.assertEqual(lexicon_engine.analyze_pair_paths(state, bal_hyp_cid, macro_hyp_cid)["status"], "CONSISTENT_MULTI_PATH")
        self.assertEqual(lexicon_engine.analyze_pair_paths(state, ens_hyp_cid, macro_hyp_cid)["status"], "CONSISTENT_MULTI_PATH")

        # 新增第 5、6 组互斥对、第 4 处认识论断口与第 4..6 处已证非蕴涵核验
        zero_meas_cid = by_name["零测度点态极限本构直接代入假设"]
        foliated_gal_cid = by_name["直积叶状伽利略时空度规假设"]
        gr_hyp_cid = by_name["动态时空度规曲率响应假设"]
        qm_hyp_cid = by_name["量子非对易投影测量反作用假设"]
        eos_hyp_cid = by_name["可测状态本构单值闭合假设"]
        ap_nonconf_cid = by_name["有限孔径与有限观测窗下未适定或混沌系统不可确认定理"]
        unif_conv_cid = by_name["索引族一致逆稳定收敛界定理"]
        err_bound_cid = by_name["近似解误差上界定理"]
        idemp_proj_cid = by_name["幂等线性投影零空间保持定理"]
        amort_cost_cid = by_name["多查询全周期摊销成本比较定理"]

        self.assertEqual(lexicon_engine.analyze_pair_paths(state, ens_hyp_cid, zero_meas_cid)["status"], "CONTRADICTION_EXPLOSION")
        self.assertEqual(lexicon_engine.analyze_pair_paths(state, foliated_gal_cid, gr_hyp_cid)["status"], "CONTRADICTION_EXPLOSION")
        gap4 = lexicon_engine.analyze_pair_paths(state, qm_hyp_cid, eos_hyp_cid)
        self.assertEqual(gap4["status"], "EPISTEMIC_INCOMPLETENESS_GAP")
        self.assertEqual(gap4["epistemic_gaps"][0]["alternative_cid"], macro_hyp_cid)
        for ne_from, ne_to in (
            (ap_nonconf_cid, unif_conv_cid),
            (err_bound_cid, unif_conv_cid),
            (idemp_proj_cid, amort_cost_cid),
        ):
            self.assertEqual(
                lexicon_engine.analyze_pair_paths(state, ne_from, ne_to)["status"],
                "PROVEN_NON_ENTAILMENT",
                (ne_from, ne_to),
            )

        # 2. 词表层纯数学零 H 双路径阻断、三级防倒灌负向矩阵与 [AX-B1] 重复规则 ID 拦截
        orig_rows = [json.loads(l) for l in (LEXICON_DIR / "concepts.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        template_t = next(r for r in orig_rows if r["name_zh"] == "加性基准平移差值不变与比值破缺定理")
        template_h = next(r for r in orig_rows if r["name_zh"] == "光滑有界变差零二次变差路径假设")
        smooth_qv_cid = by_name["光滑有界变差零二次变差路径假设"]

        with tempfile.TemporaryDirectory(prefix="test-v650-lex-") as tmp:
            tdir = Path(tmp).resolve()
            lex_sb = tdir / "lex"
            shutil.copytree(LEXICON_DIR, lex_sb)
            cpath = lex_sb / "concepts.jsonl"
            gpath = lex_sb / "grammar_core.json"

            def _eval_extra_node(mut_node: dict[str, object]) -> dict[str, object]:
                node_copy = json.loads(json.dumps(mut_node))
                node_copy["cid"] = lexicon_engine.compute_concept_cid(node_copy)
                cpath.write_text(
                    "\n".join(json.dumps(r, ensure_ascii=False) for r in [*orig_rows, node_copy]) + "\n",
                    encoding="utf-8",
                )
                return lexicon_engine.verify_lexicon(lex_sb)

            # 2a) 4 个纯数学核心扇区直接放入 cat="H" 均须触发 HYPOTHESIS_FORBIDDEN_IN_PURE_MATH
            for pm_facet in sorted(lexicon_engine.PURE_MATH_CORE_FACETS):
                bad_direct_h = json.loads(json.dumps(template_h))
                bad_direct_h["name_zh"] = f"非法纯数学直接假设_{pm_facet}"
                bad_direct_h["aliases"] = []
                bad_direct_h["facets"] = [pm_facet]
                bad_direct_h["lean_binding"] = f"hyp_illegal_pm_{pm_facet}"
                res_dh = _eval_extra_node(bad_direct_h)
                self.assertFalse(res_dh["ok"], pm_facet)
                self.assertIn("HYPOTHESIS_FORBIDDEN_IN_PURE_MATH", {e["code"] for e in res_dh["errors"]}, res_dh["errors"])

            # 2b) 纯数学核心扇区 cat="T" 经 measure_stochastic 间接继承 H 锥须触发 HYPOTHESIS_FORBIDDEN_IN_PURE_MATH
            bad_inh_h = json.loads(json.dumps(template_t))
            bad_inh_h["name_zh"] = "非法纯数学继承随机路径假设定理"
            bad_inh_h["aliases"] = []
            bad_inh_h["facets"] = ["functional_metric_space"]
            bad_inh_h["conditions"] = [smooth_qv_cid]
            bad_inh_h["def_zh"] = "当光滑有界变差零二次变差路径假设成立时，" + bad_inh_h["def_zh"]
            bad_inh_h["def_tokens"] = ["g4:当", smooth_qv_cid, "g4:成立时", *bad_inh_h["def_tokens"]]
            bad_inh_h["lean_binding"] = "thm_illegal_pm_inherited_hyp"
            res_ih = _eval_extra_node(bad_inh_h)
            self.assertFalse(res_ih["ok"])
            self.assertIn("HYPOTHESIS_FORBIDDEN_IN_PURE_MATH", {e["code"] for e in res_ih["errors"]}, res_ih["errors"])

            # 2c) 词表层三级防倒灌规则矩阵
            dae_cid = by_name["连续微分代数与偏微分方程残差系"]
            quad_thm_cid = by_name["同源有损表征多检验器不可分定理"]
            flux_thm_cid = by_name["相邻控制体界面通量抵消定理"]
            for src_facet, up_cid, up_name, exp_rule in (
                ("algebra_operator", int_pot_cid, "零阶齐次强度势保测剪切不变与凹熵对偶定理", "no_physical_or_carrier_to_pure_math"),
                ("statistical_thermodynamics", flux_thm_cid, "相邻控制体界面通量抵消定理", "orthogonal_stat_thermo_no_dynamical_backflow"),
                ("statistical_thermodynamics", dae_cid, "连续微分代数与偏微分方程残差系", "orthogonal_stat_thermo_no_dynamical_backflow"),
                ("continuous_dae_pde", quad_thm_cid, "同源有损表征多检验器不可分定理", "no_discrete_carrier_to_upstream_sectors"),
            ):
                bad_bf = json.loads(json.dumps(template_t))
                bad_bf["name_zh"] = f"非法倒灌测试节点_{src_facet}_{exp_rule}"
                bad_bf["aliases"] = []
                bad_bf["facets"] = [src_facet]
                bad_bf["conditions"] = [up_cid]
                bad_bf["def_zh"] = f"当{up_name}成立时，" + bad_bf["def_zh"]
                bad_bf["def_tokens"] = ["g4:当", up_cid, "g4:成立时", *bad_bf["def_tokens"]]
                bad_bf["lean_binding"] = f"thm_bad_bf_{src_facet}"
                res_bf = _eval_extra_node(bad_bf)
                self.assertFalse(res_bf["ok"], (src_facet, exp_rule))
                bf_rules = {e.get("rule_id") for e in res_bf["errors"] if e.get("code") == "ANTI_BACKFLOW_VIOLATION"}
                self.assertIn(exp_rule, bf_rules, res_bf["errors"])

            # 2d) [AX-B1] grammar_core.json 重复 anti_backflow_rules.id 必须被拒绝
            cpath.write_text((LEXICON_DIR / "concepts.jsonl").read_text(encoding="utf-8"), encoding="utf-8")
            g_obj = json.loads((LEXICON_DIR / "grammar_core.json").read_text(encoding="utf-8"))
            g_obj["anti_backflow_rules"].append(dict(g_obj["anti_backflow_rules"][0]))
            gpath.write_text(json.dumps(g_obj, ensure_ascii=False), encoding="utf-8")
            res_dup_rule = lexicon_engine.verify_lexicon(lex_sb)
            self.assertFalse(res_dup_rule["ok"])
            self.assertEqual(res_dup_rule["errors"][0]["code"], "INVALID_GRAMMAR_CORE")

            # 3. 内核层四环三级防倒灌与纯逻辑根见证依赖隔离矩阵
            gen_used_base: dict[str, list[str]] = {}
            for node in state["nodes"]:
                cat = node.get("cat")
                cid = node["cid"]
                dname = (
                    f"CaeAxioms.Generated.Concept_{cid}"
                    if cat in ("P", "D")
                    else (f"CaeAxioms.Generated.Hyp_{cid}" if cat == "H" else f"CaeAxioms.Generated.thm_{cid}")
                )
                gen_used_base[dname] = list((node.get("lean_sig") or {}).get("core_refs") or [])

            alg_gen_decl = f"CaeAxioms.Generated.thm_{by_name['加性基准平移差值不变与比值破缺定理']}"
            st_gen_decl = f"CaeAxioms.Generated.thm_{by_name['分相参考零点仿射平移强度差不变定理']}"
            lroot_wit_decl = sorted(lexicon_engine.LOGIC_ROOT_WITNESS_DECLS)[0]
            mut_gen_used = json.loads(json.dumps(gen_used_base))
            mut_gen_used[alg_gen_decl].append("CaeAxioms.Core.StaticEquilibriumEnsembleMeasureHyp")
            mut_gen_used[st_gen_decl].append("CaeAxioms.Core.PartitionedAdditiveBalanceHyp")

            fake_three_tier_report = {
                "modules": [
                    {
                        "module": "CoreSignatures",
                        "decl_used_constants": {
                            "CaeAxioms.Core.AdditiveCancelGroup": ["CaeAxioms.Core.StaticEquilibriumEnsembleMeasureHyp"],
                            "CaeAxioms.Core.HomogeneousConcaveEntropyDualSpec": ["CaeAxioms.Core.PartitionedAdditiveBalanceHyp"],
                            "CaeAxioms.Core.ContinuousDaePdeSystemSpec": ["CaeAxioms.Core.PositiveQuadratureCarrierHyp"],
                        },
                        "decl_used_arith_carriers": {},
                    },
                    {
                        "module": "GeneratedLexicon",
                        "decl_used_constants": mut_gen_used,
                        "decl_used_arith_carriers": {},
                    },
                    {
                        "module": "CaseWitnesses",
                        "decl_used_constants": {
                            lroot_wit_decl: ["CaeAxioms.Core.AbstractRegion"],
                        },
                        "decl_used_arith_carriers": {},
                    },
                ]
            }
            k_res = lexicon_engine.verify_lean_dependency_alignment(LEXICON_DIR, fake_three_tier_report, LEAN_DIR)
            self.assertFalse(k_res["ok"])
            core_bf_rules = {e.get("rule") for e in k_res["errors"] if e.get("code") == "CORE_ANTI_BACKFLOW_VIOLATION"}
            self.assertEqual(core_bf_rules, {"pure_math_anti_backflow", "stat_thermo_anti_backflow", "anti_backflow"}, k_res["errors"])
            gen_bf_rules = {e.get("rule") for e in k_res["errors"] if e.get("code") == "KERNEL_CORE_REF_FACET_VIOLATION"}
            self.assertIn("pure_math_anti_backflow", gen_bf_rules, k_res["errors"])
            self.assertIn("stat_thermo_anti_backflow", gen_bf_rules, k_res["errors"])
            self.assertIn("LOGIC_ROOT_WITNESS_DEPENDENCY_VIOLATION", {e.get("code") for e in k_res["errors"]}, k_res["errors"])

            # 4. sequent_lean pure_math_only 零假设外部扇区、多扇区与未登记符号阻断 + 新互斥爆炸 + 参考手册规则 ID 校验
            proj_dir = tdir / "proj"
            proj_dir.mkdir()
            base_pm_ir = {
                **self._base_mp_ir(),
                "logic_root_only": False,
                "pure_math_only": True,
            }
            for zero_hyp_outer_cid in (dae_cid, quad_thm_cid):
                r_outer_cid = sequent_engine.evaluate_sequent_ir(
                    {**base_pm_ir, "concept_cids": [zero_hyp_outer_cid]},
                    proj_dir, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
                )
                self.assertEqual(r_outer_cid["error_code"], "PURE_MATH_HYPOTHESIS_LEAK", r_outer_cid)

            ir_outer_thm = {
                "schema": "typed_sequent_dag_ir_v1",
                "pure_math_only": True,
                "sorts": [{"name": "Elem"}],
                "operators": [{"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"}],
                "claimed_premises": [{"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]}],
                "steps": [
                    {"id": "p1", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "open_premise"},
                    {
                        "id": "s1",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [["app", "P", [["var", "x"]]]],
                        "output": ["app", "P", [["var", "x"]]],
                        "source": "object_proof",
                        "input_steps": ["p1"],
                        "proof": {"kind": "builtin_lean_theorem", "theorem": "CaeAxioms.Core.same_repr_multi_checker_nonseparable"},
                    },
                ],
                "target_step_id": "s1",
            }
            r_outer_thm = sequent_engine.evaluate_sequent_ir(
                ir_outer_thm, proj_dir, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(r_outer_thm["error_code"], "PURE_MATH_HYPOTHESIS_LEAK", r_outer_thm)

            # 多扇区零假设符号（主扇区合法、次扇区禁区）与未登记 CaeAxioms.* 符号在 pure_math_only 下均须拒绝
            syn_cat = {"decl_all_facets": {"CaeAxioms.Generated.thm_h_000000000000": {"measure_stochastic", "continuous_dae_pde"}}}
            with self.assertRaises(sequent_engine.SequentError) as cm_mf:
                sequent_lean._enforce_policy_on_symbol(
                    "CaeAxioms.Generated.thm_h_000000000000",
                    "measure_stochastic",
                    set(),
                    "多扇区符号测试",
                    logic_root_only=False,
                    pure_math_only=True,
                    allowed_hypotheses=None,
                    referenced_facets=set(),
                    referenced_hyps=set(),
                    catalog=syn_cat,
                )
            self.assertEqual(cm_mf.exception.code, "PURE_MATH_HYPOTHESIS_LEAK")

            with self.assertRaises(sequent_engine.SequentError) as cm_unreg:
                sequent_lean._enforce_policy_on_symbol(
                    "CaeAxioms.Core.UnregisteredGhostHelper",
                    None,
                    set(),
                    "未登记符号测试",
                    logic_root_only=False,
                    pure_math_only=True,
                    allowed_hypotheses=None,
                    referenced_facets=set(),
                    referenced_hyps=set(),
                    catalog={"decl_all_facets": {}},
                )
            self.assertEqual(cm_unreg.exception.code, "PURE_MATH_HYPOTHESIS_LEAK")

            # 新增第 5、6 组互斥对在 check-ir 中触发 CHAIN_HYPOTHESIS_CONTRADICTION
            for hyp_a, hyp_b in ((ens_hyp_cid, zero_meas_cid), (foliated_gal_cid, gr_hyp_cid)):
                r_boom = sequent_engine.evaluate_sequent_ir(
                    {**self._base_mp_ir(), "logic_root_only": False, "concept_cids": [hyp_a, hyp_b]},
                    proj_dir, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
                )
                self.assertEqual(r_boom["error_code"], "CHAIN_HYPOTHESIS_CONTRADICTION", r_boom)

            # verify_reference_manuals 动态放行 grammar_core 防倒灌规则 ID，同时拦截伪造下划线符号
            refs_sb = tdir / "refs"
            shutil.copytree(SKILL_ROOT / "references", refs_sb)
            ref0 = sorted(refs_sb.glob("*.md"))[0]
            base_ref_txt = ref0.read_text(encoding="utf-8")
            ref0.write_text(
                base_ref_txt
                + "\n三级防倒灌规则：`no_physical_or_carrier_to_pure_math`、"
                + "`orthogonal_stat_thermo_no_dynamical_backflow`、`no_discrete_carrier_to_upstream_sectors`、"
                + "`pure_math_anti_backflow` 与 `stat_thermo_anti_backflow`。\n",
                encoding="utf-8",
            )
            self.assertTrue(lexicon_engine.verify_reference_manuals(refs_sb, LEXICON_DIR, LEAN_DIR)["ok"])
            ref0.write_text(base_ref_txt + "\n伪造符号 `nonexistent_fake_snake_thm`。\n", encoding="utf-8")
            bad_ref_res = lexicon_engine.verify_reference_manuals(refs_sb, LEXICON_DIR, LEAN_DIR)
            self.assertFalse(bad_ref_res["ok"])
            self.assertIn(
                "nonexistent_fake_snake_thm",
                {e.get("symbol") for e in bad_ref_res["errors"] if e.get("code") == "REFERENCE_UNKNOWN_LEAN_SYMBOL"},
            )

    def test_load_axiom_catalog_fails_closed_on_invalid_or_missing_lexicon(self) -> None:
        """_load_axiom_catalog 在 needs_catalog=True 且词表缺失或损坏时必须失效关闭抛出 LEXICON_INVALID。"""
        from runtime.axioms import sequent_lean

        with tempfile.TemporaryDirectory(prefix="test-catalog-failclosed-") as tmp:
            tdir = Path(tmp).resolve()
            empty_lex = tdir / "empty_lex"
            empty_lex.mkdir()
            broken_lex = tdir / "broken_lex"
            shutil.copytree(LEXICON_DIR, broken_lex)
            (broken_lex / "concepts.jsonl").write_text("{not-valid-json\n", encoding="utf-8")

            # 1) lexicon_dir is None
            with self.assertRaises(sequent_engine.SequentError) as cm_none:
                sequent_lean._load_axiom_catalog(LEAN_DIR, None)
            self.assertEqual(cm_none.exception.code, "LEXICON_INVALID")

            # 2) concepts.jsonl missing
            with self.assertRaises(sequent_engine.SequentError) as cm_miss:
                sequent_lean._load_axiom_catalog(LEAN_DIR, empty_lex)
            self.assertEqual(cm_miss.exception.code, "LEXICON_INVALID")

            # 3) concepts.jsonl corrupted (verify_lexicon fails or raises)
            with self.assertRaises(sequent_engine.SequentError) as cm_bad:
                sequent_lean._load_axiom_catalog(LEAN_DIR, broken_lex)
            self.assertEqual(cm_bad.exception.code, "LEXICON_INVALID")

            # 4) check-ir with broken lexicon and needs_catalog=True fails closed instead of silently bypassing mutex_hypotheses
            proj_dir = tdir / "proj"
            proj_dir.mkdir()
            res_ir = sequent_engine.evaluate_sequent_ir(
                {**self._base_mp_ir(), "logic_root_only": False, "concept_cids": []},
                proj_dir,
                lean_dir=LEAN_DIR,
                lexicon_dir=broken_lex,
            )
            self.assertFalse(res_ir["ok"], res_ir)
            self.assertEqual(res_ir["error_code"], "LEXICON_INVALID", res_ir)

    def test_r6_lexicon_backflow_banned_terms_primitive_and_shadowing_guards(self) -> None:
        """覆盖 R6 词表四环对称防倒灌、禁用词锚点扫描、P 类空定义、变元遮蔽与 ASCII 左边界分词回归。"""
        from runtime.axioms import lexicon_core

        # 1) 内核级跨扇区防倒灌对称覆盖 measure_stochastic 与 rational_mechanics
        self.assertEqual(
            lexicon_engine._classify_core_sector_backflow("measure_stochastic", "continuous_dae_pde"),
            "pure_math_anti_backflow",
        )
        self.assertEqual(
            lexicon_engine._classify_core_sector_backflow("rational_mechanics", "statistical_thermodynamics"),
            "rational_mech_anti_backflow",
        )

        # 2) ASCII 左边界：英文词尾后缀 'xset' 不得误匹配英文别名 'set'
        grammar = lexicon_core.load_grammar_core(LEXICON_DIR)
        dummy_node = {"params": [{"name": "S", "type_cid": "h_b5eb77056c71"}], "bound_vars": []}
        _, err_bad = lexicon_core.segment_definition("给定xset与S", dummy_node, {"set": "h_b5eb77056c71"}, grammar)
        self.assertIsNotNone(err_bad)
        self.assertIn("xset", err_bad or "")

        with tempfile.TemporaryDirectory(prefix="test-r6-lex-") as tmp:
            td = Path(tmp).resolve()
            lex_copy = td / "lex"
            shutil.copytree(LEXICON_DIR, lex_copy)
            c_path = lex_copy / "concepts.jsonl"
            g_path = lex_copy / "grammar_core.json"
            rows = [json.loads(ln) for ln in c_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            g_obj = json.loads(g_path.read_text(encoding="utf-8"))

            # 注入：P 类非空 bound_vars/unspecified、变元遮蔽 g1 逻辑词、measure_stochastic 混挂第 2 环、
            # rational_mechanics 混挂 statistical_thermodynamics、词表禁用词“锚点”与语法表禁用词“锚点”
            rows[0]["bound_vars"] = ["z"]
            rows[0]["unspecified"] = ["非法待定槽"]
            rows[7]["bound_vars"] = ["对任意"]
            rows[7]["disambiguation"] = "此处误写锚点禁用词"
            for r in rows:
                if r["facets"] == ["measure_stochastic"]:
                    r["facets"] = ["measure_stochastic", "continuous_dae_pde"]
                    break
            for r in rows:
                if "rational_mechanics" in r["facets"] and "statistical_thermodynamics" not in r["facets"] and "continuous_dae_pde" not in r["facets"]:
                    r["facets"] = list(r["facets"]) + ["statistical_thermodynamics"]
                    break
            c_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
            g_obj["epistemic_gaps"][0]["missing_bridge_zh"] = "误用上游锥锚点表述"
            g_path.write_text(json.dumps(g_obj, ensure_ascii=False) + "\n", encoding="utf-8")

            res = lexicon_engine.verify_lexicon(lex_copy)
            self.assertFalse(res["ok"])
            codes = {e["code"] for e in res["errors"]}
            for expected in (
                "PRIMITIVE_MUST_HAVE_EMPTY_DEF",
                "VAR_SHADOWS_LEXICON_TOKEN",
                "LEXICON_BANNED_TERM",
                "GRAMMAR_BANNED_TERM",
                "ANTI_BACKFLOW_VIOLATION",
            ):
                self.assertIn(expected, codes, res["errors"])
            rule_ids = {e.get("rule_id") for e in res["errors"] if e.get("code") == "ANTI_BACKFLOW_VIOLATION"}
            self.assertIn("no_physical_or_carrier_to_pure_math", rule_ids)
            self.assertIn("orthogonal_rational_mech_no_stat_thermo_backflow", rule_ids)

            # 案例库（含基线与 local）统一拦截禁用词“锚点”
            cases_copy = td / "cases"
            cases_copy.mkdir()
            c_rows = [json.loads(ln) for ln in CASES_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
            c_rows[0]["repair"] = "误含锚点术语"
            (cases_copy / "cases.jsonl").write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in c_rows) + "\n", encoding="utf-8"
            )
            local_case = json.loads(json.dumps(c_rows[1]))
            local_case["case_id"] = "CAE-LOC-0001"
            local_case["provenance"] = "本地案例误写锚点"
            (cases_copy / "cases.local.jsonl").write_text(json.dumps(local_case, ensure_ascii=False) + "\n", encoding="utf-8")
            cres = lexicon_engine.verify_cases(LEXICON_DIR, cases_copy / "cases.jsonl", LEAN_DIR, include_local=True)
            self.assertFalse(cres["ok"])
            banned_case_ids = {e.get("case_id") for e in cres["errors"] if e.get("code") == "CASE_BANNED_TERM"}
            self.assertIn(c_rows[0]["case_id"], banned_case_ids, cres["errors"])
            self.assertIn("CAE-LOC-0001", banned_case_ids, cres["errors"])

            # logic_upstream_cids 仅追逻辑依赖：仅经参数类型引用抽象点集区域的定理不得被误判为逻辑已连通
            lex_gap = td / "lex_gap"
            shutil.copytree(LEXICON_DIR, lex_gap)
            state_ok = lexicon_engine.verify_lexicon(lex_gap)
            by_name = {n["name_zh"]: n["cid"] for n in state_ok["nodes"]}
            reg_cid = by_name["抽象点集区域"]
            osc_cid = by_name["子集非负与覆盖振荡余项界定理"]
            self.assertIn(reg_cid, state_ok["closure"][osc_cid]["upstream_cids"])
            self.assertNotIn(reg_cid, state_ok["closure"][osc_cid]["logic_upstream_cids"])
            g_gap = json.loads((lex_gap / "grammar_core.json").read_text(encoding="utf-8"))
            g_gap["proven_non_entailments"].append({
                "from_cid": reg_cid,
                "to_cid": osc_cid,
                "title_zh": "参数载体至覆盖振荡定理非逻辑蕴涵测试",
                "missing_bridge_zh": "缺少采样非负与覆盖半径前提",
                "alternative_cid": by_name["全称量词论域反变性"],
            })
            (lex_gap / "grammar_core.json").write_text(json.dumps(g_gap, ensure_ascii=False) + "\n", encoding="utf-8")
            res_param_only = lexicon_engine.verify_lexicon(lex_gap)
            self.assertTrue(res_param_only["ok"], res_param_only["errors"])

    def test_r6_cli_check_failclosed_and_sequent_lean_isolation(self) -> None:
        """覆盖 R6 CLI --check 安全读取诊断、空路径失效关闭、slice limit 校验、eq_subst 应用项与多文件 section 隔离。"""
        from runtime.axioms import sequent_lean

        cli_path = str(REPO_ROOT / "runtime" / "axioms" / "cae_axioms.py")
        with tempfile.TemporaryDirectory(prefix="test-r6-cli-") as tmp:
            td = Path(tmp).resolve()

            # 1) export-lean --check 对缺失文件输出明确 reason
            miss_lean = td / "missing.lean"
            p_chk = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", cli_path, "export-lean", "--check", "--output", str(miss_lean)],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_chk.returncode, 1)
            self.assertEqual(json.loads(p_chk.stdout).get("reason"), "missing_file")

            # 2) slice limit < 1 在 API 与 CLI 均拒绝
            bad_slice = lexicon_engine.slice_lexicon(LEXICON_DIR, "守恒", CASES_PATH, limit=0)
            self.assertFalse(bad_slice["ok"])
            self.assertEqual(bad_slice["errors"][0]["code"], "INVALID_SLICE_LIMIT")
            p_sl = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", cli_path, "slice", "--query", "守恒", "--limit", "0"],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_sl.returncode, 2)

            # 3) verify-cases --lean-dir "" 回退默认 lean 目录，若默认 lean 缺失则失效关闭
            iso_skill = td / "iso_skill"
            shutil.copytree(LEXICON_DIR, iso_skill / "lexicon")
            shutil.copytree(SKILL_ROOT / "cases", iso_skill / "cases")
            p_vc_miss = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", cli_path, "verify-cases",
                 "--lexicon-dir", str(iso_skill / "lexicon"),
                 "--cases", str(iso_skill / "cases" / "cases.jsonl"),
                 "--lean-dir", ""],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_vc_miss.returncode, 1, p_vc_miss.stdout + p_vc_miss.stderr)

            # 4) audit-anchors 显式无效 --lexicon-dir 与损坏 grammar_core.json 报错而非静默放行
            proj = td / "proj_anc"
            (proj / "docs").mkdir(parents=True)
            (proj / "docs" / "spec.md").write_text("ok\n", encoding="utf-8")
            (proj / "docs" / "说明.md").write_text("ok\n", encoding="utf-8")
            (proj / ".cae").mkdir()
            anc_file = proj / ".cae" / "project_anchors.md"
            anc_file.write_text(_make_valid_anchor_text(), encoding="utf-8")
            r_no_lex = lexicon_engine.audit_project_anchors(anc_file, proj, td / "no_such_lex")
            self.assertFalse(r_no_lex["ok"])
            self.assertIn("ANCHOR_INVALID_LEXICON_DIR", {v["code"] for v in r_no_lex["violations"]})
            bad_lex = td / "bad_g_lex"
            bad_lex.mkdir()
            (bad_lex / "grammar_core.json").write_text("{corrupt", encoding="utf-8")
            r_bad_g = lexicon_engine.audit_project_anchors(anc_file, proj, bad_lex)
            self.assertFalse(r_bad_g["ok"])
            self.assertIn("ANCHOR_INVALID_GRAMMAR_CORE", {v["code"] for v in r_bad_g["violations"]})

            # 5) verify_column_articles / verify_reference_manuals 捕获坏 UTF-8 与缺失 Lean 源码结构化返回
            bad_col = td / "bad_col"
            bad_col.mkdir()
            for i in range(10):
                (bad_col / f"0{i}-art.md").write_bytes(b"\xff\xfe\x80")
            col_res = lexicon_engine.verify_column_articles(bad_col, LEXICON_DIR, CASES_PATH, LEAN_DIR)
            self.assertFalse(col_res["ok"])
            self.assertIn("COLUMN_FILE_READ_FAILED", {e["code"] for e in col_res["errors"]})

            bad_refs = td / "bad_refs"
            bad_refs.mkdir()
            (bad_refs / "01-bad.md").write_bytes(b"\xff\xfe\x80")
            ref_res = lexicon_engine.verify_reference_manuals(bad_refs, LEXICON_DIR, LEAN_DIR)
            self.assertFalse(ref_res["ok"])
            self.assertIn("REFERENCE_FILE_READ_FAILED", {e["code"] for e in ref_res["errors"]})
            ref_nolean = lexicon_engine.verify_reference_manuals(SKILL_ROOT / "references", LEXICON_DIR, td / "no_lean")
            self.assertFalse(ref_nolean["ok"])
            self.assertIn("MISSING_LEAN_DIR", {e["code"] for e in ref_nolean["errors"]})
            corrupt_lean = td / "corrupt_lean"
            corrupt_lean.mkdir()
            (corrupt_lean / "CoreSignatures.lean").write_bytes(b"\xff\xfe\x80")
            (corrupt_lean / "CaseWitnesses.lean").write_text("", encoding="utf-8")
            ref_badlean = lexicon_engine.verify_reference_manuals(SKILL_ROOT / "references", LEXICON_DIR, corrupt_lean)
            self.assertFalse(ref_badlean["ok"])
            self.assertIn("INVALID_LEAN_SOURCE", {e["code"] for e in ref_badlean["errors"]})

            # 6) _load_axiom_catalog 对缺失 CoreSignatures.lean 的显式 lean_dir 失效关闭
            empty_lean = td / "empty_lean"
            empty_lean.mkdir()
            with self.assertRaises(sequent_engine.SequentError) as cm_ld:
                sequent_lean._load_axiom_catalog(empty_lean, LEXICON_DIR)
            self.assertEqual(cm_ld.exception.code, "INVALID_LEAN_DIR")

            # 7) sequent_engine 在未声明 concept_cids 时仍由 object_proof 引用定理识别认识论断口诊断
            ir_gap_diag = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Elem"}],
                "operators": [{"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"}],
                "claimed_premises": [{"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]}],
                "steps": [
                    {"id": "p1", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "open_premise"},
                    {
                        "id": "s_gr",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [["app", "P", [["var", "x"]]]],
                        "output": ["app", "P", [["var", "x"]]],
                        "source": "object_proof",
                        "input_steps": ["p1"],
                        "proof": {"kind": "builtin_lean_theorem", "theorem": "CaeAxioms.Core.dynamical_metric_nonzero_source_departs_flat_bg"},
                    },
                    {
                        "id": "s_qm",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [["app", "P", [["var", "x"]]]],
                        "output": ["app", "P", [["var", "x"]]],
                        "source": "object_proof",
                        "input_steps": ["s_gr"],
                        "proof": {"kind": "builtin_lean_theorem", "theorem": "CaeAxioms.Core.quantum_projective_backaction_alters_trajectory"},
                    },
                ],
                "target_step_id": "s_qm",
            }
            r_gap_d = sequent_engine.evaluate_sequent_ir(ir_gap_diag, td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_gap_d["verdict"], "PREMISE_DEFICIT_DETERMINED", r_gap_d)
            self.assertGreaterEqual(len(r_gap_d["epistemic_gap_diagnostics"]), 1, r_gap_d)

            # 8) eq_subst 应用项 LHS 带类型 lambda + 双 lean_file 同名 universe u section 隔离真内核编译
            lean_exe = cae_axioms.find_lean_executable()
            self.assertIsNotNone(lean_exe)

            def _lean_runner(*, run_lean: bool = False, extra_targets: list[tuple[str, Path]] | None = None) -> dict[str, object]:
                return cae_axioms.run_lean_kernel_audit(
                    LEAN_DIR, LEXICON_DIR, run_lean=run_lean, lean_cmd=lean_exe or "", extra_targets=extra_targets,
                )

            lf1 = td / "ProofA.lean"
            lf2 = td / "ProofB.lean"
            lf1.write_text(
                "universe u\n"
                "set_option autoImplicit false\n"
                "theorem ext_mp_a (A : Type u) (d : A) (P : A → Prop) (Q : A → Prop)\n"
                "    (h : _root_.And (P d) (P d → Q d)) : Q d := h.2 h.1\n",
                encoding="utf-8",
            )
            lf2.write_text(
                "universe u\n"
                "set_option autoImplicit false\n"
                "theorem ext_mp_b (A : Type u) (d : A) (Q : A → Prop) (R : A → Prop)\n"
                "    (h : _root_.And (Q d) (Q d → R d)) : R d := h.2 h.1\n",
                encoding="utf-8",
            )
            f_fc = ["app", "F", [["app", "c", []]]]
            f_d = ["app", "d", []]
            f_p_fc = ["app", "P", [f_fc]]
            f_p_d = ["app", "P", [f_d]]
            f_q_d = ["app", "Q", [f_d]]
            f_r_d = ["app", "R", [f_d]]
            ir_eq_multi = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "A"}],
                "operators": [
                    {"name": "c", "params": [], "ret_sort": "A"},
                    {"name": "d", "params": [], "ret_sort": "A"},
                    {"name": "F", "params": [{"var": "x", "sort": "A"}], "ret_sort": "A"},
                    {"name": "P", "params": [{"var": "x", "sort": "A"}], "ret_sort": "Prop"},
                    {"name": "Q", "params": [{"var": "x", "sort": "A"}], "ret_sort": "Prop"},
                    {"name": "R", "params": [{"var": "x", "sort": "A"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [
                    {"context": [], "formula": ["eq", f_fc, f_d]},
                    {"context": [], "formula": f_p_fc},
                    {"context": [], "formula": ["imp", f_p_d, f_q_d]},
                    {"context": [], "formula": ["imp", f_q_d, f_r_d]},
                ],
                "steps": [
                    {"id": "h_eq", "context": [], "inputs": [], "output": ["eq", f_fc, f_d], "source": "open_premise"},
                    {"id": "h_pf", "context": [], "inputs": [], "output": f_p_fc, "source": "open_premise"},
                    {"id": "h_pq", "context": [], "inputs": [], "output": ["imp", f_p_d, f_q_d], "source": "open_premise"},
                    {"id": "h_qr", "context": [], "inputs": [], "output": ["imp", f_q_d, f_r_d], "source": "open_premise"},
                    {
                        "id": "s_sub",
                        "context": [],
                        "inputs": [["eq", f_fc, f_d], f_p_fc],
                        "output": f_p_d,
                        "source": "standard_sig",
                        "rule": "eq_subst",
                        "schema_var": "v",
                        "schema_pattern": ["app", "P", [["var", "v"]]],
                        "input_steps": ["h_eq", "h_pf"],
                    },
                    {
                        "id": "s_f1",
                        "context": [],
                        "inputs": [f_p_d, ["imp", f_p_d, f_q_d]],
                        "output": f_q_d,
                        "source": "object_proof",
                        "input_steps": ["s_sub", "h_pq"],
                        "proof": {
                            "kind": "lean_file",
                            "file": "ProofA.lean",
                            "theorem": "ext_mp_a",
                            "binder_order": ["sort:A", "op:d", "op:P", "op:Q"],
                        },
                    },
                    {
                        "id": "s_f2",
                        "context": [],
                        "inputs": [f_q_d, ["imp", f_q_d, f_r_d]],
                        "output": f_r_d,
                        "source": "object_proof",
                        "input_steps": ["s_f1", "h_qr"],
                        "proof": {
                            "kind": "lean_file",
                            "file": "ProofB.lean",
                            "theorem": "ext_mp_b",
                            "binder_order": ["sort:A", "op:d", "op:Q", "op:R"],
                        },
                    },
                ],
                "target_step_id": "s_f2",
            }
            r_eq_m = sequent_engine.evaluate_sequent_ir(
                ir_eq_multi,
                td,
                run_lean=True,
                lean_runner=_lean_runner,
                lean_dir=LEAN_DIR,
                lexicon_dir=LEXICON_DIR,
            )
            self.assertTrue(r_eq_m["ok"], r_eq_m)
            self.assertEqual(r_eq_m["verdict"], "KERNEL_VERIFIED", r_eq_m)

    def test_r9_kernel_audit_anti_vacuity_hardening(self) -> None:
        """覆盖 R9 KernelAudit.lean P0/P1：类型别名/PLift/Fin 1 退化载体、private 定理/乘积/死尾参未使用前提、死 let 未消费命题字段与全称/存在恒真结论拦截。"""
        lean_exe = cae_axioms.find_lean_executable()
        self.assertIsNotNone(lean_exe)
        with tempfile.TemporaryDirectory(prefix="test-r9-ka-") as tmp:
            td = Path(tmp).resolve()
            neg_lean = td / "NegKernelCheck.lean"
            neg_lean.write_text(
                "set_option autoImplicit false\n"
                "namespace NegKernelCheck\n\n"
                "abbrev HiddenUnit : Type := Unit\n\n"
                "structure AliasDegenerateCarrier (α : Type) where\n"
                "  val : α\n"
                "  self_eq : val = val\n\n"
                "theorem aliasDegenerateCarrier_nonempty : Nonempty (AliasDegenerateCarrier HiddenUnit) :=\n"
                "  ⟨{ val := (), self_eq := rfl }⟩\n\n"
                "structure PliftDegenerateCarrier (α : Type) where\n"
                "  fn : α → Int\n"
                "  fn_eq : ∀ (x : α), fn x = fn x\n\n"
                "theorem pliftDegenerateCarrier_nonempty : Nonempty (PliftDegenerateCarrier (PLift False)) :=\n"
                "  ⟨{ fn := fun _ => 0, fn_eq := fun _ => rfl }⟩\n\n"
                "structure FinOneDegenerateCarrier (α : Type) where\n"
                "  tag : α\n"
                "  tag_eq : tag = tag\n\n"
                "theorem finOneDegenerateCarrier_nonempty : Nonempty (FinOneDegenerateCarrier (Fin 1)) :=\n"
                "  ⟨{ tag := ⟨0, by decide⟩, tag_eq := rfl }⟩\n\n"
                "structure DeadLetPropSpec where\n"
                "  x : Int\n"
                "  pos_x : 0 < x\n"
                "  unused_law : x = x\n\n"
                "theorem deadLetPropSpec_nonempty : Nonempty DeadLetPropSpec :=\n"
                "  ⟨{ x := 1, pos_x := by decide, unused_law := rfl }⟩\n\n"
                "def uncalledHelper (s : DeadLetPropSpec) : s.x = s.x := s.unused_law\n\n"
                "theorem only_uses_pos_with_dead_let (s : DeadLetPropSpec) : 0 < s.x :=\n"
                "  let _ := s.unused_law\n"
                "  s.pos_x\n\n"
                "private theorem priv_drops_second (a : Int) (b : Int) (ha : 0 < a) (_hb : b = 0) : 0 < a := ha\n\n"
                "theorem calls_priv_unused (a : Int) (b : Int) (ha : 0 < a) (hb : b = 0) : 0 < a :=\n"
                "  priv_drops_second a b ha hb\n\n"
                "theorem dead_trailing_dep_binder (a : Int) (ha : 0 < a) (x : Int) (hDead : x = x) : 0 < a := ha\n\n"
                "theorem prod_struct_unused (p : DeadLetPropSpec × Int) (k : Int) (hk : 0 < k) : 0 < k := hk\n\n"
                "theorem vacuous_forall_true (k : Int) : ∀ (m : Int), m = k → True :=\n"
                "  fun _ _ => True.intro\n\n"
                "theorem vacuous_exists_true : ∃ (n : Int), n = 0 ∧ True :=\n"
                "  ⟨0, ⟨rfl, True.intro⟩⟩\n\n"
                "end NegKernelCheck\n",
                encoding="utf-8",
            )
            rep = cae_axioms.run_lean_kernel_audit(
                LEAN_DIR,
                LEXICON_DIR,
                run_lean=True,
                lean_cmd=lean_exe or "",
                extra_targets=[("NegKernelCheck", neg_lean)],
            )
            self.assertFalse(rep["ok"], rep)
            mod_rep = next(m for m in rep["kernel_report"]["modules"] if m["module"] == "NegKernelCheck")
            self.assertEqual(
                mod_rep["nonempty_targets"],
                ["NegKernelCheck.DeadLetPropSpec:NegKernelCheck.deadLetPropSpec_nonempty"],
            )
            for unref in ("NegKernelCheck.DeadLetPropSpec.unused_law",):
                self.assertIn(unref, mod_rep["unreferenced_prop_fields"], mod_rep)
            for unused_decl in (
                "NegKernelCheck.calls_priv_unused",
                "NegKernelCheck.dead_trailing_dep_binder",
                "NegKernelCheck.prod_struct_unused",
            ):
                self.assertIn(unused_decl, mod_rep["unused_premise_decls"], mod_rep)
            for vac_decl in (
                "NegKernelCheck.vacuous_forall_true",
            ):
                self.assertIn(vac_decl, mod_rep["vacuous_decls"], mod_rep)
            self.assertNotIn("NegKernelCheck.vacuous_exists_true", mod_rep["vacuous_decls"], mod_rep)

    def test_slice_cjk_conjunction_split_and_kernel_audit_nat_fold_and_pure_data_wrappers(self) -> None:
        """覆盖 slice 中文并列连词二次切分、SKILL.md 仓外保真包示例及 KernelAudit 小常数算术折叠与纯数据退化包装拦截。"""
        # 1) SKILL.md#L91 export-packet 示例使用仓外净室路径 ../faithfulness-packet
        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("--output-dir ../faithfulness-packet", skill_md)
        self.assertNotIn("--output-dir .cae/faithfulness-packet", skill_md)

        # 2) slice --query 中文并列连词（与/及/和）二次切分，且保留含“与”完整概念名的整词优先命中
        for conj in ("与", "及", "和"):
            res_conj = lexicon_engine.slice_lexicon(
                LEXICON_DIR,
                f"全局连续参考空间{conj}界面跳变",
                cases_path=CASES_PATH,
                lean_dir=LEAN_DIR,
            )
            self.assertTrue(res_conj["ok"], res_conj)
            self.assertGreater(res_conj["subgraph_count"], 0, res_conj)
            sub_names = {n["name_zh"] for n in res_conj["subgraph"]}
            self.assertIn("全局连续参考空间同残差投影对照定理", sub_names)
            self.assertIn("分片边界跳跃配对恒等式", sub_names)
            case_ids = {c["case_id"] for c in res_conj["matched_cases"]}
            self.assertIn("CAE-AX-0077", case_ids)
            self.assertIn("CAE-AX-0078", case_ids)

        res_exact = lexicon_engine.slice_lexicon(
            LEXICON_DIR,
            "局部层斯托克斯与全局连续参考空间汇合定理",
            cases_path=CASES_PATH,
            lean_dir=LEAN_DIR,
        )
        self.assertTrue(res_exact["ok"], res_exact)
        self.assertEqual(res_exact["matched_surfaces"][0]["surface"], "局部层斯托克斯与全局连续参考空间汇合定理")
        self.assertEqual(res_exact["matched_surfaces"][0]["match_mode"], "exact")

        # 3) KernelAudit.lean 真内核拦截：Fin 小常数算术折叠与单构造器零 Prop 纯数据退化包装，同时放行多构造子与非退化纯数据载体
        lean_exe = cae_axioms.find_lean_executable()
        self.assertIsNotNone(lean_exe)
        with tempfile.TemporaryDirectory(prefix="test-ka-degwrap-") as tmp:
            td = Path(tmp).resolve()
            neg_lean = td / "DegWrapNeg.lean"
            neg_lean.write_text(
                "set_option autoImplicit false\n"
                "namespace DegWrapNeg\n\n"
                "abbrev AliasUnit : Type := Unit\n\n"
                "structure EmptyShell where\n\n"
                "theorem emptyShell_nonempty : Nonempty EmptyShell := ⟨{}⟩\n\n"
                "structure OnePt where\n"
                "  u : Unit\n\n"
                "theorem onePt_nonempty : Nonempty OnePt := ⟨{ u := () }⟩\n\n"
                "structure AliasOnePt where\n"
                "  u : AliasUnit\n\n"
                "theorem aliasOnePt_nonempty : Nonempty AliasOnePt := ⟨{ u := () }⟩\n\n"
                "structure NestedOnePt where\n"
                "  inner : OnePt\n"
                "  tag : Fin (0 + 1)\n\n"
                "theorem nestedOnePt_nonempty : Nonempty NestedOnePt :=\n"
                "  ⟨{ inner := { u := () }, tag := ⟨0, by decide⟩ }⟩\n\n"
                "structure PhantomOnePt (α : Type) where\n"
                "  u : Fin (1 * 1)\n\n"
                "theorem phantomOnePt_nonempty : Nonempty (PhantomOnePt Int) :=\n"
                "  ⟨{ u := ⟨0, by decide⟩ }⟩\n\n"
                "structure ValCarrier (α : Type) where\n"
                "  val : α\n"
                "  val_eq : val = val\n\n"
                "theorem finAddOne_nonempty : Nonempty (ValCarrier (Fin (0 + 1))) :=\n"
                "  ⟨{ val := ⟨0, by decide⟩, val_eq := rfl }⟩\n\n"
                "theorem finNatAddOne_nonempty : Nonempty (ValCarrier (Fin (Nat.add 0 1))) :=\n"
                "  ⟨{ val := ⟨0, by decide⟩, val_eq := rfl }⟩\n\n"
                "theorem finMulOne_nonempty : Nonempty (ValCarrier (Fin (1 * 1))) :=\n"
                "  ⟨{ val := ⟨0, by decide⟩, val_eq := rfl }⟩\n\n"
                "theorem onePtCarrier_nonempty : Nonempty (ValCarrier OnePt) :=\n"
                "  ⟨{ val := { u := () }, val_eq := rfl }⟩\n\n"
                "theorem aliasOnePtCarrier_nonempty : Nonempty (ValCarrier AliasOnePt) :=\n"
                "  ⟨{ val := { u := () }, val_eq := rfl }⟩\n\n"
                "theorem emptyShellCarrier_nonempty : Nonempty (ValCarrier EmptyShell) :=\n"
                "  ⟨{ val := {}, val_eq := rfl }⟩\n\n"
                "theorem phantomCarrier_nonempty : Nonempty (ValCarrier (PhantomOnePt Int)) :=\n"
                "  ⟨{ val := { u := ⟨0, by decide⟩ }, val_eq := rfl }⟩\n\n"
                "structure FnCarrier (α : Type) where\n"
                "  fn : α → Int\n"
                "  fn_eq : ∀ (x : α), fn x = fn x\n\n"
                "theorem finSubZero_nonempty : Nonempty (FnCarrier (Fin (1 - 1))) :=\n"
                "  ⟨{ fn := fun _ => 0, fn_eq := fun _ => rfl }⟩\n\n"
                "theorem finMulZero_nonempty : Nonempty (FnCarrier (Fin (2 * 0))) :=\n"
                "  ⟨{ fn := fun _ => 0, fn_eq := fun _ => rfl }⟩\n\n"
                "theorem valCarrier_use (s : ValCarrier Int) : s.val = s.val := s.val_eq\n"
                "theorem fnCarrier_use (s : FnCarrier Int) (x : Int) : s.fn x = s.fn x := s.fn_eq x\n\n"
                "end DegWrapNeg\n",
                encoding="utf-8",
            )
            rep_neg = cae_axioms.run_lean_kernel_audit(
                LEAN_DIR,
                LEXICON_DIR,
                run_lean=True,
                lean_cmd=lean_exe or "",
                extra_targets=[("DegWrapNeg", neg_lean)],
            )
            self.assertFalse(rep_neg["ok"], rep_neg)
            mod_neg = next(m for m in rep_neg["kernel_report"]["modules"] if m["module"] == "DegWrapNeg")
            self.assertEqual(mod_neg["nonempty_targets"], [], mod_neg)

            pos_lean = td / "DegWrapPos.lean"
            pos_lean.write_text(
                "import CoreSignatures\n"
                "set_option autoImplicit false\n"
                "namespace DegWrapPos\n\n"
                "inductive LocalTwoTag : Type where\n"
                "  | first : LocalTwoTag\n"
                "  | second : LocalTwoTag\n\n"
                "theorem localTwoTag_nonempty : Nonempty LocalTwoTag := ⟨LocalTwoTag.first⟩\n\n"
                "structure IntPairData where\n"
                "  a : Int\n"
                "  b : Int\n\n"
                "theorem intPairData_nonempty : Nonempty IntPairData := ⟨{ a := 0, b := 1 }⟩\n\n"
                "structure DistinctPairCarrier (α : Type) where\n"
                "  x : α\n"
                "  y : α\n"
                "  neq_xy : x ≠ y\n\n"
                "theorem distinctFinTwo_nonempty : Nonempty (DistinctPairCarrier (Fin (1 + 1))) :=\n"
                "  ⟨{ x := ⟨0, by decide⟩, y := ⟨1, by decide⟩, neq_xy := by decide }⟩\n\n"
                "theorem distinctLogicTwo_nonempty : Nonempty (DistinctPairCarrier CaeAxioms.Core.LogicTwoPoint.{0}) :=\n"
                "  ⟨{ x := CaeAxioms.Core.LogicTwoPoint.left,\n"
                "     y := CaeAxioms.Core.LogicTwoPoint.right,\n"
                "     neq_xy := CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} }⟩\n\n"
                "theorem distinct_symm (α : Type) (s : DistinctPairCarrier α) : s.y ≠ s.x :=\n"
                "  fun h => s.neq_xy (Eq.symm h)\n\n"
                "end DegWrapPos\n",
                encoding="utf-8",
            )
            rep_pos = cae_axioms.run_lean_kernel_audit(
                LEAN_DIR,
                LEXICON_DIR,
                run_lean=True,
                lean_cmd=lean_exe or "",
                extra_targets=[("DegWrapPos", pos_lean)],
            )
            self.assertTrue(rep_pos["ok"], rep_pos)

            # 4) 同进程内置模块内容寻址缓存与非缓存结果完全一致，改动返回对象或内置源码均隔离且立即失效
            self.assertGreaterEqual(len(cae_axioms._BUILTIN_LEAN_AUDIT_CACHE), 1)
            rep_cached_builtin = cae_axioms.run_lean_kernel_audit(
                LEAN_DIR, LEXICON_DIR, run_lean=True, lean_cmd=lean_exe or ""
            )
            self.assertTrue(rep_cached_builtin["ok"], rep_cached_builtin)
            rep_cached_builtin["kernel_report"]["modules"][0]["theorem_names"].clear()
            rep_cached_builtin_2 = cae_axioms.run_lean_kernel_audit(
                LEAN_DIR, LEXICON_DIR, run_lean=True, lean_cmd=lean_exe or ""
            )
            self.assertEqual(rep_cached_builtin_2["kernel_report"]["modules"][0]["theorem_count"], 248)
            self.assertEqual(len(rep_cached_builtin_2["kernel_report"]["modules"][0]["theorem_names"]), 248)

            mut_lean_dir = td / "mut_lean"
            shutil.copytree(LEAN_DIR, mut_lean_dir)
            mut_wit = mut_lean_dir / "CaseWitnesses.lean"
            mut_wit.write_text(
                mut_wit.read_text(encoding="utf-8") + "\ntheorem broken_cache_invalidation_probe : False := by trivial\n",
                encoding="utf-8",
            )
            rep_mut = cae_axioms.run_lean_kernel_audit(
                mut_lean_dir, LEXICON_DIR, run_lean=True, lean_cmd=lean_exe or ""
            )
            self.assertFalse(rep_mut["ok"], rep_mut)

    def test_v700_wave4a_lexicon_quadrature_balance_and_sheaf_contracts(self) -> None:
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"], state["errors"])
        by_name = {n["name_zh"]: n for n in state["nodes"]}
        closure = state["closure"]

        # 1) #L91 正权离散求积载体假设不得依赖精确超累加器定理
        quad_node = by_name["正权离散求积载体假设"]
        superacc_cid = by_name["整数格点精确超累加顺序无关定理"]["cid"]
        self.assertNotIn(superacc_cid, quad_node["conditions"])
        self.assertNotIn(superacc_cid, closure[quad_node["cid"]]["upstream_cids"])
        self.assertNotIn("超累加", quad_node["def_zh"])

        # 2) #L56 与 #L59 显式绑定双子域外源供给参数 s1, s2，且 #L59 等式含 s1 与 s2 之和
        bal_node = by_name["不交剖分控制体广延量可加平衡假设"]
        flux_node = by_name["相邻控制体界面通量抵消定理"]
        bal_param_names = [p["name"] for p in bal_node["params"]]
        flux_param_names = [p["name"] for p in flux_node["params"]]
        self.assertIn("s1", bal_param_names)
        self.assertIn("s2", bal_param_names)
        self.assertIn("s1", flux_param_names)
        self.assertIn("s2", flux_param_names)
        self.assertIn("s1与s2之和", flux_node["def_zh"])

        # 3) #L94 与 #L104 区分满足层粘合公理的层规格 Sheaf 与一般预层 Presheaf，且采用全称量词 ∀ s1 s2
        self.assertIn("局部层重叠粘合定理", by_name)
        self.assertNotIn("局部预层重叠粘合定理", by_name)
        self.assertIn("局部层斯托克斯与全局连续参考空间汇合定理", by_name)
        sheaf_node = by_name["局部层重叠粘合定理"]
        self.assertNotIn("预层粘合唯一截面", sheaf_node["aliases"])
        self.assertIn("Sheaf", sheaf_node["disambiguation"])
        self.assertIn("Presheaf", sheaf_node["disambiguation"])
        sheaf_param_names = [p["name"] for p in sheaf_node["params"]]
        self.assertNotIn("s1", sheaf_param_names)
        self.assertNotIn("s2", sheaf_param_names)
        self.assertIn("s1", sheaf_node["bound_vars"])
        self.assertIn("s2", sheaf_node["bound_vars"])
        self.assertIn("对任意局部截面s1与s2", sheaf_node["def_zh"])
        self.assertIn("CaeAxioms.Core.SheafOverlapGluingSpec", sheaf_node["lean_sig"]["core_refs"])

    def test_v700_wave4a_query_relation_monotonicity_and_unproven_status(self) -> None:
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"], state["errors"])
        by_name = {n["name_zh"]: n["cid"] for n in state["nodes"]}

        quad_hyp = by_name["正权离散求积载体假设"]
        quad_thm = by_name["正权离散求积总测度非负定理"]
        jensen_thm = by_name["连通凸域泛函组合上界定理"]
        entropy_hyp = by_name["凸数学熵对单步耗散假设"]
        gr_hyp = by_name["动态时空度规曲率响应假设"]
        gr_thm = by_name["有源动态度规偏离平直背景定理"]
        qm_hyp = by_name["量子非对易投影测量反作用假设"]
        qm_thm = by_name["量子投影测量改变演化轨线定理"]
        region_cid = by_name["抽象点集区域"]

        # 直接登记对保持 PROVEN_NON_ENTAILMENT / EPISTEMIC_INCOMPLETENESS_GAP
        self.assertEqual(
            lexicon_engine.analyze_pair_paths(state, quad_hyp, jensen_thm)["status"],
            "PROVEN_NON_ENTAILMENT",
        )
        self.assertEqual(
            lexicon_engine.analyze_pair_paths(state, gr_hyp, qm_hyp)["status"],
            "EPISTEMIC_INCOMPLETENESS_GAP",
        )

        # 增强前提后的后代节点严禁越级继承弱前提的非蕴涵或断口结论，统一返回 UNPROVEN_NO_GRAPH_PATH 并保留上游提示
        r_strong_ne = lexicon_engine.analyze_pair_paths(state, quad_thm, entropy_hyp)
        self.assertEqual(r_strong_ne["status"], "UNPROVEN_NO_GRAPH_PATH", r_strong_ne)
        self.assertGreaterEqual(len(r_strong_ne["proven_non_entailments"]), 1)

        r_strong_gap = lexicon_engine.analyze_pair_paths(state, gr_thm, qm_thm)
        self.assertEqual(r_strong_gap["status"], "UNPROVEN_NO_GRAPH_PATH", r_strong_gap)
        self.assertGreaterEqual(len(r_strong_gap["epistemic_gaps"]), 1)

        # 无路径无冲突统一返回 UNPROVEN_NO_GRAPH_PATH，彻底消除 INDEPENDENT_UNCONNECTED
        r_unconn = lexicon_engine.analyze_pair_paths(state, region_cid, jensen_thm)
        self.assertEqual(r_unconn["status"], "UNPROVEN_NO_GRAPH_PATH", r_unconn)

    def test_v700_wave4a_domain_scope_subregion_mutex_isolation(self) -> None:
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"], state["errors"])
        by_name = {n["name_zh"]: n["cid"] for n in state["nodes"]}
        qm_hyp = by_name["量子非对易投影测量反作用假设"]
        qm_thm = by_name["量子投影测量改变演化轨线定理"]
        ro_hyp = by_name["零反作用只读观测通道假设"]
        ro_thm = by_name["只读观测通道零回灌轨迹不变定理"]

        with tempfile.TemporaryDirectory(prefix="test-w4a-dscope-") as tmp:
            td = Path(tmp).resolve()
            prose = "近场采用量子投影测量改变演化轨线定理，远场采用只读观测通道零回灌轨迹不变定理。\n"
            doc = td / "multiscale.md"
            doc.write_text(prose, encoding="utf-8")
            doc_sha = hashlib.sha256(doc.read_bytes()).hexdigest()

            def span_of(s: str) -> list[int]:
                i = prose.index(s)
                return [i, i + len(s)]

            base_params = {
                "A": "第一投影测量算子",
                "B": "第二演化算子",
                "u": "量子演化态",
                "s": "系统状态",
                "E": "演化映射",
                "D": "诊断映射",
                "L": "调度列表",
            }

            # 1) audit-doc: 不同非 global 子区域合法分域放行并标注分域隔离说明
            lock_split = td / "split.lexlock.json"
            lock_split.write_text(
                json.dumps({
                    "doc_sha256": doc_sha,
                    "scope": {
                        "params": base_params,
                        "hypotheses": [
                            {"cid": qm_hyp, "domain_scope": "near_field_quantum"},
                            {"cid": ro_hyp, "domain_scope": "far_field_classical"},
                        ],
                    },
                    "bindings": [
                        {
                            "span": span_of("量子投影测量改变演化轨线定理"),
                            "surface": "量子投影测量改变演化轨线定理",
                            "cid": qm_thm,
                            "domain_scope": "near_field_quantum",
                        },
                        {
                            "span": span_of("只读观测通道零回灌轨迹不变定理"),
                            "surface": "只读观测通道零回灌轨迹不变定理",
                            "cid": ro_thm,
                            "domain_scope": "far_field_classical",
                        },
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            rep_split = lexicon_engine.audit_document(LEXICON_DIR, doc, lock_split)
            self.assertTrue(rep_split["ok"], rep_split["violations"])
            self.assertTrue(rep_split.get("domain_isolated_mutex_pairs"))

            # 2) audit-doc: 同一子区域共现立即触发 CHAIN_HYPOTHESIS_CONTRADICTION
            lock_same = td / "same.lexlock.json"
            lock_same.write_text(
                json.dumps({
                    "doc_sha256": doc_sha,
                    "scope": {
                        "params": base_params,
                        "hypotheses": [
                            {"cid": qm_hyp, "domain_scope": "near_field_quantum"},
                            {"cid": ro_hyp, "domain_scope": "near_field_quantum"},
                        ],
                    },
                    "bindings": [
                        {
                            "span": span_of("量子投影测量改变演化轨线定理"),
                            "surface": "量子投影测量改变演化轨线定理",
                            "cid": qm_thm,
                            "domain_scope": "near_field_quantum",
                        },
                        {
                            "span": span_of("只读观测通道零回灌轨迹不变定理"),
                            "surface": "只读观测通道零回灌轨迹不变定理",
                            "cid": ro_thm,
                            "domain_scope": "near_field_quantum",
                        },
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            rep_same = lexicon_engine.audit_document(LEXICON_DIR, doc, lock_same)
            self.assertFalse(rep_same["ok"])
            self.assertIn("CHAIN_HYPOTHESIS_CONTRADICTION", {v["code"] for v in rep_same["violations"]})

            # 3) audit-doc: global 与局部子区域重叠立即触发 CHAIN_HYPOTHESIS_CONTRADICTION
            lock_glob_overlap = td / "glob_overlap.lexlock.json"
            lock_glob_overlap.write_text(
                json.dumps({
                    "doc_sha256": doc_sha,
                    "scope": {
                        "params": base_params,
                        "hypotheses": [
                            {"cid": qm_hyp, "domain_scope": "global"},
                            {"cid": ro_hyp, "domain_scope": "far_field_classical"},
                        ],
                    },
                    "bindings": [
                        {
                            "span": span_of("量子投影测量改变演化轨线定理"),
                            "surface": "量子投影测量改变演化轨线定理",
                            "cid": qm_thm,
                        },
                        {
                            "span": span_of("只读观测通道零回灌轨迹不变定理"),
                            "surface": "只读观测通道零回灌轨迹不变定理",
                            "cid": ro_thm,
                            "domain_scope": "far_field_classical",
                        },
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            rep_glob = lexicon_engine.audit_document(LEXICON_DIR, doc, lock_glob_overlap)
            self.assertFalse(rep_glob["ok"])
            self.assertIn("CHAIN_HYPOTHESIS_CONTRADICTION", {v["code"] for v in rep_glob["violations"]})

            # 4) check-ir: 不同子区域步骤合法分域放行，同子区域或 global 重叠阻断
            ir_split = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Elem"}],
                "operators": [
                    {"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
                    {"name": "Q", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [
                    {"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]},
                    {"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "Q", [["var", "x"]]]},
                ],
                "steps": [
                    {
                        "id": "s_near",
                        "domain_scope": "near_field_quantum",
                        "concept_cids": [qm_thm],
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [],
                        "output": ["app", "P", [["var", "x"]]],
                        "source": "open_premise",
                    },
                    {
                        "id": "s_far",
                        "domain_scope": "far_field_classical",
                        "concept_cids": [ro_thm],
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [],
                        "output": ["app", "Q", [["var", "x"]]],
                        "source": "open_premise",
                    },
                    {
                        "id": "s_join",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [
                            ["app", "P", [["var", "x"]]],
                            ["app", "Q", [["var", "x"]]],
                        ],
                        "output": ["and", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]],
                        "source": "standard_sig",
                        "rule": "and_intro",
                        "input_steps": ["s_near", "s_far"],
                    },
                ],
                "target_step_id": "s_join",
            }
            res_ir_split = sequent_engine.evaluate_sequent_ir(
                ir_split, td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR
            )
            self.assertTrue(res_ir_split["ok"], res_ir_split)
            self.assertTrue(res_ir_split.get("domain_isolated_mutex_pairs"))

            ir_same = json.loads(json.dumps(ir_split))
            ir_same["steps"][1]["domain_scope"] = "near_field_quantum"
            res_ir_same = sequent_engine.evaluate_sequent_ir(
                ir_same, td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR
            )
            self.assertFalse(res_ir_same["ok"])
            self.assertEqual(res_ir_same["error_code"], "CHAIN_HYPOTHESIS_CONTRADICTION")

            ir_glob = json.loads(json.dumps(ir_split))
            del ir_glob["steps"][1]["domain_scope"]
            res_ir_glob = sequent_engine.evaluate_sequent_ir(
                ir_glob, td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR
            )
            self.assertFalse(res_ir_glob["ok"])
            self.assertEqual(res_ir_glob["error_code"], "CHAIN_HYPOTHESIS_CONTRADICTION")

            # 5) 非法空串或非字符串 domain_scope 及越出 allowed_hypotheses 声明子域均被静态拦截
            ir_bad_ds = json.loads(json.dumps(ir_split))
            ir_bad_ds["steps"][0]["domain_scope"] = "   "
            res_bad_ds = sequent_engine.evaluate_sequent_ir(
                ir_bad_ds, td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR
            )
            self.assertFalse(res_bad_ds["ok"])
            self.assertEqual(res_bad_ds["error_code"], "INVALID_DOMAIN_SCOPE")

            ir_scope_leak = json.loads(json.dumps(ir_split))
            ir_scope_leak["allowed_hypotheses"] = [
                {"cid": qm_hyp, "domain_scope": "other_region"},
                {"cid": ro_hyp, "domain_scope": "far_field_classical"},
            ]
            res_scope_leak = sequent_engine.evaluate_sequent_ir(
                ir_scope_leak, td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR
            )
            self.assertFalse(res_scope_leak["ok"])
            self.assertEqual(res_scope_leak["error_code"], "UNDECLARED_HYPOTHESIS_CONE")

    def test_v700_wave4a_audit_doc_render_table_no_false_endorsement(self) -> None:
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"], state["errors"])
        by_name = {n["name_zh"]: n["cid"] for n in state["nodes"]}
        err_thm = by_name["近似解误差上界定理"]

        with tempfile.TemporaryDirectory(prefix="test-w4a-table-") as tmp:
            td = Path(tmp).resolve()

            # 1) 空绑定未覆盖文本：绝不得输出“纯数学推导”或笼统“无待定项”
            doc_unbound = td / "unbound.md"
            doc_unbound.write_text("假设流场在全区域内无粘绝热且忽略热传导耗散效应。\n", encoding="utf-8")
            rep_unbound = lexicon_engine.audit_document(LEXICON_DIR, doc_unbound, None)
            self.assertEqual(rep_unbound["resolved"], [])
            table_unbound = rep_unbound["audit_table_md"]
            self.assertNotIn("纯数学推导", table_unbound)
            self.assertNotIn("- 无待定项。", table_unbound)
            self.assertIn("未检出受管词表绑定（未覆盖文本不作无假设背书）", table_unbound)

            # 2) 部分绑定但含未绑定陈述句：绝不得输出“纯数学推导”，须显式声明未绑定文本不作全文无额外假设背书
            prose_partial = "在壁面经验涡粘滑移假定下，讨论近似解误差上界定理。\n"
            doc_partial = td / "partial.md"
            doc_partial.write_text(prose_partial, encoding="utf-8")
            idx_err = prose_partial.index("近似解误差上界定理")
            lock_partial = td / "partial.lexlock.json"
            lock_partial.write_text(
                json.dumps({
                    "doc_sha256": hashlib.sha256(doc_partial.read_bytes()).hexdigest(),
                    "scope": {
                        "params": {"d": "L2度量", "g": "增益映射", "r": "残差泛函", "u": "近似解", "u0": "参考解", "b": "上界"},
                        "hypotheses": [],
                    },
                    "bindings": [
                        {"span": [idx_err, idx_err + len("近似解误差上界定理")], "surface": "近似解误差上界定理", "cid": err_thm}
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            rep_partial = lexicon_engine.audit_document(LEXICON_DIR, doc_partial, lock_partial)
            self.assertTrue(rep_partial["ok"], rep_partial["violations"])
            table_partial = rep_partial["audit_table_md"]
            self.assertNotIn("纯数学推导", table_partial)
            self.assertNotIn("- 无待定项。", table_partial)
            self.assertIn("仅针对已绑定受管词条汇总；文档含未绑定文本，不作全文无额外假设背书", table_partial)
            self.assertIn("已绑定词条不含受管可选建模假设", table_partial)

    def test_v700_wave4b1_lean_kernel_audit_exists_ordered_domain_and_dae_uniqueness(self) -> None:
        """覆盖 V7.0.0 4B-1：KernelAudit Exists 合取双向防误杀与真空洞拦截、OrderedValueDomain.add_pos_lt 与同轨线混沌收缩互斥定理、DAE/PDE 系统类二阶唯一性待定定理及分片线性凹熵定性勘误。"""
        lean_exe = cae_axioms.find_lean_executable()
        self.assertIsNotNone(lean_exe)
        cli_path = str(REPO_ROOT / "runtime" / "axioms" / "cae_axioms.py")

        # 1) 外部 --target 真内核审计：¬ (∃ n : Nat, n = n ∧ P n) 前提与 ∃ n : Nat, n = n ∧ Q n 结论合法放行，真恒真结论与矛盾前提严格拦截
        with self.subTest("kernel_audit_exists_non_vacuous_and_true_vacuous_guarded"):
            with tempfile.TemporaryDirectory(prefix="test-w4b1-ka-") as tmp:
                td = Path(tmp).resolve()
                valid_lean = td / "ExtExistsValid.lean"
                valid_lean.write_text(
                    "set_option autoImplicit false\n"
                    "namespace ExtExistsValid\n\n"
                    "theorem ext_neg_exists_premise_valid (P : Nat → Prop) (m : Nat)\n"
                    "    (hNo : ¬ (∃ (n : Nat), n = n ∧ P n)) : ¬ P m :=\n"
                    "  fun hPm => hNo ⟨m, ⟨rfl, hPm⟩⟩\n\n"
                    "theorem ext_exists_conj_conclusion_valid (Q : Nat → Prop) (k : Nat) (hQk : Q k) :\n"
                    "    ∃ (n : Nat), n = n ∧ Q n :=\n"
                    "  ⟨k, ⟨rfl, hQk⟩⟩\n\n"
                    "theorem ext_neg_exists_two_eq_valid (s1 : Int) (s2 : Int) (hNe : s1 ≠ s2) :\n"
                    "    ¬ (∃ (g : Int), g = s1 ∧ g = s2) :=\n"
                    "  fun ⟨_, h1, h2⟩ => hNe (Eq.trans (Eq.symm h1) h2)\n\n"
                    "end ExtExistsValid\n",
                    encoding="utf-8",
                )
                p_valid = subprocess.run(
                    [
                        sys.executable, "-B", "-X", "utf8", cli_path,
                        "audit-lean", "--run-lean",
                        "--target", f"ExtExistsValid={valid_lean}",
                    ],
                    cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
                )
                self.assertEqual(p_valid.returncode, 0, p_valid.stdout + p_valid.stderr)
                rep_valid = json.loads(p_valid.stdout)
                self.assertTrue(rep_valid["ok"], rep_valid)
                mod_valid = next(m for m in rep_valid["kernel_report"]["modules"] if m["module"] == "ExtExistsValid")
                self.assertEqual(mod_valid["vacuous_decls"], [], mod_valid)

                invalid_lean = td / "ExtVacuousBlocked.lean"
                invalid_lean.write_text(
                    "set_option autoImplicit false\n"
                    "namespace ExtVacuousBlocked\n\n"
                    "theorem vac_forall_refl : ∀ (x : Nat), x = x := fun _ => rfl\n\n"
                    "theorem vac_false_hyp (P : Prop) (h : False) : P := False.elim h\n\n"
                    "theorem vac_ne_self_hyp (P : Prop) (h : (1 : Nat) ≠ 1) : P := False.elim (h rfl)\n\n"
                    "theorem vac_exists_empty_hyp (P : Empty → Prop) (Q : Prop) (h : ∃ (x : Empty), P x) : Q :=\n"
                    "  Exists.elim h (fun x _ => Empty.elim x)\n\n"
                    "theorem vac_exists_false_body_hyp (Q : Prop) (h : ∃ (n : Nat), (n : Nat) ≠ n) : Q :=\n"
                    "  Exists.elim h (fun _ hne => False.elim (hne rfl))\n\n"
                    "theorem vac_not_exists_false_concl : ¬ (∃ (n : Nat), (n : Nat) ≠ n) :=\n"
                    "  fun ⟨_, hne⟩ => hne rfl\n\n"
                    "end ExtVacuousBlocked\n",
                    encoding="utf-8",
                )
                p_invalid = subprocess.run(
                    [
                        sys.executable, "-B", "-X", "utf8", cli_path,
                        "audit-lean", "--run-lean",
                        "--target", f"ExtVacuousBlocked={invalid_lean}",
                    ],
                    cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
                )
                self.assertNotEqual(p_invalid.returncode, 0, p_invalid.stdout + p_invalid.stderr)
                rep_invalid = json.loads(p_invalid.stdout)
                self.assertFalse(rep_invalid["ok"], rep_invalid)
                mod_invalid = next(m for m in rep_invalid["kernel_report"]["modules"] if m["module"] == "ExtVacuousBlocked")
                for expected_vac in (
                    "ExtVacuousBlocked.vac_forall_refl",
                    "ExtVacuousBlocked.vac_false_hyp",
                    "ExtVacuousBlocked.vac_ne_self_hyp",
                    "ExtVacuousBlocked.vac_exists_empty_hyp",
                    "ExtVacuousBlocked.vac_exists_false_body_hyp",
                    "ExtVacuousBlocked.vac_not_exists_false_concl",
                ):
                    self.assertIn(expected_vac, mod_invalid["vacuous_decls"], mod_invalid)

        # 2) OrderedValueDomain.add_pos_lt 正增量严格保序字段与混沌收缩同轨线互斥爆炸定理、系统类二阶唯一性待定定理及见证登记
        with self.subTest("ordered_domain_add_pos_lt_and_new_core_witness_theorems"):
            struct_fields = lexicon_engine.lean_registry._extract_lean_struct_fields(LEAN_DIR)
            self.assertIn("add_pos_lt", struct_fields)
            self.assertIn("overlap_compat", struct_fields)
            pub_decls = lexicon_engine.extract_lean_public_decls(LEAN_DIR)
            pub_thms = lexicon_engine.extract_lean_public_theorems(LEAN_DIR)
            self.assertIn("CaeAxioms.Core.HasUniqueSolution", pub_decls)
            self.assertIn("CaeAxioms.Core.positive_lyapunov_and_global_contraction_inconsistent", pub_thms)
            self.assertIn("CaeAxioms.Core.dae_pde_system_class_uniqueness_undetermined", pub_thms)
            self.assertIn("CaeAxioms.Witnesses.dae_pde_system_class_uniqueness_undetermined_witness", pub_thms)
            self.assertEqual(
                lexicon_engine.CORE_DECL_FACETS.get("CaeAxioms.Core.positive_lyapunov_and_global_contraction_inconsistent"),
                "chaos_multiscale",
            )
            self.assertEqual(
                lexicon_engine.CORE_DECL_FACETS.get("CaeAxioms.Core.HasUniqueSolution"),
                "continuous_dae_pde",
            )
            self.assertEqual(
                lexicon_engine.CORE_DECL_FACETS.get("CaeAxioms.Core.dae_pde_system_class_uniqueness_undetermined"),
                "continuous_dae_pde",
            )
            self.assertEqual(
                lexicon_engine.WITNESS_DECL_FACETS.get("CaeAxioms.Witnesses.dae_pde_system_class_uniqueness_undetermined_witness"),
                "continuous_dae_pde",
            )

        # 3) .lean 源码零“分片线性严格凹”错误数学定性，统一更正为“四斜率分片线性凹齐次熵”
        with self.subTest("no_piecewise_linear_strictly_concave_misnomer"):
            for lean_file in sorted(LEAN_DIR.glob("*.lean")):
                src = lean_file.read_text(encoding="utf-8")
                self.assertFalse("分片线性严格凹" in src, lean_file.name)
            self.assertIn("四斜率分片线性凹齐次熵", (LEAN_DIR / "CoreSignatures.lean").read_text(encoding="utf-8"))
            self.assertIn("四斜率分片线性凹齐次熵", (LEAN_DIR / "CaseWitnesses.lean").read_text(encoding="utf-8"))

    def test_v700_wave4b2_cases_references_column_and_empty_window_sync(self) -> None:
        """覆盖 V7.0.0 4B-2：案例分册精确数学修订、参考手册与十篇专栏同步、零旧 CID/符号与零分片线性严格凹残留、以及双端 SKILL.md 空时间窗重整死锁消除。"""
        res_cases = lexicon_engine.verify_cases(LEXICON_DIR, CASES_PATH, lean_dir=LEAN_DIR, include_local=False)
        self.assertTrue(res_cases["ok"], res_cases["errors"])
        by_case_id = {c["case_id"]: c for c in res_cases["cases"]}

        # 1) CAE-AX-0083：消除“越过/超越/超过宏观阈值”过强措辞，收口为达到（≥）宏观阈值，并绑定同轨线混沌收缩互斥定理
        c83 = by_case_id["CAE-AX-0083"]
        c83_blob = json.dumps(c83, ensure_ascii=False)
        for bad_phrase in ("越过宏观", "超越宏观", "超过宏观", "越界至宏观阈值", "达到并超过有限可预测视界"):
            self.assertNotIn(bad_phrase, c83_blob)
        self.assertIn("达到", c83["title"])
        self.assertIn("达到", c83["claim"])
        self.assertIn(
            "CaeAxioms.Core.positive_lyapunov_and_global_contraction_inconsistent",
            c83["lean_theorems"],
        )

        # 2) CAE-AX-0146：补齐达到 m 阶局部收敛的唯一最低次数（2m-1 次）奇次多项式族限定及放宽次数 15/8 < 2 反例说明
        c146 = by_case_id["CAE-AX-0146"]
        self.assertIn("2m-1", c146["repair"])
        self.assertIn("最低次数", c146["repair"])
        self.assertIn("奇次多项式", c146["repair"])
        self.assertIn("15/8", c146["repair"])

        # 3) CAE-AX-0075：显式区分系统类二阶 HasUniqueSolution 语义待定与多解系统内一阶特定解点态身份待定，绑定二阶定理与见证
        c75 = by_case_id["CAE-AX-0075"]
        for req_thm in (
            "CaeAxioms.Core.dae_pde_zero_residual_uniqueness_undetermined",
            "CaeAxioms.Core.dae_pde_system_class_uniqueness_undetermined",
            "CaeAxioms.Witnesses.dae_pde_system_class_uniqueness_undetermined_witness",
        ):
            self.assertIn(req_thm, c75["lean_theorems"])
        c75_blob = json.dumps(c75, ensure_ascii=False)
        self.assertIn("HasUniqueSolution", c75_blob)
        self.assertIn("二阶", c75_blob)
        self.assertIn("一阶", c75_blob)

        # 4) CAE-AX-0084（及同册案例）：对齐正名“局部层重叠粘合”，区分满足粘合公理的层规格与一般预层
        c84 = by_case_id["CAE-AX-0084"]
        c84_blob = json.dumps(c84, ensure_ascii=False)
        self.assertNotIn("局部预层", c84_blob)
        self.assertIn("局部层重叠", c84["title"])
        self.assertIn("Sheaf", c84["claim"])
        self.assertIn("Presheaf", c84["claim"])

        # 5) 案例、参考手册与十篇专栏零旧 CID、零旧预层定理名、零 INDEPENDENT_UNCONNECTED、零“分片线性严格凹”残留
        retired_tokens = (
            "h_0058269026a7",
            "h_964a359c6c06",
            "h_dfe7d9373465",
            "h_d323f1ba6e22",
            "h_1936cd49c0c0",
            "h_809714943905",
            "h_d7ffdf6d496b",
            "h_ba322920d44a",
            "PresheafOverlapGluingSpec",
            "presheaf_overlap_agreement_glues_unique_global_section",
            "presheaf_stokes_c0_single_valued_synthesis",
            "thm_h_1936cd49c0c0",
            "thm_h_809714943905",
            "thm_h_d7ffdf6d496b",
            "INDEPENDENT_UNCONNECTED",
            "分片线性严格凹",
        )
        ref_dir = SKILL_ROOT / "references"
        col_dir = REPO_ROOT / "docs" / "axiom-column"
        packs_dir = SKILL_ROOT / "cases" / "packs"
        doc_targets = (
            [CASES_PATH]
            + sorted(packs_dir.glob("*.jsonl"))
            + sorted(ref_dir.glob("*.md"))
            + sorted(col_dir.glob("*.md"))
        )
        for doc_path in doc_targets:
            text = doc_path.read_text(encoding="utf-8")
            for tok in retired_tokens:
                self.assertNotIn(tok, text, f"{doc_path.name} 残留已退役标识或误称: {tok}")

        ref_01 = (ref_dir / "01-logic-grammar-and-identifiability.md").read_text(encoding="utf-8")
        self.assertIn("UNPROVEN_NO_GRAPH_PATH", ref_01)
        self.assertIn("domain_scope", ref_01)
        ref_03 = (ref_dir / "03-spacetime-quantum-continuum-and-chaos.md").read_text(encoding="utf-8")
        self.assertIn("四斜率分片线性凹齐次熵", ref_03)
        self.assertIn("dae_pde_system_class_uniqueness_undetermined", ref_03)
        self.assertIn("positive_lyapunov_and_global_contraction_inconsistent", ref_03)

        col_00 = (col_dir / "00-index-and-methodology.md").read_text(encoding="utf-8")
        self.assertIn("451 条公开定理：CoreSignatures 248 条、GeneratedLexicon 105 条、CaseWitnesses 98 条", col_00)
        self.assertIn("UNPROVEN_NO_GRAPH_PATH", col_00)
        self.assertIn("domain_scope", col_00)
        col_06 = (col_dir / "06-continuum-jump-closure-and-scale.md").read_text(encoding="utf-8")
        self.assertIn("四斜率分片线性凹齐次熵", col_06)

        res_refs = lexicon_engine.verify_reference_manuals(ref_dir, LEXICON_DIR, LEAN_DIR)
        self.assertTrue(res_refs["ok"], res_refs["errors"])
        res_cols = lexicon_engine.verify_column_articles(col_dir, LEXICON_DIR, CASES_PATH, LEAN_DIR)
        self.assertTrue(res_cols["ok"], res_cols["errors"])

        # 6) cae-axioms/SKILL.md 与 cae-history/SKILL.md 双端空时间窗（status == "no_match" 且 reason == "no_match"）推进水位与异常拦截一致
        axioms_skill = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        history_skill = (REPO_ROOT / "template" / "skills" / "cae-history" / "SKILL.md").read_text(encoding="utf-8")
        for label, s_txt in (("cae-axioms/SKILL.md", axioms_skill), ("cae-history/SKILL.md", history_skill)):
            self.assertIn("status", s_txt, label)
            self.assertIn("reason", s_txt, label)
            self.assertIn("no_match", s_txt, label)
            self.assertIn("`truncated: false`", s_txt, label)
            self.assertIn("`omitted_sessions: 0`", s_txt, label)
            self.assertIn("`truncated: true`", s_txt, label)
            self.assertIn("`omitted_sessions > 0`", s_txt if label == "cae-axioms/SKILL.md" else "`omitted_sessions > 0`", label)
            self.assertIn("`cwd_unmatched`", s_txt, label)
            self.assertIn("严禁推进 `last_reorganized_at`", s_txt, label)

    def test_v700_wave4b3b_domain_inheritance_reflexive_query_and_doc_symmetry(self) -> None:
        """覆盖 V7.0.0 4B-3b：纯字符串父假设防子假设分域收窄、混合全局与子域核对表标签、希腊与数学符号未绑定文本检出、组合 DAG 作用域校验、自反关系查询及预层/上边缘跃度文档对称性。"""
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"], state["errors"])
        by_name = {n["name_zh"]: n["cid"] for n in state["nodes"]}

        # 1) 自反关系查询 analyze_pair_paths(state, c, c) / query_relation(state, c, c)
        for sample_name in (
            "抽象点集区域",
            "正体积有限控制区域假设",
            "无源刚性平直时空背景假设",
            "伽利略变换缩放内能不变定理",
        ):
            cid = by_name[sample_name]
            r_self = lexicon_engine.query_relation(state, cid, cid)
            self.assertTrue(r_self["ok"], sample_name)
            self.assertEqual(r_self["status"], "CONSISTENT_MULTI_PATH", (sample_name, r_self))
            self.assertEqual(len(r_self["consistent_paths"]), 1, sample_name)
            self.assertEqual(r_self["consistent_paths"][0]["nodes"], [cid], sample_name)
            self.assertEqual(r_self["reverse_paths"], [], sample_name)
            self.assertEqual(r_self["epistemic_gaps"], [], sample_name)
            self.assertEqual(r_self["proven_non_entailments"], [], sample_name)

        # 2) audit_document: 纯字符串全局父假设 + 带子域子假设不得收窄父假设，混合 global 与 sub_a 不误标“限定子区域”，跨子域互斥严格阻断，纯希腊/算符文本检出未绑定
        ens_parent = by_name["静态平衡统计系综正样本测度假设"]
        ens_thm = by_name["共轭强度势梯度二次型半正定耗散与原始梯度失配定理"]
        macro_child = by_name["宏观正测度闭合连续框架相对完备价值取舍假设"]
        bal_thm = by_name["相邻控制体界面通量抵消定理"]

        flat_parent = by_name["无源刚性平直时空背景假设"]
        gal_child = by_name["正质量伽利略平行轴变换假设"]
        gal_thm = by_name["伽利略变换缩放内能不变定理"]
        gr_mutex = by_name["动态时空度规曲率响应假设"]
        gr_thm = by_name["有源动态度规偏离平直背景定理"]

        with tempfile.TemporaryDirectory(prefix="test-w4b3b-") as tmp:
            td = Path(tmp).resolve()
            prose_ok = "共轭强度势梯度二次型半正定耗散与原始梯度失配定理。相邻控制体界面通量抵消定理。\n"
            doc_ok = td / "mixed_global_sub.md"
            doc_ok.write_text(prose_ok, encoding="utf-8")
            sha_ok = hashlib.sha256(doc_ok.read_bytes()).hexdigest()
            s_ens = prose_ok.index("共轭强度势梯度二次型半正定耗散与原始梯度失配定理")
            s_bal = prose_ok.index("相邻控制体界面通量抵消定理")
            all_params = {
                "R": "有序实数环", "O": "序结构", "L": "昂萨格矩阵",
                "gp": "强度梯度", "gr": "原始梯度", "gs": "对称梯度",
                "K1": "子域一", "K2": "子域二", "b1": "边界一", "b2": "边界二",
                "Q": "广延量", "s1": "源项一", "s2": "源项二",
                "m": "正质量", "q": "广义坐标", "e": "内能", "q1": "变换坐标", "e1": "变换内能",
                "gf": "平直度规", "gc": "弯曲度规", "K": "时空区域",
            }
            lock_ok = td / "mixed_global_sub.lexlock.json"
            lock_ok.write_text(
                json.dumps({
                    "doc_sha256": sha_ok,
                    "scope": {
                        "params": all_params,
                        "hypotheses": [
                            ens_parent,
                            {"cid": macro_child, "domain_scope": "sub_a"},
                        ],
                    },
                    "bindings": [
                        {
                            "span": [s_ens, s_ens + len("共轭强度势梯度二次型半正定耗散与原始梯度失配定理")],
                            "surface": "共轭强度势梯度二次型半正定耗散与原始梯度失配定理",
                            "cid": ens_thm,
                        },
                        {
                            "span": [s_bal, s_bal + len("相邻控制体界面通量抵消定理")],
                            "surface": "相邻控制体界面通量抵消定理",
                            "cid": bal_thm,
                            "domain_scope": "sub_a",
                        },
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            rep_ok = lexicon_engine.audit_document(LEXICON_DIR, doc_ok, lock_ok)
            self.assertTrue(rep_ok["ok"], rep_ok["violations"])
            table_lines = rep_ok["audit_table_md"].splitlines()
            ens_line = next(ln for ln in table_lines if ens_parent in ln and ln.startswith("- "))
            self.assertNotIn("限定子区域", ens_line, ens_line)
            bal_hyp_cid = by_name["不交剖分控制体广延量可加平衡假设"]
            bal_line = next(ln for ln in table_lines if bal_hyp_cid in ln and ln.startswith("- "))
            self.assertIn("限定子区域：`sub_a`", bal_line, bal_line)

            # 纯字符串全局父假设 + sub_a 子假设 + sub_b 互斥假设：必须检出 CHAIN_HYPOTHESIS_CONTRADICTION
            prose_boom = "伽利略变换缩放内能不变定理。有源动态度规偏离平直背景定理。\n"
            doc_boom = td / "parent_global_mutex_sub.md"
            doc_boom.write_text(prose_boom, encoding="utf-8")
            sha_boom = hashlib.sha256(doc_boom.read_bytes()).hexdigest()
            s_gal = prose_boom.index("伽利略变换缩放内能不变定理")
            s_gr = prose_boom.index("有源动态度规偏离平直背景定理")
            lock_boom = td / "parent_global_mutex_sub.lexlock.json"
            lock_boom.write_text(
                json.dumps({
                    "doc_sha256": sha_boom,
                    "scope": {
                        "params": all_params,
                        "hypotheses": [
                            flat_parent,
                            {"cid": gal_child, "domain_scope": "sub_a"},
                            {"cid": gr_mutex, "domain_scope": "sub_b"},
                        ],
                    },
                    "bindings": [
                        {
                            "span": [s_gal, s_gal + len("伽利略变换缩放内能不变定理")],
                            "surface": "伽利略变换缩放内能不变定理",
                            "cid": gal_thm,
                            "domain_scope": "sub_a",
                        },
                        {
                            "span": [s_gr, s_gr + len("有源动态度规偏离平直背景定理")],
                            "surface": "有源动态度规偏离平直背景定理",
                            "cid": gr_thm,
                            "domain_scope": "sub_b",
                        },
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            rep_boom = lexicon_engine.audit_document(LEXICON_DIR, doc_boom, lock_boom)
            self.assertFalse(rep_boom["ok"], rep_boom)
            self.assertIn("CHAIN_HYPOTHESIS_CONTRADICTION", {v["code"] for v in rep_boom["violations"]})

            # 纯希腊字母与数学算符构成的未绑定断言须置 has_unbound_prose = True
            err_thm = by_name["近似解误差上界定理"]
            prose_greek = "∀ α ∈ Ω, ∇ · σ = β。近似解误差上界定理。\n"
            doc_greek = td / "greek_unbound.md"
            doc_greek.write_text(prose_greek, encoding="utf-8")
            s_err = prose_greek.index("近似解误差上界定理")
            lock_greek = td / "greek_unbound.lexlock.json"
            lock_greek.write_text(
                json.dumps({
                    "doc_sha256": hashlib.sha256(doc_greek.read_bytes()).hexdigest(),
                    "scope": {
                        "params": {"d": "L2度量", "g": "增益映射", "r": "残差泛函", "u": "近似解", "u0": "参考解", "b": "上界"},
                        "hypotheses": [],
                    },
                    "bindings": [
                        {
                            "span": [s_err, s_err + len("近似解误差上界定理")],
                            "surface": "近似解误差上界定理",
                            "cid": err_thm,
                        }
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            rep_greek = lexicon_engine.audit_document(LEXICON_DIR, doc_greek, lock_greek)
            self.assertTrue(rep_greek["ok"], rep_greek["violations"])
            self.assertTrue(rep_greek["has_unbound_prose"])
            self.assertIn("文档含未绑定文本，不作全文无额外假设背书", rep_greek["audit_table_md"])

            # 3) evaluate_sequent_ir: 纯字符串全局父假设防子假设收窄 + 跨子域互斥阻断 + 组合 DAG dag_hyps 作用域越界拦截
            base_ir = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Elem"}],
                "operators": [{"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"}],
                "claimed_premises": [{"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]}],
                "steps": [
                    {
                        "id": "s_glob",
                        "concept_cids": [ens_thm],
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [],
                        "output": ["app", "P", [["var", "x"]]],
                        "source": "open_premise",
                    }
                ],
                "target_step_id": "s_glob",
            }
            ir_parent_ok = {
                **base_ir,
                "allowed_hypotheses": [
                    ens_parent,
                    {"cid": macro_child, "domain_scope": "sub_a"},
                ],
            }
            res_parent_ok = sequent_engine.evaluate_sequent_ir(
                ir_parent_ok, td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR
            )
            self.assertTrue(res_parent_ok["ok"], res_parent_ok)

            ir_parent_boom = {
                **base_ir,
                "allowed_hypotheses": [
                    flat_parent,
                    {"cid": gal_child, "domain_scope": "sub_a"},
                    {"cid": gr_mutex, "domain_scope": "sub_b"},
                ],
                "steps": [
                    {
                        "id": "s_sub_a",
                        "domain_scope": "sub_a",
                        "concept_cids": [gal_thm],
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [],
                        "output": ["app", "P", [["var", "x"]]],
                        "source": "open_premise",
                    }
                ],
                "target_step_id": "s_sub_a",
            }
            res_parent_boom = sequent_engine.evaluate_sequent_ir(
                ir_parent_boom, td, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR
            )
            self.assertFalse(res_parent_boom["ok"], res_parent_boom)
            self.assertEqual(res_parent_boom["error_code"], "CHAIN_HYPOTHESIS_CONTRADICTION")

            # 组合 DAG 内核重放 dag_hyps 越出 allowed_hypotheses 子域时必须抛出 UNDECLARED_HYPOTHESIS_CONE
            proof_lean = td / "SubProof.lean"
            proof_lean.write_text(
                "set_option autoImplicit false\n"
                "theorem sub_id (Elem : Type) (P : Elem → Prop) (x : Elem) (h : P x) : P x := h\n",
                encoding="utf-8",
            )

            def fake_lean_runner(*_args: object, **_kwargs: object) -> dict[str, object]:
                return {"ok": True}

            ir_dag_leak = {
                "schema": "typed_sequent_dag_ir_v1",
                "allowed_hypotheses": [{"cid": gr_mutex, "domain_scope": "sub_a"}],
                "sorts": [{"name": "Elem"}],
                "operators": [{"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"}],
                "claimed_premises": [{"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]}],
                "steps": [
                    {
                        "id": "s_prem",
                        "domain_scope": "sub_a",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [],
                        "output": ["app", "P", [["var", "x"]]],
                        "source": "open_premise",
                    },
                    {
                        "id": "s_obj",
                        "domain_scope": "sub_a",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [["app", "P", [["var", "x"]]]],
                        "output": ["app", "P", [["var", "x"]]],
                        "source": "object_proof",
                        "input_steps": ["s_prem"],
                        "proof": {
                            "kind": "lean_file",
                            "file": "SubProof.lean",
                            "theorem": "sub_id",
                        },
                    },
                    {
                        "id": "s_end",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [["app", "P", [["var", "x"]]]],
                        "output": ["app", "P", [["var", "x"]]],
                        "source": "standard_sig",
                        "rule": "id",
                        "input_steps": ["s_obj"],
                    },
                ],
                "target_step_id": "s_end",
            }
            from unittest import mock
            with mock.patch.object(
                sequent_engine,
                "_compile_dag_to_lean",
                return_value={
                    "compiled": True,
                    "used_cae_constants": [f"CaeAxioms.Generated.thm_{gr_thm}"],
                    "used_arith_carriers": [],
                },
            ), mock.patch.object(
                sequent_engine.sequent_lean,
                "_audit_project_lean_proof",
                return_value={
                    "ok": True,
                    "compiled_lean_binding": True,
                    "lean_binding": "sub_id",
                    "used_cae_constants": [],
                    "used_arith_carriers": [],
                },
            ):
                res_dag_leak = sequent_engine.evaluate_sequent_ir(
                    ir_dag_leak, td, run_lean=True, lean_runner=fake_lean_runner,
                    lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
                )
            self.assertFalse(res_dag_leak["ok"], res_dag_leak)
            self.assertEqual(res_dag_leak["error_code"], "UNDECLARED_HYPOTHESIS_CONE")

        # 4) 文档对称性：cae-axioms/SKILL.md 括号作用域与字段名对齐，02 参考手册与 09 专栏区分一般预层与 overlap_compat
        ax_skill_txt = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("前者的 `index.current` 与后者的 `index_current` 均为 `true`", ax_skill_txt)
        self.assertIn("`omitted_sessions > 0`", ax_skill_txt)
        ref02_txt = (SKILL_ROOT / "references" / "02-pure-math-and-generalized-nlp.md").read_text(encoding="utf-8")
        col09_txt = (REPO_ROOT / "docs" / "axiom-column" / "09-sheaf-manifold-riemann-and-sde.md").read_text(encoding="utf-8")
        self.assertIn("overlap_compat", ref02_txt)
        self.assertIn("overlap_compat", col09_txt)


if __name__ == "__main__":
    unittest.main()

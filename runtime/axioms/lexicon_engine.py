# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""受控自然语言词表有向无环图核验、结构内容摘要、Lean 4.36.0 单源导出、文稿前提与课题活档案核对引擎。"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote

try:
    from runtime.l0_core import core
except ImportError:
    import core  # type: ignore[no-redef]

VALID_LAYERS = frozenset({"L0", "L1", "L2H", "L2E", "L3", "X"})
VALID_GCLASSES = frozenset({"G1", "G2", "G3", "G4", "G5"})
VALID_CATEGORIES = frozenset({"P", "D", "T", "H", "X"})
VALID_CASE_KINDS = frozenset({"positive", "counterexample", "fallacy"})
CATEGORY_ALLOWED_LAYERS: dict[str, frozenset[str]] = {
    "P": frozenset({"L0", "L1"}),
    "D": frozenset({"L0", "L1", "L2H", "L2E", "L3"}),
    "T": frozenset({"L0", "L1", "L2H", "L2E", "L3"}),
    "H": frozenset({"L2H", "L2E", "L3"}),
    "X": frozenset({"X"}),
}

_CASE_ID_RE = re.compile(r"^CAE-(L0|L1|L2H|L2E|L3)-\d{4}$")
_STRIP_PUNCT_RE = re.compile(r"[\s，。；、：（）()]+")
_CLAIM_STRIP_PUNCT_RE = re.compile(r"[\s，。；、：,;:]+|(?<![0-9])\.|\.(?![0-9])")
_ASCII_IDENT_CHAR_RE = re.compile(r"[A-Za-z0-9_]")
_LEAN_MOD_ONLY_RE = re.compile(r"^\s*(private|protected)\s*$")
_LEAN_DECL_RE = re.compile(
    r"^\s*(?:(private|protected)\s+)?(theorem|lemma)\s+([A-Za-z_][A-Za-z0-9_'.]*)(?=\s|[:(\[{]|$)"
)
_LEAN_NS_RE = re.compile(r"^\s*namespace\s+([A-Za-z_][A-Za-z0-9_'.]*)(?=\s|$)")
_LEAN_SEC_RE = re.compile(r"^\s*section(?:\s+([A-Za-z_][A-Za-z0-9_'.]*))?\s*$")
_LEAN_END_RE = re.compile(r"^\s*end(?:\s+([A-Za-z_][A-Za-z0-9_'.]*))?\s*$")

# 显式按概念名称、层级、类别、种子键、参数名、参数类型与结构摘要 CID 锁定的 Lean 绑定注册表（禁止空绑定、未知绑定、同类语义互换、参数类型变更与受控结论篡改）
LEAN_BINDING_SPECS: dict[str, dict[str, Any]] = {
    # L0 (10)
    "poly_set": {"name_zh": "集合", "layer": "L0", "cat": "P", "seed_key": "L0.Set", "params": (), "param_types": (), "expected_cid": "h_791b66a85564"},
    "poly_elem": {"name_zh": "元素", "layer": "L0", "cat": "P", "seed_key": "L0.Element", "params": (), "param_types": (), "expected_cid": "h_8bf6bdf1480d"},
    "poly_prop": {"name_zh": "命题", "layer": "L0", "cat": "P", "seed_key": "L0.Prop", "params": (), "param_types": (), "expected_cid": "h_2f5a7805af21"},
    "poly_mem": {"name_zh": "属于", "layer": "L0", "cat": "P", "seed_key": "L0.Mem", "params": ("x", "S"), "param_types": ("元素", "集合"), "expected_cid": "h_58eb1e83aad5"},
    "poly_eq": {"name_zh": "相等", "layer": "L0", "cat": "P", "seed_key": "L0.Eq", "params": ("a", "b"), "param_types": ("元素", "元素"), "expected_cid": "h_986b6090b2a3"},
    "poly_map": {"name_zh": "映射", "layer": "L0", "cat": "D", "seed_key": "", "params": ("A", "B"), "param_types": ("集合", "集合"), "expected_cid": "h_e7160d0f5851"},
    "poly_entails": {"name_zh": "蕴涵", "layer": "L0", "cat": "D", "seed_key": "", "params": ("T", "P"), "param_types": ("集合", "命题"), "expected_cid": "h_63eb6a8876a7"},
    "poly_undetermined": {"name_zh": "语义待定状态", "layer": "L0", "cat": "D", "seed_key": "", "params": ("T", "P"), "param_types": ("集合", "命题"), "expected_cid": "h_a14bf031dcb3"},
    "thm_forall_antitone": {"name_zh": "全称量词论域反变性", "layer": "L0", "cat": "T", "seed_key": "", "params": ("A", "B", "P"), "param_types": ("集合", "集合", "命题"), "expected_cid": "h_b427c1732520"},
    "thm_subordinate_conjunction": {"name_zh": "下位附加约束合取反驳界", "layer": "L0", "cat": "T", "seed_key": "", "params": ("T", "U", "S"), "param_types": ("集合", "命题", "命题"), "expected_cid": "h_90bac4c0df18"},
    # L1 (15)
    "poly_ordered_domain": {"name_zh": "有序值域", "layer": "L1", "cat": "P", "seed_key": "L1.OrderedDomain", "params": (), "param_types": (), "expected_cid": "h_67562b27535e"},
    "poly_zero": {"name_zh": "零元", "layer": "L1", "cat": "P", "seed_key": "L1.Zero", "params": (), "param_types": (), "expected_cid": "h_d9900eed1ea9"},
    "concrete_int": {"name_zh": "整数", "layer": "L1", "cat": "P", "seed_key": "L1.Int", "params": (), "param_types": (), "expected_cid": "h_cfd26ff262cb"},
    "poly_le": {"name_zh": "小于等于", "layer": "L1", "cat": "P", "seed_key": "L1.Le", "params": ("a", "b"), "param_types": ("有序值域", "有序值域"), "expected_cid": "h_75bde5661c94"},
    "poly_region": {"name_zh": "空间区域", "layer": "L1", "cat": "P", "seed_key": "L1.Region", "params": (), "param_types": (), "expected_cid": "h_37723fc49670"},
    "poly_state": {"name_zh": "状态", "layer": "L1", "cat": "P", "seed_key": "L1.State", "params": (), "param_types": (), "expected_cid": "h_66c1787f3acf"},
    "poly_metric": {"name_zh": "度量", "layer": "L1", "cat": "D", "seed_key": "", "params": ("S", "d"), "param_types": ("集合", "映射"), "expected_cid": "h_1ae4372631f4"},
    "poly_functional": {"name_zh": "泛函", "layer": "L1", "cat": "D", "seed_key": "", "params": ("S",), "param_types": ("集合",), "expected_cid": "h_861fd4ca6f23"},
    "sublevel_step": {"name_zh": "泛函单步不增", "layer": "L1", "cat": "D", "seed_key": "", "params": ("phi", "u0", "u1"), "param_types": ("泛函", "状态", "状态"), "expected_cid": "h_1d8a3785f913"},
    "inverse_stability": {"name_zh": "离散算子逆有界性", "layer": "L1", "cat": "D", "seed_key": "", "params": ("d", "g", "r", "e"), "param_types": ("度量", "映射", "有序值域", "有序值域"), "expected_cid": "h_c1daf44910be"},
    "residual_bound": {"name_zh": "局部截断残差界", "layer": "L1", "cat": "D", "seed_key": "", "params": ("d", "r", "b"), "param_types": ("度量", "有序值域", "有序值域"), "expected_cid": "h_aff6e1e89d3f"},
    "thm_error_bound": {"name_zh": "离散解误差上界", "layer": "L1", "cat": "T", "seed_key": "", "params": ("d", "g", "e", "b"), "param_types": ("度量", "映射", "有序值域", "有序值域"), "expected_cid": "h_e64b8f21fa08"},
    "thm_coercive_bridge": {"name_zh": "泛函误差强制转换条件", "layer": "L1", "cat": "T", "seed_key": "", "params": ("D", "phi", "err", "g", "u0", "u1"), "param_types": ("集合", "泛函", "泛函", "映射", "状态", "状态"), "expected_cid": "h_417176ddb439"},
    "thm_idempotent_proj": {"name_zh": "幂等线性投影零空间保持", "layer": "L1", "cat": "T", "seed_key": "", "params": ("P", "u", "w"), "param_types": ("映射", "状态", "状态"), "expected_cid": "h_68491667da91"},
    "thm_antisym_cancel": {"name_zh": "反对称对偶项求和抵消恒等式", "layer": "L1", "cat": "T", "seed_key": "", "params": ("a1", "a2", "f", "nf"), "param_types": ("元素", "元素", "元素", "元素"), "expected_cid": "h_90cc97f4a554"},
    # L2H (8)
    "hyp_additive_region": {"name_zh": "有限区域广延量可加假设", "layer": "L2H", "cat": "H", "seed_key": "", "params": ("K",), "param_types": ("空间区域",), "expected_cid": "h_55e1e5034c0b"},
    "hyp_galilean": {"name_zh": "正质量伽利略变换不变性假设", "layer": "L2H", "cat": "H", "seed_key": "", "params": ("K",), "param_types": ("空间区域",), "expected_cid": "h_db9ddb911819"},
    "thm_flux_cancel": {
        "name_zh": "相邻控制体界面通量抵消",
        "layer": "L2H",
        "cat": "T",
        "seed_key": "",
        "params": ("K",),
        "param_types": ("空间区域",),
        "expected_cid": "h_e9dd8b9f8d95",
        "required_hyp_bindings": frozenset({"hyp_additive_region", "hyp_galilean"}),
    },
    "div_free": {"name_zh": "速度场无散条件", "layer": "L2H", "cat": "D", "seed_key": "", "params": ("K", "D", "v"), "param_types": ("空间区域", "映射", "映射"), "expected_cid": "h_13e7ce841109"},
    "hyp_incompressible": {"name_zh": "不可压缩流动简化假设", "layer": "L2H", "cat": "H", "seed_key": "", "params": ("K",), "param_types": ("空间区域",), "expected_cid": "h_06087b34510a"},
    "hyp_measurable_eos": {"name_zh": "可测状态方程与输运符号假设", "layer": "L2H", "cat": "H", "seed_key": "", "params": ("K",), "param_types": ("空间区域",), "expected_cid": "h_20040cd35d57"},
    "hyp_phase_jump_balance": {
        "name_zh": "相变界面法向动量平衡假设",
        "layer": "L2H",
        "cat": "H",
        "seed_key": "",
        "params": ("K",),
        "param_types": ("空间区域",),
        "expected_cid": "h_28652b0b011a",
        "required_hyp_bindings": frozenset({"hyp_additive_region", "hyp_galilean", "hyp_phase_jump_balance"}),
    },
    "thm_phase_jump": {
        "name_zh": "相变界面法向动量跳跃条件",
        "layer": "L2H",
        "cat": "T",
        "seed_key": "",
        "params": ("K", "j", "r1", "r2", "dp"),
        "param_types": ("空间区域", "元素", "元素", "元素", "元素"),
        "expected_cid": "h_a1a8a844d547",
        "required_hyp_bindings": frozenset({"hyp_additive_region", "hyp_galilean", "hyp_phase_jump_balance"}),
    },
    # L2E (5)
    "thm_many_to_one": {"name_zh": "多对一映射不可区分性", "layer": "L2E", "cat": "T", "seed_key": "", "params": ("f", "t", "p", "a", "b"), "param_types": ("映射", "命题", "命题", "元素", "元素"), "expected_cid": "h_699f612e1542"},
    "disjoint_sets": {"name_zh": "标定数据与确认数据分离条件", "layer": "L2E", "cat": "D", "seed_key": "", "params": ("A", "B"), "param_types": ("集合", "集合"), "expected_cid": "h_0162a4b5d440"},
    "thm_multi_agent_repr": {"name_zh": "同源有损表征多代理合取不可分性", "layer": "L2E", "cat": "T", "seed_key": "", "params": ("I", "f", "P"), "param_types": ("集合", "映射", "映射"), "expected_cid": "h_a5d8c1eaefb0"},
    "thm_duhem_quine": {"name_zh": "复合假设观测失配归因非唯一性", "layer": "L2E", "cat": "T", "seed_key": "", "params": ("B", "U", "S", "p", "c", "o"), "param_types": ("集合", "命题", "命题", "映射", "映射", "元素"), "expected_cid": "h_d8b96f79dbbd"},
    "thm_full_lifecycle_cost": {
        "name_zh": "全周期总计算成本比较条件",
        "layer": "L2E",
        "cat": "T",
        "seed_key": "",
        "params": ("T", "q1", "q2", "co", "cd", "cn", "cb"),
        "param_types": ("集合", "命题", "命题", "有序值域", "有序值域", "有序值域", "有序值域"),
        "expected_cid": "h_f7aeace8c355",
    },
}

PD_LEAN_BINDINGS = frozenset(k for k, v in LEAN_BINDING_SPECS.items() if v["cat"] in ("P", "D"))
HYP_LEAN_BINDINGS = frozenset(k for k, v in LEAN_BINDING_SPECS.items() if v["cat"] == "H")
THM_LEAN_BINDINGS = frozenset(k for k, v in LEAN_BINDING_SPECS.items() if v["cat"] == "T")

# CoreSignatures.lean 中公开定理的层级登记表（防止低层案例越级绑定高层定理）
CORE_THEOREM_LAYERS: dict[str, str] = {
    "CaeAxioms.Core.semantic_trichotomy_exhaustive": "L0",
    "CaeAxioms.Core.semantic_trichotomy_disjoint": "L0",
    "CaeAxioms.Core.open_variable_undetermined_witness": "L0",
    "CaeAxioms.Core.forall_domain_antitone": "L0",
    "CaeAxioms.Core.forall_domain_overreach_counterexample": "L0",
    "CaeAxioms.Core.empty_domain_forall_not_entails_exists": "L0",
    "CaeAxioms.Core.subordinate_conjunction_refutation_scope": "L0",
    "CaeAxioms.Core.subordinate_realization_failure_preserves_upper": "L0",
    "CaeAxioms.Core.subordinate_failure_not_refutes_upper_witness": "L0",
    "CaeAxioms.Core.orderedValueDomain_nonempty": "L1",
    "CaeAxioms.Core.additiveCancelGroup_nonempty": "L1",
    "CaeAxioms.Core.sublevel_step_intro": "L1",
    "CaeAxioms.Core.coerciveBridge_nonempty": "L1",
    "CaeAxioms.Core.coercive_sublevel_to_error_bound": "L1",
    "CaeAxioms.Core.unbridged_decrease_not_error_bound": "L1",
    "CaeAxioms.Core.inverseStability_nonempty": "L1",
    "CaeAxioms.Core.discrete_error_upper_bound": "L1",
    "CaeAxioms.Core.zero_residual_nonunique_counterexample": "L1",
    "CaeAxioms.Core.pointwise_not_uniform_quantifier_order": "L1",
    "CaeAxioms.Core.per_mesh_bound_not_uniform_mesh_convergence": "L1",
    "CaeAxioms.Core.idempotentLinearProj_nonempty": "L1",
    "CaeAxioms.Core.idempotent_proj_preserves_component": "L1",
    "CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation": "L1",
    "CaeAxioms.Core.curved_parabola_chord_off_manifold_counterexample": "L1",
    "CaeAxioms.Core.antisymmetric_pair_sum_cancels": "L1",
    "CaeAxioms.Core.antisym_contact_exchange_cancels": "L1",
    "CaeAxioms.Core.positiveVolumeRegion_nonempty": "L2H",
    "CaeAxioms.Core.positiveVolumeRegion_vol_ne_zero": "L2H",
    "CaeAxioms.Core.galileanBoost_nonempty": "L2H",
    "CaeAxioms.Core.galilean_boost_rel_velocity_invariant": "L2H",
    "CaeAxioms.Core.adjacent_control_volume_flux_cancels": "L2H",
    "CaeAxioms.Core.measurableEosTransportHyp_nonempty": "L2H",
    "CaeAxioms.Core.measurable_eos_determines_closure": "L2H",
    "CaeAxioms.Core.phaseChangeJumpAssumptions_nonempty": "L2H",
    "CaeAxioms.Core.phase_change_blocks_zero_pressure_jump": "L2H",
    "CaeAxioms.Core.phase_change_jump_assumptions_nonzero": "L2H",
    "CaeAxioms.Core.phase_change_pressure_jump_nonzero_witness": "L2H",
    "CaeAxioms.Core.phase_change_pressure_jump_squared_flux_witness": "L2H",
    "CaeAxioms.Core.manyToOneMap_nonempty": "L2E",
    "CaeAxioms.Core.many_to_one_indistinguishable": "L2E",
    "CaeAxioms.Core.multi_agent_same_repr_conjunction_still_factored": "L2E",
    "CaeAxioms.Core.multi_agent_same_repr_still_indistinguishable": "L2E",
    "CaeAxioms.Core.holisticTestBundle_nonempty": "L2E",
    "CaeAxioms.Core.duhem_quine_conjunction_refutation_only": "L2E",
    "CaeAxioms.Core.duhem_quine_mismatch_not_unique_to_hyp": "L2E",
    "CaeAxioms.Core.full_lifecycle_discovery_cost_comparison": "L2E",
    "CaeAxioms.Core.online_only_speedup_not_full_lifecycle_advantage": "L2E",
}

_CONCRETE_BINDING_TOKEN_RE = re.compile(r"(?:^|_)(?:int|nat|bool|concrete)(?:$|_)", re.I)

# 上游公共层反下位课题污染规则（区分 URI 与本机盘符，覆盖中文相邻标识与扩展源码后缀）
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u2060]")
_WHITELISTED_PUBLIC_FILES = frozenset({"CoreSignatures.lean", "GeneratedLexicon.lean", "KernelAudit.lean"})
_HTTP_URI_RE = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&*+=%]+", re.I)
_CODE_FILE_EXTS = (
    r"py|c|cc|cpp|h|hpp|f90|f|jl|m|rs|go|js|jsx|ts|tsx|vue|kt|swift|rb|php|lua|sql|cu|cuh|hip|"
    r"sh|ps1|csv|h5|vtk|npz|pt|ckpt|ipynb|toml|yaml|yml|json|jsonl|md"
)
_UPSTREAM_ABS_PATH_RE = re.compile(
    r"(?:(?<![A-Za-z])[A-Za-z]:[/\\]|\\\\[A-Za-z0-9._-]+\\|"
    r"(?<![A-Za-z0-9_./-])/(?:home|Users|mnt/[a-z]|tmp|opt|var|etc|root|data|srv|proc|sys|dev|usr|bin|lib|Volumes)/|"
    r"(?<![A-Za-z0-9_./-])/[A-Za-z][A-Za-z0-9_.-]*/[A-Za-z0-9_.-]+|"
    r"~/|%LOCALAPPDATA%|file://|%2e%2e)",
    re.I,
)
_UPSTREAM_LOCAL_CODE_PATH_RE = re.compile(
    rf"(?<![A-Za-z0-9_])(?:\.cae/project_anchors\.md|"
    rf"(?:[A-Za-z0-9_\u4e00-\u9fff.-]+/)+(?:[A-Za-z0-9_\u4e00-\u9fff.-]+\.(?:{_CODE_FILE_EXTS}))|"
    rf"[A-Za-z0-9_\u4e00-\u9fff.-]+\.(?:py|c|cc|cpp|h|hpp|f90|jl|m|rs|go|js|jsx|ts|tsx|sh|ps1|csv|h5|vtk|npz|pt|ckpt|ipynb)(?![A-Za-z0-9_]))",
    re.I,
)
_UPSTREAM_LINE_CITE_RE = re.compile(
    rf"(?:[A-Za-z0-9_\u4e00-\u9fff.-]+\.(?:{_CODE_FILE_EXTS}|lean)(?:#L\d+(?:-L?\d+)?|:\d+(?:-\d+)?|\(\d+\)|::[A-Za-z_][A-Za-z0-9_]*))",
    re.I,
)
_UPSTREAM_COMMIT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:commit|提交|rev|git\s*sha)\s*[:=#：]?\s*[0-9a-f]{7,40}(?![0-9a-fA-F])",
    re.I,
)
_UPSTREAM_BATCH_ID_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_])(?:batch|run|exp|trial|ckpt|checkpoint)[-_]\d{4,}[-_A-Za-z0-9]*|"
    r"(?:现役批次|实验批次|数据批次|算例批次)\s*[:=：]\s*[A-Za-z0-9_-]{3,})",
    re.I,
)
_L0_CONCRETE_CLAIM_RE = re.compile(
    r"(?:限定为|绑定为|取值于?|载体(?:仅|均)?为)\s*(?:[A-Za-z0-9_、，,/\s]{0,16})?(?:Int|Bool|Nat|整数)",
    re.I,
)

# 课题层活档案 (.cae/project_anchors.md) 规范常量
REQUIRED_ANCHOR_HEADINGS: tuple[str, ...] = (
    "一、上位问题与核心建模假设",
    "二、现役数据批次与单源指针",
    "三、下位实现约定与表示边界",
    "四、已否决支线与待提纯反例",
)
_STACKED_PATCH_HEADING_RE = re.compile(
    r"(?:补充更新|临时补丁|追加说明|增量补充|后续补丁|热修说明|补丁记录|增量追加|临时追加)"
)
_ANCHOR_TZ_DATETIME_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?(Z|([+-])(\d{2}):(\d{2}))$"
)
_ANCHOR_CODE_EXT = (
    r"(?:py|c|cc|cpp|h|hpp|f90|f|jl|m|rs|go|js|jsx|ts|tsx|sh|ps1|lean|toml|yaml|yml|json|jsonl|cmake|md|txt)"
)
_ANCHOR_SEC1_LINE_CITE_RE = re.compile(
    rf"(?:[A-Za-z0-9_\u4e00-\u9fff./-]+\.{_ANCHOR_CODE_EXT}(?:#L\d+(?:-L?\d+)?|:\d+(?:-\d+)?|\(\d+\)|::[A-Za-z_][A-Za-z0-9_]*|"
    rf"\s*第\s*\d+\s*行|\s+lines?\s+\d+)|#L\d+(?:-L?\d+)?(?![A-Za-z0-9_])|(?:^|[\s（(：，])第\s*\d+\s*行)",
    re.I,
)
_ANCHOR_SEC1_IMPL_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"(?:[A-Za-z0-9_\u4e00-\u9fff.*?-]+/)+[A-Za-z0-9_\u4e00-\u9fff.*?-]+\.(?:py|c|cc|cpp|h|hpp|f90|f|jl|m|rs|go|js|jsx|ts|tsx|sh|ps1)|"
    r"[A-Za-z0-9_\u4e00-\u9fff.*?-]+\.(?:py|cc|cpp|hpp|f90|jl|rs|go|js|jsx|ts|tsx|sh|ps1)"
    r")(?![A-Za-z0-9_])",
    re.I,
)
_ANCHOR_SEC1_CLI_RE = re.compile(
    r"(?:^|[\s`('\"：:；;，,。！？!?（])(?:"
    r"(?:python(?:3(?:\.\d+)?)?|pytest|git|cmake|make|bash|pwsh|powershell|mpirun|srun|uv|pip|cargo)\s+[-\w./\\]+|"
    r"\.[\\/][A-Za-z0-9_.-]+(?:\s+--?[A-Za-z0-9_-]+(?:=[^\s`'\"]+)?|\.(?:ps1|sh)))",
    re.I,
)
_ANCHOR_SEC1_VAGUE_DERIV_RE = re.compile(
    r"(?:定性跨尺度极限自动导出|低速极限自动导出|连续极限自动闭合|由母方程推出|直接推出不可压缩|自动导出|自动闭合|"
    r"临时步长|临时阈值|临时放宽|硬编码阈值|权宜补丁)"
)
_ANCHOR_SEC1_CONCRETE_CARRIER_RE = re.compile(
    r"(?:上位|所有|全部).{0,14}(?:载体|类型|域).{0,10}(?:Int|Bool|Nat|整数|布尔值?|自然数)"
)
_ANCHOR_MATH_EXTREMUM_GUARD_RE = re.compile(r"极[小大](?:值|化|点|解|元|似然|原理|原则|问题)")
_ANCHOR_VOLATILE_PROSE_RE = re.compile(
    r"(?:\b\d+\s*(?:个|条|项|组|套|次)?\s*(?:单测|单元测试|测试用例|用例|断言|assertions?|unit\s*tests?|tests?|checks?)(?:通过|失败|pass(?:ed)?|fail(?:ed)?)?|"
    r"(?:单测|单元测试|测试用例|测试数|用例数|通过数|失败数|测试总数|测试条目|断言(?:数|条数|总数)?|tests?|assertions?)\s*(?:为|[:：=共约有])?\s*\d+(?![0-9])(?!\s*(?:维|阶|相|重|层|节|步))|"
    r"(?:单测|单元测试|测试用例|测试|用例|断言)\s*(?:通过|失败|完成|执行|覆盖)\s*(?:为|[:：=共约有])?\s*\d+(?![0-9])(?!\s*(?:维|阶|相|重|层|节|步))|"
    r"(?:当前|目前|共|累计)\s*(?:完成|通过|执行|运行|新增|包含)?\s*\d+\s*(?:个|条|项|组|套|次)?\s*(?:单测|单元测试|测试用例|测试|断言|用例|通过|失败)|"
    r"(?:通过率|覆盖率)\s*(?:为|[:：=])?\s*\d+(?:\.\d+)?%|"
    r"(?:加速比|提速|加速)\s*(?:为|达|约|[:：=])?\s*\d+(?:\.\d+)?\s*(?:倍|x|X|\u00d7)|"
    r"(?:耗时|运行时间)\s*(?:为|约|[:：=])?\s*\d+(?:\.\d+)?\s*(?:秒|分钟|小时|ms|s|min)|"
    r"\d+\s*/\s*\d+\s*(?:通过|pass(?:ed)?|单测|单元测试|测试|断言)|"
    r"(?:全部通过|零失败|0\s*failed))",
    re.I,
)
_ANCHOR_VOLATILE_TABLE_KEY_RE = re.compile(
    r"(?:单测|单元测试|测试数|测试用例|用例数|断言|通过数|失败数|覆盖率|通过率|加速比|耗时|assertions?|unit\s*tests?|tests?|passed|failed|speedup)",
    re.I,
)
_ANCHOR_NUMERIC_CELL_RE = re.compile(
    r"^\s*\d+(?:\.\d+)?(?:\s*/\s*\d+|%|\s*(?:个|条|项|组|套|倍|x|X|\u00d7|秒|s|ms))?\s*$"
)
_ANCHOR_PLACEHOLDER_TOKEN_RE = re.compile(
    r"(?:\b(?:TODO|FIXME|TBD|XXX)\b|\?\?\?|待补(?:充)?|待填(?:写)?|"
    r"<(?:[A-Z][A-Z0-9_:-]{1,30}|YYYY-MM-DD[^>]{0,20}|[^<>\s/]{0,16}(?:填|替换|路径|批次|日期|说明|课题|链接|名称|时间|待)[^<>]{0,16})>)"
)
_ANCHOR_LOCAL_ABS_PATH_RE = re.compile(
    r"(?:(?<![A-Za-z])[A-Za-z]:[/\\]|\\\\[A-Za-z0-9._-]+\\|"
    r"(?<![A-Za-z0-9_./-])/(?:home|Users|mnt/[a-z]|tmp|opt|var|etc|root|data|srv|proc|sys|dev|usr|bin|lib|Volumes)/|"
    r"(?<![A-Za-z0-9_./-])/[A-Za-z][A-Za-z0-9_.-]*/[A-Za-z0-9_.-]+|"
    r"~/|%LOCALAPPDATA%|file://)",
    re.I,
)
# 与仓库语体基线保持一致的禁用包装词（以转义码点存放，避免源文本触发静态扫描）
_ANCHOR_BANNED_TERMS: tuple[str, ...] = (
    "\u5b88\u536b", "\u6df7\u5408\u7ea4\u7ef4", "\u7a84\u8f93\u51fa", "\u53cc\u6865",
    "\u6865\u63a5\u6001\u5c04", "\u4f20\u67d3\u95ed\u5305", "\u5047\u8bbe\u8840\u7edf",
    "\u5f00\u653e\u7f3a\u53e3", "\u5224\u6b7b\u5e9f\u4e49", "\u72b6\u6001\u5143",
    "\u4f34\u751f\u6838\u9500", "\u771f\u89e3\u8bef\u5dee", "\u8ddd\u79bb\u5ea6\u91cf",
    "\u515c\u5e95", "\u62a4\u680f", "\u95e8\u7981", "\u6253\u901a", "\u5168\u7eff",
    "\u843d\u76d8", "\u6f0f\u5f39\u5361", "\u780d\u6389", "\u9020\u8f6e\u5b50",
    "\u660e\u724c", "\u88f8\u7528", "\u91ce\u5b57", "\u96ea\u5d29", "\u4f2a\u8bc1\u4e07\u7269",
    "\u5b9e\u8dd1", "\u771f\u5185\u6838", "\u5f3a\u68c0", "\u786c\u5951\u7ea6",
    "\u4e8b\u4ef6\u5951\u7ea6", "\u9884\u8bbe\u5951\u7ea6", "\u94a9\u5b50\u5951\u7ea6",
    "\u552f\u4e00\u771f\u6e90", "\u5355\u6e90\u771f\u6e90", "\u7248\u672c\u771f\u6e90",
    "\u5bf9\u7b49\u5de5\u5175", "\u6307\u5b9a\u5f02\u7aef", "\u5f02\u7aef\u534f\u4f5c",
    "\u8584\u5165\u53e3", "\u951a\u5b9a", "\u9ed1\u6d1e", "\u5de1\u68c0", "\u5957\u5a03",
)


def _normalize_scan_text(text: str) -> str:
    """移除零宽字符并将全角 ASCII 归一为半角，防止反污染扫描被字符变形绕过。"""
    cleaned = _ZERO_WIDTH_RE.sub("", text or "")
    out: list[str] = []
    for ch in cleaned:
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:
            out.append(chr(code - 0xFEE0))
        elif code == 0x3000:
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def _validate_lean_comment_text(text: str) -> str | None:
    """校验待写入 Lean 文档注释的文本，拒绝闭合符、嵌套起止符与控制字符。"""
    if "-/" in text or "/-" in text:
        return "文本包含 Lean 块注释界定符 '-/' 或 '/-'"
    for ch in text:
        code = ord(ch)
        if code < 32 or code == 127:
            return f"文本包含非法控制字符 (0x{code:02x})"
    return None


def _detect_upstream_l3_pollution(text: str) -> list[str]:
    """检测上游公共词表与公共案例库中不应出现的具体课题路径、提交哈希或实验批次号（豁免 http(s) URI）。"""
    norm = _normalize_scan_text(text)
    for wf in _WHITELISTED_PUBLIC_FILES:
        norm = norm.replace(wf, "")
    norm_no_http = _HTTP_URI_RE.sub("", norm)
    hits: list[str] = []
    if _UPSTREAM_ABS_PATH_RE.search(norm_no_http):
        hits.append("absolute_or_machine_path")
    if _UPSTREAM_LOCAL_CODE_PATH_RE.search(norm_no_http):
        hits.append("project_code_or_data_path")
    if _UPSTREAM_LINE_CITE_RE.search(norm_no_http):
        hits.append("code_line_citation")
    if _UPSTREAM_COMMIT_RE.search(norm_no_http):
        hits.append("git_commit_hash")
    if _UPSTREAM_BATCH_ID_RE.search(norm_no_http):
        hits.append("experiment_batch_id")
    return hits


def _is_concrete_carrier_binding(binding: str) -> bool:
    return bool(binding and _CONCRETE_BINDING_TOKEN_RE.search(binding))


def compute_concept_cid(node: dict[str, Any]) -> str:
    """按概念的规范化结构计算截断 SHA-256 摘要 h_<12hex>（不纳入自然语言词面字符串）。"""
    cat = str(node.get("cat") or "")
    raw_params = node.get("params")
    params_list = raw_params if isinstance(raw_params, list) else []
    params_norm = [
        {"type_cid": str(p.get("type_cid") or ""), "prep": str(p.get("prep") or "")}
        for p in params_list
        if isinstance(p, dict)
    ]
    raw_conds = node.get("conditions")
    conds_list = raw_conds if isinstance(raw_conds, list) else []
    raw_unspec = node.get("unspecified")
    unspec_list = raw_unspec if isinstance(raw_unspec, list) else []
    raw_dtoks = node.get("def_tokens")
    dtoks_list = raw_dtoks if isinstance(raw_dtoks, list) else []
    payload = {
        "layer": str(node.get("layer") or ""),
        "gclass": str(node.get("gclass") or ""),
        "cat": cat,
        "seed_key": str(node.get("seed_key") or "") if cat in ("P", "X") else "",
        "params": params_norm,
        "conditions": sorted(str(x) for x in conds_list),
        "unspecified": sorted(str(x) for x in unspec_list),
        "def_tokens": [str(x) for x in dtoks_list],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "h_" + hashlib.sha256(raw).hexdigest()[:12]


def load_grammar_core(lexicon_dir: Path) -> dict[str, Any]:
    path = lexicon_dir / "grammar_core.json"
    data = json.loads(core.read_bounded_bytes(path, 256 * 1024).decode("utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema") != "cae_grammar_core_v1":
        raise ValueError(f"语法核心表格式无效: {path}")
    order_map = data.get("layers_order")
    if not isinstance(order_map, dict) or not order_map:
        raise ValueError(f"语法核心表缺少有效的 layers_order: {path}")
    if set(order_map.keys()) != VALID_LAYERS:
        missing = sorted(VALID_LAYERS - set(order_map.keys()))
        extra = sorted(set(order_map.keys()) - VALID_LAYERS)
        raise ValueError(f"语法核心表 layers_order 必须精确包含全部层级: missing={missing}, extra={extra}")
    for lname, lord in order_map.items():
        if not isinstance(lord, int) or isinstance(lord, bool):
            raise ValueError(f"语法核心表层级序号必须为整数: {lname!r}={lord!r}")
    if not (
        order_map["L0"] < order_map["L1"] < order_map["L2H"] == order_map["L2E"] < order_map["L3"] < order_map["X"]
    ):
        raise ValueError(f"语法核心表 layers_order 违反单向层级偏序要求: {order_map!r}")
    disjoint_pairs = data.get("disjoint_sibling_layers")
    if not isinstance(disjoint_pairs, list):
        raise ValueError(f"语法核心表缺少有效的 disjoint_sibling_layers: {path}")
    has_l2_isolation = any(
        isinstance(pair, list) and len(pair) == 2 and {str(pair[0]), str(pair[1])} == {"L2H", "L2E"}
        for pair in disjoint_pairs
    )
    if not has_l2_isolation:
        raise ValueError(f"语法核心表 disjoint_sibling_layers 必须包含 L2H 与 L2E 分支隔离: {path}")
    return data


def load_concepts_raw(lexicon_dir: Path) -> list[dict[str, Any]]:
    path = lexicon_dir / "concepts.jsonl"
    raw = core.read_bounded_bytes(path, 8 * 1024 * 1024).decode("utf-8-sig")
    nodes: list[dict[str, Any]] = []
    for lineno, line in enumerate(raw.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        if not isinstance(obj, dict):
            raise ValueError(f"concepts.jsonl 第 {lineno} 行不是 JSON 对象")
        nodes.append(obj)
    return nodes


def _is_disjoint_branch(grammar: dict[str, Any], layer_a: str, layer_b: str) -> bool:
    for pair in grammar.get("disjoint_sibling_layers") or []:
        if isinstance(pair, list) and len(pair) == 2:
            if (layer_a == pair[0] and layer_b == pair[1]) or (layer_a == pair[1] and layer_b == pair[0]):
                return True
    return False


def is_allowed_dependency(
    grammar: dict[str, Any],
    cur_layer: str,
    cur_rank: int,
    dep_layer: str,
    dep_rank: int,
) -> bool:
    """校验单向层级偏序与同层严格前序（dep_rank < cur_rank），禁止自指与同层环。"""
    order = grammar.get("layers_order") or {}
    if cur_layer not in order or dep_layer not in order:
        return False
    if dep_layer == "X":
        return False
    if _is_disjoint_branch(grammar, cur_layer, dep_layer):
        return False
    cur_ord = int(order[cur_layer])
    dep_ord = int(order[dep_layer])
    if dep_ord < cur_ord:
        return True
    if dep_layer == cur_layer and dep_rank < cur_rank:
        return True
    return False


def segment_definition(
    def_zh: str,
    node: dict[str, Any],
    prior_name_to_cid: dict[str, str],
    grammar: dict[str, Any],
) -> tuple[list[str], str | None]:
    """将受控中文定义句按确定性最长优先切分为词元序列，出现未收录残余字符时返回错误。"""
    cleaned = _STRIP_PUNCT_RE.sub("", def_zh or "")
    if not cleaned:
        return [], "受控定义句为空"

    vocab: dict[str, str] = {}
    raw_params = node.get("params")
    for idx, p in enumerate(raw_params if isinstance(raw_params, list) else []):
        pname = str(p.get("name") or "").strip() if isinstance(p, dict) else ""
        if pname:
            vocab[pname] = f"param:{idx}"
    raw_bvars = node.get("bound_vars")
    for idx, bvar in enumerate(raw_bvars if isinstance(raw_bvars, list) else []):
        vname = str(bvar).strip() if isinstance(bvar, str) else ""
        if vname and vname not in vocab:
            vocab[vname] = f"var:{idx}"
    for cname, cid in prior_name_to_cid.items():
        if cname and cname not in vocab:
            vocab[cname] = cid
    for prep_cfg in (grammar.get("g4_prepositions") or {}).values():
        for m in prep_cfg.get("markers") or []:
            if m and m not in vocab:
                vocab[m] = f"g4:{m}"
    for tok in grammar.get("g1_logic_tokens") or []:
        if tok and tok not in vocab:
            vocab[tok] = f"g1:{tok}"

    candidates = sorted(vocab.keys(), key=len, reverse=True)
    tokens: list[str] = []
    pos = 0
    n = len(cleaned)
    while pos < n:
        matched = ""
        for cand in candidates:
            if not cleaned.startswith(cand, pos):
                continue
            end_pos = pos + len(cand)
            if cand.isascii() and end_pos < n and _ASCII_IDENT_CHAR_RE.match(cleaned[end_pos]):
                continue
            matched = cand
            break
        if not matched:
            return tokens, f"定义句在位置 {pos} 存在未收录字词: {cleaned[pos:pos + 12]}"
        tokens.append(vocab[matched])
        pos += len(matched)
    return tokens, None


def verify_lexicon(lexicon_dir: Path) -> dict[str, Any]:
    """完整核验词表结构摘要、单向无环偏序、受控定义句无剩余切分、多义消歧、绑定一致性与上下位防污染。"""
    grammar = load_grammar_core(lexicon_dir)
    try:
        nodes = load_concepts_raw(lexicon_dir)
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return {
            "ok": False,
            "concept_count": 0,
            "active_count": 0,
            "rejected_count": 0,
            "polysemy_terms": [],
            "errors": [{"code": "INVALID_CONCEPTS_JSONL", "path": str(lexicon_dir / "concepts.jsonl"), "detail": str(exc)}],
            "grammar": grammar,
            "nodes": [],
            "by_cid": {},
            "surface_index": {},
            "rejected_surface_index": {},
            "closure": {},
        }
    errors: list[dict[str, Any]] = []

    by_cid: dict[str, dict[str, Any]] = {}
    order_map: dict[str, int] = grammar.get("layers_order") or {}
    seen_layer_ranks: set[tuple[str, int]] = set()
    seen_canonical_names: set[str] = set()
    seen_seed_keys: set[str] = set()
    seen_lean_bindings: dict[str, str] = {}
    int_seed_cids: set[str] = set()

    for idx, node in enumerate(nodes):
        raw_cid_val = node.get("cid")
        cid = raw_cid_val if isinstance(raw_cid_val, str) else ""
        if not isinstance(raw_cid_val, str):
            errors.append({"code": "INVALID_FIELD_TYPE", "index": idx, "field": "cid", "expected": "str"})
        raw_name_val = node.get("name_zh")
        raw_name = raw_name_val if isinstance(raw_name_val, str) else ""
        if not isinstance(raw_name_val, str):
            errors.append({"code": "INVALID_FIELD_TYPE", "index": idx, "cid": cid, "field": "name_zh", "expected": "str"})
        name_zh = raw_name.strip()
        raw_layer = node.get("layer") if isinstance(node.get("layer"), str) else ""
        layer = raw_layer.strip()
        raw_rank = node.get("rank")
        raw_gclass = node.get("gclass") if isinstance(node.get("gclass"), str) else ""
        gclass = raw_gclass.strip()
        raw_cat = node.get("cat") if isinstance(node.get("cat"), str) else ""
        cat = raw_cat.strip()
        raw_seed_key = node.get("seed_key") if isinstance(node.get("seed_key"), str) else ""
        seed_key = raw_seed_key.strip()

        # 严格校验全部数组字段类型，严禁将裸字符串按单字符拆解从而绕过反污染扫描或触发 TypeError
        for str_list_field in ("aliases", "unspecified", "non_sequitur", "bound_vars", "conditions", "def_tokens"):
            if str_list_field in node:
                fval = node.get(str_list_field)
                if not isinstance(fval, list) or not all(isinstance(x, str) for x in fval):
                    errors.append({
                        "code": "INVALID_FIELD_TYPE",
                        "index": idx,
                        "cid": cid,
                        "field": str_list_field,
                        "expected": "list[str]",
                    })
        if "params" in node:
            pval = node.get("params")
            if not isinstance(pval, list) or not all(
                isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("type_cid"), str)
                for p in pval
            ):
                errors.append({
                    "code": "INVALID_FIELD_TYPE",
                    "index": idx,
                    "cid": cid,
                    "field": "params",
                    "expected": "list[dict[name:str,type_cid:str]]",
                })

        for fname, rval in (
            ("layer", raw_layer),
            ("gclass", raw_gclass),
            ("cat", raw_cat),
            ("seed_key", raw_seed_key),
        ):
            if rval != rval.strip():
                errors.append({"code": "INVALID_FIELD_WHITESPACE", "cid": cid, "field": fname, "value": rval})

        if not cid.startswith("h_") or len(cid) != 14:
            errors.append({"code": "INVALID_CID_FORMAT", "index": idx, "cid": cid, "name_zh": name_zh})
        elif cid in by_cid:
            errors.append({"code": "DUPLICATE_CID", "cid": cid, "name_zh": name_zh})
        else:
            by_cid[cid] = node

        if seed_key == "L1.Int":
            int_seed_cids.add(cid)
            if layer != "L1" or cat != "P":
                errors.append({
                    "code": "CONCRETE_CARRIER_POLLUTION",
                    "cid": cid,
                    "name_zh": name_zh,
                    "layer": layer,
                    "detail": "L1.Int 仅允许位于 L1 且类别为 P",
                })
        if seed_key:
            if seed_key in seen_seed_keys:
                errors.append({"code": "DUPLICATE_SEED_KEY", "cid": cid, "seed_key": seed_key})
            else:
                seen_seed_keys.add(seed_key)

        if not name_zh:
            errors.append({"code": "EMPTY_CANONICAL_NAME", "cid": cid})
        elif name_zh in seen_canonical_names:
            errors.append({"code": "DUPLICATE_CANONICAL_NAME", "cid": cid, "name_zh": name_zh})
        else:
            seen_canonical_names.add(name_zh)

        if layer not in order_map or layer not in VALID_LAYERS:
            errors.append({"code": "INVALID_LAYER", "cid": cid, "layer": layer})
        if not isinstance(raw_rank, int) or isinstance(raw_rank, bool) or raw_rank < 1:
            errors.append({"code": "INVALID_RANK", "cid": cid, "rank": raw_rank})
        elif (layer, raw_rank) in seen_layer_ranks:
            errors.append({"code": "DUPLICATE_LAYER_RANK", "cid": cid, "layer": layer, "rank": raw_rank})
        else:
            seen_layer_ranks.add((layer, raw_rank))

        if gclass not in VALID_GCLASSES:
            errors.append({"code": "INVALID_GCLASS", "cid": cid, "gclass": gclass})
        if cat not in VALID_CATEGORIES:
            errors.append({"code": "INVALID_CATEGORY", "cid": cid, "cat": cat})

        expected_cid = compute_concept_cid(node)
        if cid != expected_cid:
            errors.append({
                "code": "CID_HASH_MISMATCH",
                "cid": cid,
                "expected_cid": expected_cid,
                "name_zh": name_zh,
            })

        # 校验所有可能写入 Lean 注释的动态字段无注入字符
        for cfield, cval in (
            ("layer", raw_layer),
            ("cat", raw_cat),
            ("cid", cid),
            ("name_zh", raw_name),
            ("rejection_reason", str(node.get("rejection_reason") or "")),
        ):
            cerr = _validate_lean_comment_text(cval)
            if cerr is not None:
                errors.append({"code": "INVALID_LEAN_COMMENT_CHAR", "cid": cid, "field": cfield, "detail": cerr})
        raw_unspec = node.get("unspecified")
        unspec_scan = raw_unspec if isinstance(raw_unspec, list) else ([raw_unspec] if isinstance(raw_unspec, str) else [])
        for uitem in unspec_scan:
            cerr = _validate_lean_comment_text(str(uitem))
            if cerr is not None:
                errors.append({"code": "INVALID_LEAN_COMMENT_CHAR", "cid": cid, "field": "unspecified", "detail": cerr})

        # 上游公共层防课题细节污染检查（覆盖全部文本字段，非数组字符串亦整串扫描防逐字绕过）
        if layer != "L3":
            scan_fields: list[tuple[str, str]] = [
                ("name_zh", name_zh),
                ("disambiguation", str(node.get("disambiguation") or "")),
                ("def_zh", str(node.get("def_zh") or "")),
                ("rejection_reason", str(node.get("rejection_reason") or "")),
            ]
            for list_fname in ("aliases", "unspecified", "non_sequitur", "bound_vars"):
                lv = node.get(list_fname)
                if isinstance(lv, list):
                    for item in lv:
                        scan_fields.append((list_fname, str(item)))
                elif isinstance(lv, str):
                    scan_fields.append((list_fname, lv))
            pv = node.get("params")
            if isinstance(pv, list):
                for p in pv:
                    if isinstance(p, dict):
                        scan_fields.append(("params.name", str(p.get("name") or "")))
            elif isinstance(pv, str):
                scan_fields.append(("params", pv))
            for fname, fval in scan_fields:
                hits = _detect_upstream_l3_pollution(fval)
                if hits:
                    errors.append({
                        "code": "UPSTREAM_L3_POLLUTION",
                        "cid": cid,
                        "name_zh": name_zh,
                        "field": fname,
                        "signals": hits,
                    })

    banned_conn = [str(x) for x in (grammar.get("banned_connectives") or [])]
    banned_deg = [str(x) for x in (grammar.get("banned_degree_modifiers") or [])]
    valid_preps = set((grammar.get("g4_prepositions") or {}).keys())

    # 校验每个节点的依赖、类别允许层级、显式 Lean 绑定一致性与受控定义句切分
    for node in nodes:
        cid = str(node.get("cid") or "")
        name_zh = str(node.get("name_zh") or "").strip()
        layer = str(node.get("layer") or "").strip()
        raw_rank = node.get("rank")
        rank_valid = isinstance(raw_rank, int) and not isinstance(raw_rank, bool) and raw_rank >= 1
        rank = raw_rank if rank_valid else 0
        gclass = str(node.get("gclass") or "").strip()
        cat = str(node.get("cat") or "").strip()
        seed_key = str(node.get("seed_key") or "").strip()
        lean_binding = str(node.get("lean_binding") or "").strip()
        params = node.get("params") if isinstance(node.get("params"), list) else []
        conditions = node.get("conditions") if isinstance(node.get("conditions"), list) else []
        unspecified = node.get("unspecified") if isinstance(node.get("unspecified"), list) else []
        def_zh = str(node.get("def_zh") or "")
        def_tokens = node.get("def_tokens") if isinstance(node.get("def_tokens"), list) else []

        if cat in CATEGORY_ALLOWED_LAYERS and layer not in CATEGORY_ALLOWED_LAYERS[cat]:
            if cat == "H" and layer in ("L0", "L1"):
                errors.append({"code": "HYPOTHESIS_FORBIDDEN_IN_L0_L1", "cid": cid, "layer": layer, "name_zh": name_zh})
            elif cat == "X":
                errors.append({"code": "REJECTED_MUST_BE_LAYER_X", "cid": cid, "layer": layer})
            else:
                errors.append({"code": "CATEGORY_LAYER_FORBIDDEN", "cid": cid, "cat": cat, "layer": layer, "name_zh": name_zh})

        if cat == "P":
            if not seed_key:
                errors.append({"code": "PRIMITIVE_MISSING_SEED_KEY", "cid": cid, "name_zh": name_zh})
            if def_zh or def_tokens or conditions:
                errors.append({"code": "PRIMITIVE_MUST_HAVE_EMPTY_DEF", "cid": cid, "name_zh": name_zh})
        elif cat == "X":
            if not str(node.get("rejection_reason") or "").strip():
                errors.append({"code": "REJECTED_MISSING_REASON", "cid": cid, "name_zh": name_zh})
            continue
        else:
            if seed_key:
                errors.append({"code": "DERIVED_MUST_NOT_HAVE_SEED_KEY", "cid": cid, "name_zh": name_zh})
            if cat == "H" and not unspecified:
                errors.append({"code": "HYPOTHESIS_MISSING_UNSPECIFIED", "cid": cid, "name_zh": name_zh})
            if gclass == "G5" and not params:
                errors.append({"code": "G5_REQUIRES_EXPLICIT_PARAMS", "cid": cid, "name_zh": name_zh})

        # 显式 Lean 绑定注册表核验（锁定层级、类别、种子键、参数签名与唯一性，禁止错误互换）
        spec = LEAN_BINDING_SPECS.get(lean_binding)
        if spec is None:
            errors.append({"code": "UNKNOWN_LEAN_BINDING", "cid": cid, "name_zh": name_zh, "cat": cat, "lean_binding": lean_binding})
        else:
            if lean_binding in seen_lean_bindings:
                errors.append({
                    "code": "DUPLICATE_LEAN_BINDING",
                    "cid": cid,
                    "duplicate_of": seen_lean_bindings[lean_binding],
                    "lean_binding": lean_binding,
                })
            else:
                seen_lean_bindings[lean_binding] = cid

            param_names = tuple(str(p.get("name") or "") for p in params if isinstance(p, dict))
            actual_param_types = tuple(
                str(by_cid.get(str(p.get("type_cid") or ""), {}).get("name_zh") or "").strip()
                for p in params
                if isinstance(p, dict)
            )
            node_struct_cid = compute_concept_cid(node)
            if spec["name_zh"] != name_zh or spec["layer"] != layer or spec["cat"] != cat:
                errors.append({
                    "code": "LEAN_BINDING_SPEC_MISMATCH",
                    "cid": cid,
                    "name_zh": name_zh,
                    "lean_binding": lean_binding,
                    "expected_name_zh": spec["name_zh"],
                    "expected_layer": spec["layer"],
                    "actual_layer": layer,
                    "expected_cat": spec["cat"],
                    "actual_cat": cat,
                })
            elif spec["seed_key"] and spec["seed_key"] != seed_key:
                errors.append({
                    "code": "LEAN_BINDING_SPEC_MISMATCH",
                    "cid": cid,
                    "name_zh": name_zh,
                    "lean_binding": lean_binding,
                    "expected_seed_key": spec["seed_key"],
                    "actual_seed_key": seed_key,
                })
            elif param_names != spec["params"]:
                errors.append({
                    "code": "LEAN_BINDING_PARAM_MISMATCH",
                    "cid": cid,
                    "name_zh": name_zh,
                    "lean_binding": lean_binding,
                    "expected_params": list(spec["params"]),
                    "actual_params": list(param_names),
                })
            elif actual_param_types != spec["param_types"]:
                errors.append({
                    "code": "LEAN_BINDING_PARAM_TYPE_MISMATCH",
                    "cid": cid,
                    "name_zh": name_zh,
                    "lean_binding": lean_binding,
                    "expected_param_types": list(spec["param_types"]),
                    "actual_param_types": list(actual_param_types),
                })
            if spec["expected_cid"] != node_struct_cid:
                errors.append({
                    "code": "LEAN_BINDING_STRUCTURE_MISMATCH",
                    "cid": cid,
                    "name_zh": name_zh,
                    "lean_binding": lean_binding,
                    "expected_cid": spec["expected_cid"],
                    "actual_cid": node_struct_cid,
                })

        # L0 层严禁绑定任何具体算术/布尔载体或在定义句中引用“整数”
        if layer == "L0":
            if _is_concrete_carrier_binding(lean_binding) or "整数" in def_zh:
                errors.append({
                    "code": "L0_CONCRETE_CARRIER_POLLUTION",
                    "cid": cid,
                    "name_zh": name_zh,
                    "lean_binding": lean_binding,
                })
        elif not (seed_key == "L1.Int" and layer == "L1" and cat == "P") and _is_concrete_carrier_binding(lean_binding):
            errors.append({
                "code": "CONCRETE_CARRIER_POLLUTION",
                "cid": cid,
                "name_zh": name_zh,
                "layer": layer,
                "lean_binding": lean_binding,
            })

        if not rank_valid:
            continue

        # 校验参数类型与介词标记
        for p in params:
            if not isinstance(p, dict):
                continue
            tcid = str(p.get("type_cid") or "")
            prep = str(p.get("prep") or "")
            if prep and prep not in valid_preps:
                errors.append({"code": "UNKNOWN_PREPOSITION", "cid": cid, "prep": prep})
            dep = by_cid.get(tcid)
            if dep is None:
                errors.append({"code": "MISSING_PARAM_TYPE", "cid": cid, "type_cid": tcid})
            elif dep.get("cat") == "X":
                errors.append({"code": "REFERENCE_TO_REJECTED_X", "cid": cid, "dep_cid": tcid})
            elif isinstance(dep.get("rank"), int) and not isinstance(dep.get("rank"), bool):
                if not is_allowed_dependency(grammar, layer, rank, str(dep.get("layer") or "").strip(), int(dep["rank"])):
                    errors.append({"code": "DEPENDENCY_ORDER_VIOLATION", "cid": cid, "dep_cid": tcid, "field": "params"})

        # 校验前提条件依赖
        for ccid in conditions:
            dep = by_cid.get(str(ccid))
            if dep is None:
                errors.append({"code": "MISSING_CONDITION_CID", "cid": cid, "dep_cid": ccid})
            elif dep.get("cat") == "X":
                errors.append({"code": "REFERENCE_TO_REJECTED_X", "cid": cid, "dep_cid": ccid})
            elif isinstance(dep.get("rank"), int) and not isinstance(dep.get("rank"), bool):
                if not is_allowed_dependency(grammar, layer, rank, str(dep.get("layer") or "").strip(), int(dep["rank"])):
                    errors.append({"code": "DEPENDENCY_ORDER_VIOLATION", "cid": cid, "dep_cid": ccid, "field": "conditions"})

        if cat in ("D", "T", "H"):
            for bw in banned_conn:
                if bw in def_zh:
                    errors.append({"code": "BANNED_CONNECTIVE_IN_DEF", "cid": cid, "word": bw})
            for bm in banned_deg:
                if bm in def_zh:
                    errors.append({"code": "BANNED_MODIFIER_IN_DEF", "cid": cid, "word": bm})

            prior_names: dict[str, str] = {}
            for other in nodes:
                if other.get("cat") == "X":
                    continue
                orank = other.get("rank")
                if not isinstance(orank, int) or isinstance(orank, bool):
                    continue
                oname = str(other.get("name_zh") or "").strip() if isinstance(other.get("name_zh"), str) else ""
                ocid = str(other.get("cid") or "") if isinstance(other.get("cid"), str) else ""
                if oname and ocid and is_allowed_dependency(grammar, layer, rank, str(other.get("layer") or "").strip(), orank):
                    prior_names[oname] = ocid

            seg_tokens, seg_err = segment_definition(def_zh, node, prior_names, grammar)
            if seg_err is not None:
                errors.append({"code": "UNCLOSED_DEF_SEGMENT", "cid": cid, "name_zh": name_zh, "detail": seg_err})
            elif seg_tokens != list(def_tokens):
                errors.append({
                    "code": "DEF_TOKENS_MISMATCH",
                    "cid": cid,
                    "name_zh": name_zh,
                    "segmented": seg_tokens,
                    "recorded": def_tokens,
                })

            for tok in def_tokens:
                if isinstance(tok, str) and tok.startswith("h_"):
                    dep = by_cid.get(tok)
                    if dep is None:
                        errors.append({"code": "MISSING_DEF_TOKEN_CID", "cid": cid, "dep_cid": tok})
                    elif dep.get("cat") == "X":
                        errors.append({"code": "REFERENCE_TO_REJECTED_X", "cid": cid, "dep_cid": tok})
                    elif isinstance(dep.get("rank"), int) and not isinstance(dep.get("rank"), bool):
                        if not is_allowed_dependency(grammar, layer, rank, str(dep.get("layer") or "").strip(), int(dep["rank"])):
                            errors.append({"code": "DEPENDENCY_ORDER_VIOLATION", "cid": cid, "dep_cid": tok, "field": "def_tokens"})

    # 表面词索引与一词多义消歧核验
    surface_index: dict[str, list[str]] = {}
    rejected_surface_index: dict[str, str] = {}
    for node in nodes:
        cid = str(node.get("cid") or "") if isinstance(node.get("cid"), str) else ""
        cname = str(node.get("name_zh") or "").strip() if isinstance(node.get("name_zh"), str) else ""
        raw_aliases = node.get("aliases")
        alias_list = [str(a).strip() for a in raw_aliases if isinstance(a, str) and str(a).strip()] if isinstance(raw_aliases, list) else []
        surfaces = ([cname] if cname else []) + alias_list
        if node.get("cat") == "X":
            for s in surfaces:
                rejected_surface_index[s] = cid
            continue
        for s in dict.fromkeys(surfaces):
            surface_index.setdefault(s, []).append(cid)

    polysemy: dict[str, list[str]] = {}
    for surface, cids in surface_index.items():
        if len(cids) >= 2:
            polysemy[surface] = cids
            for cid in cids:
                node = by_cid.get(cid, {})
                if not str(node.get("disambiguation") or "").strip():
                    errors.append({
                        "code": "POLYSEMY_MISSING_DISAMBIGUATION",
                        "surface": surface,
                        "cid": cid,
                        "name_zh": node.get("name_zh", ""),
                    })

    # 计算传递依赖的假设集合、待定项集合，并校验非 L1.Int 概念对具体整数载体的传递零依赖
    def _direct_deps(cid: str) -> list[str]:
        n = by_cid.get(cid)
        if not n or n.get("cat") == "X":
            return []
        deps: list[str] = []
        n_params = n.get("params")
        for p in (n_params if isinstance(n_params, list) else []):
            if isinstance(p, dict):
                tc = str(p.get("type_cid") or "")
                if tc in by_cid:
                    deps.append(tc)
        n_conds = n.get("conditions")
        for cc in (n_conds if isinstance(n_conds, list) else []):
            if str(cc) in by_cid:
                deps.append(str(cc))
        n_dtoks = n.get("def_tokens")
        for tok in (n_dtoks if isinstance(n_dtoks, list) else []):
            if isinstance(tok, str) and tok.startswith("h_") and tok in by_cid:
                deps.append(tok)
        return list(dict.fromkeys(deps))

    closure: dict[str, dict[str, list[str]]] = {}
    for cid, node in by_cid.items():
        visited: set[str] = set()
        stack = _direct_deps(cid)
        while stack:
            cur = stack.pop()
            if cur in visited or cur == cid:
                continue
            visited.add(cur)
            stack.extend(_direct_deps(cur))
        hyps = sorted(
            u for u in (visited | ({cid} if node.get("cat") == "H" else set()))
            if by_cid.get(u, {}).get("cat") == "H"
        )
        unspec: list[str] = []
        for u in sorted(visited | {cid}):
            u_unspec = by_cid.get(u, {}).get("unspecified")
            for item in (u_unspec if isinstance(u_unspec, list) else []):
                s = str(item).strip()
                if s and s not in unspec:
                    unspec.append(s)
        closure[cid] = {
            "upstream_cids": sorted(visited),
            "inherited_hypotheses": hyps,
            "inherited_unspecified": sorted(unspec),
        }

        skey = str(node.get("seed_key") or "").strip()
        nlayer = str(node.get("layer") or "").strip()
        if node.get("cat") != "X" and not (skey == "L1.Int" and nlayer == "L1"):
            int_refs = sorted(visited & int_seed_cids)
            if int_refs:
                code = "L0_CONCRETE_CARRIER_POLLUTION" if nlayer == "L0" else "CONCRETE_CARRIER_POLLUTION"
                errors.append({
                    "code": code,
                    "cid": cid,
                    "name_zh": node.get("name_zh", ""),
                    "layer": nlayer,
                    "concrete_deps": int_refs,
                })

        # 校验带假设角色要求的绑定
        lb = str(node.get("lean_binding") or "").strip()
        spec = LEAN_BINDING_SPECS.get(lb)
        if spec and "required_hyp_bindings" in spec:
            hyp_bindings = {str(by_cid[h].get("lean_binding") or "").strip() for h in hyps}
            if hyp_bindings != set(spec["required_hyp_bindings"]):
                errors.append({
                    "code": "THEOREM_HYPOTHESIS_ROLE_MISMATCH",
                    "cid": cid,
                    "name_zh": node.get("name_zh", ""),
                    "lean_binding": lb,
                    "expected_hyp_bindings": sorted(spec["required_hyp_bindings"]),
                    "actual_hyp_bindings": sorted(hyp_bindings),
                })

    return {
        "ok": len(errors) == 0,
        "concept_count": len(nodes),
        "active_count": sum(1 for n in nodes if n.get("cat") != "X"),
        "rejected_count": sum(1 for n in nodes if n.get("cat") == "X"),
        "polysemy_terms": sorted(polysemy.keys()),
        "errors": errors,
        "grammar": grammar,
        "nodes": nodes,
        "by_cid": by_cid,
        "surface_index": surface_index,
        "rejected_surface_index": rejected_surface_index,
        "closure": closure,
    }


def _lean_ident(cid: str) -> str:
    return cid.replace("-", "_")


def _safe_lean_comment(text: str, field: str) -> str:
    err = _validate_lean_comment_text(text)
    if err is not None:
        raise ValueError(f"Lean 文档注释字段 {field} 非法: {err}")
    return text


def render_generated_lean(lexicon_dir: Path) -> str:
    """从 concepts.jsonl 单源确定性导出全显式多态参数的 GeneratedLexicon.lean（零静默退化、零自定义公理）。"""
    state = verify_lexicon(lexicon_dir)
    if not state["ok"]:
        raise ValueError(f"词表核验未通过，禁止导出 Lean: {state['errors'][:3]}")

    nodes: list[dict[str, Any]] = state["nodes"]
    by_cid: dict[str, dict[str, Any]] = state["by_cid"]
    closure: dict[str, dict[str, list[str]]] = state["closure"]

    lines: list[str] = [
        "-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)",
        "-- SPDX-License-Identifier: Apache-2.0",
        "/-",
        "  GeneratedLexicon.lean",
        "  由 runtime/axioms/lexicon_engine.py 依据 lexicon/concepts.jsonl 自动生成，请勿手工修改。",
        "  所有公开声明均仅使用显式圆括号参数 (x : T)，不含隐式参数、类型类参数或自定义全局公理。",
        "  L1 抽象空间区域不引用 L2H 正体积假设；除 L1.Int 与 Nonempty 见证外，全部上位概念均采用多态显式承载类型。",
        "-/",
        "",
        "import CoreSignatures",
        "",
        "set_option autoImplicit false",
        "",
        "namespace CaeAxioms.Generated",
        "",
    ]

    for node in nodes:
        cid = _safe_lean_comment(str(node["cid"]), "cid")
        ident = _lean_ident(cid)
        cat = _safe_lean_comment(str(node["cat"]), "cat")
        layer = _safe_lean_comment(str(node["layer"]), "layer")
        name_zh = _safe_lean_comment(str(node["name_zh"]), "name_zh")
        lean_kind = str(node.get("lean_binding") or "").strip()

        if cat == "X":
            reason = _safe_lean_comment(str(node.get("rejection_reason") or ""), "rejection_reason")
            lines.append(f"-- [X 禁用含混词] {name_zh} ({cid}): {reason}")
            continue

        if cat in ("P", "D"):
            lines.append(f"/-- [{layer}/{cat}] {name_zh} ({cid}) -/")
            if lean_kind == "poly_set":
                lines.append(f"abbrev Concept_{ident} (α : Type) : Type := α → Prop")
            elif lean_kind == "poly_elem":
                lines.append(f"abbrev Concept_{ident} (α : Type) : Type := α")
            elif lean_kind == "poly_prop":
                lines.append(f"abbrev Concept_{ident} : Type := Prop")
            elif lean_kind == "poly_mem":
                lines.append(f"abbrev Concept_{ident} (α : Type) (x : α) (S : α → Prop) : Prop := S x")
            elif lean_kind == "poly_eq":
                lines.append(f"abbrev Concept_{ident} (α : Type) (a : α) (b : α) : Prop := a = b")
            elif lean_kind == "poly_map":
                lines.append(f"abbrev Concept_{ident} (α : Type) (β : Type) : Type := α → β")
            elif lean_kind == "poly_entails":
                lines.append(
                    f"abbrev Concept_{ident} (M : Type) (T : M → Prop) (P : M → Prop) : Prop :="
                )
                lines.append("  CaeAxioms.Core.Entails M T P")
            elif lean_kind == "poly_undetermined":
                lines.append(
                    f"abbrev Concept_{ident} (M : Type) (T : M → Prop) (P : M → Prop) : Prop :="
                )
                lines.append("  CaeAxioms.Core.SemanticallyUndetermined M T P")
            elif lean_kind == "poly_ordered_domain":
                lines.append(f"abbrev Concept_{ident} (V : Type) : Type := CaeAxioms.Core.OrderedValueDomain V")
            elif lean_kind == "poly_zero":
                lines.append(
                    f"abbrev Concept_{ident} (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) : V := O.zero"
                )
            elif lean_kind == "concrete_int":
                lines.append(f"abbrev Concept_{ident} : Type := Int")
            elif lean_kind == "poly_le":
                lines.append(
                    f"abbrev Concept_{ident} (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (a : V) (b : V) : Prop :="
                )
                lines.append("  O.le a b")
            elif lean_kind == "poly_region":
                lines.append(
                    f"abbrev Concept_{ident} (Pt : Type) : Type := CaeAxioms.Core.AbstractRegion Pt"
                )
            elif lean_kind == "poly_state":
                lines.append(f"abbrev Concept_{ident} (α : Type) : Type := α")
            elif lean_kind == "poly_metric":
                lines.append(
                    f"abbrev Concept_{ident} (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (d : α → α → V) : Prop :="
                )
                lines.append("  CaeAxioms.Core.IsMetric α V O d")
            elif lean_kind == "poly_functional":
                lines.append(f"abbrev Concept_{ident} (α : Type) (V : Type) : Type := α → V")
            elif lean_kind == "sublevel_step":
                lines.append(
                    f"abbrev Concept_{ident} (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (dom : α → Prop) (phi : α → V) (u1 : α) (u0 : α) : Prop :="
                )
                lines.append("  CaeAxioms.Core.SublevelStep α V O dom phi u1 u0")
            elif lean_kind == "inverse_stability":
                lines.append(
                    f"abbrev Concept_{ident} (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) : Type :="
                )
                lines.append("  CaeAxioms.Core.InverseStability α V O")
            elif lean_kind == "residual_bound":
                lines.append(
                    f"abbrev Concept_{ident} (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (res : α → V) (u : α) (b : V) : Prop :="
                )
                lines.append("  O.le (res u) b")
            elif lean_kind == "div_free":
                lines.append(
                    f"abbrev Concept_{ident} (X : Type) (Vel : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (inRegion : CaeAxioms.Core.AbstractRegion X) (divOp : (X → Vel) → X → V) (vel : X → Vel) : Prop :="
                )
                lines.append("  CaeAxioms.Core.DivergenceFreeOn X Vel V O inRegion divOp vel")
            elif lean_kind == "disjoint_sets":
                lines.append(
                    f"abbrev Concept_{ident} (α : Type) (A : α → Prop) (B : α → Prop) : Prop := ∀ (x : α), A x → ¬ B x"
                )
            else:
                raise ValueError(f"未登记的 P/D 类 lean_binding: {lean_kind!r} ({cid})")
            lines.append("")
            continue

        if cat == "H":
            unspec_items = [_safe_lean_comment(str(x), "unspecified") for x in (node.get("unspecified") or [])]
            unspec = "、".join(unspec_items)
            lines.append(f"/-- [{layer}/H 可选建模假设] {name_zh} ({cid})；待定项：{unspec} -/")
            if lean_kind == "hyp_additive_region":
                lines.extend([
                    f"structure Hyp_{ident}",
                    "    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)",
                    "    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G) where",
                    "  region : CaeAxioms.Core.PositiveVolumeRegion V O",
                    "  qLeft : G",
                    "  qRight : G",
                    "  qTotal : G",
                    "  additive : qTotal = A.add qLeft qRight",
                    "",
                    f"theorem hyp_{ident}_nonempty :",
                    f"    Nonempty (Hyp_{ident} Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup) :=",
                    "  ⟨{",
                    "    region := { vol := 2, vmin := 1, vmin_pos := by decide, vol_ge_vmin := by decide }",
                    "    qLeft := 1",
                    "    qRight := 2",
                    "    qTotal := 3",
                    "    additive := rfl",
                    "  }⟩",
                    "",
                ])
            elif lean_kind == "hyp_galilean":
                lines.extend([
                    f"structure Hyp_{ident}",
                    "    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)",
                    "    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G) where",
                    "  region : CaeAxioms.Core.PositiveVolumeRegion V O",
                    "  boost : CaeAxioms.Core.GalileanBoost V O G A",
                    "",
                    f"theorem hyp_{ident}_nonempty :",
                    f"    Nonempty (Hyp_{ident} Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup) :=",
                    "  ⟨{",
                    "    region := { vol := 2, vmin := 1, vmin_pos := by decide, vol_ge_vmin := by decide }",
                    "    boost := { mass := 1, mass_pos := by decide, shift := 0 }",
                    "  }⟩",
                    "",
                ])
            elif lean_kind == "hyp_incompressible":
                lines.extend([
                    f"structure Hyp_{ident}",
                    "    (X : Type) (Vel : Type)",
                    "    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) where",
                    "  region : CaeAxioms.Core.PositiveVolumeRegion V O",
                    "  inRegion : CaeAxioms.Core.AbstractRegion X",
                    "  region_nonempty : ∃ (x : X), inRegion x",
                    "  divOp : (X → Vel) → X → V",
                    "  vel : X → Vel",
                    "  div_free : CaeAxioms.Core.DivergenceFreeOn X Vel V O inRegion divOp vel",
                    "",
                    f"theorem hyp_{ident}_nonempty :",
                    f"    Nonempty (Hyp_{ident} Int Int Int CaeAxioms.Core.intOrderedValueDomain) :=",
                    "  ⟨{",
                    "    region := { vol := 2, vmin := 1, vmin_pos := by decide, vol_ge_vmin := by decide }",
                    "    inRegion := fun x => (0 : Int) < x",
                    "    region_nonempty := ⟨1, by decide⟩",
                    "    divOp := fun _ _ => 0",
                    "    vel := fun x => x",
                    "    div_free := fun _ _ => rfl",
                    "  }⟩",
                    "",
                ])
            elif lean_kind == "hyp_measurable_eos":
                lines.extend([
                    f"structure Hyp_{ident}",
                    "    (X : Type) (Z : Type) (Y : Type)",
                    "    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) where",
                    "  region : CaeAxioms.Core.PositiveVolumeRegion V O",
                    "  eosTransport : CaeAxioms.Core.MeasurableEosTransportHyp X Z Y V O",
                    "",
                    f"theorem hyp_{ident}_nonempty :",
                    f"    Nonempty (Hyp_{ident} Int Int Int Int CaeAxioms.Core.intOrderedValueDomain) :=",
                    "  match CaeAxioms.Core.measurableEosTransportHyp_nonempty with",
                    "  | ⟨hEos⟩ =>",
                    "    ⟨{",
                    "      region := { vol := 2, vmin := 1, vmin_pos := by decide, vol_ge_vmin := by decide }",
                    "      eosTransport := hEos",
                    "    }⟩",
                    "",
                ])
            elif lean_kind == "hyp_phase_jump_balance":
                lines.extend([
                    f"structure Hyp_{ident}",
                    "    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)",
                    "    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G) where",
                    "  region : CaeAxioms.Core.PositiveVolumeRegion V O",
                    "  jump : CaeAxioms.Core.PhaseChangeJumpAssumptions G A",
                    "",
                    f"theorem hyp_{ident}_nonempty :",
                    f"    Nonempty (Hyp_{ident} Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup) :=",
                    "  match CaeAxioms.Core.phaseChangeJumpAssumptions_nonempty with",
                    "  | ⟨hJump⟩ =>",
                    "    ⟨{",
                    "      region := { vol := 2, vmin := 1, vmin_pos := by decide, vol_ge_vmin := by decide }",
                    "      jump := hJump",
                    "    }⟩",
                    "",
                ])
            else:
                raise ValueError(f"未登记的 H 类 lean_binding: {lean_kind!r} ({cid})")
            continue

        if cat == "T":
            hyps = closure[cid]["inherited_hypotheses"]
            hyp_desc = (
                "、".join(_safe_lean_comment(by_cid[h]["name_zh"], "hyp_name") for h in hyps)
                if hyps
                else "无（纯逻辑或纯数学定理）"
            )
            lines.append(f"/-- [{layer}/T 定理] {name_zh} ({cid})；传递依赖假设：{hyp_desc} -/")
            if lean_kind == "thm_forall_antitone":
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (α : Type) (A : α → Prop) (B : α → Prop) (P : α → Prop)",
                    "    (hSub : ∀ (x : α), A x → B x)",
                    "    (hAllB : ∀ (x : α), B x → P x) :",
                    "    ∀ (x : α), A x → P x :=",
                    "  CaeAxioms.Core.forall_domain_antitone α A B P hSub hAllB",
                    "",
                ])
            elif lean_kind == "thm_subordinate_conjunction":
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (M : Type) (Upper : M → Prop) (Sub : M → Prop)",
                    "    (hConjUnsat : CaeAxioms.Core.Unsat M (CaeAxioms.Core.WithProp M Upper Sub))",
                    "    (m : M) (hUpper : Upper m) :",
                    "    ¬ Sub m ∧ CaeAxioms.Core.Satisfiable M Upper :=",
                    "  CaeAxioms.Core.subordinate_conjunction_refutation_scope M Upper Sub hConjUnsat m hUpper",
                    "",
                ])
            elif lean_kind == "thm_error_bound":
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)",
                    "    (S : CaeAxioms.Core.InverseStability α V O)",
                    "    (u : α) (resBound : V)",
                    "    (hDom : S.dom u)",
                    "    (hRes : O.le (S.resNorm u) resBound) :",
                    "    O.le (S.errNorm u) (S.gain resBound) :=",
                    "  CaeAxioms.Core.discrete_error_upper_bound α V O S u resBound hDom hRes",
                    "",
                ])
            elif lean_kind == "thm_coercive_bridge":
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)",
                    "    (B : CaeAxioms.Core.CoerciveBridge α V O)",
                    "    (u0 : α) (u1 : α)",
                    "    (hStep : CaeAxioms.Core.SublevelStep α V O B.dom B.phi u1 u0) :",
                    "    O.le (B.err u1) (B.gap (B.phi u0)) :=",
                    "  CaeAxioms.Core.coercive_sublevel_to_error_bound α V O B u0 u1 hStep",
                    "",
                ])
            elif lean_kind == "thm_idempotent_proj":
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (S : Type) (V : Type) (P : CaeAxioms.Core.IdempotentLinearProj S V)",
                    "    (u : V) (w : V) (hw : P.proj w = P.zero) :",
                    "    P.proj (P.add (P.proj u) w) = P.proj u :=",
                    "  CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation S V P u w hw",
                    "",
                ])
            elif lean_kind == "thm_antisym_cancel":
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G)",
                    "    (a1 : G) (a2 : G) (f : G) :",
                    "    A.add (A.add a1 f) (A.add a2 (A.neg f)) = A.add a1 a2 :=",
                    "  CaeAxioms.Core.antisymmetric_pair_sum_cancels G A a1 a2 f",
                    "",
                ])
            elif lean_kind == "thm_flux_cancel":
                hyp_by_role = {str(by_cid[h].get("lean_binding") or "").strip(): h for h in hyps}
                h_add = hyp_by_role["hyp_additive_region"]
                h_gal = hyp_by_role["hyp_galilean"]
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)",
                    "    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G)",
                    f"    (hAdd : Hyp_{_lean_ident(h_add)} V O G A)",
                    f"    (hGal : Hyp_{_lean_ident(h_gal)} V O G A)",
                    "    (flux : G) :",
                    "    hAdd.region.vol ≠ O.zero ∧",
                    "    hGal.region.vol ≠ O.zero ∧",
                    "    O.lt O.zero hGal.boost.mass ∧",
                    "    A.add (A.add hAdd.qLeft flux) (A.add hAdd.qRight (A.neg flux)) = A.add hAdd.qLeft hAdd.qRight :=",
                    "  CaeAxioms.Core.adjacent_control_volume_flux_cancels",
                    "    V O G A hAdd.region hGal.region hGal.boost hAdd.qLeft hAdd.qRight flux",
                    "",
                ])
            elif lean_kind == "thm_phase_jump":
                hyp_by_role = {str(by_cid[h].get("lean_binding") or "").strip(): h for h in hyps}
                h_add = hyp_by_role["hyp_additive_region"]
                h_gal = hyp_by_role["hyp_galilean"]
                h_jmp = hyp_by_role["hyp_phase_jump_balance"]
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)",
                    "    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G)",
                    f"    (hAdd : Hyp_{_lean_ident(h_add)} V O G A)",
                    f"    (hGal : Hyp_{_lean_ident(h_gal)} V O G A)",
                    f"    (hJump : Hyp_{_lean_ident(h_jmp)} V O G A) :",
                    "    hAdd.region.vol ≠ O.zero ∧ O.lt O.zero hGal.boost.mass ∧ hJump.jump.dp ≠ A.zero :=",
                    "  ⟨CaeAxioms.Core.positiveVolumeRegion_vol_ne_zero V O hAdd.region,",
                    "   ⟨hGal.boost.mass_pos,",
                    "    CaeAxioms.Core.phase_change_jump_assumptions_nonzero G A hJump.jump⟩⟩",
                    "",
                ])
            elif lean_kind == "thm_many_to_one":
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (X : Type) (R : Type)",
                    "    (M : CaeAxioms.Core.ManyToOneMap X R)",
                    "    (pred : X → Prop)",
                    "    (hFac : CaeAxioms.Core.FactorsThrough X R M.proj pred)",
                    "    (xPos : X) (xNeg : X)",
                    "    (hEq : M.proj xPos = M.proj xNeg)",
                    "    (hPos : M.target xPos)",
                    "    (hNeg : ¬ M.target xNeg) :",
                    "    ¬ (∀ (x : X), pred x ↔ M.target x) :=",
                    "  CaeAxioms.Core.many_to_one_indistinguishable X R M pred hFac xPos xNeg hEq hPos hNeg",
                    "",
                ])
            elif lean_kind == "thm_multi_agent_repr":
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (Idx : Type) (X : Type) (R : Type)",
                    "    (proj : X → R) (preds : Idx → X → Prop)",
                    "    (hEach : ∀ (i : Idx), CaeAxioms.Core.FactorsThrough X R proj (preds i)) :",
                    "    CaeAxioms.Core.FactorsThrough X R proj (fun x => ∀ (i : Idx), preds i x) :=",
                    "  CaeAxioms.Core.multi_agent_same_repr_conjunction_still_factored Idx X R proj preds hEach",
                    "",
                ])
            elif lean_kind == "thm_duhem_quine":
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (U : Type) (A : Type) (Obs : Type)",
                    "    (B : CaeAxioms.Core.HolisticTestBundle U A Obs)",
                    "    (u : U) (a : A)",
                    "    (hMismatch : ¬ B.compatible (B.predict u a) B.observed) :",
                    "    ¬ (B.hypValid u ∧ B.auxValid a) :=",
                    "  CaeAxioms.Core.duhem_quine_conjunction_refutation_only U A Obs B u a hMismatch",
                    "",
                ])
            elif lean_kind == "thm_full_lifecycle_cost":
                lines.extend([
                    f"theorem thm_{ident}",
                    "    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (Task : Type)",
                    "    (qualNew : Task → Prop) (qualBase : Task → Prop)",
                    "    (offline : V) (discovery : V) (online : V) (baseTotal : V)",
                    "    (hAdv : CaeAxioms.Core.FullLifecycleAdvantage V O Task qualNew qualBase offline discovery online baseTotal) :",
                    "    (∃ (t0 : Task), qualNew t0) ∧",
                    "    (∀ (t : Task), qualBase t → qualNew t) ∧",
                    "    O.le online baseTotal ∧",
                    "    O.le (O.add offline discovery) baseTotal ∧",
                    "    O.le offline baseTotal ∧",
                    "    O.le discovery baseTotal :=",
                    "  CaeAxioms.Core.full_lifecycle_discovery_cost_comparison",
                    "    V O Task qualNew qualBase offline discovery online baseTotal hAdv",
                    "",
                ])
            else:
                raise ValueError(f"未登记的 T 类 lean_binding: {lean_kind!r} ({cid})")

    lines.append("end CaeAxioms.Generated")
    lines.append("")
    return "\n".join(lines)


def _strip_lean_comments_and_strings(src: str) -> str:
    """移除 Lean 行注释、可嵌套块注释并抹空字符串字面量内容，保留换行结构以便精确解析公开声明。"""
    out: list[str] = []
    i = 0
    n = len(src)
    depth = 0
    in_str = False
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if depth > 0:
            if ch == "/" and nxt == "-":
                depth += 1
                i += 2
            elif ch == "-" and nxt == "/":
                depth -= 1
                i += 2
            else:
                if ch == "\n":
                    out.append("\n")
                i += 1
            continue
        if in_str:
            if ch == "\\" and i + 1 < n:
                if nxt == "\n":
                    out.append("\n")
                i += 2
                continue
            if ch == '"':
                in_str = False
                out.append('"')
            elif ch == "\n":
                out.append("\n")
            else:
                out.append(" ")
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append('"')
            i += 1
        elif ch == "/" and nxt == "-":
            depth = 1
            i += 2
        elif ch == "-" and nxt == "-":
            while i < n and src[i] != "\n":
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def extract_lean_public_theorems(lean_dir: Path) -> set[str]:
    """从 CoreSignatures.lean（及可选 GeneratedLexicon.lean）提取全部公开定理的完整限定名。"""
    theorems: set[str] = set()
    for fname in ("CoreSignatures.lean", "GeneratedLexicon.lean"):
        fpath = lean_dir / fname
        if not fpath.is_file():
            continue
        cleaned = _strip_lean_comments_and_strings(core.read_bounded_bytes(fpath, 4 * 1024 * 1024).decode("utf-8-sig"))
        scope_stack: list[tuple[str, list[str]]] = []
        pending_vis = ""
        for line in cleaned.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            m_mod = _LEAN_MOD_ONLY_RE.match(line)
            if m_mod:
                pending_vis = m_mod.group(1)
                continue
            m_ns = _LEAN_NS_RE.match(line)
            if m_ns:
                pending_vis = ""
                parts = [p for p in m_ns.group(1).split(".") if p]
                if parts:
                    scope_stack.append(("namespace", parts))
                continue
            m_sec = _LEAN_SEC_RE.match(line)
            if m_sec:
                pending_vis = ""
                sec_name = m_sec.group(1) or ""
                scope_stack.append(("section", [sec_name] if sec_name else []))
                continue
            m_end = _LEAN_END_RE.match(line)
            if m_end:
                pending_vis = ""
                if scope_stack:
                    scope_stack.pop()
                continue
            m_decl = _LEAN_DECL_RE.match(line)
            if m_decl:
                vis = m_decl.group(1) or pending_vis
                pending_vis = ""
                if vis == "private":
                    continue
                name = m_decl.group(3)
                prefix = ".".join(
                    p for kind, grp in scope_stack if kind == "namespace" for p in grp
                )
                theorems.add(f"{prefix}.{name}" if prefix else name)
            else:
                if not stripped.startswith("@[") and stripped not in ("noncomputable", "unsafe", "partial"):
                    pending_vis = ""
    return theorems


def _load_cases_raw(cases_path: Path) -> list[dict[str, Any]]:
    raw = core.read_bounded_bytes(cases_path, 4 * 1024 * 1024).decode("utf-8-sig")
    rows: list[dict[str, Any]] = []
    for lineno, line in enumerate(raw.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        if not isinstance(obj, dict):
            raise ValueError(f"{cases_path.name} 第 {lineno} 行不是 JSON 对象")
        rows.append(obj)
    return rows


def _normalize_claim_key(text: str) -> str:
    """规范化命题自然语言标点与空白，保留数学括号与变量大小写以防误合并不同命题。"""
    return _CLAIM_STRIP_PUNCT_RE.sub("", _normalize_scan_text(text))


def _resolve_theorem_layer(thm: str, by_cid: dict[str, dict[str, Any]]) -> str | None:
    if thm in CORE_THEOREM_LAYERS:
        return CORE_THEOREM_LAYERS[thm]
    if thm.startswith("CaeAxioms.Generated."):
        tail = thm[len("CaeAxioms.Generated."):]
        m_thm = re.match(r"^(?:thm|hyp)_(h_[0-9a-f]{12})(?:_nonempty)?$", tail)
        if m_thm:
            node = by_cid.get(m_thm.group(1))
            if node:
                return str(node.get("layer") or "").strip()
    return None


def verify_cases(
    lexicon_dir: Path,
    cases_path: Path,
    lean_dir: Path | None = None,
    *,
    include_local: bool = True,
) -> dict[str, Any]:
    """核验公理案例库结构、词表概念外键、Lean 公开定理层级与存在性、上下位防污染、两级去重与无环性。"""
    state = verify_lexicon(lexicon_dir)
    if not state["ok"]:
        return {
            "ok": False,
            "case_count": 0,
            "baseline_case_count": 0,
            "local_case_count": 0,
            "by_layer": {},
            "by_kind": {},
            "errors": [{"code": "LEXICON_INVALID", "errors": state["errors"]}],
            "warnings": [],
            "cases": [],
        }

    if not cases_path.is_file():
        return {
            "ok": False,
            "case_count": 0,
            "baseline_case_count": 0,
            "local_case_count": 0,
            "by_layer": {},
            "by_kind": {},
            "errors": [{"code": "MISSING_CASES_FILE", "path": str(cases_path)}],
            "warnings": [],
            "cases": [],
        }

    try:
        base_cases = _load_cases_raw(cases_path)
    except (ValueError, OSError) as exc:
        return {
            "ok": False,
            "case_count": 0,
            "baseline_case_count": 0,
            "local_case_count": 0,
            "by_layer": {},
            "by_kind": {},
            "errors": [{"code": "INVALID_CASES_JSONL", "path": str(cases_path), "detail": str(exc)}],
            "warnings": [],
            "cases": [],
        }

    if not base_cases:
        return {
            "ok": False,
            "case_count": 0,
            "baseline_case_count": 0,
            "local_case_count": 0,
            "by_layer": {},
            "by_kind": {},
            "errors": [{"code": "EMPTY_CASES_BASELINE", "path": str(cases_path)}],
            "warnings": [],
            "cases": [],
        }

    local_cases: list[dict[str, Any]] = []
    local_path = cases_path.parent / "cases.local.jsonl"
    if include_local and cases_path.name != "cases.local.jsonl" and local_path.is_file():
        try:
            local_cases = _load_cases_raw(local_path)
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            return {
                "ok": False,
                "case_count": 0,
                "baseline_case_count": len(base_cases),
                "local_case_count": 0,
                "by_layer": {},
                "by_kind": {},
                "errors": [{"code": "INVALID_LOCAL_CASES_JSONL", "path": str(local_path), "detail": str(exc)}],
                "warnings": [],
                "cases": [],
            }

    tagged_cases: list[tuple[str, dict[str, Any]]] = (
        [("baseline", r) for r in base_cases] + [("local", r) for r in local_cases]
    )
    cases = [r for _, r in tagged_cases]

    grammar = state["grammar"]
    order_map: dict[str, int] = grammar.get("layers_order") or {}
    by_cid: dict[str, dict[str, Any]] = state["by_cid"]
    int_seed_cids = {
        c for c, n in by_cid.items()
        if str(n.get("seed_key") or "").strip() == "L1.Int"
    }
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    lean_theorems_set: set[str] | None = None
    if lean_dir is not None:
        core_lean = lean_dir / "CoreSignatures.lean"
        if not core_lean.is_file():
            errors.append({"code": "MISSING_CORE_SIGNATURES", "path": str(core_lean)})
        else:
            try:
                lean_theorems_set = extract_lean_public_theorems(lean_dir)
            except (UnicodeDecodeError, OSError, ValueError) as exc:
                errors.append({"code": "INVALID_LEAN_SOURCE", "path": str(lean_dir), "detail": str(exc)})

    by_case_id: dict[str, dict[str, Any]] = {}
    layer_by_case_id: dict[str, str] = {}
    source_by_case_id: dict[str, str] = {}
    by_layer: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    seen_claim_sigs: dict[tuple[str, str, str], str] = {}
    seen_tuple_sigs: dict[tuple[str, str, tuple[str, ...], tuple[str, ...]], str] = {}

    for idx, (source_tag, row) in enumerate(tagged_cases):
        if row.get("schema") != 1:
            errors.append({"code": "INVALID_CASE_SCHEMA", "index": idx, "source": source_tag, "schema": row.get("schema")})
        raw_cid = str(row.get("case_id") or "")
        raw_layer = str(row.get("layer") or "")
        raw_kind = str(row.get("kind") or "")
        case_id = raw_cid.strip()
        layer = raw_layer.strip()
        kind = raw_kind.strip()

        for fname, rval in (("case_id", raw_cid), ("layer", raw_layer), ("kind", raw_kind)):
            if rval != rval.strip():
                errors.append({"code": "INVALID_FIELD_WHITESPACE", "case_id": case_id, "field": fname, "value": rval})

        is_dup_id = False
        m_id = _CASE_ID_RE.match(case_id)
        if not m_id:
            errors.append({"code": "INVALID_CASE_ID", "index": idx, "source": source_tag, "case_id": case_id})
        elif case_id in by_case_id:
            is_dup_id = True
            errors.append({"code": "DUPLICATE_CASE_ID", "case_id": case_id, "source": source_tag})
        else:
            by_case_id[case_id] = row
            layer_by_case_id[case_id] = layer
            source_by_case_id[case_id] = source_tag
            if m_id.group(1) != layer:
                errors.append({"code": "CASE_ID_LAYER_MISMATCH", "case_id": case_id, "layer": layer})

        if layer not in order_map or layer == "X":
            errors.append({"code": "INVALID_CASE_LAYER", "case_id": case_id, "layer": layer})
        elif source_tag == "baseline" and layer == "L3":
            errors.append({"code": "BASELINE_L3_FORBIDDEN", "case_id": case_id, "layer": layer})
        else:
            by_layer[layer] = by_layer.get(layer, 0) + 1

        if kind not in VALID_CASE_KINDS:
            errors.append({"code": "INVALID_CASE_KIND", "case_id": case_id, "kind": kind})
        else:
            by_kind[kind] = by_kind.get(kind, 0) + 1

        for field in ("title", "claim", "provenance"):
            val = row.get(field)
            if not isinstance(val, str) or not val.strip():
                errors.append({"code": "EMPTY_CASE_FIELD", "case_id": case_id, "field": field})

        missing_premises = row.get("missing_premises")
        repair = row.get("repair")
        if not isinstance(missing_premises, list) or not all(isinstance(x, str) and x.strip() for x in missing_premises):
            errors.append({"code": "INVALID_MISSING_PREMISES", "case_id": case_id})
        elif kind in ("counterexample", "fallacy") and not missing_premises:
            errors.append({"code": "CASE_REQUIRES_MISSING_PREMISES", "case_id": case_id, "kind": kind})

        if not isinstance(repair, str):
            errors.append({"code": "INVALID_CASE_REPAIR", "case_id": case_id})
        elif kind in ("counterexample", "fallacy") and not repair.strip():
            errors.append({"code": "CASE_REQUIRES_REPAIR", "case_id": case_id, "kind": kind})

        # 上游公共层防课题细节污染检查（L0/L1/L2H/L2E 禁止混入课题文件路径、提交哈希与实验批次号）
        if layer != "L3":
            pollute_fields: list[tuple[str, str]] = [
                ("title", str(row.get("title") or "")),
                ("claim", str(row.get("claim") or "")),
                ("repair", str(row.get("repair") or "")),
                ("provenance", str(row.get("provenance") or "")),
            ]
            for mp in (missing_premises if isinstance(missing_premises, list) else []):
                pollute_fields.append(("missing_premises", str(mp)))
            for fname, fval in pollute_fields:
                hits = _detect_upstream_l3_pollution(fval)
                if hits:
                    errors.append({
                        "code": "UPSTREAM_L3_POLLUTION",
                        "case_id": case_id,
                        "source": source_tag,
                        "field": fname,
                        "signals": hits,
                    })

        if layer == "L0" and _L0_CONCRETE_CLAIM_RE.search(_normalize_scan_text(str(row.get("claim") or ""))):
            errors.append({"code": "L0_CONCRETE_CARRIER_POLLUTION", "case_id": case_id, "field": "claim"})

        concept_cids = row.get("concept_cids")
        if not isinstance(concept_cids, list) or not concept_cids:
            errors.append({"code": "EMPTY_CONCEPT_CIDS", "case_id": case_id})
        else:
            for cid in concept_cids:
                cstr = str(cid)
                node = by_cid.get(cstr)
                if node is None:
                    errors.append({"code": "UNKNOWN_CASE_CONCEPT_CID", "case_id": case_id, "cid": cstr})
                elif node.get("cat") == "X":
                    errors.append({"code": "CASE_REFERENCES_REJECTED_X", "case_id": case_id, "cid": cstr})
                else:
                    if layer != "L3" and cstr in int_seed_cids:
                        errors.append({
                            "code": "L0_CONCRETE_CARRIER_POLLUTION" if layer == "L0" else "CONCRETE_CARRIER_POLLUTION",
                            "case_id": case_id,
                            "cid": cstr,
                            "case_layer": layer,
                        })
                    if layer in order_map:
                        dep_layer = str(node.get("layer") or "").strip()
                        if (
                            dep_layer not in order_map
                            or int(order_map[dep_layer]) > int(order_map[layer])
                            or _is_disjoint_branch(grammar, layer, dep_layer)
                        ):
                            errors.append({
                                "code": "CASE_CONCEPT_LAYER_VIOLATION",
                                "case_id": case_id,
                                "case_layer": layer,
                                "cid": cstr,
                                "concept_layer": dep_layer,
                            })

        lean_thms = row.get("lean_theorems")
        if not isinstance(lean_thms, list) or not lean_thms or not all(isinstance(t, str) and t.strip() for t in lean_thms):
            errors.append({"code": "EMPTY_CASE_LEAN_THEOREMS", "case_id": case_id})
        else:
            for thm in lean_thms:
                missing_in_lean = lean_theorems_set is not None and thm not in lean_theorems_set
                if missing_in_lean:
                    errors.append({"code": "UNKNOWN_CASE_LEAN_THEOREM", "case_id": case_id, "theorem": thm})
                thm_layer = _resolve_theorem_layer(thm, by_cid)
                if thm_layer is None:
                    if not missing_in_lean:
                        errors.append({"code": "UNREGISTERED_CASE_LEAN_THEOREM", "case_id": case_id, "theorem": thm})
                elif layer in order_map and thm_layer in order_map:
                    if int(order_map[thm_layer]) > int(order_map[layer]) or _is_disjoint_branch(grammar, layer, thm_layer):
                        errors.append({
                            "code": "CASE_THEOREM_LAYER_VIOLATION",
                            "case_id": case_id,
                            "case_layer": layer,
                            "theorem": thm,
                            "theorem_layer": thm_layer,
                        })

        deps = row.get("depends_on_cases")
        if not isinstance(deps, list) or not all(isinstance(d, str) and d.strip() for d in deps):
            errors.append({"code": "INVALID_CASE_DEPENDS", "case_id": case_id})

        # 两级重复案例检查：同规范化 (layer, kind, claim) 判为错误；仅对不重复 ID 且不同规范命题的同 4 元组发告警
        is_dup_claim = False
        claim_norm = _normalize_claim_key(str(row.get("claim") or ""))
        if claim_norm:
            claim_sig = (layer, kind, claim_norm)
            if claim_sig in seen_claim_sigs:
                is_dup_claim = True
                errors.append({
                    "code": "DUPLICATE_CASE_SIGNATURE",
                    "case_id": case_id,
                    "duplicate_of": seen_claim_sigs[claim_sig],
                    "layer": layer,
                    "kind": kind,
                })
            else:
                seen_claim_sigs[claim_sig] = case_id

        if not is_dup_id and not is_dup_claim and isinstance(concept_cids, list) and isinstance(lean_thms, list):
            tuple_sig = (
                layer,
                kind,
                tuple(sorted(str(x) for x in concept_cids)),
                tuple(sorted(str(x) for x in lean_thms)),
            )
            if tuple_sig in seen_tuple_sigs:
                warnings.append({
                    "code": "DUPLICATE_CASE_TUPLE_WARNING",
                    "case_id": case_id,
                    "shares_signature_with": seen_tuple_sigs[tuple_sig],
                    "layer": layer,
                    "kind": kind,
                })
            else:
                seen_tuple_sigs[tuple_sig] = case_id

    # 校验案例间依赖外键、来源隔离（公共基线不得依赖本地池）、层级单向性与迭代式无环性检测
    adj: dict[str, list[str]] = {}
    for case_id, row in by_case_id.items():
        cur_layer = layer_by_case_id.get(case_id, "")
        cur_source = source_by_case_id.get(case_id, "baseline")
        raw_deps = row.get("depends_on_cases")
        deps = [d.strip() for d in raw_deps if isinstance(d, str) and d.strip()] if isinstance(raw_deps, list) else []
        valid_deps: list[str] = []
        for dep_id in deps:
            if dep_id == case_id:
                errors.append({"code": "CASE_SELF_DEPENDENCY", "case_id": case_id})
                continue
            if dep_id not in by_case_id:
                errors.append({"code": "UNKNOWN_DEPENDENCY_CASE", "case_id": case_id, "dep_case_id": dep_id})
                continue
            if cur_source == "baseline" and source_by_case_id.get(dep_id) == "local":
                errors.append({
                    "code": "BASELINE_DEPENDS_ON_LOCAL_CASE",
                    "case_id": case_id,
                    "dep_case_id": dep_id,
                })
            dep_layer = layer_by_case_id.get(dep_id, "")
            if cur_layer in order_map and dep_layer in order_map:
                if int(order_map[dep_layer]) > int(order_map[cur_layer]) or _is_disjoint_branch(grammar, cur_layer, dep_layer):
                    errors.append({
                        "code": "CASE_DEPENDENCY_LAYER_VIOLATION",
                        "case_id": case_id,
                        "case_layer": cur_layer,
                        "dep_case_id": dep_id,
                        "dep_layer": dep_layer,
                    })
            valid_deps.append(dep_id)
        adj[case_id] = valid_deps

    # 显式栈三色深度优先搜索检测有向环（避免长无环链触发 RecursionError）
    color: dict[str, int] = {cid: 0 for cid in by_case_id}
    reported_cycles: set[tuple[str, ...]] = set()
    for start in sorted(by_case_id.keys()):
        if color[start] != 0:
            continue
        color[start] = 1
        path_stack: list[str] = [start]
        frame_stack: list[tuple[str, int]] = [(start, 0)]
        while frame_stack:
            u, idx_v = frame_stack[-1]
            nbrs = adj.get(u, [])
            if idx_v >= len(nbrs):
                frame_stack.pop()
                path_stack.pop()
                color[u] = 2
                continue
            frame_stack[-1] = (u, idx_v + 1)
            v = nbrs[idx_v]
            st = color.get(v, 0)
            if st == 1:
                pos = path_stack.index(v)
                cyc = tuple(path_stack[pos:] + [v])
                if cyc not in reported_cycles:
                    reported_cycles.add(cyc)
                    errors.append({"code": "CASE_DEPENDENCY_CYCLE", "cycle": list(cyc)})
            elif st == 0:
                color[v] = 1
                path_stack.append(v)
                frame_stack.append((v, 0))

    return {
        "ok": len(errors) == 0,
        "case_count": len(cases),
        "baseline_case_count": len(base_cases),
        "local_case_count": len(local_cases),
        "by_layer": by_layer,
        "by_kind": by_kind,
        "errors": errors,
        "warnings": warnings,
        "cases": cases,
    }


def _parse_tz_iso_timestamp(raw: str) -> tuple[bool, str]:
    """严格校核带时区 ISO-8601 时间戳（验证真实日历、时分秒范围及合法时区偏移 HH∈[0,14], MM∈[0,59]）。"""
    val = raw.strip()
    if not val:
        return False, "empty"
    m = _ANCHOR_TZ_DATETIME_RE.match(val)
    if not m:
        return False, "requires_tz_aware_iso8601"
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hour, minute = int(m.group(4)), int(m.group(5))
    sec = int(m.group(6)) if m.group(6) is not None else 0
    if year < 2000 or year > 2090:
        return False, "placeholder_year"
    if m.group(8) != "Z":
        tz_h, tz_m = int(m.group(10)), int(m.group(11))
        if tz_h > 14 or tz_m > 59 or (tz_h == 14 and tz_m != 0):
            return False, "invalid_timezone_offset"
    try:
        datetime.datetime(year, month, day, hour, minute, sec)
    except ValueError:
        return False, "invalid_calendar_datetime"
    return True, "tz_datetime"


def _find_matching_backticks_in_line(line: str, start: int, k: int) -> int:
    """在单行内从 start 起查找长度恰好为 k 的闭合反引号串，返回闭合串之后的位置，未找到返回 -1。"""
    n = len(line)
    p = start
    while p < n:
        if line[p] == "`":
            q = p
            while q < n and line[q] == "`":
                q += 1
            if q - p == k:
                return q
            p = q
        else:
            p += 1
    return -1


def _mask_inline_code_spans(text: str) -> str:
    """按 CommonMark 规则精确屏蔽单/多反引号行内代码（含跨行段落内代码），用空格替换并保留换行符与字符偏移。"""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "`":
            j = i
            while j < n and text[j] == "`":
                j += 1
            k = j - i
            close_pos = -1
            p = j
            while p < n:
                if text[p] == "\n" and p + 1 < n and text[p + 1] == "\n":
                    break
                if text[p] == "`":
                    q = p
                    while q < n and text[q] == "`":
                        q += 1
                    if q - p == k:
                        close_pos = q
                        break
                    p = q
                else:
                    p += 1
            if close_pos >= 0:
                for ch in text[i:close_pos]:
                    out.append("\n" if ch == "\n" else " ")
                i = close_pos
            else:
                out.append(text[i:j])
                i = j
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _strip_inline_code_spans(line: str) -> str:
    return _mask_inline_code_spans(line)


def _strip_md_emphasis(cell: str) -> str:
    """剥离表格单元格或表头中的 Markdown 强调标记（**、__、*、_、`、~~），保留正文字符。"""
    return re.sub(r"[*_`~]+", "", cell).strip()


def _norm_ref_label(label: str) -> str:
    return re.sub(r"\s+", " ", label.strip()).lower()


def _parse_yaml_scalar(raw: str) -> tuple[bool, str]:
    """严格解析单行 YAML 标量（拒绝空值、null、集合/映射字面量、未闭合引号及尖括号占位符）。"""
    s = raw.strip()
    if not s:
        return False, ""
    if s[0] in ("[", "{") or s in ("[]", "{}"):
        return False, ""
    if s[0] in ('"', "'"):
        quote = s[0]
        if len(s) < 2 or not s.endswith(quote) or quote in s[1:-1]:
            return False, ""
        s = s[1:-1].strip()
    elif '"' in s or "'" in s:
        return False, ""
    if not s:
        return False, ""
    if s.lower() in ("null", "none", "~", "tbd", "n/a", "todo", "fixme"):
        return False, ""
    if "<" in s and ">" in s:
        return False, ""
    return True, s


def _leading_indent_columns(line: str) -> int:
    """按 CommonMark 规则计算行首缩进列宽（空格计 1 列，制表符按 4 列对齐）。"""
    cols = 0
    for ch in line:
        if ch == " ":
            cols += 1
        elif ch == "\t":
            cols += 4 - (cols % 4)
        else:
            break
    return cols


def _scan_markdown_lines(lines: list[str], start_lineno: int) -> list[dict[str, Any]]:
    """单趟统一扫描 Markdown 围栏、4 空格/Tab 缩进代码块、行内代码、多行 HTML 注释与引用块。"""
    records: list[dict[str, Any]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    in_comment = False
    in_inline_code = 0
    in_indented_code = False
    prev_block_break = True
    list_content_col: int | None = None
    total_lines = len(lines)
    list_item_re = re.compile(r"^([ \t]*)(?:[-*+]|\d{1,9}[.)])([ \t]+)")

    for idx, raw_line in enumerate(lines):
        lineno = start_lineno + idx
        if not in_fence:
            m_open = re.match(r"^ {0,3}(`{3,}|~{3,})", raw_line)
            if m_open and not in_comment and in_inline_code == 0 and not in_indented_code:
                in_fence = True
                fence_char = m_open.group(1)[0]
                fence_len = len(m_open.group(1))
                list_content_col = None
                prev_block_break = False
                records.append({
                    "lineno": lineno,
                    "raw": raw_line,
                    "visible": "",
                    "in_fence": True,
                    "is_fence_delim": True,
                    "in_indented_code": False,
                    "in_quote": False,
                })
                continue
        else:
            m_close = re.match(rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_len},}}\s*$", raw_line)
            if m_close:
                in_fence = False
                fence_char = ""
                fence_len = 0
                prev_block_break = True
                records.append({
                    "lineno": lineno,
                    "raw": raw_line,
                    "visible": "",
                    "in_fence": True,
                    "is_fence_delim": True,
                    "in_indented_code": False,
                    "in_quote": False,
                })
                continue
            records.append({
                "lineno": lineno,
                "raw": raw_line,
                "visible": "",
                "in_fence": True,
                "is_fence_delim": False,
                "in_indented_code": False,
                "in_quote": False,
            })
            continue

        # 识别 CommonMark 4 空格 / Tab 缩进代码块（排除列表项续行与嵌套列表）
        if not in_comment and in_inline_code == 0:
            if not raw_line.strip():
                prev_block_break = True
                records.append({
                    "lineno": lineno,
                    "raw": raw_line,
                    "visible": "",
                    "in_fence": False,
                    "is_fence_delim": False,
                    "in_indented_code": False,
                    "in_quote": False,
                })
                continue
            indent_cols = _leading_indent_columns(raw_line)
            code_threshold = (list_content_col + 4) if list_content_col is not None else 4
            if indent_cols >= code_threshold and (prev_block_break or in_indented_code):
                in_indented_code = True
                prev_block_break = False
                records.append({
                    "lineno": lineno,
                    "raw": raw_line,
                    "visible": raw_line,
                    "in_fence": False,
                    "is_fence_delim": False,
                    "in_indented_code": True,
                    "in_quote": False,
                })
                continue
            in_indented_code = False

        # 优先跟踪单/多反引号行内代码跨度，避免行内代码中的 `<!--` 误开启 HTML 注释
        visible_chars: list[str] = []
        pos = 0
        n = len(raw_line)
        while pos < n:
            if in_inline_code > 0:
                close_bt = _find_matching_backticks_in_line(raw_line, pos, in_inline_code)
                if close_bt < 0:
                    visible_chars.append(raw_line[pos:])
                    pos = n
                else:
                    visible_chars.append(raw_line[pos:close_bt])
                    pos = close_bt
                    in_inline_code = 0
            elif in_comment:
                end_c = raw_line.find("-->", pos)
                if end_c < 0:
                    pos = n
                else:
                    in_comment = False
                    pos = end_c + 3
            else:
                start_c = raw_line.find("<!--", pos)
                bt_pos = raw_line.find("`", pos)
                if bt_pos >= 0 and (start_c < 0 or bt_pos < start_c):
                    visible_chars.append(raw_line[pos:bt_pos])
                    bt_end = bt_pos
                    while bt_end < n and raw_line[bt_end] == "`":
                        bt_end += 1
                    k = bt_end - bt_pos
                    close_same = _find_matching_backticks_in_line(raw_line, bt_end, k)
                    if close_same >= 0:
                        visible_chars.append(raw_line[bt_pos:close_same])
                        pos = close_same
                    else:
                        found_later = False
                        for la_idx in range(idx + 1, total_lines):
                            la_line = lines[la_idx]
                            if not la_line.strip() or re.match(r"^ {0,3}(`{3,}|~{3,})", la_line):
                                break
                            if _find_matching_backticks_in_line(la_line, 0, k) >= 0:
                                found_later = True
                                break
                        if found_later:
                            in_inline_code = k
                            visible_chars.append(raw_line[bt_pos:])
                            pos = n
                        else:
                            visible_chars.append(raw_line[bt_pos:bt_end])
                            pos = bt_end
                elif start_c < 0:
                    visible_chars.append(raw_line[pos:])
                    pos = n
                else:
                    visible_chars.append(raw_line[pos:start_c])
                    in_comment = True
                    pos = start_c + 4
        visible = "".join(visible_chars)
        in_quote = bool(re.match(r"^ {0,3}>", visible))
        if not visible.strip():
            prev_block_break = True
        elif re.match(r"^ {0,3}#{1,6}\s+", visible):
            list_content_col = None
            prev_block_break = True
        else:
            m_li = list_item_re.match(visible)
            if m_li:
                marker_col = _leading_indent_columns(m_li.group(1))
                list_content_col = marker_col + len(m_li.group(0)) - len(m_li.group(1))
                prev_block_break = False
            else:
                cur_indent = _leading_indent_columns(visible)
                if list_content_col is not None and cur_indent < list_content_col:
                    list_content_col = None
                prev_block_break = False
        records.append({
            "lineno": lineno,
            "raw": raw_line,
            "visible": visible,
            "in_fence": False,
            "is_fence_delim": False,
            "in_indented_code": False,
            "in_quote": in_quote,
        })
    return records


def _parse_inline_dest_and_title(text: str, paren_open_idx: int) -> tuple[str, int] | None:
    """解析 CommonMark 内联链接 `(...)` 内部（支持跨行、平衡括号路径、尖括号目标以及 \"\"/''/() 三种标题）。"""
    n = len(text)
    if paren_open_idx >= n or text[paren_open_idx] != "(":
        return None
    p = paren_open_idx + 1
    while p < n and text[p] in " \t\r\n":
        p += 1
    if p < n and text[p] == ")":
        return "", p + 1
    if p >= n:
        return None

    dest = ""
    if text[p] == "<":
        q = p + 1
        chars: list[str] = []
        while q < n:
            ch = text[q]
            if ch == "\\" and q + 1 < n:
                chars.append(text[q + 1])
                q += 2
                continue
            if ch == ">":
                dest = "".join(chars).strip()
                p = q + 1
                break
            if ch in ("\n", "<"):
                return None
            chars.append(ch)
            q += 1
        else:
            return None
    else:
        q = p
        depth = 0
        chars = []
        while q < n:
            ch = text[q]
            if ch == "\\" and q + 1 < n:
                chars.append(text[q + 1])
                q += 2
                continue
            if ch in " \t\r\n":
                break
            if ch == "(":
                depth += 1
                chars.append(ch)
                q += 1
            elif ch == ")":
                if depth == 0:
                    break
                depth -= 1
                chars.append(ch)
                q += 1
            else:
                chars.append(ch)
                q += 1
        if depth != 0 or not chars:
            return None
        dest = "".join(chars).strip()
        p = q

    ws_start = p
    while p < n and text[p] in " \t\r\n":
        p += 1
    if p < n and text[p] == ")":
        return dest, p + 1
    if p == ws_start or p >= n:
        return None

    # 解析可选链接标题："..."、'...' 或 (...)
    opener = text[p]
    if opener in ('"', "'"):
        p += 1
        while p < n:
            if text[p] == "\\" and p + 1 < n:
                p += 2
                continue
            if text[p] == "\n" and p + 1 < n and text[p + 1] == "\n":
                return None
            if text[p] == opener:
                p += 1
                break
            p += 1
        else:
            return None
    elif opener == "(":
        p += 1
        tdepth = 1
        while p < n and tdepth > 0:
            if text[p] == "\\" and p + 1 < n:
                p += 2
                continue
            if text[p] == "\n" and p + 1 < n and text[p + 1] == "\n":
                return None
            if text[p] == "(":
                tdepth += 1
            elif text[p] == ")":
                tdepth -= 1
            p += 1
        if tdepth != 0:
            return None
    else:
        return None

    while p < n and text[p] in " \t\r\n":
        p += 1
    if p < n and text[p] == ")":
        return dest, p + 1
    return None


def _extract_markdown_links_from_chunk(
    chunk_recs: list[dict[str, Any]],
    ref_defs: dict[str, str],
    ref_def_linenos: set[int],
) -> tuple[list[tuple[int, str, str]], str]:
    """从连续可见块提取全语法 Markdown 链接（跨行内联、平衡括号、()标题、完整/折叠/简写引用），并返回剥离目标后的批次匹配正文。"""
    if not chunk_recs:
        return [], ""
    chunk_linenos = [int(r["lineno"]) for r in chunk_recs]
    orig_lines = [str(r["visible"]) for r in chunk_recs]
    # 引用定义行仅用于解析目标，既不作为简写引用匹配，也不参与批次号正文匹配
    cleaned_lines = [
        (" " * len(ln)) if lineno in ref_def_linenos else ln
        for ln, lineno in zip(orig_lines, chunk_linenos)
    ]
    chunk_text = "\n".join(cleaned_lines)
    scan_text = _mask_inline_code_spans(chunk_text)
    n = len(scan_text)

    found: list[tuple[int, str, str]] = []
    dest_spans: list[tuple[int, int]] = []

    def _lineno_at(offset: int) -> int:
        return chunk_linenos[chunk_text.count("\n", 0, offset)]

    i = 0
    while i < n:
        ch = scan_text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch != "[":
            i += 1
            continue

        # 扫描平衡的标签内容 [label]（允许嵌套方括号但不跨空行）
        j = i + 1
        bdepth = 1
        valid_label = True
        while j < n and bdepth > 0:
            if scan_text[j] == "\\" and j + 1 < n:
                j += 2
                continue
            if scan_text[j] == "\n" and j + 1 < n and scan_text[j + 1] == "\n":
                valid_label = False
                break
            if scan_text[j] == "[":
                bdepth += 1
            elif scan_text[j] == "]":
                bdepth -= 1
                if bdepth == 0:
                    break
            j += 1
        if not valid_label or bdepth != 0 or j >= n:
            i += 1
            continue

        label_text = scan_text[i + 1:j]
        lineno = _lineno_at(i)

        # 1. 内联链接 [label](dest [title])
        if j + 1 < n and scan_text[j + 1] == "(":
            parsed = _parse_inline_dest_and_title(scan_text, j + 1)
            if parsed is not None:
                dest, close_after = parsed
                dest_spans.append((j + 1, close_after))
                if dest:
                    found.append((lineno, dest, "inline"))
                i = close_after
                continue

        # 2. 完整/折叠引用式链接 [label][ref] 或 [label][]
        if j + 1 < n and scan_text[j + 1] == "[":
            k = j + 2
            ref_ok = True
            while k < n:
                if scan_text[k] == "\\" and k + 1 < n:
                    k += 2
                    continue
                if scan_text[k] == "[":
                    ref_ok = False
                    break
                if scan_text[k] == "\n" and k + 1 < n and scan_text[k + 1] == "\n":
                    ref_ok = False
                    break
                if scan_text[k] == "]":
                    break
                k += 1
            if ref_ok and k < n and scan_text[k] == "]":
                ref_key = _norm_ref_label(scan_text[j + 2:k]) or _norm_ref_label(label_text)
                if ref_key and ref_key in ref_defs:
                    dest_spans.append((j + 1, k + 1))
                    found.append((lineno, ref_defs[ref_key], "reference"))
                    i = k + 1
                    continue

        # 3. 简写引用式链接 [label]
        shortcut_key = _norm_ref_label(label_text)
        if shortcut_key and shortcut_key in ref_defs:
            found.append((lineno, ref_defs[shortcut_key], "shortcut_reference"))
            i = j + 1
            continue

        i += 1

    # 生成剥离内联链接目标 `(dest ...)` 与裸 HTTP URL 后的正文（保留行内代码中的批次号）
    prose_chars = list(chunk_text)
    for ds, de in dest_spans:
        for pos in range(ds, de):
            if prose_chars[pos] != "\n":
                prose_chars[pos] = " "
    prose_no_dest = _HTTP_URI_RE.sub("", "".join(prose_chars))
    return found, prose_no_dest


def audit_project_anchors(
    anchors_path: Path,
    repo_root: Path | None = None,
    lexicon_dir: Path | None = None,
) -> dict[str, Any]:
    """核验课题层活档案 (.cae/project_anchors.md) 的符号链接与仓库边界、元数据、四节结构、上下位隔离与单源指针。"""
    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if anchors_path.is_symlink():
        return {
            "ok": False,
            "file": str(anchors_path),
            "repo_root": str(repo_root) if repo_root else "",
            "metadata": {},
            "sections": [],
            "checked_links": [],
            "violation_count": 1,
            "violations": [{"code": "ANCHOR_FILE_IS_SYMLINK", "path": str(anchors_path)}],
            "warnings": [],
        }

    if not anchors_path.exists():
        return {
            "ok": False,
            "file": str(anchors_path),
            "repo_root": str(repo_root) if repo_root else "",
            "metadata": {},
            "sections": [],
            "checked_links": [],
            "violation_count": 1,
            "violations": [{"code": "ANCHOR_FILE_NOT_FOUND", "path": str(anchors_path)}],
            "warnings": [],
        }
    if not anchors_path.is_file():
        return {
            "ok": False,
            "file": str(anchors_path),
            "repo_root": str(repo_root) if repo_root else "",
            "metadata": {},
            "sections": [],
            "checked_links": [],
            "violation_count": 1,
            "violations": [{"code": "ANCHOR_NOT_REGULAR_FILE", "path": str(anchors_path)}],
            "warnings": [],
        }

    # 先基于未解析逻辑路径确定预期仓库边界，确认真实路径不越界后才允许读取文件内容
    logical_abs = anchors_path.absolute()
    if repo_root is not None:
        root_bound = repo_root.resolve()
    elif logical_abs.parent.name == ".cae":
        root_bound = logical_abs.parent.parent.resolve()
    else:
        root_bound = logical_abs.parent.resolve()

    resolved_anchors = anchors_path.resolve()
    if not resolved_anchors.is_relative_to(root_bound):
        return {
            "ok": False,
            "file": str(anchors_path),
            "repo_root": str(root_bound),
            "metadata": {},
            "sections": [],
            "checked_links": [],
            "violation_count": 1,
            "violations": [{
                "code": "ANCHOR_FILE_OUTSIDE_REPO_ROOT",
                "path": str(anchors_path),
                "repo_root": str(root_bound),
            }],
            "warnings": [],
        }

    raw_bytes = core.read_bounded_bytes(anchors_path, 256 * 1024)
    if b"\x00" in raw_bytes:
        violations.append({"code": "ANCHOR_CONTAINS_NUL_BYTE"})
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raw_text = raw_bytes.decode("utf-8-sig", errors="replace")
        violations.append({"code": "ANCHOR_INVALID_UTF8"})

    if raw_text.startswith("\ufeff"):
        warnings.append({"code": "ANCHOR_UTF8_BOM_WARNING"})
        raw_text = raw_text.lstrip("\ufeff")

    norm_text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    all_lines = norm_text.split("\n")

    # 1. 严格要求首行起止 `---` 包裹的两键头部元数据（仅允许 active_batch_id 与 last_reorganized_at，严格标量）
    allowed_meta_keys = frozenset({"active_batch_id", "last_reorganized_at"})
    metadata: dict[str, str] = {}
    meta_key_counts: dict[str, int] = {}
    body_start_idx = 0
    if not all_lines or all_lines[0].strip() != "---":
        violations.append({"code": "ANCHOR_MISSING_FRONTMATTER", "line": 1})
    else:
        close_idx = -1
        for i in range(1, len(all_lines)):
            if all_lines[i].strip() == "---":
                close_idx = i
                break
        if close_idx < 0:
            violations.append({"code": "ANCHOR_UNCLOSED_FRONTMATTER", "line": 1})
        else:
            for i in range(1, close_idx):
                ln = all_lines[i].strip()
                if not ln or ln.startswith("#"):
                    continue
                m_kv = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$", ln)
                if not m_kv:
                    violations.append({"code": "ANCHOR_INVALID_FRONTMATTER_LINE", "line": i + 1, "text": ln[:80]})
                    continue
                k, raw_v = m_kv.group(1), m_kv.group(2)
                if k not in allowed_meta_keys:
                    violations.append({"code": "ANCHOR_UNKNOWN_METADATA_KEY", "key": k, "line": i + 1})
                    continue
                meta_key_counts[k] = meta_key_counts.get(k, 0) + 1
                if meta_key_counts[k] > 1:
                    violations.append({"code": "ANCHOR_DUPLICATE_METADATA_KEY", "key": k, "line": i + 1})
                ok_sc, scalar_val = _parse_yaml_scalar(raw_v)
                if not ok_sc:
                    violations.append({"code": "ANCHOR_INVALID_METADATA_VALUE", "key": k, "line": i + 1, "value": raw_v.strip()})
                else:
                    metadata[k] = scalar_val
            body_start_idx = close_idx + 1

    # 2. 单趟统一 Markdown 扫描（围栏长度、多反引号行内代码、多行 HTML 注释与引用块完全一致）
    scanned = _scan_markdown_lines(all_lines[body_start_idx:], body_start_idx + 1)

    # 收集全篇可见行中的引用式链接定义 [ref]: dest（支持单行与双行定义以及 ""/''/() 标题）
    ref_defs: dict[str, str] = {}
    ref_def_lines: list[tuple[int, str, str]] = []
    ref_def_linenos: set[int] = set()
    ref_def_re = re.compile(
        r"^ {0,3}\[([^\]]+)\]:\s*(?:<([^>\n]+)>|(\S+))(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*$"
    )
    ref_def_head_re = re.compile(r"^ {0,3}\[([^\]]+)\]:\s*$")
    ref_def_dest_re = re.compile(r"^\s*(?:<([^>\n]+)>|(\S+))(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*$")
    s_i = 0
    while s_i < len(scanned):
        rec = scanned[s_i]
        if rec["in_fence"] or rec["in_indented_code"] or rec["in_quote"]:
            s_i += 1
            continue
        m_rd = ref_def_re.match(rec["visible"])
        if m_rd:
            rkey = _norm_ref_label(m_rd.group(1))
            rtarget = (m_rd.group(2) or m_rd.group(3) or "").strip()
            if rkey and rkey not in ref_defs:
                ref_defs[rkey] = rtarget
            ref_def_lines.append((rec["lineno"], rkey, rtarget))
            ref_def_linenos.add(int(rec["lineno"]))
            s_i += 1
            continue
        m_rh = ref_def_head_re.match(rec["visible"])
        if m_rh and s_i + 1 < len(scanned):
            nxt = scanned[s_i + 1]
            if not nxt["in_fence"] and not nxt["in_indented_code"] and not nxt["in_quote"]:
                m_dest = ref_def_dest_re.match(nxt["visible"])
                if m_dest:
                    rkey = _norm_ref_label(m_rh.group(1))
                    rtarget = (m_dest.group(1) or m_dest.group(2) or "").strip()
                    if rkey and rkey not in ref_defs:
                        ref_defs[rkey] = rtarget
                    ref_def_lines.append((rec["lineno"], rkey, rtarget))
                    ref_def_linenos.add(int(rec["lineno"]))
                    ref_def_linenos.add(int(nxt["lineno"]))
                    s_i += 2
                    continue
        s_i += 1

    h1_lines: list[int] = []
    h2_entries: list[tuple[int, int, str]] = []  # (scanned_idx, abs_lineno, heading)
    meta_redecl_re = re.compile(r"^(?:[-*]\s*)?(?:`?)(active_batch_id|last_reorganized_at)(?:`?)\s*[:：]\s*(.*)$")
    preamble_lines: list[tuple[int, str]] = []

    for s_idx, rec in enumerate(scanned):
        if rec["in_fence"] or rec["in_indented_code"] or rec["in_quote"]:
            continue
        vis = rec["visible"]
        stripped = vis.strip()
        lineno = rec["lineno"]
        if not stripped:
            continue

        m_h = re.match(r"^ {0,3}(#{1,6})\s+(.+?)\s*$", vis)
        if m_h:
            level = len(m_h.group(1))
            htext = m_h.group(2).strip()
            if level == 1:
                h1_lines.append(lineno)
            elif level == 2:
                h2_entries.append((s_idx, lineno, htext))
            if level >= 2 and _STACKED_PATCH_HEADING_RE.search(htext):
                violations.append({"code": "ANCHOR_STACKED_PATCH_HEADING", "line": lineno, "text": htext[:80]})
            continue

        if re.match(r"^\*\*[^*]+\*\*\s*$", stripped) and _STACKED_PATCH_HEADING_RE.search(stripped):
            violations.append({"code": "ANCHOR_STACKED_PATCH_HEADING", "line": lineno, "text": stripped[:80]})

        m_meta = meta_redecl_re.match(stripped)
        if m_meta:
            k = m_meta.group(1)
            violations.append({"code": "ANCHOR_METADATA_OUTSIDE_FRONTMATTER", "key": k, "line": lineno})
            continue

        if not h2_entries and int(lineno) not in ref_def_linenos:
            preamble_lines.append((lineno, stripped))

    if len(h1_lines) > 1:
        violations.append({"code": "ANCHOR_MULTIPLE_H1_TITLES", "lines": h1_lines})
    if preamble_lines:
        violations.append({
            "code": "ANCHOR_PREAMBLE_PROSE",
            "line": preamble_lines[0][0],
            "text": preamble_lines[0][1][:80],
        })

    for req_key in ("active_batch_id", "last_reorganized_at"):
        if req_key not in metadata:
            if not any(v.get("code") == "ANCHOR_INVALID_METADATA_VALUE" and v.get("key") == req_key for v in violations):
                violations.append({"code": "ANCHOR_MISSING_METADATA", "key": req_key})
    if "last_reorganized_at" in metadata:
        ok_dt, dt_reason = _parse_tz_iso_timestamp(metadata["last_reorganized_at"])
        if not ok_dt:
            violations.append({
                "code": "ANCHOR_INVALID_METADATA_VALUE",
                "key": "last_reorganized_at",
                "value": metadata["last_reorganized_at"],
                "reason": dt_reason,
            })

    found_headings = [h for _, _, h in h2_entries]
    if tuple(found_headings) != REQUIRED_ANCHOR_HEADINGS:
        violations.append({
            "code": "ANCHOR_SECTION_STRUCTURE_INVALID",
            "expected": list(REQUIRED_ANCHOR_HEADINGS),
            "found": found_headings,
        })

    # 基于单趟扫描结果切分各节记录
    section_recs: dict[str, list[dict[str, Any]]] = {}
    for idx_h, (start_sidx, _, heading) in enumerate(h2_entries):
        end_sidx = h2_entries[idx_h + 1][0] if idx_h + 1 < len(h2_entries) else len(scanned)
        if heading not in section_recs:
            section_recs[heading] = scanned[start_sidx + 1:end_sidx]

    for req_h in REQUIRED_ANCHOR_HEADINGS:
        if req_h in section_recs:
            has_visible_content = any(
                (not r["in_fence"] and r["visible"].strip()) or (r["in_fence"] and not r["is_fence_delim"] and r["raw"].strip())
                for r in section_recs[req_h]
            )
            if not has_visible_content:
                violations.append({"code": "ANCHOR_EMPTY_SECTION", "section": req_h})

    # 载入可选语法核心表中的禁用无定量词
    grammar_deg: list[str] = [
        "足够小", "很大", "极小", "极大", "低速", "高速", "极快", "近似地", "显然", "天然", "本质上",
    ]
    grammar_vague: list[str] = [
        "在低速下", "在高速下", "在热力学下", "在宏观下", "在微观下", "在平衡态下", "在小扰动下",
    ]
    if lexicon_dir is not None and (lexicon_dir / "grammar_core.json").is_file():
        try:
            g = load_grammar_core(lexicon_dir)
            grammar_deg = [str(x) for x in (g.get("banned_degree_modifiers") or grammar_deg)]
            grammar_vague = [str(x) for x in (g.get("banned_vague_under_phrases") or grammar_vague)]
        except (ValueError, OSError):
            pass

    # 3. 第一节：上位问题与核心建模假设（严禁下位代码行号、源码路径、CLI 命令、强行引入具体算术载体与含混跨尺度推导）
    sec1_name = REQUIRED_ANCHOR_HEADINGS[0]
    if sec1_name in section_recs:
        for rec in section_recs[sec1_name]:
            lineno = rec["lineno"]
            if rec["in_fence"]:
                if rec["is_fence_delim"] and re.match(r"^ {0,3}(`{3,}|~{3,})", rec["raw"]):
                    violations.append({"code": "ANCHOR_SEC1_CLI_COMMAND", "line": lineno, "detail": "fenced_code_in_sec1"})
                continue
            if rec["in_indented_code"]:
                violations.append({"code": "ANCHOR_SEC1_CLI_COMMAND", "line": lineno, "detail": "indented_code_in_sec1"})
                continue
            clean_ln = _normalize_scan_text(rec["visible"])
            if not clean_ln.strip():
                continue
            clean_no_http = _HTTP_URI_RE.sub("", clean_ln)
            m_lc = _ANCHOR_SEC1_LINE_CITE_RE.search(clean_no_http)
            if m_lc:
                violations.append({"code": "ANCHOR_SEC1_CODE_LINE_CITATION", "line": lineno, "match": m_lc.group(0)})
            m_impl = _ANCHOR_SEC1_IMPL_PATH_RE.search(_strip_inline_code_spans(clean_no_http)) or _ANCHOR_SEC1_IMPL_PATH_RE.search(clean_no_http)
            if m_impl:
                # 若为 Markdown 链接内的 docs/ 说明文件，不误报；源码后缀 (.py/.cpp 等) 在第一节一律禁止
                violations.append({"code": "ANCHOR_SEC1_CODE_LINE_CITATION", "line": lineno, "match": m_impl.group(0)})
            m_cli = _ANCHOR_SEC1_CLI_RE.search(clean_no_http)
            if m_cli:
                violations.append({"code": "ANCHOR_SEC1_CLI_COMMAND", "line": lineno, "match": m_cli.group(0).strip()})
            m_cc = _ANCHOR_SEC1_CONCRETE_CARRIER_RE.search(clean_no_http)
            if m_cc:
                violations.append({"code": "ANCHOR_SEC1_CONCRETE_CARRIER", "line": lineno, "match": m_cc.group(0)})
            m_vd = _ANCHOR_SEC1_VAGUE_DERIV_RE.search(clean_no_http)
            if m_vd:
                violations.append({"code": "ANCHOR_SEC1_VAGUE_DERIVATION", "line": lineno, "term": m_vd.group(0)})
            for term in grammar_vague:
                if term in clean_no_http:
                    violations.append({"code": "ANCHOR_SEC1_VAGUE_DERIVATION", "line": lineno, "term": term})
            # 保护数学专名“极小值原理/极大值原理/极小化/极大似然”不被误报为无定量修饰词
            clean_deg = _ANCHOR_MATH_EXTREMUM_GUARD_RE.sub("", clean_no_http)
            for term in grammar_deg:
                if term in clean_deg:
                    violations.append({"code": "ANCHOR_SEC1_VAGUE_DERIVATION", "line": lineno, "term": term})

    # 4. 第二节：现役数据批次与单源指针（完整标识符匹配批次号、全语法相对文件指针核验、拦截易老化统计）
    sec2_name = REQUIRED_ANCHOR_HEADINGS[1]
    checked_links: list[str] = []
    valid_file_links: list[str] = []

    def _validate_sec2_link(lineno: int, raw_target: str, *, count_as_pointer: bool = True) -> None:
        if raw_target.startswith(("http://", "https://", "mailto:")):
            return
        path_no_frag = raw_target.split("#", 1)[0].split("?", 1)[0]
        decoded_rel = unquote(path_no_frag)
        low_raw = raw_target.lower()
        low_dec = decoded_rel.lower()

        if (
            low_raw.startswith(("file://", "conversation://", "//", "\\\\"))
            or low_dec.startswith(("file:", "//", "\\\\"))
            or decoded_rel.startswith(("/", "\\", "~", "%"))
            or re.match(r"^[A-Za-z]:[/\\]", decoded_rel)
            or re.match(r"^[A-Za-z]:[/\\]", raw_target)
        ):
            violations.append({"code": "ANCHOR_SEC2_NON_RELATIVE_LINK", "line": lineno, "target": raw_target})
            return

        if not decoded_rel:
            return

        candidate = anchors_path.parent / decoded_rel
        try:
            resolved_target = candidate.resolve()
        except OSError:
            violations.append({"code": "ANCHOR_SEC2_BROKEN_LINK", "line": lineno, "target": raw_target})
            return

        if not resolved_target.is_relative_to(root_bound):
            violations.append({
                "code": "ANCHOR_SEC2_LINK_ESCAPES_ROOT",
                "line": lineno,
                "target": raw_target,
                "repo_root": str(root_bound),
            })
            return

        if count_as_pointer:
            checked_links.append(raw_target)
        if not resolved_target.exists():
            violations.append({"code": "ANCHOR_SEC2_BROKEN_LINK", "line": lineno, "target": raw_target})
        elif not resolved_target.is_file():
            violations.append({"code": "ANCHOR_SEC2_LINK_NOT_FILE", "line": lineno, "target": raw_target})
        elif count_as_pointer:
            valid_file_links.append(raw_target)

    if sec2_name in section_recs:
        sec2_recs = section_recs[sec2_name]
        # 将第二节连续非代码块（非围栏且非 4 空格/Tab 缩进代码块）可见行分块，执行跨行全语法链接解析并同步剥离链接目标与隐藏引用标签
        sec2_prose_parts: list[str] = []
        cur_chunk: list[dict[str, Any]] = []
        for rec in sec2_recs:
            if rec["in_fence"] or rec["in_indented_code"]:
                if cur_chunk:
                    chunk_links, chunk_prose = _extract_markdown_links_from_chunk(cur_chunk, ref_defs, ref_def_linenos)
                    for lk_ln, lk_target, _ in chunk_links:
                        _validate_sec2_link(lk_ln, lk_target, count_as_pointer=True)
                    sec2_prose_parts.append(chunk_prose)
                    cur_chunk = []
            else:
                cur_chunk.append(rec)
        if cur_chunk:
            chunk_links, chunk_prose = _extract_markdown_links_from_chunk(cur_chunk, ref_defs, ref_def_linenos)
            for lk_ln, lk_target, _ in chunk_links:
                _validate_sec2_link(lk_ln, lk_target, count_as_pointer=True)
            sec2_prose_parts.append(chunk_prose)

        sec2_visible_prose = "\n".join(sec2_prose_parts)
        active_batch = metadata.get("active_batch_id", "")
        if active_batch:
            batch_pat = re.compile(
                rf"(?<![A-Za-z0-9_.#-]){re.escape(active_batch)}(?![A-Za-z0-9_-]|\.[A-Za-z0-9_-])"
            )
            if not batch_pat.search(sec2_visible_prose):
                violations.append({"code": "ANCHOR_BATCH_ID_NOT_IN_SEC2", "active_batch_id": active_batch})

        table_header_cols: list[str] = []
        in_table = False
        for rec in sec2_recs:
            if rec["in_fence"] or rec["in_indented_code"]:
                in_table = False
                table_header_cols = []
                continue
            lineno = rec["lineno"]
            vis = rec["visible"]
            st = vis.strip()

            # 校验易老化测试/断言/加速比计数（覆盖正文与 GFM 表格，均剥离 Markdown 强调标记）
            norm_ln = _normalize_scan_text(vis)
            m_vol = _ANCHOR_VOLATILE_PROSE_RE.search(norm_ln) or _ANCHOR_VOLATILE_PROSE_RE.search(_strip_md_emphasis(norm_ln))
            if m_vol:
                violations.append({"code": "ANCHOR_SEC2_VOLATILE_COUNT", "line": lineno, "match": m_vol.group(0)})

            if "|" in st and not st.startswith(">"):
                cells = [c.strip() for c in st.strip("|").split("|")]
                if len(cells) >= 2:
                    is_sep = all(re.match(r"^:?-{2,}:?$", c) for c in cells if c)
                    if not in_table:
                        table_header_cols = cells
                        in_table = True
                    elif is_sep:
                        continue
                    else:
                        for c_idx, cell_val in enumerate(cells):
                            hdr = _strip_md_emphasis(table_header_cols[c_idx]) if c_idx < len(table_header_cols) else ""
                            clean_cell = _strip_md_emphasis(cell_val)
                            if hdr and _ANCHOR_VOLATILE_TABLE_KEY_RE.search(hdr) and _ANCHOR_NUMERIC_CELL_RE.match(clean_cell):
                                violations.append({
                                    "code": "ANCHOR_SEC2_VOLATILE_COUNT",
                                    "line": lineno,
                                    "match": f"{hdr}: {clean_cell}",
                                })
                        c0 = _strip_md_emphasis(cells[0])
                        c1 = _strip_md_emphasis(cells[1])
                        if _ANCHOR_VOLATILE_TABLE_KEY_RE.search(c0) and _ANCHOR_NUMERIC_CELL_RE.match(c1):
                            violations.append({
                                "code": "ANCHOR_SEC2_VOLATILE_COUNT",
                                "line": lineno,
                                "match": f"{c0}: {c1}",
                            })
            else:
                in_table = False
                table_header_cols = []

        if not valid_file_links:
            violations.append({"code": "ANCHOR_SEC2_NO_FILE_POINTER"})

    # 校验第二节内部定义的引用式目标（不计入有效已渲染指针，仅防越界/绝对路径）
    sec2_lineno_set = {r["lineno"] for r in section_recs.get(sec2_name, [])}
    for def_ln, _rkey, rtarget in ref_def_lines:
        if def_ln in sec2_lineno_set:
            _validate_sec2_link(def_ln, rtarget, count_as_pointer=False)

    # 5. 全文原始行扫描（覆盖头部元数据注释、HTML 注释与围栏代码块内部！）：未替换占位符、本机绝对路径泄露与禁用包装词
    for lineno, raw_line in enumerate(all_lines, start=1):
        clean_ln = _normalize_scan_text(raw_line)
        if not clean_ln.strip():
            continue
        clean_no_http = _HTTP_URI_RE.sub("", clean_ln)
        m_ph = _ANCHOR_PLACEHOLDER_TOKEN_RE.search(clean_no_http)
        if m_ph:
            violations.append({"code": "ANCHOR_UNRESOLVED_PLACEHOLDER", "line": lineno, "token": m_ph.group(0)})
        m_abs = _ANCHOR_LOCAL_ABS_PATH_RE.search(clean_no_http)
        if m_abs:
            violations.append({"code": "ANCHOR_LOCAL_ABSOLUTE_PATH", "line": lineno, "match": m_abs.group(0)})
        for bword in _ANCHOR_BANNED_TERMS:
            if bword in clean_ln:
                violations.append({"code": "ANCHOR_BANNED_TERM", "line": lineno, "term": bword})

    if len(raw_bytes) > 8192:
        warnings.append({"code": "ANCHOR_LARGE_FILE_WARNING", "bytes": len(raw_bytes)})

    return {
        "ok": len(violations) == 0,
        "file": str(anchors_path),
        "repo_root": str(root_bound),
        "metadata": metadata,
        "sections": found_headings,
        "checked_links": checked_links,
        "violation_count": len(violations),
        "violations": violations,
        "warnings": warnings,
    }


def slice_lexicon(
    lexicon_dir: Path,
    query_text: str,
    cases_path: Path | None = None,
    lean_dir: Path | None = None,
) -> dict[str, Any]:
    """按输入文本或查询词抽取相关概念、上游依赖子图及经联合核验的最多 5 条关联逻辑案例。"""
    state = verify_lexicon(lexicon_dir)
    if not state["ok"]:
        return {"ok": False, "errors": state["errors"], "matched": [], "subgraph": [], "matched_cases": []}

    raw_cases: list[dict[str, Any]] = []
    if cases_path is not None:
        case_state = verify_cases(lexicon_dir, cases_path, lean_dir=lean_dir)
        if not case_state["ok"]:
            return {
                "ok": False,
                "errors": case_state["errors"],
                "matched": [],
                "subgraph": [],
                "matched_cases": [],
            }
        raw_cases = case_state["cases"]

    by_cid = state["by_cid"]
    surface_index: dict[str, list[str]] = state["surface_index"]
    rejected_index: dict[str, str] = state["rejected_surface_index"]
    closure = state["closure"]

    matched_cids: list[str] = []
    matched_surfaces: list[dict[str, Any]] = []
    rejected_hits: list[dict[str, Any]] = []

    for s, cids in sorted(surface_index.items(), key=lambda kv: len(kv[0]), reverse=True):
        if s and s in query_text:
            matched_surfaces.append({"surface": s, "cids": cids, "polysemous": len(cids) >= 2})
            for c in cids:
                if c not in matched_cids:
                    matched_cids.append(c)

    for s, rcid in sorted(rejected_index.items(), key=lambda kv: len(kv[0]), reverse=True):
        if s and s in query_text:
            rnode = by_cid[rcid]
            rejected_hits.append({
                "surface": s,
                "cid": rcid,
                "name_zh": rnode["name_zh"],
                "rejection_reason": rnode.get("rejection_reason", ""),
            })

    keep: set[str] = set(matched_cids)
    for c in matched_cids:
        keep.update(closure[c]["upstream_cids"])

    subgraph = []
    for node in state["nodes"]:
        c = node["cid"]
        if c not in keep:
            continue
        subgraph.append({
            "cid": c,
            "layer": node["layer"],
            "rank": node["rank"],
            "gclass": node["gclass"],
            "cat": node["cat"],
            "name_zh": node["name_zh"],
            "aliases": node.get("aliases", []),
            "disambiguation": node.get("disambiguation", ""),
            "params": node.get("params", []),
            "inherited_hypotheses": [
                {"cid": h, "name_zh": by_cid[h]["name_zh"]}
                for h in closure[c]["inherited_hypotheses"]
            ],
            "inherited_unspecified": closure[c]["inherited_unspecified"],
            "non_sequitur": node.get("non_sequitur", []),
        })

    matched_cases: list[dict[str, Any]] = []
    if raw_cases:
        matched_set = set(matched_cids)
        scored: list[tuple[int, str, dict[str, Any]]] = []
        for row in raw_cases:
            c_cids = {str(x) for x in (row.get("concept_cids") or [])}
            score = 3 * len(c_cids & matched_set) + len(c_cids & (keep - matched_set))
            title = str(row.get("title") or "")
            if query_text.strip() and query_text.strip() in title:
                score += 4
            if score > 0:
                scored.append((score, str(row.get("case_id") or ""), row))
        scored.sort(key=lambda item: (-item[0], item[1]))
        for _, _, row in scored[:5]:
            matched_cases.append({
                "case_id": row.get("case_id", ""),
                "layer": row.get("layer", ""),
                "kind": row.get("kind", ""),
                "title": row.get("title", ""),
                "claim": row.get("claim", ""),
                "lean_theorems": row.get("lean_theorems", []),
                "missing_premises": row.get("missing_premises", []),
                "repair": row.get("repair", ""),
            })

    return {
        "ok": True,
        "matched_surfaces": matched_surfaces,
        "rejected_hits": rejected_hits,
        "subgraph_count": len(subgraph),
        "subgraph": subgraph,
        "matched_cases": matched_cases,
    }


def _find_non_overlapping_hits(text: str, terms: list[str]) -> list[tuple[int, int, str]]:
    """按最长词优先扫描原文，返回互不重叠的 (start, end, surface) 命中区间。"""
    ordered = sorted({t for t in terms if t}, key=len, reverse=True)
    occupied = [False] * len(text)
    hits: list[tuple[int, int, str]] = []
    for term in ordered:
        start = 0
        tlen = len(term)
        while True:
            idx = text.find(term, start)
            if idx < 0:
                break
            end = idx + tlen
            start = idx + 1
            if term.isascii():
                if idx > 0 and _ASCII_IDENT_CHAR_RE.match(text[idx - 1]):
                    continue
                if end < len(text) and _ASCII_IDENT_CHAR_RE.match(text[end]):
                    continue
            if any(occupied[idx:end]):
                continue
            for pos in range(idx, end):
                occupied[pos] = True
            hits.append((idx, end, term))
    hits.sort(key=lambda x: x[0])
    return hits


def _sentence_around(text: str, start: int, end: int) -> str:
    left = max(text.rfind(ch, 0, start) for ch in ("。", "；", "\n", "！", "？"))
    right_candidates = [pos for ch in ("。", "；", "\n", "！", "？") if (pos := text.find(ch, end)) >= 0]
    right = min(right_candidates) if right_candidates else len(text)
    return text[left + 1:right]


def _has_nonempty_param(mapping: dict[str, Any], key: str) -> bool:
    if key not in mapping:
        return False
    val = mapping[key]
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (int, float, bool)):
        return True
    if isinstance(val, list):
        return len(val) > 0 and all(
            item is not None and (not isinstance(item, str) or bool(item.strip()))
            for item in val
        )
    if isinstance(val, dict):
        return len(val) > 0
    return False


def _render_audit_table(
    doc_name: str,
    doc_sha256: str,
    resolved_items: list[dict[str, Any]],
    used_hyps: list[dict[str, str]],
    all_unspecified: list[str],
) -> str:
    lines = [
        "## 前提假设与待定项核对表",
        "",
        f"- 核对文稿：`{doc_name}`（SHA-256 前 16 位：`{doc_sha256[:16]}`）",
        "",
        "### 一、正文受管概念核对明细",
        "",
        "| 原文词面 | 绑定概念（层级与类别） | 摘要编号 | 传递依赖假设 | 保留待定项 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in resolved_items:
        hyps = "、".join(item["inherited_hypotheses_names"]) if item["inherited_hypotheses_names"] else "无（纯数学结论）"
        unspec = "、".join(item["inherited_unspecified"]) if item["inherited_unspecified"] else "无"
        lines.append(
            f"| {item['surface']} | {item['name_zh']}（{item['layer']}，{item['cat']}） | `{item['cid']}` | {hyps} | {unspec} |"
        )
    lines.extend(["", "### 二、汇总声明的可选建模假设", ""])
    if used_hyps:
        for h in used_hyps:
            lines.append(f"- {h['name_zh']}（`{h['cid']}`）")
    else:
        lines.append("- 无可选物理或经验建模假设（纯数学推导）。")
    lines.extend(["", "### 三、尚未给定的待定项清单", ""])
    if all_unspecified:
        for u in all_unspecified:
            lines.append(f"- {u}")
    else:
        lines.append("- 无待定项。")
    lines.append("")
    return "\n".join(lines)


def audit_document(
    lexicon_dir: Path,
    doc_path: Path,
    lexlock_path: Path | None = None,
) -> dict[str, Any]:
    """结合原始正文与配套 .lexlock.json 执行全文摘要校验、直扫违规检出与作用域前提及必填参数核对。"""
    state = verify_lexicon(lexicon_dir)
    if not state["ok"]:
        return {"ok": False, "violations": [{"code": "LEXICON_INVALID", "errors": state["errors"]}]}

    grammar = state["grammar"]
    by_cid: dict[str, dict[str, Any]] = state["by_cid"]
    surface_index: dict[str, list[str]] = state["surface_index"]
    rejected_index: dict[str, str] = state["rejected_surface_index"]
    closure = state["closure"]

    raw_bytes = core.read_bounded_bytes(doc_path, 4 * 1024 * 1024)
    doc_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode("utf-8-sig")

    lock_data: dict[str, Any] = {}
    violations: list[dict[str, Any]] = []
    if lexlock_path is not None and lexlock_path.is_file():
        lock_data = json.loads(core.read_bounded_bytes(lexlock_path, 4 * 1024 * 1024).decode("utf-8-sig"))
        declared_sha = str(lock_data.get("doc_sha256") or "").strip()
        if declared_sha and declared_sha != doc_sha256:
            violations.append({
                "code": "DOC_SHA256_MISMATCH",
                "declared": declared_sha,
                "actual": doc_sha256,
            })

    scope = lock_data.get("scope") if isinstance(lock_data.get("scope"), dict) else {}
    scope_params = scope.get("params") if isinstance(scope.get("params"), dict) else {}
    scope_hyps: set[str] = set()
    for h_ref in scope.get("hypotheses") or []:
        hs = str(h_ref).strip()
        if hs in by_cid:
            scope_hyps.add(hs)
        elif hs in surface_index and len(surface_index[hs]) == 1:
            scope_hyps.add(surface_index[hs][0])

    # 1. 原文直接扫描禁用无定量程度修饰词与含混介词短语（不重叠计数）
    deg_terms = [str(x) for x in (grammar.get("banned_degree_modifiers") or [])]
    deg_hits = _find_non_overlapping_hits(text, deg_terms)
    deg_spans = [(s, e) for s, e, _ in deg_hits]
    for s, e, term in deg_hits:
        violations.append({"code": "BANNED_DEGREE_MODIFIER", "term": term, "span": [s, e]})

    vague_terms = [str(x) for x in (grammar.get("banned_vague_under_phrases") or [])]
    for s, e, phrase in _find_non_overlapping_hits(text, vague_terms):
        if any(not (e <= ds or s >= de) for ds, de in deg_spans):
            continue
        violations.append({"code": "BANNED_VAGUE_PREPOSITION", "term": phrase, "span": [s, e]})

    # 2. 原文直接扫描禁用含混词 X
    for s, e, rterm in _find_non_overlapping_hits(text, list(rejected_index.keys())):
        rcid = rejected_index[rterm]
        violations.append({
            "code": "REJECTED_CONCEPT_X",
            "term": rterm,
            "cid": rcid,
            "name_zh": by_cid[rcid]["name_zh"],
            "span": [s, e],
            "reason": by_cid[rcid].get("rejection_reason", ""),
        })

    # 3. 索引配套核对文件中的显式绑定
    bindings_by_span: dict[tuple[int, int], dict[str, Any]] = {}
    for b in lock_data.get("bindings") or []:
        if not isinstance(b, dict):
            continue
        sp = b.get("span")
        if not (isinstance(sp, list) and len(sp) == 2 and all(isinstance(x, int) for x in sp)):
            violations.append({"code": "INVALID_BINDING_SPAN", "binding": b})
            continue
        s, e = sp[0], sp[1]
        surface = str(b.get("surface") or "")
        if s < 0 or e > len(text) or text[s:e] != surface:
            violations.append({
                "code": "BINDING_TEXT_MISMATCH",
                "span": [s, e],
                "declared_surface": surface,
                "actual_surface": text[s:e] if 0 <= s <= e <= len(text) else "",
            })
            continue
        bindings_by_span[(s, e)] = b

    # 4. 扫描原文中全部受管表面词（全部多义词 + 全部已收录 G3/G5 表面词）
    managed_surfaces: list[str] = []
    for surf, cids in surface_index.items():
        if len(cids) >= 2:
            managed_surfaces.append(surf)
        elif any(by_cid[c].get("gclass") in ("G3", "G5") for c in cids):
            managed_surfaces.append(surf)

    preps_cfg = grammar.get("g4_prepositions") or {}
    deriv_verbs = [str(x) for x in (grammar.get("illegal_hypothesis_derivation_verbs") or [])]
    resolved_items: list[dict[str, Any]] = []
    used_hyp_cids: set[str] = set()
    used_unspecified: list[str] = []

    for s, e, surf in _find_non_overlapping_hits(text, managed_surfaces):
        cands = surface_index.get(surf, [])
        binding = bindings_by_span.get((s, e))

        # 多义词必须显式绑定消歧
        if len(cands) >= 2:
            if binding is None:
                violations.append({
                    "code": "UNDISAMBIGUATED_POLYSEMY",
                    "term": surf,
                    "span": [s, e],
                    "candidates": [
                        {"cid": c, "name_zh": by_cid[c]["name_zh"], "disambiguation": by_cid[c].get("disambiguation", "")}
                        for c in cands
                    ],
                })
                continue
            chosen_cid = str(binding.get("cid") or "")
            if chosen_cid not in cands:
                violations.append({"code": "BINDING_CID_MISMATCH", "term": surf, "span": [s, e], "cid": chosen_cid})
                continue
        else:
            chosen_cid = cands[0]
            if binding is not None and str(binding.get("cid") or chosen_cid) != chosen_cid:
                violations.append({
                    "code": "BINDING_CID_MISMATCH",
                    "term": surf,
                    "span": [s, e],
                    "cid": binding.get("cid"),
                })
                continue

        node = by_cid[chosen_cid]
        local_args = binding.get("args") if (binding and isinstance(binding.get("args"), dict)) else {}
        sent = _sentence_around(text, s, e)

        # 检出将可选建模假设 H 表述为“由…推出/导出…”的越界句式
        if node.get("cat") == "H" and deriv_verbs:
            before = text[max(0, s - 32):s]
            if "由" in before and any(v in before for v in deriv_verbs):
                violations.append({
                    "code": "ILLEGAL_HYPOTHESIS_DERIVATION",
                    "term": surf,
                    "cid": chosen_cid,
                    "name_zh": node["name_zh"],
                    "span": [s, e],
                })

        # 检出全部受管 G3/G5 词项的必填参数与介词槽位（统一拒绝 None 与空字符串）
        for p in node.get("params") or []:
            pname = str(p.get("name") or "")
            prep = str(p.get("prep") or "")
            provided = _has_nonempty_param(local_args, pname) or _has_nonempty_param(scope_params, pname)
            if not provided and prep and prep in preps_cfg:
                pat = preps_cfg[prep].get("pattern") or ""
                if pat and re.search(pat, sent):
                    provided = True
            if not provided:
                if prep:
                    violations.append({
                        "code": "MISSING_REQUIRED_PREPOSITION_SLOT",
                        "term": surf,
                        "cid": chosen_cid,
                        "param": pname,
                        "prep": prep,
                        "label": preps_cfg.get(prep, {}).get("label", prep),
                        "span": [s, e],
                    })
                else:
                    violations.append({
                        "code": "MISSING_REQUIRED_PARAM",
                        "term": surf,
                        "cid": chosen_cid,
                        "param": pname,
                        "span": [s, e],
                    })

        # 检出传递依赖的可选建模假设是否已在作用域声明
        inh_hyps = closure[chosen_cid]["inherited_hypotheses"]
        for hcid in inh_hyps:
            used_hyp_cids.add(hcid)
            if hcid not in scope_hyps:
                violations.append({
                    "code": "UNDECLARED_HYPOTHESIS",
                    "term": surf,
                    "cid": chosen_cid,
                    "hypothesis_cid": hcid,
                    "hypothesis_name": by_cid[hcid]["name_zh"],
                    "span": [s, e],
                })

        inh_unspec = closure[chosen_cid]["inherited_unspecified"]
        for u in inh_unspec:
            if u not in used_unspecified:
                used_unspecified.append(u)

        resolved_items.append({
            "surface": surf,
            "span": [s, e],
            "cid": chosen_cid,
            "name_zh": node["name_zh"],
            "layer": node["layer"],
            "cat": node["cat"],
            "inherited_hypotheses": inh_hyps,
            "inherited_hypotheses_names": [by_cid[h]["name_zh"] for h in inh_hyps],
            "inherited_unspecified": inh_unspec,
        })

    used_hyps_list = [
        {"cid": h, "name_zh": by_cid[h]["name_zh"]}
        for h in sorted(used_hyp_cids)
    ]
    used_unspecified.sort()
    table_md = _render_audit_table(doc_path.name, doc_sha256, resolved_items, used_hyps_list, used_unspecified)

    return {
        "ok": len(violations) == 0,
        "doc_path": str(doc_path),
        "doc_sha256": doc_sha256,
        "violation_count": len(violations),
        "violations": violations,
        "resolved": resolved_items,
        "used_hypotheses": used_hyps_list,
        "inherited_unspecified": used_unspecified,
        "audit_table_md": table_md,
    }

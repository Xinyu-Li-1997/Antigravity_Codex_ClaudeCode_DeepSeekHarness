# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""形式化公理与推导前提核验流程图静态 SVG 单源导出模块（Python 3.14 标准库）。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.axioms import meta_audit
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]
    import meta_audit  # type: ignore[no-redef]


def _xml_esc(text: str) -> str:
    return escape(str(text), {'"': "&quot;", "'": "&apos;"})


def render_panorama_svg() -> str:
    """从 meta_audit 版本、经典公理与状态规范确定性生成零外链静态核验流程图（SVG）。"""
    width = 1200
    height = 720
    lean_ver = meta_audit.PINNED_LEAN_VERSION
    axioms_label = ", ".join(meta_audit.ALLOWED_LEAN_AXIOMS)
    title = f"形式化公理与推导前提核验流程图（Lean {lean_ver} 标准库 Init）"
    subtitle = (
        f"不预置学科词表 · 仅许经典公理（{axioms_label}）"
        " · I1–I13 核验不变量 · ND(c) 非退化约束 · T0 语法预筛"
    )

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="{_xml_esc(title)}">',
        "<defs>",
        '<style type="text/css">',
        "text { font-family: 'Segoe UI', 'Microsoft YaHei', 'PingFang SC', sans-serif; }",
        ".bg { fill: #0b1120; }",
        ".card { fill: #111827; stroke: #263249; stroke-width: 1.5; rx: 8; }",
        ".card-in { fill: #111827; stroke: #3b82f6; stroke-width: 1.5; rx: 8; }",
        ".card-mid { fill: #111827; stroke: #38bdf8; stroke-width: 1.5; rx: 8; }",
        ".card-out { fill: #111827; stroke: #64748b; stroke-width: 1.5; rx: 8; }",
        ".card-anon { fill: #111827; stroke: #a855f7; stroke-width: 1.5; stroke-dasharray: 5 3; rx: 8; }",
        ".card-delta { fill: #111827; stroke: #10b981; stroke-width: 1.5; rx: 8; }",
        ".subcard { fill: #172033; stroke: #334155; stroke-width: 1; rx: 6; }",
        ".sub-red { fill: #172033; stroke: #ef4444; stroke-width: 1.3; rx: 6; }",
        ".sub-orange { fill: #172033; stroke: #f97316; stroke-width: 1.3; rx: 6; }",
        ".sub-green { fill: #172033; stroke: #10b981; stroke-width: 1.3; rx: 6; }",
        ".sub-cyan { fill: #172033; stroke: #38bdf8; stroke-width: 1.3; rx: 6; }",
        ".sub-amber { fill: #172033; stroke: #f59e0b; stroke-width: 1.3; rx: 6; }",
        ".hdr { fill: #f1f5f9; font-size: 18px; font-weight: 700; }",
        ".sec-blue { fill: #60a5fa; font-size: 11px; font-weight: 700; }",
        ".sec-cyan { fill: #38bdf8; font-size: 11px; font-weight: 700; }",
        ".sec-slate { fill: #e2e8f0; font-size: 11px; font-weight: 700; }",
        ".sec-purple { fill: #c084fc; font-size: 11px; font-weight: 700; }",
        ".sec-green { fill: #34d399; font-size: 11px; font-weight: 700; }",
        ".subhdr-cyan { fill: #38bdf8; font-size: 9.5px; font-weight: 700; }",
        ".subhdr-cyan-sm { fill: #38bdf8; font-size: 9.5px; font-weight: 700; }",
        ".body { fill: #cbd5e1; font-size: 8.6px; }",
        ".body-xs { fill: #cbd5e1; font-size: 8.5px; }",
        ".body-d { fill: #cbd5e1; font-size: 7.4px; }",
        ".muted { fill: #94a3b8; font-size: 10.5px; }",
        ".muted-sm { fill: #94a3b8; font-size: 8.6px; }",
        ".muted-xs { fill: #94a3b8; font-size: 8.5px; }",
        ".muted-d { fill: #94a3b8; font-size: 7.3px; }",
        ".ok { fill: #6ee7b7; font-size: 9.5px; font-weight: 600; }",
        ".ok-sm { fill: #6ee7b7; font-size: 9.5px; font-weight: 600; }",
        ".ok-xs { fill: #6ee7b7; font-size: 8.2px; font-weight: 600; }",
        ".alarm { fill: #fca5a5; font-size: 9.5px; font-weight: 600; }",
        ".alarm-xs { fill: #fca5a5; font-size: 8.8px; font-weight: 600; }",
        ".warn-orange { fill: #fdba74; font-size: 9.5px; font-weight: 600; }",
        ".warn { fill: #fcd34d; font-size: 9.5px; font-weight: 600; }",
        ".badge { fill: #d8b4fe; font-size: 9.4px; font-weight: 600; }",
        ".arr-lbl { fill: #7dd3fc; font-size: 10px; font-weight: 600; }",
        ".mono { fill: #94a3b8; font-size: 8.6px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }",
        "</style>",
        '<marker id="arr-cyan" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#38bdf8"/>',
        "</marker>",
        '<marker id="arr-green" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981"/>',
        "</marker>",
        '<marker id="arr-purple" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#a855f7"/>',
        "</marker>",
        '<marker id="arr-amber" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#f59e0b"/>',
        "</marker>",
        '<marker id="arr-red" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#ef4444"/>',
        "</marker>",
        "</defs>",
        f'<rect class="bg" x="0" y="0" width="{width}" height="{height}"/>',
        # 顶栏标题框
        '<rect class="card" x="24" y="14" width="1152" height="56"/>',
        f'<text class="hdr" x="40" y="38">{_xml_esc(title)}</text>',
        f'<text class="muted" x="40" y="58">{_xml_esc(subtitle)}</text>',
        # 上层左列：一、输入公理与草稿（I1, I13）
        '<rect class="card-in" x="24" y="84" width="256" height="366"/>',
        '<text class="sec-blue" x="38" y="105">一、输入公理与草稿（I1, I13）</text>',
        '<rect class="subcard" x="36" y="118" width="232" height="96"/>',
        '<text class="ok" x="44" y="137">1. 课题公理 ProjectAxioms.lean</text>',
        '<text class="body" x="44" y="158">仅允许 import Init（I1）</text>',
        '<text class="body" x="44" y="178">定义受限上下文结构体 Ctx</text>',
        '<text class="muted-sm" x="44" y="198">显式声明前提 Gamma 与命题 phi</text>',
        '<rect class="subcard" x="36" y="224" width="232" height="96"/>',
        '<text class="ok" x="44" y="243">2. 证明与模型草稿 Claim.lean</text>',
        '<text class="body" x="44" y="264">仅导入 Init 与 ProjectAxioms（I1）</text>',
        '<text class="body" x="44" y="284">提交证明、反证或非退化模型</text>',
        '<text class="muted-sm" x="44" y="304">可选提交补充前提 Claim.delta</text>',
        '<rect class="subcard" x="36" y="330" width="232" height="108"/>',
        '<text class="subhdr-cyan" x="44" y="348">锁定状态 lock_status（I13）</text>',
        '<text class="body-xs" x="44" y="368">UNPINNED_DRAFT：免配置草稿核验</text>',
        '<text class="ok-xs" x="44" y="387">LOCKED_VERIFIED：五文件摘要已核实</text>',
        '<text class="alarm-xs" x="44" y="406">LOCK_BROKEN：摘要或环境失配阻断</text>',
        '<text class="muted-xs" x="44" y="425">与课题基准文档完全解耦</text>',
        # 有向箭头：左 -> 中
        '<line x1="280" y1="267" x2="328" y2="267" stroke="#38bdf8" stroke-width="1.8" marker-end="url(#arr-cyan)"/>',
        '<text class="arr-lbl" x="305" y="258" text-anchor="middle">提交源码</text>',
        # 上层中列：二、沙盒重编与三道核验（I2–I6, I8–I9）
        '<rect class="card-mid" x="330" y="84" width="332" height="366"/>',
        '<text class="sec-cyan" x="344" y="105">二、沙盒重编与三道核验（I2–I6, I8–I9）</text>',
        '<rect class="subcard" x="342" y="116" width="308" height="90"/>',
        '<text class="subhdr-cyan" x="350" y="134">第一道：原生解析器与语法白名单（I8, I9）</text>',
        '<text class="body-xs" x="350" y="153">编译前调用 Lean 原生解析器扫描全语法树</text>',
        '<text class="body-xs" x="350" y="171">拦截 #eval、macro、syntax、elab、run_tac</text>',
        '<text class="muted-xs" x="350" y="189">禁属性修饰、项级 set_option 与额外公理</text>',
        '<line x1="496" y1="206" x2="496" y2="218" stroke="#38bdf8" stroke-width="1.6" marker-end="url(#arr-cyan)"/>',
        '<rect class="subcard" x="342" y="220" width="308" height="90"/>',
        '<text class="subhdr-cyan" x="350" y="238">第二道：隔离沙盒重编与公理闭包（I5）</text>',
        '<text class="body-xs" x="350" y="257">忽略本地旧 .olean 缓存，于独立临时目录重编</text>',
        '<text class="body-xs" x="350" y="275">trustLevel = 0 内核重放并校验经典公理闭包</text>',
        '<text class="muted-xs" x="350" y="293">拦截 Lean.ofReduceBool 等编译器信任公理</text>',
        '<line x1="496" y1="310" x2="496" y2="322" stroke="#38bdf8" stroke-width="1.6" marker-end="url(#arr-cyan)"/>',
        '<rect class="subcard" x="342" y="324" width="308" height="116"/>',
        '<text class="subhdr-cyan" x="350" y="341">第三道：Ctx 文法、ND(c) 与槽位复核（I2–I4, I6）</text>',
        '<text class="body-xs" x="350" y="359">单构造子非递归 Ctx，禁 Subtype、Sigma、类型类与证明项</text>',
        '<text class="body-xs" x="350" y="377">生成 ND(c)：载体至少二元、关系双向可满足</text>',
        '<text class="muted-xs" x="350" y="395">已锁定配置可按 exempt_nd_fields 豁免指定载体或关系</text>',
        '<text class="muted-xs" x="350" y="413">model_pos 为独立正模型槽位（不由 delta_t3 隐式替代）</text>',
        '<text class="muted-xs" x="350" y="430">自构造期望签名提交 addDeclCore 独立复核全部槽位</text>',
        # 有向箭头：中 -> 右
        '<line x1="662" y1="267" x2="712" y2="267" stroke="#38bdf8" stroke-width="1.8" marker-end="url(#arr-cyan)"/>',
        '<text class="arr-lbl" x="688" y="258" text-anchor="middle">优先裁定</text>',
        # 上层右列：三、命题诊断结论 claim_status（I7 矛盾阻断优先序 0 → 6）
        '<rect class="card-out" x="714" y="84" width="462" height="366"/>',
        '<text class="sec-slate" x="728" y="105">三、命题诊断结论 claim_status（I7 矛盾阻断优先序 0 → 6）</text>',
        '<rect class="sub-red" x="726" y="118" width="438" height="74"/>',
        '<text class="alarm" x="734" y="136">[优先级 0a, 0b] KERNEL_ALARM 与 LOCK_BROKEN（最高级阻断）</text>',
        '<text class="body-xs" x="734" y="156">0a KERNEL_ALARM：证明与反例并存、否证与正例并存、矛盾伴模型，或必要与严格见证并存</text>',
        '<text class="muted-xs" x="734" y="176">0b LOCK_BROKEN：语法、Ctx 文法、公理闭包、签名或五文件锁定摘要未通过</text>',
        '<rect class="sub-orange" x="726" y="200" width="438" height="70"/>',
        '<text class="warn-orange" x="734" y="218">[优先级 1] PREMISES_INCONSISTENT（拦截矛盾前提伪证）</text>',
        '<text class="body-xs" x="734" y="238">前提 Gamma 自身不可满足（inconsistent），或同时证出目标与其否定</text>',
        '<text class="muted-xs" x="734" y="257">在采信任何推导证明前先行阻断矛盾前提，防止由矛盾前提推出任意结论</text>',
        '<rect class="sub-green" x="726" y="278" width="438" height="76"/>',
        '<text class="ok" x="734" y="296">[优先级 2a, 2b] 有效证明与否证（绝对模型见证与相对相容结论）</text>',
        '<text class="ok-xs" x="734" y="316">2a PROVED · REFUTED：证出目标或否定，且具满足 ND(c) 与 Gamma 的模型</text>',
        '<text class="muted-d" x="734" y="336">2b PROVED_RELATIVE · REFUTED_RELATIVE：已锁且声明相对相容、缺 ND(c) 模型但有证明或否证</text>',
        '<rect class="sub-cyan" x="726" y="362" width="438" height="76"/>',
        '<text class="subhdr-cyan-sm" x="734" y="380">[优先级 3, 4, 6] 独立、单向排除与开放状态（四态判定）</text>',
        '<text class="body-xs" x="734" y="400">3 INDEPENDENT：同时具备非退化正反模型，说明前提不足以推导或否证</text>',
        '<text class="muted-d" x="734" y="420">4 NOT_ENTAILED（反例）· NOT_REFUTED（正例）· 6 OPEN（未决或无模型草稿；5 预留）</text>',
        # 层间双路向下有向过渡带
        '<line x1="152" y1="450" x2="152" y2="485" stroke="#a855f7" stroke-width="1.6" stroke-dasharray="5 3" marker-end="url(#arr-purple)"/>',
        '<text class="badge" x="166" y="473">双盲外审匿名化与回执定义复核</text>',
        '<line x1="945" y1="450" x2="945" y2="485" stroke="#10b981" stroke-width="1.8" marker-end="url(#arr-green)"/>',
        '<text class="ok-sm" x="931" y="473" text-anchor="end">非 0a, 0b, 1 状态下提交 Claim.delta 时进入补充前提分级</text>',
        # 下层左区：四、匿名化（I12）与定义人工复核
        '<rect class="card-anon" x="24" y="488" width="284" height="182"/>',
        '<text class="sec-purple" x="38" y="508">四、匿名化（I12）与定义人工复核</text>',
        '<rect class="subcard" x="36" y="518" width="260" height="68"/>',
        '<text class="badge" x="44" y="536">一对一标识符匿名化（anonymize, I12）</text>',
        '<text class="body-xs" x="44" y="555">重命名字段与非保留声明（跳过已有名称）</text>',
        '<text class="muted-xs" x="44" y="573">隔离重编校验匿名化前后定义体与定理类型一致</text>',
        '<rect class="subcard" x="36" y="596" width="260" height="64"/>',
        '<text class="subhdr-cyan-sm" x="44" y="614">audit-claim 回执回显定义供人工终审</text>',
        '<text class="body-xs" x="44" y="633">核对 Gamma、phi 与 delta 展开式</text>',
        '<text class="muted-xs" x="44" y="650">排查结论前置、冗余假设与无关联拼接</text>',
        # 下层右区：五、补充前提分类流向 delta_status（I10 -> I11）
        '<rect class="card-delta" x="324" y="488" width="852" height="182"/>',
        '<text class="sec-green" x="338" y="508">五、补充前提分类流向 delta_status（I10 语法预筛 → I11 见证分级）</text>',
        # T0 入口预检框
        '<rect class="subcard" x="338" y="518" width="186" height="144"/>',
        '<text class="subhdr-cyan-sm" x="346" y="535">T0 语法预检与条件推导（I10）</text>',
        '<text class="body-d" x="346" y="553">语法预检（&lt;=512 辅助定义）</text>',
        '<text class="body-d" x="346" y="570">最多展开 64 轮（&lt;=10,000 节点）</text>',
        '<text class="body-d" x="346" y="587">禁止与 False 定义等价</text>',
        '<text class="body-d" x="346" y="604">禁直接或间接引 Gamma 与目标</text>',
        '<text class="body-d" x="346" y="621">展开后表达式禁含非 Init、非 Ctx 常量</text>',
        '<text class="body-d" x="346" y="638">与 cond_proof 条件推导联合核验</text>',
        '<text class="muted-d" x="346" y="654">按模型见证分流至右侧四态</text>',
        # 零交叉正交总线分流至四张 delta_status 状态卡
        '<line x1="524" y1="590" x2="854" y2="590" stroke="#94a3b8" stroke-width="1.6"/>',
        '<circle cx="534" cy="590" r="2.5" fill="#94a3b8"/>',
        '<circle cx="854" cy="590" r="2.5" fill="#94a3b8"/>',
        '<path d="M 534 590 L 534 550 L 546 550" fill="none" stroke="#10b981" stroke-width="1.6" marker-end="url(#arr-green)"/>',
        '<path d="M 534 590 L 534 630 L 546 630" fill="none" stroke="#f59e0b" stroke-width="1.6" marker-end="url(#arr-amber)"/>',
        '<path d="M 854 590 L 854 550 L 864 550" fill="none" stroke="#38bdf8" stroke-width="1.6" marker-end="url(#arr-cyan)"/>',
        '<path d="M 854 590 L 854 630 L 864 630" fill="none" stroke="#ef4444" stroke-width="1.6" marker-end="url(#arr-red)"/>',
        # 四张 delta_status 状态卡
        '<rect class="sub-green" x="548" y="518" width="298" height="64"/>',
        '<text class="ok" x="556" y="536">STRICT_SUFFICIENT（严格充分补充前提）</text>',
        '<text class="body-d" x="556" y="555">通过 T0、cond_proof、逐项极小与联合相容见证</text>',
        '<text class="muted-d" x="556" y="572">且具严格性见证 delta_t3：在 Gamma 下严格强于 phi</text>',
        '<rect class="sub-cyan" x="866" y="518" width="300" height="64"/>',
        '<text class="subhdr-cyan-sm" x="874" y="536">EQUIVALENT_MOD_GAMMA（前提下充要等价）</text>',
        '<text class="body-d" x="874" y="555">通过 T0、cond_proof、逐项极小与联合相容见证</text>',
        '<text class="muted-d" x="874" y="572">且具必要性证明 delta_nec：在 Gamma 下与目标互推</text>',
        '<rect class="sub-amber" x="548" y="598" width="298" height="64"/>',
        '<text class="warn" x="556" y="616">UNWITNESSED（分级证据未齐备，须人工核查）</text>',
        '<text class="body-d" x="556" y="635">通过 T0 与 cond_proof，未齐备极小、相容及严格或必要见证</text>',
        '<text class="muted-d" x="556" y="652">分级所需见证组合未齐备，须人工核查展开式</text>',
        '<rect class="sub-red" x="866" y="598" width="300" height="64"/>',
        '<text class="alarm" x="874" y="616">REJECTED（补充前提被拒收）</text>',
        '<text class="body-d" x="874" y="635">T0 未通过（引 Gamma 或目标、外部常量，或与 False 定义等价）</text>',
        '<text class="muted-d" x="874" y="652">展开超 10,000 节点，或缺少有效条件推导 cond_proof</text>',
        # 底栏验证命令条
        '<rect class="subcard" x="24" y="682" width="1152" height="26"/>',
        '<text class="mono" x="600" y="699" text-anchor="middle">图件核对: python3.14 -B -X utf8 runtime/axioms/cae_axioms.py export-panorama --check  |  内核重放: python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean</text>',
        "</svg>",
    ]
    return "\n".join(lines) + "\n"


def export_or_check_panorama_svg(output_path: Path, *, check: bool = False) -> dict[str, Any]:
    """导出或校验静态结构 SVG 与当前单源定义是否完全一致。"""
    clean_out = core.strip_win_extended_drive(Path(output_path)).expanduser().absolute()
    if not core.is_safe_local_path(clean_out):
        return {"ok": False, "error": f"不安全的 SVG 输出路径: {output_path}"}
    rendered = render_panorama_svg()
    if check:
        fs_out = core.win_fs_path(clean_out)
        if not fs_out.exists() or not fs_out.is_file():
            return {"ok": False, "mode": "check", "output": str(clean_out), "reason": "missing_file"}
        try:
            actual = core.read_bounded_bytes(clean_out, 8 * 1024 * 1024).decode("utf-8-sig")
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            return {"ok": False, "mode": "check", "output": str(clean_out), "reason": f"read_failed: {exc}"}
        matched = actual.replace("\r\n", "\n").replace("\r", "\n") == rendered.replace("\r\n", "\n").replace("\r", "\n")
        return {
            "ok": matched,
            "mode": "check",
            "output": str(clean_out),
            "reason": "" if matched else "content_drift",
            "bytes": len(rendered.encode("utf-8")),
        }

    core.atomic_write_text(clean_out, rendered, reject_hardlink=True)
    return {
        "ok": True,
        "mode": "export",
        "output": str(clean_out),
        "bytes": len(rendered.encode("utf-8")),
    }

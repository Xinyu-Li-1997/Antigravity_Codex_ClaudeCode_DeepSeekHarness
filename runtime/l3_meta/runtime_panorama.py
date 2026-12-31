# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""多客户端研发配置、三层加载与触发方式及防失真核验全景图静态 SVG 单源导出模块（Python 3.14 标准库）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

sys.dont_write_bytecode = True

if __package__ in (None, ""):
    _REPO_ROOT = str(Path(__file__).resolve().parent.parent.parent)
    if _REPO_ROOT not in sys.path:
        sys.path.insert(0, _REPO_ROOT)

from runtime.l0_core import core
from runtime.l2_interop import slice_budget

PINNED_LEAN_VERSION = "4.36.0"
PYTHON_BASELINE = "3.14+"
ALL_CLIENTS: tuple[str, ...] = ("antigravity", "codex", "claude", "dsh", "opencode")
ACTIVE_SKILLS: tuple[str, ...] = ("cae-interop", "cae-history", "cae-axioms", "cae-numerical", "cae-writing")
RUNTIME_ONLY_SKILLS: tuple[str, ...] = ("cae-interop", "cae-history")
RUNTIME_LAYERS: tuple[str, ...] = (
    "l0_core",
    "l1_continuity",
    "history",
    "l2_interop",
    "axioms",
    "l3_meta",
)
GLOBAL_RULES_MAX_UTF8_BYTES = 2560
ROOT_AGENTS_MAX_UTF8_BYTES = 3584
ANCHOR_MAX_UTF8_BYTES = 2048
ALERT_DEDUP_KEYS = 128
SQLITE_SNAPSHOT_MAX_MIB = 512
RENDER_COMBINATION_COUNT = 20
CHARTER_NORM_COUNT = 8


def _xml_esc(text: str) -> str:
    return escape(str(text), {'"': "&quot;", "'": "&apos;"})


def _resolve_repo_root(repo: Path | None = None) -> Path:
    if repo is not None:
        return core.strip_win_extended_drive(Path(repo)).expanduser().absolute()
    return Path(__file__).resolve().parent.parent.parent


def build_runtime_panorama_payload(repo: Path | None = None) -> dict[str, Any]:
    """基于稳定模块层级拓扑与跨层接口常量构造确定性元数据载荷（不含易变文件行数或单文件哈希）。"""
    repo_root = _resolve_repo_root(repo)
    version = core.read_repo_version(repo_root)
    return {
        "schema": "cae_runtime_panorama_svg_v2",
        "version": version,
        "python_baseline": PYTHON_BASELINE,
        "lean_version": PINNED_LEAN_VERSION,
        "layers": list(RUNTIME_LAYERS),
        "clients": list(ALL_CLIENTS),
        "active_skills": list(ACTIVE_SKILLS),
        "runtime_only_skills": list(RUNTIME_ONLY_SKILLS),
        "render_combinations": RENDER_COMBINATION_COUNT,
        "global_rules_max_utf8_bytes": GLOBAL_RULES_MAX_UTF8_BYTES,
        "root_agents_max_utf8_bytes": ROOT_AGENTS_MAX_UTF8_BYTES,
        "anchor_max_utf8_bytes": ANCHOR_MAX_UTF8_BYTES,
        "alert_dedup_keys": ALERT_DEDUP_KEYS,
        "sqlite_snapshot_max_mib": SQLITE_SNAPSHOT_MAX_MIB,
        "slice_token_budget_ratio": slice_budget.DEFAULT_TOKEN_BUDGET_RATIO,
        "slice_max_raw_utf8_bytes": slice_budget.DEFAULT_MAX_RAW_UTF8_BYTES,
        "slice_audit_max_raw_utf8_bytes": slice_budget.AUDIT_MAX_RAW_UTF8_BYTES,
        "max_fanout": slice_budget.DEFAULT_MAX_FANOUT,
        "max_receipt_bytes": slice_budget.DEFAULT_MAX_RECEIPT_BYTES,
        "peer_exit_codes": sorted(core.PEER_EXIT_CODES),
        "charter_norm_count": CHARTER_NORM_COUNT,
    }


def render_runtime_panorama_svg(repo: Path | None = None) -> str:
    """从稳定模块层级拓扑与跨层常量确定性生成零外链纯静态架构全景图（SVG）。"""
    meta = build_runtime_panorama_payload(repo)
    ver = meta["version"]
    width = 1200
    height = 740
    title = f"多客户端研发配置、三层加载与触发方式及防失真核验全景图（V{ver}）"
    subtitle = (
        f"Python {PYTHON_BASELINE} 纯标准库运行 · 形式化核验配套 Lean {PINNED_LEAN_VERSION} Init"
        f" · 常驻规则 <= {GLOBAL_RULES_MAX_UTF8_BYTES} B · 替换现役受管文件前自动备份"
    )
    ratio_pct = int(round(float(meta["slice_token_budget_ratio"]) * 100))
    raw_kib = int(meta["slice_max_raw_utf8_bytes"]) // 1024
    aud_kib = int(meta["slice_audit_max_raw_utf8_bytes"]) // 1024
    max_fanout = int(meta["max_fanout"])
    max_rcpt = int(meta["max_receipt_bytes"])
    anchor_cap = int(meta["anchor_max_utf8_bytes"])
    dedup_keys = int(meta["alert_dedup_keys"])
    sqlite_mib = int(meta["sqlite_snapshot_max_mib"])
    skill_cnt = len(ACTIVE_SKILLS)
    rt_skill_cnt = len(RUNTIME_ONLY_SKILLS)
    layer_cnt = len(RUNTIME_LAYERS)
    layer_names = "、".join(RUNTIME_LAYERS)

    client_cards: tuple[tuple[int, str, tuple[str, ...]], ...] = (
        (
            330,
            "Antigravity",
            (
                "独立插件目录部署",
                f"{skill_cnt} 或 {rt_skill_cnt} 项受管技能",
                "4 张隔离只读角色",
                "3 事件非阻塞钩子",
                "安装升级零写宿主配置",
            ),
        ),
        (
            498,
            "Codex",
            (
                "受管区段非破坏合并",
                f"{skill_cnt} 或 {rt_skill_cnt} 项受管技能",
                "4 张只读沙箱角色",
                "4 事件含提问工具钩子",
                "继承父会话选定模型",
            ),
        ),
        (
            666,
            "Claude Code",
            (
                "跨平台转义兼容部署",
                f"{skill_cnt} 或 {rt_skill_cnt} 项受管技能",
                "4 张禁写禁网角色",
                "4 事件含提问工具钩子",
                "保留个人与环境配置",
            ),
        ),
        (
            834,
            "DeepSeek Harness",
            (
                "原生沙箱与原生压缩",
                f"{skill_cnt} 或 {rt_skill_cnt} 项受管技能",
                "使用内置只读子代理",
                "无外部钩子或角色卡",
                "无头禁用派生类插件",
            ),
        ),
        (
            1002,
            "OpenCode",
            (
                "声明式权限与归属表",
                f"{skill_cnt} 或 {rt_skill_cnt} 项受管技能",
                "4 张只读卡禁 grep",
                "无外部钩子，使用内置自动压缩",
                "保留用户自定义供应商",
            ),
        ),
    )

    tier_cards: tuple[tuple[int, int, str, str, str, str, tuple[str, ...]], ...] = (
        (
            40,
            332,
            "card-tier-item",
            "subhdr-amber",
            "1. 常驻自动生效层（安装后即生效 · 无需 .cae/）",
            "受管全局规则与三端非阻塞生命周期钩子",
            (
                f"6 条全局规则（<={GLOBAL_RULES_MAX_UTF8_BYTES} B）界定主会话统筹职责",
                "L1 非阻塞记录脱敏原话与提问工具多题答复",
                f"压缩或续接后自动恢复原话与 {dedup_keys} 键去重告警",
                "Stop 事件按历史启用状态异步采集当前会话",
            ),
        ),
        (
            434,
            332,
            "card-tier-item",
            "subhdr-amber",
            "2. 可选跨会话书签层（不改写既有文档）",
            "单向只读加载 · 仅在用户显式确认时整篇修订",
            (
                f".cae/project_anchors.md（恢复切片 <={anchor_cap} B）",
                "保留原问题定义、唯一有效批次与已否决方案",
                "既有仓库仅存纯相对链接（可入 .git/info/exclude）",
                "未建立时静默跳过，绝不自动创建 .cae/ 目录",
            ),
        ),
        (
            828,
            332,
            "card-tier-item",
            "subhdr-amber",
            "3. 专项技能与只读角色按需加载层",
            f"完整模式 {skill_cnt} 项或精简模式 {rt_skill_cnt} 项 · 隔离只读角色",
            (
                "核心改动委派 readonly-clean 无先验反例审查",
                "点名他端加载 cae-interop，历史检索用 cae-history",
                "完整模式按需用 cae-axioms、cae-numerical、cae-writing",
                "不注册常驻钩子，日常零额外钩子开销",
            ),
        ),
    )

    stage_cards: tuple[tuple[int, int, str, str, str, tuple[str, ...]], ...] = (
        (
            40,
            248,
            "card-stage",
            "subhdr-cyan",
            "1. 本端多代理分工与分片预检",
            (
                "五端原生 /plan 与子代理择一分工",
                "先构造最小失败反例再做限域修改",
                f"slice_budget 限 <={ratio_pct}% 有效净窗口",
                f"字节限 {raw_kib} KiB，--audit 限 {aud_kib} KiB（超限 rc=4）",
                f"并发 <={max_fanout} 项，回执 <={max_rcpt} B",
            ),
        ),
        (
            330,
            248,
            "card-stage",
            "subhdr-cyan",
            "2. 跨端受控调度与行号核验",
            (
                "--card 选型：三种无头预设禁派生与前台交互预设",
                "只读通过遇压缩降为 needs_evidence（rc=5）",
                "r6_verify 核验原文件行号与中立提示词",
                "越界 rc=3：已有改动或并发变更保留现场",
                "隔离候选目录经索引与身份复核按基线回滚",
                "区分源码已改、单测与实机算例三态",
            ),
        ),
        (
            620,
            248,
            "card-sci",
            "subhdr-purple",
            "3. 公理机器、两级计算与写作",
            (
                "ProjectAxioms 与 Claim 双文件隔离",
                f"Lean {PINNED_LEAN_VERSION} Init trustLevel=0 重放",
                "ND(c) 非退化与 T1 子句不可删减见证",
                "未缩放原问题两级终验与失败步回退",
                "锁定 active_batch_id 审写分离成稿",
            ),
        ),
        (
            910,
            248,
            "card-stage",
            "subhdr-cyan",
            "4. 历史游标查询与配置元更新",
            (
                "cae_history 三项状态、sync 与 since 查询",
                "一级：日常拉取或离线包预演同步",
                "二级：--full-scan 六板块只读诊断",
                "区分 fleet_profile.local.json 覆盖与校准",
                "双侧 --audit-upgrade 逐端核查",
            ),
        ),
    )

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="{_xml_esc(title)}">',
        "<defs>",
        '<style type="text/css">',
        "text { font-family: 'Segoe UI', 'Microsoft YaHei', 'PingFang SC', sans-serif; }",
        ".bg { fill: #0b1120; }",
        ".card { fill: #111827; stroke: #263249; stroke-width: 1.5; rx: 8; }",
        ".card-dist { fill: #111827; stroke: #10b981; stroke-width: 1.5; rx: 8; }",
        ".card-tier { fill: #111827; stroke: #f59e0b; stroke-width: 1.5; rx: 8; }",
        ".card-flow { fill: #111827; stroke: #38bdf8; stroke-width: 1.5; rx: 8; }",
        ".card-l0 { fill: #111827; stroke: #64748b; stroke-width: 1.5; rx: 8; }",
        ".card-src { fill: #172033; stroke: #3b82f6; stroke-width: 1.4; rx: 6; }",
        ".card-cl { fill: #172033; stroke: #10b981; stroke-width: 1.2; rx: 6; }",
        ".card-tier-item { fill: #172033; stroke: #f59e0b; stroke-width: 1.3; rx: 6; }",
        ".card-stage { fill: #172033; stroke: #38bdf8; stroke-width: 1.2; rx: 6; }",
        ".card-sci { fill: #172033; stroke: #a855f7; stroke-width: 1.5; stroke-dasharray: 5 3; rx: 6; }",
        ".pill { fill: #172033; stroke: #334155; stroke-width: 1; rx: 6; }",
        ".hdr { fill: #f1f5f9; font-size: 16.5px; font-weight: 700; }",
        ".sec-green { fill: #34d399; font-size: 12.5px; font-weight: 700; }",
        ".sec-amber { fill: #fbbf24; font-size: 12.5px; font-weight: 700; }",
        ".sec-cyan { fill: #38bdf8; font-size: 12.5px; font-weight: 700; }",
        ".sec-slate { fill: #e2e8f0; font-size: 12.5px; font-weight: 700; }",
        ".subhdr-blue { fill: #60a5fa; font-size: 11.5px; font-weight: 700; }",
        ".subhdr-green { fill: #34d399; font-size: 10.8px; font-weight: 700; }",
        ".subhdr-amber { fill: #fcd34d; font-size: 10.6px; font-weight: 700; }",
        ".subhdr-cyan { fill: #38bdf8; font-size: 10.3px; font-weight: 700; }",
        ".subhdr-purple { fill: #c084fc; font-size: 10.3px; font-weight: 700; }",
        ".body-l0 { fill: #cbd5e1; font-size: 10.5px; }",
        ".body-tier { fill: #cbd5e1; font-size: 9.5px; }",
        ".body-src { fill: #cbd5e1; font-size: 9.8px; }",
        ".body-cl { fill: #cbd5e1; font-size: 9.3px; }",
        ".body-st { fill: #cbd5e1; font-size: 9.0px; }",
        ".muted { fill: #94a3b8; font-size: 10.8px; }",
        ".muted-l0 { fill: #94a3b8; font-size: 10.5px; }",
        ".tier-sub { fill: #fde68a; font-size: 9.2px; font-weight: 600; }",
        ".ok { fill: #6ee7b7; font-size: 10px; font-weight: 600; }",
        ".arr-amber { fill: #fde68a; font-size: 9px; font-weight: 600; }",
        ".arr-lbl { fill: #7dd3fc; font-size: 9px; font-weight: 600; }",
        ".mono { fill: #94a3b8; font-size: 10.5px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }",
        "</style>",
        '<marker id="arr-green" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981"/>',
        "</marker>",
        '<marker id="arr-amber-mk" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#f59e0b"/>',
        "</marker>",
        '<marker id="arr-cyan" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#38bdf8"/>',
        "</marker>",
        "</defs>",
        f'<rect class="bg" x="0" y="0" width="{width}" height="{height}"/>',
        # 顶栏（y=10..56）
        '<rect class="card" x="24" y="10" width="1152" height="46"/>',
        f'<text class="hdr" x="38" y="30">{_xml_esc(title)}</text>',
        f'<text class="muted" x="38" y="47">{_xml_esc(subtitle)}</text>',
        # 一、五端两档对称配置分发（y=64..228）
        '<rect class="card-dist" x="24" y="64" width="1152" height="164"/>',
        '<text class="sec-green" x="38" y="80">一、五端两档对称配置分发（统一安装器适配 Windows、WSL 2 与 Linux，完整与精简两档按需部署，零独立 commands/*.md 命令文件）</text>',
        # 左侧统一配置源与两档安装器卡（x=38, w=226, y=102..220）
        '<rect class="card-src" x="38" y="102" width="226" height="118"/>',
        '<text class="subhdr-blue" x="47" y="118">统一配置源与两档安装器</text>',
        '<line x1="47" y1="124" x2="255" y2="124" stroke="#263249" stroke-width="1"/>',
        f'<text class="body-src" x="47" y="140">{_xml_esc(f"{RENDER_COMBINATION_COUNT} 组合按平台条件渲染")}</text>',
        f'<text class="body-src" x="47" y="157">{_xml_esc(f"完整模式部署 {skill_cnt} 项技能")}</text>',
        f'<text class="body-src" x="47" y="174">{_xml_esc(f"精简模式 {rt_skill_cnt} 项技能（无需 Lean）")}</text>',
        '<text class="body-src" x="47" y="191">按路径与哈希清理旧版文件</text>',
        '<text class="body-src" x="47" y="208">宿主私密配置与笔记零覆盖</text>',
        # 左侧源框至右侧五端卡片对称分叉总线
        '<path d="M 264 161 L 320 161 L 320 90 L 1082 90" fill="none" stroke="#10b981" stroke-width="1.6"/>',
        '<text class="ok" x="292" y="153" text-anchor="middle">对称分发</text>',
    ]

    for cx, cname, citems in client_cards:
        center_x = cx + 80
        lines.append(
            f'<line x1="{center_x}" y1="90" x2="{center_x}" y2="100" stroke="#10b981" stroke-width="1.6" marker-end="url(#arr-green)"/>'
        )
        lines.append(f'<rect class="card-cl" x="{cx}" y="102" width="160" height="118"/>')
        lines.append(f'<text class="subhdr-green" x="{cx + 8}" y="118">{_xml_esc(cname)}</text>')
        lines.append(f'<line x1="{cx + 8}" y1="124" x2="{cx + 152}" y2="124" stroke="#263249" stroke-width="1"/>')
        for idx, item in enumerate(citems):
            lines.append(f'<text class="body-cl" x="{cx + 8}" y="{140 + idx * 17}">{_xml_esc(item)}</text>')

    # 二、三层加载与触发方式（y=236..410）
    lines.extend([
        '<rect class="card-tier" x="24" y="236" width="1152" height="174"/>',
        '<text class="sec-amber" x="38" y="254">二、三层加载与触发方式（全局规则与会话钩子默认常驻生效，课题书签与专项技能按需启用，不向业务仓库复制脚本或改写既有文件）</text>',
    ])

    for tx, tw, box_cls, hdr_cls, ttitle, tsub, titems in tier_cards:
        lines.append(f'<rect class="{box_cls}" x="{tx}" y="266" width="{tw}" height="134"/>')
        lines.append(f'<text class="{hdr_cls}" x="{tx + 9}" y="284">{_xml_esc(ttitle)}</text>')
        lines.append(f'<text class="tier-sub" x="{tx + 9}" y="300">{_xml_esc(tsub)}</text>')
        lines.append(f'<line x1="{tx + 9}" y1="307" x2="{tx + tw - 9}" y2="307" stroke="#263249" stroke-width="1"/>')
        for idx, titem in enumerate(titems):
            lines.append(f'<text class="body-tier" x="{tx + 9}" y="{325 + idx * 20}">{_xml_esc(titem)}</text>')

    for x1, x2, lbl in ((374, 432, "按需启用书签"), (768, 826, "按场景或点名")):
        mid_x = (x1 + x2) // 2
        lines.append(
            f'<line x1="{x1}" y1="333" x2="{x2}" y2="333" stroke="#f59e0b" stroke-width="1.8" marker-end="url(#arr-amber-mk)"/>'
        )
        lines.append(f'<text class="arr-amber" x="{mid_x}" y="324" text-anchor="middle">{_xml_esc(lbl)}</text>')

    # 三、多代理协作、形式计算核验及两级升级与参数校准流程（y=418..596）
    lines.extend([
        '<rect class="card-flow" x="24" y="418" width="1152" height="178"/>',
        '<text class="sec-cyan" x="38" y="436">三、多代理协作、形式计算核验及两级升级与参数校准流程（本端分片、跨端调度、公理与原问题终验、历史检索与版本核查）</text>',
    ])

    for sx, sw, box_cls, hdr_cls, stitle, sitems in stage_cards:
        lines.append(f'<rect class="{box_cls}" x="{sx}" y="446" width="{sw}" height="140"/>')
        lines.append(f'<text class="{hdr_cls}" x="{sx + 8}" y="463">{_xml_esc(stitle)}</text>')
        lines.append(f'<line x1="{sx + 8}" y1="470" x2="{sx + sw - 8}" y2="470" stroke="#263249" stroke-width="1"/>')
        base_y, step_y = (486, 17) if len(sitems) > 5 else (488, 20)
        for idx, sitem in enumerate(sitems):
            lines.append(f'<text class="body-st" x="{sx + 8}" y="{base_y + idx * step_y}">{_xml_esc(sitem)}</text>')

    for x1, x2, lbl in ((290, 328, "预检通过"), (580, 618, "行号核实"), (870, 908, "归档核查")):
        mid_x = (x1 + x2) // 2
        lines.append(
            f'<line x1="{x1}" y1="516" x2="{x2}" y2="516" stroke="#38bdf8" stroke-width="1.8" marker-end="url(#arr-cyan)"/>'
        )
        lines.append(f'<text class="arr-lbl" x="{mid_x}" y="507" text-anchor="middle">{_xml_esc(lbl)}</text>')

    # 四、L0 纯标准库共用模块与六包单向无环依赖（y=604..692）
    lines.extend([
        '<rect class="card-l0" x="24" y="604" width="1152" height="88"/>',
        f'<text class="sec-slate" x="38" y="624">{_xml_esc(f"四、L0 纯标准库共用模块与六包单向无环依赖（仅依赖 Python {PYTHON_BASELINE} 标准库，运行期与形式核验模块禁止交叉导入）")}</text>',
        f'<text class="body-l0" x="38" y="647">{_xml_esc(f"L0 安全基线：扩展长路径、模拟盘符、重解析点与单硬链接（st_nlink == 1）核验 · 同目录临时文件原子替换 · 加锁后身份二次复核 · {sqlite_mib} MiB SQLite 只读快照")}</text>',
        f'<text class="muted-l0" x="38" y="669">{_xml_esc(f"架构总纲：{layer_cnt} 个平铺子包（{layer_names}）AST 单向无环导入 · --verify-charter 顺序执行 {CHARTER_NORM_COUNT} 项总纲核验")}</text>',
        # 底栏验证命令条（y=702..730）
        '<rect class="pill" x="24" y="702" width="1152" height="28"/>',
        '<text class="mono" x="600" y="720" text-anchor="middle">图件核对: python3.14 -B -X utf8 install.py --export-panorama --check   |   总纲核验: python3.14 -B -X utf8 install.py --verify-charter</text>',
        "</svg>",
    ])
    return "\n".join(lines) + "\n"


def export_or_check_panorama_svg(
    output_path: Path,
    *,
    repo: Path | None = None,
    check: bool = False,
) -> dict[str, Any]:
    """导出运行期静态架构流程 SVG，或在 8 MiB 上限内校验磁盘文件剥离可选 UTF-8 BOM 并将 CRLF 归一化为 LF 后与当前单源定义逐字符一致（单独 CR 仍按差异报告）。"""
    clean_out = core.strip_win_extended_drive(Path(output_path)).expanduser().absolute()
    if not core.is_safe_local_path(clean_out):
        return {"ok": False, "error": f"不安全的 SVG 输出路径: {output_path}"}
    rendered = render_runtime_panorama_svg(repo)
    if check:
        fs_out = core.win_fs_path(clean_out)
        if not fs_out.exists() or not fs_out.is_file():
            return {"ok": False, "mode": "check", "output": str(clean_out), "reason": "missing_file"}
        try:
            actual = core.read_bounded_bytes(clean_out, 8 * 1024 * 1024).decode("utf-8-sig")
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            return {"ok": False, "mode": "check", "output": str(clean_out), "reason": f"read_failed: {exc}"}
        matched = actual.replace("\r\n", "\n") == rendered.replace("\r\n", "\n")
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导出或校验运行期架构全景静态 SVG。")
    parser.add_argument("--repo", default=None, help="配置仓库根目录（默认自动定位）")
    parser.add_argument("--output", default=None, help="SVG 输出或校验路径（默认 docs/assets/runtime-architecture-panorama.svg）")
    parser.add_argument("--check", action="store_true", help="仅在 8 MiB 上限内校验磁盘 SVG 剥离可选 UTF-8 BOM 并将 CRLF 归一化为 LF 后与单源定义逐字符一致（单独 CR 仍按差异报告），不写入文件")
    args = parser.parse_args(argv)
    repo_root = _resolve_repo_root(Path(args.repo) if args.repo else None)
    out_path = Path(args.output) if args.output else (repo_root / "docs" / "assets" / "runtime-architecture-panorama.svg")
    res = export_or_check_panorama_svg(out_path, repo=repo_root, check=bool(args.check))
    sys.stdout.write(json.dumps(res, ensure_ascii=False) + "\n")
    return 0 if res.get("ok") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())

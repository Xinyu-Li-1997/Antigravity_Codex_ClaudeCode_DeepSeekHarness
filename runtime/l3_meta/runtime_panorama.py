# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""多客户端研发配置、形式化前提核验与构造性计算验证流程静态 SVG 单源导出模块（Python 3.14 标准库）。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

sys.dont_write_bytecode = True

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
        "slice_token_budget_ratio": slice_budget.DEFAULT_TOKEN_BUDGET_RATIO,
        "slice_max_raw_utf8_bytes": slice_budget.DEFAULT_MAX_RAW_UTF8_BYTES,
        "slice_audit_max_raw_utf8_bytes": slice_budget.AUDIT_MAX_RAW_UTF8_BYTES,
        "peer_exit_codes": sorted(core.PEER_EXIT_CODES),
        "charter_norm_count": CHARTER_NORM_COUNT,
    }


def render_runtime_panorama_svg(repo: Path | None = None) -> str:
    """从稳定模块层级拓扑与跨层常量确定性生成零外链纯静态架构流程图（SVG）。"""
    meta = build_runtime_panorama_payload(repo)
    ver = meta["version"]
    width = 1200
    height = 740
    title = f"多客户端研发配置、形式化前提核验与构造性计算验证流程（V{ver}）"
    subtitle = (
        f"Python {PYTHON_BASELINE} 纯标准库运行 · 形式化核验配套 Lean {PINNED_LEAN_VERSION} Init"
        f" · 常驻规则不超过 {GLOBAL_RULES_MAX_UTF8_BYTES} 字节 · 升级卸载完整保留用户配置"
    )
    ratio_pct = int(round(float(meta["slice_token_budget_ratio"]) * 100))
    raw_kib = int(meta["slice_max_raw_utf8_bytes"]) // 1024
    aud_kib = int(meta["slice_audit_max_raw_utf8_bytes"]) // 1024
    skill_cnt = len(ACTIVE_SKILLS)
    rt_skill_cnt = len(RUNTIME_ONLY_SKILLS)

    client_cards: tuple[tuple[int, str, tuple[str, ...]], ...] = (
        (
            350,
            "Antigravity",
            (
                "独立插件目录部署",
                f"受管规则与 {skill_cnt} 项技能",
                "4 张隔离只读子代理",
                "3 事件非阻塞恢复钩子",
                "宿主全局配置零改动",
            ),
        ),
        (
            514,
            "Codex",
            (
                "受管区段非破坏合并",
                f"受管规则与 {skill_cnt} 项技能",
                "4 张只读沙箱子代理",
                "3 事件非阻塞恢复钩子",
                "继承父模型不固定型号",
            ),
        ),
        (
            678,
            "Claude Code",
            (
                "跨平台命令转义兼容",
                f"受管规则与 {skill_cnt} 项技能",
                "4 张禁写禁网只读角色",
                "3 事件非阻塞恢复钩子",
                "保留供应商与个人钩子",
            ),
        ),
        (
            842,
            "DeepSeek Harness",
            (
                "依托原生压缩与代理",
                f"受管规则与 {skill_cnt} 项技能",
                "使用内置只读子代理",
                "无需外部钩子或卡片",
                "原生文件沙箱隔离执行",
            ),
        ),
        (
            1006,
            "OpenCode",
            (
                "声明式权限与归属表",
                f"受管规则与 {skill_cnt} 项技能",
                "4 张权限隔离只读角色",
                "自动压缩与单层子代理",
                "卸载仅回退受管新增项",
            ),
        ),
    )

    stage_cards: tuple[tuple[int, int, str, str, str, str, tuple[str, ...]], ...] = (
        (
            40,
            240,
            "card-stage",
            "subhdr-cyan",
            "1. 问题定义与课题基准",
            "原生 /plan 与课题基准文件",
            (
                *core.REQUIRED_ANCHOR_HEADINGS,
                "未定参数保持开放，分离实现与原命题",
            ),
        ),
        (
            332,
            240,
            "card-stage",
            "subhdr-cyan",
            "2. 分片开发与无先验审查",
            "cae-interop 与 readonly-clean",
            (
                "先构造最小失败反例再改源码",
                f"窗口<={ratio_pct}%，限 {raw_kib} 或 {aud_kib} KiB",
                "跨端调用实时核对本机可用模型",
                "越界写入自动回滚并清未跟踪项",
                "逐处核对源码原文件行号后采纳",
            ),
        ),
        (
            624,
            240,
            "card-sci",
            "subhdr-purple",
            "3. 形式溯源、计算验证与写作",
            "cae-axioms · numerical · writing",
            (
                f"Lean {PINNED_LEAN_VERSION} 沙盒重编与内核重放",
                "原坐标独立终验与证据独立性定界",
                "全周期资源计量与按需附加结构检验",
                "写作：唯一批次核定与按证据签发",
                "形式核验仅依赖安全底座、零互导",
            ),
        ),
        (
            916,
            244,
            "card-stage",
            "subhdr-cyan",
            "4. 会话归档检索与压缩恢复",
            "非阻塞钩子与 cae-history",
            (
                "三端钩子或手动触发异步脱敏归档",
                "采集、索引与可选云盘独立状态",
                "按时间窗与课题目录倒序游标查询",
                "上下文压缩自动恢复原话与回执",
                "排除目录零正文留存、无外部写锁",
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
        ".card-flow { fill: #111827; stroke: #38bdf8; stroke-width: 1.5; rx: 8; }",
        ".card-l0 { fill: #111827; stroke: #64748b; stroke-width: 1.5; rx: 8; }",
        ".card-src { fill: #172033; stroke: #3b82f6; stroke-width: 1.4; rx: 6; }",
        ".card-cl { fill: #172033; stroke: #10b981; stroke-width: 1.2; rx: 6; }",
        ".card-stage { fill: #172033; stroke: #38bdf8; stroke-width: 1.2; rx: 6; }",
        ".card-sci { fill: #172033; stroke: #a855f7; stroke-width: 1.5; stroke-dasharray: 5 3; rx: 6; }",
        ".pill { fill: #172033; stroke: #334155; stroke-width: 1; rx: 6; }",
        ".hdr { fill: #f1f5f9; font-size: 18px; font-weight: 700; }",
        ".sec-green { fill: #34d399; font-size: 13px; font-weight: 700; }",
        ".sec-cyan { fill: #38bdf8; font-size: 13px; font-weight: 700; }",
        ".sec-slate { fill: #e2e8f0; font-size: 13px; font-weight: 700; }",
        ".subhdr-blue { fill: #60a5fa; font-size: 12px; font-weight: 700; }",
        ".subhdr-green { fill: #34d399; font-size: 11px; font-weight: 700; }",
        ".subhdr-cyan { fill: #38bdf8; font-size: 11px; font-weight: 700; }",
        ".subhdr-purple { fill: #c084fc; font-size: 11px; font-weight: 700; }",
        ".body { fill: #cbd5e1; font-size: 11px; }",
        ".body-src { fill: #cbd5e1; font-size: 10.5px; }",
        ".body-sm { fill: #cbd5e1; font-size: 10px; }",
        ".muted { fill: #94a3b8; font-size: 11px; }",
        ".muted-sm { fill: #94a3b8; font-size: 10.5px; }",
        ".ok { fill: #6ee7b7; font-size: 10.5px; font-weight: 600; }",
        ".ok-sm { fill: #6ee7b7; font-size: 8.6px; font-weight: 600; }",
        ".badge-sm { fill: #d8b4fe; font-size: 8.6px; font-weight: 600; }",
        ".arr-lbl { fill: #7dd3fc; font-size: 10px; font-weight: 600; }",
        ".mono { fill: #94a3b8; font-size: 10.5px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }",
        "</style>",
        '<marker id="arr-green" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981"/>',
        "</marker>",
        '<marker id="arr-cyan" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#38bdf8"/>',
        "</marker>",
        '<marker id="arr-slate" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#94a3b8"/>',
        "</marker>",
        '<marker id="arr-purple" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#a855f7"/>',
        "</marker>",
        "</defs>",
        f'<rect class="bg" x="0" y="0" width="{width}" height="{height}"/>',
        # 顶栏标题框
        '<rect class="card" x="24" y="14" width="1152" height="56"/>',
        f'<text class="hdr" x="40" y="38">{_xml_esc(title)}</text>',
        f'<text class="muted" x="40" y="58">{_xml_esc(subtitle)}</text>',
        # 第一分区：五客户端对称配置分发
        '<rect class="card-dist" x="24" y="82" width="1152" height="194"/>',
        '<text class="sec-green" x="40" y="100">一、五客户端对称配置分发（统一配置安装器适配 Windows、Linux 与 Linux 子系统（WSL），零自定义命令冲突）</text>',
        # 左侧统一配置源与安装器卡
        '<rect class="card-src" x="40" y="126" width="224" height="138"/>',
        '<text class="subhdr-blue" x="50" y="145">统一配置源与安装器</text>',
        '<line x1="50" y1="152" x2="254" y2="152" stroke="#263249" stroke-width="1"/>',
        f'<text class="body-src" x="50" y="170">{_xml_esc(f"按端裁剪规则（{RENDER_COMBINATION_COUNT} 组合）")}</text>',
        f'<text class="body-src" x="50" y="190">{_xml_esc(f"完整模式分发 {skill_cnt} 项技能")}</text>',
        f'<text class="body-src" x="50" y="210">{_xml_esc(f"精简模式仅装运行期 {rt_skill_cnt} 项")}</text>',
        '<text class="body-src" x="50" y="230">按路径与哈希清理旧版文件</text>',
        '<text class="body-src" x="50" y="250">不改写用户私密配置与笔记</text>',
        # 左侧源框至右侧五端卡片对称分叉总线
        '<path d="M 264 195 L 338 195 L 338 111 L 1083 111" fill="none" stroke="#10b981" stroke-width="1.6"/>',
        '<text class="ok" x="301" y="186" text-anchor="middle">对称分发</text>',
    ]

    for cx, cname, citems in client_cards:
        center_x = cx + 77
        lines.append(
            f'<line x1="{center_x}" y1="111" x2="{center_x}" y2="124" stroke="#10b981" stroke-width="1.6" marker-end="url(#arr-green)"/>'
        )
        lines.append(f'<rect class="card-cl" x="{cx}" y="126" width="154" height="138"/>')
        lines.append(f'<text class="subhdr-green" x="{cx + 8}" y="145">{_xml_esc(cname)}</text>')
        lines.append(f'<line x1="{cx + 8}" y1="152" x2="{cx + 146}" y2="152" stroke="#263249" stroke-width="1"/>')
        for idx, item in enumerate(citems):
            lines.append(f'<text class="body-sm" x="{cx + 8}" y="{170 + idx * 20}">{_xml_esc(item)}</text>')

    # 层间向下有向过渡带
    lines.extend([
        '<line x1="600" y1="276" x2="600" y2="311" stroke="#38bdf8" stroke-width="1.8" marker-end="url(#arr-cyan)"/>',
        '<rect class="pill" x="616" y="284" width="396" height="22"/>',
        f'<text class="ok" x="814" y="299" text-anchor="middle">{_xml_esc(f"任一客户端独立主持课题 · 原生 /plan 配合 {skill_cnt} 项技能")}</text>',
        # 第二分区：通用课题四阶段研发与核验流程
        '<rect class="card-flow" x="24" y="314" width="1152" height="266"/>',
        '<text class="sec-cyan" x="40" y="336">二、通用课题四阶段研发与核验流程（非阻塞恢复、输入体积限域、逐行核对原文件）</text>',
    ])

    for sx, sw, box_cls, hdr_cls, stitle, ssub, sitems in stage_cards:
        sub_cls = "badge-sm" if box_cls == "card-sci" else "ok-sm"
        lines.append(f'<rect class="{box_cls}" x="{sx}" y="350" width="{sw}" height="184"/>')
        lines.append(f'<text class="{hdr_cls}" x="{sx + 8}" y="370">{_xml_esc(stitle)}</text>')
        lines.append(f'<text class="{sub_cls}" x="{sx + 8}" y="389">{_xml_esc(ssub)}</text>')
        lines.append(f'<line x1="{sx + 8}" y1="397" x2="{sx + sw - 8}" y2="397" stroke="#263249" stroke-width="1"/>')
        for idx, sitem in enumerate(sitems):
            lines.append(f'<text class="body-sm" x="{sx + 8}" y="{416 + idx * 24}">{_xml_esc(sitem)}</text>')

    # 四阶段间水平有向箭头与独立上方说明标签
    for x1, x2, lbl in ((280, 330, "限域切分"), (572, 622, "独立核验"), (864, 914, "脱敏归档")):
        mid_x = (x1 + x2 + 2) // 2
        lines.append(f'<line x1="{x1}" y1="442" x2="{x2}" y2="442" stroke="#38bdf8" stroke-width="1.8" marker-end="url(#arr-cyan)"/>')
        lines.append(f'<text class="arr-lbl" x="{mid_x}" y="433" text-anchor="middle">{_xml_esc(lbl)}</text>')

    # 底部迭代回环虚线箭头与胶囊说明
    lines.extend([
        '<path d="M 1038 534 L 1038 562 L 160 562 L 160 537" fill="none" stroke="#94a3b8" stroke-width="1.5" stroke-dasharray="5 3" marker-end="url(#arr-slate)"/>',
        '<rect class="pill" x="360" y="551" width="480" height="22"/>',
        '<text class="muted-sm" x="600" y="566" text-anchor="middle">阶段节点按需检索历史记录与审查回执，更新课题基准文件进入下一批次</text>',
        # 第二分区向下指向共用安全底座的单向依赖双箭头
        '<line x1="320" y1="580" x2="320" y2="599" stroke="#94a3b8" stroke-width="1.8" marker-end="url(#arr-slate)"/>',
        '<line x1="880" y1="580" x2="880" y2="599" stroke="#a855f7" stroke-width="1.8" stroke-dasharray="4 2" marker-end="url(#arr-purple)"/>',
        '<text class="muted-sm" x="600" y="595" text-anchor="middle">运行期模块与形式核验模块单向向下依赖共用安全底座（零反向导入）</text>',
        # 第三分区：共用安全底座与单向依赖边界
        '<rect class="card-l0" x="24" y="602" width="1152" height="84"/>',
        f'<text class="sec-slate" x="40" y="624">{_xml_esc(f"三、共用安全底座与单向依赖边界（Python {PYTHON_BASELINE} 纯标准库，运行期模块与形式核验模块单向向下依赖共用安全底座）")}</text>',
        '<text class="body" x="40" y="648">路径与并发安全：拦截重解析点与尾点越界路径 · 同目录临时文件原子替换 · 文件锁二次身份复核 · 只读临时快照读取外部 SQLite</text>',
        '<text class="muted" x="40" y="670">结构与自动校验：六包平铺无环单向导入、运行期与形式核验模块零交叉导入 · 总纲核验自动执行沙盒部署、抽象语法树（AST）检查与回归测试</text>',
        # 底栏验证命令条
        '<rect class="pill" x="24" y="698" width="1152" height="28"/>',
        '<text class="mono" x="600" y="716" text-anchor="middle">图件核对: python3.14 -B -X utf8 install.py --export-panorama --check   |   总纲核验: python3.14 -B -X utf8 install.py --verify-charter</text>',
        "</svg>",
    ])
    return "\n".join(lines) + "\n"


def export_or_check_panorama_svg(
    output_path: Path,
    *,
    repo: Path | None = None,
    check: bool = False,
) -> dict[str, Any]:
    """导出或校验运行期静态架构流程 SVG 与当前单源定义是否完全一致。"""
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

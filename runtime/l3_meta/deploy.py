# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五客户端原子分发、旧受管资产平滑退役、个人配置迁移保护与只读一致性核对。"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shlex
import stat
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from runtime.l0_core import core
from runtime.l2_interop import catalog
from runtime.l3_meta import probe, render

ALL_CLIENTS = ("antigravity", "codex", "claude", "dsh", "opencode")
ACTIVE_SKILLS = ("cae-interop", "cae-history", "cae-writing", "cae-numerical", "cae-axioms")
RUNTIME_SKILLS = ("cae-interop", "cae-history")

# 旧版受管钩子与冗余文件（升级时先备份再移除；保留 _lib/__init__.py 空包标记，绝不包含 fleet_profile.local.json）
RETIRED_HOOK_FILES = (
    "status_guard.py",
    "reply_repeat_guard.py",
    "user_words.py",
    "session_context_loader.py",
    "handoff_gate.py",
    "ccswitch_admin.py",
    "background_status.py",
    "read_delegation_guard.py",
    "receipts_stop.py",
    "_lib/shell_lex.py",
    "_lib/uguard_core.py",
    "_lib/fs_safety.py",
    "_lib/adaptive_policy.py",
    "_lib/process_guard.py",
    "_lib/transcript_adapter.py",
    "_lib/card_events.py",
    "_lib/hook_io.py",
    "_lib/sync_mirror.py",
    "_lib/history.py",
    "_lib/history_store.py",
    "_lib/action_grants.py",
    "_lib/grant_git.py",
    "state/handoff/policy.json",
    ".user-guard-owned.json",
    ".user-guard-wip.jsonl",
)

# 旧版 cae-axioms 遗留受管文件（白名单精准退役，绝不触碰用户新增的 *.local.* 私有案例或配置）
RETIRED_AXIOM_FILES = (
    "scripts/axiom_gate.py",
    "scripts/axiom_kernel.py",
    "scripts/restore_lean_files.py",
    "lean_sha256_manifest.json",
    "lean/ConvexDirectSum.lean",
    "lean/ConvexDirectSum.lean.txt",
    "lean/DissipationGeneric.lean",
    "lean/DissipationGeneric.lean.txt",
    "lean/EpistemicSignatures.lean",
    "lean/EpistemicSignatures.lean.txt",
    "lean/GalileanBox.lean",
    "lean/GalileanBox.lean.txt",
    "lean/LogicCore.lean",
    "lean/LogicCore.lean.txt",
    "lean/MathSignatures.lean",
    "lean/MathSignatures.lean.txt",
    "lean/MechanicsSignatures.lean",
    "lean/MechanicsSignatures.lean.txt",
    "lean/SequentCore.lean",
    "lean/SequentCore.lean.txt",
    "extensions/StrictObservation.lean",
    "extensions/StrictProjection.lean",
    "references/layer1-logic-epistemology.md",
    "references/layer1_5-math-computation.md",
    "references/layer2-domain-audit.md",
    "references/layer-citations.md",
    "references/layer0-sequent-kernel.md",
    "references/layer1-math-computation.md",
    "references/layer2e-epistemology-reflexive.md",
    "references/layer2m-rational-mechanics.md",
    "references/layer0-logic-and-grammar.md",
    "references/layer1-math-and-computation.md",
    "references/layer2e-observation-and-comparison.md",
    "references/layer2h-optional-hypotheses.md",
    "cases/packs/L0/01_quantifiers_and_roles.jsonl",
    "cases/packs/L0/02_quotient_and_errata.jsonl",
    "cases/packs/L1/03_convexity_and_positivity.jsonl",
    "cases/packs/L1/04_subspace_and_splitting.jsonl",
    "cases/packs/L1/05_manifold_and_convergence.jsonl",
    "cases/packs/L2H/06_balance_and_jump.jsonl",
    "cases/packs/L2H/07_closure_and_scale.jsonl",
    "cases/packs/L2E/08_vv_and_lifecycle_cost.jsonl",
    ".user-guard-owned.json",
    ".user-guard-wip.jsonl",
)

# V1.0.0 至 V6.3.x 历史技能分发清单（仅清理已知受管文件，严格保留 *.local.* 与用户私有 layer3-*.md）
_RETIRED_SKILL_FILES = (
    "cae-axioms/scripts/_axiom_lib/KernelAudit.lean",
    "cae-axioms/scripts/_axiom_lib/KernelAudit.lean.txt",
    "cae-axioms/scripts/_axiom_lib/__init__.py",
    "cae-axioms/scripts/_axiom_lib/case.py",
    "cae-axioms/scripts/_axiom_lib/contract.py",
    "cae-axioms/scripts/_axiom_lib/evidence.py",
    "cae-axioms/scripts/_axiom_lib/faithfulness_packet.py",
    "cae-axioms/scripts/_axiom_lib/finite_model.py",
    "cae-axioms/scripts/_axiom_lib/lean_gate.py",
    "cae-axioms/scripts/_axiom_lib/output_guard.py",
    "cae-axioms/scripts/_axiom_lib/portfolio.py",
    "cae-axioms/scripts/_axiom_lib/replay.py",
    "cae-axioms/scripts/_axiom_lib/rules.py",
    "cae-axioms/scripts/_axiom_lib/sequent_ast.py",
    "cae-axioms/scripts/_axiom_lib/sequent_kernel.py",
    "cae-axioms/scripts/_axiom_lib/sequent_lean_proof.py",
    "cae-axioms/scripts/_axiom_lib/sequent_result.py",
    "cae-axioms/scripts/_axiom_lib/strict_projection.py",
    "cae-axioms/scripts/_axiom_lib/uguard_core.py",
    "cae-harness/SKILL.md",
    "cae-harness/LICENSE",
    "cae-harness/NOTICE",
    "cae-harness/.user-guard-owned.json",
    "cae-harness/.user-guard-wip.jsonl",
    "cae-harness/fleet_profile.json",
    "cae-harness/references/global-rules-gemini.md",
    "cae-harness/references/readonly-subagents.md",
    "cae-harness/references/packet-replay.md",
    "cae-harness/scripts/_harness/__init__.py",
    "cae-harness/scripts/_harness/_facade.py",
    "cae-harness/scripts/_harness/_uguard.py",
    "cae-harness/scripts/_harness/card_events.py",
    "cae-harness/scripts/_harness/catalog.py",
    "cae-harness/scripts/_harness/client_binary.py",
    "cae-harness/scripts/_harness/config.py",
    "cae-harness/scripts/_harness/dispatch.py",
    "cae-harness/scripts/_harness/drivers.py",
    "cae-harness/scripts/_harness/engines.py",
    "cae-harness/scripts/_harness/grounding.py",
    "cae-harness/scripts/_harness/history.py",
    "cae-harness/scripts/_harness/history_schedule.py",
    "cae-harness/scripts/_harness/history_store.py",
    "cae-harness/scripts/_harness/observability.py",
    "cae-harness/scripts/_harness/output_guard.py",
    "cae-harness/scripts/_harness/read_plan.py",
    "cae-harness/scripts/_harness/reconcile.py",
    "cae-harness/scripts/_harness/settings_board.py",
    "cae-harness/scripts/_harness/settings_page.py",
    "cae-harness/scripts/_harness/sync_mirror.py",
    "cae-harness/scripts/_harness/uguard_core.py",
    "cae-harness/scripts/_harness/upstream_audit.py",
    "cae-harness/scripts/_harness/worktree.py",
    "cae-harness/scripts/cae_harness.py",
    "cae-harness/scripts/cloud_handoff_guard.py",
    "cae-harness/scripts/coverage_gate.py",
    "cae-harness/scripts/packet_review.py",
    "cae-harness/scripts/peer_agent.py",
    "cae-harness/scripts/release_gate.py",
    "cae-harness/scripts/release_privacy.py",
    "fleet-evolve/SKILL.md",
    "fleet-evolve/LICENSE",
    "fleet-evolve/NOTICE",
    "fleet-evolve/.user-guard-owned.json",
    "fleet-evolve/.user-guard-wip.jsonl",
    "fleet-evolve/references/release-archive.md",
    "fleet-evolve/scripts/archive_tsa.py",
    "fleet-evolve/scripts/fleet_scan.py",
    "fleet-evolve/scripts/fleet_state.py",
    "fleet-evolve/scripts/history_privacy.py",
    "fleet-evolve/scripts/release_audit.py",
    "fleet-evolve/scripts/release_evidence.py",
    "fleet-evolve/scripts/software_heritage.py",
    "fleet-evolve/scripts/surface_inventory.py",
    "fleet-evolve/scripts/surface_releases.py",
    "fleet-evolve/scripts/uguard_core.py",
    "cfd-sciml-research-dossier/SKILL.md",
    "cfd-sciml-research-dossier/references/layer3-harness-methodology.md",
    "cfd-sciml-research-dossier/references/layer-citations.md",
    "cfd-sciml-research-dossier/references/layer0-sequent-kernel.md",
    "cfd-sciml-research-dossier/references/layer1-logic-epistemology.md",
    "cfd-sciml-research-dossier/references/layer1-math-computation.md",
    "cfd-sciml-research-dossier/references/layer1_5-math-computation.md",
    "cfd-sciml-research-dossier/references/layer2-domain-audit.md",
    "cfd-sciml-research-dossier/references/layer2e-epistemology-reflexive.md",
    "cfd-sciml-research-dossier/references/layer2m-rational-mechanics.md",
    "cae-writing/.user-guard-owned.json",
    "cae-writing/.user-guard-wip.jsonl",
)

# V1.0.0 至 V5.1.1 Claude 本地路由器受管模板文件（不含用户可能修改过的 router.json）
RETIRED_CLAUDE_ROUTER_FILES = (
    "router.py",
    "ccswitch_admin.py",
    "uguard_core.py",
    "launch-cc-switch-wsl.sh",
    "update-cc-switch-wsl.sh",
    "router.windows.json",
    "router.wsl.json",
    "router.example.json",
    "claude-cc.sh",
    "claude-cc.ps1",
    "claude-cc.cmd",
    "README.md",
)

_CLAUDE_ROUTER_SIGNATURE_FILES = (
    "ccswitch_admin.py",
    "uguard_core.py",
    "launch-cc-switch-wsl.sh",
    "update-cc-switch-wsl.sh",
    "router.windows.json",
    "router.wsl.json",
    "claude-cc.sh",
    "claude-cc.ps1",
    "claude-cc.cmd",
)

_RETIRED_CLIENT_EXTRA_FILES: dict[str, tuple[str, ...]] = {
    "antigravity": (
        "agents/peer-agy.md",
        "agents/peer-codex.md",
        "agents/peer-claude.md",
        "agents/peer-dsh.md",
        "agents/peer-opencode.md",
        ".user-guard-owned.json",
        ".user-guard-wip.jsonl",
    ),
    "codex": (
        "agents/peer-agy.toml",
        "agents/peer-codex.toml",
        "agents/peer-claude.toml",
        "agents/peer-dsh.toml",
        "agents/peer-opencode.toml",
        "agents/.user-guard-owned.json",
        "agents/.user-guard-wip.jsonl",
    ),
    "claude": (
        "agents/peer-agy.md",
        "agents/peer-codex.md",
        "agents/peer-claude.md",
        "agents/peer-dsh.md",
        "agents/peer-opencode.md",
        "agents/.user-guard-owned.json",
        "agents/.user-guard-wip.jsonl",
    ),
    "dsh": (),
    "opencode": (
        "agents/peer-agy.md",
        "agents/peer-codex.md",
        "agents/peer-claude.md",
        "agents/peer-dsh.md",
        "agents/peer-opencode.md",
    ),
}

_SHA256_DIR_RE = re.compile(r"^[0-9a-f]{64}$")


def default_opencode_home(home: Path | None = None) -> Path:
    """解析 OpenCode 默认配置目录（单源复用 catalog.resolve_opencode_config_dir）。"""
    return core.strip_win_extended_drive(catalog.resolve_opencode_config_dir(home=home)).expanduser().absolute()


@dataclass
class ClientTargets:
    antigravity: Path
    codex: Path
    claude: Path
    dsh: Path
    opencode: Path

    @classmethod
    def resolve(
        cls,
        *,
        target_dir: str = "",
        codex_home: str = "",
        claude_home: str = "",
        dsh_home: str = "",
        opencode_home: str = "",
    ) -> "ClientTargets":
        home = Path.home()
        return cls(
            antigravity=(
                core.strip_win_extended_drive(Path(target_dir)).expanduser().absolute()
                if target_dir
                else (home / ".gemini/config/plugins/user-guard")
            ),
            codex=(
                core.strip_win_extended_drive(Path(codex_home)).expanduser().absolute()
                if codex_home
                else core.strip_win_extended_drive(Path(os.environ.get("CODEX_HOME") or (home / ".codex"))).expanduser().absolute()
            ),
            claude=(
                core.strip_win_extended_drive(Path(claude_home)).expanduser().absolute()
                if claude_home
                else core.strip_win_extended_drive(Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude"))).expanduser().absolute()
            ),
            dsh=(
                core.strip_win_extended_drive(Path(dsh_home)).expanduser().absolute()
                if dsh_home
                else core.strip_win_extended_drive(Path(os.environ.get("DSH_HOME") or (home / ".dsh"))).expanduser().absolute()
            ),
            opencode=(
                core.strip_win_extended_drive(Path(opencode_home)).expanduser().absolute()
                if opencode_home
                else default_opencode_home()
            ),
        )


@dataclass
class DeployPlan:
    writes: dict[Path, bytes] = field(default_factory=dict)
    migrations: list[tuple[Path, Path]] = field(default_factory=list)
    retire_files: list[Path] = field(default_factory=list)
    retire_dirs: list[Path] = field(default_factory=list)
    preserved_notes: list[str] = field(default_factory=list)
    observed: dict[Path, bytes | None] = field(default_factory=dict)


_APP_TOKEN_ALIASES: dict[str, tuple[str, ...]] = {
    "all": ALL_CLIENTS,
    "both": ("antigravity", "codex"),
    "antigravity": ("antigravity",),
    "agy": ("antigravity",),
    "codex": ("codex",),
    "claude": ("claude",),
    "dsh": ("dsh",),
    "opencode": ("opencode",),
    "oc": ("opencode",),
}


def expand_apps(app: str | None) -> list[str]:
    if app is None:
        return list(ALL_CLIENTS)
    raw = str(app).strip().lower()
    if not raw:
        raise ValueError("不支持空的 --app 参数")
    parts = [p.strip() for p in raw.split(",")]
    if any(not p for p in parts):
        raise ValueError(f"不支持的 --app 目标（含空项）: {app}")
    picked: set[str] = set()
    for token in parts:
        mapped = _APP_TOKEN_ALIASES.get(token)
        if mapped is None:
            raise ValueError(
                f"不支持的 --app 目标: {app}（可选: all, antigravity, agy, codex, claude, dsh, opencode, oc 或逗号分隔组合；兼容旧别名 both）"
            )
        picked.update(mapped)
    return [c for c in ALL_CLIENTS if c in picked]


def iter_flat_layer_scripts(repo: Path, rel_layer_dir: str) -> list[Path]:
    """按字典序枚举指定运行库层目录下的平铺 .py 脚本（排除 __init__.py 与 *.local.*）。"""
    ldir = core.strip_win_extended_drive(repo) / rel_layer_dir
    fs_ldir = core.win_fs_path(ldir)
    if not fs_ldir.is_dir() or not core.is_safe_local_path(ldir):
        return []
    out: list[Path] = []
    for f_fs in sorted(fs_ldir.glob("*.py")):
        f = ldir / f_fs.name
        if f_fs.is_file() and core.is_safe_local_path(f) and f.name != "__init__.py" and ".local." not in f.name:
            out.append(f)
    return out


def _queue_retire_candidate_dirs(plan: DeployPlan, candidate_dirs: set[Path]) -> None:
    """仅对显式候选旧目录按自底向上归纳回收空化目录，严格排除含活跃写入/迁移目标、*.local.* 或用户自建条目的目录。"""
    active_targets = set(plan.writes) | {dst for _, dst in plan.migrations}
    retire_file_set = set(plan.retire_files)
    retire_dir_set = set(plan.retire_dirs)
    for d in sorted(candidate_dirs, key=lambda p: len(p.parts), reverse=True):
        fs_d = core.win_fs_path(d)
        if d in retire_dir_set or not fs_d.is_dir() or not core.is_safe_local_path(d):
            continue
        if any(d == act or d in act.parents for act in active_targets):
            continue
        try:
            entries = [d / e.name for e in fs_d.iterdir()]
        except OSError:
            continue
        if all((e in retire_file_set or e in retire_dir_set) for e in entries):
            plan.retire_dirs.append(d)
            retire_dir_set.add(d)


def _retire_matching_pyc(plan: DeployPlan, py_path: Path) -> None:
    """仅清理已退役或卸载的受管 .py 模块对应的 __pycache__/<stem>.*.pyc，不触碰用户自建脚本字节码。"""
    if py_path.suffix.lower() != ".py":
        return
    cache_dir = py_path.parent / "__pycache__"
    fs_cache = core.win_fs_path(cache_dir)
    if not fs_cache.is_dir() or not core.is_safe_local_path(cache_dir):
        return
    for pyc_fs in sorted(fs_cache.glob(f"{py_path.stem}.*.pyc")):
        pyc = cache_dir / pyc_fs.name
        if ".local." not in pyc.name and pyc_fs.is_file() and pyc not in plan.retire_files:
            plan.retire_files.append(pyc)
    _queue_retire_candidate_dirs(plan, {cache_dir})


def _read_repo_bytes(repo: Path, rel: str) -> bytes:
    return core.win_fs_path(repo / rel).read_bytes()


def _skill_payloads(repo: Path, skills: tuple[str, ...]) -> dict[str, dict[str, bytes]]:
    """从单一源码树 runtime/ 与 template/skills/ 组装独立可运行的各技能文件映射。"""
    core_bytes = _read_repo_bytes(repo, "runtime/l0_core/core.py")
    out: dict[str, dict[str, bytes]] = {}

    legal_files: dict[str, bytes] = {}
    for lname in ("LICENSE", "NOTICE"):
        lp = repo / lname
        fs_lp = core.win_fs_path(lp)
        if fs_lp.is_file():
            legal_files[lname] = fs_lp.read_bytes()

    plugin_ver = "7.0.0"
    pjson_path = repo / "template/user-guard/plugin.json"
    if core.win_fs_path(pjson_path).is_file():
        try:
            plugin_ver = str(json.loads(core.win_fs_path(pjson_path).read_text(encoding="utf-8-sig")).get("version") or "7.0.0")
        except (OSError, ValueError):
            plugin_ver = "7.0.0"

    if "cae-interop" in skills:
        interop_map: dict[str, bytes] = {
            **legal_files,
            "SKILL.md": _read_repo_bytes(repo, "template/skills/cae-interop/SKILL.md"),
            "fleet_profile.json": _read_repo_bytes(repo, "template/skills/cae-interop/fleet_profile.json"),
            "scripts/core.py": core_bytes,
            "scripts/catalog.py": _read_repo_bytes(repo, "runtime/l2_interop/catalog.py"),
            "scripts/select_card.py": _read_repo_bytes(repo, "runtime/l2_interop/select_card.py"),
            "scripts/peer_agent.py": _read_repo_bytes(repo, "runtime/l2_interop/peer_agent.py"),
        }
        chk_path = repo / "docs/author-inquiry-checklist.md"
        if core.win_fs_path(chk_path).is_file():
            raw_chk = core.win_fs_path(chk_path).read_text(encoding="utf-8-sig")
            rewritten_chk = render.rewrite_deployed_checklist_links(
                raw_chk,
                plugin_version=plugin_ver,
                active_skills=frozenset(skills),
            )
            interop_map["references/author-inquiry-checklist.md"] = rewritten_chk.encode("utf-8")
        out["cae-interop"] = interop_map

    if "cae-history" in skills:
        out["cae-history"] = {
            **legal_files,
            "SKILL.md": _read_repo_bytes(repo, "template/skills/cae-history/SKILL.md"),
            "scripts/core.py": core_bytes,
            "scripts/transcript_events.py": _read_repo_bytes(repo, "runtime/history/transcript_events.py"),
            "scripts/history_store.py": _read_repo_bytes(repo, "runtime/history/history_store.py"),
            "scripts/history_core.py": _read_repo_bytes(repo, "runtime/history/history_core.py"),
            "scripts/history_schedule.py": _read_repo_bytes(repo, "runtime/history/history_schedule.py"),
            "scripts/cae_history.py": _read_repo_bytes(repo, "runtime/history/cae_history.py"),
        }

    if "cae-writing" in skills:
        wdir = repo / "template/skills/cae-writing"
        fs_wdir = core.win_fs_path(wdir)
        wmap: dict[str, bytes] = dict(legal_files)
        for f_fs in sorted(fs_wdir.rglob("*.md")):
            if ".local." not in f_fs.name:
                wmap[f_fs.relative_to(fs_wdir).as_posix()] = f_fs.read_bytes()
        out["cae-writing"] = wmap

    if "cae-numerical" in skills:
        ndir = repo / "template/skills/cae-numerical"
        fs_ndir = core.win_fs_path(ndir)
        nmap: dict[str, bytes] = dict(legal_files)
        for f_fs in sorted(fs_ndir.rglob("*.md")):
            if ".local." not in f_fs.name:
                nmap[f_fs.relative_to(fs_ndir).as_posix()] = f_fs.read_bytes()
        out["cae-numerical"] = nmap

    if "cae-axioms" in skills:
        adir = repo / "template/skills/cae-axioms"
        axiom_scripts = {
            f"scripts/{f.name}": core.win_fs_path(f).read_bytes()
            for f in iter_flat_layer_scripts(repo, "runtime/axioms")
        }
        if "scripts/cae_axioms.py" not in axiom_scripts:
            raise ValueError("runtime/axioms/ 缺少入口脚本 cae_axioms.py")
        amap: dict[str, bytes] = {
            **legal_files,
            "SKILL.md": _read_repo_bytes(repo, "template/skills/cae-axioms/SKILL.md"),
            "scripts/core.py": core_bytes,
            **axiom_scripts,
            "lexicon/grammar_core.json": _read_repo_bytes(repo, "template/skills/cae-axioms/lexicon/grammar_core.json"),
            "lexicon/concepts.jsonl": _read_repo_bytes(repo, "template/skills/cae-axioms/lexicon/concepts.jsonl"),
            "cases/cases.jsonl": _read_repo_bytes(repo, "template/skills/cae-axioms/cases/cases.jsonl"),
            "lean/CoreSignatures.lean": _read_repo_bytes(repo, "template/skills/cae-axioms/lean/CoreSignatures.lean"),
            "lean/GeneratedLexicon.lean": _read_repo_bytes(repo, "template/skills/cae-axioms/lean/GeneratedLexicon.lean"),
            "lean/CaseWitnesses.lean": _read_repo_bytes(repo, "template/skills/cae-axioms/lean/CaseWitnesses.lean"),
            "lean/KernelAudit.lean": _read_repo_bytes(repo, "template/skills/cae-axioms/lean/KernelAudit.lean"),
        }
        ref_dir = adir / "references"
        fs_ref = core.win_fs_path(ref_dir)
        for f_fs in sorted(fs_ref.glob("*.md")):
            if ".local." not in f_fs.name:
                amap[f"references/{f_fs.name}"] = f_fs.read_bytes()
        out["cae-axioms"] = amap

    return out


def _hook_payloads(repo: Path) -> dict[str, bytes]:
    return {
        "uguard_hook.py": _read_repo_bytes(repo, "runtime/l1_continuity/uguard_hook.py"),
        "_lib/__init__.py": b"",
        "_lib/core.py": _read_repo_bytes(repo, "runtime/l0_core/core.py"),
        "_lib/transcript.py": _read_repo_bytes(repo, "runtime/l1_continuity/transcript.py"),
        "_lib/recovery.py": _read_repo_bytes(repo, "runtime/l1_continuity/recovery.py"),
        "_lib/handoff.py": _read_repo_bytes(repo, "runtime/l1_continuity/handoff.py"),
    }


_MANAGED_FILE_MAX_BYTES = 32 * 1024 * 1024


def _read_file(path: Path) -> bytes | None:
    if not core.is_safe_local_path(path):
        raise ValueError(f"受管路径含有链接或无效目录: {path}")
    try:
        return core.read_bounded_bytes(path, limit=_MANAGED_FILE_MAX_BYTES)
    except FileNotFoundError:
        return None


def _config_text(plan: DeployPlan, path: Path) -> str | None:
    raw = _read_file(path)
    plan.observed[path] = raw
    if raw is None:
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"配置文件 UTF-8 解码失败 ({path}): {exc}") from exc


def _config_write(plan: DeployPlan, path: Path, text: str) -> None:
    original = plan.observed.get(path) or b""
    bom = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    if b"\r\n" in original and "\r\n" not in text:
        text = text.replace("\n", "\r\n")
    plan.writes[path] = bom + text.encode("utf-8")


def _rules(plan: DeployPlan, path: Path, block: str | None) -> None:
    original = _read_file(path)
    plan.observed[path] = original
    try:
        text = (original or b"").decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"规则文件 UTF-8 解码失败 ({path}): {exc}") from exc
    try:
        if block is not None:
            plan.writes[path] = render.merge_managed_fence(text, block).encode("utf-8")
            return
        stripped = render.strip_managed_fence(text)
    except ValueError as exc:
        raise ValueError(f"规则文件解析失败 ({path}): {exc}") from exc
    if stripped == text:
        return
    if stripped:
        plan.writes[path] = stripped.encode("utf-8")
    else:
        plan.retire_files.append(path)


def _hooks(plan: DeployPlan, root: Path, client: str, desired: dict[str, Any] | None,
           *, standalone: bool = False) -> None:
    path = root / ("settings.json" if client == "claude" and not standalone else "hooks.json")
    raw = _config_text(plan, path)
    if raw is None and desired is None:
        return
    section = "user-guard-lifecycle" if client == "antigravity" else "hooks"
    try:
        result = render.merge_settings_hooks(raw, desired or {}, remove_only=desired is None,
                                             hooks_dir=root / "hooks", section=section)
    except ValueError as exc:
        raise ValueError(f"钩子配置文件解析失败 ({path}): {exc}") from exc
    if desired is None and raw == result:
        return
    if desired is None and path.name == "hooks.json" and not json.loads(result):
        plan.retire_files.append(path)
    else:
        _config_write(plan, path, result)


_HISTORICAL_DEFAULT_ROUTER_CONFIGS: tuple[dict[str, Any], ...] = (
    {
        "listen": "127.0.0.1",
        "port": 8240,
        "default_upstream": "https://api.kimi.com/coding",
        "routes": [{"prefix": "deepseek", "upstream": "https://api.deepseek.com/anthropic", "key_from_card": "DeepSeek", "force_effort": "max"}],
        "kimi_effort_map": {"xhigh": "max"},
        "ccswitch_db": "~/.cc-switch/cc-switch.db",
        "log": "~/.claude/router/logs/router.log",
        "default_key_from_card": "Kimi",
    },
    {
        "listen": "127.0.0.1",
        "port": 8240,
        "default_upstream": "https://api.kimi.com/coding",
        "routes": [{"prefix": "deepseek", "upstream": "https://api.deepseek.com/anthropic", "key_from_card": "DeepSeek", "force_effort": "max"}],
        "kimi_effort_map": {"xhigh": "max"},
        "ccswitch_db": "~/.cc-switch/cc-switch.db",
        "log": "~/.claude/router/logs/router.log",
        "timeout_s": 900,
        "default_key_from_card": "Kimi",
    },
    {
        "listen": "127.0.0.1",
        "port": 8241,
        "follow_windows_proxy": True,
        "default_upstream": "https://api.kimi.com/coding",
        "routes": [{"prefix": "deepseek", "upstream": "https://api.deepseek.com/anthropic", "key_from_card": "DeepSeek", "force_effort": "max"}],
        "kimi_effort_map": {"xhigh": "max"},
        "ccswitch_db": "~/.cc-switch/cc-switch.db",
        "log": "~/.claude/router/logs/router.log",
        "default_key_from_card": "Kimi",
    },
    {
        "listen": "127.0.0.1",
        "port": 8241,
        "follow_windows_proxy": True,
        "default_upstream": "https://api.kimi.com/coding",
        "routes": [{"prefix": "deepseek", "upstream": "https://api.deepseek.com/anthropic", "key_from_card": "DeepSeek", "force_effort": "max"}],
        "kimi_effort_map": {"xhigh": "max"},
        "ccswitch_db": "~/.cc-switch/cc-switch.db",
        "log": "~/.claude/router/logs/router.log",
        "timeout_s": 900,
        "default_key_from_card": "Kimi",
    },
)

_KNOWN_AGY_MARKERS = (
    render.AGY_OWNERSHIP_FILE,
    ".user-guard-owned.json",
    "hooks/uguard_hook.py",
    "hooks.json",
    "rules/AGENTS.md",
    "skills/self-check/SKILL.md",
    "skills/cae-interop/SKILL.md",
    "skills/cae-history/SKILL.md",
    "skills/cae-writing/SKILL.md",
    "skills/cae-numerical/SKILL.md",
    "skills/cae-axioms/SKILL.md",
    "skills/cae-harness/SKILL.md",
    "skills/fleet-evolve/SKILL.md",
)


def _verify_antigravity_target_ownership(root: Path, *, for_uninstall: bool = False) -> None:
    """校验 Antigravity 目标目录归属，拒绝覆盖或卸载其他插件目录及无受管指纹的非空目录。"""
    pj = root / "plugin.json"
    if os.path.lexists(core.win_fs_path(pj)):
        raw = _read_file(pj)
        if raw is None:
            raise ValueError(f"无法读取 Antigravity plugin.json: {pj}")
        try:
            parsed = json.loads(raw.decode("utf-8-sig"))
        except ValueError as exc:
            raise ValueError(f"Antigravity plugin.json 格式无效: {pj}") from exc
        if not isinstance(parsed, dict) or parsed.get("name") != "user-guard":
            raise ValueError(f"拒绝操作非 user-guard 插件目录（plugin.json name 不匹配）: {root}")
        return
    fs_root = core.win_fs_path(root)
    if not fs_root.exists():
        return
    has_marker = any(core.win_fs_path(root / rel).is_file() for rel in _KNOWN_AGY_MARKERS)
    if has_marker:
        return
    if for_uninstall:
        if any(fs_root.iterdir()):
            raise ValueError(f"拒绝卸载缺少 user-guard 受管指纹的非空目录: {root}")
        return
    if core.win_fs_path(root / ".git").exists():
        raise ValueError(f"拒绝在含 .git 的非受管目录覆盖安装 Antigravity 插件: {root}")
    for generic_doc in ("README.md", "LICENSE", "NOTICE"):
        gpath = root / generic_doc
        if core.win_fs_path(gpath).is_file():
            if generic_doc == "README.md" and b"user-guard" in (_read_file(gpath) or b""):
                continue
            raise ValueError(f"拒绝在归属不明的非空目录覆盖已有文件 ({gpath}): {root}")


def _agy_plugin_enabled(plan: DeployPlan, root: Path, *, remove_only: bool = False) -> None:
    """仅回退安装器补入且仍为启用态的 enabled，完整保留用户安装前原有设置、事后手动切换及空容器结构。"""
    config = root.parent.parent / "config.json"
    marker = root / render.AGY_OWNERSHIP_FILE
    raw = _config_text(plan, config)
    previous = _config_text(plan, marker)
    created = None
    if previous is not None:
        record = render._read_settings(previous)
        created = record.get("created_from")
        if (
            set(record) != {"schema", "added_enabled", "created_from"}
            or type(record.get("schema")) is not int
            or record["schema"] != 1
            or record.get("added_enabled") is not True
            or created not in ("config.json", "plugins", "user-guard", "enabled")
        ):
            raise ValueError(f"Antigravity 插件启用项归属清单无效: {marker}")
    try:
        updated = render.merge_agy_plugin_enabled(raw, remove_only=remove_only)
        data = render._read_settings(raw)
    except ValueError as exc:
        raise ValueError(f"配置文件解析失败 ({config}): {exc}") from exc
    plugins = data.get("plugins", {})
    enabled = plugins.get("user-guard", {}).get("enabled")
    if not remove_only and updated is not None:
        first = (
            "config.json"
            if raw is None
            else "plugins"
            if "plugins" not in data
            else "user-guard"
            if "user-guard" not in plugins
            else "enabled"
        )
        record = {"schema": 1, "added_enabled": True, "created_from": first}
        _config_write(plan, config, updated)
        _config_write(plan, marker, json.dumps(record, indent=2) + "\n")
        return
    if created is None or (not remove_only and enabled is True):
        return
    if marker not in plan.retire_files:
        plan.retire_files.append(marker)
    if enabled is not True or updated is None:
        return
    result = json.loads(updated)
    if created == "enabled":
        result.setdefault("plugins", {}).setdefault("user-guard", {})
    elif created == "user-guard":
        result.setdefault("plugins", {})
    if created == "config.json" and not result:
        if config not in plan.retire_files:
            plan.retire_files.append(config)
    else:
        _config_write(plan, config, json.dumps(result, ensure_ascii=False, indent=2) + "\n")


def _effective_hook_cfg_text(plan: DeployPlan, path: Path) -> str | None:
    """只读提取合并后的计划配置文本（无计划写入时回退读取磁盘，不污染 plan.observed）。"""
    if path in plan.retire_files:
        return None
    if path in plan.writes:
        try:
            return plan.writes[path].decode("utf-8-sig")
        except UnicodeDecodeError:
            return None
    raw = _read_file(path)
    if raw is None:
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def _custom_referenced_hook_names(plan: DeployPlan, root: Path, client: str) -> set[str]:
    """提取合并后仍保留在配置中的用户自定义钩子命令所引用的 hooks/ 下同名脚本，防止升级误删。"""
    if client in ("dsh", "opencode"):
        return set()
    if client == "antigravity":
        cfg_specs = ((root / "hooks.json", "user-guard-lifecycle"),)
    elif client == "claude":
        cfg_specs = ((root / "settings.json", "hooks"), (root / "hooks.json", "hooks"))
    else:
        cfg_specs = ((root / "hooks.json", "hooks"),)

    hooks_dir = root / "hooks"
    norm_hooks = str(hooks_dir.expanduser()).replace("\\", "/").rstrip("/").casefold()
    rel_lookup = {rel.casefold(): rel for rel in RETIRED_HOOK_FILES}
    referenced: set[str] = set()

    for cfg_path, section in cfg_specs:
        raw = _effective_hook_cfg_text(plan, cfg_path)
        if not raw:
            continue
        try:
            doc = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(doc, dict):
            continue
        events = doc.get(section)
        if not isinstance(events, dict):
            continue
        for groups in events.values():
            if not isinstance(groups, list):
                continue
            for grp in groups:
                if not isinstance(grp, dict):
                    continue
                entries = grp.get("hooks") if isinstance(grp.get("hooks"), list) else [grp]
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    cmd = entry.get("command")
                    if not isinstance(cmd, str) or render._managed_command(cmd, hooks_dir):
                        continue
                    norm_cmd = cmd.replace("\\", "/")
                    try:
                        tokens = shlex.split(norm_cmd)
                    except ValueError:
                        tokens = norm_cmd.split()
                    if not tokens or Path(tokens[0]).name.lower() in ("echo", "printf", "rem"):
                        continue
                    for tok in tokens:
                        if tok.startswith("-"):
                            if "=" not in tok:
                                continue
                            tok = tok.split("=", 1)[1]
                        tok_clean = tok.strip("\"'")
                        if not tok_clean:
                            continue
                        raw_posix = tok_clean.replace("\\", "/")
                        if raw_posix.startswith("./"):
                            raw_posix = raw_posix[2:]
                        low_posix = raw_posix.casefold()
                        if low_posix.startswith("hooks/"):
                            hit = rel_lookup.get(low_posix[6:])
                            if hit is not None:
                                referenced.add(hit)
                                continue
                        exp_posix = str(Path(tok_clean).expanduser()).replace("\\", "/").casefold()
                        prefix = norm_hooks + "/"
                        if exp_posix.startswith(prefix):
                            hit = rel_lookup.get(exp_posix[len(prefix):])
                            if hit is not None:
                                referenced.add(hit)
    return referenced


def _retire_claude_router(plan: DeployPlan, root: Path) -> set[Path]:
    """安全清理 V1-V5 Claude 本地路由器受管文件；保护无关自建目录与用户已修改的 router.json。"""
    router_dir = root / "router"
    fs_router = core.win_fs_path(router_dir)
    if not fs_router.is_dir() or not core.is_safe_local_path(router_dir):
        return set()
    rpy = router_dir / "router.py"
    if core.win_fs_path(rpy).is_file():
        raw_py = _read_file(rpy) or b""
        txt_py = raw_py.decode("utf-8", errors="replace")
        stripped = "\n".join(ln for ln in txt_py.splitlines() if ln.strip() and not ln.lstrip().startswith("#")).strip()
        if stripped and not any(
            sig in txt_py
            for sig in ("ccswitch_db", "kimi_effort_map", "Xinyu Li", "Claude Code 本地轻量路由器", "default_upstream")
        ):
            plan.preserved_notes.append(f"保留归属不明的自定义路由目录: {router_dir}")
            return set()
    elif not any(core.win_fs_path(router_dir / s).is_file() for s in _CLAUDE_ROUTER_SIGNATURE_FILES):
        return set()

    sample_docs: list[dict[str, Any]] = list(_HISTORICAL_DEFAULT_ROUTER_CONFIGS)
    for ex_name in ("router.windows.json", "router.wsl.json", "router.example.json"):
        ex_path = router_dir / ex_name
        if core.win_fs_path(ex_path).is_file():
            try:
                ex_obj = json.loads((_read_file(ex_path) or b"").decode("utf-8-sig"))
                if isinstance(ex_obj, dict) and ex_obj not in sample_docs:
                    sample_docs.append(ex_obj)
            except ValueError:
                pass

    rjson = router_dir / "router.json"
    if core.win_fs_path(rjson).is_file():
        is_default = False
        try:
            cur_obj = json.loads((_read_file(rjson) or b"").decode("utf-8-sig"))
            is_default = isinstance(cur_obj, dict) and cur_obj in sample_docs
        except ValueError:
            is_default = False
        if is_default:
            if rjson not in plan.retire_files:
                plan.retire_files.append(rjson)
        else:
            plan.preserved_notes.append(f"保留用户已修改的旧路由配置: {rjson}")

    for rname in RETIRED_CLAUDE_ROUTER_FILES:
        rfp = router_dir / rname
        if core.win_fs_path(rfp).is_file() and rfp not in plan.retire_files:
            plan.retire_files.append(rfp)
        _retire_matching_pyc(plan, rfp)
    return {router_dir}


def _retire_verified_inline_backups(plan: DeployPlan, container: Path) -> set[Path]:
    """回收 V6.1.0-V6.1.3 在受管目录内生成的 .user-guard-backup/<sha256>/<rel>（仅限内容摘要严格吻合项）。"""
    bdir = container / ".user-guard-backup"
    fs_bdir = core.win_fs_path(bdir)
    if not fs_bdir.is_dir() or not core.is_safe_local_path(bdir):
        return set()
    cand_dirs: set[Path] = {bdir}
    for sub_fs in sorted(fs_bdir.iterdir()):
        sub = bdir / sub_fs.name
        if not sub_fs.is_dir() or not _SHA256_DIR_RE.fullmatch(sub.name) or not core.is_safe_local_path(sub):
            continue
        cand_dirs.add(sub)
        for item_fs in sorted(sub_fs.rglob("*")):
            rel_parts = item_fs.relative_to(sub_fs).parts
            clean_item = sub.joinpath(*rel_parts)
            if item_fs.is_dir() and core.is_safe_local_path(clean_item):
                cand_dirs.add(clean_item)
            elif item_fs.is_file() and core.is_safe_local_path(clean_item):
                if ".local." in clean_item.name or clean_item.name == "policy.json":
                    continue
                raw = _read_file(clean_item)
                if raw is not None and hashlib.sha256(raw).hexdigest() == sub.name and clean_item not in plan.retire_files:
                    plan.retire_files.append(clean_item)
    return cand_dirs


def _retire_legacy(plan: DeployPlan, root: Path, client: str) -> None:
    skills = root / "skills"
    if client == "claude" and core.win_fs_path(root / "hooks.json").is_file():
        _hooks(plan, root, client, None, standalone=True)
    paths = [skills / s for s in _RETIRED_SKILL_FILES]
    paths.extend(skills / "cae-axioms" / s for s in RETIRED_AXIOM_FILES)
    paths.extend(root / s for s in _RETIRED_CLIENT_EXTRA_FILES.get(client, ()))
    if client not in ("dsh", "opencode"):
        protected_hooks = _custom_referenced_hook_names(plan, root, client)
        for s in RETIRED_HOOK_FILES:
            if s == "state/handoff/policy.json":
                # 历史清单保留该路径，现役交接策略及归属不明的策略文件一律无损保留。
                continue
            hp = root / "hooks" / s
            if s in protected_hooks and core.win_fs_path(hp).is_file():
                plan.preserved_notes.append(f"保留仍被自定义钩子引用的同名脚本: {hp}")
                continue
            paths.append(hp)
    for path in paths:
        if core.win_fs_path(path).is_file() and path not in plan.retire_files:
            plan.retire_files.append(path)
        _retire_matching_pyc(plan, path)

    legacy_dirs: set[Path] = {
        skills / name
        for name in (
            "cae-harness",
            "cae-harness/scripts",
            "cae-harness/scripts/_harness",
            "cae-harness/references",
            "fleet-evolve",
            "fleet-evolve/scripts",
            "fleet-evolve/references",
            "cfd-sciml-research-dossier",
            "cfd-sciml-research-dossier/references",
            "cae-axioms/scripts/_axiom_lib",
            "cae-axioms/extensions",
        )
    }
    pack_layer_dirs = {
        skills / f"cae-axioms/cases/packs/{lvl}"
        for lvl in ("L0", "L1", "L2H", "L2E")
    }
    legacy_dirs.update(pack_layer_dirs)
    if any(core.win_fs_path(d).exists() for d in pack_layer_dirs):
        legacy_dirs.add(skills / "cae-axioms/cases/packs")
    if client not in ("dsh", "opencode"):
        legacy_dirs.add(root / "hooks" / "state" / "handoff")
    if client == "claude":
        legacy_dirs.update(_retire_claude_router(plan, root))
    if client == "antigravity":
        legacy_dirs.update(_retire_verified_inline_backups(plan, root))
    for sk_name in ("cae-harness", "cae-axioms", "cae-writing", "cae-numerical", "fleet-evolve"):
        legacy_dirs.update(_retire_verified_inline_backups(plan, skills / sk_name))
    _queue_retire_candidate_dirs(plan, legacy_dirs)


def _validate_roots(targets: ClientTargets, clients: list[str]) -> None:
    roots: list[Path] = []
    for client in clients:
        raw_root = getattr(targets, client)
        root = core.strip_win_extended_drive(raw_root).absolute()
        fs_root = core.win_fs_path(root)
        if not core.is_safe_local_path(raw_root) or (fs_root.exists() and not fs_root.is_dir()):
            raise ValueError(f"客户端配置目录无效: {raw_root}")
        if any(root == other or root in other.parents or other in root.parents for other in roots):
            raise ValueError("所选客户端的配置目录不能相同或互相包含")
        roots.append(root)


def build_install_plan(
    repo: Path,
    targets: ClientTargets,
    *,
    clients: list[str],
    python_exe: str = "",
    runtime_only: bool = False,
    no_zotero: bool = False,
    target_platform: str = "",
) -> DeployPlan:
    _validate_roots(targets, clients)
    plan = DeployPlan()
    py_exe = python_exe or sys.executable
    rules_tpl = core.win_fs_path(repo / "template/rules/global_rules.tmpl").read_text(encoding="utf-8-sig")
    agents_spec = core.win_fs_path(repo / "template/_shared/agents_spec.json")
    commands_dir = core.win_fs_path(repo / "template/commands")
    skills = RUNTIME_SKILLS if runtime_only else ACTIVE_SKILLS
    skill_map = _skill_payloads(repo, skills)
    research_map = _skill_payloads(repo, ("cae-writing", "cae-numerical", "cae-axioms")) if runtime_only else {}
    hook_map = _hook_payloads(repo)
    zotero_exe = None if no_zotero else probe.detect_zotero_mcp()
    default_targets = ClientTargets.resolve()
    cc_owns_zotero: bool | None = None

    for client in clients:
        root = core.strip_win_extended_drive(getattr(targets, client))
        if client == "antigravity":
            _verify_antigravity_target_ownership(root, for_uninstall=False)
        is_default_host_root = (root == getattr(default_targets, client))
        client_zotero_exe = zotero_exe
        if client_zotero_exe and client in ("antigravity", "codex") and is_default_host_root:
            if cc_owns_zotero is None:
                cc_owns_zotero = probe.ccswitch_owns_zotero_mcp()
            if cc_owns_zotero:
                client_zotero_exe = None
        skills_dir = root / "skills"
        ctx = render.make_render_context(
            client,
            python_exe=py_exe,
            client_home=root,
            platform_name=target_platform,
            runtime_only=runtime_only,
        )

        # 1. 迁移个人 fleet_profile.local.json（cae-harness -> cae-interop）
        old_local = skills_dir / "cae-harness" / "fleet_profile.local.json"
        new_local = skills_dir / "cae-interop" / "fleet_profile.local.json"
        if core.win_fs_path(old_local).is_file() and not core.win_fs_path(new_local).exists():
            plan.migrations.append((old_local, new_local))
        elif core.win_fs_path(new_local).is_file():
            plan.preserved_notes.append(f"保留本机私有覆盖: {new_local}")

        # 2. 写入现役技能（对各技能 SKILL.md 按目标客户端与平台渲染解释器及实际安装路径）
        for sname, files in skill_map.items():
            for rel, content in files.items():
                payload = (
                    render.render_text(content.decode("utf-8-sig"), ctx).encode("utf-8")
                    if rel == "SKILL.md"
                    else content
                )
                plan.writes[skills_dir / sname / rel] = payload

        # 3. 规则区段、代理卡片、自定义命令与事件钩子按客户端职责分发
        rules_name = {"antigravity": "rules/AGENTS.md", "claude": "CLAUDE.md"}.get(client, "AGENTS.md")
        _rules(plan, root / rules_name, render.render_client_rules(rules_tpl, ctx))
        if client != "dsh":
            for fname, text in render.render_agent_cards(agents_spec, ctx).items():
                plan.writes[root / "agents" / fname] = text.encode("utf-8")
        if client not in ("dsh", "opencode"):
            for rel, content in hook_map.items():
                plan.writes[root / "hooks" / rel] = content
            _hooks(plan, root, client, render.render_hooks_json(client, py_exe, root))
        if client in ("claude", "opencode"):
            for cname, ctext in render.render_command_templates(commands_dir, ctx).items():
                cpath = root / "commands" / cname
                existing_cmd = _read_file(cpath)
                plan.observed[cpath] = existing_cmd
                if existing_cmd is not None and not render.is_managed_command_file(existing_cmd):
                    plan.preserved_notes.append(f"保留同名用户自建命令文件: {cpath}")
                    continue
                plan.writes[cpath] = ctext.encode("utf-8")

        if client == "antigravity":
            if core.win_fs_path(commands_dir / "self-check.md").is_file():
                plan.writes[skills_dir / "self-check" / "SKILL.md"] = render.render_agy_self_check_skill(
                    commands_dir, ctx
                ).encode("utf-8")
            plugin_bytes = _read_repo_bytes(repo, "template/user-guard/plugin.json")
            if runtime_only:
                plugin_obj = json.loads(plugin_bytes.decode("utf-8-sig"))
                prompts = plugin_obj.get("suggestedPrompts")
                if isinstance(prompts, list):
                    plugin_obj["suggestedPrompts"] = [
                        item
                        for item in prompts
                        if not (
                            isinstance(item, str)
                            and ("cae-writing" in item or "cae-numerical" in item or "cae_axioms.py" in item)
                        )
                    ]
                plugin_bytes = (json.dumps(plugin_obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            plan.writes[root / "plugin.json"] = plugin_bytes
            for name in ("README.md", "assets/logo.svg"):
                plan.writes[root / name] = _read_repo_bytes(repo, f"template/user-guard/{name}")
            for name in ("LICENSE", "NOTICE"):
                plan.writes[root / name] = _read_repo_bytes(repo, name)
            if root.parent.name == "plugins":
                mcp = root.parent.parent / "mcp_config.json"
                if client_zotero_exe:
                    try:
                        merged = render.merge_agy_zotero_mcp(_config_text(plan, mcp), client_zotero_exe)
                    except ValueError as exc:
                        raise ValueError(f"配置文件解析失败 ({mcp}): {exc}") from exc
                    if merged is not None:
                        _config_write(plan, mcp, merged)
                _agy_plugin_enabled(plan, root)
        elif client == "codex":
            cfg = root / "config.toml"
            try:
                merged_toml = render.merge_codex_config_toml(_config_text(plan, cfg), zotero_exe=client_zotero_exe)
            except ValueError as exc:
                raise ValueError(f"配置文件解析失败 ({cfg}): {exc}") from exc
            _config_write(plan, cfg, merged_toml)
        elif client == "opencode":
            oc_cfg = root / "opencode.json"
            oc_own = root / render.OPENCODE_OWNERSHIP_FILE
            raw_oc = _config_text(plan, oc_cfg)
            raw_own = _config_text(plan, oc_own)
            try:
                merged_oc, ownership_text = render.build_opencode_ownership(raw_oc, raw_own)
            except ValueError as exc:
                raise ValueError(f"配置文件解析失败 ({oc_cfg}): {exc}") from exc
            _config_write(plan, oc_cfg, merged_oc)
            _config_write(plan, oc_own, ownership_text)

        # 4. 旧资产与 --runtime-only 切换退役均仅按已知受管清单处理，保留未登记的个人文件与 *.local.*。
        if core.win_fs_path(old_local).is_file() and (
            not core.win_fs_path(new_local).exists() or _read_file(old_local) == _read_file(new_local)
        ):
            if old_local not in plan.retire_files:
                plan.retire_files.append(old_local)
        elif core.win_fs_path(old_local).is_file():
            plan.preserved_notes.append(f"新旧个人配置不同，保留两份供核对: {old_local}")
        _retire_legacy(plan, root, client)
        if runtime_only:
            cand_dirs: set[Path] = set()
            for rname, rfiles in research_map.items():
                for rrel in rfiles:
                    rcand = skills_dir / rname / rrel
                    if core.win_fs_path(rcand).is_file() and rcand not in plan.retire_files:
                        plan.retire_files.append(rcand)
                    _retire_matching_pyc(plan, rcand)
                    cand_dirs.update(d for d in rcand.parents if skills_dir in d.parents or d == skills_dir / rname)
            _queue_retire_candidate_dirs(plan, cand_dirs)
        for sname in ACTIVE_SKILLS:
            skill = skills_dir / sname
            fs_skill = core.win_fs_path(skill)
            if fs_skill.is_dir() and core.is_safe_local_path(skill):
                for extra_fs in sorted(fs_skill.rglob("*.local.*")):
                    extra = skill.joinpath(*extra_fs.relative_to(fs_skill).parts)
                    if extra_fs.is_file() and extra != new_local:
                        plan.preserved_notes.append(f"保留本机私有扩展: {extra}")

    return plan


def _backup_root(sandbox: bool) -> Path:
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    if sandbox:
        dir_name = (
            f"cae-runtime-sandbox-backups-{os.getuid()}"
            if os.name != "nt" and hasattr(os, "getuid")
            else "cae-runtime-sandbox-backups"
        )
        base = Path(tempfile.gettempdir()) / dir_name
    else:
        state = (Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData/Local"))
                 if os.name == "nt" else Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local/state")))
        base = state / "cae-runtime" / "backups"
    if not core.is_safe_local_path(base):
        raise ValueError("备份目录包含无效路径")
    core.win_fs_path(base).mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        st = base.lstat()
        if not stat.S_ISDIR(st.st_mode):
            raise ValueError(f"备份根目录不是普通目录: {base}")
        if hasattr(os, "getuid") and st.st_uid != os.getuid():
            raise ValueError(f"备份根目录归属异常 (uid={st.st_uid}): {base}")
        if (st.st_mode & 0o077) != 0:
            os.chmod(base, 0o700)
            st = base.lstat()
            if (st.st_mode & 0o077) != 0:
                raise ValueError(f"备份根目录权限过宽 ({oct(st.st_mode & 0o777)}): {base}")
    return core.strip_win_extended_drive(Path(tempfile.mkdtemp(prefix=ts + "_", dir=core.win_fs_path(base))))


@dataclass
class ChangeSet:
    """记录本次实际写入的文件及其原文，供同侧失败或对侧联动失败时恢复。"""
    files: dict[Path, tuple[bytes | None, bytes | None]] = field(default_factory=dict)
    created_dirs: set[Path] = field(default_factory=set)

    def rollback(self) -> None:
        failed = []
        for path, (before, after) in reversed(self.files.items()):
            try:
                current = _read_file(path)
                if current == before:
                    continue
                if current != after:
                    failed.append(str(path))
                    continue
                if before is None:
                    _unlink_file(path)
                else:
                    core.atomic_write_bytes(path, before, reject_hardlink=True)
            except (OSError, ValueError):
                failed.append(str(path))
        _prune_empty(self.created_dirs)
        if failed:
            raise RuntimeError(f"部分文件无法自动恢复，请按备份清单核对: {failed}")


_WIN_TRANSIENT_FS_DELAYS = (0.01, 0.02, 0.04, 0.08, 0.15)


def _unlink_file(path: Path) -> None:
    """删除单个普通文件；遇 Windows 文件监听或安全扫描短暂句柄占用时执行有界退避重试。"""
    fs_path = core.win_fs_path(path)
    for idx, delay in enumerate((*_WIN_TRANSIENT_FS_DELAYS, 0.0)):
        try:
            fs_path.unlink()
            return
        except OSError as exc:
            if os.name == "nt" and getattr(exc, "winerror", None) in (5, 32) and idx < len(_WIN_TRANSIENT_FS_DELAYS):
                time.sleep(delay)
                continue
            raise


def _prune_empty(directories: set[Path]) -> None:
    for d in sorted(directories, key=lambda p: len(p.parts), reverse=True):
        if not core.is_safe_local_path(d):
            continue
        fs_d = core.win_fs_path(d)
        for idx, delay in enumerate((*_WIN_TRANSIENT_FS_DELAYS, 0.0)):
            try:
                fs_d.rmdir()
                break
            except OSError as exc:
                if (
                    os.name == "nt"
                    and getattr(exc, "winerror", None) in (5, 32, 145)
                    and idx < len(_WIN_TRANSIENT_FS_DELAYS)
                ):
                    time.sleep(delay)
                    continue
                # 用户文件、会话状态或并发写入使目录非空时保留目录。
                break


def _changes(plan: DeployPlan) -> dict[Path, tuple[bytes | None, bytes | None]]:
    """先核查所有写入、迁移与删除目标，在核查完成前不改动任一客户端。"""
    expected: dict[Path, bytes | None] = dict(plan.writes)
    for src, dst in plan.migrations:
        data = _read_file(src)
        if data is None or _read_file(dst) is not None:
            raise ValueError("个人配置在迁移前发生变化")
        plan.observed[src] = data
        plan.observed[dst] = None
        expected[dst] = data
    for path in plan.retire_files:
        if path in expected:
            raise ValueError(f"文件同时列为写入和删除目标: {path}")
        expected[path] = None

    changes = {}
    for path, after in expected.items():
        before = _read_file(path)
        if path in plan.observed and before != plan.observed[path]:
            raise ValueError(f"生成预演后配置已变化，请重新核对: {path}")
        if before != after:
            changes[path] = (before, after)
    return changes


def _backup(changes: dict[Path, tuple[bytes | None, bytes | None]], sandbox: bool) -> Path | None:
    if not any(before is not None for before, _ in changes.values()):
        return None
    directory = _backup_root(sandbox)
    manifest = []
    for idx, (path, (before, _)) in enumerate(changes.items()):
        name = f"{idx:04d}_{path.name}" if before is not None else None
        if name:
            core.atomic_write_bytes(directory / name, before, reject_hardlink=True)
        manifest.append({"path": str(path), "original": name})
    core.atomic_write_json(directory / "manifest.json", manifest, reject_hardlink=True)
    return directory


def apply_plan(plan: DeployPlan, *, dry_run: bool = False, sandbox: bool = False,
               undo: ChangeSet | None = None) -> dict[str, Any]:
    changes = _changes(plan)
    journal = undo if undo is not None else ChangeSet()
    backup_dir = None if dry_run else _backup(changes, sandbox)
    retire_dirs = set(plan.retire_dirs)
    for parent in plan.retire_dirs:
        for path in plan.retire_files:
            if parent in path.parents:
                retire_dirs.update(d for d in path.parents if parent in d.parents)

    try:
        for path, (before, after) in changes.items():
            if dry_run:
                action = "RETIRE" if after is None else "WRITE"
                print(f"[Dry-Run {action}] {path}")
                continue
            if _read_file(path) != before:
                raise ValueError(f"配置在核对后发生变化: {path}")
            journal.files[path] = (before, after)
            if after is None:
                _unlink_file(path)
            else:
                for parent in path.parents:
                    if core.win_fs_path(parent).exists():
                        break
                    journal.created_dirs.add(parent)
                core.atomic_write_bytes(path, after, reject_hardlink=True)
        if not dry_run:
            _prune_empty(retire_dirs)
    except BaseException:
        journal.rollback()
        raise
    if dry_run:
        for dpath in sorted(retire_dirs):
            if core.win_fs_path(dpath).is_dir():
                print(f"[Dry-Run RETIRE DIR] {dpath}")
        for src, dst in plan.migrations:
            print(f"[Dry-Run MIGRATE] {src} -> {dst}")
    for note in plan.preserved_notes:
        print(f"[*] {note}", file=sys.stderr)
    changed = sum(path in plan.writes for path in changes)
    return {
        "ok": True,
        "dry_run": dry_run,
        "written": changed,
        "unchanged": len(plan.writes) - changed,
        "migrated": len(plan.migrations),
        "retired": sum(after is None for _, after in changes.values()),
        "backup_dir": str(backup_dir) if backup_dir else None,
        "preserved": plan.preserved_notes,
    }


def uninstall_clients(
    repo: Path,
    targets: ClientTargets,
    *,
    clients: list[str],
    dry_run: bool = False,
    runtime_only: bool = False,
    sandbox: bool = True,
    undo: ChangeSet | None = None,
) -> dict[str, Any]:
    """先解析全部配置，再按分发清单精确卸载。未知文件与个人扩展留在原位。"""
    _validate_roots(targets, clients)
    plan = DeployPlan()
    payloads = _skill_payloads(repo, ACTIVE_SKILLS)
    agents_spec = core.win_fs_path(repo / "template/_shared/agents_spec.json")
    for client in clients:
        root = core.strip_win_extended_drive(getattr(targets, client))
        if not core.win_fs_path(root).exists():
            continue
        if client == "antigravity":
            _verify_antigravity_target_ownership(root, for_uninstall=True)
        files = [root / "skills" / name / rel for name, entries in payloads.items() for rel in entries]
        rules_name = {"antigravity": "rules/AGENTS.md", "claude": "CLAUDE.md"}.get(client, "AGENTS.md")
        _rules(plan, root / rules_name, None)
        if client != "dsh":
            files.extend(root / "agents" / name for name in render.render_agent_cards(agents_spec, client))
        if client not in ("dsh", "opencode"):
            _hooks(plan, root, client, None)
            files.extend(root / "hooks" / rel for rel in _hook_payloads(repo))
        if client in ("claude", "opencode"):
            for name in render.MANAGED_COMMAND_FILES:
                cpath = root / "commands" / name
                existing_cmd = _read_file(cpath)
                plan.observed[cpath] = existing_cmd
                if existing_cmd is None:
                    continue
                if render.is_managed_command_file(existing_cmd):
                    files.append(cpath)
                else:
                    plan.preserved_notes.append(f"卸载时保留同名用户自建命令文件: {cpath}")
        if client == "opencode":
            oc_cfg = root / "opencode.json"
            oc_own = root / render.OPENCODE_OWNERSHIP_FILE
            raw_oc = _config_text(plan, oc_cfg)
            raw_own = _config_text(plan, oc_own)
            if raw_oc is not None:
                try:
                    stripped_oc, should_delete = render.strip_opencode_config_with_ownership(raw_oc, raw_own)
                except ValueError as exc:
                    raise ValueError(f"配置文件解析失败 ({oc_cfg}): {exc}") from exc
                if should_delete:
                    plan.retire_files.append(oc_cfg)
                elif stripped_oc != raw_oc:
                    _config_write(plan, oc_cfg, stripped_oc)
            elif raw_own is not None:
                # 配置已被移除时，仍须确认余下的清单属于可识别版本。
                render.parse_opencode_ownership(raw_own)
            if raw_own is not None and oc_own not in plan.retire_files:
                plan.retire_files.append(oc_own)
        _retire_legacy(plan, root, client)
        cand_dirs: set[Path] = set()
        if client == "antigravity":
            files.extend(
                root / rel
                for rel in (
                    "plugin.json",
                    "README.md",
                    "LICENSE",
                    "NOTICE",
                    "assets/logo.svg",
                    "skills/self-check/SKILL.md",
                    render.AGY_OWNERSHIP_FILE,
                )
            )
            if root.parent.name == "plugins":
                _agy_plugin_enabled(plan, root, remove_only=True)
            cand_dirs.update((root / "rules", root))
        for p in files:
            if core.win_fs_path(p).is_file() and p not in plan.retire_files:
                plan.retire_files.append(p)
            _retire_matching_pyc(plan, p)
        cand_dirs.update(d for p in files for d in p.parents if root in d.parents)
        _queue_retire_candidate_dirs(plan, cand_dirs)
    result = apply_plan(plan, dry_run=dry_run, sandbox=sandbox, undo=undo)
    return {**result, "removed": result["retired"]}


def audit_upgrade(
    repo: Path,
    targets: ClientTargets,
    *,
    clients: list[str] | None = None,
    python_exe: str = "",
    no_zotero: bool = False,
    runtime_only: bool = False,
) -> dict[str, Any]:
    """只读一致性核对：零写入检查五客户端受管文件是否与当前源码一致。"""
    selected = clients or list(ALL_CLIENTS)
    _validate_roots(targets, selected)
    report: dict[str, Any] = {}
    all_aligned = True

    for client in selected:
        plan = build_install_plan(repo, targets, clients=[client], python_exe=python_exe,
                                  no_zotero=no_zotero, runtime_only=runtime_only)
        drift: list[str] = []
        missing: list[str] = []
        for path, (before, after) in sorted(_changes(plan).items()):
            if after is None:
                continue
            (missing if before is None else drift).append(str(path))
        legacy = [str(p) for p in plan.retire_files if core.win_fs_path(p).is_file()]
        legacy += [str(p) for p in plan.retire_dirs if core.win_fs_path(p).exists()]
        clean_root = core.strip_win_extended_drive(getattr(targets, client))
        aligned = not (drift or missing or legacy)
        if not aligned:
            all_aligned = False
        report[client] = {
            "installed_root": str(clean_root),
            "aligned": aligned,
            "drift_files": drift,
            "missing_files": missing,
            "legacy_files": legacy,
        }

    report["summary"] = {
        "evaluated_clients": selected,
        "runtime_only": runtime_only,
        "all_aligned": all_aligned,
    }
    return report

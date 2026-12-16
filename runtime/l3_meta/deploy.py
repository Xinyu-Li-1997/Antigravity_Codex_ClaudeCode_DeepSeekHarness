# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""四客户端原子分发、旧受管资产平滑退役、个人配置迁移保护与只读一致性核对。"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import stat
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from runtime.l0_core import core
from runtime.l3_meta import probe, render

ALL_CLIENTS = ("antigravity", "codex", "claude", "dsh")
ACTIVE_SKILLS = ("cae-interop", "cae-history", "cae-writing", "cae-axioms")
RUNTIME_SKILLS = ("cae-interop", "cae-history")

# 旧版受管钩子与冗余文件（升级时先备份再移除；绝不包含 fleet_profile.local.json）
RETIRED_HOOK_FILES = (
    "status_guard.py",
    "reply_repeat_guard.py",
    "user_words.py",
    "session_context_loader.py",
    "handoff_gate.py",
    "ccswitch_admin.py",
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
)

# 旧版 cae-axioms 遗留受管文件与目录（白名单精准退役，绝不触碰用户新增的 *.local.* 私有案例或配置）
RETIRED_AXIOM_DIRS = (
    "scripts/_axiom_lib",
)
RETIRED_AXIOM_FILES = (
    "scripts/axiom_gate.py",
    "scripts/axiom_kernel.py",
    "lean/ConvexDirectSum.lean",
    "lean/DissipationGeneric.lean",
    "lean/EpistemicSignatures.lean",
    "lean/GalileanBox.lean",
    "lean/LogicCore.lean",
    "lean/MathSignatures.lean",
    "lean/MechanicsSignatures.lean",
    "lean/SequentCore.lean",
    "references/layer-citations.md",
    "references/layer0-sequent-kernel.md",
    "references/layer1-math-computation.md",
    "references/layer2e-epistemology-reflexive.md",
    "references/layer2m-rational-mechanics.md",
)
_PRESERVED_LOCAL_SUFFIXES = (".local.json", ".local.jsonl", ".local.md")


@dataclass
class ClientTargets:
    antigravity: Path
    codex: Path
    claude: Path
    dsh: Path

    @classmethod
    def resolve(
        cls,
        *,
        target_dir: str = "",
        codex_home: str = "",
        claude_home: str = "",
        dsh_home: str = "",
    ) -> "ClientTargets":
        home = Path.home()
        return cls(
            antigravity=Path(target_dir).expanduser().absolute() if target_dir else (home / ".gemini/config/plugins/user-guard"),
            codex=Path(codex_home).expanduser().absolute() if codex_home else Path(os.environ.get("CODEX_HOME") or (home / ".codex")).expanduser().absolute(),
            claude=Path(claude_home).expanduser().absolute() if claude_home else Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude")).expanduser().absolute(),
            dsh=Path(dsh_home).expanduser().absolute() if dsh_home else Path(os.environ.get("DSH_HOME") or (home / ".dsh")).expanduser().absolute(),
        )


@dataclass
class DeployPlan:
    writes: dict[Path, bytes] = field(default_factory=dict)
    migrations: list[tuple[Path, Path]] = field(default_factory=list)
    retire_files: list[Path] = field(default_factory=list)
    retire_dirs: list[Path] = field(default_factory=list)
    preserved_notes: list[str] = field(default_factory=list)


def expand_apps(app: str) -> list[str]:
    a = (app or "all").strip().lower()
    if a == "all":
        return list(ALL_CLIENTS)
    if a == "both":
        return ["antigravity", "codex"]
    if a in ALL_CLIENTS:
        return [a]
    raise ValueError(f"不支持的 --app 目标: {app}")


def _read_repo_bytes(repo: Path, rel: str) -> bytes:
    return (repo / rel).read_bytes()


def _skill_payloads(repo: Path, skills: tuple[str, ...]) -> dict[str, dict[str, bytes]]:
    """从单一源码树 runtime/ 与 template/skills/ 组装独立可运行的各技能文件映射。"""
    core_bytes = _read_repo_bytes(repo, "runtime/l0_core/core.py")
    out: dict[str, dict[str, bytes]] = {}

    legal_files: dict[str, bytes] = {}
    for lname in ("LICENSE", "NOTICE"):
        lp = repo / lname
        if lp.is_file():
            legal_files[lname] = lp.read_bytes()

    if "cae-interop" in skills:
        out["cae-interop"] = {
            **legal_files,
            "SKILL.md": _read_repo_bytes(repo, "template/skills/cae-interop/SKILL.md"),
            "fleet_profile.json": _read_repo_bytes(repo, "template/skills/cae-interop/fleet_profile.json"),
            "scripts/core.py": core_bytes,
            "scripts/catalog.py": _read_repo_bytes(repo, "runtime/l2_interop/catalog.py"),
            "scripts/select_card.py": _read_repo_bytes(repo, "runtime/l2_interop/select_card.py"),
            "scripts/peer_agent.py": _read_repo_bytes(repo, "runtime/l2_interop/peer_agent.py"),
        }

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
        wmap: dict[str, bytes] = dict(legal_files)
        for f in sorted(wdir.rglob("*.md")):
            wmap[f.relative_to(wdir).as_posix()] = f.read_bytes()
        out["cae-writing"] = wmap

    if "cae-axioms" in skills:
        adir = repo / "template/skills/cae-axioms"
        amap: dict[str, bytes] = {
            **legal_files,
            "SKILL.md": _read_repo_bytes(repo, "template/skills/cae-axioms/SKILL.md"),
            "scripts/core.py": core_bytes,
            "scripts/lexicon_engine.py": _read_repo_bytes(repo, "runtime/axioms/lexicon_engine.py"),
            "scripts/sequent_engine.py": _read_repo_bytes(repo, "runtime/axioms/sequent_engine.py"),
            "scripts/panorama.py": _read_repo_bytes(repo, "runtime/axioms/panorama.py"),
            "scripts/cae_axioms.py": _read_repo_bytes(repo, "runtime/axioms/cae_axioms.py"),
            "lexicon/grammar_core.json": _read_repo_bytes(repo, "template/skills/cae-axioms/lexicon/grammar_core.json"),
            "lexicon/concepts.jsonl": _read_repo_bytes(repo, "template/skills/cae-axioms/lexicon/concepts.jsonl"),
            "cases/cases.jsonl": _read_repo_bytes(repo, "template/skills/cae-axioms/cases/cases.jsonl"),
            "lean/CoreSignatures.lean": _read_repo_bytes(repo, "template/skills/cae-axioms/lean/CoreSignatures.lean"),
            "lean/GeneratedLexicon.lean": _read_repo_bytes(repo, "template/skills/cae-axioms/lean/GeneratedLexicon.lean"),
            "lean/CaseWitnesses.lean": _read_repo_bytes(repo, "template/skills/cae-axioms/lean/CaseWitnesses.lean"),
            "lean/KernelAudit.lean": _read_repo_bytes(repo, "template/skills/cae-axioms/lean/KernelAudit.lean"),
        }
        ref_dir = adir / "references"
        for f in sorted(ref_dir.glob("*.md")):
            amap[f.relative_to(adir).as_posix()] = f.read_bytes()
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


def _read_optional_text(path: Path) -> str | None:
    if not path.is_file():
        return None
    if not core.is_safe_local_path(path):
        raise ValueError(f"目标路径包含链接或越界: {path}")
    return path.read_text(encoding="utf-8-sig")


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
    plan = DeployPlan()
    py_exe = python_exe or sys.executable
    rules_tpl = (repo / "template/rules/global_rules.tmpl").read_text(encoding="utf-8-sig")
    agents_spec = repo / "template/_shared/agents_spec.json"
    skills = RUNTIME_SKILLS if runtime_only else ACTIVE_SKILLS
    skill_map = _skill_payloads(repo, skills)
    hook_map = _hook_payloads(repo)
    zotero_exe = None if no_zotero else probe.detect_zotero_mcp()

    for client in clients:
        root = getattr(targets, client)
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
        if old_local.is_file() and not new_local.exists():
            plan.migrations.append((old_local, new_local))
        elif new_local.is_file():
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

        # 3. 按已知旧版清单精准退役 cae-axioms 历史遗留，严禁误删用户扩充的本地案例或自定义文件
        axioms_root = skills_dir / "cae-axioms"
        if not runtime_only and axioms_root.is_dir():
            for rel_dir in RETIRED_AXIOM_DIRS:
                cand_dir = axioms_root / rel_dir
                if cand_dir.is_dir():
                    plan.retire_dirs.append(cand_dir)
            for rel_file in RETIRED_AXIOM_FILES:
                cand_file = axioms_root / rel_file
                if cand_file.is_file():
                    plan.retire_files.append(cand_file)
            for existing in sorted(axioms_root.rglob("*")):
                if existing.is_file() and existing.name.endswith(_PRESERVED_LOCAL_SUFFIXES):
                    plan.preserved_notes.append(f"保留本机私有公理案例或配置: {existing}")

        # 4. 退役旧版 cae-harness（先迁移走 fleet_profile.local.json 后再清理）与已退役的 fleet-evolve
        old_harness = skills_dir / "cae-harness"
        if old_harness.exists():
            plan.retire_dirs.append(old_harness)
        old_fleet_evolve = skills_dir / "fleet-evolve"
        if old_fleet_evolve.exists():
            plan.retire_dirs.append(old_fleet_evolve)

        # 5. 分端写入规则、代理卡片、钩子与客户端配置
        rendered_rules = render.render_client_rules(rules_tpl, ctx)
        if client == "antigravity":
            plan.writes[root / "plugin.json"] = _read_repo_bytes(repo, "template/user-guard/plugin.json")
            plan.writes[root / "README.md"] = _read_repo_bytes(repo, "template/user-guard/README.md")
            for lname in ("LICENSE", "NOTICE"):
                lp = repo / lname
                if lp.is_file():
                    plan.writes[root / lname] = lp.read_bytes()
            logo = repo / "template/user-guard/assets/logo.svg"
            if logo.is_file():
                plan.writes[root / "assets/logo.svg"] = logo.read_bytes()
            rules_path = root / "rules/AGENTS.md"
            plan.writes[rules_path] = render.merge_managed_fence(_read_optional_text(rules_path), rendered_rules).encode("utf-8")
            for fname, text in render.render_agent_cards(agents_spec, ctx).items():
                plan.writes[root / "agents" / fname] = text.encode("utf-8")
            for rel, content in hook_map.items():
                plan.writes[root / "hooks" / rel] = content
            plan.writes[root / "hooks.json"] = (json.dumps(render.render_hooks_json("antigravity", py_exe, root), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            mcp_path = root.parent.parent / "mcp_config.json"
            if zotero_exe and root.parent.name == "plugins":
                merged_mcp = render.merge_agy_zotero_mcp(_read_optional_text(mcp_path), zotero_exe)
                if merged_mcp is not None:
                    plan.writes[mcp_path] = merged_mcp.encode("utf-8")
            if root.parent.name == "plugins":
                agy_cfg_path = root.parent.parent / "config.json"
                merged_agy_cfg = render.merge_agy_plugin_enabled(_read_optional_text(agy_cfg_path))
                if merged_agy_cfg is not None:
                    plan.writes[agy_cfg_path] = merged_agy_cfg.encode("utf-8")

        elif client == "codex":
            rules_path = root / "AGENTS.md"
            plan.writes[rules_path] = render.merge_managed_fence(_read_optional_text(rules_path), rendered_rules).encode("utf-8")
            for fname, text in render.render_agent_cards(agents_spec, ctx).items():
                plan.writes[root / "agents" / fname] = text.encode("utf-8")
            for rel, content in hook_map.items():
                plan.writes[root / "hooks" / rel] = content
            plan.writes[root / "hooks.json"] = (json.dumps(render.render_hooks_json("codex", py_exe, root), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            cfg_path = root / "config.toml"
            plan.writes[cfg_path] = render.merge_codex_config_toml(_read_optional_text(cfg_path), zotero_exe=zotero_exe).encode("utf-8")

        elif client == "claude":
            rules_path = root / "CLAUDE.md"
            plan.writes[rules_path] = render.merge_managed_fence(_read_optional_text(rules_path), rendered_rules).encode("utf-8")
            for fname, text in render.render_agent_cards(agents_spec, ctx).items():
                plan.writes[root / "agents" / fname] = text.encode("utf-8")
            for rel, content in hook_map.items():
                plan.writes[root / "hooks" / rel] = content
            settings_path = root / "settings.json"
            desired_hooks = render.render_hooks_json("claude", py_exe, root)
            plan.writes[settings_path] = render.merge_claude_settings_hooks(_read_optional_text(settings_path), desired_hooks).encode("utf-8")

        elif client == "dsh":
            rules_path = root / "AGENTS.md"
            plan.writes[rules_path] = render.merge_managed_fence(_read_optional_text(rules_path), rendered_rules).encode("utf-8")

        # 6. 登记旧受管钩子文件退役（升级时先备份再删除）
        if client in ("antigravity", "codex", "claude"):
            for rel in RETIRED_HOOK_FILES:
                cand = root / "hooks" / rel
                if cand.is_file():
                    plan.retire_files.append(cand)
            # 清理可能残留的独立 hooks.json（Claude 用 settings.json）
            if client == "claude" and (root / "hooks.json").is_file():
                plan.retire_files.append(root / "hooks.json")

    return plan


def _backup_root(sandbox: bool, first_target: Path) -> Path:
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    if sandbox:
        return Path(tempfile.gettempdir()) / "cae-runtime-sandbox-backups" / ts
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData/Local"))
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local/state"))
    return base / "cae-runtime" / "backups" / ts


def _rmtree_safe(path: Path) -> None:
    def _onexc(func: Any, fpath: str, _exc: BaseException) -> None:
        for _ in range(4):
            try:
                os.chmod(fpath, stat.S_IWRITE | stat.S_IREAD)
                func(fpath)
                return
            except OSError:
                time.sleep(0.08)
        func(fpath)

    shutil.rmtree(path, onexc=_onexc)


def apply_plan(plan: DeployPlan, *, dry_run: bool = False, sandbox: bool = False) -> dict[str, Any]:
    changed = 0
    skipped = 0
    migrated = 0
    retired = 0
    backup_dir: Path | None = None

    def ensure_backup(src: Path) -> None:
        nonlocal backup_dir
        if dry_run or not src.exists():
            return
        if backup_dir is None:
            anchor = next(iter(plan.writes.keys()), src)
            backup_dir = _backup_root(sandbox, anchor)
            backup_dir.mkdir(parents=True, exist_ok=True)
        rel = src.name
        dst = backup_dir / f"{abs(hash(str(src))) & 0xFFFFFFFF:08x}_{rel}"
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)

    # 先执行个人配置迁移，再写新文件，最后退役旧资产
    for src, dst in plan.migrations:
        migrated += 1
        if dry_run:
            print(f"[Dry-Run MIGRATE] {src} -> {dst}")
        else:
            core.atomic_write_bytes(dst, src.read_bytes(), reject_hardlink=True)

    for path, data in sorted(plan.writes.items()):
        existing = path.read_bytes() if path.is_file() else None
        if existing == data:
            skipped += 1
            continue
        changed += 1
        if dry_run:
            print(f"[Dry-Run WRITE] {path}")
        else:
            core.atomic_write_bytes(path, data, reject_hardlink=True)

    for fpath in plan.retire_files:
        if not fpath.is_file():
            continue
        retired += 1
        if dry_run:
            print(f"[Dry-Run RETIRE] {fpath}")
        else:
            ensure_backup(fpath)
            fpath.unlink(missing_ok=True)

    for dpath in plan.retire_dirs:
        if not dpath.is_dir():
            continue
        retired += 1
        if dry_run:
            print(f"[Dry-Run RETIRE DIR] {dpath}")
        else:
            ensure_backup(dpath)
            _rmtree_safe(dpath)

    for note in plan.preserved_notes:
        print(f"[*] {note}")

    return {
        "ok": True,
        "dry_run": dry_run,
        "written": changed,
        "unchanged": skipped,
        "migrated": migrated,
        "retired": retired,
        "backup_dir": str(backup_dir) if backup_dir else None,
        "preserved": plan.preserved_notes,
    }


def uninstall_clients(
    repo: Path,
    targets: ClientTargets,
    *,
    clients: list[str],
    dry_run: bool = False,
) -> dict[str, Any]:
    """精确移除本仓库受管文件与受管规则区段，保留区段外自定义规则与 fleet_profile.local.json。"""
    agents_spec = repo / "template/_shared/agents_spec.json"
    removed = 0

    def _rm_file(p: Path) -> None:
        nonlocal removed
        if not core.is_safe_local_path(p) or not p.is_file():
            return
        removed += 1
        if dry_run:
            print(f"[Dry-Run UNINSTALL] 移除 {p}")
        else:
            p.unlink(missing_ok=True)

    def _rm_tree_keep_local(d: Path) -> None:
        nonlocal removed
        if not core.is_safe_local_path(d) or not d.is_dir():
            return
        for f in sorted(d.rglob("*"), reverse=True):
            if f.is_file():
                if f.name == "fleet_profile.local.json" or f.name.endswith(_PRESERVED_LOCAL_SUFFIXES):
                    continue
                _rm_file(f)
            elif f.is_dir() and not dry_run and not any(f.iterdir()):
                f.rmdir()
        if not dry_run and d.is_dir() and not any(d.iterdir()):
            d.rmdir()

    for client in clients:
        root = getattr(targets, client)
        if not root.exists():
            continue
        for sname in ACTIVE_SKILLS:
            _rm_tree_keep_local(root / "skills" / sname)

        if client == "antigravity":
            for rel in ("plugin.json", "README.md", "LICENSE", "NOTICE", "hooks.json", "assets/logo.svg"):
                _rm_file(root / rel)
            rules_file = root / "rules/AGENTS.md"
            if core.is_safe_local_path(rules_file) and rules_file.is_file():
                stripped = render.strip_managed_fence(rules_file.read_text(encoding="utf-8-sig"))
                if stripped.strip():
                    if dry_run:
                        print(f"[Dry-Run UNINSTALL] 更新 {rules_file}")
                    else:
                        core.atomic_write_text(rules_file, stripped, reject_hardlink=True)
                else:
                    _rm_file(rules_file)
            for fname in render.render_agent_cards(agents_spec, "antigravity"):
                _rm_file(root / "agents" / fname)
            for rel in (*_hook_payloads(repo).keys(), *RETIRED_HOOK_FILES):
                _rm_file(root / "hooks" / rel)
            if root.parent.name == "plugins":
                agy_cfg_path = root.parent.parent / "config.json"
                if core.is_safe_local_path(agy_cfg_path) and agy_cfg_path.is_file():
                    updated_cfg = render.merge_agy_plugin_enabled(
                        agy_cfg_path.read_text(encoding="utf-8-sig"),
                        remove_only=True,
                    )
                    if updated_cfg is not None:
                        if json.loads(updated_cfg) == {}:
                            _rm_file(agy_cfg_path)
                        elif dry_run:
                            print(f"[Dry-Run UNINSTALL] 更新 {agy_cfg_path}")
                        else:
                            core.atomic_write_text(agy_cfg_path, updated_cfg, reject_hardlink=True)
            if not dry_run:
                for sub in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                    if sub.is_dir() and not any(sub.iterdir()):
                        sub.rmdir()
                if root.is_dir() and not any(root.iterdir()):
                    root.rmdir()

        elif client in ("codex", "claude", "dsh"):
            rules_file = root / ("CLAUDE.md" if client == "claude" else "AGENTS.md")
            if core.is_safe_local_path(rules_file) and rules_file.is_file():
                stripped = render.strip_managed_fence(rules_file.read_text(encoding="utf-8-sig"))
                if stripped.strip():
                    if dry_run:
                        print(f"[Dry-Run UNINSTALL] 更新 {rules_file}")
                    else:
                        core.atomic_write_text(rules_file, stripped, reject_hardlink=True)
                else:
                    _rm_file(rules_file)
            if client in ("codex", "claude"):
                for fname in render.render_agent_cards(agents_spec, client):
                    _rm_file(root / "agents" / fname)
                for rel in (*_hook_payloads(repo).keys(), *RETIRED_HOOK_FILES):
                    _rm_file(root / "hooks" / rel)
            if client == "codex":
                _rm_file(root / "hooks.json")
            if client == "claude":
                sp = root / "settings.json"
                if core.is_safe_local_path(sp) and sp.is_file():
                    updated = render.merge_claude_settings_hooks(sp.read_text(encoding="utf-8-sig"), {}, remove_only=True)
                    if not dry_run:
                        core.atomic_write_text(sp, updated, reject_hardlink=True)
            if not dry_run:
                for sub in ("hooks/_lib", "hooks", "agents", "skills"):
                    d = root / sub
                    if d.is_dir() and not any(d.iterdir()):
                        d.rmdir()

    return {"ok": True, "dry_run": dry_run, "removed": removed}


def audit_upgrade(
    repo: Path,
    targets: ClientTargets,
    *,
    clients: list[str] | None = None,
    python_exe: str = "",
    no_zotero: bool = True,
) -> dict[str, Any]:
    """只读一致性核对：零写入检查四客户端受管文件是否与当前源码一致。"""
    selected = clients or list(ALL_CLIENTS)
    report: dict[str, Any] = {}
    all_aligned = True

    for client in selected:
        plan = build_install_plan(repo, targets, clients=[client], python_exe=python_exe, no_zotero=no_zotero)
        drift: list[str] = []
        missing: list[str] = []
        for path, expected in sorted(plan.writes.items()):
            if not path.is_file():
                missing.append(str(path))
            elif path.read_bytes() != expected:
                drift.append(str(path))
        legacy = [str(p) for p in (*plan.retire_files, *plan.retire_dirs) if p.exists()]
        aligned = not (drift or missing or legacy)
        if not aligned:
            all_aligned = False
        report[client] = {
            "installed_root": str(getattr(targets, client)),
            "aligned": aligned,
            "drift_files": drift,
            "missing_files": missing,
            "legacy_files": legacy,
        }

    report["summary"] = {
        "evaluated_clients": selected,
        "all_aligned": all_aligned,
    }
    return report

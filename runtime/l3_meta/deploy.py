# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""四客户端原子分发、旧受管资产平滑退役、个人配置迁移保护与只读一致性核对。"""

from __future__ import annotations

import datetime
import json
import os
import stat
import sys
import tempfile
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
    "references/layer0-logic-and-grammar.md",
    "references/layer1-math-and-computation.md",
    "references/layer2e-observation-and-comparison.md",
    "references/layer2h-optional-hypotheses.md",
)
# V6.1.3 分发清单。旧目录仍可含课题扩充文件，只删除清单内的文件并尝试移除空目录。
_RETIRED_SKILL_FILES = (
    "cae-axioms/scripts/_axiom_lib/KernelAudit.lean",
    "cae-axioms/scripts/_axiom_lib/__init__.py",
    "cae-axioms/scripts/_axiom_lib/case.py",
    "cae-axioms/scripts/_axiom_lib/contract.py",
    "cae-axioms/scripts/_axiom_lib/evidence.py",
    "cae-axioms/scripts/_axiom_lib/faithfulness_packet.py",
    "cae-axioms/scripts/_axiom_lib/finite_model.py",
    "cae-axioms/scripts/_axiom_lib/lean_gate.py",
    "cae-axioms/scripts/_axiom_lib/portfolio.py",
    "cae-axioms/scripts/_axiom_lib/replay.py",
    "cae-axioms/scripts/_axiom_lib/rules.py",
    "cae-axioms/scripts/_axiom_lib/sequent_ast.py",
    "cae-axioms/scripts/_axiom_lib/sequent_kernel.py",
    "cae-axioms/scripts/_axiom_lib/sequent_lean_proof.py",
    "cae-axioms/scripts/_axiom_lib/sequent_result.py",
    "cae-axioms/scripts/_axiom_lib/uguard_core.py",
    "cae-harness/SKILL.md",
    "cae-harness/fleet_profile.json",
    "cae-harness/scripts/_harness/__init__.py",
    "cae-harness/scripts/_harness/_uguard.py",
    "cae-harness/scripts/_harness/catalog.py",
    "cae-harness/scripts/_harness/client_binary.py",
    "cae-harness/scripts/_harness/config.py",
    "cae-harness/scripts/_harness/grounding.py",
    "cae-harness/scripts/_harness/upstream_audit.py",
    "cae-harness/scripts/cae_harness.py",
    "cae-harness/scripts/coverage_gate.py",
    "cae-harness/scripts/packet_review.py",
    "cae-harness/scripts/peer_agent.py",
    "cae-harness/scripts/release_gate.py",
    "cae-harness/scripts/release_privacy.py",
    "fleet-evolve/SKILL.md",
    "fleet-evolve/scripts/archive_tsa.py",
    "fleet-evolve/scripts/fleet_scan.py",
    "fleet-evolve/scripts/fleet_state.py",
    "fleet-evolve/scripts/release_audit.py",
    "fleet-evolve/scripts/release_evidence.py",
    "fleet-evolve/scripts/surface_inventory.py",
    "fleet-evolve/scripts/surface_releases.py",
)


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
    observed: dict[Path, bytes | None] = field(default_factory=dict)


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
            if ".local." not in f.name:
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
            if ".local." not in f.name:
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


def _read_file(path: Path) -> bytes | None:
    if not core.is_safe_local_path(path):
        raise ValueError(f"受管路径含有链接或无效目录: {path}")
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise ValueError(f"受管目标必须是独立的普通文件: {path}")
    return path.read_bytes()


def _config_text(plan: DeployPlan, path: Path) -> str | None:
    raw = _read_file(path)
    plan.observed[path] = raw
    return None if raw is None else raw.decode("utf-8-sig")


def _config_write(plan: DeployPlan, path: Path, text: str) -> None:
    original = plan.observed.get(path) or b""
    bom = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    if b"\r\n" in original and "\r\n" not in text:
        text = text.replace("\n", "\r\n")
    plan.writes[path] = bom + text.encode("utf-8")


def _rules(plan: DeployPlan, path: Path, block: str | None) -> None:
    original = _read_file(path)
    plan.observed[path] = original
    text = (original or b"").decode("utf-8")
    if block is not None:
        plan.writes[path] = render.merge_managed_fence(text, block).encode("utf-8")
        return
    stripped = render.strip_managed_fence(text)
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
    result = render.merge_settings_hooks(raw, desired or {}, remove_only=desired is None,
                                         hooks_dir=root / "hooks", section=section)
    if desired is None and raw == result:
        return
    if desired is None and path.name == "hooks.json" and not json.loads(result):
        plan.retire_files.append(path)
    else:
        _config_write(plan, path, result)


def _retire_legacy(plan: DeployPlan, root: Path, client: str, runtime_only: bool) -> None:
    skills = root / "skills"
    if client == "claude" and (root / "hooks.json").is_file():
        _hooks(plan, root, client, None, standalone=True)
    paths = [skills / s for s in _RETIRED_SKILL_FILES
             if not (runtime_only and s.startswith("cae-axioms/"))]
    if not runtime_only:
        paths.extend(skills / "cae-axioms" / s for s in RETIRED_AXIOM_FILES)
    if client != "dsh":
        paths.extend(root / "hooks" / s for s in RETIRED_HOOK_FILES)
    for path in paths:
        if path.is_file():
            plan.retire_files.append(path)
    for name in ("cae-harness", "fleet-evolve", "cae-axioms/scripts/_axiom_lib"):
        if name.startswith("cae-axioms/") and runtime_only:
            continue
        directory = skills / name
        if directory.is_dir() and (any(directory in p.parents for p in plan.retire_files)
                                   or not any(directory.iterdir())):
            plan.retire_dirs.append(directory)


def _validate_roots(targets: ClientTargets, clients: list[str]) -> None:
    roots: list[Path] = []
    for client in clients:
        root = getattr(targets, client).absolute()
        if not core.is_safe_local_path(root) or (root.exists() and not root.is_dir()):
            raise ValueError(f"客户端配置目录无效: {root}")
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

        # 3. 旧资产仅按历史分发清单处理，保留未登记的个人文件。
        _retire_legacy(plan, root, client, runtime_only)
        if old_local.is_file() and (not new_local.exists() or _read_file(old_local) == _read_file(new_local)):
            plan.retire_files.append(old_local)
            if old_local.parent not in plan.retire_dirs:
                plan.retire_dirs.append(old_local.parent)
        elif old_local.is_file():
            plan.preserved_notes.append(f"新旧个人配置不同，保留两份供核对: {old_local}")
        for sname in skills:
            skill = skills_dir / sname
            if skill.is_dir() and core.is_safe_local_path(skill):
                for extra in sorted(skill.rglob("*.local.*")):
                    if extra.is_file() and extra != new_local:
                        plan.preserved_notes.append(f"保留本机私有扩展: {extra}")

        # 4. 规则区段与事件钩子采用同一套安装和卸载判据。
        rules_name = {"antigravity": "rules/AGENTS.md", "claude": "CLAUDE.md"}.get(client, "AGENTS.md")
        _rules(plan, root / rules_name, render.render_client_rules(rules_tpl, ctx))
        if client != "dsh":
            for fname, text in render.render_agent_cards(agents_spec, ctx).items():
                plan.writes[root / "agents" / fname] = text.encode("utf-8")
            for rel, content in hook_map.items():
                plan.writes[root / "hooks" / rel] = content
            _hooks(plan, root, client, render.render_hooks_json(client, py_exe, root))
        if client == "antigravity":
            for name in ("plugin.json", "README.md", "assets/logo.svg"):
                plan.writes[root / name] = _read_repo_bytes(repo, f"template/user-guard/{name}")
            for name in ("LICENSE", "NOTICE"):
                plan.writes[root / name] = _read_repo_bytes(repo, name)
            if root.parent.name == "plugins":
                mcp = root.parent.parent / "mcp_config.json"
                if zotero_exe:
                    merged = render.merge_agy_zotero_mcp(_config_text(plan, mcp), zotero_exe)
                    if merged is not None:
                        _config_write(plan, mcp, merged)
                config = root.parent.parent / "config.json"
                enabled = render.merge_agy_plugin_enabled(_config_text(plan, config))
                if enabled is not None:
                    _config_write(plan, config, enabled)
        elif client == "codex":
            cfg = root / "config.toml"
            _config_write(plan, cfg, render.merge_codex_config_toml(_config_text(plan, cfg), zotero_exe=zotero_exe))

    return plan


def _backup_root(sandbox: bool) -> Path:
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    if sandbox:
        base = Path(tempfile.gettempdir()) / "cae-runtime-sandbox-backups"
    else:
        state = (Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData/Local"))
                 if os.name == "nt" else Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local/state")))
        base = state / "cae-runtime" / "backups"
    if not core.is_safe_local_path(base):
        raise ValueError("备份目录包含无效路径")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=ts + "_", dir=base))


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
                    path.unlink()
                else:
                    core.atomic_write_bytes(path, before, reject_hardlink=True)
            except (OSError, ValueError):
                failed.append(str(path))
        _prune_empty(self.created_dirs)
        if failed:
            raise RuntimeError(f"部分文件无法自动恢复，请按备份清单核对: {failed}")


def _prune_empty(directories: set[Path]) -> None:
    for d in sorted(directories, key=lambda p: len(p.parts), reverse=True):
        if not core.is_safe_local_path(d):
            continue
        try:
            d.rmdir()
        except OSError:
            # 用户文件、会话状态或并发写入使目录非空时保留目录。
            continue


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
                path.unlink()
            else:
                for parent in path.parents:
                    if parent.exists():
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
            if dpath.is_dir():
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
    payloads = _skill_payloads(repo, RUNTIME_SKILLS if runtime_only else ACTIVE_SKILLS)
    agents_spec = repo / "template/_shared/agents_spec.json"
    for client in clients:
        root = getattr(targets, client)
        if not root.exists():
            continue
        files = [root / "skills" / name / rel for name, entries in payloads.items() for rel in entries]
        rules_name = {"antigravity": "rules/AGENTS.md", "claude": "CLAUDE.md"}.get(client, "AGENTS.md")
        _rules(plan, root / rules_name, None)
        _retire_legacy(plan, root, client, runtime_only)
        if client != "dsh":
            _hooks(plan, root, client, None)
            files.extend(root / "agents" / name for name in render.render_agent_cards(agents_spec, client))
            files.extend(root / "hooks" / rel for rel in _hook_payloads(repo))
        if client == "antigravity":
            files.extend(root / rel for rel in ("plugin.json", "README.md", "LICENSE", "NOTICE", "assets/logo.svg"))
            if root.parent.name == "plugins":
                cfg = root.parent.parent / "config.json"
                updated = render.merge_agy_plugin_enabled(_config_text(plan, cfg), remove_only=True)
                if updated is not None:
                    if json.loads(updated):
                        _config_write(plan, cfg, updated)
                    else:
                        plan.retire_files.append(cfg)
            plan.retire_dirs.extend((root / "rules", root))
        plan.retire_files.extend(p for p in files if p.is_file())
        plan.retire_dirs.extend({d for p in files for d in p.parents if root in d.parents})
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
    """只读一致性核对：零写入检查四客户端受管文件是否与当前源码一致。"""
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
        legacy = [str(p) for p in plan.retire_files if p.is_file()]
        legacy += [str(p) for p in plan.retire_dirs if p.exists()]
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
        "runtime_only": runtime_only,
        "all_aligned": all_aligned,
    }
    return report

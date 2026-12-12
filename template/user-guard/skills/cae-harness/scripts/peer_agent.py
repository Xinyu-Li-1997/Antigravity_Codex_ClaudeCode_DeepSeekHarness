#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""四端对称互调薄驱动 (peer_agent.py)。

提供单一纯标准库实现的 Antigravity、Codex、Claude Code 与 DeepSeek Harness 跨端对等调用驱动：
1. 真实账号登录态保护 (Zero-Fake-Home / No-Bare)：严禁伪造临时配置目录，保持系统级认证；
2. 四端原生 CLI 参数装配与读写沙箱边界；
3. 标准输入 (stdin) 写入与即时发送 EOF (stdin.close) 解耦；
4. 进程树级联终止 (Windows taskkill / POSIX killpg) 杜绝孤儿进程；
5. 原子结构化完工回执 (subagent_receipts/*.json, <= 2 KB)。
"""

from __future__ import annotations

import argparse
from collections import deque
import contextlib
import datetime
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


# ─────────────────────────────────────────────────────────────────────────────
# 常量定义与规范
# ─────────────────────────────────────────────────────────────────────────────

SUPPORTED_TARGETS = frozenset({"agy", "antigravity", "codex", "claude", "dsh", "deepseek"})

RECEIPT_SCHEMA_VERSION = 1
RECEIPT_MAX_BYTES = 2048


def canonical_target_name(target: str) -> str:
    """归一化目标代理端名称。"""
    t = target.strip().lower()
    if t in ("agy", "antigravity"):
        return "agy"
    if t in ("dsh", "deepseek"):
        return "dsh"
    if t in ("codex", "claude"):
        return t
    raise ValueError(f"不支持的目标代理端: {target} (有效值: agy, codex, claude, dsh)")


def resolve_target_binary(canon: str) -> str:
    """与巡检和模型发现共用本机 CLI 选择规则。"""
    from _harness.client_binary import resolve_client_binary
    choice = resolve_client_binary(canon)
    if not choice.get("path"):
        raise FileNotFoundError(f"客户端 {canon} 未找到可用的本机版本 ({choice['status']})")
    if choice["status"] == "partial":
        print(f"{canon} 的部分候选版本无法核实，仅从已核实的版本中选择。", file=sys.stderr)
    return choice["path"]


# ─────────────────────────────────────────────────────────────────────────────
# 模型模糊匹配与预设模式
# ─────────────────────────────────────────────────────────────────────────────

PRESETS: Dict[str, Tuple[bool, bool, bool]] = {
    # preset: (headless, readonly, skills)
    "review": (True, True, True),
    "clean": (True, True, False),
    "work": (True, False, True),
    "interactive": (False, False, True),
}


def apply_invocation_preset(
    preset: str,
    headless: Optional[bool] = None,
    readonly: Optional[bool] = None,
    skills: Optional[bool] = None,
) -> Tuple[bool, bool, bool]:
    """解析 --preset 预设并允许单开关显式覆盖。

    Args:
        preset: "review" | "clean" | "work" | "interactive"
        headless, readonly, skills: 显式覆盖开关 (None 表示未手动指定，采用预设默认)

    Returns:
        (effective_headless, effective_readonly, effective_skills)
    """
    p = (preset or "review").strip().lower()
    if p not in PRESETS:
        p = "review"
    p_headless, p_readonly, p_skills = PRESETS[p]
    eff_headless = p_headless if headless is None else bool(headless)
    eff_readonly = p_readonly if readonly is None else bool(readonly)
    eff_skills = p_skills if skills is None else bool(skills)
    return eff_headless, eff_readonly, eff_skills


def _deep_merge_dict(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge_dict(merged[k], v)
        else:
            merged[k] = v
    return merged


def _load_merged_fleet_profile() -> Dict[str, Any]:
    """加载 fleet_profile.json 并叠加同级或环境变量指定的 fleet_profile.local.json。"""
    env_main = os.environ.get("CAE_FLEET_PROFILE", "").strip()
    env_local = os.environ.get("CAE_FLEET_PROFILE_LOCAL", "").strip()
    cur_file = Path(__file__).resolve()
    candidates = [Path(env_main)] if env_main else [
        cur_file.parent.parent / "fleet_profile.json",
        cur_file.parent.parent.parent / "cae-harness" / "fleet_profile.json",
    ]
    base_doc: Dict[str, Any] = {}
    chosen_main: Optional[Path] = None
    for cand in candidates:
        if cand.is_file():
            try:
                loaded = json.loads(cand.read_text(encoding="utf-8-sig"))
                if isinstance(loaded, dict):
                    base_doc = loaded
                    chosen_main = cand
            except Exception:
                pass
            break

    local_path = Path(env_local) if env_local else (
        chosen_main.with_name("fleet_profile.local.json") if chosen_main else None
    )
    if local_path and local_path.is_file():
        try:
            local_doc = json.loads(local_path.read_text(encoding="utf-8-sig"))
            if isinstance(local_doc, dict):
                base_doc = _deep_merge_dict(base_doc, local_doc)
        except Exception:
            pass
    return base_doc


def _extract_version_tuple(slug: str) -> Tuple[int, ...]:
    match = re.search(r"\d+(?:[.-]\d+)*", slug)
    return tuple(map(int, re.split(r"[.-]", match[0]))) if match else (0,)


def _read_catalog(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _levels(item: dict) -> list:
    raw = item.get("supported_reasoning_levels") or item.get("supported_efforts")
    return raw if isinstance(raw, list) else []


def _effort_choices(entries: Sequence) -> Tuple[List[str], List[str]]:
    """目录声明的全部挡位可显式选择，委派和持续工作档排除在自动选择之外。"""
    supported = []
    explicit_only = {"ultra", "persistent"}
    for entry in entries:
        name = entry.get("effort") if isinstance(entry, dict) else entry
        if not isinstance(name, str) or not name.strip():
            continue
        name = name.strip().lower()
        if name not in supported:
            supported.append(name)
        if isinstance(entry, dict) and "delegation" in str(entry.get("description", "")).lower():
            explicit_only.add(name)
    return supported, [name for name in supported if name not in explicit_only]


def _best_non_ultra_effort(supported: Sequence[str], fallback: str = "") -> str:
    """跨端自动选挡不得继承只适合显式请求的长时推理模式。"""
    rank = ("max", "xhigh", "high", "medium", "low", "minimal", "off")
    if supported:
        return next((value for value in rank if value in supported), "")
    return fallback if fallback in rank else ""


def _load_fleet_models(canon: str) -> Tuple[dict, dict, List[str], dict]:
    """汇集候选，始终将本地目录、配置声明和用户显式请求分开。"""
    profile = _load_merged_fleet_profile()
    home = Path.home()
    rules = profile.get("client_catalog_rules", {}).get(canon, {})
    native = profile.get("native_agent_profiles", {}).get("antigravity" if canon == "agy" else canon, {})
    matrix = profile.get("subscription_matrix", {})
    family_order = [native.get("main_model_family"), *rules.get("family_priority", []),
                    *rules.get("deep_tags", []), *rules.get("workhorse_families", [])]
    families = list(dict.fromkeys(f.lower() for f in family_order if isinstance(f, str) and f))
    aliases = {key.strip().casefold(): val.strip() for key, val in rules.get("alias_map", {}).items()
               if isinstance(val, str) and val.strip()}
    fast = set(rules.get("fast_tags", []))
    retiring = [re.compile(pat, re.I) for pat in profile.get("excluded_or_retiring", {}).get(
        "agy_retiring_patterns", [])] if canon == "agy" else []
    catalog = {}
    meta = {
        "prefer_latest": rules.get("prefer_latest") is True,
        "cache_present": False, "active": "", "blocked_auto": set(rules.get("blocked_auto_tokens", [])),
        "disabled": set(), "declared": set(), "manual_only": set(),
        "default_model": str(rules.get("default_model") or "").casefold(),
        "agent_enabled": matrix.get("agents", {}).get(canon, {}).get("enabled", True) is not False,
    }

    def register(slug, source="profile", *, display="", levels=(), light=False, card="", active=False):
        if not isinstance(slug, str) or not slug.strip():
            return
        slug = slug.strip()
        key = slug.casefold()
        if any(rx.search(slug) for rx in retiring):
            meta["disabled"].add(key)
            return
        if source == "profile":
            meta["declared"].add(key)
        tokens = set(re.findall("[a-z0-9]+", key))
        item = catalog.setdefault(key, {"slug": slug, "source": source, "levels": [],
                                        "light": False, "display": slug})
        if source == "catalog_cache" or item["source"] != "catalog_cache":
            item.update(slug=slug, source=source)
            if display:
                item["display"] = display
            if levels:
                item["levels"], item["automatic_levels"] = _effort_choices(levels)
        item["light"] |= bool(light or tokens & fast)
        if active:
            meta["active"] = key
        if card:
            if source == "provider_card":
                aliases[card.casefold()] = slug
            else:
                aliases.setdefault(card.casefold(), slug)

    for model in rules.get("builtin_models", []):
        if isinstance(model, dict):
            register(model.get("slug"), display=model.get("display_name"), levels=_levels(model),
                     light=model.get("slug") == rules.get("fast_model"))
    for slug, model in matrix.get("models", {}).items():
        if not isinstance(model, dict) or model.get("agent") != canon:
            continue
        if model.get("enabled") is False:
            meta["disabled"].add(slug.casefold())
            continue
        if model.get("deprecated") or model.get("retired") or model.get("auto_select") is False:
            meta["manual_only"].add(slug.casefold())
        register(slug, levels=_levels(model), light=model.get("lightweight"), card=model.get("card"))
    for key in ("default_model", "router_primary_model"):
        if rules.get(key):
            register(rules[key], active=True)

    if canon == "codex":
        directory = Path(os.getenv("CODEX_HOME") or home / ".codex").expanduser()
        cache = directory / "models_cache.json"
        meta["cache_present"] = cache.is_file()
        for model in _read_catalog(cache).get("models", []) or []:
            if not isinstance(model, dict) or not isinstance(model.get("slug"), str):
                continue
            if model.get("visibility") == "hide" or model.get("enabled") is False:
                meta["disabled"].add(model["slug"].casefold())
                continue
            if model.get("deprecated") or model.get("retired") or model.get("reserved"):
                meta["manual_only"].add(model["slug"].casefold())
            register(model["slug"], "catalog_cache", display=model.get("display_name"), levels=_levels(model))
        try:
            import tomllib
            with (directory / "config.toml").open("rb") as fp:
                config = tomllib.load(fp)
            register(config.get("model"), "client_config", active=True)
        except (OSError, ValueError):
            pass

    elif canon == "agy":
        root = home / ".gemini"
        for path in (root / "antigravity-cli/cache/cae_models_cache.json",
                     root / "antigravity/cache/cae_models_cache.json", root / "cache/cae_models_cache.json",
                     root / "antigravity/models_cache.json", root / "models_cache.json",
                     root / "cae_usage_cache.json"):
            if not path.is_file():
                continue
            models = _read_catalog(path).get("models")
            if not isinstance(models, list):
                continue
            meta["cache_present"] = True
            grouped = {}
            for model in models:
                if isinstance(model, str):
                    model = {"slug": model}
                if not isinstance(model, dict) or not isinstance(model.get("slug"), str):
                    continue
                slug = model["slug"]
                if model.get("visibility") == "hide" or model.get("enabled") is False:
                    meta["disabled"].add(slug.casefold())
                    continue
                base, _, tier = slug.rpartition("-")
                if base and tier in ("low", "medium", "high", "xhigh", "max", "off"):
                    grouped.setdefault(base, []).append(tier)
                else:
                    grouped.setdefault(slug, []).extend(_levels(model))
            for base, tiers in grouped.items():
                register(base, "catalog_cache", levels=tiers)
            break

    elif canon == "claude":
        def claude_models(doc, source, active, card=""):
            env = doc.get("env") or {}
            if not isinstance(env, dict):
                return
            primary = env.get("ANTHROPIC_MODEL") or doc.get("model") or doc.get("primaryModel")
            register(primary, source, card=card, active=active)
            if active:
                for name, slug in env.items():
                    alias = re.fullmatch(r"ANTHROPIC_DEFAULT_(\w+)_MODEL", name)
                    if alias and isinstance(slug, str) and slug.strip():
                        aliases[alias[1].casefold()] = slug.strip()
                        register(slug, source)

        db = home / ".cc-switch/cc-switch.db"
        if db.is_file():
            try:
                with contextlib.closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro",
                                                       uri=True, timeout=2)) as con:
                    cols = {c[1] for c in con.execute("PRAGMA table_info(providers)")}
                    current = "is_current" if "is_current" in cols else "0"
                    sql = f"SELECT name, settings_config, {current} FROM providers WHERE app_type IN ('claude','all')"
                    for name, settings, selected in con.execute(sql):
                        try:
                            doc = json.loads(settings)
                        except (TypeError, ValueError, RecursionError):
                            continue
                        if isinstance(doc, dict):
                            claude_models(doc, "provider_card", bool(selected), str(name or ""))
            except (sqlite3.Error, OSError):
                pass
        directory = Path(os.getenv("CLAUDE_CONFIG_DIR") or home / ".claude").expanduser()
        claude_models(_read_catalog(directory / "settings.json"), "client_config", True)

    elif canon == "dsh":
        directory = Path(os.getenv("DSH_HOME") or home / ".dsh").expanduser()
        settings = _read_catalog(directory / "config.json")
        model = os.getenv("DSH_MODEL") or settings.get("model")
        if model:
            register(model, "client_config", active=True)

    for key, item in catalog.items():
        if canon == "claude":
            # 兼容服务的模型名和计费卡片无法证明该模型支持 Claude 的推理挡位。
            # 没有供应商声明时交由客户端处理，仅透传用户明确请求的挡位。
            default = ""
        elif canon == "dsh" and key == str(rules.get("default_model") or "").casefold():
            default = native.get("main_tier") or "max"
        elif item["light"]:
            default = "low"
        elif canon == "agy":
            is_code = any(tag in key for tag in rules.get("code_families", []))
            default = (native.get("coding_agent_tier") or "xhigh") if is_code else (native.get("main_tier") or "high")
        else:
            default = "max"
        if item["levels"] and default not in item["automatic_levels"]:
            default = _best_non_ultra_effort(item["automatic_levels"])
        item["effort"] = _best_non_ultra_effort((), default)
    return catalog, aliases, families, meta


def _resolve_request(canon: str, query: str, effort: str = "", *, allow_default: bool = True,
                     for_launch: bool = False) -> Tuple[str, str, str]:
    """返回传给 CLI 的标识、挡位及其来源。未确认的候选不充作当前端目录。"""
    raw = (query or "").strip()
    norm = raw.casefold()
    catalog, aliases, families, meta = _load_fleet_models(canon)
    if not meta["agent_enabled"]:
        raise ValueError("被请求的客户端已在订阅配置中停用")
    if effort and not re.fullmatch(r"[a-zA-Z0-9_-]+", effort):
        raise ValueError("无效的推理挡位")
    active = meta["active"]
    has_cache = meta["cache_present"]
    if not raw:
        prefer = allow_default and meta["prefer_latest"]
        if prefer and (has_cache or (canon == "claude" and active and
                                     catalog[active]["source"] in {"client_config", "provider_card"})):
            norm = "latest"
        else:
            levels = catalog.get(active, {}).get("levels", [])
            if effort and levels and effort not in levels:
                raise ValueError(f"客户端默认模型未声明支持 {effort} 挡位")
            if not effort and canon == "codex":
                effort = catalog[active]["effort"] if levels else "max"
                if not effort:
                    raise ValueError("默认模型没有可自动选择的普通推理挡位")
            return "", effort, "client_default_unverified"

    stripped = re.sub(r"^(?:codex|agy|antigravity|claude|cc|dsh|deepseek)[-_:\s]*", "", norm)
    latest = stripped in {"最新", "latest", "newest"}
    highest = stripped in {"最高", "highest", "max", "best", "top"}
    auto = latest or highest
    disabled = meta["disabled"]
    if norm in disabled:
        raise ValueError(f"本端目录或配置已停用 {raw}")
    if canon == "agy":
        base, _, tier = norm.rpartition("-")
        if base in catalog and tier in ("low", "medium", "high", "xhigh", "max", "off"):
            if effort and tier != effort:
                raise ValueError("模型名中的挡位与 --effort 不一致")
            norm, effort = base, tier

    def admitted(key):
        if key in disabled or key in meta["manual_only"]:
            return False
        tokens = set(re.findall("[a-z0-9]+", key))
        return not tokens.intersection(meta["blocked_auto"] | {
            "ultra", "persistent", "retired", "deprecated", "reserve", "reserved"})

    def score(key):
        item = catalog[key]
        preferred = canon in ("claude", "dsh") and key == (
            meta["default_model"] if latest and canon == "dsh" else active)
        family = next((len(families) - i for i, f in enumerate(families)
                       if f in re.findall("[a-z0-9]+", key)), 0)
        version = _extract_version_tuple(key)
        priority = (version, family) if latest else (family, version)
        return preferred, not item["light"], priority, -len(key)

    if auto:
        keys = [key for key in catalog if admitted(key)]
        if has_cache and highest:
            keys = [key for key in keys if catalog[key]["source"] == "catalog_cache"]
        if canon == "claude":
            keys = [key for key in keys if key == active or not active and catalog[key]["source"] == "profile"]
        if not keys:
            raise ValueError("未找到符合要求的模型候选")
        key = max(keys, key=score)
        if latest and has_cache and meta["declared"]:
            declared = max(meta["declared"] - meta["manual_only"], key=score, default=None)
            if declared in disabled and score(declared) > score(key):
                raise ValueError(f"画像声明的最新模型 {declared} 在本端不可用")
    else:
        key = next((k for k, v in catalog.items() if norm == k or norm == v["display"].casefold()), "")
        if not key:
            key = aliases.get(norm, "").casefold()
        if not key and not (re.search(r"\d", norm) and
                            norm.startswith(("gpt-", "gemini-", "claude-", "deepseek-"))):
            words = set(re.findall(r"[a-z]{2,}", stripped)) - {"model", "gpt", "gemini"}
            numbers = _extract_version_tuple(stripped)
            matches = [k for k in catalog if admitted(k)
                       and (words or numbers != (0,))
                       and words.issubset(set(re.findall(r"[a-z]{2,}", k)))
                       and (numbers == (0,) or _extract_version_tuple(k) == numbers)]
            if matches:
                key = max(matches, key=score)
    if key in disabled:
        raise ValueError(f"本端目录或配置已停用 {key}")
    if not key or key not in catalog:
        # 新模型名及 CLI 原生别名只按原文提交，禁用子串降级。
        return aliases.get(norm, raw), effort, "unverified_request"
    item = catalog[key]
    source = item["source"]
    if has_cache and source != "catalog_cache":
        raise ValueError(f"本端目录未确认 {item['slug']}，请核对模型缓存，不自动降级")
    if for_launch and canon == "codex" and source != "catalog_cache":
        raise ValueError(f"未找到可核实 {item['slug']} 的本端模型目录，请先刷新目录")
    if for_launch and canon == "claude" and source == "provider_card" and key != active:
        raise ValueError("请求的供应商卡片未激活，请核实当前 Claude 供应商")
    if effort and item["levels"] and effort not in item["levels"]:
        raise ValueError(f"{item['slug']} 的已知挡位不包含 {effort}")
    effort = effort or item["effort"]
    if not effort and item["levels"] and for_launch:
        raise ValueError("本端目录没有可自动选择的普通推理挡位")
    return item["slug"], effort, source


def resolve_fuzzy_model(target: str, query: str) -> Tuple[str, str]:
    """兼容原有双值接口。显式型号优先，未收录的原生标识原样保留。"""
    if not (query or "").strip():
        return "", ""
    slug, effort, _ = _resolve_request(canonical_target_name(target), query)
    return slug, effort


# ─────────────────────────────────────────────────────────────────────────────
# 进程树跨平台级联终止
# ─────────────────────────────────────────────────────────────────────────────

def terminate_process_tree(pid: int) -> None:
    """跨平台干净级联终止子进程树，杜绝游离孤儿进程。"""
    if not isinstance(pid, int) or pid <= 0:
        return
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass
    else:
        try:
            pgid = os.getpgid(pid)
            if pgid == pid:
                os.killpg(pgid, signal.SIGTERM)
            else:
                os.kill(pid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            try:
                os.kill(pid, signal.SIGTERM)
            except (OSError, ProcessLookupError):
                pass


def _terminate_and_wait(proc):
    """超时后等待回收，忽略正常终止信号的子树由独立进程组兜底。"""
    terminate_process_tree(proc.pid)
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    if os.name == "posix" and proc.pid != os.getpgrp():
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)


def kill_process_tree(pid: int) -> None:
    """强制终止子进程树别名。"""
    terminate_process_tree(pid)


# ─────────────────────────────────────────────────────────────────────────────
# CLI 参数装配器 (契约装配，零伪造配置目录)
# ─────────────────────────────────────────────────────────────────────────────

def build_command(
    target: str,
    prompt: str = "",
    *,
    model: str = "",
    effort: str = "",
    headed: bool = False,
    skills: bool = True,
    readonly: bool = True,
    resume: str = "",
    cwd: str = ".",
    timeout: float = 0,
) -> List[str]:
    """依据目标客户端原生规范装配子进程启动命令。"""
    canon = canonical_target_name(target)
    cmd: List[str] = []

    if canon == "agy":
        cmd.append("agy")
        if headed:
            cmd.append("-i")
            if not skills:
                cmd.append("--disable-slash-commands")
            cmd.extend(["--mode", "plan", "--sandbox"] if readonly else ["--mode", "accept-edits"])
            if model:
                cmd.extend(["--model", model])
            if effort:
                cmd.extend(["--effort", effort])
            if resume:
                cmd.extend(["--resume", resume])
            if prompt:
                cmd.append(prompt)
        else:
            timeout_str = f"{int(timeout)}s" if timeout > 0 else "0s"
            cmd.extend([
                "-p",
                "--input-format", "stream-json",
                "--output-format", "stream-json",
                "--print-timeout", timeout_str,
            ])
            if not skills:
                cmd.append("--disable-slash-commands")
            if readonly:
                cmd.extend(["--mode", "plan", "--sandbox"])
            else:
                cmd.extend(["--mode", "accept-edits"])
            if model:
                cmd.extend(["--model", model])
            if effort:
                cmd.extend(["--effort", effort])
            if resume:
                cmd.extend(["--resume", resume])

    elif canon == "codex":
        cmd.append("codex")
        if headed:
            cmd.extend(["-C", str(cwd), "-s", "read-only" if readonly else "workspace-write"])
            if not skills:
                cmd.extend(["--enable", "skip_host_skill_discovery"])
            if model:
                cmd.extend(["-m", model])
            if effort:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            if prompt:
                cmd.append(prompt)
        else:
            cmd.extend(["exec", "--json"])
            cmd.extend(["-s", "read-only" if readonly else "workspace-write"])
            cmd.extend(["-c", 'approval_policy="never"'])
            cmd.append("--skip-git-repo-check")
            cmd.extend(["-C", str(cwd)])
            if effort:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            if model:
                cmd.extend(["-m", model])
            if not skills:
                cmd.extend(["--enable", "skip_host_skill_discovery"])
            if resume:
                cmd.extend(["resume", resume])
            else:
                cmd.append("--ephemeral")

    elif canon == "claude":
        cmd.append("claude")
        if headed:
            cmd.append("--desktop")
        else:
            # 铁律：严禁添加 --bare，否则切断系统 Keychain/OAuth 登录态
            cmd.extend(["-p", "--output-format", "stream-json", "--verbose"])
            if not skills:
                cmd.append("--disable-slash-commands")
            if readonly:
                cmd.extend(["--permission-mode", "dontAsk", "--tools", "Read,Grep,Glob"])
            else:
                cmd.extend(["--permission-mode", "acceptEdits"])
            if model:
                cmd.extend(["--model", model])
            if effort:
                cmd.extend(["--effort", effort])
            if resume:
                cmd.extend(["--resume", resume])
            else:
                cmd.append("--no-session-persistence")

    elif canon == "dsh":
        cmd.append("dsh")
        if headed:
            cmd.append("web")
        else:
            cmd.extend(["--profile", "headless"])
            if model or effort:
                patch: Dict[str, Any] = {"provider": "deepseek-official"}
                if model:
                    patch["model"] = model
                if effort:
                    patch["reasoningEffort"] = effort
                cmd.extend(["--patch", json.dumps(patch)])
            cmd.append("--json")
            cmd.extend(["--permission-mode", "read-only" if readonly else "workspace-write"])
            cmd.extend(["--approval-policy", "never"])
            if resume:
                cmd.extend(["--session-id", resume])

    return cmd


# ─────────────────────────────────────────────────────────────────────────────
# 原子完工回执 (<= 2 KB 刚性预算落盘)
# ─────────────────────────────────────────────────────────────────────────────

def write_atomic_receipt(cwd: Path, receipt_data: Dict[str, Any]) -> Path:
    """原子落盘完工回执至 .agents/subagent_receipts/ 目录，严格控制在 2048 字节以内。"""
    primary_dir = cwd / ".agents" / "subagent_receipts"
    try:
        primary_dir.mkdir(parents=True, exist_ok=True)
        receipt_dir = primary_dir
    except (OSError, PermissionError):
        receipt_dir = cwd / "state" / "receipts"
        receipt_dir.mkdir(parents=True, exist_ok=True)

    ts_slug = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    target = str(receipt_data.get("target") or "unknown")
    rid = str(receipt_data.get("receipt_id") or uuid.uuid4().hex[:8])
    filename = f"{ts_slug}_{target}_{rid}.json"
    target_path = receipt_dir / filename

    raw_json = json.dumps(receipt_data, ensure_ascii=False, indent=2).encode("utf-8")
    if len(raw_json) > RECEIPT_MAX_BYTES:
        trimmed = dict(receipt_data)
        summary = str(trimmed.get("summary") or "")
        excess = len(raw_json) - RECEIPT_MAX_BYTES + 32
        trimmed["summary"] = summary[:max(0, len(summary) - excess)] + "..."
        if "key_findings" in trimmed and isinstance(trimmed["key_findings"], list):
            trimmed["key_findings"] = trimmed["key_findings"][:2]
        raw_json = json.dumps(trimmed, ensure_ascii=False, indent=2).encode("utf-8")
        if len(raw_json) > RECEIPT_MAX_BYTES:
            trimmed["summary"] = trimmed["summary"][:120] + "..."
            trimmed.pop("key_findings", None)
            raw_json = json.dumps(trimmed, ensure_ascii=False).encode("utf-8")

    if len(raw_json) > RECEIPT_MAX_BYTES:
        raise ValueError("回执元数据超出字节限制")
    fd, tmp_file = tempfile.mkstemp(prefix=".rcpt_", suffix=".tmp", dir=str(receipt_dir))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw_json)
        os.replace(tmp_file, target_path)
    finally:
        if os.path.exists(tmp_file):
            try:
                os.unlink(tmp_file)
            except OSError:
                pass

    return target_path


# ─────────────────────────────────────────────────────────────────────────────
# 核心执行引擎 (流式读取、stdin EOF、级联终止)
# ─────────────────────────────────────────────────────────────────────────────

def _confirmed_model(line: str) -> Optional[str]:
    if '"model"' not in line:
        return None
    try:
        event = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if isinstance(event, dict) and event.get("type") in (
            "thread.started", "message_start", "system", "response.completed", "result"):
        msg = event.get("message") or event.get("response") or event
        if isinstance(msg, dict) and isinstance(msg.get("model"), str):
            return msg["model"].strip() or None
    return None


def run_peer_agent(
    target: str,
    prompt: str,
    *,
    preset: str = "review",
    model: str = "",
    effort: str = "",
    headless: Optional[bool] = None,
    headed: Optional[bool] = None,
    skills: Optional[bool] = None,
    readonly: Optional[bool] = None,
    resume: str = "",
    cwd: str = ".",
    timeout: float = 0,
    dry_run: bool = False,
) -> Tuple[int, Dict[str, Any]]:
    """启动跨端对等子代理并完成执行生命周期。"""
    canon_target = canonical_target_name(target)
    work_path = Path(cwd).resolve()
    ts_now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 单层防套娃隔离：父进程环境存在 UGUARD_PEER_DEPTH >= 1 时立即阻断 (exit 2)
    current_depth = 0
    try:
        current_depth = int(os.environ.get("UGUARD_PEER_DEPTH", "0") or "0")
    except ValueError:
        current_depth = 0
    if current_depth >= 1:
        msg = f"阻断跨端嵌套调用 (UGUARD_PEER_DEPTH={current_depth} >= 1)"
        sys.stderr.write(f"错误: {msg}\n")
        err_receipt = {
            "schema_version": RECEIPT_SCHEMA_VERSION,
            "receipt_id": f"rcpt_err_{int(time.time())}_{uuid.uuid4().hex[:6]}",
            "timestamp": ts_now,
            "target": canon_target,
            "model": model,
            "actual_model": "",
            "model_source": "not_started",
            "effort": effort,
            "readonly": readonly if readonly is not None else True,
            "exit_code": 2,
            "duration_sec": 0.0,
            "summary": msg,
            "key_findings": [msg],
        }
        return 2, err_receipt

    # 预设解析与单开关显式覆盖
    eff_headless, eff_readonly, eff_skills = apply_invocation_preset(
        preset,
        headless=headless if headless is not None else (not headed if headed is not None else None),
        readonly=readonly,
        skills=skills,
    )
    eff_headed = not eff_headless

    requested_effort = effort
    # 交互启动器只支持打开窗口，不能传递用于验证的约束。
    launcher = eff_headed and canon_target in {"dsh", "claude"}
    unsupported = ((launcher and (eff_readonly or not eff_skills or model or effort or resume or prompt
                                  or readonly is not None or skills is not None))
                   or (canon_target == "dsh" and not eff_skills)
                   or (eff_headed and canon_target == "agy" and not eff_skills)
                   or (eff_headed and canon_target == "codex" and resume))
    if unsupported:
        message = "所选客户端无法落实本次模式或参数，请选择受支持的组合。"
        print(message, file=sys.stderr)
        return 2, {"status": "unsupported", "target": canon_target, "error": message}

    try:
        cmd_model, effort, model_source = _resolve_request(
            canon_target, model, effort, allow_default=not (launcher or resume), for_launch=True)
        if not dry_run:
            executable = resolve_target_binary(canon_target)
    except (ValueError, OSError) as exc:
        message = str(exc) if isinstance(exc, (ValueError, FileNotFoundError)) else "本端模型配置不可读"
        print(message, file=sys.stderr)
        return 2, {"status": "unavailable", "target": canon_target, "exit_code": 2, "error": message}

    effort_source = "requested" if requested_effort else ("policy" if effort else "client_default")
    cmd = build_command(
        target,
        prompt,
        model=cmd_model,
        effort=effort,
        headed=eff_headed,
        skills=eff_skills,
        readonly=eff_readonly,
        resume=resume,
        cwd=cwd,
        timeout=timeout,
    )

    receipt_id = f"rcpt_{int(time.time())}_{canon_target}_{uuid.uuid4().hex[:6]}"

    if dry_run:
        dry_payload = {
            "status": "dry_run",
            "target": canon_target,
            "cmd": cmd,
            "cwd": str(work_path),
            "model": model,
            "actual_model": cmd_model,
            "model_source": model_source,
            "effort": effort,
            "effort_source": effort_source,
            "preset": preset,
            "readonly": None if launcher else eff_readonly,
            "skills": None if launcher else eff_skills,
            "timeout": timeout,
        }
        print(json.dumps(dry_payload, ensure_ascii=False, indent=2))
        return 0, dry_payload

    start_time = time.monotonic()
    proc: Optional[subprocess.Popen] = None
    # 仅保存生成摘要需要的尾部。完整流仍交付给调用者。
    stdout_chunks = deque(maxlen=64)
    stderr_chunks = deque(maxlen=1)
    confirmed_model = None
    exit_code = 1
    cancelled = threading.Event()

    def _cleanup_handler(signum: Any = None, frame: Any = None) -> None:
        cancelled.set()
        if proc and proc.pid:
            terminate_process_tree(proc.pid)

    old_sigint = signal.signal(signal.SIGINT, _cleanup_handler) if hasattr(signal, "SIGINT") else None
    old_sigterm = signal.signal(signal.SIGTERM, _cleanup_handler) if hasattr(signal, "SIGTERM") else None

    # 保留真实账号环境变量，严禁注入临时虚假 CODEX_HOME / CLAUDE_CONFIG_DIR / DSH_HOME
    safe_env = os.environ.copy()
    safe_env["UGUARD_PEER_DEPTH"] = "1"
    safe_env["CAE_HARNESS_DEPTH"] = "1"
    exec_cmd = list(cmd)
    if exec_cmd:
        exec_cmd[0] = executable

    temp_patch_file: Optional[str] = None
    if canon_target == "dsh" and not eff_headed:
        if "--patch" in exec_cmd:
            p_idx = exec_cmd.index("--patch")
            if p_idx + 1 < len(exec_cmd):
                raw_patch = exec_cmd[p_idx + 1]
                if raw_patch.startswith("{"):
                    try:
                        p_obj = json.loads(raw_patch)
                    except ValueError:
                        p_obj = {}
                    patch_overlay = [
                        {
                            "id": "agent-default-model",
                            "config": p_obj,
                        }
                    ]
                    p_fd, temp_patch_file = tempfile.mkstemp(prefix="dsh_peer_", suffix=".json")
                    with os.fdopen(p_fd, "w", encoding="utf-8") as pf:
                        json.dump(patch_overlay, pf, ensure_ascii=False)
                    exec_cmd[p_idx + 1] = temp_patch_file
        if exec_cmd[-1] != "-":
            exec_cmd.append("-")

    try:
        if eff_headed:
            proc = subprocess.Popen(
                exec_cmd,
                cwd=str(work_path),
                env=safe_env,
                start_new_session=os.name == "posix",
            )
            wait_timeout = timeout if timeout > 0 else None
            try:
                exit_code = proc.wait(timeout=wait_timeout)
            except subprocess.TimeoutExpired:
                _terminate_and_wait(proc)
                exit_code = 124
        else:
            proc = subprocess.Popen(
                exec_cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(work_path),
                env=safe_env,
                start_new_session=os.name == "posix",
                text=True,
                encoding="utf-8",
                errors="replace",
            )

            # 并发读写管道，避免提示词写入阻塞主线程的超时处理。
            def _write_prompt():
                if not proc.stdin:
                    return
                try:
                    if prompt:
                        stdin_payload = (
                            json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
                            if canon_target == "agy"
                            else prompt
                        )
                        proc.stdin.write(stdin_payload)
                        proc.stdin.flush()
                except (BrokenPipeError, OSError):
                    pass
                finally:
                    with contextlib.suppress(OSError):
                        proc.stdin.close()

            # 读取标准输出与标准错误
            def _read_stream(stream, sink) -> None:
                nonlocal confirmed_model
                try:
                    output = sys.stderr if sink is stderr_chunks else sys.stdout
                    for line in iter(lambda: stream.readline(16384), ""):
                        if sink is stdout_chunks:
                            confirmed_model = _confirmed_model(line) or confirmed_model
                        sink.append(line)
                        output.write(line)
                        output.flush()
                except (OSError, ValueError):
                    pass
                finally:
                    with contextlib.suppress(Exception):
                        stream.close()

            t_out = threading.Thread(target=_read_stream, args=(proc.stdout, stdout_chunks), daemon=True)
            t_err = threading.Thread(target=_read_stream, args=(proc.stderr, stderr_chunks), daemon=True)
            t_out.start()
            t_err.start()
            t_in = threading.Thread(target=_write_prompt, daemon=True)
            t_in.start()

            wait_timeout = timeout if timeout > 0 else None
            try:
                exit_code = proc.wait(timeout=wait_timeout)
            except subprocess.TimeoutExpired:
                _terminate_and_wait(proc)
                exit_code = 124
            t_in.join(timeout=2.0)
            t_out.join(timeout=2.0)
            t_err.join(timeout=2.0)

    except OSError as exc:
        print(f"客户端启动或通信失败: {type(exc).__name__}", file=sys.stderr)
        exit_code = 1
    except KeyboardInterrupt:
        if proc and proc.pid:
            _terminate_and_wait(proc)
        exit_code = 130
        raise
    finally:
        if temp_patch_file and os.path.exists(temp_patch_file):
            with contextlib.suppress(OSError):
                os.unlink(temp_patch_file)
        if old_sigint is not None:
            signal.signal(signal.SIGINT, old_sigint)
        if old_sigterm is not None:
            signal.signal(signal.SIGTERM, old_sigterm)

    duration_sec = round(time.monotonic() - start_time, 2)
    raw_out = "".join(stdout_chunks).strip()
    process_exit_code = exit_code
    model_match = None
    if confirmed_model and cmd_model and (model_source != "unverified_request" or re.search(r"\d", cmd_model)):
        accepted = {cmd_model.casefold()}
        if canon_target == "agy" and effort:
            accepted.add(f"{cmd_model}-{effort}".casefold())
        model_match = confirmed_model.casefold() in accepted

    # 提取结构化摘要
    summary = "执行完成。" if exit_code == 0 else f"子进程退出，返回码: {exit_code}"
    key_findings: List[str] = []

    if raw_out:
        lines = [line.strip() for line in raw_out.splitlines() if line.strip()]
        for l in reversed(lines):
            if l.startswith("{") and l.endswith("}"):
                try:
                    parsed = json.loads(l)
                    if isinstance(parsed, dict):
                        for skey in ("result", "content", "summary", "text"):
                            sval = parsed.get(skey)
                            if isinstance(sval, str) and sval.strip():
                                summary = sval.strip()[:300]
                                break
                        else:
                            item_obj = parsed.get("item")
                            if isinstance(item_obj, dict) and isinstance(item_obj.get("text"), str) and item_obj["text"].strip():
                                summary = item_obj["text"].strip()[:300]
                                break
                            continue
                        break
                except Exception:
                    continue
        if summary == "执行完成。" and lines:
            summary = lines[-1][:300]

    if model_match is False:
        summary = "客户端确认的模型与提交的模型不一致。"
        print(summary, file=sys.stderr)
        exit_code = process_exit_code or 2
    receipt_doc: Dict[str, Any] = {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "receipt_id": receipt_id,
        "timestamp": ts_now,
        "target": canon_target,
        "model": model,
        "actual_model": cmd_model,
        "model_source": model_source,
        "effort": effort,
        "effort_source": effort_source,
        "preset": preset,
        "requested": {"model": model, "effort": requested_effort, "preset": preset,
                      "readonly": readonly, "skills": skills, "headless": headless},
        "submitted": {"model": cmd_model or None, "effort": effort or None,
                      "readonly": None if launcher else eff_readonly,
                      "skills": None if launcher else eff_skills, "headed": eff_headed},
        "confirmed_model": confirmed_model,
        "model_match": model_match,
        "process_exit_code": process_exit_code,
        "readonly": None if launcher else eff_readonly,
        "exit_code": exit_code,
        "duration_sec": duration_sec,
        "summary": summary,
        "key_findings": key_findings,
    }

    try:
        write_atomic_receipt(work_path, receipt_doc)
    except Exception as exc:
        sys.stderr.write(f"完工回执写入失败: {type(exc).__name__}\n")
        return exit_code or 1, receipt_doc

    return exit_code, receipt_doc


# ─────────────────────────────────────────────────────────────────────────────
# 命令行接口解析 (CLI Argument Parser)
# ─────────────────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    """构建 peer_agent CLI 命令行解析器。"""
    parser = argparse.ArgumentParser(
        prog="peer_agent.py",
        description="四端真实账号对称互调薄驱动 (Antigravity / Codex / Claude Code / DeepSeek Harness)。",
    )
    parser.add_argument(
        "--target",
        required=True,
        choices=["agy", "antigravity", "codex", "claude", "dsh", "deepseek"],
        help="目标对等子代理端代号 (agy|codex|claude|dsh)",
    )
    parser.add_argument(
        "--prompt",
        default="",
        help="任务提示词。若未显式指定，则从标准输入 (sys.stdin) 完整读取",
    )
    parser.add_argument(
        "--model",
        default="",
        help="完整模型名、配置别名、最新 (latest) 或本端最高可用 (best)",
    )
    parser.add_argument(
        "--effort",
        default="",
        help="显式指定模型支持的推理挡位。长时推理模式仅由用户指定",
    )
    parser.add_argument(
        "--preset",
        choices=["review", "clean", "work", "interactive"],
        default="review",
        help="预设调用模式: review(默认)|clean|work|interactive",
    )

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--headless", dest="headless", action="store_true", default=None, help="无头后台静默执行")
    mode_group.add_argument("--headed", dest="headless", action="store_false", default=None, help="唤起有头交互式终端或桌面客户端")

    skill_group = parser.add_mutually_exclusive_group()
    skill_group.add_argument("--skills", dest="skills", action="store_true", default=None, help="携带领域技能上下文")
    skill_group.add_argument("--no-skills", dest="skills", action="store_false", default=None, help="关闭技能注入")

    perm_group = parser.add_mutually_exclusive_group()
    perm_group.add_argument("--readonly", dest="readonly", action="store_true", default=None, help="只读沙箱权限")
    perm_group.add_argument("--writable", dest="readonly", action="store_false", default=None, help="允许工作区写入权限")

    parser.add_argument("--resume", default="", help="恢复既有会话上下文 ID")
    parser.add_argument("--cwd", default=".", help="指定执行的工作区目录 (默认当前目录)")
    parser.add_argument(
        "--timeout",
        type=float,
        default=0.0,
        help="任务回合硬超时秒数 (默认 0：无死超时，等待回合自然结束)",
    )
    parser.add_argument("--dry-run", action="store_true", help="仅装配打印命令行参数，不实际拉起进程")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """主程序入口。"""
    parser = build_parser()
    args = parser.parse_args(argv)

    prompt = args.prompt
    if not prompt and args.preset != "interactive":
        if not sys.stdin.isatty():
            try:
                prompt = sys.stdin.read()
            except Exception:
                prompt = ""

    ret, _ = run_peer_agent(
        target=args.target,
        prompt=prompt,
        preset=args.preset,
        model=args.model,
        effort=args.effort,
        headless=args.headless,
        skills=args.skills,
        readonly=args.readonly,
        resume=args.resume,
        cwd=args.cwd,
        timeout=args.timeout,
        dry_run=args.dry_run,
    )
    return ret


if __name__ == "__main__":
    sys.exit(main())

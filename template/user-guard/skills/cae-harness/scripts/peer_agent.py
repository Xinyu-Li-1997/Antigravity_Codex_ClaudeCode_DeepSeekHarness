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
import contextlib
import datetime
import io
import json
import os
import re
import shutil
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
    """解析目标客户端真实可执行文件路径（兼容 PATH 未收录的标准用户级安装位置与 Windows .CMD/.EXE）。"""
    found = shutil.which(canon)
    if found:
        return found
    home = Path.home()
    local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
    candidates_map: Dict[str, Sequence[Path]] = {
        "agy": (
            home / ".gemini" / "bin" / ("agy.exe" if os.name == "nt" else "agy"),
            local_app / "Programs" / "antigravity" / "bin" / "agy.cmd",
            local_app / "Programs" / "Antigravity" / "bin" / "agy.cmd",
        ),
        "codex": (
            home / ".local" / "share" / "codex-package" / "bin" / ("codex.exe" if os.name == "nt" else "codex"),
            home / ".local" / "bin" / ("codex.exe" if os.name == "nt" else "codex"),
        ),
        "claude": (
            home / ".local" / "bin" / ("claude.exe" if os.name == "nt" else "claude"),
        ),
        "dsh": (
            local_app / "Programs" / "DeepSeek Harness" / "resources" / "runtime" / "cli" / "bin" / "dsh.CMD",
            home / ".local" / "bin" / ("dsh.cmd" if os.name == "nt" else "dsh"),
        ),
    }
    for cand in candidates_map.get(canon, ()):
        if cand.is_file():
            return str(cand)
    return canon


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
    nums = [int(x) for x in re.findall(r"\d+", slug)]
    return tuple(nums[:3]) if nums else (0,)


def _best_non_ultra_effort(supported: Sequence[str], fallback: str = "") -> str:
    rank = ["max", "xhigh", "high", "medium", "low"]
    low_set = {str(e).strip().lower() for e in supported if str(e).strip() and "ultra" not in str(e).strip().lower()}
    for r in rank:
        if r in low_set:
            return r
    return fallback


def _load_fleet_models(canon: str) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str], List[str], Dict[str, Any]]:
    """动态聚合 fleet_profile(.local).json 与四端本机真实模型表，零硬编码时期模型名。

    Returns:
        (catalog_by_slug, alias_map, preferred_families, meta)
    """
    profile = _load_merged_fleet_profile()
    home = Path.home()
    catalog: Dict[str, Dict[str, Any]] = {}
    alias_map: Dict[str, str] = {}
    profile_key = "antigravity" if canon == "agy" else canon

    cat_rules = profile.get("client_catalog_rules", {}).get(canon, {})
    if not isinstance(cat_rules, dict):
        cat_rules = {}
    native_prof = profile.get("native_agent_profiles", {}).get(profile_key, {})
    if not isinstance(native_prof, dict):
        native_prof = {}

    raw_aliases = cat_rules.get("alias_map", {})
    if isinstance(raw_aliases, dict):
        for ak, av in raw_aliases.items():
            if isinstance(ak, str) and isinstance(av, str) and ak.strip() and av.strip():
                alias_map[ak.strip().lower()] = av.strip()

    fast_tags = {str(t).lower() for t in (cat_rules.get("fast_tags") or []) if isinstance(t, str)}
    code_fams = {str(t).lower() for t in (cat_rules.get("code_families") or []) if isinstance(t, str)}
    deep_fams = {
        str(t).lower()
        for t in ((cat_rules.get("deep_families") or []) + (cat_rules.get("deep_tags") or []))
        if isinstance(t, str)
    }
    blocked_auto = {str(t).lower() for t in (cat_rules.get("blocked_auto_tokens") or []) if isinstance(t, str)}
    retiring_res = [
        re.compile(pat, re.IGNORECASE)
        for pat in (profile.get("excluded_or_retiring", {}).get("agy_retiring_patterns") or [])
        if isinstance(pat, str) and pat.strip()
    ]

    def _slug_tokens(text: str) -> Set[str]:
        return {t for t in re.split(r"[^a-z0-9]+", text.lower()) if t}

    def _infer_effort(slug: str, lightweight: bool = False, supported: Sequence[str] = ()) -> str:
        s_toks = _slug_tokens(slug)
        if lightweight or bool(s_toks & fast_tags):
            return "low"
        if supported:
            best_sup = _best_non_ultra_effort(supported)
            if best_sup:
                return best_sup
        if canon == "agy":
            if bool(s_toks & code_fams):
                return str(native_prof.get("coding_agent_tier") or "xhigh")
            return str(native_prof.get("main_tier") or "high")
        if canon in ("codex", "dsh"):
            return "max"
        return str(cat_rules.get("default_interactive_effort") or "")

    def _register(
        slug: str,
        *,
        display_name: str = "",
        effort: str = "",
        lightweight: bool = False,
        is_active_primary: bool = False,
        card_name: str = "",
    ) -> None:
        s = (slug or "").strip()
        if not s:
            return
        s_toks = _slug_tokens(s)
        is_light = lightweight or bool(s_toks & fast_tags)
        existing = catalog.get(s, {})
        catalog[s] = {
            "display_name": display_name or existing.get("display_name") or s,
            "recommended_effort": effort or existing.get("recommended_effort") or _infer_effort(s, is_light),
            "lightweight": bool(existing.get("lightweight", False) or is_light),
            "is_active_primary": bool(existing.get("is_active_primary", False) or is_active_primary),
            "card_name": card_name or existing.get("card_name", ""),
        }
        if card_name:
            alias_map.setdefault(card_name.strip().lower(), s)

    # 1. fleet_profile(.local).json 订阅矩阵与内置目录
    if isinstance(cat_rules.get("builtin_models"), list):
        for bm in cat_rules["builtin_models"]:
            if isinstance(bm, dict) and bm.get("slug"):
                sup = bm.get("supported_efforts") if isinstance(bm.get("supported_efforts"), list) else ()
                s_bm = str(bm["slug"])
                is_def = s_bm == str(cat_rules.get("default_model") or "")
                _register(
                    s_bm,
                    display_name=str(bm.get("display_name") or s_bm),
                    effort=_infer_effort(s_bm, s_bm == str(cat_rules.get("fast_model") or ""), sup),
                    lightweight=(s_bm == str(cat_rules.get("fast_model") or "")),
                    is_active_primary=is_def,
                )

    sub_models = profile.get("subscription_matrix", {}).get("models", {})
    if isinstance(sub_models, dict):
        for slug, mdata in sub_models.items():
            if not isinstance(mdata, dict) or mdata.get("agent") != canon or mdata.get("enabled") is False:
                continue
            _register(
                slug,
                display_name=slug,
                lightweight=bool(mdata.get("lightweight", False)),
                card_name=str(mdata.get("card") or ""),
            )

    for rkey in ("default_model", "router_primary_model"):
        rval = cat_rules.get(rkey)
        if isinstance(rval, str) and rval.strip():
            _register(rval.strip(), is_active_primary=(rkey == "default_model"))

    # 2. 四端本机真实缓存只读叠加（本机实装模型覆盖静态配置）
    if canon == "codex":
        codex_root = Path(os.environ.get("CODEX_HOME") or (home / ".codex")).expanduser()
        cache_path = codex_root / "models_cache.json"
        if cache_path.is_file():
            try:
                cdata = json.loads(cache_path.read_text(encoding="utf-8"))
                for item in cdata.get("models", []):
                    if not isinstance(item, dict) or not item.get("slug"):
                        continue
                    sup_lvls: List[str] = []
                    for lvl in (item.get("supported_reasoning_levels") or []):
                        if isinstance(lvl, dict) and lvl.get("effort"):
                            sup_lvls.append(str(lvl["effort"]))
                        elif isinstance(lvl, str):
                            sup_lvls.append(lvl)
                    eff = _best_non_ultra_effort(sup_lvls, str(item.get("default_reasoning_level") or "max"))
                    _register(
                        str(item["slug"]),
                        display_name=str(item.get("display_name") or item["slug"]),
                        effort=eff,
                    )
            except Exception:
                pass
        cfg_toml = codex_root / "config.toml"
        if cfg_toml.is_file():
            try:
                raw_toml = cfg_toml.read_text(encoding="utf-8", errors="replace")
                m_mod = re.search(r'(?m)^\s*model\s*=\s*"([^"]+)"', raw_toml)
                m_eff = re.search(r'(?m)^\s*model_reasoning_effort\s*=\s*"([^"]+)"', raw_toml)
                if m_mod and "ultra" not in m_mod.group(1).lower():
                    c_eff = m_eff.group(1).strip() if m_eff and "ultra" not in m_eff.group(1).lower() else "max"
                    _register(m_mod.group(1).strip(), effort=c_eff, is_active_primary=True)
            except Exception:
                pass

    elif canon == "agy":
        gemini_root = home / ".gemini"
        for agy_cache in (
            gemini_root / "antigravity" / "models_cache.json",
            gemini_root / "models_cache.json",
            gemini_root / "cae_usage_cache.json",
        ):
            if agy_cache.is_file():
                try:
                    adata = json.loads(agy_cache.read_text(encoding="utf-8"))
                    items = adata.get("models", []) if isinstance(adata, dict) else []
                    if isinstance(items, list):
                        for it in items:
                            s_it = it.get("slug") if isinstance(it, dict) else (it if isinstance(it, str) else "")
                            if isinstance(s_it, str) and s_it.strip():
                                if any(rx.search(s_it) for rx in retiring_res):
                                    continue
                                _register(s_it.strip())
                except Exception:
                    pass

    elif canon == "claude":
        claude_root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude")).expanduser()
        cc_db = home / ".cc-switch" / "cc-switch.db"
        if cc_db.is_file():
            con = None
            try:
                try:
                    con = sqlite3.connect(f"file:{cc_db.resolve().as_posix()}?mode=ro", uri=True, timeout=2)
                except Exception:
                    con = sqlite3.connect(str(cc_db), timeout=2)
                cur = con.cursor()
                if cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='providers'").fetchone():
                    cols = {row[1] for row in cur.execute("PRAGMA table_info(providers)").fetchall()}
                    has_cur = "is_current" in cols
                    sql = (
                        "SELECT name, settings_config, is_current FROM providers WHERE app_type IN ('claude', 'all')"
                        if has_cur
                        else "SELECT name, settings_config, 0 FROM providers WHERE app_type IN ('claude', 'all')"
                    )
                    for cname, raw_cfg, is_cur in cur.execute(sql).fetchall():
                        if not raw_cfg:
                            continue
                        cfg = json.loads(raw_cfg)
                        env_d = cfg.get("env", {}) if isinstance(cfg, dict) else {}
                        m_pri = env_d.get("ANTHROPIC_MODEL")
                        if isinstance(m_pri, str) and m_pri.strip():
                            _register(
                                m_pri.strip(),
                                display_name=f"{cname} ({m_pri.strip()})",
                                is_active_primary=bool(is_cur),
                                card_name=str(cname or ""),
                            )
            except Exception:
                pass
            finally:
                if con:
                    with contextlib.suppress(Exception):
                        con.close()
        cl_settings = claude_root / "settings.json"
        if cl_settings.is_file():
            try:
                scfg = json.loads(cl_settings.read_text(encoding="utf-8"))
                senv = scfg.get("env", {}) if isinstance(scfg, dict) else {}
                sm = senv.get("ANTHROPIC_MODEL")
                if isinstance(sm, str) and sm.strip():
                    _register(sm.strip(), is_active_primary=True)
            except Exception:
                pass

    elif canon == "dsh":
        dsh_root = Path(os.environ.get("DSH_HOME") or (home / ".dsh")).expanduser()
        for dsh_cfg in (dsh_root / "config.json", dsh_root / ".env"):
            if dsh_cfg.is_file():
                try:
                    txt = dsh_cfg.read_text(encoding="utf-8", errors="replace")
                    m_dsh = re.search(r'(?m)^\s*DSH_MODEL\s*=\s*([^\s#"\']+)', txt)
                    if m_dsh:
                        _register(m_dsh.group(1).strip(), is_active_primary=True)
                except Exception:
                    pass

    # 3. 角色推荐家族顺序（零硬编码模型全名，仅读配置中的家族词）
    preferred_families: List[str] = []
    for fam_src in (
        list(deep_fams),
        [native_prof.get("main_model_family")],
        list(cat_rules.get("family_priority") or []),
        list(cat_rules.get("workhorse_families") or []),
    ):
        for f_tok in fam_src:
            if isinstance(f_tok, str) and f_tok.strip() and f_tok.strip().lower() not in preferred_families:
                preferred_families.append(f_tok.strip().lower())

    for rname in ("math", "orchestrator", "code", "review"):
        robj = profile.get("roles", {}).get(rname, {})
        if isinstance(robj, dict):
            rc = str(robj.get("recommended_client") or "")
            rf = str(robj.get("recommended_model_family") or "").strip().lower()
            if (rc == canon or (rc == "antigravity" and canon == "agy")) and rf and rf not in preferred_families:
                preferred_families.append(rf)

    meta = {
        "blocked_auto": blocked_auto,
        "retiring_res": retiring_res,
    }
    return catalog, alias_map, preferred_families, meta


def resolve_fuzzy_model(target: str, query: str) -> Tuple[str, str]:
    """基于本机四端真实模型表与 fleet_profile(.local).json 动态解析口语简写（零硬编码时期模型名）。

    Args:
        target: 规范化目标代理端 ("agy" | "codex" | "claude" | "dsh")
        query: 原始口语查询串

    Returns:
        (resolved_model_slug, recommended_effort)
    """
    raw_query = (query or "").strip()
    if not raw_query:
        return ("", "")

    canon = canonical_target_name(target)
    norm = raw_query.lower()
    has_ultra = "ultra" in norm
    catalog, alias_map, preferred_families, meta = _load_fleet_models(canon)
    blocked_auto: Set[str] = meta["blocked_auto"]

    def _eligible(slug: str, *, auto_pick: bool = False) -> bool:
        s_low = slug.lower()
        if canon == "codex" and "ultra" in s_low and not has_ultra:
            return False
        if auto_pick and any(bt in s_low for bt in blocked_auto):
            return False
        return True

    def _pick_best_from(candidates: Sequence[str], *, prefer_active: bool = False) -> Optional[Tuple[str, str]]:
        valid = [s for s in candidates if _eligible(s)]
        if not valid:
            return None

        def _score(s: str) -> Tuple[int, int, int, int, Tuple[int, ...], int]:
            info = catalog.get(s, {})
            s_low = s.lower()
            not_light = 0 if info.get("lightweight") else 1
            active_hit = 1 if (prefer_active and info.get("is_active_primary") and not info.get("lightweight")) else 0
            # 优先不带挡位后缀的基础家族 slug（避免把 -low/-medium 后缀当主模型 slug）
            is_base_slug = 0 if re.search(r"-(?:low|medium|high|xhigh|max|off)$", s_low) else 1
            fam_rank = 0
            for idx, fam in enumerate(preferred_families):
                if fam in s_low:
                    fam_rank = len(preferred_families) - idx
                    break
            return (active_hit, not_light, fam_rank, is_base_slug, _extract_version_tuple(s_low), -len(s_low))

        chosen = max(valid, key=_score)
        return (chosen, str(catalog.get(chosen, {}).get("recommended_effort") or ""))

    # 1. “最高 / best / max / <client>最高” 动态选出本端最高非 ultra 主力模型
    stripped_client_norm = re.sub(r"^(?:codex|agy|antigravity|claude|cc|dsh|deepseek)[-_:\s]*", "", norm).strip()
    is_highest_query = (
        norm in {"最高", "best", "max", "top", "highest"}
        or stripped_client_norm in {"最高", "best", "max", "top", "highest"}
        or norm.endswith("最高")
    )
    if is_highest_query:
        auto_pool = [s for s in catalog if _eligible(s, auto_pick=True)]
        picked = _pick_best_from(auto_pool or list(catalog.keys()), prefer_active=(canon in ("claude", "dsh")))
        if picked:
            return picked
        return ("", "")

    # 2. 精确命中模型表或配置别名表（如 k3 / kimi / deepseek / CC Switch 卡片名）
    for slug, info in catalog.items():
        if (norm == slug.lower() or norm == str(info.get("display_name", "")).lower()) and _eligible(slug):
            return (slug, str(info.get("recommended_effort") or ""))

    if norm in alias_map:
        mapped = alias_map[norm]
        info = catalog.get(mapped, {})
        return (mapped, str(info.get("recommended_effort") or ""))

    # 3. 词元 + 版本号动态模糊匹配（例如 "AsTrA6.2" -> token "astra" + ver "6.2" -> 匹配 catalog 中含 astra 与 6.2 的真实 slug）
    q_clean = stripped_client_norm or norm
    q_ver_m = re.findall(r"\d+(?:\.\d+)*", q_clean)
    q_alpha_tokens = [t for t in re.split(r"[^a-z]+", re.sub(r"\d+(?:\.\d+)*", " ", q_clean)) if len(t) >= 2]
    generic_vendor_words = {"gpt", "gemini", "claude", "deepseek", "dsh", "agy", "codex", "pro", "model"}
    specific_tokens = [t for t in q_alpha_tokens if t not in generic_vendor_words]

    # 若查询词在清洗后命中 alias_map（例如 "k3.1" -> 前缀 "k3"）
    for ak, av in alias_map.items():
        if q_clean == ak or (len(ak) >= 2 and q_clean.startswith(ak) and av.lower().startswith(q_clean)):
            info = catalog.get(av, {})
            return (av, str(info.get("recommended_effort") or ""))

    matched_candidates: List[str] = []
    for slug in catalog:
        if not _eligible(slug):
            continue
        s_low = slug.lower()
        if specific_tokens:
            if not all(tok in s_low for tok in specific_tokens):
                continue
            if q_ver_m and not all(v in s_low or v.replace(".", "-") in s_low for v in q_ver_m):
                continue
            matched_candidates.append(slug)
        elif q_alpha_tokens or q_ver_m:
            # 仅含厂商词或版本号（如 "deepseek", "v4"）时在当前端模型池内做子串匹配
            tok_ok = all(tok in s_low or tok == canon for tok in q_alpha_tokens)
            ver_ok = all(v in s_low or v.replace(".", "-") in s_low for v in q_ver_m)
            if tok_ok and ver_ok and (q_alpha_tokens or q_ver_m):
                matched_candidates.append(slug)

    picked_fuzzy = _pick_best_from(matched_candidates, prefer_active=not bool(specific_tokens))
    if picked_fuzzy:
        return picked_fuzzy

    # 4. 包含子串兜底匹配
    substr_candidates = [
        slug for slug in catalog
        if _eligible(slug) and (norm in slug.lower() or slug.lower() in norm)
    ]
    picked_sub = _pick_best_from(substr_candidates)
    if picked_sub:
        return picked_sub

    # 5. 未命中本地模型表与配置别名时原样安全透传给目标端 CLI（零阻断新发布模型或 CLI 原生别名如 sonnet/opus）
    return (raw_query, "")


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
            os.killpg(pgid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            try:
                os.kill(pid, signal.SIGTERM)
            except (OSError, ProcessLookupError):
                pass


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
            cmd.extend(["-C", str(cwd)])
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
            "actual_model": model,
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

    # 口语简写与模糊模型匹配
    actual_model = ""
    cmd_model = model
    if model:
        resolved_slug, rec_effort = resolve_fuzzy_model(canon_target, model)
        actual_model = resolved_slug
        cmd_model = resolved_slug
        if not effort and rec_effort:
            effort = rec_effort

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
            "actual_model": actual_model or model,
            "preset": preset,
            "readonly": eff_readonly,
            "skills": eff_skills,
            "timeout": timeout,
        }
        print(json.dumps(dry_payload, ensure_ascii=False, indent=2))
        return 0, dry_payload

    start_time = time.monotonic()
    proc: Optional[subprocess.Popen] = None
    stdout_chunks: List[str] = []
    stderr_chunks: List[str] = []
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
    exec_cmd = list(cmd)
    if exec_cmd:
        exec_cmd[0] = resolve_target_binary(canon_target)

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
            )
            wait_timeout = timeout if timeout > 0 else None
            try:
                exit_code = proc.wait(timeout=wait_timeout)
            except subprocess.TimeoutExpired:
                terminate_process_tree(proc.pid)
                exit_code = 124
        else:
            proc = subprocess.Popen(
                exec_cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(work_path),
                env=safe_env,
                text=True,
                encoding="utf-8",
                errors="replace",
            )

            # 写入提示词并立即发送 EOF (stdin.close)；agy stream-json 封装为单行 NDJSON
            if proc.stdin:
                try:
                    if prompt:
                        stdin_payload = (
                            json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
                            if canon_target == "agy"
                            else prompt
                        )
                        proc.stdin.write(stdin_payload)
                        proc.stdin.flush()
                finally:
                    proc.stdin.close()

            # 读取标准输出与标准错误
            def _read_stream(stream: io.TextIOBase, sink: List[str]) -> None:
                try:
                    for line in iter(stream.readline, ""):
                        sink.append(line)
                        sys.stdout.write(line)
                        sys.stdout.flush()
                except (OSError, ValueError):
                    pass
                finally:
                    with contextlib.suppress(Exception):
                        stream.close()

            t_out = threading.Thread(target=_read_stream, args=(proc.stdout, stdout_chunks), daemon=True)
            t_err = threading.Thread(target=_read_stream, args=(proc.stderr, stderr_chunks), daemon=True)
            t_out.start()
            t_err.start()

            wait_timeout = timeout if timeout > 0 else None
            try:
                exit_code = proc.wait(timeout=wait_timeout)
            except subprocess.TimeoutExpired:
                terminate_process_tree(proc.pid)
                exit_code = 124
            t_out.join(timeout=2.0)
            t_err.join(timeout=2.0)

    except KeyboardInterrupt:
        if proc and proc.pid:
            terminate_process_tree(proc.pid)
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
    raw_err = "".join(stderr_chunks).strip()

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

    receipt_doc: Dict[str, Any] = {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "receipt_id": receipt_id,
        "timestamp": ts_now,
        "target": canon_target,
        "model": model,
        "actual_model": actual_model or model,
        "effort": effort,
        "readonly": eff_readonly,
        "exit_code": exit_code,
        "duration_sec": duration_sec,
        "summary": summary,
        "key_findings": key_findings,
    }

    try:
        write_atomic_receipt(work_path, receipt_doc)
    except Exception as exc:
        sys.stderr.write(f"完工回执落盘告警: {exc}\n")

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
        help="指定调用的模型标识或口语简写 (可选)",
    )
    parser.add_argument(
        "--effort",
        default="",
        help="推理努力度挡位 (low|medium|high|xhigh|max 等)",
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
    if not prompt:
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

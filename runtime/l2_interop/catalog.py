# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""四端 CLI 发现、本机模型目录加载、纯只读 CC Switch 识别与凭据就绪预检。"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
from contextlib import closing
from pathlib import Path
from typing import Any

try:
    from runtime.l0_core import core
except ImportError:
    import core  # type: ignore[no-redef]

CLIENTS = ("agy", "codex", "claude", "dsh")
AUTO_EFFORTS = ("max", "xhigh", "high", "medium", "low")
ALL_EFFORTS = ("off", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent")


def canonical_target(target: str) -> str:
    t = (target or "").strip().lower()
    if t in ("agy", "antigravity"):
        return "agy"
    if t in ("dsh", "deepseek"):
        return "dsh"
    if t in ("codex", "claude"):
        return t
    raise ValueError(f"不支持的目标客户端: {target}（可选: agy, codex, claude, dsh）")


_SEMVER_RANK_RE = re.compile(
    r"v?(\d+(?:\.\d+){1,3})(?:-([A-Za-z]+)\.?(?:(\d+(?:\.\d+)*))?)?",
    re.I,
)


def _extract_version(text: str) -> str:
    m = re.search(r"\b(\d+\.\d+(?:\.\d+)*(?:-[A-Za-z0-9.]+)?)\b", text or "")
    return m.group(1) if m else ""


def _version_rank(ver: str) -> tuple[tuple[int, ...], int, str, tuple[int, ...]] | None:
    if not ver or not isinstance(ver, str):
        return None
    m = _SEMVER_RANK_RE.search(ver.strip())
    if not m:
        return None
    nums = tuple(int(x) for x in m.group(1).split("."))
    nums_pad = nums + (0,) * max(0, 4 - len(nums))
    pre_tag = (m.group(2) or "").lower()
    is_release = 0 if pre_tag else 1
    pre_nums = tuple(int(x) for x in m.group(3).split(".")) if m.group(3) else ()
    return nums_pad, is_release, pre_tag, pre_nums


def _probe_binary_version(exe: str) -> str:
    try:
        proc = subprocess.run(
            [exe, "--version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        return _extract_version(out)
    except (OSError, subprocess.SubprocessError):
        return ""


def _candidate_binaries(canon: str) -> list[str]:
    names_map = {
        "agy": ["agy"] if os.name == "nt" else ["agy", "antigravity"],
        "codex": ["codex"],
        "claude": ["claude"],
        "dsh": ["dsh"],
    }
    found: list[str] = []
    seen_raw: set[str] = set()
    seen_resolved: set[str] = set()

    def _is_gui_wrapper(path: Path) -> bool:
        if os.name == "nt":
            return path.name.lower() == "antigravity.exe"
        if path.name.lower() != "antigravity":
            return False
        try:
            if (path.resolve().parent / "resources/app.asar").is_file():
                return True
            with path.open("rb") as fp:
                head = fp.read(1024)
            return head.startswith(b"#!") and (b"ELECTRON_RUN_AS_NODE" in head or b"fcitx5" in head)
        except OSError:
            return False

    def add(p: str | Path | None) -> None:
        if not p:
            return
        raw = str(p)
        key = os.path.normcase(raw)
        path_obj = Path(raw)
        if key in seen_raw or not path_obj.is_file() or _is_gui_wrapper(path_obj):
            return
        try:
            res_key = os.path.normcase(str(path_obj.resolve()))
        except OSError:
            res_key = key
        if res_key in seen_resolved:
            return
        seen_raw.add(key)
        seen_resolved.add(res_key)
        found.append(raw)

    home = Path.home()
    preferred_first: list[Path] = []
    extra: list[Path] = []
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData/Local"))
        roaming = Path(os.environ.get("APPDATA") or (home / "AppData/Roaming"))
        if canon == "agy":
            preferred_first.extend([
                home / ".gemini/bin/agy.exe",
                local_app / "agy/bin/agy.exe",
            ])
            extra.extend([
                local_app / "Programs/Antigravity/bin/agy.cmd",
                local_app / "Programs/Antigravity/bin/antigravity.cmd",
                local_app / "Programs/Antigravity IDE/bin/agy.cmd",
                home / ".local/bin/agy.exe",
            ])
        elif canon == "codex":
            preferred_first.append(home / ".local/share/codex-package/bin/codex.exe")
            extra.extend([
                roaming / "npm/codex.cmd",
                home / ".local/bin/codex.exe",
                home / ".cargo/bin/codex.exe",
            ])
        elif canon == "claude":
            preferred_first.append(home / ".local/bin/claude.exe")
            extra.append(roaming / "npm/claude.cmd")
        elif canon == "dsh":
            extra.extend([
                local_app / "Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd",
                local_app / "Programs/DeepSeek Harness/resources/bin/dsh.exe",
                local_app / "Programs/dsh-desk/resources/runtime/cli/bin/dsh.cmd",
                local_app / "Programs/dsh-desk/resources/bin/dsh.exe",
                roaming / "npm/dsh.cmd",
                home / ".local/bin/dsh.exe",
            ])
    else:
        if canon == "agy":
            preferred_first.extend([home / ".gemini/bin/agy", home / ".local/bin/agy"])
            extra.append(Path("/usr/local/bin/agy"))
        elif canon == "codex":
            preferred_first.extend([
                home / ".local/share/codex-package/bin/codex",
                home / ".local/bin/codex",
            ])
            extra.extend([home / ".cargo/bin/codex", Path("/usr/local/bin/codex")])
        elif canon == "claude":
            preferred_first.extend([home / ".local/bin/claude", home / ".npm-global/bin/claude"])
            extra.extend([Path("/usr/local/bin/claude"), Path("/usr/bin/claude")])
        elif canon == "dsh":
            preferred_first.append(home / ".local/bin/dsh")
            extra.extend([
                Path("/opt/DeepSeek Harness/resources/runtime/cli/bin/dsh"),
                Path("/usr/local/bin/dsh"),
            ])

    for cand in preferred_first:
        add(cand)
    for name in names_map[canon]:
        add(shutil.which(name))
    for cand in extra:
        add(cand)
    return found


def resolve_client_binary(canon: str) -> dict[str, Any]:
    """定位目标客户端可执行文件并按语义版本择优（同版本保持候选顺序优先）。"""
    c = canonical_target(canon)
    candidates = _candidate_binaries(c)
    if not candidates:
        return {"client": c, "installed": False, "path": None, "version": "", "candidates": [], "installations": []}
    best_idx = 0
    best_ver = ""
    best_rank: tuple[tuple[int, ...], int, str, tuple[int, ...]] | None = None
    installations = []
    for idx, cand in enumerate(candidates):
        ver = _probe_binary_version(cand)
        installations.append({"path": cand, "version": ver})
        rank = _version_rank(ver)
        if rank is not None and (best_rank is None or rank > best_rank):
            best_idx = idx
            best_ver = ver
            best_rank = rank
        elif idx == 0 and not best_ver:
            best_ver = ver
    return {
        "client": c,
        "installed": True,
        "path": candidates[best_idx],
        "version": best_ver,
        "candidates": candidates,
        "installations": installations,
    }


def _extract_claude_tuning(cfg_obj: dict[str, Any]) -> dict[str, Any]:
    """从 Claude settings.json 或 CC Switch 卡片中提取非敏感模型与上下文调优参数（绝不触碰密钥）。"""
    env = cfg_obj.get("env") if isinstance(cfg_obj.get("env"), dict) else {}

    def _s(mapping: dict[str, Any], key: str) -> str:
        val = mapping.get(key)
        return str(val).strip() if isinstance(val, (str, int, float)) and not isinstance(val, bool) else ""

    model = (
        _s(cfg_obj, "model")
        or _s(cfg_obj, "primaryModel")
        or _s(env, "ANTHROPIC_MODEL")
        or _s(env, "ANTHROPIC_DEFAULT_SONNET_MODEL")
        or _s(env, "ANTHROPIC_DEFAULT_OPUS_MODEL")
        or _s(env, "ANTHROPIC_DEFAULT_HAIKU_MODEL")
    )
    return {
        "base_url": _s(env, "ANTHROPIC_BASE_URL"),
        "model": model,
        "effort_level": _s(env, "CLAUDE_CODE_EFFORT_LEVEL"),
        "settings_effort_level": _s(cfg_obj, "effortLevel"),
        "subagent_effort": _s(env, "CLAUDE_CODE_SUBAGENT_EFFORT"),
        "always_enable_effort": _s(env, "CLAUDE_CODE_ALWAYS_ENABLE_EFFORT"),
        "auto_compact_window": _s(env, "CLAUDE_CODE_AUTO_COMPACT_WINDOW") or _s(cfg_obj, "autoCompactWindow"),
        "max_context_tokens": _s(env, "CLAUDE_CODE_MAX_CONTEXT_TOKENS"),
        "max_output_tokens": _s(env, "CLAUDE_CODE_MAX_OUTPUT_TOKENS"),
        "subagent_model": _s(env, "CLAUDE_CODE_SUBAGENT_MODEL"),
        "enable_tool_search": _s(env, "ENABLE_TOOL_SEARCH"),
        "alias_models": {
            "opus": _s(env, "ANTHROPIC_DEFAULT_OPUS_MODEL"),
            "sonnet": _s(env, "ANTHROPIC_DEFAULT_SONNET_MODEL"),
            "haiku": _s(env, "ANTHROPIC_DEFAULT_HAIKU_MODEL"),
            "small_fast": _s(env, "ANTHROPIC_SMALL_FAST_MODEL"),
        },
        "alias_capabilities": {
            "opus": _s(env, "ANTHROPIC_DEFAULT_OPUS_MODEL_SUPPORTED_CAPABILITIES"),
            "sonnet": _s(env, "ANTHROPIC_DEFAULT_SONNET_MODEL_SUPPORTED_CAPABILITIES"),
            "haiku": _s(env, "ANTHROPIC_DEFAULT_HAIKU_MODEL_SUPPORTED_CAPABILITIES"),
        },
    }


def _extract_codex_toml_model(raw_toml: Any) -> str:
    if not isinstance(raw_toml, str) or not raw_toml.strip():
        return ""
    try:
        parsed = tomllib.loads(raw_toml)
        if isinstance(parsed, dict) and isinstance(parsed.get("model"), str):
            return parsed["model"].strip()
    except ValueError:
        pass
    return ""


def read_codex_config_readonly(codex_home: Path | None = None) -> dict[str, Any]:
    """纯只读提取 Codex config.toml 中的非敏感模型与上下文参数（绝不读取 auth.json）。"""
    home = codex_home or Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    cfg = home / "config.toml"
    out: dict[str, Any] = {
        "present": False,
        "model": "",
        "reasoning_effort": "",
        "context_window": None,
        "auto_compact_token_limit": None,
    }
    if not cfg.is_file() or not core.is_safe_local_path(cfg):
        return out
    try:
        parsed = tomllib.loads(core.read_bounded_bytes(cfg, 1024 * 1024).decode("utf-8-sig"))
    except (OSError, ValueError):
        return out
    if not isinstance(parsed, dict):
        return out
    out["present"] = True
    if isinstance(parsed.get("model"), str):
        out["model"] = parsed["model"].strip()
    if isinstance(parsed.get("model_reasoning_effort"), str):
        out["reasoning_effort"] = parsed["model_reasoning_effort"].strip()
    if isinstance(parsed.get("model_context_window"), int) and not isinstance(parsed.get("model_context_window"), bool):
        out["context_window"] = parsed["model_context_window"]
    if isinstance(parsed.get("model_auto_compact_token_limit"), int) and not isinstance(parsed.get("model_auto_compact_token_limit"), bool):
        out["auto_compact_token_limit"] = parsed["model_auto_compact_token_limit"]
    return out


def read_ccswitch_readonly(
    claude_home: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """纯只读识别 Claude settings.json 与 CC Switch 多端卡片及冲突诊断（绝不写入或读取密钥）。"""
    c_home = claude_home or Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
    db = db_path or (Path.home() / ".cc-switch" / "cc-switch.db")
    info: dict[str, Any] = {
        "settings_model": "",
        "active_card": "",
        "active_model": "",
        "effective_model": "",
        "active_codex_card": "",
        "active_codex_card_model": "",
        "claude_settings_tuning": {},
        "active_card_tuning": {},
        "cards": [],
        "cards_by_app": {},
        "db_present": False,
        "schema_version": None,
        "enabled_prompts": [],
        "enabled_skills": [],
        "proxy_takeover": [],
        "warnings": [],
    }

    settings_file = c_home / "settings.json"
    if settings_file.is_file() and core.is_safe_local_path(settings_file):
        try:
            sdata = json.loads(core.read_bounded_bytes(settings_file, 1024 * 1024).decode("utf-8-sig"))
            if isinstance(sdata, dict):
                tuning = _extract_claude_tuning(sdata)
                info["claude_settings_tuning"] = tuning
                info["settings_model"] = tuning["model"]
        except (OSError, ValueError):
            pass

    if not db.is_file() or not core.is_safe_local_path(db):
        info["active_model"] = info["settings_model"]
        info["effective_model"] = info["settings_model"]
        return info

    info["db_present"] = True
    active_card_model = ""
    try:
        with tempfile.TemporaryDirectory(prefix="cae-ccswitch-ro-") as tmp:
            copy_db = Path(tmp) / "cc-switch.db"
            shutil.copy2(db, copy_db)
            for ext in ("-wal", "-shm"):
                side = db.with_name(db.name + ext)
                if side.is_file() and core.is_safe_local_path(side):
                    shutil.copy2(side, copy_db.with_name(copy_db.name + ext))
            with closing(sqlite3.connect(copy_db.as_uri() + "?mode=ro", uri=True)) as conn:
                conn.execute("PRAGMA trusted_schema=OFF")
                conn.execute("PRAGMA query_only=ON")
                ver_row = conn.execute("PRAGMA user_version").fetchone()
                if ver_row and isinstance(ver_row[0], int):
                    info["schema_version"] = ver_row[0]
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

                if "providers" in tables:
                    cols = {r[1] for r in conn.execute("PRAGMA table_info(providers)")}
                    name_col = "name" if "name" in cols else None
                    app_col = "app_type" if "app_type" in cols else None
                    cur_col = "is_current" if "is_current" in cols else None
                    cfg_col = "settings_config" if "settings_config" in cols else None
                    cat_col = "category" if "category" in cols else None
                    if name_col and cfg_col:
                        select_cols = [name_col, cfg_col]
                        if app_col:
                            select_cols.append(app_col)
                        if cur_col:
                            select_cols.append(cur_col)
                        if cat_col:
                            select_cols.append(cat_col)
                        for row in conn.execute(f"SELECT {','.join(select_cols)} FROM providers"):
                            rec = dict(zip(select_cols, row))
                            card_name = str(rec.get(name_col) or "").strip()
                            app_type = str(rec.get(app_col) or "claude").strip() if app_col else "claude"
                            is_cur = bool(rec.get(cur_col)) if cur_col else False
                            raw_cfg = rec.get(cfg_col)
                            card_model = ""
                            card_tuning: dict[str, Any] = {}
                            if isinstance(raw_cfg, str) and raw_cfg.strip():
                                try:
                                    cfg_obj = json.loads(raw_cfg)
                                    if isinstance(cfg_obj, dict):
                                        if app_type == "codex":
                                            card_model = _extract_codex_toml_model(cfg_obj.get("config"))
                                        else:
                                            card_tuning = _extract_claude_tuning(cfg_obj)
                                            card_model = card_tuning["model"]
                                except ValueError:
                                    pass
                            if not card_name:
                                continue
                            entry = {
                                "name": card_name,
                                "model": card_model,
                                "active": is_cur,
                                "category": str(rec.get(cat_col) or "") if cat_col else "",
                            }
                            info["cards_by_app"].setdefault(app_type, []).append(entry)
                            if app_type == "codex" and is_cur:
                                info["active_codex_card"] = card_name
                                info["active_codex_card_model"] = card_model
                            if app_type == "claude":
                                info["cards"].append({"name": card_name, "model": card_model, "active": is_cur})
                                if is_cur:
                                    info["active_card"] = card_name
                                    if card_tuning:
                                        info["active_card_tuning"] = card_tuning
                                    if card_model:
                                        active_card_model = card_model

                if "prompts" in tables:
                    pcols = {r[1] for r in conn.execute("PRAGMA table_info(prompts)")}
                    if {"name", "enabled"}.issubset(pcols):
                        q = "SELECT app_type, name FROM prompts WHERE enabled != 0" if "app_type" in pcols else "SELECT 'claude', name FROM prompts WHERE enabled != 0"
                        for app_t, pname in conn.execute(q):
                            info["enabled_prompts"].append({"app_type": str(app_t or ""), "name": str(pname or "")})

                if "skills" in tables:
                    scols = [r[1] for r in conn.execute("PRAGMA table_info(skills)")]
                    en_cols = [c for c in scols if c.startswith("enabled_")]
                    if "name" in scols and en_cols:
                        dir_col = "directory" if "directory" in scols else "name"
                        cond = " OR ".join(f"{c} != 0" for c in en_cols)
                        for sname, sdir in conn.execute(f"SELECT name, {dir_col} FROM skills WHERE {cond}"):
                            info["enabled_skills"].append({"name": str(sname or ""), "directory": str(sdir or "")})

                if "proxy_config" in tables:
                    xcols = {r[1] for r in conn.execute("PRAGMA table_info(proxy_config)")}
                    if "app_type" in xcols:
                        flags = [c for c in ("proxy_enabled", "live_takeover_active") if c in xcols]
                        if flags:
                            cond = " OR ".join(f"{c} != 0" for c in flags)
                            for (app_t,) in conn.execute(f"SELECT app_type FROM proxy_config WHERE {cond}"):
                                if app_t:
                                    info["proxy_takeover"].append(str(app_t))
    except (OSError, sqlite3.Error, ValueError):
        pass

    info["active_model"] = active_card_model or info["settings_model"]
    if "claude" in info["proxy_takeover"]:
        info["effective_model"] = active_card_model or info["settings_model"]
    else:
        info["effective_model"] = info["settings_model"] or active_card_model

    if info["enabled_prompts"]:
        info["warnings"].append({
            "code": "ccswitch_enabled_prompts_override_risk",
            "detail": "CC Switch 存在已启用的提示词条目，切换卡片时可能覆盖受管 CLAUDE.md 或 AGENTS.md。",
            "items": info["enabled_prompts"],
        })
    legacy_skills = [
        s for s in info["enabled_skills"]
        if "cae-harness" in s.get("name", "").casefold() or "cae-harness" in s.get("directory", "").casefold()
    ]
    if legacy_skills:
        info["warnings"].append({
            "code": "ccswitch_legacy_skill_enabled",
            "detail": "CC Switch 技能表中仍启用已退役的 cae-harness 目录，建议在界面中关闭以免回写旧技能。",
            "items": legacy_skills,
        })
    if (
        active_card_model
        and info["settings_model"]
        and active_card_model.casefold() != info["settings_model"].casefold()
        and "claude" not in info["proxy_takeover"]
    ):
        info["warnings"].append({
            "code": "claude_settings_card_model_mismatch",
            "detail": "Claude settings.json 中的模型与 CC Switch 当前激活卡片模型不一致。",
            "active_card": info["active_card"],
            "card_model": active_card_model,
            "settings_model": info["settings_model"],
        })
    return info


def probe_dsh_profile_readonly(dsh_home: Path | None = None) -> dict[str, str]:
    """只读解析 DSH profiles/{headless,desktop}/cordis.patch.yml 中的默认模型与认证来源（绝不读取密钥文件）。"""
    home = dsh_home or Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))
    for src_name, rel in (("headless_profile", "profiles/headless/cordis.patch.yml"), ("desktop_profile", "profiles/desktop/cordis.patch.yml")):
        patch_file = home / rel
        if not patch_file.is_file() or not core.is_safe_local_path(patch_file):
            continue
        try:
            text = core.read_bounded_bytes(patch_file, 256 * 1024).decode("utf-8-sig", errors="replace")
        except OSError:
            continue
        in_block = False
        in_config = False
        block_disabled = False
        found: dict[str, str] = {}
        for raw in text.splitlines():
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            if indent == 0 and stripped.startswith("- "):
                if in_block and not block_disabled and (found.get("provider") or found.get("model")):
                    return {
                        "provider": found.get("provider", ""),
                        "model": found.get("model", ""),
                        "effort": found.get("reasoningEffort", ""),
                        "source": src_name,
                    }
                in_block = False
                in_config = False
                block_disabled = False
                found = {}
                m_id = re.match(r"^-\s+id\s*:\s*([^\s#]+)", stripped)
                if m_id and m_id.group(1).strip("\"'") == "agent-default-model":
                    in_block = True
                continue
            if not in_block:
                continue
            if indent <= 2:
                in_config = False
                if re.match(r"^disabled\s*:\s*true\b", stripped, re.I):
                    block_disabled = True
                elif re.match(r"^config\s*:\s*(?:#.*)?$", stripped):
                    in_config = True
                continue
            if in_config:
                m_kv = re.match(r"^(provider|model|reasoningEffort)\s*:\s*(.+?)\s*$", stripped)
                if m_kv:
                    key = m_kv.group(1)
                    val = re.sub(r"\s+#.*$", "", m_kv.group(2)).strip().strip("\"'")
                    if val and not val.startswith("!!"):
                        found[key] = val
        if in_block and not block_disabled and (found.get("provider") or found.get("model")):
            return {
                "provider": found.get("provider", ""),
                "model": found.get("model", ""),
                "effort": found.get("reasoningEffort", ""),
                "source": src_name,
            }
    return {"provider": "", "model": "", "effort": "", "source": ""}


def resolve_dsh_auth_mode(requested: str = "auto", dsh_home: Path | None = None) -> str:
    """按显式要求或只读 DSH 桌面/无头配置解析认证模式（auto / native / saved / account）。"""
    req = (requested or "auto").strip().lower()
    if req not in ("auto", "native", "saved", "account"):
        raise ValueError(f"不支持的 DSH 认证模式: {requested}（可选: auto, native, saved, account）")
    if req != "auto":
        return req
    home = dsh_home or Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))
    prof = probe_dsh_profile_readonly(home)
    if prof["provider"] == "deepseek-account":
        return "account"
    if os.environ.get("DEEPSEEK_API_KEY"):
        return "native"
    cred = home / ".credentials.yaml"
    has_cred = cred.is_file() and cred.stat().st_size > 0
    if has_cred:
        if prof["provider"] == "deepseek-official":
            return "saved"
        return "saved"
    return "native"


def probe_auth_readiness(canon: str) -> dict[str, Any]:
    """只读检查各端本地凭据/登录文件是否存在（绝不输出任何密钥内容）。"""
    c = canonical_target(canon)
    home = Path.home()
    if c == "codex":
        codex_home = Path(os.environ.get("CODEX_HOME") or (home / ".codex"))
        ready = bool(os.environ.get("OPENAI_API_KEY") or (codex_home / "auth.json").is_file())
        return {"ready": ready, "hint": "auth.json / OPENAI_API_KEY" if ready else "未见 ~/.codex/auth.json 或 OPENAI_API_KEY"}
    if c == "claude":
        cc = read_ccswitch_readonly()
        claude_home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude"))
        ready = bool(
            os.environ.get("ANTHROPIC_API_KEY")
            or os.environ.get("ANTHROPIC_AUTH_TOKEN")
            or cc["active_model"]
            or (claude_home / "settings.json").is_file()
        )
        hint = f"CC Switch: {cc['active_card']}" if cc["active_card"] else ("settings.json / 环境变量" if ready else "未见 Claude 认证配置")
        return {"ready": ready, "hint": hint}
    if c == "dsh":
        dsh_home = Path(os.environ.get("DSH_HOME") or (home / ".dsh"))
        cred = dsh_home / ".credentials.yaml"
        has_cred = cred.is_file() and cred.stat().st_size > 0
        prof = probe_dsh_profile_readonly(dsh_home)
        has_env = bool(os.environ.get("DEEPSEEK_API_KEY"))
        has_account_profile = prof["provider"] == "deepseek-account"
        configured = bool(has_env or has_cred or has_account_profile)
        if has_account_profile:
            auth_source = prof["source"] or "desktop_profile"
            hint = "桌面账号配置 (deepseek-account，优先于环境变量)" if has_env else "桌面账号配置 (deepseek-account)"
        elif has_env:
            auth_source = "env_api_key"
            hint = "环境变量 DEEPSEEK_API_KEY"
        elif has_cred:
            auth_source = "credentials_file"
            hint = ".credentials.yaml"
        else:
            auth_source = "none"
            hint = "未见桌面账号配置、DEEPSEEK_API_KEY 或 .credentials.yaml"
        return {
            "ready": configured,
            "auth_configured": configured,
            "auth_verified": False,
            "auth_source": auth_source,
            "hint": hint,
            "provider": prof["provider"],
            "auth_mode": resolve_dsh_auth_mode("auto", dsh_home),
        }
    # agy
    gem = home / ".gemini"
    ready = any((gem / p).exists() for p in ("antigravity", "oauth_creds.json", "antigravity-cli"))
    return {"ready": ready, "hint": "本机 Antigravity 登录态" if ready else "未见 ~/.gemini 登录目录"}


def default_profile_path() -> Path:
    here = Path(__file__).resolve()
    candidates = [
        here.parent.parent / "fleet_profile.json",  # deployed: skills/cae-interop/scripts/catalog.py -> skills/cae-interop/fleet_profile.json
        here.parents[2] / "template" / "skills" / "cae-interop" / "fleet_profile.json",  # repo layout
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return candidates[0]


def model_supports_client(meta: Any, canon: str) -> bool:
    """判断模型配置条目是否适用于指定规范客户端（支持单端 agent 与多端 compatible_agents）。"""
    if not isinstance(meta, dict):
        return False
    if meta.get("agent") == canon:
        return True
    compat = meta.get("compatible_agents")
    return isinstance(compat, list) and canon in compat


def _load_models_for_client(canon: str, profile: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    home = Path.home()
    models: dict[str, dict[str, Any]] = {}
    cache_client_ver = ""

    def register(slug: str, source: str, *, display: str = "", levels: list[str] | None = None, active: bool = False) -> None:
        s = (slug or "").strip()
        if not s:
            return
        key = s.casefold()
        row = models.setdefault(key, {"slug": s, "display": display or s, "source": source, "efforts": [], "active": False})
        if source == "local_catalog" or row["source"] == "profile":
            row["slug"] = s
            row["source"] = source
            if display:
                row["display"] = display
        if levels:
            row["efforts"] = [lv for lv in levels if lv in ALL_EFFORTS]
        if active:
            row["active"] = True

    matrix = profile.get("subscription_matrix", {}).get("models", {})
    for slug, meta in matrix.items():
        if model_supports_client(meta, canon) and meta.get("enabled", True):
            register(slug, "profile", levels=list(meta.get("supported_efforts") or []))

    rules = profile.get("client_catalog_rules", {}).get(canon, {})
    for bm in rules.get("builtin_models", []):
        if isinstance(bm, dict) and bm.get("slug"):
            register(bm["slug"], "profile", display=str(bm.get("display_name") or ""), levels=list(bm.get("supported_efforts") or []))

    if canon == "codex":
        codex_home = Path(os.environ.get("CODEX_HOME") or (home / ".codex"))
        cache = codex_home / "models_cache.json"
        if cache.is_file() and core.is_safe_local_path(cache):
            try:
                data = json.loads(core.read_bounded_bytes(cache, 4 * 1024 * 1024).decode("utf-8-sig"))
                if isinstance(data, dict):
                    cache_client_ver = str(data.get("client_version") or "")
                    for item in data.get("models") or []:
                        if isinstance(item, dict) and item.get("slug") and item.get("visibility", "list") != "hide":
                            effs = [
                                str(lv.get("effort") if isinstance(lv, dict) else lv).lower()
                                for lv in (item.get("supported_reasoning_levels") or item.get("supported_efforts") or [])
                            ]
                            register(str(item["slug"]), "local_catalog", display=str(item.get("display_name") or ""), levels=effs)
            except (OSError, ValueError):
                pass
        cfg = codex_home / "config.toml"
        if cfg.is_file() and core.is_safe_local_path(cfg):
            try:
                parsed = tomllib.loads(core.read_bounded_bytes(cfg, 1024 * 1024).decode("utf-8-sig"))
                if isinstance(parsed.get("model"), str):
                    register(parsed["model"], "client_config", active=True)
            except (OSError, ValueError):
                pass

    elif canon == "agy":
        for rel in ("antigravity/model_catalog.json", "antigravity-cli/model_catalog.json", "antigravity/cae_usage_cache.json"):
            p = home / ".gemini" / rel
            if not (p.is_file() and core.is_safe_local_path(p)):
                continue
            try:
                data = json.loads(core.read_bounded_bytes(p, 4 * 1024 * 1024).decode("utf-8-sig"))
                if isinstance(data, dict) and isinstance(data.get("models"), list):
                    cache_client_ver = str(data.get("client_version") or "")
                    for item in data["models"]:
                        if isinstance(item, dict) and item.get("slug"):
                            register(str(item["slug"]), "local_catalog", display=str(item.get("display_name") or ""))
                    break
            except (OSError, ValueError):
                pass

    elif canon == "claude":
        cc = read_ccswitch_readonly()
        eff_model = cc.get("effective_model") or cc["active_model"]
        if eff_model:
            active_src = "provider_card" if ("claude" in cc["proxy_takeover"] and cc["active_card"]) else "client_config"
            register(eff_model, active_src, active=True)
        tuning = cc.get("claude_settings_tuning") or {}
        if tuning.get("subagent_model"):
            register(str(tuning["subagent_model"]), "client_config")
        for slot_model in (tuning.get("alias_models") or {}).values():
            if slot_model:
                register(str(slot_model), "client_config")
        for card in cc["cards"]:
            if card.get("model"):
                card_active = bool(card.get("active")) and (
                    "claude" in cc["proxy_takeover"] or not cc["settings_model"]
                )
                register(card["model"], "provider_card", active=card_active)

    elif canon == "dsh":
        dsh_home = Path(os.environ.get("DSH_HOME") or (home / ".dsh"))
        prof = probe_dsh_profile_readonly(dsh_home)
        if prof["model"]:
            register(prof["model"], "client_config", active=True)
        cfg = dsh_home / "config.json"
        if cfg.is_file() and core.is_safe_local_path(cfg):
            try:
                data = json.loads(core.read_bounded_bytes(cfg, 512 * 1024).decode("utf-8-sig"))
                if isinstance(data, dict) and isinstance(data.get("model"), str):
                    register(data["model"], "client_config", active=True)
            except (OSError, ValueError):
                pass

    full_name = "antigravity" if canon == "agy" else canon
    native_cfg = (profile.get("native_agent_profiles") or {}).get(full_name) or {}
    pref_model = str(native_cfg.get("main_model") or "").strip().casefold()
    pref_family = str(native_cfg.get("main_model_family") or "").strip().casefold()

    def _is_preferred(m: dict[str, Any]) -> bool:
        slug_l = m["slug"].casefold()
        if pref_model and slug_l == pref_model:
            return True
        if pref_family and pref_family in slug_l:
            return True
        return False

    return sorted(
        models.values(),
        key=lambda m: (not m["active"], not _is_preferred(m), m["source"] != "local_catalog", m["slug"]),
    ), cache_client_ver


def discover_fleet(profile_path: Path | None = None) -> dict[str, Any]:
    """统一探测四客户端可执行程序、版本、模型目录、CC Switch 只读状态及凭据就绪态。"""
    ppath = profile_path or default_profile_path()
    profile = core.load_profile_with_local(ppath) if ppath.is_file() else {}
    clients: dict[str, Any] = {}
    for canon in CLIENTS:
        bin_info = resolve_client_binary(canon)
        auth_info = probe_auth_readiness(canon)
        models, cache_ver = _load_models_for_client(canon, profile)
        entry: dict[str, Any] = {
            "installed": bin_info["installed"],
            "cli_path": bin_info["path"],
            "cli_version": bin_info["version"],
            "cli_installations": bin_info.get("installations", []),
            "cache_client_version": cache_ver,
            "auth_ready": auth_info["ready"],
            "auth_hint": auth_info["hint"],
            "models": models,
        }
        if canon == "claude":
            entry["cc_switch"] = read_ccswitch_readonly()
        clients[canon] = entry
    return {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "clients": clients,
    }


def resolve_model_and_effort(
    canon: str,
    query: str = "",
    effort: str = "",
    *,
    profile_path: Path | None = None,
) -> tuple[str, str, str]:
    """按别名、完整型号或默认首选解析目标模型与推理挡位，不因补丁号微小差异直接报错阻断。"""
    c = canonical_target(canon)
    if effort and effort not in ALL_EFFORTS:
        raise ValueError(f"无效的推理挡位: {effort}")
    ppath = profile_path or default_profile_path()
    profile = core.load_profile_with_local(ppath) if ppath.is_file() else {}
    rules = profile.get("client_catalog_rules", {}).get(c, {})
    aliases = {str(k).strip().casefold(): str(v).strip() for k, v in (rules.get("alias_map") or {}).items()}
    models, _cache_ver = _load_models_for_client(c, profile)
    by_key = {m["slug"].casefold(): m for m in models}

    raw = (query or "").strip()
    norm = raw.casefold()
    if not raw or norm in ("latest", "best", "auto", "最新", "最高"):
        active = next((m for m in models if m["active"]), None)
        chosen = active or (models[0] if models else None)
        if not chosen:
            return "", effort, "client_default"
        if effort and chosen["efforts"] and effort not in chosen["efforts"]:
            raise ValueError(f"模型 {chosen['slug']} 未声明支持挡位 {effort}")
        eff = effort or (next((e for e in AUTO_EFFORTS if e in chosen["efforts"]), "") if chosen["efforts"] else "")
        return chosen["slug"], eff, chosen["source"]

    mapped = aliases.get(norm, raw)
    hit = by_key.get(mapped.casefold())
    if hit:
        if effort and hit["efforts"] and effort not in hit["efforts"]:
            raise ValueError(f"模型 {hit['slug']} 未声明支持挡位 {effort}")
        eff = effort or (next((e for e in AUTO_EFFORTS if e in hit["efforts"]), "") if hit["efforts"] else "")
        return hit["slug"], eff, hit["source"]

    # 未收录型号按原样传递给 CLI，不做静默降级替换
    return mapped, effort, "explicit_passthrough"

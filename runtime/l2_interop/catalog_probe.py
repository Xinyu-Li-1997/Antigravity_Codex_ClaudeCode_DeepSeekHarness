# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五端配置、CC Switch、DSH 与 OpenCode 纯只读解析与凭据脱敏辅助模块（Python 3.14 标准库）。"""

from __future__ import annotations

import json, os, re, sqlite3, sys, time, tomllib, urllib.parse
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if not __package__ and (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file():
    if str(_SCRIPTS.parent.parent) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    if _exc.__traceback__.tb_next is not None:
        raise
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    import core  # type: ignore[no-redef]

ALL_EFFORTS = ("none", "off", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent")
_MODEL_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,255}")
_OC_ENV_TEMPLATE_RE = re.compile(r"\{env:([^}]*)\}")
_OC_DOLLAR_ENV_RE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")
_SQL_ENABLED_COL_RE = re.compile(r"enabled_[A-Za-z0-9_]+")
_MAX_CCSWITCH_DB_BYTES = 512 * 1024 * 1024
_OPENCODE_SAFE_CRED_TYPE_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
_OPENCODE_PROVIDER_ENV_MAP: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",), "deepseek": ("DEEPSEEK_API_KEY",),
    "google": ("GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY"), "opencode": ("OPENCODE_API_KEY",),
}


def _canonical_opencode_provider_slug(pid: str, mid: str) -> str:
    """将 OpenCode 供应商标识与可含多段斜杠的模型标识统一规范化为 <provider_id>/<model_id>。"""
    p_clean = str(pid or "").strip()
    m_clean = str(mid or "").strip()
    if not p_clean or not m_clean:
        return ""
    if m_clean.casefold().startswith(f"{p_clean.casefold()}/"):
        return m_clean
    return f"{p_clean}/{m_clean}"


def split_model_and_variant(model: str, canon: str = "") -> tuple[str, str]:
    """拆分并严格校验模型标识与可选 `#variant` 推理挡位后缀，拦截前导连字符、换行、空字节与命令元字符。"""
    if not model:
        return "", ""
    if any(ch in model for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"无效的模型标识: {model!r}")
    cleaned = model.strip()
    if not cleaned:
        return "", ""
    if "#" in cleaned:
        if cleaned.count("#") > 1:
            raise ValueError(f"无效的模型标识: {model!r}")
        base_raw, var_raw = cleaned.split("#", 1)
        if not base_raw or not var_raw or not _MODEL_NAME_RE.fullmatch(base_raw):
            raise ValueError(f"无效的模型标识: {model!r}")
        try:
            var_clean = validate_effort(var_raw, canon)
        except ValueError as exc:
            raise ValueError(f"无效的模型变体挡位: {model!r}") from exc
        return base_raw, var_clean
    if not _MODEL_NAME_RE.fullmatch(cleaned):
        raise ValueError(f"无效的模型标识: {model!r}")
    return cleaned, ""


def validate_model_name(model: str) -> str:
    """校验模型标识语法，允许 `[1m]`、`provider/model` 及可选 `#variant` 后缀，并拦截前导连字符与控制或元字符。"""
    base, variant = split_model_and_variant(model)
    if not base:
        return ""
    return f"{base}#{variant}" if variant else base


def validate_effort(effort: str, canon: str = "") -> str:
    """按严格白名单校验推理挡位，并对 agy 执行 off 至 none 归一化。"""
    if not effort:
        return ""
    if any(ch in effort for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"无效的推理挡位: {effort!r}")
    cleaned = effort.strip().lower()
    if not cleaned:
        return ""
    if cleaned not in ALL_EFFORTS:
        raise ValueError(f"无效的推理挡位: {effort!r}")
    if canon == "agy" and cleaned == "off":
        return "none"
    return cleaned


def parse_token_count(raw: Any) -> int | None:
    """将整数或带 k 或 m 后缀的字符串解析为正整数 Token 数量。"""
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw if 0 < raw <= sys.float_info.max else None
    text = str(raw).strip().replace("_", "")
    if not text:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kKmM])?", text)
    if not m:
        return None
    whole, _, frac = m[1].partition(".")
    digits = {"k": 3, "m": 6}.get((m[2] or "").lower(), 0)
    try:
        out = int(whole + frac[:digits].ljust(digits, "0"))
    except ValueError:
        return None
    return out if 0 < out <= sys.float_info.max else None


def canonical_target(target: str) -> str:
    t = (target or "").strip().lower()
    if t in ("agy", "antigravity"):
        return "agy"
    if t in ("dsh", "deepseek"):
        return "dsh"
    if t in ("opencode", "oc"):
        return "opencode"
    if t in ("codex", "claude"):
        return t
    raise ValueError(f"不支持的目标客户端: {target}（可选: agy, codex, claude, dsh, opencode）")


def _claude_base_key(raw_model: Any) -> str:
    txt = str(raw_model or "").strip()
    if not txt:
        return ""
    try:
        return split_model_and_variant(txt, "claude")[0].casefold()
    except ValueError:
        return txt.split("#", 1)[0].strip().casefold()


_CC_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CC_SECRET_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:sk-(?:proj-|ant-)?[A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z_-]{16,}|AKIA[0-9A-Z]{16}"
    r"|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|glpat-[A-Za-z0-9_-]{12,}|hf_[A-Za-z0-9]{12,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}|ya29\.[0-9A-Za-z_-]{12,}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9._-]{10,}"
    r"|Bearer[ \t]+[A-Za-z0-9._+/=~-]{12,})(?![A-Za-z0-9_-])"
)
_CC_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
_CC_WSL_UNC_HOME_RE = re.compile(r"(?i)(?:\\\\|//)wsl(?:\.localhost|\$)[\\/]+[^\\/\s\"'),;\]]+[\\/]+home[\\/]+[^\\/\s\"'),;\]]+")
_CC_WIN_HOME_RE = re.compile(r"(?i)[A-Za-z]:[\\/]+Users[\\/]+(?:[^\\/\s\"'),;\]]+(?: [^\s\\/\"'),;\]]+){0,2}(?=[\\/])|[^\\/\s\"'),;\]]+)")
_CC_UNIX_HOME_RE = re.compile(r"(?<![A-Za-z0-9_])(?:/mnt/[A-Za-z]/[Uu]sers|/(?:home|Users))/(?:[^/\s\"'),;\]]+(?: [^\s/\"'),;\]]+){0,2}(?=/)|[^/\s\"'),;\]]+)")
_CC_MIDDOT_SUFFIX_RE = re.compile(r"\s*[·•]\s*\S[^\r\n]*$")
_CC_ACCT_TOKEN_RE = re.compile(r"(?i)(-acct-)[A-Za-z0-9._-]+")
_CC_MANAGED_PREFIX_RE = re.compile(r"(?i)\b(managed|acct|oauth):[^\s,;)\]}>]+")
_CC_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_CC_SAFE_CJK_WORDS: tuple[str, ...] = (
    "硅基流动", "月之暗面", "官方版", "子代理", "主路由", "官方", "默认", "代理", "路由", "中转", "测试", "备用", "本地", "直连", "高速",
    "账号", "订阅", "按量", "余额", "国际", "国内", "算力", "模型", "智谱", "通义", "百炼", "火山", "硅基", "深求", "个人", "企业", "团队", "兼容", "主力", "主", "副",
)
_CC_SAFE_CJK_PATTERN = re.compile("|".join(re.escape(w) for w in _CC_SAFE_CJK_WORDS))


def _redact_url(url: str) -> str:
    """剥离端点 URL 中的 userinfo 凭据、查询参数与片段，保留协议、主机、端口与脱敏路径。"""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urllib.parse.urlsplit(raw)
    except ValueError:
        return "<INVALID_URL>"
    if not parts.scheme or not parts.netloc:
        cleaned = raw.split("#", 1)[0].split("?", 1)[0]
        if "@" in cleaned:
            cleaned = cleaned.rsplit("@", 1)[-1]
        return _CC_SECRET_RE.sub("<REDACTED_KEY>", cleaned)
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = f"{host}:{port}" if port is not None else host
    path = _CC_SECRET_RE.sub("<REDACTED_KEY>", parts.path or "")
    return urllib.parse.urlunsplit((parts.scheme, netloc, path, "", ""))


def redact_ccswitch_label(label: str, provider_id: str = "") -> str:
    """自动脱敏 CC Switch 卡片、提示词与服务标签中的密钥、邮箱、手机号、用户路径及个人姓名。"""
    raw = (label or "").strip()
    if not raw:
        return ""
    for fn in (_CC_SECRET_RE, "<REDACTED_KEY>"), (_CC_EMAIL_RE, "<EMAIL>"), (_CC_PHONE_RE, "<PHONE>"), (_CC_WSL_UNC_HOME_RE, "<USER_HOME>"), (_CC_WIN_HOME_RE, "<USER_HOME>"), (_CC_UNIX_HOME_RE, "<USER_HOME>"), (_CC_ACCT_TOKEN_RE, r"\1<REDACTED>"), (_CC_MANAGED_PREFIX_RE, r"\1:<REDACTED>"), (_CC_MIDDOT_SUFFIX_RE, " · <REDACTED>"):
        raw = fn[0].sub(fn[1], raw)
    out = raw

    def _redact_cjk_run(match: re.Match[str]) -> str:
        seq = match.group(0)
        pos = 0
        parts: list[str] = []
        for m_safe in _CC_SAFE_CJK_PATTERN.finditer(seq):
            if m_safe.start() > pos:
                if not parts or parts[-1] != "<REDACTED>":
                    parts.append("<REDACTED>")
            parts.append(m_safe.group(0))
            pos = m_safe.end()
        if pos < len(seq):
            if not parts or parts[-1] != "<REDACTED>":
                parts.append("<REDACTED>")
        return "".join(parts)

    out = _CC_CJK_RUN_RE.sub(_redact_cjk_run, out)
    pid = (provider_id or "").strip().lower()
    is_acct = ("-acct-" in pid) or pid.startswith(("managed:", "acct:", "oauth:"))
    if is_acct and "<EMAIL>" not in out and "<REDACTED>" not in out:
        if re.search(r"\([^()]+\)\s*$", out):
            out = re.sub(r"\([^()]+\)\s*$", "(<REDACTED>)", out)
        elif not out.lower().endswith(("official", "default")):
            out = "<REDACTED>"
    return out


def _extract_claude_tuning(cfg_obj: dict[str, Any]) -> dict[str, Any]:
    """从 Claude settings.json 或 CC Switch 卡片中提取非敏感模型与上下文调优参数（绝不触碰密钥）。"""
    env = cfg_obj.get("env") if isinstance(cfg_obj.get("env"), dict) else {}

    def _s(mapping: dict[str, Any], key: str) -> str:
        val = mapping.get(key)
        return str(val).strip() if isinstance(val, (str, int, float)) and not isinstance(val, bool) else ""

    model = next(
        (v for v in (_s(cfg_obj, "model"), _s(cfg_obj, "primaryModel"), *(
            _s(env, f"ANTHROPIC_{k}") for k in ("MODEL", "DEFAULT_FABLE_MODEL", "DEFAULT_SONNET_MODEL", "DEFAULT_OPUS_MODEL", "DEFAULT_HAIKU_MODEL")
        )) if v),
        "",
    )
    raw_ms = cfg_obj.get("modelSettings")
    model_settings_efforts = {
        mk.strip(): meff
        for mk, mv in (raw_ms.items() if isinstance(raw_ms, dict) else ())
        if isinstance(mk, str) and mk.strip() and isinstance(mv, dict) and (meff := _s(mv, "effortLevel"))
    }
    return {
        "base_url": _redact_url(_s(env, "ANTHROPIC_BASE_URL")), "model": model,
        "effort_level": _s(env, "CLAUDE_CODE_EFFORT_LEVEL"), "settings_effort_level": _s(cfg_obj, "effortLevel"),
        "subagent_effort": _s(env, "CLAUDE_CODE_SUBAGENT_EFFORT"), "always_enable_effort": _s(env, "CLAUDE_CODE_ALWAYS_ENABLE_EFFORT"),
        "auto_compact_window": _s(env, "CLAUDE_CODE_AUTO_COMPACT_WINDOW") or _s(cfg_obj, "autoCompactWindow"),
        "max_context_tokens": _s(env, "CLAUDE_CODE_MAX_CONTEXT_TOKENS"), "max_output_tokens": _s(env, "CLAUDE_CODE_MAX_OUTPUT_TOKENS"),
        "subagent_model": _s(env, "CLAUDE_CODE_SUBAGENT_MODEL"), "enable_tool_search": _s(env, "ENABLE_TOOL_SEARCH"),
        "model_settings_efforts": model_settings_efforts,
        "alias_models": {"fable": _s(env, "ANTHROPIC_DEFAULT_FABLE_MODEL"), "opus": _s(env, "ANTHROPIC_DEFAULT_OPUS_MODEL"), "sonnet": _s(env, "ANTHROPIC_DEFAULT_SONNET_MODEL"), "haiku": _s(env, "ANTHROPIC_DEFAULT_HAIKU_MODEL"), "small_fast": _s(env, "ANTHROPIC_SMALL_FAST_MODEL")},
        "alias_capabilities": {k: _s(env, f"ANTHROPIC_DEFAULT_{k.upper()}_MODEL_SUPPORTED_CAPABILITIES") for k in ("fable", "opus", "sonnet", "haiku")},
    }


def _extract_agy_ccswitch_card(cfg_obj: dict[str, Any]) -> dict[str, Any]:
    env = cfg_obj.get("env") if isinstance(cfg_obj.get("env"), dict) else {}
    cfg = cfg_obj.get("config") if isinstance(cfg_obj.get("config"), dict) else {}
    raw_model = cfg.get("model") if "model" in cfg else cfg_obj.get("model")
    model_name = str(raw_model.get("name") or raw_model.get("slug") or "").strip() if isinstance(raw_model, dict) else (raw_model.strip() if isinstance(raw_model, str) else "")
    model_provider = str(cfg.get("modelProvider") or cfg_obj.get("modelProvider") or "").strip()
    has_api_override = bool(
        model_provider.casefold() == "gemini"
        or any(bool(str(env.get(k) or "").strip()) for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GEMINI_BASE_URL"))
        or str(env.get("GOOGLE_GENAI_USE_VERTEXAI") or "").strip().lower() in ("1", "true", "yes", "on")
        or any(bool(str(d.get(k) or "").strip()) for d in (cfg_obj, cfg) for k in ("apiKey", "api_key", "baseUrl", "base_url", "url"))
    )
    return {"model": model_name, "model_provider": model_provider, "has_api_override": has_api_override}


def _extract_codex_toml_model(raw_toml: Any) -> str:
    if not isinstance(raw_toml, str) or not raw_toml.strip():
        return ""
    try:
        parsed = tomllib.loads(raw_toml)
        if isinstance(parsed, dict) and isinstance(parsed.get("model"), str):
            return parsed["model"].strip()
    except (ValueError, RecursionError):
        pass
    return ""


def read_codex_config_readonly(codex_home: Path | None = None) -> dict[str, Any]:
    """纯只读提取 Codex config.toml 中的非敏感模型、上下文与特性开关参数（绝不读取 auth.json）。"""
    home = codex_home or Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    cfg = home / "config.toml"
    out: dict[str, Any] = {"present": False, "model": "", "reasoning_effort": "", "context_window": None, "auto_compact_token_limit": None, "windows_sandbox": "", "features": {}}
    if not core.is_safe_local_path(cfg) or not core.win_fs_path(cfg).is_file():
        return out
    try:
        parsed = tomllib.loads(core.read_bounded_bytes(cfg, 1024 * 1024).decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return out
    if not isinstance(parsed, dict):
        return out
    out["present"] = True
    if isinstance(parsed.get("model"), str):
        out["model"] = parsed["model"].strip(" \t")
    if isinstance(parsed.get("model_reasoning_effort"), str):
        out["reasoning_effort"] = parsed["model_reasoning_effort"].strip()
    if isinstance(parsed.get("model_context_window"), int) and not isinstance(parsed.get("model_context_window"), bool):
        out["context_window"] = parsed["model_context_window"]
    if isinstance(parsed.get("model_auto_compact_token_limit"), int) and not isinstance(parsed.get("model_auto_compact_token_limit"), bool):
        out["auto_compact_token_limit"] = parsed["model_auto_compact_token_limit"]
    raw_windows = parsed.get("windows")
    if isinstance(raw_windows, dict) and raw_windows.get("sandbox") in ("elevated", "unelevated"):
        out["windows_sandbox"] = str(raw_windows["sandbox"])
    raw_features = parsed.get("features")
    if isinstance(raw_features, dict):
        out["features"] = {
            str(k).strip(): v
            for k, v in raw_features.items()
            if isinstance(k, str) and k.strip() and isinstance(v, bool)
        }
    return out


def _read_catalog_db(
    path: Path, limit: int, reader: Callable[[sqlite3.Connection, set[str]], dict[str, Any]],
) -> tuple[dict[str, Any], str]:
    """只发布完整快照，读取失败时不混入上次尝试的部分结果。"""
    for attempt in range(2):
        try:
            if not core.is_safe_local_path(path) or not core.win_fs_path(path).is_file():
                raise ValueError("数据库路径不安全或已不存在")
            with core.readonly_sqlite_snapshot(path, max_bytes=limit) as conn:
                conn.execute("PRAGMA trusted_schema=OFF")
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                return reader(conn, tables), ""
        except (sqlite3.Error, OSError, ValueError) as exc:
            if not attempt and isinstance(exc, (sqlite3.DatabaseError, OSError)):
                time.sleep(0.05)
                continue
            return {}, redact_ccswitch_label(f"{type(exc).__name__}: {exc}")[:240]
    raise AssertionError("数据库读取循环未返回")


def _ccswitch_defaults() -> dict[str, Any]:
    return {
        "active_card": "",
        "active_model": "",
        "effective_model": "",
        "active_codex_card": "",
        "active_codex_card_model": "",
        "active_agy_card": "",
        "active_agy_card_model": "",
        "active_agy_card_category": "",
        "agy_takeover_active": False,
        "active_cards_by_app": {},
        "active_card_tuning": {},
        "cards": [],
        "cards_by_app": {},
        "schema_version": None,
        "mcp_servers": [],
        "enabled_prompts": [],
        "prompt_counts_by_app": {},
        "enabled_skills": [],
        "skill_count": 0,
        "proxy_takeover": [],
        "proxy_configs": {},
    }


def _read_ccswitch_tables(conn: sqlite3.Connection, tables: set[str]) -> dict[str, Any]:
    data = _ccswitch_defaults()
    ver_row = conn.execute("PRAGMA user_version").fetchone()
    if ver_row and isinstance(ver_row[0], int):
        data["schema_version"] = ver_row[0]

    if "providers" in tables:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(providers)")}
        if {"name", "settings_config"} <= cols:
            fields = ("name", "settings_config", "id", "app_type", "is_current", "category")
            select_cols = [c for c in fields if c in cols]
            q_select = ",".join(core.quote_sqlite_ident(c) for c in select_cols)
            for row in conn.execute(f"SELECT {q_select} FROM providers"):
                rec = dict(zip(select_cols, row))
                prov_id = str(rec.get("id") or "").strip()
                raw_card_name = str(rec.get("name") or "").strip()
                if not raw_card_name:
                    continue
                card_name = redact_ccswitch_label(raw_card_name, prov_id)
                app_type = str(rec.get("app_type") or "claude").strip()
                is_cur = bool(rec.get("is_current"))
                raw_cfg = rec["settings_config"]
                card_model = ""
                card_tuning: dict[str, Any] = {}
                agy_meta: dict[str, Any] = {}
                if isinstance(raw_cfg, str) and raw_cfg.strip():
                    try:
                        cfg_obj = json.loads(raw_cfg)
                        if isinstance(cfg_obj, dict):
                            if app_type == "codex":
                                card_model = _extract_codex_toml_model(cfg_obj.get("config"))
                            elif app_type == "agy":
                                agy_meta = _extract_agy_ccswitch_card(cfg_obj)
                                card_model = agy_meta["model"]
                            else:
                                card_tuning = _extract_claude_tuning(cfg_obj)
                                card_model = card_tuning["model"]
                    except (ValueError, RecursionError):
                        card_model = ""
                category = str(rec.get("category") or "")
                entry = {"name": card_name, "model": card_model, "category": category}
                data["cards_by_app"].setdefault(app_type, []).append({**entry, "active": is_cur})
                if is_cur:
                    active_entry = entry
                    if card_tuning.get("base_url"):
                        active_entry["base_url"] = _redact_url(card_tuning["base_url"])
                    if agy_meta.get("model_provider"):
                        active_entry["model_provider"] = agy_meta["model_provider"]
                    data["active_cards_by_app"][app_type] = active_entry
                if is_cur and app_type in ("codex", "agy"):
                    data[f"active_{app_type}_card"] = card_name
                    data[f"active_{app_type}_card_model"] = card_model
                    if app_type == "agy":
                        data["active_agy_card_category"] = category
                        if category.strip().lower() not in ("", "official") or agy_meta.get("has_api_override"):
                            data["agy_takeover_active"] = True
                elif app_type == "claude":
                    data["cards"].append({"name": card_name, "model": card_model, "active": is_cur})
                    if is_cur:
                        data["active_card"] = card_name
                        data["active_card_tuning"] = card_tuning
                        data["active_model"] = card_model

    if "mcp_servers" in tables:
        mcols = [str(r[1]) for r in conn.execute("PRAGMA table_info(mcp_servers)") if isinstance(r[1], str)]
        en_mcols = [c for c in mcols if _SQL_ENABLED_COL_RE.fullmatch(c)]
        sel_mcols = [c for c in ("id", "name", "server_config", *en_mcols) if c in mcols]
        if "name" in sel_mcols or "id" in sel_mcols:
            q_mcols = ",".join(core.quote_sqlite_ident(c) for c in sel_mcols)
            for row in conn.execute(f"SELECT {q_mcols} FROM mcp_servers"):
                mrec = dict(zip(sel_mcols, row))
                mid = redact_ccswitch_label(str(mrec.get("id") or ""))
                mname = redact_ccswitch_label(str(mrec.get("name") or mid))
                mtype = ""
                cmd_base = ""
                raw_sc = mrec.get("server_config")
                if isinstance(raw_sc, str) and raw_sc.strip():
                    try:
                        sc_obj = json.loads(raw_sc)
                        if isinstance(sc_obj, dict):
                            mtype = str(sc_obj.get("type") or "").strip()
                            raw_cmd = str(sc_obj.get("command") or "").strip()
                            if raw_cmd:
                                cmd_base = Path(raw_cmd.replace("\\", "/")).name
                    except (ValueError, RecursionError):
                        pass
                enabled_apps = sorted(c.removeprefix("enabled_") for c in en_mcols if bool(mrec.get(c)))
                data["mcp_servers"].append({"id": mid or mname, "name": mname or mid, "type": mtype, "command_name": cmd_base, "enabled_apps": enabled_apps})

    if "prompts" in tables:
        pcols = {r[1] for r in conn.execute("PRAGMA table_info(prompts)")}
        if {"name", "enabled"}.issubset(pcols):
            q = "SELECT app_type, name, enabled FROM prompts" if "app_type" in pcols else "SELECT 'claude', name, enabled FROM prompts"
            for app_t, pname, pen in conn.execute(q):
                app_key = str(app_t or "claude")
                data["prompt_counts_by_app"][app_key] = data["prompt_counts_by_app"].get(app_key, 0) + 1
                if pen:
                    data["enabled_prompts"].append({"app_type": app_key, "name": redact_ccswitch_label(str(pname or ""))})

    if "skills" in tables:
        scols = [str(r[1]) for r in conn.execute("PRAGMA table_info(skills)") if isinstance(r[1], str)]
        en_cols = [c for c in scols if _SQL_ENABLED_COL_RE.fullmatch(c)]
        cnt_row = conn.execute("SELECT COUNT(*) FROM skills").fetchone()
        data["skill_count"] = int(cnt_row[0]) if cnt_row and isinstance(cnt_row[0], int) else 0
        if "name" in scols and en_cols:
            dir_col = "directory" if "directory" in scols else "name"
            cond = " OR ".join(f"{core.quote_sqlite_ident(c)} != 0" for c in en_cols)
            sel_scols = ["name", dir_col, *en_cols]
            q_scols = ",".join(core.quote_sqlite_ident(c) for c in sel_scols)
            for srow in conn.execute(f"SELECT {q_scols} FROM skills WHERE {cond}"):
                en_apps = sorted(c.removeprefix("enabled_") for c, val in zip(en_cols, srow[2:]) if bool(val))
                data["enabled_skills"].append({"name": redact_ccswitch_label(str(srow[0] or "")), "directory": redact_ccswitch_label(str(srow[1] or "")), "enabled_apps": en_apps})

    if "proxy_config" in tables:
        xcols = {r[1] for r in conn.execute("PRAGMA table_info(proxy_config)")}
        if "app_type" in xcols:
            sel_xcols = [c for c in ("app_type", "enabled", "proxy_enabled", "live_takeover_active", "auto_failover_enabled") if c in xcols]
            q_xcols = ",".join(core.quote_sqlite_ident(c) for c in sel_xcols)
            for xrow in conn.execute(f"SELECT {q_xcols} FROM proxy_config"):
                xrec = dict(zip(sel_xcols, xrow))
                if not (app_t := str(xrec.get("app_type") or "").strip()):
                    continue
                live_en = bool(xrec.get("live_takeover_active"))
                data["proxy_configs"][app_t] = {"enabled": bool(xrec.get("enabled")), "proxy_enabled": bool(xrec.get("proxy_enabled")), "live_takeover_active": live_en, "auto_failover_enabled": bool(xrec.get("auto_failover_enabled"))}
                if live_en:
                    data["proxy_takeover"].append(app_t)
    if "agy" in data["proxy_takeover"]:
        data["agy_takeover_active"] = True
    return data


def read_ccswitch_readonly(
    claude_home: Path | None = None,
    db_path: Path | None = None,
    max_bytes: int = _MAX_CCSWITCH_DB_BYTES,
) -> dict[str, Any]:
    """纯只读识别 Claude settings.json 与 CC Switch 多端卡片及冲突诊断（绝不写入或读取密钥）。"""
    c_home = claude_home or Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
    db = db_path or (Path.home() / ".cc-switch" / "cc-switch.db")
    info: dict[str, Any] = {
        **_ccswitch_defaults(),
        "settings_model": "", "claude_settings_tuning": {}, "db_present": False,
        "read_error": "", "warnings": [],
    }

    settings_file = c_home / "settings.json"
    if core.is_safe_local_path(settings_file) and core.win_fs_path(settings_file).is_file():
        try:
            sdata = json.loads(core.read_bounded_bytes(settings_file, 1024 * 1024).decode("utf-8-sig"))
            if isinstance(sdata, dict):
                tuning = _extract_claude_tuning(sdata)
                info["claude_settings_tuning"] = tuning
                info["settings_model"] = tuning["model"]
        except (OSError, ValueError, RecursionError):
            pass

    if not core.is_safe_local_path(db) or not core.win_fs_path(db).is_file():
        info["active_model"] = info["settings_model"]
        info["effective_model"] = info["settings_model"]
        return info

    info["db_present"] = True
    snapshot, read_error = _read_catalog_db(db, max_bytes, _read_ccswitch_tables)
    info.update(snapshot)
    active_card_model = info["active_model"]
    info["read_error"] = read_error
    if read_error:
        info["warnings"].append({
            "code": "ccswitch_db_read_failed",
            "detail": "只读读取 CC Switch 数据库副本失败，可能正处于并发写入或文件损坏状态。",
            "error": read_error,
        })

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
            "detail": "CC Switch 技能表中仍启用已退役的旧技能目录，建议在界面中关闭以免回写旧文件。",
            "items": legacy_skills,
        })
    if (
        active_card_model
        and info["settings_model"]
        and _claude_base_key(active_card_model) != _claude_base_key(info["settings_model"])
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
    """只读解析 DSH profiles/{headless,desktop,web}/cordis.patch.yml 中的默认模型与认证来源（绝不读取密钥文件）。"""
    home = dsh_home or Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))
    for src_name, rel in (
        ("headless_profile", "profiles/headless/cordis.patch.yml"),
        ("desktop_profile", "profiles/desktop/cordis.patch.yml"),
        ("web_profile", "profiles/web/cordis.patch.yml"),
    ):
        patch_file = home / rel
        if not core.is_safe_local_path(patch_file) or not core.win_fs_path(patch_file).is_file():
            continue
        try:
            text = core.read_bounded_bytes(patch_file, 256 * 1024).decode("utf-8-sig", errors="replace")
        except (ValueError, OSError):
            continue
        in_block = False
        in_config = False
        config_indent = -1
        config_child_indent = -1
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
                config_indent = -1
                config_child_indent = -1
                block_disabled = False
                found = {}
                m_id = re.match(r"^-\s+id\s*:\s*([^\s#]+)", stripped)
                if m_id and m_id.group(1).strip("\"'") == "agent-default-model":
                    in_block = True
                continue
            if not in_block:
                continue
            if in_config and indent <= config_indent:
                in_config = False
                config_indent = -1
                config_child_indent = -1
            if not in_config:
                if indent <= 2:
                    if re.match(r"^disabled\s*:\s*true\b", stripped, re.I):
                        block_disabled = True
                    elif re.match(r"^config\s*:\s*(?:#.*)?$", stripped):
                        in_config = True
                        config_indent = indent
                        config_child_indent = -1
                continue
            if config_child_indent < 0:
                config_child_indent = indent
            if indent != config_child_indent or stripped.startswith("-"):
                continue
            m_kv = re.match(r"^(provider|model|reasoningEffort)\s*:\s*(.+?)\s*$", stripped)
            if m_kv:
                key = m_kv.group(1)
                raw_val = re.sub(r"\s+#.*$", "", m_kv.group(2)).strip()
                if raw_val.startswith("#") or raw_val.lower() in ("null", "~"):
                    continue
                val = raw_val.strip("\"'")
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


def _nonempty_safe_file(path: Path, *, min_bytes: int = 1) -> bool:
    fs_path = core.win_fs_path(path)
    if not core.is_safe_local_path(path) or not fs_path.is_file():
        return False
    try:
        return fs_path.stat().st_size >= min_bytes
    except OSError:
        return False


def _parse_windows_cmdkey_bytes(raw_out: bytes) -> tuple[bool, bool]:
    """从 `cmdkey /list` 原始字节输出中仅按 ASCII 目标前缀判定账号 OAuth 与 BYOK 凭据是否存在。"""
    return (b"gemini:antigravity-unified" in raw_out), (b"antigravity.byok:" in raw_out)


def resolve_opencode_config_dir(config_dir: Path | None = None, *, home: Path | None = None) -> Path:
    if config_dir is not None:
        return core.strip_win_extended_drive(config_dir.expanduser())
    if home is None:
        if env_cfg := str(os.environ.get("OPENCODE_CONFIG_DIR") or "").strip():
            return core.strip_win_extended_drive(Path(env_cfg).expanduser())
        if os.name != "nt" and (xdg_cfg := str(os.environ.get("XDG_CONFIG_HOME") or "").strip()):
            return core.strip_win_extended_drive(Path(xdg_cfg).expanduser() / "opencode")
    return (home or Path.home()) / ".config" / "opencode"


def resolve_opencode_data_dir(data_dir: Path | None = None, *, home: Path | None = None) -> Path:
    if data_dir is not None:
        return core.strip_win_extended_drive(data_dir.expanduser())
    if home is None:
        if env_data := str(os.environ.get("OPENCODE_DATA_DIR") or "").strip():
            return core.strip_win_extended_drive(Path(env_data).expanduser())
        if xdg_data := str(os.environ.get("XDG_DATA_HOME") or "").strip():
            return core.strip_win_extended_drive(Path(xdg_data).expanduser() / "opencode")
    return (home or Path.home()) / ".local" / "share" / "opencode"


def _opencode_inline_api_key_ready(raw_val: Any) -> bool:
    """校验 opencode.json 内联 apiKey 须为非空字符串；若为 {env:VAR} 模板则要求对应环境变量实际非空。"""
    if not isinstance(raw_val, str):
        return False
    s = raw_val.strip()
    if not s or ("{env:" in s and "}" not in s):
        return False
    if m_dol := _OC_DOLLAR_ENV_RE.fullmatch(s):
        return bool(str(os.environ.get(m_dol.group(1)) or "").strip())
    env_refs = list(_OC_ENV_TEMPLATE_RE.finditer(s))
    if env_refs:
        for ref in env_refs:
            var_name = ref.group(1).strip()
            if not var_name or not str(os.environ.get(var_name) or "").strip():
                return False
        return True
    return True


def read_opencode_config_readonly(config_dir: Path | None = None, *, home: Path | None = None) -> dict[str, Any]:
    """纯只读提取 opencode.json 中的非敏感供应商、模型限额、插件与代理清单（仅在内存中检查密钥字段是否非空以返回可用性布尔标记，绝不输出或持久化密钥原文）。"""
    cdir = resolve_opencode_config_dir(config_dir, home=home)
    cfg_file = cdir / "opencode.json"
    out: dict[str, Any] = {
        "present": False, "model": "", "share": "", "warming": None, "subagent_depth": None,
        "compaction": {}, "plugins": [], "providers": {}, "agents_present": [],
    }
    agents_dir = cdir / "agents"
    if core.is_safe_local_path(agents_dir) and core.win_fs_path(agents_dir).is_dir():
        try:
            out["agents_present"] = sorted(
                p.stem for p in core.win_fs_path(agents_dir).iterdir() if p.is_file() and p.suffix.lower() == ".md"
            )
        except OSError:
            pass
    if not core.is_safe_local_path(cfg_file) or not core.win_fs_path(cfg_file).is_file():
        return out
    try:
        parsed = json.loads(core.read_bounded_bytes(cfg_file, 2 * 1024 * 1024).decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return out
    if not isinstance(parsed, dict):
        return out
    out["present"] = True
    if isinstance(parsed.get("model"), str):
        out["model"] = parsed["model"].strip()
    if isinstance(parsed.get("share"), str):
        out["share"] = parsed["share"].strip()
    if isinstance(parsed.get("warming"), bool):
        out["warming"] = parsed["warming"]
    exp_obj = parsed.get("experimental")
    exp_depth = exp_obj.get("subagent_depth") if isinstance(exp_obj, dict) else None
    if isinstance(exp_depth, int) and not isinstance(exp_depth, bool):
        out["subagent_depth"] = exp_depth
    elif isinstance(parsed.get("subagent_depth"), int) and not isinstance(parsed.get("subagent_depth"), bool):
        out["subagent_depth"] = parsed["subagent_depth"]
    if isinstance(parsed.get("compaction"), dict):
        comp_safe: dict[str, Any] = {}
        if isinstance(parsed["compaction"].get("auto"), bool):
            comp_safe["auto"] = parsed["compaction"]["auto"]
        if isinstance(parsed["compaction"].get("buffer"), (str, int, float)) and not isinstance(parsed["compaction"].get("buffer"), bool):
            comp_safe["buffer"] = parsed["compaction"]["buffer"]
        out["compaction"] = comp_safe
    raw_plugins = parsed.get("plugins")
    if isinstance(raw_plugins, list):
        out["plugins"] = [str(p).strip() for p in raw_plugins if isinstance(p, str) and p.strip()]
    for agent_key in ("agents", "agent"):
        raw_agents = parsed.get(agent_key)
        if isinstance(raw_agents, dict):
            existing = set(out["agents_present"])
            for aid in raw_agents:
                if isinstance(aid, str) and aid.strip():
                    existing.add(aid.strip())
            out["agents_present"] = sorted(existing)

    providers_safe: dict[str, dict[str, Any]] = {}
    for pkey in ("provider", "providers"):
        raw_provs = parsed.get(pkey)
        if not isinstance(raw_provs, dict):
            continue
        for pid_raw, pval in raw_provs.items():
            if not isinstance(pid_raw, str) or not pid_raw.strip() or not isinstance(pval, dict):
                continue
            pid = pid_raw.strip().lower()
            opts = pval.get("options") if isinstance(pval.get("options"), dict) else {}
            base_url = _redact_url(
                str(pval.get("baseURL") or pval.get("base_url") or opts.get("baseURL") or opts.get("base_url") or "")
            )
            # 仅在内存中检查密钥字段是否非空以返回可用性布尔标记，绝不输出或持久化密钥原文。
            has_inline_key = any(
                _opencode_inline_api_key_ready(cand)
                for cand in (pval.get("apiKey"), pval.get("api_key"), opts.get("apiKey"), opts.get("api_key"))
            )
            env = pval.get("env")
            if isinstance(env, str):
                env = [env]
            env_vars = [v.strip() for v in env if isinstance(v, str) and v.strip()] if isinstance(env, list) else []
            models_safe: dict[str, dict[str, Any]] = {}
            raw_models = pval.get("models")
            if isinstance(raw_models, dict):
                for mid_raw, mval in raw_models.items():
                    if not isinstance(mid_raw, str) or not mid_raw.strip():
                        continue
                    mid = mid_raw.strip()
                    m_entry: dict[str, Any] = {}
                    if isinstance(mval, dict):
                        if isinstance(mval.get("name"), str) and mval["name"].strip():
                            m_entry["name"] = mval["name"].strip()
                        raw_lim = mval.get("limit")
                        if isinstance(raw_lim, dict):
                            lim_safe = {
                                lk: int(raw_lim[lk])
                                for lk in ("context", "input", "output")
                                if isinstance(raw_lim.get(lk), int) and not isinstance(raw_lim.get(lk), bool)
                            }
                            if lim_safe:
                                m_entry["limit"] = lim_safe
                        raw_vars = mval.get("variants")
                        if isinstance(raw_vars, dict):
                            effs = [str(k).strip().lower() for k in raw_vars if str(k).strip().lower() in ALL_EFFORTS]
                            if effs:
                                m_entry["efforts"] = effs
                        elif isinstance(mval.get("supported_efforts"), list):
                            effs = [str(x).strip().lower() for x in mval["supported_efforts"] if str(x).strip().lower() in ALL_EFFORTS]
                            if effs:
                                m_entry["efforts"] = effs
                    models_safe[mid] = m_entry
            providers_safe[pid] = {"configured": True, "base_url": base_url, "has_api_key": has_inline_key, "env_vars": env_vars, "models": models_safe}
    out["providers"] = providers_safe
    return out


def is_opencode_provider_ready(provider: str, auth_info: dict[str, Any]) -> bool:
    """google 的 API Key 与 google-ai-plan 的 OAuth 授权分别核对。"""
    pid = (provider or "").strip().lower()
    return bool(pid) and any(pid == str(p).strip().lower() for p in (auth_info.get("ready_providers") or ()))


def _credential_present(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if not isinstance(value, dict) or value.get("disabled") is True or value.get("active") is False:
        return False
    return any(
        isinstance(v, str) and v.strip()
        for k, v in value.items()
        if k in ("key", "apiKey", "api_key", "token", "access", "refresh", "access_token", "refresh_token", "secret", "value")
    )


def _probe_opencode_auth_json_files(*, data_dir: Path | None, home: Path | None) -> tuple[bool, list[tuple[str, str]]]:
    """只读检查 ~/.local/share/opencode/auth.json 与 $XDG_DATA_HOME/opencode/auth.json（仅在内存中检查密钥字段是否非空以返回可用性布尔标记，绝不输出或持久化密钥原文）。"""
    cand_paths: list[Path] = []
    if data_dir is not None:
        cand_paths.append(core.strip_win_extended_drive(data_dir.expanduser()) / "auth.json")
    else:
        base_home = home or Path.home()
        if home is None:
            env_data = str(os.environ.get("OPENCODE_DATA_DIR") or "").strip()
            if env_data:
                cand_paths.append(core.strip_win_extended_drive(Path(env_data).expanduser()) / "auth.json")
            xdg_data = str(os.environ.get("XDG_DATA_HOME") or "").strip()
            if xdg_data:
                cand_paths.append(core.strip_win_extended_drive(Path(xdg_data).expanduser()) / "opencode" / "auth.json")
        cand_paths.append(core.strip_win_extended_drive(base_home) / ".local" / "share" / "opencode" / "auth.json")

    found_file = False
    discovered: list[tuple[str, str]] = []
    seen_files: set[str] = set()
    for ap in cand_paths:
        norm = os.path.normcase(str(ap))
        if norm in seen_files:
            continue
        seen_files.add(norm)
        if not core.is_safe_local_path(ap) or not core.win_fs_path(ap).is_file():
            continue
        try:
            raw_obj = json.loads(core.read_bounded_bytes(ap, 2 * 1024 * 1024).decode("utf-8-sig"))
        except (OSError, ValueError, RecursionError):
            continue
        if not isinstance(raw_obj, dict):
            continue
        found_file = True
        containers: list[dict[str, Any]] = [raw_obj]
        for sub_k in ("providers", "credentials"):
            if isinstance(raw_obj.get(sub_k), dict):
                containers.append(raw_obj[sub_k])
        for mapping in containers:
            for raw_pid, pval in mapping.items():
                if not isinstance(raw_pid, str) or raw_pid in ("providers", "credentials", "version", "schema"):
                    continue
                pid = raw_pid.strip().lower()
                if not pid:
                    continue
                if _credential_present(pval):
                    rt = str(pval.get("type") or "").strip().lower() if isinstance(pval, dict) else ""
                    tag = f"auth_json:{rt}" if _OPENCODE_SAFE_CRED_TYPE_RE.fullmatch(rt) else "auth_json"
                    discovered.append((pid, tag))
    return found_file, discovered


def _read_opencode_credentials(conn: sqlite3.Connection, tables: set[str]) -> dict[str, Any]:
    if "credential" not in tables:
        return {}
    cols = {r[1] for r in conn.execute("PRAGMA table_info(credential)")}
    if "integration_id" not in cols:
        return {}
    selected = [k for k in ("integration_id", "active", "value") if k in cols]
    fields = ",".join(core.quote_sqlite_ident(c) for c in selected)
    creds: dict[str, Any] = {}
    ready = []
    for row in conn.execute(f"SELECT {fields} FROM credential"):
        rec = dict(zip(selected, row))
        pid = str(rec["integration_id"] or "").strip().lower()
        if not pid:
            continue
        cred_type = ""
        raw = rec.get("value")
        obj = raw
        if isinstance(raw, str) and raw.strip().startswith("{"):
            try:
                obj = json.loads(raw)
            except (ValueError, RecursionError):
                obj = None
            if isinstance(obj, dict):
                tag = str(obj.get("type") or "").strip().lower()
                if _OPENCODE_SAFE_CRED_TYPE_RE.fullmatch(tag):
                    cred_type = tag
        bucket = creds.setdefault(pid, {"active_count": 0, "total_count": 0, "types": set()})
        bucket["total_count"] += 1
        if cred_type:
            bucket["types"].add(cred_type)
        if rec.get("active", True) and _credential_present(obj):
            bucket["active_count"] += 1
            ready.append((pid, f"db:{cred_type}" if cred_type else "db"))
    for bucket in creds.values():
        bucket["types"] = sorted(bucket["types"])
    return {"credentials": dict(sorted(creds.items())), "ready": ready}


def probe_opencode_auth_readonly(
    *,
    data_dir: Path | None = None,
    config_dir: Path | None = None,
    home: Path | None = None,
) -> dict[str, Any]:
    """纯只读识别 OpenCode 凭据就绪态（涵盖 opencode.db、auth.json、环境变量与 opencode.json，绝不输出密钥）。"""
    ddir = resolve_opencode_data_dir(data_dir, home=home)
    cdir = resolve_opencode_config_dir(config_dir, home=home)
    db_path = ddir / "opencode.db"
    cfg = read_opencode_config_readonly(config_dir=cdir, home=home)

    free_disabled = str(os.environ.get("OPENCODE_DISABLE_FREE_MODELS") or "").strip().lower() in ("1", "true", "yes", "on")
    provider_sources: dict[str, set[str]] = {}
    db_credentials: dict[str, dict[str, Any]] = {}
    db_present = False
    read_error = ""

    def _mark_ready(pid: str, source: str) -> None:
        key = pid.strip().lower()
        if not key:
            return
        provider_sources.setdefault(key, set()).add(source)

    if core.is_safe_local_path(db_path) and core.win_fs_path(db_path).is_file():
        db_present = True
        snapshot, read_error = _read_catalog_db(db_path, _MAX_CCSWITCH_DB_BYTES, _read_opencode_credentials)
        db_credentials = snapshot.get("credentials", {})
        for pid, src in snapshot.get("ready", ()):
            _mark_ready(pid, src)

    auth_json_present, auth_json_entries = _probe_opencode_auth_json_files(data_dir=data_dir, home=home)
    for pid, src in auth_json_entries:
        _mark_ready(pid, src)

    for pid, env_names in _OPENCODE_PROVIDER_ENV_MAP.items():
        for env_key in env_names:
            if str(os.environ.get(env_key) or "").strip():
                _mark_ready(pid, f"env:{env_key}")

    for pid, pmeta in (cfg.get("providers") or {}).items():
        if not isinstance(pmeta, dict):
            continue
        if pmeta.get("has_api_key"):
            _mark_ready(pid, "config_key")
        for env_key in pmeta.get("env_vars") or []:
            if str(os.environ.get(env_key) or "").strip():
                _mark_ready(pid, f"env:{env_key}")

    if not free_disabled:
        _mark_ready("opencode", "builtin_free")

    ready_providers = sorted(provider_sources.keys())
    configured_providers = sorted(
        pid for pid, srcs in provider_sources.items() if srcs != {"builtin_free"}
    )
    cfg_model_str = str(cfg.get("model") or "").strip()
    explicit_free_cfg = False
    if cfg_model_str and not free_disabled:
        cfg_m_base = cfg_model_str.split("#", 1)[0].strip().casefold()
        if cfg_m_base in ("free", "deepseek-free") or cfg_m_base.startswith("opencode/"):
            explicit_free_cfg = True
    ready = bool(configured_providers or explicit_free_cfg)
    if ready_providers:
        labels = [
            f"{pid}(free)" if provider_sources[pid] == {"builtin_free"} else pid
            for pid in ready_providers
        ]
        if ready:
            hint = f"就绪供应商: {', '.join(labels)}"
        else:
            hint = f"未见已配置凭据（仅内置免费通道 {', '.join(labels)} 可供显式点名）"
    else:
        hint = "未见 OpenCode 凭据或环境变量，且已禁用内置免费模型" if free_disabled else "未见 OpenCode 凭据或环境变量"
    if read_error:
        hint = f"{hint}；opencode.db 读取失败 ({read_error})"

    return {
        "ready": ready, "hint": hint, "db_present": db_present, "auth_json_present": auth_json_present,
        "db_read_error": read_error, "free_models_enabled": not free_disabled, "ready_providers": ready_providers,
        "provider_sources": {pid: sorted(srcs) for pid, srcs in sorted(provider_sources.items())},
        "db_credentials": db_credentials, "config_present": bool(cfg.get("present")),
        "config_model": str(cfg.get("model") or ""), "config_providers": cfg.get("providers") or {},
    }

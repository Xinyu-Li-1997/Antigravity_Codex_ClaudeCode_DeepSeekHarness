# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五端 CLI 发现、动态模型子集核对、纯只读 CC Switch 与 OpenCode 识别及凭据就绪预检。"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import tomllib
import urllib.parse
from pathlib import Path
from typing import Any

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]

CLIENTS = ("agy", "codex", "claude", "dsh", "opencode")
AUTO_EFFORTS = ("max", "xhigh", "high", "medium", "low")
ALL_EFFORTS = ("none", "off", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent")
_MODEL_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,127}")
_WSL_MNT_PATH_RE = re.compile(r"^/mnt/[a-z]/", re.I)
_SQL_ENABLED_COL_RE = re.compile(r"enabled_[A-Za-z0-9_]+")
_MAX_CCSWITCH_DB_BYTES = 512 * 1024 * 1024
_OPENCODE_SAFE_CRED_TYPE_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
_OPENCODE_PROVIDER_ENV_MAP: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "google": ("GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY"),
    "opencode": ("OPENCODE_API_KEY",),
}


def _infer_opencode_provider_and_slug(model_key: str, meta: dict[str, Any]) -> tuple[str, str, str]:
    """按模型族前缀规则将 fleet_profile.json 模型键映射为 (provider, bare_model, provider/model)。"""
    raw = str(model_key or "").strip()
    if not raw:
        return "", "", ""
    if "/" in raw:
        prov, bare = raw.split("/", 1)
        return prov.strip().lower(), bare.strip(), raw
    low = raw.casefold()
    explicit_prov = str(meta.get("provider") or "").strip().lower()
    if explicit_prov:
        return explicit_prov, raw, f"{explicit_prov}/{raw}"
    if low.startswith("gpt-"):
        return "openai", raw, f"openai/{raw}"
    if low.startswith("gemini-"):
        return "google-ai-plan", raw, f"google-ai-plan/{raw}"
    if low.startswith("deepseek-"):
        return "deepseek", raw, f"deepseek/{raw}"
    return "", "", ""


def _format_opencode_display_name(bare: str, meta: dict[str, Any]) -> str:
    for key in ("display_name", "served_version"):
        val = str(meta.get(key) or "").strip()
        if val:
            return val
    parts = [p for p in bare.split("-") if p]
    out: list[str] = []
    for p in parts:
        pl = p.lower()
        if pl == "gpt":
            out.append("GPT")
        elif pl == "deepseek":
            out.append("DeepSeek")
        elif re.fullmatch(r"v?\d+(?:\.\d+)*", pl):
            out.append(p.upper() if pl.startswith("v") else p)
        else:
            out.append(p.capitalize())
    return " ".join(out) if out else bare


def _derive_opencode_catalog_from_profile(
    profile: dict[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str]]:
    """从 fleet_profile.json 动态派生 OpenCode 离线供应商模型表与标准简称映射。"""
    matrix = _profile_models_map(profile)
    rules = _client_selection_rules(profile, "opencode")
    prov_priority = [
        str(p).strip().lower()
        for p in (rules.get("provider_priority") or ["openai", "google-ai-plan", "deepseek", "opencode"])
        if str(p).strip()
    ]
    default_model = str(rules.get("default_model") or "").strip().casefold()

    grouped: dict[str, list[dict[str, Any]]] = {}
    for raw_key, meta in matrix.items():
        if not isinstance(meta, dict) or not model_supports_client(meta, "opencode"):
            continue
        prov, bare, slug = _infer_opencode_provider_and_slug(raw_key, meta)
        if not prov or not bare or not slug:
            continue
        effs = [
            str(e).strip().lower()
            for e in (meta.get("supported_efforts") or [])
            if str(e).strip().lower() in ALL_EFFORTS
        ]
        auto_ok = (meta.get("enabled") is not False) and (meta.get("auto_selectable") is not False)
        grouped.setdefault(prov, []).append({
            "slug": slug,
            "bare": bare,
            "provider": prov,
            "display": _format_opencode_display_name(bare, meta),
            "efforts": effs,
            "auto_selectable": auto_ok,
        })

    ordered_provs = [p for p in prov_priority if p in grouped] + [p for p in grouped if p not in prov_priority]
    provider_models: dict[str, list[dict[str, Any]]] = {}
    aliases: dict[str, str] = {}

    for prov in ordered_provs:
        entries = list(grouped[prov])
        if default_model:
            entries.sort(key=lambda item: (item["slug"].casefold() != default_model,))
        provider_models[prov] = entries

        for item in entries:
            slug = item["slug"]
            bare_l = item["bare"].casefold()
            is_auto = bool(item["auto_selectable"])
            aliases.setdefault(bare_l, slug)

            tail = bare_l.rsplit("-", 1)[-1]
            if tail and not tail.isdigit():
                if tail == "free" or (prov == "opencode" and not is_auto):
                    aliases.setdefault("free", slug)
                    head = bare_l.split("-", 1)[0]
                    if head and head != "free":
                        aliases.setdefault(f"{head}-free", slug)
                else:
                    aliases.setdefault(tail, slug)

            if is_auto:
                aliases.setdefault(prov, slug)
                prov_head = prov.split("-", 1)[0]
                if prov_head:
                    aliases.setdefault(prov_head, slug)
                fam_head = bare_l.split("-", 1)[0]
                if fam_head:
                    aliases.setdefault(fam_head, slug)

    return provider_models, aliases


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


def _extract_version(text: str) -> str:
    m = re.search(r"(?<![0-9A-Za-z._])v?(\d+\.\d+(?:\.\d+)*(?:-[A-Za-z0-9.]+)?)\b", text or "")
    return m.group(1) if m else ""


def _version_rank(ver: str) -> tuple[tuple[int, ...], int, str, tuple[int, ...]] | None:
    if not ver or not isinstance(ver, str):
        return None
    return core.parse_version_key(ver)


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


def _is_wsl_mnt_path(path_text: str) -> bool:
    return bool(_WSL_MNT_PATH_RE.match(path_text.replace("\\", "/")))


def _is_gui_wrapper_path(path: Path, *, is_windows: bool | None = None) -> bool:
    """过滤 Windows 与 POSIX 桌面 GUI 启动器及 WSL 挂载的 Windows 侧包装器，防止无头探测误选桌面应用。"""
    low = path.name.lower()
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    if win:
        return (
            low in ("antigravity.exe", "antigravity.cmd", "opencode-desktop.exe", "opencode-desktop.cmd", "opencode desktop.exe")
            or low.startswith(("antigravity-ide", "opencode-desktop"))
        )
    if (
        low in ("antigravity.exe", "antigravity.cmd", "opencode-desktop", "opencode-desktop.exe", "opencode-desktop.cmd")
        or low.startswith(("antigravity-ide", "opencode-desktop"))
        or low.endswith((".exe", ".cmd", ".bat", ".appimage"))
    ):
        return True
    if _is_wsl_mnt_path(str(path)):
        return True
    try:
        resolved = path.resolve()
        if _is_wsl_mnt_path(str(resolved)):
            return True
    except OSError:
        resolved = path
    if low not in ("antigravity", "agy"):
        return False
    try:
        if (
            (resolved.parent / "resources" / "app.asar").is_file()
            or (resolved.parent.parent / "resources" / "app.asar").is_file()
            or (
                low == "antigravity"
                and (
                    (resolved.parent.parent / "Antigravity").is_file()
                    or ((resolved.parent.parent / "antigravity").is_file() and (resolved.parent.parent / "resources").is_dir())
                )
            )
        ):
            return True
        with path.open("rb") as fp:
            head = fp.read(8192)
        return head.startswith(b"#!") and any(
            marker in head for marker in (b"ELECTRON_RUN_AS_NODE", b"fcitx5", b"app.asar", b"Antigravity.exe")
        )
    except OSError:
        return False


def _candidate_binaries(canon: str) -> list[str]:
    names_map = {
        "agy": ["agy"] if os.name == "nt" else ["agy", "antigravity"],
        "codex": ["codex"],
        "claude": ["claude"],
        "dsh": ["dsh"],
        "opencode": ["opencode-cli", "opencode"],
    }
    found: list[str] = []
    seen_raw: set[str] = set()
    seen_resolved: set[str] = set()

    def add(p: str | Path | None) -> None:
        if not p:
            return
        raw = str(p)
        key = os.path.normcase(raw)
        path_obj = Path(raw)
        if key in seen_raw or not path_obj.is_file() or _is_gui_wrapper_path(path_obj):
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
                home / ".local/bin/agy.exe",
            ])
        elif canon == "codex":
            preferred_first.extend([
                local_app / "Programs/OpenAI/Codex/bin/codex.exe",
                home / ".local/share/codex-package/bin/codex.exe",
            ])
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
        elif canon == "opencode":
            preferred_first.extend([
                local_app / "Programs/ai.opencode.desktop/opencode-cli.exe",
                home / ".opencode/bin/opencode.exe",
                local_app / "opencode/bin/opencode.exe",
            ])
            extra.extend([
                roaming / "npm/opencode.cmd",
                home / "scoop/shims/opencode.exe",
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
            extra.extend([
                home / ".npm-global/bin/codex",
                home / ".cargo/bin/codex",
                Path("/usr/local/bin/codex"),
            ])
        elif canon == "claude":
            preferred_first.extend([home / ".local/bin/claude", home / ".npm-global/bin/claude"])
            extra.extend([Path("/usr/local/bin/claude"), Path("/usr/bin/claude")])
        elif canon == "dsh":
            preferred_first.extend([home / ".local/bin/dsh", home / ".npm-global/bin/dsh"])
            extra.extend([
                Path("/opt/DeepSeek Harness/resources/runtime/cli/bin/dsh"),
                Path("/opt/dsh-desk/resources/runtime/cli/bin/dsh"),
                Path("/usr/local/bin/dsh"),
                Path("/usr/bin/dsh"),
            ])
        elif canon == "opencode":
            preferred_first.extend([
                home / ".opencode/bin/opencode",
                home / ".local/bin/opencode",
                home / ".bun/bin/opencode",
                home / ".npm-global/bin/opencode",
            ])
            extra.extend([
                Path("/usr/local/bin/opencode"),
                Path("/usr/bin/opencode"),
            ])

    for cand in preferred_first:
        add(cand)
    for name in names_map[canon]:
        found_on_path = shutil.which(name)
        add(found_on_path)
        if os.name != "nt" and found_on_path and _is_wsl_mnt_path(found_on_path):
            raw_path = os.environ.get("PATH") or ""
            native_dirs = [d for d in raw_path.split(os.pathsep) if d and not _is_wsl_mnt_path(d)]
            if native_dirs:
                with contextlib.suppress(TypeError):
                    add(shutil.which(name, path=os.pathsep.join(native_dirs)))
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


def probe_live_cli_models(
    canon: str,
    binary_path: str | None = None,
    *,
    timeout: float = 8.0,
) -> tuple[bool, list[dict[str, str]]]:
    """调用客户端原生 models 子命令枚举现役模型列表（超时有界保护，不支持或失败返回 (False, [])）。"""
    c = canonical_target(canon)
    if c not in ("agy", "opencode"):
        return False, []
    exe = binary_path
    if not exe:
        binfo = resolve_client_binary(c)
        if not binfo["installed"] or not binfo["path"]:
            return False, []
        exe = str(binfo["path"])
    try:
        proc = subprocess.run(
            [exe, "models"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(0.5, float(timeout)),
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
        )
    except (OSError, subprocess.SubprocessError):
        return False, []
    if proc.returncode != 0:
        return False, []

    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw_line in (proc.stdout or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if c == "agy":
            if "\t" in line:
                slug_part, disp_part = line.split("\t", 1)
                slug = slug_part.strip()
                disp = disp_part.strip() or slug
            else:
                parts = line.split(None, 1)
                slug = parts[0].strip()
                disp = parts[1].strip() if len(parts) > 1 else slug
            if not slug or not _MODEL_NAME_RE.fullmatch(slug):
                continue
        else:
            slug = line.split(None, 1)[0].strip()
            disp = slug
            if "/" not in slug or not _MODEL_NAME_RE.fullmatch(slug):
                continue
        key = slug.casefold()
        if key in seen:
            continue
        seen.add(key)
        items.append({"slug": slug, "display": disp})
    return (True, items) if items else (False, [])


_CC_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CC_SECRET_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"sk-(?:proj-|ant-)?[A-Za-z0-9_-]{8,}"
    r"|AIza[0-9A-Za-z_-]{16,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|gh[pousr]_[A-Za-z0-9]{16,}"
    r"|github_pat_[A-Za-z0-9_]{16,}"
    r"|glpat-[A-Za-z0-9_-]{12,}"
    r"|hf_[A-Za-z0-9]{12,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|ya29\.[0-9A-Za-z_-]{12,}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9._-]{10,}"
    r"|Bearer[ \t]+[A-Za-z0-9._+/=~-]{12,}"
    r")(?![A-Za-z0-9_-])"
)
_CC_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
_CC_WSL_UNC_HOME_RE = re.compile(
    r"(?i)(?:\\\\|//)wsl(?:\.localhost|\$)[\\/]+[^\\/\s\"'),;\]]+[\\/]+home[\\/]+[^\\/\s\"'),;\]]+"
)
_CC_WIN_HOME_RE = re.compile(
    r"(?i)[A-Za-z]:[\\/]+Users[\\/]+(?:[^\\/\s\"'),;\]]+(?: [^\s\\/\"'),;\]]+){0,2}(?=[\\/])|[^\\/\s\"'),;\]]+)"
)
_CC_UNIX_HOME_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:/mnt/[A-Za-z]/[Uu]sers|/(?:home|Users))/(?:[^/\s\"'),;\]]+(?: [^\s/\"'),;\]]+){0,2}(?=/)|[^/\s\"'),;\]]+)"
)
_CC_MIDDOT_SUFFIX_RE = re.compile(r"\s*[·•]\s*\S[^\r\n]*$")
_CC_ACCT_TOKEN_RE = re.compile(r"(?i)(-acct-)[A-Za-z0-9._-]+")
_CC_MANAGED_PREFIX_RE = re.compile(r"(?i)\b(managed|acct|oauth):[^\s,;)\]}>]+")
_CC_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_CC_SAFE_CJK_WORDS: tuple[str, ...] = (
    "硅基流动", "月之暗面", "官方版", "子代理", "主路由",
    "官方", "默认", "代理", "路由", "中转", "测试", "备用", "本地", "直连", "高速",
    "账号", "订阅", "按量", "余额", "国际", "国内", "算力", "模型", "智谱", "通义",
    "百炼", "火山", "硅基", "深求", "个人", "企业", "团队", "兼容", "主力", "主", "副",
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
        return _CC_SECRET_RE.sub("<REDACTED_KEY>", raw)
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
    out = _CC_SECRET_RE.sub("<REDACTED_KEY>", raw)
    out = _CC_EMAIL_RE.sub("<EMAIL>", out)
    out = _CC_PHONE_RE.sub("<PHONE>", out)
    out = _CC_WSL_UNC_HOME_RE.sub("<USER_HOME>", out)
    out = _CC_WIN_HOME_RE.sub("<USER_HOME>", out)
    out = _CC_UNIX_HOME_RE.sub("<USER_HOME>", out)
    out = _CC_ACCT_TOKEN_RE.sub(r"\1<REDACTED>", out)
    out = _CC_MANAGED_PREFIX_RE.sub(r"\1:<REDACTED>", out)
    out = _CC_MIDDOT_SUFFIX_RE.sub(" · <REDACTED>", out)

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

    model = (
        _s(cfg_obj, "model")
        or _s(cfg_obj, "primaryModel")
        or _s(env, "ANTHROPIC_MODEL")
        or _s(env, "ANTHROPIC_DEFAULT_FABLE_MODEL")
        or _s(env, "ANTHROPIC_DEFAULT_SONNET_MODEL")
        or _s(env, "ANTHROPIC_DEFAULT_OPUS_MODEL")
        or _s(env, "ANTHROPIC_DEFAULT_HAIKU_MODEL")
    )
    model_settings_efforts: dict[str, str] = {}
    raw_ms = cfg_obj.get("modelSettings")
    if isinstance(raw_ms, dict):
        for mk, mv in raw_ms.items():
            if isinstance(mk, str) and mk.strip() and isinstance(mv, dict):
                meff = _s(mv, "effortLevel")
                if meff:
                    model_settings_efforts[mk.strip()] = meff
    return {
        "base_url": _redact_url(_s(env, "ANTHROPIC_BASE_URL")),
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
        "model_settings_efforts": model_settings_efforts,
        "alias_models": {
            "fable": _s(env, "ANTHROPIC_DEFAULT_FABLE_MODEL"),
            "opus": _s(env, "ANTHROPIC_DEFAULT_OPUS_MODEL"),
            "sonnet": _s(env, "ANTHROPIC_DEFAULT_SONNET_MODEL"),
            "haiku": _s(env, "ANTHROPIC_DEFAULT_HAIKU_MODEL"),
            "small_fast": _s(env, "ANTHROPIC_SMALL_FAST_MODEL"),
        },
        "alias_capabilities": {
            "fable": _s(env, "ANTHROPIC_DEFAULT_FABLE_MODEL_SUPPORTED_CAPABILITIES"),
            "opus": _s(env, "ANTHROPIC_DEFAULT_OPUS_MODEL_SUPPORTED_CAPABILITIES"),
            "sonnet": _s(env, "ANTHROPIC_DEFAULT_SONNET_MODEL_SUPPORTED_CAPABILITIES"),
            "haiku": _s(env, "ANTHROPIC_DEFAULT_HAIKU_MODEL_SUPPORTED_CAPABILITIES"),
        },
    }


def _extract_agy_ccswitch_card(cfg_obj: dict[str, Any]) -> dict[str, Any]:
    """从 CC Switch agy 卡片的 settings_config 提取非敏感模型名、供应商与 API 覆盖标记（绝不读取密钥值）。"""
    env = cfg_obj.get("env") if isinstance(cfg_obj.get("env"), dict) else {}
    cfg = cfg_obj.get("config") if isinstance(cfg_obj.get("config"), dict) else {}
    raw_model = cfg.get("model") if "model" in cfg else cfg_obj.get("model")
    model_name = ""
    if isinstance(raw_model, dict):
        model_name = str(raw_model.get("name") or raw_model.get("slug") or "").strip()
    elif isinstance(raw_model, str):
        model_name = raw_model.strip()
    model_provider = str(cfg.get("modelProvider") or cfg_obj.get("modelProvider") or "").strip()
    has_api_override = bool(
        model_provider.casefold() == "gemini"
        or any(
            bool(str(env.get(k) or "").strip())
            for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GEMINI_BASE_URL", "GOOGLE_GENAI_USE_VERTEXAI")
        )
        or any(
            bool(str(d.get(k) or "").strip())
            for d in (cfg_obj, cfg)
            for k in ("apiKey", "api_key", "baseUrl", "base_url", "url")
        )
    )
    return {
        "model": model_name,
        "model_provider": model_provider,
        "has_api_override": has_api_override,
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
    """纯只读提取 Codex config.toml 中的非敏感模型、上下文与特性开关参数（绝不读取 auth.json）。"""
    home = codex_home or Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    cfg = home / "config.toml"
    out: dict[str, Any] = {
        "present": False,
        "model": "",
        "reasoning_effort": "",
        "context_window": None,
        "auto_compact_token_limit": None,
        "features": {},
    }
    if not core.is_safe_local_path(cfg) or not core.win_fs_path(cfg).is_file():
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
    raw_features = parsed.get("features")
    if isinstance(raw_features, dict):
        out["features"] = {
            str(k).strip(): v
            for k, v in raw_features.items()
            if isinstance(k, str) and k.strip() and isinstance(v, bool)
        }
    return out


def read_ccswitch_readonly(
    claude_home: Path | None = None,
    db_path: Path | None = None,
    max_bytes: int = _MAX_CCSWITCH_DB_BYTES,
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
        "active_agy_card": "",
        "active_agy_card_model": "",
        "active_agy_card_category": "",
        "agy_takeover_active": False,
        "active_cards_by_app": {},
        "claude_settings_tuning": {},
        "active_card_tuning": {},
        "cards": [],
        "cards_by_app": {},
        "db_present": False,
        "schema_version": None,
        "read_error": "",
        "mcp_servers": [],
        "enabled_prompts": [],
        "prompt_counts_by_app": {},
        "enabled_skills": [],
        "skill_count": 0,
        "proxy_takeover": [],
        "proxy_configs": {},
        "warnings": [],
    }

    settings_file = c_home / "settings.json"
    if core.is_safe_local_path(settings_file) and core.win_fs_path(settings_file).is_file():
        try:
            sdata = json.loads(core.read_bounded_bytes(settings_file, 1024 * 1024).decode("utf-8-sig"))
            if isinstance(sdata, dict):
                tuning = _extract_claude_tuning(sdata)
                info["claude_settings_tuning"] = tuning
                info["settings_model"] = tuning["model"]
        except (OSError, ValueError):
            pass

    if not core.is_safe_local_path(db) or not core.win_fs_path(db).is_file():
        info["active_model"] = info["settings_model"]
        info["effective_model"] = info["settings_model"]
        return info

    info["db_present"] = True
    active_card_model = ""
    read_error = ""
    for attempt in range(2):
        att_schema: int | None = None
        att_active_card = ""
        att_active_card_model = ""
        att_active_card_tuning: dict[str, Any] = {}
        att_active_codex_card = ""
        att_active_codex_card_model = ""
        att_active_agy_card = ""
        att_active_agy_card_model = ""
        att_active_agy_card_category = ""
        att_agy_card_override = False
        att_active_cards_by_app: dict[str, dict[str, Any]] = {}
        att_cards: list[dict[str, Any]] = []
        att_cards_by_app: dict[str, list[dict[str, Any]]] = {}
        att_mcp_servers: list[dict[str, Any]] = []
        att_enabled_prompts: list[dict[str, str]] = []
        att_prompt_counts: dict[str, int] = {}
        att_enabled_skills: list[dict[str, Any]] = []
        att_skill_count = 0
        att_proxy_takeover: list[str] = []
        att_proxy_configs: dict[str, dict[str, bool]] = {}
        try:
            if not core.is_safe_local_path(db) or not core.win_fs_path(db).is_file():
                raise ValueError("CC Switch 数据库路径不安全或已不存在")
            with core.readonly_sqlite_snapshot(db, max_bytes=max_bytes) as conn:
                conn.execute("PRAGMA trusted_schema=OFF")
                ver_row = conn.execute("PRAGMA user_version").fetchone()
                if ver_row and isinstance(ver_row[0], int):
                    att_schema = ver_row[0]
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

                if "providers" in tables:
                    cols = {r[1] for r in conn.execute("PRAGMA table_info(providers)")}
                    id_col = "id" if "id" in cols else None
                    name_col = "name" if "name" in cols else None
                    app_col = "app_type" if "app_type" in cols else None
                    cur_col = "is_current" if "is_current" in cols else None
                    cfg_col = "settings_config" if "settings_config" in cols else None
                    cat_col = "category" if "category" in cols else None
                    if name_col and cfg_col:
                        select_cols = [name_col, cfg_col]
                        if id_col:
                            select_cols.append(id_col)
                        if app_col:
                            select_cols.append(app_col)
                        if cur_col:
                            select_cols.append(cur_col)
                        if cat_col:
                            select_cols.append(cat_col)
                        q_select = ",".join(core.quote_sqlite_ident(c) for c in select_cols)
                        for row in conn.execute(f"SELECT {q_select} FROM providers"):
                            rec = dict(zip(select_cols, row))
                            prov_id = str(rec.get(id_col) or "").strip() if id_col else ""
                            raw_card_name = str(rec.get(name_col) or "").strip()
                            if not raw_card_name:
                                continue
                            card_name = redact_ccswitch_label(raw_card_name, prov_id)
                            app_type = str(rec.get(app_col) or "claude").strip() if app_col else "claude"
                            is_cur = bool(rec.get(cur_col)) if cur_col else False
                            raw_cfg = rec.get(cfg_col)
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
                                except ValueError:
                                    pass
                            category = str(rec.get(cat_col) or "") if cat_col else ""
                            entry = {
                                "name": card_name,
                                "model": card_model,
                                "active": is_cur,
                                "category": category,
                            }
                            att_cards_by_app.setdefault(app_type, []).append(entry)
                            if is_cur:
                                active_entry: dict[str, Any] = {
                                    "name": card_name,
                                    "model": card_model,
                                    "category": category,
                                }
                                if card_tuning.get("base_url"):
                                    active_entry["base_url"] = _redact_url(card_tuning["base_url"])
                                if agy_meta.get("model_provider"):
                                    active_entry["model_provider"] = agy_meta["model_provider"]
                                att_active_cards_by_app[app_type] = active_entry
                            if app_type == "codex" and is_cur:
                                att_active_codex_card = card_name
                                att_active_codex_card_model = card_model
                            elif app_type == "agy" and is_cur:
                                att_active_agy_card = card_name
                                att_active_agy_card_model = card_model
                                att_active_agy_card_category = category
                                if category.strip().lower() not in ("", "official") or agy_meta.get("has_api_override"):
                                    att_agy_card_override = True
                            elif app_type == "claude":
                                att_cards.append({"name": card_name, "model": card_model, "active": is_cur})
                                if is_cur:
                                    att_active_card = card_name
                                    if card_tuning:
                                        att_active_card_tuning = card_tuning
                                    if card_model:
                                        att_active_card_model = card_model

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
                                except ValueError:
                                    pass
                            enabled_apps = sorted(
                                c.removeprefix("enabled_") for c in en_mcols if bool(mrec.get(c))
                            )
                            att_mcp_servers.append({
                                "id": mid or mname,
                                "name": mname or mid,
                                "type": mtype,
                                "command_name": cmd_base,
                                "enabled_apps": enabled_apps,
                            })

                if "prompts" in tables:
                    pcols = {r[1] for r in conn.execute("PRAGMA table_info(prompts)")}
                    if {"name", "enabled"}.issubset(pcols):
                        q = (
                            "SELECT app_type, name, enabled FROM prompts"
                            if "app_type" in pcols
                            else "SELECT 'claude', name, enabled FROM prompts"
                        )
                        for app_t, pname, pen in conn.execute(q):
                            app_key = str(app_t or "claude")
                            att_prompt_counts[app_key] = att_prompt_counts.get(app_key, 0) + 1
                            if pen:
                                att_enabled_prompts.append({
                                    "app_type": app_key,
                                    "name": redact_ccswitch_label(str(pname or "")),
                                })

                if "skills" in tables:
                    scols = [str(r[1]) for r in conn.execute("PRAGMA table_info(skills)") if isinstance(r[1], str)]
                    en_cols = [c for c in scols if _SQL_ENABLED_COL_RE.fullmatch(c)]
                    cnt_row = conn.execute("SELECT COUNT(*) FROM skills").fetchone()
                    att_skill_count = int(cnt_row[0]) if cnt_row and isinstance(cnt_row[0], int) else 0
                    if "name" in scols and en_cols:
                        dir_col = "directory" if "directory" in scols else "name"
                        cond = " OR ".join(f"{core.quote_sqlite_ident(c)} != 0" for c in en_cols)
                        sel_scols = ["name", dir_col, *en_cols]
                        q_scols = ",".join(core.quote_sqlite_ident(c) for c in sel_scols)
                        for srow in conn.execute(f"SELECT {q_scols} FROM skills WHERE {cond}"):
                            sname = redact_ccswitch_label(str(srow[0] or ""))
                            sdir = redact_ccswitch_label(str(srow[1] or ""))
                            en_apps = sorted(
                                c.removeprefix("enabled_") for c, val in zip(en_cols, srow[2:]) if bool(val)
                            )
                            att_enabled_skills.append({
                                "name": sname,
                                "directory": sdir,
                                "enabled_apps": en_apps,
                            })

                if "proxy_config" in tables:
                    xcols = {r[1] for r in conn.execute("PRAGMA table_info(proxy_config)")}
                    if "app_type" in xcols:
                        sel_xcols = [
                            c
                            for c in ("app_type", "enabled", "proxy_enabled", "live_takeover_active", "auto_failover_enabled")
                            if c in xcols
                        ]
                        q_xcols = ",".join(core.quote_sqlite_ident(c) for c in sel_xcols)
                        for xrow in conn.execute(f"SELECT {q_xcols} FROM proxy_config"):
                            xrec = dict(zip(sel_xcols, xrow))
                            app_t = str(xrec.get("app_type") or "").strip()
                            if not app_t:
                                continue
                            live_en = bool(xrec.get("live_takeover_active"))
                            att_proxy_configs[app_t] = {
                                "enabled": bool(xrec.get("enabled")),
                                "proxy_enabled": bool(xrec.get("proxy_enabled")),
                                "live_takeover_active": live_en,
                                "auto_failover_enabled": bool(xrec.get("auto_failover_enabled")),
                            }
                            if live_en:
                                att_proxy_takeover.append(app_t)
            info["schema_version"] = att_schema
            info["active_card"] = att_active_card
            active_card_model = att_active_card_model
            info["active_card_tuning"] = att_active_card_tuning
            info["active_codex_card"] = att_active_codex_card
            info["active_codex_card_model"] = att_active_codex_card_model
            info["active_agy_card"] = att_active_agy_card
            info["active_agy_card_model"] = att_active_agy_card_model
            info["active_agy_card_category"] = att_active_agy_card_category
            info["agy_takeover_active"] = ("agy" in att_proxy_takeover) or att_agy_card_override
            info["active_cards_by_app"] = att_active_cards_by_app
            info["cards"] = att_cards
            info["cards_by_app"] = att_cards_by_app
            info["mcp_servers"] = att_mcp_servers
            info["enabled_prompts"] = att_enabled_prompts
            info["prompt_counts_by_app"] = att_prompt_counts
            info["enabled_skills"] = att_enabled_skills
            info["skill_count"] = att_skill_count
            info["proxy_takeover"] = att_proxy_takeover
            info["proxy_configs"] = att_proxy_configs
            read_error = ""
            break
        except (sqlite3.DatabaseError, OSError) as exc:
            read_error = _CC_EMAIL_RE.sub("<EMAIL>", _CC_SECRET_RE.sub("<REDACTED_KEY>", f"{type(exc).__name__}: {exc}"))[:240]
            if attempt == 0:
                time.sleep(0.05)
                continue
        except (sqlite3.Error, ValueError) as exc:
            read_error = _CC_EMAIL_RE.sub("<EMAIL>", _CC_SECRET_RE.sub("<REDACTED_KEY>", f"{type(exc).__name__}: {exc}"))[:240]
            break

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
    """按显式参数或只读 DSH 桌面与无头配置解析认证模式（可选 auto、native、saved、account）。"""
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
    if _nonempty_safe_file(cred, min_bytes=1):
        return "saved"
    return "native"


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


def _probe_windows_cmdkey_targets() -> tuple[bool, bool]:
    """在 Windows 上以原始字节只读扫描 `cmdkey /list` 目标名，避免代码页解码错误且绝不读取凭据内容。"""
    if os.name != "nt":
        return False, False
    try:
        proc = subprocess.run(
            ["cmdkey", "/list"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False, False
    return _parse_windows_cmdkey_bytes((proc.stdout or b"") + b"\n" + (proc.stderr or b""))


def probe_agy_auth_dual_state_readonly(
    *,
    home: Path | None = None,
    cc_snapshot: dict[str, Any] | None = None,
    check_win_cred: bool | None = None,
) -> dict[str, Any]:
    """纯只读识别 Antigravity 账号 OAuth 基线与临时 API 覆盖双态（绝不读取任何密钥内容）。"""
    user_home = home or Path.home()
    gem = user_home / ".gemini"
    xdg_cfg = (
        Path(os.environ["XDG_CONFIG_HOME"])
        if (home is None and os.environ.get("XDG_CONFIG_HOME"))
        else (user_home / ".config")
    )
    use_win_cred = (home is None) if check_win_cred is None else bool(check_win_cred)
    win_oauth, win_byok = _probe_windows_cmdkey_targets() if use_win_cred else (False, False)

    oauth_files = (
        gem / "antigravity-unified-session",
        gem / "oauth_creds.json",
        gem / "jetski-standalone-oauth-token",
        xdg_cfg / "antigravity" / "credential-user-scope",
    )
    file_oauth = any(_nonempty_safe_file(p, min_bytes=1) for p in oauth_files)
    account_oauth_present = bool(win_oauth or file_oauth)

    api_override_sources: list[str] = []
    byok_file = xdg_cfg / "antigravity" / "byok-secrets.json"
    file_byok = _nonempty_safe_file(byok_file, min_bytes=3)
    if win_byok or file_byok:
        api_override_sources.append("desktop_app_byok")

    cli_settings_model = ""
    cli_settings_provider = ""
    cli_custom_models = False
    cli_settings_path = gem / "antigravity-cli" / "settings.json"
    if core.is_safe_local_path(cli_settings_path) and core.win_fs_path(cli_settings_path).is_file():
        try:
            sdata = json.loads(core.read_bounded_bytes(cli_settings_path, 512 * 1024).decode("utf-8-sig"))
            if isinstance(sdata, dict):
                raw_m = sdata.get("model")
                if isinstance(raw_m, dict):
                    cli_settings_model = str(raw_m.get("name") or raw_m.get("slug") or "").strip()
                elif isinstance(raw_m, str):
                    cli_settings_model = raw_m.strip()
                cli_settings_provider = str(sdata.get("modelProvider") or "").strip()
                cli_custom_models = bool(sdata.get("customModelsConfig"))
        except (OSError, ValueError):
            pass
    if cli_settings_provider.casefold() == "gemini":
        api_override_sources.append("cli_settings_gemini_provider")
    if cli_custom_models:
        api_override_sources.append("cli_settings_custom_models")

    for env_key, tag in (
        ("GEMINI_API_KEY", "env_gemini_api_key"),
        ("GOOGLE_API_KEY", "env_google_api_key"),
        ("GOOGLE_GEMINI_BASE_URL", "env_google_gemini_base_url"),
    ):
        if str(os.environ.get(env_key) or "").strip():
            api_override_sources.append(tag)
    for bool_key, tag in (
        ("AGY_ADC_AUTH", "env_agy_adc_auth"),
        ("GOOGLE_GENAI_USE_VERTEXAI", "env_vertex_ai"),
    ):
        if str(os.environ.get(bool_key) or "").strip().lower() in ("1", "true", "yes", "on"):
            api_override_sources.append(tag)

    if cc_snapshot is not None:
        cc = cc_snapshot
    elif home is not None:
        cc = read_ccswitch_readonly(
            claude_home=user_home / ".claude",
            db_path=user_home / ".cc-switch" / "cc-switch.db",
        )
    else:
        cc = read_ccswitch_readonly()
    if bool(cc.get("agy_takeover_active")):
        api_override_sources.append("ccswitch_agy_takeover")

    api_override_active = bool(api_override_sources)
    if api_override_active:
        auth_mode = "temporary_api_override"
    elif account_oauth_present:
        auth_mode = "account_oauth"
    else:
        auth_mode = "none"

    ready = bool(account_oauth_present or api_override_active)
    if api_override_active and account_oauth_present:
        hint = f"临时 API 覆盖 ({', '.join(api_override_sources)})；账号 OAuth 基线保留"
    elif api_override_active:
        hint = f"临时 API 覆盖 ({', '.join(api_override_sources)})"
    elif account_oauth_present:
        hint = "Antigravity 账号 OAuth 登录态"
    else:
        hint = "未见 Antigravity 账号凭据或临时 API 覆盖"

    return {
        "ready": ready,
        "hint": hint,
        "auth_mode": auth_mode,
        "account_oauth_present": account_oauth_present,
        "api_override_active": api_override_active,
        "api_override_sources": api_override_sources,
        "cli_settings_model": cli_settings_model,
        "cli_settings_provider": cli_settings_provider,
    }


def resolve_opencode_config_dir(
    config_dir: Path | None = None,
    *,
    home: Path | None = None,
) -> Path:
    """解析 OpenCode 配置目录：优先 OPENCODE_CONFIG_DIR，POSIX 其次 $XDG_CONFIG_HOME/opencode，默认 ~/.config/opencode。"""
    if config_dir is not None:
        return core.strip_win_extended_drive(config_dir.expanduser())
    if home is None:
        env_cfg = str(os.environ.get("OPENCODE_CONFIG_DIR") or "").strip()
        if env_cfg:
            return core.strip_win_extended_drive(Path(env_cfg).expanduser())
        if os.name != "nt":
            xdg_cfg = str(os.environ.get("XDG_CONFIG_HOME") or "").strip()
            if xdg_cfg:
                return core.strip_win_extended_drive(Path(xdg_cfg).expanduser() / "opencode")
    return (home or Path.home()) / ".config" / "opencode"


def resolve_opencode_data_dir(
    data_dir: Path | None = None,
    *,
    home: Path | None = None,
) -> Path:
    """解析 OpenCode 数据目录：优先 OPENCODE_DATA_DIR，其次 $XDG_DATA_HOME/opencode，默认 ~/.local/share/opencode。"""
    if data_dir is not None:
        return core.strip_win_extended_drive(data_dir.expanduser())
    if home is None:
        env_data = str(os.environ.get("OPENCODE_DATA_DIR") or "").strip()
        if env_data:
            return core.strip_win_extended_drive(Path(env_data).expanduser())
        xdg_data = str(os.environ.get("XDG_DATA_HOME") or "").strip()
        if xdg_data:
            return core.strip_win_extended_drive(Path(xdg_data).expanduser() / "opencode")
    return (home or Path.home()) / ".local" / "share" / "opencode"


def read_opencode_config_readonly(
    config_dir: Path | None = None,
    *,
    home: Path | None = None,
) -> dict[str, Any]:
    """纯只读提取 opencode.json 中的非敏感供应商、模型限额、插件与代理清单（绝不读取或输出密钥）。"""
    cdir = resolve_opencode_config_dir(config_dir, home=home)
    cfg_file = cdir / "opencode.json"
    out: dict[str, Any] = {
        "present": False,
        "model": "",
        "share": "",
        "warming": None,
        "subagent_depth": None,
        "compaction": {},
        "plugins": [],
        "providers": {},
        "agents_present": [],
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
    except (OSError, ValueError):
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
            has_inline_key = bool(
                str(pval.get("apiKey") or pval.get("api_key") or opts.get("apiKey") or opts.get("api_key") or "").strip()
            )
            env_vars = [
                str(ev).strip()
                for ev in (pval.get("env") or [])
                if isinstance(ev, str) and ev.strip()
            ]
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
            providers_safe[pid] = {
                "configured": True,
                "base_url": base_url,
                "has_api_key": has_inline_key,
                "env_vars": env_vars,
                "models": models_safe,
            }
    out["providers"] = providers_safe
    return out


def is_opencode_provider_ready(provider: str, auth_info: dict[str, Any]) -> bool:
    """判断 OpenCode 指定供应商在当前凭据快照中是否已就绪（兼容 google-ai-plan 与 google 别名，拒绝空供应商回退）。"""
    pid = (provider or "").strip().lower()
    if not pid:
        return False
    ready_set = {str(p).strip().lower() for p in (auth_info.get("ready_providers") or []) if str(p).strip()}
    if pid in ready_set:
        return True
    if pid == "google-ai-plan" and "google" in ready_set:
        return True
    return False


def _probe_opencode_auth_json_files(
    *,
    data_dir: Path | None,
    home: Path | None,
) -> tuple[bool, list[tuple[str, str]]]:
    """只读检查 ~/.local/share/opencode/auth.json 与 $XDG_DATA_HOME/opencode/auth.json（绝不读取或输出密钥值）。"""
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
        except (OSError, ValueError):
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
                if isinstance(pval, str) and pval.strip():
                    discovered.append((pid, "auth_json"))
                elif isinstance(pval, dict) and pval:
                    if pval.get("disabled") is True or pval.get("active") is False:
                        continue
                    has_nonempty = any(
                        (isinstance(v, str) and bool(v.strip())) or (isinstance(v, (dict, list)) and bool(v))
                        for k, v in pval.items()
                        if k not in ("disabled", "active")
                    )
                    if not has_nonempty:
                        continue
                    rt = str(pval.get("type") or "").strip().lower()
                    tag = f"auth_json:{rt}" if _OPENCODE_SAFE_CRED_TYPE_RE.fullmatch(rt) else "auth_json"
                    discovered.append((pid, tag))
    return found_file, discovered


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
        for attempt in range(2):
            att_creds: dict[str, dict[str, Any]] = {}
            att_ready: list[tuple[str, str]] = []
            try:
                with core.readonly_sqlite_snapshot(db_path, max_bytes=_MAX_CCSWITCH_DB_BYTES) as conn:
                    conn.execute("PRAGMA trusted_schema=OFF")
                    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    if "credential" in tables:
                        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(credential)") if isinstance(r[1], str)}
                        if "integration_id" in cols:
                            sel_cols = ["integration_id"]
                            has_active = "active" in cols
                            has_value = "value" in cols
                            if has_active:
                                sel_cols.append("active")
                            if has_value:
                                sel_cols.append("value")
                            q_sel = ",".join(core.quote_sqlite_ident(c) for c in sel_cols)
                            for row in conn.execute(f"SELECT {q_sel} FROM credential"):
                                rec = dict(zip(sel_cols, row))
                                raw_iid = str(rec.get("integration_id") or "").strip().lower()
                                if not raw_iid:
                                    continue
                                is_active = bool(rec.get("active")) if has_active else True
                                cred_type = ""
                                raw_val = rec.get("value")
                                if has_value and isinstance(raw_val, str) and raw_val.strip().startswith("{"):
                                    try:
                                        vobj = json.loads(raw_val)
                                        if isinstance(vobj, dict):
                                            rt = str(vobj.get("type") or "").strip().lower()
                                            if _OPENCODE_SAFE_CRED_TYPE_RE.fullmatch(rt):
                                                cred_type = rt
                                    except ValueError:
                                        pass
                                bucket = att_creds.setdefault(
                                    raw_iid,
                                    {"active_count": 0, "total_count": 0, "types": set()},
                                )
                                bucket["total_count"] += 1
                                if cred_type:
                                    bucket["types"].add(cred_type)
                                if is_active:
                                    bucket["active_count"] += 1
                                    att_ready.append((raw_iid, f"db:{cred_type}" if cred_type else "db"))
                db_credentials = {
                    pid: {
                        "active_count": meta["active_count"],
                        "total_count": meta["total_count"],
                        "types": sorted(meta["types"]),
                    }
                    for pid, meta in sorted(att_creds.items())
                }
                for pid, src in att_ready:
                    _mark_ready(pid, src)
                read_error = ""
                break
            except (sqlite3.DatabaseError, OSError) as exc:
                read_error = _CC_EMAIL_RE.sub("<EMAIL>", _CC_SECRET_RE.sub("<REDACTED_KEY>", f"{type(exc).__name__}: {exc}"))[:240]
                if attempt == 0:
                    time.sleep(0.05)
                    continue
            except (sqlite3.Error, ValueError) as exc:
                read_error = _CC_EMAIL_RE.sub("<EMAIL>", _CC_SECRET_RE.sub("<REDACTED_KEY>", f"{type(exc).__name__}: {exc}"))[:240]
                break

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

    return {
        "ready": ready,
        "hint": hint,
        "db_present": db_present,
        "auth_json_present": auth_json_present,
        "db_read_error": read_error,
        "free_models_enabled": not free_disabled,
        "ready_providers": ready_providers,
        "provider_sources": {pid: sorted(srcs) for pid, srcs in sorted(provider_sources.items())},
        "db_credentials": db_credentials,
        "config_present": bool(cfg.get("present")),
        "config_model": str(cfg.get("model") or ""),
        "config_providers": cfg.get("providers") or {},
    }


def probe_auth_readiness(
    canon: str,
    *,
    cc_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """只读检查各端本地凭据或登录态文件是否存在（绝不输出任何密钥内容）。"""
    c = canonical_target(canon)
    home = Path.home()
    if c == "codex":
        codex_home = Path(os.environ.get("CODEX_HOME") or (home / ".codex"))
        has_auth_json = _nonempty_safe_file(codex_home / "auth.json", min_bytes=1)
        has_codex_key = bool(str(os.environ.get("CODEX_API_KEY") or "").strip())
        has_openai_key = bool(str(os.environ.get("OPENAI_API_KEY") or "").strip())
        ready = bool(has_codex_key or has_auth_json)
        if ready:
            hint = "auth.json / CODEX_API_KEY"
        elif has_openai_key:
            hint = "检测到 OPENAI_API_KEY 但缺少 auth.json 或 CODEX_API_KEY（无头 codex exec 需后者）"
        else:
            hint = "未见 ~/.codex/auth.json 或 CODEX_API_KEY"
        return {"ready": ready, "hint": hint}
    if c == "claude":
        cc = cc_snapshot if cc_snapshot is not None else read_ccswitch_readonly()
        claude_home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude"))
        ready = bool(
            os.environ.get("ANTHROPIC_API_KEY")
            or os.environ.get("ANTHROPIC_AUTH_TOKEN")
            or cc["active_model"]
            or _nonempty_safe_file(claude_home / "settings.json", min_bytes=1)
        )
        safe_card = redact_ccswitch_label(str(cc.get("active_card") or ""))
        hint = f"CC Switch: {safe_card}" if safe_card else ("settings.json 或环境变量" if ready else "未见 Claude 认证配置")
        return {"ready": ready, "hint": hint}
    if c == "dsh":
        dsh_home = Path(os.environ.get("DSH_HOME") or (home / ".dsh"))
        cred = dsh_home / ".credentials.yaml"
        has_cred = _nonempty_safe_file(cred, min_bytes=1)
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
    if c == "opencode":
        return probe_opencode_auth_readonly()
    return probe_agy_auth_dual_state_readonly(cc_snapshot=cc_snapshot)


def default_profile_path() -> Path:
    here = Path(__file__).resolve()
    candidates = [
        here.parent.parent / "fleet_profile.json",
        here.parents[2] / "template" / "skills" / "cae-interop" / "fleet_profile.json",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return candidates[0]


def model_supports_client(meta: Any, canon: str) -> bool:
    """判断模型配置条目是否适用于指定规范客户端（兼容 Schema v2 clients 与旧版 agent / compatible_agents）。"""
    if not isinstance(meta, dict):
        return False
    if meta.get("agent") == canon:
        return True
    for list_key in ("clients", "compatible_agents"):
        compat = meta.get(list_key)
        if isinstance(compat, list) and canon in compat:
            return True
    return False


def _profile_models_map(profile: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """统一读取 Schema v2 model_families 与旧版 subscription_matrix.models。"""
    out: dict[str, dict[str, Any]] = {}
    v1_models = (profile.get("subscription_matrix") or {}).get("models")
    if isinstance(v1_models, dict):
        for k, v in v1_models.items():
            if isinstance(k, str) and k.strip() and isinstance(v, dict):
                out[k.strip()] = v
    v2_models = profile.get("model_families")
    if isinstance(v2_models, dict):
        for k, v in v2_models.items():
            if isinstance(k, str) and k.strip() and isinstance(v, dict):
                prev = out.get(k.strip())
                out[k.strip()] = core.deep_merge_dict(prev, v) if isinstance(prev, dict) else v
    return out


def _client_selection_rules(profile: dict[str, Any], canon: str) -> dict[str, Any]:
    """统一读取 Schema v2 selection_policy.clients.<canon> 与旧版 client_catalog_rules.<canon>。"""
    v1_rules = ((profile.get("client_catalog_rules") or {}).get(canon)) or {}
    v2_rules = (((profile.get("selection_policy") or {}).get("clients") or {}).get(canon)) or {}
    if isinstance(v1_rules, dict) and isinstance(v2_rules, dict):
        return core.deep_merge_dict(v1_rules, v2_rules)
    return dict(v2_rules if isinstance(v2_rules, dict) else (v1_rules if isinstance(v1_rules, dict) else {}))


_AGY_EFFORT_SUFFIX_RE = re.compile(r"-(?:none|off|low|medium|high|xhigh|max)$", re.I)
_CLAUDE_CROSS_VENDOR_PREFIXES: tuple[str, ...] = ("k3", "kimi", "claude-", "gpt-", "gemini-")


def resolve_effective_net_window(
    canon: str,
    model: str = "",
    *,
    profile: dict[str, Any] | None = None,
    profile_path: Path | None = None,
    codex_home: Path | None = None,
) -> int:
    """解析目标客户端与模型在当前环境下的有效净上下文窗口 Token 数（供双约束分片预算计算）。"""
    c = canonical_target(canon)
    prof = profile
    if prof is None:
        ppath = profile_path or default_profile_path()
        prof = core.load_profile_with_local(ppath) if core.win_fs_path(ppath).is_file() else {}
    clients_meta = prof.get("clients") if isinstance(prof.get("clients"), dict) else {}
    c_meta = clients_meta.get(c) if isinstance(clients_meta.get(c), dict) else {}
    default_win = {
        "agy": 512_000,
        "codex": 272_000,
        "claude": 200_000,
        "dsh": 1_048_576,
        "opencode": 272_000,
    }[c]
    if type(c_meta.get("default_net_window_tokens")) is int and c_meta["default_net_window_tokens"] > 0:
        default_win = int(c_meta["default_net_window_tokens"])

    raw_base = (model or "").split("#", 1)[0].strip()
    low_base = raw_base.casefold()
    models_map = _profile_models_map(prof)
    by_lower = {k.casefold(): v for k, v in models_map.items()}
    fam_key = low_base
    if c == "opencode" and "/" in fam_key and fam_key not in by_lower:
        fam_key = fam_key.split("/", 1)[1]
    elif c == "agy" and fam_key not in by_lower:
        fam_key = _AGY_EFFORT_SUFFIX_RE.sub("", fam_key)
    meta = by_lower.get(low_base) or by_lower.get(fam_key) or {}

    if c == "claude":
        if "[1m]" in low_base:
            return int(meta.get("effective_net_window_tokens") or meta.get("context_window") or 1_048_576)
        untagged = meta.get("claude_untagged_net_window_tokens")
        return int(untagged) if (type(untagged) is int and untagged > 0) else 200_000

    if c == "codex":
        codex_cfg = read_codex_config_readonly(codex_home)
        cfg_win = codex_cfg.get("context_window")
        if type(cfg_win) is int and cfg_win > 0:
            return cfg_win
        cat_def = meta.get("effective_net_window_tokens") or meta.get("catalog_default_context_window")
        return int(cat_def) if (type(cat_def) is int and cat_def > 0) else default_win

    if c == "opencode":
        if low_base.endswith("-free") or low_base.startswith("opencode/"):
            return int(meta.get("effective_net_window_tokens") or meta.get("context_window") or 200_000)
        oc_win = meta.get("opencode_net_window_tokens") or meta.get("input_window") or meta.get("effective_net_window_tokens") or meta.get("context_window")
        return int(oc_win) if (type(oc_win) is int and oc_win > 0) else default_win

    if c == "agy" and ("claude-" in low_base or "opus" in low_base or "sonnet" in low_base):
        return 200_000

    win_val = meta.get("effective_net_window_tokens") or meta.get("context_window")
    return int(win_val) if (type(win_val) is int and win_val > 0) else default_win


def _detect_claude_provider_family(cc: dict[str, Any], router_card_name: str = "PrimaryRouter") -> str:
    """识别 Claude Code 当前生效端点所属供应商家族；启用代理接管或本地多路路由时返回 'router'。"""
    if "claude" in (cc.get("proxy_takeover") or []):
        return "router"
    active_card = str(cc.get("active_card") or "").strip()
    if active_card and router_card_name and active_card.casefold() == router_card_name.strip().casefold():
        return "router"
    set_t = cc.get("claude_settings_tuning") if isinstance(cc.get("claude_settings_tuning"), dict) else {}
    card_t = cc.get("active_card_tuning") if isinstance(cc.get("active_card_tuning"), dict) else {}
    base_url = str(set_t.get("base_url") or card_t.get("base_url") or "").strip().casefold()
    eff_model = str(cc.get("effective_model") or cc.get("active_model") or "").strip().casefold()
    if any(host in base_url for host in ("127.0.0.1", "localhost")):
        return "router"
    if "deepseek" in base_url or eff_model.startswith("deepseek") or active_card.casefold() == "deepseek":
        return "deepseek"
    if "kimi" in base_url or "moonshot" in base_url or eff_model.startswith(("k3", "kimi")) or active_card.casefold() == "kimi":
        return "kimi"
    if "api.anthropic.com" in base_url or eff_model.startswith("claude"):
        return "anthropic"
    return ""


def _claude_model_matches_family(slug: str, meta: dict[str, Any] | None, family: str) -> bool:
    """在非路由锁定态下校验候选模型是否归属当前生效供应商家族，阻断未激活异构卡片泄露。"""
    if not family or family == "router":
        return True
    s = (slug or "").strip().casefold()
    if not s:
        return False
    card_tag = str((meta or {}).get("card") or "").strip().casefold()
    if family == "deepseek":
        if card_tag and card_tag != "deepseek":
            return False
        return s.startswith("deepseek") or card_tag == "deepseek"
    if family == "kimi":
        if card_tag and card_tag != "kimi":
            return False
        return s.startswith(("k3", "kimi")) or card_tag == "kimi"
    if family == "anthropic":
        return (not card_tag) and s.startswith("claude")
    return True


def _match_blocked_auto_token(slug: str, blocked_tokens: tuple[str, ...]) -> str:
    """检查模型标识是否命中自动选型屏蔽词元，返回首个命中的词元或空串。"""
    if not slug or not blocked_tokens:
        return ""
    low = slug.casefold()
    parts = set(re.split(r"[-_./\[\]#]+", low))
    for tok in blocked_tokens:
        if tok in parts or tok in low:
            return tok
    return ""


def _build_client_catalog(
    canon: str,
    profile: dict[str, Any],
    *,
    cc_snapshot: dict[str, Any] | None = None,
    agy_auth: dict[str, Any] | None = None,
    opencode_auth: dict[str, Any] | None = None,
    binary_info: dict[str, Any] | None = None,
    probe_live_cli: bool = False,
) -> dict[str, Any]:
    """构建单客户端完整模型目录与动态子集对账结果（零静默抹除 CLI 现役模型）。"""
    home = Path.home()
    models: dict[str, dict[str, Any]] = {}
    cache_client_ver = ""

    matrix = _profile_models_map(profile)
    rules = _client_selection_rules(profile, canon)
    blocked_tokens = tuple(
        str(t).strip().casefold()
        for t in (rules.get("blocked_auto_tokens") or [])
        if str(t).strip()
    )
    matrix_by_key = {
        str(k).strip().casefold(): v
        for k, v in matrix.items()
        if isinstance(v, dict) and model_supports_client(v, canon)
    }

    claude_cc: dict[str, Any] | None = None
    claude_family = ""
    if canon == "claude":
        claude_cc = cc_snapshot if cc_snapshot is not None else read_ccswitch_readonly()
        router_name = str(rules.get("router_card_name") or "PrimaryRouter")
        claude_family = _detect_claude_provider_family(claude_cc, router_card_name=router_name)

    oc_auth: dict[str, Any] | None = None
    oc_provider_models: dict[str, list[dict[str, Any]]] = {}
    oc_aliases: dict[str, str] = {}
    if canon == "opencode":
        oc_auth = opencode_auth if opencode_auth is not None else probe_opencode_auth_readonly()
        oc_provider_models, oc_aliases = _derive_opencode_catalog_from_profile(profile)

    def _oc_slug_ready(slug_text: str) -> bool:
        if oc_auth is None:
            return False
        prov, sep, rest = slug_text.partition("/")
        if not sep or not prov.strip() or not rest.strip():
            return False
        return is_opencode_provider_ready(prov.strip().lower(), oc_auth)

    def _classify_auto_selectability(slug_text: str, meta: dict[str, Any] | None) -> tuple[bool, str]:
        if isinstance(meta, dict) and (meta.get("enabled") is False or meta.get("auto_selectable") is False):
            hit_bt = _match_blocked_auto_token(slug_text, blocked_tokens)
            return False, f"blocked_auto_token:{hit_bt}" if hit_bt else "disabled_in_profile"
        hit_tok = _match_blocked_auto_token(slug_text, blocked_tokens)
        if hit_tok:
            return False, f"blocked_auto_token:{hit_tok}"
        if canon == "opencode" and oc_auth is not None:
            prov, sep, _ = slug_text.partition("/")
            p_clean = prov.strip().lower() if sep else ""
            if not p_clean or not is_opencode_provider_ready(p_clean, oc_auth):
                return False, f"provider_auth_unready:{p_clean or 'unknown'}"
            prov_srcs = set((oc_auth.get("provider_sources") or {}).get(p_clean) or ())
            if prov_srcs == {"builtin_free"}:
                return False, "builtin_free_channel"
        if canon == "claude" and claude_family and claude_family != "router":
            if not _claude_model_matches_family(slug_text, meta, claude_family):
                return False, f"cross_vendor_locked:{claude_family}"
        return True, ""

    def register(
        slug: str,
        source: str,
        *,
        display: str = "",
        levels: list[str] | None = None,
        active: bool = False,
        configured_effort: str = "",
        context_window: int | None = None,
        max_context_window: int | None = None,
        effective_context_window_percent: int | None = None,
    ) -> None:
        s = (slug or "").strip()
        if not s:
            return
        key = s.casefold()
        if canon == "agy":
            fam_key = _AGY_EFFORT_SUFFIX_RE.sub("", key)
        elif canon == "opencode" and "/" in key:
            fam_key = key.split("/", 1)[1]
        else:
            fam_key = key
        m_meta = matrix_by_key.get(key) or matrix_by_key.get(fam_key)
        auto_ok, filter_reason = _classify_auto_selectability(s, m_meta)
        net_win = resolve_effective_net_window(canon, s, profile=profile)
        row = models.setdefault(
            key,
            {
                "slug": s,
                "display": display or s,
                "source": source,
                "efforts": [],
                "active": False,
                "auto_selectable": auto_ok,
                "effective_net_window_tokens": net_win,
            },
        )
        if source in ("live_cli", "local_catalog") or row["source"] == "profile":
            row["slug"] = s
            row["source"] = source
            if display:
                row["display"] = display
        row["auto_selectable"] = auto_ok
        if filter_reason:
            row["filter_reason"] = filter_reason
        else:
            row.pop("filter_reason", None)
        if levels:
            filtered = [lv for lv in levels if lv in ALL_EFFORTS]
            if filtered:
                row["efforts"] = filtered
        elif not row["efforts"]:
            m_inline_eff = re.search(r"-(none|off|low|medium|high|xhigh|max)$", key) if canon == "agy" else None
            if m_inline_eff:
                row["efforts"] = [validate_effort(m_inline_eff.group(1), canon)]
            elif isinstance(m_meta, dict) and m_meta.get("supported_efforts"):
                row["efforts"] = [lv for lv in m_meta["supported_efforts"] if lv in ALL_EFFORTS]
        if active:
            row["active"] = True
        if configured_effort:
            row["configured_effort"] = configured_effort
        if type(context_window) is int and context_window > 0:
            row["context_window"] = context_window
        if type(max_context_window) is int and max_context_window > 0:
            row["max_context_window"] = max_context_window
        if type(effective_context_window_percent) is int and 0 < effective_context_window_percent <= 100:
            row["effective_context_window_percent"] = effective_context_window_percent

    for raw_slug, meta in matrix.items():
        if not model_supports_client(meta, canon):
            continue
        if meta.get("enabled") is False or meta.get("auto_selectable") is False:
            continue
        slug_str = str(raw_slug).strip()
        if canon == "opencode" and "/" not in slug_str:
            continue
        if canon == "claude" and not _claude_model_matches_family(slug_str, meta, claude_family):
            continue
        if canon == "opencode" and not _oc_slug_ready(slug_str):
            continue
        register(
            slug_str,
            "profile",
            display=str(meta.get("display_name") or ""),
            levels=list(meta.get("supported_efforts") or []),
        )

    for bm in rules.get("builtin_models", []):
        if isinstance(bm, dict) and bm.get("slug"):
            bslug = str(bm["slug"]).strip()
            bmeta = matrix_by_key.get(bslug.casefold())
            if isinstance(bmeta, dict) and (bmeta.get("enabled") is False or bmeta.get("auto_selectable") is False):
                continue
            if canon == "claude" and not _claude_model_matches_family(bslug, bm, claude_family):
                continue
            if canon == "opencode" and not _oc_slug_ready(bslug):
                continue
            register(bslug, "profile", display=str(bm.get("display_name") or ""), levels=list(bm.get("supported_efforts") or []))

    live_probed_ok = False
    live_cli_slugs: list[str] = []
    if probe_live_cli and canon in ("agy", "opencode"):
        binfo = binary_info if isinstance(binary_info, dict) else resolve_client_binary(canon)
        if binfo.get("installed") and binfo.get("path"):
            ok_live, live_items = probe_live_cli_models(canon, str(binfo["path"]))
            if ok_live:
                live_probed_ok = True
                for item in live_items:
                    live_cli_slugs.append(item["slug"])
                    register(item["slug"], "live_cli", display=item["display"])

    if canon == "codex":
        codex_home = Path(os.environ.get("CODEX_HOME") or (home / ".codex"))
        cache = codex_home / "models_cache.json"
        if core.is_safe_local_path(cache) and core.win_fs_path(cache).is_file():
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
                            register(
                                str(item["slug"]),
                                "local_catalog",
                                display=str(item.get("display_name") or ""),
                                levels=effs,
                                context_window=item.get("context_window"),
                                max_context_window=item.get("max_context_window"),
                                effective_context_window_percent=item.get("effective_context_window_percent"),
                            )
            except (OSError, ValueError):
                pass
        codex_cfg = read_codex_config_readonly(codex_home)
        raw_codex_eff = str(codex_cfg.get("reasoning_effort") or "").strip().lower()
        cfg_eff = raw_codex_eff if raw_codex_eff in ALL_EFFORTS else ""
        if codex_cfg["model"]:
            register(codex_cfg["model"], "client_config", active=True, configured_effort=cfg_eff)

    elif canon == "agy":
        auth_state = agy_auth if agy_auth is not None else probe_agy_auth_dual_state_readonly(cc_snapshot=cc_snapshot)
        if not auth_state.get("api_override_active"):
            for rel in ("antigravity/model_catalog.json", "antigravity-cli/model_catalog.json", "antigravity/cae_usage_cache.json"):
                p = home / ".gemini" / rel
                if not (core.is_safe_local_path(p) and core.win_fs_path(p).is_file()):
                    continue
                try:
                    data = json.loads(core.read_bounded_bytes(p, 4 * 1024 * 1024).decode("utf-8-sig"))
                    if isinstance(data, dict) and isinstance(data.get("models"), list):
                        cache_client_ver = str(data.get("client_version") or "")
                        for item in data["models"]:
                            if not isinstance(item, dict) or not item.get("slug"):
                                continue
                            raw_slug = str(item["slug"]).strip()
                            if not raw_slug or "gemini-api://" in raw_slug.casefold():
                                continue
                            raw_effs = item.get("supported_efforts") or item.get("supported_reasoning_levels") or []
                            effs = [
                                str(lv.get("effort") if isinstance(lv, dict) else lv).strip().lower()
                                for lv in raw_effs
                            ]
                            # 零静默抹除：完整保留原始目录型号，仅以 auto_selectable 与 filtered_out 区分自动选型策略
                            register(
                                raw_slug,
                                "local_catalog",
                                display=str(item.get("display_name") or ""),
                                levels=effs or None,
                            )
                        break
                except (OSError, ValueError):
                    pass

    elif canon == "claude":
        cc = claude_cc or read_ccswitch_readonly()
        eff_model = cc.get("effective_model") or cc["active_model"]
        if eff_model and _claude_model_matches_family(eff_model, matrix_by_key.get(eff_model.casefold()), claude_family):
            active_src = "provider_card" if ("claude" in cc["proxy_takeover"] and cc["active_card"]) else "client_config"
            register(eff_model, active_src, active=True)
        tuning = cc.get("claude_settings_tuning") or {}
        sub_m = str(tuning.get("subagent_model") or "").strip()
        if sub_m and _claude_model_matches_family(sub_m, matrix_by_key.get(sub_m.casefold()), claude_family):
            register(sub_m, "client_config")
        for slot_model in (tuning.get("alias_models") or {}).values():
            sm = str(slot_model or "").strip()
            if sm and _claude_model_matches_family(sm, matrix_by_key.get(sm.casefold()), claude_family):
                register(sm, "client_config")
        for card in cc["cards"]:
            c_model = str(card.get("model") or "").strip()
            if not c_model:
                continue
            if claude_family and claude_family != "router" and not card.get("active"):
                continue
            if not _claude_model_matches_family(c_model, matrix_by_key.get(c_model.casefold()), claude_family):
                continue
            card_active = bool(card.get("active")) and (
                "claude" in cc["proxy_takeover"] or not cc["settings_model"]
            )
            register(c_model, "provider_card", active=card_active)

    elif canon == "dsh":
        dsh_home = Path(os.environ.get("DSH_HOME") or (home / ".dsh"))
        prof = probe_dsh_profile_readonly(dsh_home)
        if prof["model"]:
            register(prof["model"], "client_config", active=True)
        cfg = dsh_home / "config.json"
        if core.is_safe_local_path(cfg) and core.win_fs_path(cfg).is_file():
            try:
                data = json.loads(core.read_bounded_bytes(cfg, 512 * 1024).decode("utf-8-sig"))
                if isinstance(data, dict) and isinstance(data.get("model"), str):
                    register(data["model"], "client_config", active=True)
            except (OSError, ValueError):
                pass

    elif canon == "opencode":
        assert oc_auth is not None
        for prov, entries in oc_provider_models.items():
            if not is_opencode_provider_ready(prov, oc_auth):
                continue
            for item in entries:
                slug = item["slug"]
                if slug.casefold() not in models:
                    register(slug, "profile", display=item["display"], levels=list(item["efforts"]))
        cfg_provs = oc_auth.get("config_providers") if isinstance(oc_auth.get("config_providers"), dict) else {}
        for pid, pmeta in cfg_provs.items():
            if not isinstance(pmeta, dict) or not is_opencode_provider_ready(pid, oc_auth):
                continue
            pmodels = pmeta.get("models") if isinstance(pmeta.get("models"), dict) else {}
            for mid, mmeta in pmodels.items():
                full_slug = mid if "/" in mid else f"{pid}/{mid}"
                disp = str(mmeta.get("name") or "") if isinstance(mmeta, dict) else ""
                effs = list(mmeta.get("efforts") or []) if isinstance(mmeta, dict) else []
                register(full_slug, "client_config", display=disp, levels=effs or None)
        cfg_model_raw = str(oc_auth.get("config_model") or "").strip()
        if cfg_model_raw:
            try:
                cfg_base, cfg_var = split_model_and_variant(cfg_model_raw, "opencode")
            except ValueError:
                cfg_base, cfg_var = "", ""
            if cfg_base:
                cfg_base = oc_aliases.get(cfg_base.casefold(), cfg_base)
            if cfg_base and _oc_slug_ready(cfg_base):
                register(cfg_base, "client_config", active=True, configured_effort=cfg_var)

    full_name = "antigravity" if canon == "agy" else canon
    native_cfg = (profile.get("native_agent_profiles") or {}).get(full_name) or {}
    pref_model = str(rules.get("default_model") or native_cfg.get("main_model") or "").strip().casefold()
    pref_family = str(native_cfg.get("main_model_family") or "").strip().casefold()

    def _is_preferred(m: dict[str, Any]) -> bool:
        slug_l = m["slug"].casefold()
        if pref_model and slug_l == pref_model:
            return True
        if pref_family and pref_family in slug_l:
            return True
        return False

    if canon == "agy":
        fam_priority = [
            str(f).strip().casefold()
            for f in (rules.get("family_priority") or ["neon", "carbon", "hydrogen"])
            if str(f).strip()
        ]

        def _agy_family_rank(m: dict[str, Any]) -> int:
            slug_l = m["slug"].casefold()
            for idx, fam in enumerate(fam_priority):
                if fam in slug_l:
                    return idx
            return 99

        def _has_inline_effort_suffix(m: dict[str, Any]) -> bool:
            return bool(_AGY_EFFORT_SUFFIX_RE.search(m["slug"]))

        sorted_models = sorted(
            models.values(),
            key=lambda m: (
                not m.get("auto_selectable", True),
                not m["active"],
                _agy_family_rank(m),
                _has_inline_effort_suffix(m),
                not _is_preferred(m),
                m["slug"],
            ),
        )
    elif canon == "opencode":
        prov_priority = [
            str(p).strip().casefold()
            for p in (rules.get("provider_priority") or ["openai", "google-ai-plan", "deepseek", "opencode"])
            if str(p).strip()
        ]
        builtin_order = {
            item["slug"].casefold(): idx
            for idx, item in enumerate(
                entry for grp in oc_provider_models.values() for entry in grp
            )
        }

        def _oc_prov_rank(m: dict[str, Any]) -> int:
            slug_l = m["slug"].casefold()
            prov = slug_l.split("/", 1)[0] if "/" in slug_l else ""
            try:
                return prov_priority.index(prov)
            except ValueError:
                return 99

        sorted_models = sorted(
            models.values(),
            key=lambda m: (
                not m.get("auto_selectable", True),
                not m["active"],
                not _is_preferred(m),
                _oc_prov_rank(m),
                builtin_order.get(m["slug"].casefold(), 999),
                m["slug"],
            ),
        )
    else:
        sorted_models = sorted(
            models.values(),
            key=lambda m: (
                not m.get("auto_selectable", True),
                not m["active"],
                not _is_preferred(m),
                m["source"] not in ("live_cli", "local_catalog"),
                m["slug"],
            ),
        )

    discovered_lower = {m["slug"].casefold() for m in sorted_models}
    missing_live = [s for s in live_cli_slugs if s.casefold() not in discovered_lower]
    filtered_out = [
        {"slug": m["slug"], "reason": str(m.get("filter_reason") or "filtered")}
        for m in sorted_models
        if not m.get("auto_selectable", True)
    ]
    return {
        "models": sorted_models,
        "cache_client_version": cache_client_ver,
        "discovery_completeness": "complete" if live_probed_ok else "unprobed",
        "live_cli_models": live_cli_slugs,
        "missing_live_models": missing_live,
        "filtered_out": filtered_out,
    }


def _load_models_for_client(
    canon: str,
    profile: dict[str, Any],
    *,
    cc_snapshot: dict[str, Any] | None = None,
    agy_auth: dict[str, Any] | None = None,
    opencode_auth: dict[str, Any] | None = None,
    probe_live_cli: bool = False,
) -> tuple[list[dict[str, Any]], str]:
    cat = _build_client_catalog(
        canon,
        profile,
        cc_snapshot=cc_snapshot,
        agy_auth=agy_auth,
        opencode_auth=opencode_auth,
        probe_live_cli=probe_live_cli,
    )
    return cat["models"], cat["cache_client_version"]


def discover_fleet(
    profile_path: Path | None = None,
    *,
    cc_snapshot: dict[str, Any] | None = None,
    probe_live_cli: bool = True,
) -> dict[str, Any]:
    """统一探测五客户端可执行程序、版本、动态模型目录、子集对账状态及凭据就绪态。"""
    ppath = profile_path or default_profile_path()
    profile = core.load_profile_with_local(ppath) if core.win_fs_path(ppath).is_file() else {}
    cc_snap = cc_snapshot if cc_snapshot is not None else read_ccswitch_readonly()
    skip_env = str(os.environ.get("CAE_SKIP_LIVE_CLI_MODELS") or "").strip().lower() in ("1", "true", "yes", "on")
    eff_probe_live = bool(probe_live_cli and not skip_env)
    clients: dict[str, Any] = {}
    for canon in CLIENTS:
        bin_info = resolve_client_binary(canon)
        auth_info = probe_auth_readiness(canon, cc_snapshot=cc_snap)
        cat = _build_client_catalog(
            canon,
            profile,
            cc_snapshot=cc_snap,
            agy_auth=auth_info if canon == "agy" else None,
            opencode_auth=auth_info if canon == "opencode" else None,
            binary_info=bin_info,
            probe_live_cli=eff_probe_live,
        )
        entry: dict[str, Any] = {
            "installed": bin_info["installed"],
            "cli_path": bin_info["path"],
            "cli_version": bin_info["version"],
            "cli_installations": bin_info.get("installations", []),
            "cache_client_version": cat["cache_client_version"],
            "discovery_completeness": cat["discovery_completeness"],
            "live_cli_models": cat["live_cli_models"],
            "missing_live_models": cat["missing_live_models"],
            "filtered_out": cat["filtered_out"],
            "auth_ready": auth_info["ready"],
            "auth_hint": auth_info["hint"],
            "models": cat["models"],
        }
        if canon == "agy":
            entry["auth_mode"] = auth_info.get("auth_mode", "none")
            entry["account_oauth_present"] = bool(auth_info.get("account_oauth_present"))
            entry["api_override_active"] = bool(auth_info.get("api_override_active"))
            entry["api_override_sources"] = list(auth_info.get("api_override_sources") or [])
            entry["cli_settings_model"] = auth_info.get("cli_settings_model", "")
            entry["cli_settings_provider"] = auth_info.get("cli_settings_provider", "")
        elif canon == "claude":
            entry["cc_switch"] = cc_snap
        elif canon == "dsh":
            entry["auth_mode"] = auth_info.get("auth_mode", "native")
            entry["auth_source"] = auth_info.get("auth_source", "none")
            entry["auth_provider"] = auth_info.get("provider", "")
        elif canon == "opencode":
            entry["ready_providers"] = list(auth_info.get("ready_providers") or [])
            entry["provider_sources"] = dict(auth_info.get("provider_sources") or {})
            entry["free_models_enabled"] = bool(auth_info.get("free_models_enabled", True))
            entry["db_present"] = bool(auth_info.get("db_present"))
            entry["auth_json_present"] = bool(auth_info.get("auth_json_present"))
            entry["config_present"] = bool(auth_info.get("config_present"))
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
    cc_snapshot: dict[str, Any] | None = None,
    agy_auth: dict[str, Any] | None = None,
    opencode_auth: dict[str, Any] | None = None,
) -> tuple[str, str, str]:
    """按别名、完整型号或默认首选解析目标模型与推理挡位；自动选型排除 auto_selectable=False 型号，显式点名保留识别。"""
    c = canonical_target(canon)
    eff_explicit = validate_effort(effort, c)
    ppath = profile_path or default_profile_path()
    profile = core.load_profile_with_local(ppath) if core.win_fs_path(ppath).is_file() else {}
    rules = _client_selection_rules(profile, c)
    aliases: dict[str, str] = {}
    oc_provider_models: dict[str, list[dict[str, Any]]] = {}
    if c == "opencode":
        oc_provider_models, oc_aliases = _derive_opencode_catalog_from_profile(profile)
        aliases.update(oc_aliases)
    for k, v in (rules.get("alias_map") or {}).items():
        aliases[str(k).strip().casefold()] = str(v).strip()
    cc_snap = cc_snapshot if cc_snapshot is not None else (read_ccswitch_readonly() if c == "claude" else None)
    oc_auth_snap = (
        (opencode_auth if opencode_auth is not None else probe_opencode_auth_readonly())
        if c == "opencode"
        else None
    )
    models, _cache_ver = (
        _load_models_for_client(c, profile, cc_snapshot=cc_snap)
        if c == "claude"
        else _load_models_for_client(
            c,
            profile,
            cc_snapshot=cc_snap,
            agy_auth=agy_auth if c == "agy" else None,
            opencode_auth=oc_auth_snap,
        )
    )
    by_key = {m["slug"].casefold(): m for m in models}

    raw = (query or "").strip()
    if raw.startswith("-"):
        raise ValueError(f"无效的模型标识: {query!r}")
    norm = raw.casefold()
    if not raw or norm in ("latest", "best", "auto", "最新", "最高"):
        eff_req = eff_explicit
        auto_pool = [m for m in models if m.get("auto_selectable", True)]
        active = next((m for m in auto_pool if m["active"]), None)
        if c == "opencode" and active is None:
            oc_prov_sources = (oc_auth_snap or {}).get("provider_sources") or {}
            auto_candidates = [
                m
                for m in auto_pool
                if set(oc_prov_sources.get(m["slug"].split("/", 1)[0].strip().lower()) or ()) != {"builtin_free"}
            ]
            chosen = auto_candidates[0] if auto_candidates else None
        else:
            chosen = active or (auto_pool[0] if auto_pool else None)
        if not chosen:
            return "", eff_req, "client_default"
        if eff_req and chosen["efforts"] and eff_req not in chosen["efforts"]:
            raise ValueError(f"模型 {chosen['slug']} 未声明支持挡位 {eff_req}")
        if eff_req:
            eff = eff_req
        else:
            cfg_eff = str(chosen.get("configured_effort") or "").strip().lower()
            default_tier = str(
                rules.get("default_effort")
                or (((profile.get("native_agent_profiles") or {}).get("antigravity" if c == "agy" else c) or {}).get("main_tier"))
                or ""
            ).strip().lower()
            if cfg_eff and cfg_eff in ALL_EFFORTS and (not chosen["efforts"] or cfg_eff in chosen["efforts"]):
                eff = cfg_eff
            elif default_tier and (not chosen["efforts"] or default_tier in chosen["efforts"]):
                eff = default_tier
            else:
                eff = next((e for e in AUTO_EFFORTS if e in chosen["efforts"]), "") if chosen["efforts"] else ""
        return chosen["slug"], eff, chosen["source"]

    base_query, inline_eff = split_model_and_variant(raw, c)
    if inline_eff and eff_explicit and inline_eff != eff_explicit:
        raise ValueError(f"模型内联挡位 #{inline_eff} 与显式 --effort {eff_explicit} 冲突")
    eff_req = eff_explicit or inline_eff

    mapped_raw = aliases.get(base_query.casefold(), base_query)
    mapped, mapped_inline_eff = split_model_and_variant(mapped_raw, c)
    if mapped_inline_eff and not eff_req:
        eff_req = mapped_inline_eff
    if c == "opencode" and mapped:
        prov_part, sep, mod_part = mapped.partition("/")
        if not sep or not prov_part.strip() or not mod_part.strip():
            raise ValueError(f"OpenCode 模型标识必须采用 <provider>/<model> 格式或已知简称: {query!r}")

    hit = by_key.get(mapped.casefold())
    if hit:
        if eff_req and hit["efforts"] and eff_req not in hit["efforts"]:
            raise ValueError(f"模型 {hit['slug']} 未声明支持挡位 {eff_req}")
        if eff_req:
            eff = eff_req
        elif c == "agy" and _AGY_EFFORT_SUFFIX_RE.search(hit["slug"]):
            eff = ""
        else:
            cfg_eff = str(hit.get("configured_effort") or "").strip().lower()
            if cfg_eff and cfg_eff in ALL_EFFORTS and (not hit["efforts"] or cfg_eff in hit["efforts"]):
                eff = cfg_eff
            else:
                eff = next((e for e in AUTO_EFFORTS if e in hit["efforts"]), "") if hit["efforts"] else ""
        return hit["slug"], eff, hit["source"]

    matrix = _profile_models_map(profile)
    mapped_bare = mapped.split("/", 1)[1] if (c == "opencode" and "/" in mapped) else mapped
    known_meta = next(
        (v for k, v in matrix.items() if str(k).strip().casefold() == mapped.casefold() and isinstance(v, dict)),
        None,
    ) or (
        next(
            (v for k, v in matrix.items() if str(k).strip().casefold() == mapped_bare.casefold() and isinstance(v, dict)),
            None,
        )
        if mapped_bare != mapped
        else None
    )
    if c == "claude":
        router_name = str(rules.get("router_card_name") or "PrimaryRouter")
        c_family = _detect_claude_provider_family(cc_snap or {}, router_card_name=router_name)
        if c_family and c_family != "router":
            mapped_l = mapped.casefold()
            is_known_cross_vendor = (
                known_meta is not None and not _claude_model_matches_family(mapped, known_meta, c_family)
            ) or (
                mapped_l.startswith(_CLAUDE_CROSS_VENDOR_PREFIXES)
                and not _claude_model_matches_family(mapped, known_meta, c_family)
            )
            if is_known_cross_vendor:
                raise ValueError(f"Claude Code 当前锁定 {c_family} 供应商端点，拒绝跨供应商模型 {mapped}")

    if c == "agy" and known_meta is not None and model_supports_client(known_meta, "agy"):
        known_efforts = [e for e in (known_meta.get("supported_efforts") or []) if e in ALL_EFFORTS]
        if eff_req and known_efforts and eff_req not in known_efforts:
            raise ValueError(f"模型 {mapped} 未声明支持挡位 {eff_req}")
        return mapped, eff_req, "explicit_passthrough"

    if c == "opencode":
        oc_known_efforts: list[str] = []
        if known_meta is not None and model_supports_client(known_meta, "opencode"):
            oc_known_efforts = [e for e in (known_meta.get("supported_efforts") or []) if e in ALL_EFFORTS]
        if not oc_known_efforts:
            for bm in rules.get("builtin_models") or []:
                if isinstance(bm, dict) and str(bm.get("slug") or "").strip().casefold() == mapped.casefold():
                    oc_known_efforts = [e for e in (bm.get("supported_efforts") or []) if e in ALL_EFFORTS]
                    break
        if not oc_known_efforts:
            for grp in oc_provider_models.values():
                for item in grp:
                    if item["slug"].casefold() == mapped.casefold():
                        oc_known_efforts = [e for e in item["efforts"] if e in ALL_EFFORTS]
                        break
                if oc_known_efforts:
                    break
        if eff_req and oc_known_efforts and eff_req not in oc_known_efforts:
            raise ValueError(f"模型 {mapped} 未声明支持挡位 {eff_req}")
        eff_final = eff_req or (next((e for e in AUTO_EFFORTS if e in oc_known_efforts), "") if oc_known_efforts else "")
        return mapped, eff_final, "explicit_passthrough"

    return mapped, eff_req, "explicit_passthrough"

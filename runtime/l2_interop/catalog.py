# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五端 CLI 发现、动态模型子集核对、纯只读 CC Switch 与 OpenCode 识别及凭据就绪预检。"""

from __future__ import annotations

import copy, datetime, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if not __package__ and (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file():
    if str(_SCRIPTS.parent.parent) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
    from runtime.l2_interop.catalog_probe import (
        ALL_EFFORTS, _CC_ACCT_TOKEN_RE, _CC_CJK_RUN_RE, _CC_EMAIL_RE, _CC_MANAGED_PREFIX_RE,
        _CC_MIDDOT_SUFFIX_RE, _CC_PHONE_RE, _CC_SAFE_CJK_PATTERN, _CC_SAFE_CJK_WORDS,
        _CC_SECRET_RE, _CC_UNIX_HOME_RE, _CC_WIN_HOME_RE, _CC_WSL_UNC_HOME_RE,
        _MAX_CCSWITCH_DB_BYTES, _MODEL_NAME_RE, _OPENCODE_PROVIDER_ENV_MAP,
        _OPENCODE_SAFE_CRED_TYPE_RE, _SQL_ENABLED_COL_RE, _canonical_opencode_provider_slug,
        _ccswitch_defaults, _claude_base_key, _credential_present, _extract_agy_ccswitch_card,
        _extract_claude_tuning, _extract_codex_toml_model, _nonempty_safe_file,
        _parse_windows_cmdkey_bytes, _probe_opencode_auth_json_files, _read_catalog_db,
        _read_ccswitch_tables, _read_opencode_credentials, _redact_url, canonical_target,
        is_opencode_provider_ready, parse_token_count, probe_dsh_profile_readonly,
        probe_opencode_auth_readonly, read_ccswitch_readonly, read_codex_config_readonly,
        read_opencode_config_readonly, redact_ccswitch_label, resolve_opencode_config_dir,
        resolve_opencode_data_dir, split_model_and_variant, validate_effort, validate_model_name,
    )
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    if _exc.__traceback__.tb_next is not None:
        raise
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    import core  # type: ignore[no-redef]
    from catalog_probe import (  # type: ignore[no-redef]
        ALL_EFFORTS, _CC_ACCT_TOKEN_RE, _CC_CJK_RUN_RE, _CC_EMAIL_RE, _CC_MANAGED_PREFIX_RE,
        _CC_MIDDOT_SUFFIX_RE, _CC_PHONE_RE, _CC_SAFE_CJK_PATTERN, _CC_SAFE_CJK_WORDS,
        _CC_SECRET_RE, _CC_UNIX_HOME_RE, _CC_WIN_HOME_RE, _CC_WSL_UNC_HOME_RE,
        _MAX_CCSWITCH_DB_BYTES, _MODEL_NAME_RE, _OPENCODE_PROVIDER_ENV_MAP,
        _OPENCODE_SAFE_CRED_TYPE_RE, _SQL_ENABLED_COL_RE, _canonical_opencode_provider_slug,
        _ccswitch_defaults, _claude_base_key, _credential_present, _extract_agy_ccswitch_card,
        _extract_claude_tuning, _extract_codex_toml_model, _nonempty_safe_file,
        _parse_windows_cmdkey_bytes, _probe_opencode_auth_json_files, _read_catalog_db,
        _read_ccswitch_tables, _read_opencode_credentials, _redact_url, canonical_target,
        is_opencode_provider_ready, parse_token_count, probe_dsh_profile_readonly,
        probe_opencode_auth_readonly, read_ccswitch_readonly, read_codex_config_readonly,
        read_opencode_config_readonly, redact_ccswitch_label, resolve_opencode_config_dir,
        resolve_opencode_data_dir, split_model_and_variant, validate_effort, validate_model_name,
    )

CLIENTS = ("agy", "codex", "claude", "dsh", "opencode")
AUTO_EFFORTS = ("max", "xhigh", "high", "medium", "low")
_AUTO_MODEL_TOKENS: frozenset[str] = frozenset({"latest", "best", "auto", "default", "最新", "最高"})
_WSL_MNT_PATH_RE = re.compile(r"^/mnt/[a-z]/", re.I)


def _infer_opencode_provider_and_slug(model_key: str, meta: dict[str, Any]) -> tuple[str, str, str]:
    """按模型族前缀规则将 fleet_profile.json 模型键映射为 `(provider, bare_model, provider/model)`。"""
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
    prov_priority = [str(p).strip().lower() for p in (rules.get("provider_priority") or ["openai", "google-ai-plan", "deepseek", "opencode"]) if str(p).strip()]
    default_model = str(rules.get("default_model") or "").strip().casefold()
    grouped: dict[str, list[dict[str, Any]]] = {}
    for raw_key, meta in matrix.items():
        if not isinstance(meta, dict) or not model_supports_client(meta, "opencode"):
            continue
        prov, bare, slug = _infer_opencode_provider_and_slug(raw_key, meta)
        if not prov or not bare or not slug:
            continue
        raw_se = meta.get("supported_efforts")
        effs = [str(e).strip().lower() for e in (raw_se if isinstance(raw_se, (list, tuple)) else []) if str(e).strip().lower() in ALL_EFFORTS]
        auto_ok = (meta.get("enabled") is not False) and (meta.get("auto_selectable") is not False)
        grouped.setdefault(prov, []).append({
            "slug": slug, "bare": bare, "provider": prov, "display": _format_opencode_display_name(bare, meta),
            "efforts": effs, "auto_selectable": auto_ok,
        })

    ordered_provs = [p for p in prov_priority if p in grouped] + [p for p in grouped if p not in prov_priority]
    provider_models: dict[str, list[dict[str, Any]]] = {}
    aliases: dict[str, str] = {}

    def _reg_alias(key: str, target: str) -> None:
        if key and "/" not in key and key.casefold() not in _AUTO_MODEL_TOKENS:
            aliases.setdefault(key, target)

    for prov in ordered_provs:
        entries = list(grouped[prov])
        if default_model:
            entries.sort(key=lambda item: (item["slug"].casefold() != default_model,))
        provider_models[prov] = entries

        for item in entries:
            slug = item["slug"]
            bare_l = item["bare"].casefold()
            is_auto = bool(item["auto_selectable"])
            _reg_alias(bare_l, slug)

            tail = bare_l.rsplit("-", 1)[-1]
            if tail and not tail.isdigit():
                if tail == "free" or (prov == "opencode" and not is_auto):
                    _reg_alias("free", slug)
                    head = bare_l.split("-", 1)[0]
                    if head and head != "free":
                        _reg_alias(f"{head}-free", slug)
                else:
                    _reg_alias(tail, slug)

            if is_auto:
                _reg_alias(prov, slug)
                prov_head = prov.split("-", 1)[0]
                if prov_head:
                    _reg_alias(prov_head, slug)
                fam_head = bare_l.split("-", 1)[0]
                if fam_head:
                    _reg_alias(fam_head, slug)

    return provider_models, aliases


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
            [exe, "--version"], stdin=subprocess.DEVNULL, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=5,
        )
        if proc.returncode != 0:
            return ""
        return _extract_version((proc.stdout or "") + "\n" + (proc.stderr or ""))
    except (OSError, subprocess.SubprocessError):
        return ""


def _is_wsl_mnt_path(path_text: str) -> bool:
    return bool(_WSL_MNT_PATH_RE.match(path_text.replace("\\", "/")))


def _is_gui_wrapper_path(path: Path, *, is_windows: bool | None = None) -> bool:
    """过滤 Windows 与 POSIX 桌面 GUI 启动器及 WSL 挂载的 Windows 侧包装器，防止无头探测误选桌面应用。"""
    low = path.name.lower()
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    if win:
        if re.search(r"(?:^|/)(?:antigravity(?: ide)?|ide)/bin/agy\.cmd$", str(path).replace("\\", "/"), re.I):
            return True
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


def _nt_dir_keys(raw_dir: str | Path) -> set[str]:
    s = str(raw_dir).strip().strip('"').strip()
    if not s:
        return set()
    keys = {os.path.normcase(os.path.abspath(s).rstrip("\\/"))}
    try:
        keys.add(os.path.normcase(str(Path(s).resolve()).rstrip("\\/")))
    except OSError:
        pass
    return keys


def _candidate_binaries(canon: str, *, search_path: str | None = None) -> list[str]:
    names_map = {
        "agy": ["agy"] if os.name == "nt" else ["agy", "antigravity"],
        "codex": ["codex"], "claude": ["claude"], "dsh": ["dsh"], "opencode": ["opencode-cli", "opencode"],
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
        if key in seen_raw or not path_obj.is_file() or (os.name != "nt" and not os.access(path_obj, os.X_OK)):
            return
        if _is_gui_wrapper_path(path_obj):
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
            preferred_first.extend([home / ".gemini/bin/agy.exe", local_app / "agy/bin/agy.exe"])
            extra.append(home / ".local/bin/agy.exe")
        elif canon == "codex":
            preferred_first.extend([local_app / "Programs/OpenAI/Codex/bin/codex.exe", home / ".local/share/codex-package/bin/codex.exe"])
            extra.extend([roaming / "npm/codex.cmd", home / ".local/bin/codex.exe", home / ".cargo/bin/codex.exe"])
        elif canon == "claude":
            preferred_first.append(home / ".local/bin/claude.exe")
            extra.append(roaming / "npm/claude.cmd")
        elif canon == "dsh":
            extra.extend([
                local_app / "Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd",
                local_app / "Programs/DeepSeek Harness/resources/bin/dsh.exe",
                local_app / "Programs/dsh-desk/resources/runtime/cli/bin/dsh.cmd",
                local_app / "Programs/dsh-desk/resources/bin/dsh.exe",
                roaming / "npm/dsh.cmd", home / ".local/bin/dsh.exe",
            ])
        elif canon == "opencode":
            preferred_first.extend([local_app / "Programs/ai.opencode.desktop/opencode-cli.exe", home / ".opencode/bin/opencode.exe", local_app / "opencode/bin/opencode.exe"])
            extra.extend([roaming / "npm/opencode.cmd", home / "scoop/shims/opencode.exe"])
    else:
        if canon == "agy":
            preferred_first.extend([home / ".gemini/bin/agy", home / ".local/bin/agy"])
            extra.append(Path("/usr/local/bin/agy"))
        elif canon == "codex":
            preferred_first.extend([home / ".local/share/codex-package/bin/codex", home / ".local/bin/codex"])
            extra.extend([home / ".npm-global/bin/codex", home / ".cargo/bin/codex", Path("/usr/local/bin/codex")])
        elif canon == "claude":
            preferred_first.extend([home / ".local/bin/claude", home / ".npm-global/bin/claude"])
            extra.extend([Path("/usr/local/bin/claude"), Path("/usr/bin/claude")])
        elif canon == "dsh":
            preferred_first.extend([home / ".local/bin/dsh", home / ".npm-global/bin/dsh"])
            extra.extend([Path("/opt/DeepSeek Harness/resources/runtime/cli/bin/dsh"), Path("/opt/dsh-desk/resources/runtime/cli/bin/dsh"), Path("/usr/local/bin/dsh"), Path("/usr/bin/dsh")])
        elif canon == "opencode":
            preferred_first.extend([home / ".opencode/bin/opencode", home / ".local/bin/opencode", home / ".bun/bin/opencode", home / ".npm-global/bin/opencode"])
            extra.extend([Path("/usr/local/bin/opencode"), Path("/usr/bin/opencode")])

    cwd_keys = _nt_dir_keys(Path.cwd()) if os.name == "nt" else set()
    if search_path is not None:
        eff_path = search_path
    else:
        raw_env_path = os.environ.get("PATH", "")
        if os.name == "nt":
            safe_dirs: list[str] = []
            for entry in raw_env_path.split(os.pathsep):
                cleaned = entry.strip().strip('"').strip()
                if not cleaned or cleaned.replace("\\", "/").rstrip("/") == ".":
                    continue
                if _nt_dir_keys(cleaned) & cwd_keys:
                    continue
                safe_dirs.append(cleaned)
            eff_path = os.pathsep.join(safe_dirs)
        else:
            eff_path = raw_env_path
    eff_dirs = [d for d in (eff_path.split(os.pathsep) if eff_path else []) if d.strip()]
    allow_cwd = os.name != "nt" or any((_nt_dir_keys(d) & cwd_keys) for d in eff_dirs)

    def _is_unwanted_cwd_hit(cand_str: str) -> bool:
        if os.name != "nt" or allow_cwd:
            return False
        return bool(_nt_dir_keys(Path(cand_str).parent) & cwd_keys)

    for cand in preferred_first:
        add(cand)
    for name in names_map[canon]:
        hit = shutil.which(name, path=eff_path)
        if hit and (_is_gui_wrapper_path(Path(hit)) or _is_unwanted_cwd_hit(hit)):
            for directory in eff_path.split(os.pathsep):
                if directory:
                    candidate = shutil.which(name, path=directory)
                    if candidate and _is_unwanted_cwd_hit(candidate):
                        candidate = shutil.which(os.path.join(directory, name), path=directory)
                    if candidate and not _is_gui_wrapper_path(Path(candidate)) and not _is_unwanted_cwd_hit(candidate):
                        add(candidate)
                        break
        elif hit:
            add(hit)
    for cand in extra:
        add(cand)
    return found


def resolve_client_binary(canon: str, *, search_path: str | None = None) -> dict[str, Any]:
    """定位目标客户端可执行文件并按语义版本择优（同版本保持候选顺序优先）。"""
    c = canonical_target(canon)
    candidates = _candidate_binaries(c) if search_path is None else _candidate_binaries(c, search_path=search_path)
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
    return {"client": c, "installed": True, "path": candidates[best_idx], "version": best_ver, "candidates": candidates, "installations": installations}


_LIVE_CLI_MODELS_CACHE: dict[tuple[str, str, int, int], tuple[bool, list[dict[str, Any]]]] = {}


def probe_live_cli_models(
    canon: str, binary_path: str | None = None, *, timeout: float = 8.0,
) -> tuple[bool, list[dict[str, Any]]]:
    """调用客户端原生 models 子命令枚举现役模型列表（超时有界保护，不支持或失败返回 (False, [])）。"""
    if str(os.environ.get("CAE_SKIP_LIVE_CLI_MODELS") or "").strip().lower() in ("1", "true", "yes", "on"):
        return False, []
    c = canonical_target(canon)
    if c not in ("agy", "codex", "opencode"):
        return False, []
    exe = binary_path
    if not exe:
        binfo = resolve_client_binary(c)
        if not binfo["installed"] or not binfo["path"]:
            return False, []
        exe = str(binfo["path"])
    elif not core.win_fs_path(Path(exe)).is_file() and not shutil.which(exe) and (
        "/" in exe or "\\" in exe or getattr(subprocess.run, "__module__", "") == "subprocess"
    ):
        return False, []
    cache_key: tuple[str, str, int, int] | None = None
    if getattr(subprocess.run, "__module__", "") == "subprocess":
        try:
            exe_fs = core.win_fs_path(Path(exe))
            if exe_fs.is_file():
                st_exe = exe_fs.stat()
                cache_key = (c, os.path.normcase(str(exe_fs.resolve())), int(st_exe.st_mtime_ns), int(st_exe.st_size))
                cached_hit = _LIVE_CLI_MODELS_CACHE.get(cache_key)
                if cached_hit is not None:
                    return cached_hit[0], copy.deepcopy(cached_hit[1])
        except OSError:
            cache_key = None
    try:
        with tempfile.TemporaryDirectory(prefix="cae-probe-", ignore_cleanup_errors=True) as probe_cwd:
            proc = subprocess.run(
                [exe, "debug", "models"] if c == "codex" else [exe, "models"],
                cwd=probe_cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=max(0.2, float(timeout)), check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
            )
    except (OSError, subprocess.SubprocessError):
        return False, []
    if proc.returncode != 0:
        return False, []

    output = (proc.stdout or "").lstrip("\ufeff")
    if c == "codex":
        try:
            payload = json.loads(output)
        except (ValueError, RecursionError):
            return False, []
        rows = payload.get("models") if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            return False, []
    else:
        rows = output.splitlines()

    items: dict[str, dict[str, Any]] = {}
    for row in rows:
        extra: dict[str, Any] = {}
        if c == "codex":
            if not isinstance(row, dict) or row.get("visibility") == "hide":
                continue
            slug, display = row.get("slug"), row.get("display_name")
            if not isinstance(slug, str):
                continue
            slug = slug.strip()
            raw_lvls = row.get("supported_reasoning_levels") or row.get("supported_efforts")
            if isinstance(raw_lvls, list):
                lvls = [s for lv in raw_lvls if (s := str(lv.get("effort") if isinstance(lv, dict) else lv).strip().lower())]
                if lvls:
                    extra["levels"] = lvls
            for wk in ("context_window", "max_context_window"):
                if type(wv := row.get(wk)) is int and wv > 0:
                    extra[wk] = wv
            if type(pct := row.get("effective_context_window_percent")) is int and 0 < pct <= 100:
                extra["effective_context_window_percent"] = pct
        else:
            parts = row.split(None, 1)
            if not parts:
                continue
            slug = parts[0]
            display = parts[1] if c == "agy" and len(parts) > 1 else slug
            if c == "opencode" and "/" not in slug:
                continue
        if _MODEL_NAME_RE.fullmatch(slug):
            name = display.strip() if isinstance(display, str) else ""
            items.setdefault(slug.casefold(), {"slug": slug, "display": name or slug, **extra})
    res_list = list(items.values())
    if cache_key is not None:
        if len(_LIVE_CLI_MODELS_CACHE) >= 32:
            _LIVE_CLI_MODELS_CACHE.clear()
        _LIVE_CLI_MODELS_CACHE[cache_key] = (bool(res_list), copy.deepcopy(res_list))
    return bool(res_list), res_list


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


def _probe_windows_cmdkey_targets() -> tuple[bool, bool]:
    """在 Windows 上以原始字节只读扫描 `cmdkey /list` 目标名，避免代码页解码错误且绝不读取凭据内容。"""
    if os.name != "nt":
        return False, False
    try:
        cmdkey_exe = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / "cmdkey.exe"
        if not cmdkey_exe.is_file():
            return False, False
        proc = subprocess.run(
            [str(cmdkey_exe), "/list"],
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
    """纯只读识别 Antigravity 账号 OAuth 基线与临时 API 覆盖双态（绝不输出或持久化任何密钥原文）。"""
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
        gem / "oauth_creds.json",
        gem / "jetski-standalone-oauth-token",
        xdg_cfg / "antigravity" / "credential-user-scope",
    )
    file_oauth = _nonempty_safe_file(gem / "antigravity-unified-session", min_bytes=0) or any(
        _nonempty_safe_file(p) for p in oauth_files
    )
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
        except (OSError, ValueError, RecursionError):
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
        "ready": ready, "hint": hint, "auth_mode": auth_mode, "account_oauth_present": account_oauth_present,
        "api_override_active": api_override_active, "api_override_sources": api_override_sources,
        "cli_settings_model": cli_settings_model, "cli_settings_provider": cli_settings_provider,
    }


def probe_auth_readiness(canon: str, *, cc_snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    """只读检查各端本地凭据或登录态文件是否存在（绝不输出任何密钥内容）。"""
    c = canonical_target(canon)
    home = Path.home()
    if c == "codex":
        codex_home = Path(os.environ.get("CODEX_HOME") or (home / ".codex"))
        has_auth_json = _nonempty_safe_file(codex_home / "auth.json", min_bytes=1)
        has_codex_key = bool(str(os.environ.get("CODEX_API_KEY") or "").strip())
        has_openai_key = bool(str(os.environ.get("OPENAI_API_KEY") or "").strip())
        ready = bool(has_codex_key or has_auth_json)
        hint = "auth.json 或 CODEX_API_KEY" if ready else (
            "检测到 OPENAI_API_KEY 但缺少 auth.json 或 CODEX_API_KEY（无头 codex exec 需后者）"
            if has_openai_key else "未见 ~/.codex/auth.json 或 CODEX_API_KEY"
        )
        return {"ready": ready, "hint": hint}
    if c == "claude":
        cc = cc_snapshot if cc_snapshot is not None else read_ccswitch_readonly()
        claude_home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude"))
        ready = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or cc.get("active_model") or _nonempty_safe_file(claude_home / "settings.json", min_bytes=1))
        safe_card = redact_ccswitch_label(str(cc.get("active_card") or ""))
        return {"ready": ready, "hint": f"CC Switch: {safe_card}" if safe_card else ("settings.json 或环境变量" if ready else "未见 Claude 认证配置")}
    if c == "dsh":
        dsh_home = Path(os.environ.get("DSH_HOME") or (home / ".dsh"))
        has_cred = _nonempty_safe_file(dsh_home / ".credentials.yaml", min_bytes=1)
        prof = probe_dsh_profile_readonly(dsh_home)
        has_env, has_account = bool(os.environ.get("DEEPSEEK_API_KEY")), prof["provider"] == "deepseek-account"
        configured = bool(has_env or has_cred or has_account)
        if has_account:
            auth_source, hint = prof["source"] or "desktop_profile", ("桌面账号配置 (deepseek-account，优先于环境变量)" if has_env else "桌面账号配置 (deepseek-account)")
        elif has_env:
            auth_source, hint = "env_api_key", "环境变量 DEEPSEEK_API_KEY"
        elif has_cred:
            auth_source, hint = "credentials_file", ".credentials.yaml"
        else:
            auth_source, hint = "none", "未见桌面账号配置、DEEPSEEK_API_KEY 或 .credentials.yaml"
        return {
            "ready": configured, "auth_configured": configured, "auth_verified": False, "auth_source": auth_source,
            "hint": hint, "provider": prof["provider"], "auth_mode": resolve_dsh_auth_mode("auto", dsh_home),
        }
    if c == "opencode":
        return probe_opencode_auth_readonly()
    return probe_agy_auth_dual_state_readonly(cc_snapshot=cc_snapshot)


def default_profile_path() -> Path:
    here = Path(__file__).resolve()
    candidates = [
        here.parent.parent / "fleet_profile.json",
        here.parent.parent.parent / "template" / "skills" / "cae-interop" / "fleet_profile.json",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return candidates[0]


def model_supports_client(meta: Any, canon: str) -> bool:
    """判断模型配置条目是否适用于指定规范客户端（兼容 Schema v2 clients 与旧版 agent 及 compatible_agents）。"""
    if not isinstance(meta, dict):
        return False
    if meta.get("agent") == canon:
        return True
    for list_key in ("clients", "compatible_agents"):
        compat = meta.get(list_key)
        if isinstance(compat, list) and canon in compat:
            return True
    return False


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _profile_models_map(profile: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """统一读取 Schema v2 model_families 与旧版 subscription_matrix.models。"""
    out: dict[str, dict[str, Any]] = {}
    v1_models = _mapping(profile.get("subscription_matrix")).get("models")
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
    legacy = _mapping(profile.get("client_catalog_rules")).get(canon)
    clients = _mapping(profile.get("selection_policy")).get("clients")
    return core.deep_merge_dict(_mapping(legacy), _mapping(_mapping(clients).get(canon)))


_AGY_EFFORT_SUFFIX_RE = re.compile(r"-(?:none|off|low|medium|high|xhigh|max)$", re.I)
_CLAUDE_CROSS_VENDOR_PREFIXES: tuple[str, ...] = ("k3", "kimi", "deepseek", "claude-", "gpt-", "gemini-")
_WIN_SRC_RANK: dict[str, int] = {"live_cli": 3, "local_catalog": 2, "client_config": 1, "provider_card": 1}


def _codex_models_cache(codex_home: Path | None) -> tuple[str, dict[str, dict[str, Any]]]:
    home = codex_home or Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    path = home / "models_cache.json"
    if not core.is_safe_local_path(path) or not core.win_fs_path(path).is_file():
        return "", {}
    try:
        data = json.loads(core.read_bounded_bytes(path, 4 * 1024 * 1024).decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return "", {}
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return "", {}
    return str(data.get("client_version") or ""), {
        item["slug"].strip().casefold(): item
        for item in data["models"]
        if isinstance(item, dict) and isinstance(item.get("slug"), str) and item["slug"].strip()
    }


def _codex_net_window(
    meta: dict[str, Any], default_win: int, codex_cfg: dict[str, Any], cached: dict[str, Any],
) -> int:
    base_win = next(
        (v for v in (cached.get("context_window"), meta.get("effective_net_window_tokens"), meta.get("catalog_default_context_window"), meta.get("context_window"), default_win) if type(v) is int and v > 0),
        default_win,
    )
    max_win = next(
        (v for v in (cached.get("max_context_window"), meta.get("expanded_net_window_tokens"), meta.get("max_context_window"), cached.get("context_window"), meta.get("context_window"), base_win) if type(v) is int and v > 0),
        base_win,
    )
    base_win = min(base_win, max_win)
    cfg_win = codex_cfg.get("context_window")
    raw_win = min(cfg_win, max_win) if type(cfg_win) is int and cfg_win > 0 else base_win
    for source in (cached, meta):
        pct = source.get("effective_context_window_percent")
        if type(pct) is int and 1 <= pct <= 100:
            return raw_win * pct // 100
    return raw_win * 95 // 100


def _default_net_window(prof: dict[str, Any], c: str) -> int:
    clients_meta = prof.get("clients") if isinstance(prof.get("clients"), dict) else {}
    c_meta = clients_meta.get(c) if isinstance(clients_meta.get(c), dict) else {}
    win = c_meta.get("default_net_window_tokens")
    if type(win) is int and win > 0:
        return win
    return {"agy": 512_000, "codex": 272_000, "claude": 200_000, "dsh": 1_048_576, "opencode": 272_000}[c]


def _oc_has_sep_input(meta: Any, low_slug: str) -> bool:
    if not isinstance(meta, dict) or low_slug.endswith("-free") or low_slug.startswith("opencode/"):
        return False
    oc_in = next((meta.get(k) for k in ("opencode_net_window_tokens", "input_window") if type(meta.get(k)) is int and meta[k] > 0), None)
    oc_mx = next((meta.get(k) for k in ("context_window", "expanded_net_window_tokens", "max_context_window") if type(meta.get(k)) is int and meta[k] > 0), None)
    return oc_in is not None and ((type(meta.get("input_window")) is int and meta["input_window"] > 0) or (oc_mx is not None and oc_mx > oc_in))


def _claude_configured_context_cap(
    cc_snapshot: dict[str, Any] | None = None, *, ignore_user_config: bool = False,
) -> int | None:
    """读取显式配置的 CLAUDE_CODE_MAX_CONTEXT_TOKENS 正整数上限（环境变量、settings.json 或激活卡片）。"""
    if ignore_user_config:
        return None
    env_cap = parse_token_count(os.environ.get("CLAUDE_CODE_MAX_CONTEXT_TOKENS"))
    if env_cap is not None:
        return env_cap
    if isinstance(cc_snapshot, dict):
        card_t = cc_snapshot.get("active_card_tuning") if isinstance(cc_snapshot.get("active_card_tuning"), dict) else {}
        set_t = cc_snapshot.get("claude_settings_tuning") if isinstance(cc_snapshot.get("claude_settings_tuning"), dict) else {}
        takeover = "claude" in (cc_snapshot.get("proxy_takeover") or [])
        set_b = str(set_t.get("base_url") or "").strip().casefold().rstrip("/")
        card_b = str(card_t.get("base_url") or "").strip().casefold().rstrip("/")
        same_m = (
            not (set_t.get("model") and card_t.get("model"))
            or _claude_base_key(set_t.get("model")) == _claude_base_key(card_t.get("model"))
        ) and (not (set_b and card_b) or set_b == card_b)
        card_ctx = parse_token_count(card_t.get("max_context_tokens"))
        set_ctx = parse_token_count(set_t.get("max_context_tokens"))
        if takeover:
            return card_ctx if card_ctx else (set_ctx if same_m else None)
        return set_ctx if set_ctx else (card_ctx if same_m else None)
    c_home = Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else (Path.home() / ".claude")
    settings_file = c_home / "settings.json"
    if core.is_safe_local_path(settings_file) and core.win_fs_path(settings_file).is_file():
        try:
            sdata = json.loads(core.read_bounded_bytes(settings_file, 1024 * 1024).decode("utf-8-sig"))
            if isinstance(sdata, dict):
                return parse_token_count(_extract_claude_tuning(sdata).get("max_context_tokens"))
        except (OSError, ValueError, RecursionError):
            pass
    return None


def resolve_effective_net_window(
    client: str, model: str = "", *, profile: dict[str, Any] | None = None,
    profile_path: Path | None = None, codex_home: Path | None = None, ignore_user_config: bool = False,
    probe_live_cli: bool = False, binary_path: str = "", probe_timeout: float = 2.0,
    opencode_auth: dict[str, Any] | None = None, cc_snapshot: dict[str, Any] | None = None,
) -> int:
    """解析目标客户端与模型在当前环境下的有效净上下文窗口 Token 数（供窗口比例与原始字节数分片预算计算）。"""
    c = canonical_target(client)
    prof = profile
    if prof is None:
        ppath = profile_path or default_profile_path()
        prof = core.load_profile_with_local(ppath) if core.win_fs_path(ppath).is_file() else {}
    default_win = _default_net_window(prof, c)

    raw_base = (model or "").split("#", 1)[0].strip()
    low_base = raw_base.casefold()
    models_map = _profile_models_map(prof)

    def _supports(m: Any) -> bool:
        return isinstance(m, dict) and (
            model_supports_client(m, c)
            or not any(k in m for k in ("agent", "clients", "compatible_agents"))
        )

    by_lower = {k.casefold(): v for k, v in models_map.items() if _supports(v)}
    fam_key = low_base
    if c == "opencode" and "/" in fam_key and fam_key not in by_lower:
        fam_key = fam_key.split("/", 1)[1]
    elif c == "agy" and fam_key not in by_lower:
        fam_key = _AGY_EFFORT_SUFFIX_RE.sub("", fam_key)
    meta = (by_lower.get(low_base) or by_lower.get(fam_key) or {}) if low_base else {}

    model_win = next((v for v in (meta.get("effective_net_window_tokens"), meta.get("context_window"))
                      if type(v) is int and v > 0), None)
    if c == "claude":
        c_raw = (prof.get("clients") if isinstance(prof, dict) and isinstance(prof.get("clients"), dict) else {}).get("claude")
        c_cfg = c_raw if isinstance(c_raw, dict) else {}
        ctx_cap = _claude_configured_context_cap(cc_snapshot, ignore_user_config=ignore_user_config)
        if low_base.endswith("[1m]"):
            tagged = c_cfg.get("tagged_1m_net_window_tokens")
            base_1m = model_win if model_win is not None else (int(tagged) if (type(tagged) is int and tagged > 0) else 1_048_576)
            return min(base_1m, ctx_cap) if (type(ctx_cap) is int and ctx_cap > 0) else base_1m
        base_untagged = 200_000
        for cand in (
            meta.get("claude_untagged_net_window_tokens"),
            c_cfg.get("untagged_net_window_tokens"),
            c_cfg.get("default_net_window_tokens"),
        ):
            if type(cand) is int and cand > 0:
                base_untagged = cand
                break
        return min(base_untagged, ctx_cap) if (type(ctx_cap) is int and ctx_cap > 0) else base_untagged

    if c == "codex":
        codex_cfg = {} if ignore_user_config else read_codex_config_readonly(codex_home)
        _, cached_models = _codex_models_cache(codex_home)
        entry = dict(cached_models.get(low_base, {}))
        if probe_live_cli and low_base:
            ok_live, live_items = probe_live_cli_models("codex", binary_path or None, timeout=probe_timeout)
            if ok_live:
                hit_live = next((it for it in live_items if str(it.get("slug") or "").strip().casefold() == low_base), None)
                if hit_live:
                    for wk in ("context_window", "max_context_window", "effective_context_window_percent"):
                        if hit_live.get(wk) is not None:
                            entry[wk] = hit_live[wk]
        return _codex_net_window(meta, default_win, codex_cfg, entry)

    if c == "opencode":
        is_free = low_base.endswith("-free") or low_base.startswith("opencode/")
        meta_ctx = meta.get("context_window") if (type(meta.get("context_window")) is int and meta["context_window"] > 0) else None
        oc_win = None if is_free else next(
            (v for v in (meta.get("opencode_net_window_tokens"), meta.get("input_window"), meta.get("effective_net_window_tokens"), meta.get("catalog_default_context_window"), meta.get("context_window")) if type(v) is int and v > 0),
            None,
        )
        raw_prof_win = (model_win or 200_000) if is_free else (int(oc_win) if oc_win is not None else default_win)
        prof_win = min(raw_prof_win, meta_ctx) if meta_ctx is not None else raw_prof_win
        if not ignore_user_config and low_base:
            oc_a = opencode_auth if isinstance(opencode_auth, dict) else probe_opencode_auth_readonly()
            cand_wins: list[int] = []
            sep_in = _oc_has_sep_input(meta, low_base)
            grouped_lims: dict[str, tuple[list[int], list[int]]] = {}

            def _collect_lim_win(canon_key: str, raw_mmeta: Any) -> None:
                lim = _mapping(_mapping(raw_mmeta).get("limit"))
                in_w = lim.get("input") if type(lim.get("input")) is int and lim["input"] > 0 else None
                ctx_w = lim.get("context") if type(lim.get("context")) is int and lim["context"] > 0 else None
                if in_w is None and ctx_w is None:
                    return
                in_ws, ctx_ws = grouped_lims.setdefault(canon_key, ([], []))
                if in_w is not None:
                    in_ws.append(in_w)
                if ctx_w is not None:
                    ctx_ws.append(ctx_w)

            if "/" in low_base:
                req_p, _, req_rest = low_base.partition("/")
                if req_p and req_rest:
                    for pid, pmeta in _mapping(oc_a.get("config_providers")).items():
                        pid_s = str(pid).strip()
                        if pid_s.casefold() != req_p:
                            continue
                        for mid, mmeta in _mapping(_mapping(pmeta).get("models")).items():
                            mid_s = str(mid).strip()
                            if mid_s and _canonical_opencode_provider_slug(pid_s, mid_s).casefold() == low_base:
                                _collect_lim_win(low_base, mmeta)
            else:
                for pid, pmeta in _mapping(oc_a.get("config_providers")).items():
                    pid_s = str(pid).strip()
                    if not is_opencode_provider_ready(pid_s, oc_a):
                        continue
                    for mid, mmeta in _mapping(_mapping(pmeta).get("models")).items():
                        mid_s = str(mid).strip()
                        if not mid_s:
                            continue
                        canon_s = _canonical_opencode_provider_slug(pid_s, mid_s).casefold()
                        if mid_s.casefold() == low_base or canon_s == f"{pid_s.casefold()}/{low_base}":
                            _collect_lim_win(canon_s or f"{pid_s.casefold()}/{low_base}", mmeta)
            for in_ws, ctx_ws in grouped_lims.values():
                grp_in = min(in_ws) if in_ws else None
                grp_ctx = min(ctx_ws) if ctx_ws else None
                cap_ctx = grp_ctx if grp_ctx is not None else meta_ctx
                if grp_in is not None:
                    cand_wins.append(min(grp_in, cap_ctx) if cap_ctx is not None else grp_in)
                elif grp_ctx is not None:
                    cand_wins.append(min(prof_win, grp_ctx) if sep_in else grp_ctx)
            if cand_wins:
                return min(cand_wins)
        return prof_win

    if c == "agy" and ("claude-" in low_base or "opus" in low_base or "sonnet" in low_base):
        default_win = 200_000

    return model_win or default_win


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
    """构建单客户端完整模型目录与动态子集核对结果（零静默抹除 CLI 现役模型）。"""
    home = Path.home()
    models: dict[str, dict[str, Any]] = {}
    cache_client_ver = ""

    if canon == "codex":
        # 每次构建目录只读一次模型缓存和用户配置，保持所有模型的窗口计算基准一致。
        cache_client_ver, cached_models = _codex_models_cache(None)
        codex_cfg = read_codex_config_readonly()
        codex_default = _default_net_window(profile, canon)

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

    builtins = rules.get("builtin_models")
    if not isinstance(builtins, list):
        builtins = []
    disabled = {
        str(bm.get("slug") or "").strip().casefold()
        for bm in builtins
        if isinstance(bm, dict) and (bm.get("enabled") is False or bm.get("auto_selectable") is False)
    }

    def _classify_auto_selectability(slug_text: str, meta: dict[str, Any] | None) -> tuple[bool, str]:
        try:
            validate_model_name(slug_text)
        except ValueError:
            return False, "invalid_model_name"
        if slug_text.strip().casefold() in disabled:
            return False, "disabled_in_profile"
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
        slug: str, source: str, *, display: str = "", levels: list[str] | None = None,
        active: bool = False, configured_effort: str = "", context_window: int | None = None,
        max_context_window: int | None = None, effective_context_window_percent: int | None = None, window_source: str = "",
    ) -> None:
        if not (s := (slug or "").strip()):
            return
        key = s.casefold()
        fam_key = _AGY_EFFORT_SUFFIX_RE.sub("", key) if canon == "agy" else (key.split("/", 1)[1] if (canon == "opencode" and "/" in key) else key)
        m_meta = matrix_by_key.get(key) or matrix_by_key.get(fam_key)
        auto_ok, filter_reason = _classify_auto_selectability(slug, m_meta)
        has_cw = type(context_window) is int and context_window > 0
        has_mcw = type(max_context_window) is int and max_context_window > 0
        has_pct = type(effective_context_window_percent) is int and 0 < effective_context_window_percent <= 100
        net_win = (
            _codex_net_window(m_meta or {}, codex_default, codex_cfg, cached_models.get(key, {}))
            if canon == "codex"
            else resolve_effective_net_window(
                canon,
                s,
                profile=profile,
                opencode_auth=oc_auth if canon == "opencode" else None,
                cc_snapshot=claude_cc if canon == "claude" else None,
            )
        )
        row = models.setdefault(key, {
            "slug": s, "display": display or s, "source": source, "efforts": [],
            "active": False, "auto_selectable": auto_ok, "effective_net_window_tokens": net_win,
        })
        if canon != "codex":
            row["effective_net_window_tokens"] = net_win
        keep_live = row["source"] == "live_cli" and source == "local_catalog"
        if source == "live_cli" or row["source"] == "profile" or (source == "local_catalog" and not keep_live):
            row["slug"], row["source"] = s, source
            if display:
                row["display"] = display
        row["auto_selectable"] = auto_ok
        if filter_reason:
            row["filter_reason"] = filter_reason
        else:
            row.pop("filter_reason", None)
        if levels:
            filtered = list(dict.fromkeys(validate_effort(lv, canon) for lv in levels if lv in ALL_EFFORTS))
            if filtered and not (keep_live and row["efforts"]):
                row["efforts"] = filtered
        elif not row["efforts"]:
            m_inline_eff = re.search(r"-(none|off|low|medium|high|xhigh|max)$", key) if canon == "agy" else None
            if m_inline_eff:
                row["efforts"] = [validate_effort(m_inline_eff.group(1), canon)]
            elif isinstance(m_meta, dict) and isinstance(m_meta.get("supported_efforts"), (list, tuple)):
                row["efforts"] = list(dict.fromkeys(
                    validate_effort(str(lv).strip().lower(), canon)
                    for lv in m_meta["supported_efforts"]
                    if str(lv).strip().lower() in ALL_EFFORTS
                ))
        if active:
            row["active"] = True
        if configured_effort:
            row["configured_effort"] = configured_effort
        w_src = window_source or source
        if keep_live:
            if has_cw and row.get("context_window") is None:
                row["context_window"] = context_window
            if has_mcw and row.get("max_context_window") is None:
                row["max_context_window"] = max_context_window
            if (has_cw or has_mcw) and not row.get("window_source"):
                row["window_source"] = w_src
        elif (has_cw or has_mcw) and _WIN_SRC_RANK.get(w_src, 0) >= _WIN_SRC_RANK.get(str(row.get("window_source") or ""), 0):
            if row.get("window_source") and row.get("window_source") != w_src:
                row.pop("context_window", None)
                row.pop("max_context_window", None)
            if has_cw:
                row["context_window"] = context_window
            if has_mcw:
                row["max_context_window"] = max_context_window
            row["window_source"] = w_src
        if has_pct and not (keep_live and row.get("effective_context_window_percent") is not None):
            row["effective_context_window_percent"] = effective_context_window_percent
        if canon == "codex" and (has_cw or has_mcw or has_pct):
            row["effective_net_window_tokens"] = _codex_net_window(
                m_meta or {}, codex_default, codex_cfg,
                {**cached_models.get(key, {}), **{k: row[k] for k in ("context_window", "max_context_window", "effective_context_window_percent") if k in row}},
            )

    for raw_slug, meta in matrix.items():
        if not model_supports_client(meta, canon) or meta.get("enabled") is False or meta.get("auto_selectable") is False:
            continue
        slug_str = str(raw_slug).strip()
        if (canon == "opencode" and ("/" not in slug_str or not _oc_slug_ready(slug_str))) or (canon == "claude" and not _claude_model_matches_family(slug_str, meta, claude_family)):
            continue
        m_se = meta.get("supported_efforts")
        register(
            slug_str, "profile", display=str(meta.get("display_name") or ""),
            levels=[str(x).strip().lower() for x in m_se] if isinstance(m_se, (list, tuple)) else [],
        )

    for bm in builtins:
        if isinstance(bm, dict) and bm.get("slug"):
            bslug = str(bm["slug"]).strip()
            bmeta = matrix_by_key.get(bslug.casefold())
            if isinstance(bmeta, dict) and (bmeta.get("enabled") is False or bmeta.get("auto_selectable") is False):
                continue
            if canon == "claude" and not _claude_model_matches_family(bslug, bm, claude_family):
                continue
            if canon == "opencode" and not _oc_slug_ready(bslug):
                continue
            bm_se = bm.get("supported_efforts")
            register(
                bslug, "profile", display=str(bm.get("display_name") or ""),
                levels=[str(x).strip().lower() for x in bm_se] if isinstance(bm_se, (list, tuple)) else [],
            )

    live_probed_ok = False
    live_cli_slugs: list[str] = []
    if probe_live_cli and canon in ("agy", "codex", "opencode"):
        binfo = binary_info if isinstance(binary_info, dict) else resolve_client_binary(canon)
        if binfo.get("installed") and binfo.get("path"):
            ok_live, live_items = probe_live_cli_models(canon, str(binfo["path"]))
            if ok_live:
                live_probed_ok = True
                for item in live_items:
                    live_cli_slugs.append(item["slug"])
                    register(
                        item["slug"], "live_cli", display=item["display"], levels=item.get("levels"),
                        context_window=item.get("context_window"), max_context_window=item.get("max_context_window"),
                        effective_context_window_percent=item.get("effective_context_window_percent"),
                    )

    if canon == "codex":
        for item in cached_models.values():
            if item.get("visibility", "list") == "hide":
                continue
            levels = item.get("supported_reasoning_levels") or item.get("supported_efforts")
            effs = [
                str(lv.get("effort") if isinstance(lv, dict) else lv).lower()
                for lv in (levels if isinstance(levels, list) else [])
            ]
            register(
                item["slug"], "local_catalog", display=str(item.get("display_name") or ""), levels=effs,
                context_window=item.get("context_window"), max_context_window=item.get("max_context_window"),
                effective_context_window_percent=item.get("effective_context_window_percent"),
            )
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
                            raw_effs = item.get("supported_efforts")
                            if not isinstance(raw_effs, (list, tuple)):
                                raw_effs = item.get("supported_reasoning_levels")
                            effs = [
                                str(lv.get("effort") if isinstance(lv, dict) else lv).strip().lower()
                                for lv in (raw_effs if isinstance(raw_effs, (list, tuple)) else [])
                                if lv is not None and not isinstance(lv, bool)
                            ]
                            # 零静默抹除：完整保留原始目录型号，仅以 auto_selectable 与 filtered_out 区分自动选型策略
                            register(
                                raw_slug,
                                "local_catalog",
                                display=str(item.get("display_name") or ""),
                                levels=effs or None,
                                context_window=item.get("context_window"),
                                max_context_window=item.get("max_context_window"),
                            )
                        break
                except (OSError, ValueError, RecursionError):
                    pass

    elif canon == "claude":
        cc = {**_ccswitch_defaults(), "settings_model": "", **(claude_cc or {})}
        primary_eff = ""
        card_t = cc.get("active_card_tuning") if isinstance(cc.get("active_card_tuning"), dict) else {}
        set_t = cc.get("claude_settings_tuning") if isinstance(cc.get("claude_settings_tuning"), dict) else {}
        takeover = "claude" in (cc.get("proxy_takeover") or [])
        set_b = str(set_t.get("base_url") or "").strip().casefold().rstrip("/")
        card_b = str(card_t.get("base_url") or "").strip().casefold().rstrip("/")
        same_m = (not (set_t.get("model") and card_t.get("model")) or _claude_base_key(set_t.get("model")) == _claude_base_key(card_t.get("model"))) and (
            not (set_b and card_b) or set_b == card_b
        )
        card_ctx, set_ctx = parse_token_count(card_t.get("max_context_tokens")), parse_token_count(set_t.get("max_context_tokens"))
        if takeover:
            parsed_ctx, win_src = (card_ctx, "provider_card") if card_ctx else ((set_ctx, "client_config") if (same_m and set_ctx) else (None, ""))
        else:
            parsed_ctx, win_src = (set_ctx, "client_config") if set_ctx else ((card_ctx, "provider_card") if (same_m and card_ctx) else (None, ""))

        def _reg_claude_model(
            raw_m: Any, src: str, *, active: bool = False, allow_cfg_eff: bool = False, ctx_win: int | None = None, w_src: str = "",
        ) -> str:
            txt = str(raw_m or "").strip()
            if not txt:
                return ""
            try:
                c_base, c_eff = split_model_and_variant(txt, "claude")
            except ValueError:
                c_base, c_eff = txt, ""
            if not c_base or not _claude_model_matches_family(c_base, matrix_by_key.get(c_base.casefold()), claude_family):
                return ""
            register(
                c_base, src, active=active, configured_effort=c_eff if allow_cfg_eff else "",
                context_window=ctx_win if active else None, window_source=w_src if (active and ctx_win) else "",
            )
            return c_eff

        eff_model = cc.get("effective_model") or cc["active_model"]
        if eff_model:
            active_src = "provider_card" if ("claude" in cc["proxy_takeover"] and cc["active_card"]) else "client_config"
            primary_eff = _reg_claude_model(eff_model, active_src, active=True, allow_cfg_eff=True, ctx_win=parsed_ctx, w_src=win_src)
        tuning = cc.get("claude_settings_tuning") or {}
        _reg_claude_model(tuning.get("subagent_model"), "client_config")
        for slot_model in (tuning.get("alias_models") or {}).values():
            _reg_claude_model(slot_model, "client_config")
        for card in cc["cards"]:
            c_model = str(card.get("model") or "").strip()
            if not c_model or (claude_family and claude_family != "router" and not card.get("active")):
                continue
            card_active = bool(card.get("active")) and (
                "claude" in cc["proxy_takeover"] or not cc["settings_model"]
            )
            _reg_claude_model(
                c_model, "provider_card", active=card_active,
                allow_cfg_eff=card_active and not primary_eff, ctx_win=parsed_ctx if card_active else None, w_src=win_src if card_active else "",
            )

    elif canon == "dsh":
        dsh_home = Path(os.environ.get("DSH_HOME") or (home / ".dsh"))
        prof = probe_dsh_profile_readonly(dsh_home)
        if prof["model"]:
            register(prof["model"], "client_config", active=True, configured_effort=prof.get("effort") or "")
        cfg = dsh_home / "config.json"
        if core.is_safe_local_path(cfg) and core.win_fs_path(cfg).is_file():
            try:
                data = json.loads(core.read_bounded_bytes(cfg, 512 * 1024).decode("utf-8-sig"))
                if isinstance(data, dict) and isinstance(data.get("model"), str):
                    register(data["model"], "client_config", active=not bool(prof["model"]))
            except (OSError, ValueError, RecursionError):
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
        merged_oc_cfg: dict[str, dict[str, Any]] = {}
        for pid in sorted(cfg_provs, key=lambda x: str(x).strip().casefold()):
            pmeta = cfg_provs[pid]
            if not isinstance(pmeta, dict) or not is_opencode_provider_ready(pid, oc_auth):
                continue
            pmodels = pmeta.get("models") if isinstance(pmeta.get("models"), dict) else {}
            ordered_mids = sorted(
                pmodels,
                key=lambda mk: (
                    str(mk).strip().casefold() != _canonical_opencode_provider_slug(str(pid), str(mk)).casefold(),
                    str(mk).strip().casefold(),
                    str(mk).strip(),
                ),
            )
            for mid in ordered_mids:
                mmeta = pmodels[mid]
                full_slug = _canonical_opencode_provider_slug(str(pid), str(mid))
                if not full_slug:
                    continue
                slug_k = full_slug.casefold()
                disp = str(mmeta.get("name") or "") if isinstance(mmeta, dict) else ""
                raw_meffs = mmeta.get("efforts") if isinstance(mmeta, dict) else None
                effs = [str(x).strip().lower() for x in raw_meffs] if isinstance(raw_meffs, (list, tuple)) else []
                lim = mmeta.get("limit") if isinstance(mmeta, dict) and isinstance(mmeta.get("limit"), dict) else {}
                in_w = lim.get("input") if (type(lim.get("input")) is int and lim["input"] > 0) else None
                ctx_w = lim.get("context") if (type(lim.get("context")) is int and lim["context"] > 0) else None
                m_fam = matrix_by_key.get(slug_k) or matrix_by_key.get(full_slug.split("/", 1)[-1].casefold())
                fam_ctx = (
                    m_fam.get("context_window")
                    if (isinstance(m_fam, dict) and type(m_fam.get("context_window")) is int and m_fam["context_window"] > 0)
                    else None
                )
                cap_ctx = ctx_w if ctx_w is not None else fam_ctx
                clamped_in = (min(in_w, cap_ctx) if cap_ctx is not None else in_w) if in_w is not None else None
                cw = clamped_in if clamped_in is not None else (None if _oc_has_sep_input(m_fam, slug_k) else ctx_w)
                agg = merged_oc_cfg.setdefault(slug_k, {"slug": full_slug, "display": "", "efforts": [], "cws": [], "ctx_ws": []})
                if disp and not agg["display"]:
                    agg["display"] = disp
                for ef in effs:
                    if ef not in agg["efforts"]:
                        agg["efforts"].append(ef)
                if cw is not None:
                    agg["cws"].append(cw)
                if ctx_w is not None:
                    agg["ctx_ws"].append(ctx_w)
        for agg in merged_oc_cfg.values():
            min_ctx = min(agg["ctx_ws"]) if agg["ctx_ws"] else None
            min_cw = min(agg["cws"]) if agg["cws"] else None
            if min_cw is not None and min_ctx is not None:
                min_cw = min(min_cw, min_ctx)
            register(
                agg["slug"], "client_config", display=agg["display"], levels=agg["efforts"] or None,
                context_window=min_cw,
                max_context_window=min_ctx,
            )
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
        return bool((pref_model and slug_l == pref_model) or (pref_family and pref_family in slug_l))

    if canon == "agy":
        fam_priority = [str(f).strip().casefold() for f in (rules.get("family_priority") or ["neon", "carbon", "hydrogen"]) if str(f).strip()]
        sorted_models = sorted(
            models.values(),
            key=lambda m: (
                not m.get("auto_selectable", True), not m["active"],
                next((idx for idx, fam in enumerate(fam_priority) if fam in m["slug"].casefold()), 99),
                bool(_AGY_EFFORT_SUFFIX_RE.search(m["slug"])), not _is_preferred(m), m["slug"],
            ),
        )
    elif canon == "opencode":
        prov_priority = [str(p).strip().casefold() for p in (rules.get("provider_priority") or ["openai", "google-ai-plan", "deepseek", "opencode"]) if str(p).strip()]
        builtin_order = {item["slug"].casefold(): idx for idx, item in enumerate(entry for grp in oc_provider_models.values() for entry in grp)}
        sorted_models = sorted(
            models.values(),
            key=lambda m: (
                not m.get("auto_selectable", True), not m["active"], not _is_preferred(m),
                prov_priority.index(p) if (p := (m["slug"].casefold().split("/", 1)[0] if "/" in m["slug"] else "")) in prov_priority else 99,
                builtin_order.get(m["slug"].casefold(), 999), m["slug"],
            ),
        )
    else:
        sorted_models = sorted(
            models.values(),
            key=lambda m: (not m.get("auto_selectable", True), not m["active"], not _is_preferred(m), m["source"] not in ("live_cli", "local_catalog"), m["slug"]),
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
    canon: str, profile: dict[str, Any], *, cc_snapshot: dict[str, Any] | None = None,
    agy_auth: dict[str, Any] | None = None, opencode_auth: dict[str, Any] | None = None,
    binary_info: dict[str, Any] | None = None, probe_live_cli: bool = False,
) -> tuple[list[dict[str, Any]], str]:
    cat = _build_client_catalog(
        canon, profile, cc_snapshot=cc_snapshot, agy_auth=agy_auth,
        opencode_auth=opencode_auth, binary_info=binary_info, probe_live_cli=probe_live_cli,
    )
    return cat["models"], cat["cache_client_version"]


def discover_fleet(
    profile_path: Path | None = None,
    *,
    cc_snapshot: dict[str, Any] | None = None,
    probe_live_cli: bool = True,
    search_path: str | None = None,
) -> dict[str, Any]:
    """统一探测五客户端可执行程序、版本、动态模型目录、子集核对状态及凭据就绪态。"""
    ppath = profile_path or default_profile_path()
    profile = core.load_profile_with_local(ppath) if core.win_fs_path(ppath).is_file() else {}
    cc_snap = cc_snapshot if cc_snapshot is not None else read_ccswitch_readonly()
    skip_env = str(os.environ.get("CAE_SKIP_LIVE_CLI_MODELS") or "").strip().lower() in ("1", "true", "yes", "on")
    eff_probe_live = bool(probe_live_cli and not skip_env)
    clients: dict[str, Any] = {}
    for canon in CLIENTS:
        bin_info = resolve_client_binary(canon) if search_path is None else resolve_client_binary(canon, search_path=search_path)
        auth_info = probe_auth_readiness(canon, cc_snapshot=cc_snap)
        cat = _build_client_catalog(
            canon, profile, cc_snapshot=cc_snap, agy_auth=auth_info if canon == "agy" else None,
            opencode_auth=auth_info if canon == "opencode" else None, binary_info=bin_info, probe_live_cli=eff_probe_live,
        )
        entry: dict[str, Any] = {
            "installed": bin_info["installed"], "cli_path": bin_info["path"], "cli_version": bin_info["version"],
            "cli_installations": bin_info.get("installations", []), **cat, "auth_ready": auth_info["ready"], "auth_hint": auth_info["hint"],
        }
        if canon == "agy":
            entry.update({
                "auth_mode": auth_info.get("auth_mode", "none"), "account_oauth_present": bool(auth_info.get("account_oauth_present")),
                "api_override_active": bool(auth_info.get("api_override_active")), "api_override_sources": list(auth_info.get("api_override_sources") or []),
                "cli_settings_model": auth_info.get("cli_settings_model", ""), "cli_settings_provider": auth_info.get("cli_settings_provider", ""),
            })
        elif canon == "claude":
            entry["cc_switch"] = cc_snap
        elif canon == "dsh":
            entry.update({"auth_mode": auth_info.get("auth_mode", "native"), "auth_source": auth_info.get("auth_source", "none"), "auth_provider": auth_info.get("provider", "")})
        elif canon == "opencode":
            db_err = str(auth_info.get("db_read_error") or "")
            entry.update({
                "ready_providers": list(auth_info.get("ready_providers") or []), "provider_sources": dict(auth_info.get("provider_sources") or {}),
                "free_models_enabled": bool(auth_info.get("free_models_enabled", True)), "db_present": bool(auth_info.get("db_present")),
                "db_read_error": db_err,
                "auth_json_present": bool(auth_info.get("auth_json_present")), "config_present": bool(auth_info.get("config_present")),
            })
        clients[canon] = entry
    return {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}", "clients": clients,
    }


def resolve_model_and_effort(
    canon: str, query: str = "", effort: str = "", *, profile_path: Path | None = None,
    cc_snapshot: dict[str, Any] | None = None, agy_auth: dict[str, Any] | None = None, opencode_auth: dict[str, Any] | None = None,
    probe_live_cli: bool | None = None, binary_path: str = "",
) -> tuple[str, str, str]:
    """按别名、完整型号或默认首选解析目标模型与推理挡位；自动选型排除 auto_selectable=False 型号，显式点名保留识别。"""
    c = canonical_target(canon)
    if any(ch in (query or "") for ch in ("\n", "\r", "\x00")):
        raise ValueError(f"无效的模型标识: {query!r}")
    eff_explicit = validate_effort(effort, c)
    ppath = profile_path or default_profile_path()
    profile = core.load_profile_with_local(ppath) if core.win_fs_path(ppath).is_file() else {}
    rules = _client_selection_rules(profile, c)
    aliases: dict[str, str] = {}
    explicit_aliases: dict[str, str] = {}
    oc_provider_models: dict[str, list[dict[str, Any]]] = {}
    if c == "opencode":
        oc_provider_models, oc_aliases = _derive_opencode_catalog_from_profile(profile)
        aliases.update(oc_aliases)
    raw_alias_map = rules.get("alias_map")
    if isinstance(raw_alias_map, dict):
        for k, v in raw_alias_map.items():
            if isinstance(k, str) and isinstance(v, str):
                k_clean, v_clean = k.strip().casefold(), v.strip()
                if k_clean and v_clean and k_clean not in _AUTO_MODEL_TOKENS:
                    aliases[k_clean] = v_clean
                    explicit_aliases[k_clean] = v_clean
    raw = (query or "").strip()
    if raw.startswith("-"):
        raise ValueError(f"无效的模型标识: {query!r}")
    skip_live_env = str(os.environ.get("CAE_SKIP_LIVE_CLI_MODELS") or "").strip().lower() in ("1", "true", "yes", "on")
    if probe_live_cli is None:
        eff_probe_live = bool(
            not skip_live_env
            and c in ("agy", "codex", "opencode")
            and (raw or eff_explicit or binary_path or profile)
        )
    else:
        eff_probe_live = bool(probe_live_cli and not skip_live_env)
    binfo = {"client": c, "installed": True, "path": binary_path, "version": ""} if binary_path else None
    cc_snap = cc_snapshot if cc_snapshot is not None else (read_ccswitch_readonly() if c == "claude" else None)
    oc_auth_snap = (opencode_auth if opencode_auth is not None else probe_opencode_auth_readonly()) if c == "opencode" else None
    models, _cache_ver = (
        _load_models_for_client(c, profile, cc_snapshot=cc_snap) if c == "claude"
        else _load_models_for_client(
            c, profile, cc_snapshot=cc_snap, agy_auth=agy_auth if c == "agy" else None,
            opencode_auth=oc_auth_snap, binary_info=binfo, probe_live_cli=eff_probe_live,
        )
    )
    by_key = {m["slug"].casefold(): m for m in models}

    norm = raw.casefold()
    base_query, inline_eff = "", ""
    if "#" in raw:
        b_part, _, v_part = raw.partition("#")
        if raw.count("#") == 1 and b_part.casefold() in _AUTO_MODEL_TOKENS and not b_part.isascii():
            if not v_part:
                raise ValueError(f"无效的模型标识: {query!r}")
            base_query, inline_eff = b_part, validate_effort(v_part, c)
        else:
            base_query, inline_eff = split_model_and_variant(raw, c)
    if inline_eff and eff_explicit and inline_eff != eff_explicit:
        raise ValueError(f"模型内联挡位 #{inline_eff} 与显式 --effort {eff_explicit} 冲突")
    eff_req = eff_explicit or inline_eff
    if not raw or norm in _AUTO_MODEL_TOKENS or base_query.casefold() in _AUTO_MODEL_TOKENS:
        auto_pool = [m for m in models if m.get("auto_selectable", True)]
        active = next((m for m in auto_pool if m["active"]), None)
        if c == "opencode" and active is None:
            oc_prov_sources = (oc_auth_snap or {}).get("provider_sources") or {}
            auto_candidates = [m for m in auto_pool if set(oc_prov_sources.get(m["slug"].split("/", 1)[0].strip().lower()) or ()) != {"builtin_free"}]
            chosen = auto_candidates[0] if auto_candidates else None
        else:
            chosen = active or (auto_pool[0] if auto_pool else None)
        if not chosen:
            return "", eff_req, "client_default"
        chosen_slug, chosen_inline_eff = split_model_and_variant(chosen["slug"], c) if "#" in chosen["slug"] else (chosen["slug"], "")
        chosen_effs = chosen["efforts"]
        if eff_req and chosen_effs and eff_req not in chosen_effs:
            raise ValueError(f"模型 {chosen_slug} 未声明支持挡位 {eff_req}")
        if eff_req:
            eff = eff_req
        elif c == "agy" and _AGY_EFFORT_SUFFIX_RE.search(chosen_slug):
            eff = ""
        else:
            raw_cfg_eff = chosen_inline_eff or str(chosen.get("configured_effort") or "").strip().lower()
            cfg_eff = validate_effort(raw_cfg_eff, c) if raw_cfg_eff in ALL_EFFORTS else ""
            raw_def_tier = str(rules.get("default_effort") or (((profile.get("native_agent_profiles") or {}).get("antigravity" if c == "agy" else c) or {}).get("main_tier")) or "").strip().lower()
            default_tier = validate_effort(raw_def_tier, c) if raw_def_tier in ALL_EFFORTS else ""
            if cfg_eff and (not chosen_effs or cfg_eff in chosen_effs):
                eff = cfg_eff
            elif default_tier and chosen_effs and default_tier in chosen_effs:
                eff = default_tier
            else:
                eff = next((e for e in AUTO_EFFORTS if e in chosen_effs), chosen_effs[0]) if chosen_effs else ""
        return chosen_slug, eff, chosen["source"]

    if not base_query:
        base_query, inline_eff = split_model_and_variant(raw, c)
        eff_req = eff_explicit or inline_eff

    if c == "opencode" and "/" in base_query:
        # 显式传入带供应商前缀的完整型号时精确优先匹配，避免另一供应商派生的短别名覆盖完整型号
        bq_low = base_query.casefold()
        mapped_raw = base_query if bq_low in by_key else explicit_aliases.get(bq_low, base_query)
    else:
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
            raw_cfg_eff = str(hit.get("configured_effort") or "").strip().lower()
            cfg_eff = validate_effort(raw_cfg_eff, c) if raw_cfg_eff in ALL_EFFORTS else ""
            if cfg_eff and (not hit["efforts"] or cfg_eff in hit["efforts"]):
                eff = cfg_eff
            else:
                eff = next((e for e in AUTO_EFFORTS if e in hit["efforts"]), hit["efforts"][0]) if hit["efforts"] else ""
        return hit["slug"], eff, hit["source"]

    matrix = _profile_models_map(profile)
    mapped_bare = mapped.split("/", 1)[1] if (c == "opencode" and "/" in mapped) else mapped
    known_meta = next((v for k, v in matrix.items() if str(k).strip().casefold() == mapped.casefold() and isinstance(v, dict)), None) or (
        next((v for k, v in matrix.items() if str(k).strip().casefold() == mapped_bare.casefold() and isinstance(v, dict)), None)
        if mapped_bare != mapped else None
    )
    client_by_lower = {str(k).strip().casefold(): v for k, v in matrix.items() if isinstance(v, dict) and model_supports_client(v, c)}
    client_meta = client_by_lower.get(mapped.casefold()) or (client_by_lower.get(mapped_bare.casefold()) if mapped_bare != mapped else None)
    if c == "claude":
        router_name = str(rules.get("router_card_name") or "PrimaryRouter")
        c_family = _detect_claude_provider_family(cc_snap or {}, router_card_name=router_name)
        if c_family and c_family != "router" and (
            (known_meta is not None or mapped.casefold().startswith(_CLAUDE_CROSS_VENDOR_PREFIXES))
            and not _claude_model_matches_family(mapped, known_meta, c_family)
        ):
            raise ValueError(f"Claude Code 当前锁定 {c_family} 供应商端点，拒绝跨供应商模型 {mapped}")

    if c == "agy" and client_meta is not None:
        raw_cm_effs = client_meta.get("supported_efforts")
        known_efforts = [str(e).strip().lower() for e in (raw_cm_effs if isinstance(raw_cm_effs, (list, tuple)) else []) if str(e).strip().lower() in ALL_EFFORTS]
        if eff_req and known_efforts and eff_req not in known_efforts:
            raise ValueError(f"模型 {mapped} 未声明支持挡位 {eff_req}")
        return mapped, eff_req, "explicit_passthrough"

    if c == "opencode":
        oc_known_efforts: list[str] = []
        if client_meta is not None and isinstance(client_meta.get("supported_efforts"), (list, tuple)):
            oc_known_efforts = [str(e).strip().lower() for e in client_meta["supported_efforts"] if str(e).strip().lower() in ALL_EFFORTS]
        if not oc_known_efforts:
            raw_bms = rules.get("builtin_models")
            for bm in (raw_bms if isinstance(raw_bms, list) else []):
                if isinstance(bm, dict) and str(bm.get("slug") or "").strip().casefold() == mapped.casefold():
                    bm_se = bm.get("supported_efforts")
                    oc_known_efforts = [str(e).strip().lower() for e in (bm_se if isinstance(bm_se, (list, tuple)) else []) if str(e).strip().lower() in ALL_EFFORTS]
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

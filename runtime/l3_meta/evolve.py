# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""上游环境与版本全量核查引擎：双侧五端载体盘点、固定公开源版本比较、CC Switch 冲突诊断、更新后适配检查与全 LLM 模型更新建议。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import datetime
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import struct
import subprocess
import time
from typing import Any
import urllib.error
import urllib.request

from runtime.l0_core import core
from runtime.l2_interop import catalog
from runtime.l3_meta import deploy, probe

RELEASE_URLS: dict[str, str] = {
    "antigravity.cli:windows": "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/windows_amd64.json",
    "antigravity.cli:linux": "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_amd64.json",
    "antigravity.desktop": "https://antigravity.google/download/",
    "antigravity.ide": "https://antigravity.google/api/releases.json",
    "codex.cli": "https://api.github.com/repos/openai/codex/releases/latest",
    "claude.cli": "https://api.github.com/repos/anthropics/claude-code/releases/latest",
    "opencode.cli": "https://api.github.com/repos/anomalyco/opencode/releases/latest",
    "cc_switch": "https://api.github.com/repos/farion1231/cc-switch/releases/latest",
    "dsh.cli": "https://registry.npmjs.org/@deepseek-ai/dsh/latest",
    "dsh.desktop": "https://download.deepseek.com/dsh-desk/feeds/win-x64/stable.yml",
}

VSIX_EXTENSION_IDS: dict[str, str] = {
    "antigravity": "google.google-antigravity",
    "codex": "openai.chatgpt",
    "claude": "anthropic.claude-code",
}

REQUIRED_CLI_FLAGS: dict[str, tuple[tuple[str, ...], ...]] = {
    "agy": (
        ("--input-format",),
        ("--output-format",),
        ("--print-timeout",),
        ("--disable-slash-commands",),
        ("--mode",),
        ("--sandbox",),
        ("--model",),
        ("--effort",),
    ),
    "codex": (
        ("-a", "--ask-for-approval"),
        ("exec",),
        ("--json",),
        ("--ephemeral",),
        ("--skip-git-repo-check",),
        ("--effort",),
    ),
    "claude": (
        ("--output-format",),
        ("--permission-mode",),
        ("--permission-prompts",),
        ("--tools",),
        ("--model",),
        ("--disable-slash-commands",),
        ("--no-session-persistence",),
    ),
    "dsh": (
        ("--profile",),
        ("--permission-mode",),
        ("--patch",),
        ("--json",),
    ),
    "opencode": (
        ("--standalone",),
        ("run",),
        ("--format",),
        ("--archived",),
        ("--model",),
        ("--agent",),
        ("--auto",),
    ),
}

MONITORED_CLI_FLAGS: dict[str, tuple[str, ...]] = {
    "agy": ("--input-format", "--output-format", "--print-timeout", "--disable-slash-commands", "--mode", "--sandbox", "--model", "--effort"),
    "codex": ("-a", "--ask-for-approval", "exec", "--json", "-s", "--sandbox", "-c", "--config", "--skip-git-repo-check", "-C", "-m", "--model", "--enable", "--disable", "--ephemeral", "-p", "--profile", "--strict-config", "-o", "--output-last-message", "--effort"),
    "claude": ("-p", "--output-format", "--verbose", "--disable-slash-commands", "--permission-mode", "--permission-prompts", "--tools", "--model", "--effort", "--no-session-persistence", "--desktop", "--autocompact"),
    "dsh": ("--profile", "--patch", "--json", "--permission-mode", "--approval-policy", "web", "--dump-config", "--dump-default-config", "--dump-config-schema"),
    "opencode": ("--standalone", "--auto", "--model", "--prompt", "run", "--agent", "--format", "--archived", "--worktree", "session"),
}

BUILTIN_WATCH_SIGNALS: dict[str, tuple[str, ...]] = {
    "agy": ("--dangerously-skip-permissions",),
    "codex": ("--effort", "--reasoning-effort", "--no-skills", "--disable-skills", "--strict-config", "--ignore-user-config", "--output-last-message", "--dangerously-bypass-hook-trust", "remote-control"),
    "claude": ("--safe-mode", "--restricted", "--include-hook-events", "--strict-mcp-config", "ultrareview", "--autocompact"),
    "dsh": ("--from-default-profile", "--session-id", "--add-dir", "rescue"),
    "opencode": ("--hooks", "--sandbox", "--readonly", "--no-skills"),
}

_HELP_OPT_HEADER_RE = re.compile(r"^ {1,10}((?:-[A-Za-z0-9],\s*)?(?:--[A-Za-z0-9][A-Za-z0-9_-]*|-[A-Za-z0-9]))\b(.*)$")
_HELP_FLAG_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_-])(?:--[A-Za-z0-9][A-Za-z0-9_-]*|-[A-Za-z0-9])(?![A-Za-z0-9_-])")

_CODEX_LEGACY_FEATURE_ALIASES: dict[str, str] = {
    "codex_hooks": "hooks",
}
_CODEX_STATIC_DEPRECATED_FEATURES: frozenset[str] = frozenset({
    "multi_agent",
    "use_legacy_landlock",
    "web_search_cached",
    "web_search_request",
})
_CODEX_STATIC_REMOVED_FEATURES: frozenset[str] = frozenset({
    "apply_patch_freeform",
    "collaboration_modes",
    "defer_environment_context",
    "elevated_windows_sandbox",
    "experimental_windows_sandbox",
    "js_repl",
    "personality",
    "plugin_hooks",
    "responses_websockets",
    "search_tool",
    "sqlite",
    "steer",
    "tui_app_server",
    "undo",
    "worktrees",
})
_CODEX_FEATURE_LINE_RE = re.compile(
    r"^(\S+)\s+(stable|experimental|under development|deprecated|removed)\s+(true|false)\s*$"
)
_AGY_EFFORT_SUFFIX_RE = re.compile(r"-(?:none|off|minimal|low|medium|high|xhigh|max)$", re.I)
_HEX_COMMIT_SUFFIX_RE = re.compile(r"-[0-9a-f]{7,64}$", re.I)
_PURE_HEX_DIR_RE = re.compile(r"^[0-9a-f]{7,64}$", re.I)

_SEMVER_RE = re.compile(
    r"v?(\d+(?:\.\d+){1,3})(?:-(?![0-9a-f]{7,64}\b)([A-Za-z]+)[.-]?(?:(\d+(?:\.\d+)*))?)?",
    re.I,
)
_LLM_CANDIDATE_PATTERNS: dict[str, re.Pattern[str]] = {
    "codex_models": re.compile(r"\bgpt-[4-9](?:\.\d+)*(?:-[a-z0-9]+){1,3}\b", re.I),
    "antigravity": re.compile(r"\bgemini-\d+(?:\.\d+)*(?:-[a-z0-9]+){1,3}\b", re.I),
    "claude": re.compile(r"\bclaude-(?:sonnet|opus|haiku)-\d+(?:[.-]\d+)*\b", re.I),
    "kimi": re.compile(r"\b(?:kimi-k\d+(?:\.\d+)*(?:-[a-z0-9]+)*|k\d+(?:\.\d+)+-[a-z0-9]+(?:\[1m\])?)\b", re.I),
    "deepseek": re.compile(r"\bdeepseek-(?:chat|reasoner|flash|v\d+(?:\.\d+)*(?:-[a-z0-9]+)*)\b", re.I),
}


def _parse_version_key(raw: str | None) -> tuple[tuple[int, ...], int, Any, tuple[int, ...]] | None:
    return core.parse_version_key(raw)


def compare_versions(installed: str | None, target: str | None) -> str:
    """比较已安装版本与目标版本，返回 current、update_available、newer_than_release 或 unknown。"""
    a = _parse_version_key(installed)
    b = _parse_version_key(target)
    if a is None or b is None:
        return "unknown"
    max_len = max(len(a[0]), len(b[0]))
    a_pad = a[0] + (0,) * (max_len - len(a[0]))
    b_pad = b[0] + (0,) * (max_len - len(b[0]))
    a_norm = (a_pad, a[1], a[2], a[3])
    b_norm = (b_pad, b[1], b[2], b[3])
    if a_norm == b_norm:
        return "current"
    return "update_available" if a_norm < b_norm else "newer_than_release"


def _detect_system_name() -> str:
    if os.name == "nt":
        return "windows"
    rel = platform.release().lower()
    if "microsoft" in rel or os.environ.get("WSL_DISTRO_NAME"):
        return "wsl"
    return "linux"


def _fetch_url_text(
    url: str,
    *,
    timeout: float = 10.0,
    max_bytes: int = 512 * 1024,
    retries: int = 2,
) -> tuple[str | None, str]:
    if not url.startswith("https://"):
        return None, "non_https_rejected"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "user-guard-evolve",
            "Accept": "application/json, text/plain, text/html;q=0.8",
        },
    )
    attempts = max(1, int(retries))
    last_err = ""
    for idx in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    raw = raw[:max_bytes]
                return raw.decode("utf-8", errors="replace"), ""
        except urllib.error.HTTPError as exc:
            last_err = f"HTTPError({exc.code})"
            if exc.code in (400, 401, 403, 404, 410) or idx + 1 >= attempts:
                return None, last_err
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            last_err = type(exc).__name__
            if idx + 1 >= attempts:
                return None, last_err
        time.sleep(0.3)
    return None, last_err or "unavailable"


def _extract_release_version(key: str, body: str) -> str | None:
    if key.startswith("antigravity.cli"):
        try:
            obj = json.loads(body)
            if isinstance(obj, dict):
                v = obj.get("version") or obj.get("latest")
                return str(v).strip() if v else None
        except ValueError:
            pass
    if key in ("codex.cli", "claude.cli", "opencode.cli", "cc_switch"):
        try:
            obj = json.loads(body)
            tag = str(obj.get("tag_name") or "").strip() if isinstance(obj, dict) else ""
            m = _SEMVER_RE.search(tag)
            return m.group(0).lstrip("vV") if m else None
        except ValueError:
            return None
    if key == "dsh.cli":
        try:
            obj = json.loads(body)
            v = obj.get("version") if isinstance(obj, dict) else None
            return str(v).strip() if v else None
        except ValueError:
            return None
    if key == "dsh.desktop":
        m = re.search(r"(?m)^\s*version:\s*([^\s#]+)", body)
        return m.group(1).strip().strip("\"'") if m else None
    if key == "antigravity.ide":
        try:
            obj = json.loads(body)
            if isinstance(obj, dict) and isinstance(obj.get("latest"), dict):
                ide_obj = obj["latest"].get("ide")
                if isinstance(ide_obj, dict) and ide_obj.get("version"):
                    return str(ide_obj["version"]).strip()
        except ValueError:
            return None
    if key == "antigravity.desktop":
        m = re.search(r"Antigravity\s+App[^0-9]{0,80}(\d+\.\d+\.\d+)", body, re.I)
        if m:
            return m.group(1)
        m2 = re.search(r'"version"\s*:\s*"(\d+\.\d+\.\d+)"', body)
        return m2.group(1) if m2 else None
    return None


def fetch_public_releases(*, offline: bool = False) -> dict[str, dict[str, Any]]:
    """仅从固定官方 HTTPS 公开源拉取五客户端与 CC Switch 最新版本元数据。"""
    out: dict[str, dict[str, Any]] = {}
    if offline:
        for k, url in RELEASE_URLS.items():
            out[k] = {"version": None, "status": "offline_skipped", "source": url}
        return out

    def _query(item: tuple[str, str]) -> tuple[str, dict[str, Any]]:
        k, url = item
        body, err = _fetch_url_text(url)
        if body is None:
            return k, {"version": None, "status": "unavailable", "error": err, "source": url}
        ver = _extract_release_version(k, body)
        return k, {"version": ver, "status": "verified" if ver else "parse_unknown", "source": url}

    with ThreadPoolExecutor(max_workers=5) as pool:
        for k, rec in pool.map(_query, RELEASE_URLS.items()):
            out[k] = rec
    return out


def _gallery_version(rows: list[dict[str, Any]], target: str) -> str | None:
    """按安装平台选取最新稳定版，通用包适用于任一平台。"""
    available = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        version = str(item.get("version") or "")
        platform_id = item.get("targetPlatform") or "universal"
        if platform_id not in ("universal", target) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
            continue
        props = item.get("properties") or []
        if any(isinstance(p, dict) and p.get("key") == "Microsoft.VisualStudio.Code.PreRelease"
               and str(p.get("value")).lower() == "true" for p in props):
            continue
        available.append(version)
    return max(available, key=_parse_version_key, default=None)


def _extension_release(ext_id: str, market: str, *, offline: bool) -> dict[str, Any]:
    """只发送公开扩展标识，不向扩展市场提交本机目录、版本或配置。"""
    url = ("https://marketplace.visualstudio.com/_apis/public/gallery/extensionquery"
           if market == "vscode" else "https://open-vsx.org/vscode/gallery/extensionquery")
    result = {"source": url, "extension": ext_id, "status": "offline_skipped", "platforms": {}}
    if offline:
        return result
    body = {"filters": [{"criteria": [{"filterType": 7, "value": ext_id}], "pageNumber": 1, "pageSize": 1}],
            "flags": 1 | 16 | 128}
    req = urllib.request.Request(url, json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Accept": "application/json;api-version=7.2-preview.1",
        "User-Agent": "user-guard-evolve",
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            data = json.loads(response.read(16 * 1024 * 1024))
        candidates = data["results"][0]["extensions"]
        entry = next(e for e in candidates
                     if f"{e['publisher']['publisherName']}.{e['extensionName']}".casefold() == ext_id.casefold())
        versions = entry["versions"]
        for target in ("win32-x64", "linux-x64", "win32-arm64", "linux-arm64", "universal"):
            result["platforms"][target] = _gallery_version(versions, target)
        result["status"] = "verified" if any(result["platforms"].values()) else "parse_unknown"
    except (OSError, ValueError, KeyError, TypeError, IndexError, StopIteration, TimeoutError) as exc:
        result.update(status="unavailable", error=type(exc).__name__)
    return result


def _compare_extensions(environments, releases, comparisons, *, offline: bool) -> None:
    for idx, env in enumerate(environments):
        if not env.get("ok"):
            continue
        for client, entries in env.get("extensions", {}).items():
            if client not in VSIX_EXTENSION_IDS:
                continue
            for entry in entries:
                host = entry.get("host")
                if not host or not entry.get("version"):
                    continue
                market = "vscode" if host in ("vscode", "vscode_server") else "open-vsx"
                key = f"{market}:{client}.extension"
                if key not in releases:
                    releases[key] = _extension_release(VSIX_EXTENSION_IDS[client], market, offline=offline)
                target = entry.get("target_platform") or "universal"
                versions = releases[key].get("platforms") or {}
                latest = versions.get(target) or versions.get("universal")
                prefix = "wsl:" if idx else ""
                comparisons[f"{prefix}{host}:{client}.extension"] = {
                    "installed": entry["version"], "latest": latest,
                    "status": compare_versions(entry["version"], latest), "market": market,
                    "target_platform": target,
                }


def _extension_registry(root: Path) -> dict[str, dict[str, Any]]:
    index = root / "extensions.json"
    if index.is_file():
        try:
            rows = json.loads(core.read_bounded_bytes(index, 4 * 1024 * 1024).decode("utf-8-sig"))
            if isinstance(rows, list):
                return {str(row["identifier"]["id"]).casefold(): row for row in rows
                        if isinstance(row, dict) and isinstance(row.get("identifier"), dict)
                        and row["identifier"].get("id")}
        except (OSError, ValueError):
            pass
    return {}


def _read_pkg_json_version(path: Path) -> str:
    if not path.is_file() or not core.is_safe_local_path(path):
        return ""
    try:
        obj = json.loads(core.read_bounded_bytes(path, 512 * 1024).decode("utf-8-sig"))
        return str(obj.get("version") or "").strip() if isinstance(obj, dict) else ""
    except (OSError, ValueError):
        return ""


def _read_product_ide_version(path: Path) -> str:
    if not path.is_file() or not core.is_safe_local_path(path):
        return ""
    try:
        obj = json.loads(core.read_bounded_bytes(path, 512 * 1024).decode("utf-8-sig"))
        if not isinstance(obj, dict):
            return ""
        return str(obj.get("ideVersion") or obj.get("version") or "").strip()
    except (OSError, ValueError):
        return ""


def _read_asar_pkg_version(asar_path: Path) -> str:
    """只读解析 Chromium ASAR 头部索引，提取内嵌 package.json 的 version 字段。"""
    if not core.is_safe_local_path(asar_path):
        return ""
    fs_path = core.win_fs_path(asar_path)
    if not fs_path.is_file():
        return ""
    try:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(fs_path, flags), "rb") as fp:
            st = os.fstat(fp.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size < 16:
                return ""
            hdr = fp.read(16)
            if len(hdr) < 16:
                return ""
            _, _, _, json_len = struct.unpack("<IIII", hdr)
            if json_len <= 0 or json_len > 8 * 1024 * 1024 or 16 + json_len > st.st_size:
                return ""
            header_obj = json.loads(fp.read(json_len).rstrip(b"\x00").decode("utf-8", errors="replace"))
            if not isinstance(header_obj, dict):
                return ""
            files = header_obj.get("files")
            if not isinstance(files, dict):
                return ""
            pkg_meta = files.get("package.json")
            if not isinstance(pkg_meta, dict):
                return ""
            size = int(pkg_meta.get("size") or 0)
            offset = int(pkg_meta.get("offset") or -1)
            if size <= 0 or size > 512 * 1024 or offset < 0:
                return ""
            data_base = 16 + ((json_len + 3) // 4) * 4
            if data_base + offset + size > st.st_size:
                return ""
            fp.seek(data_base + offset)
            pkg = json.loads(fp.read(size).decode("utf-8-sig"))
            return str(pkg.get("version") or "").strip() if isinstance(pkg, dict) else ""
    except (OSError, ValueError, KeyError, TypeError, OverflowError, struct.error):
        return ""


def _detect_server_bin_version(bin_dir: Path) -> str:
    if not bin_dir.is_dir() or not core.is_safe_local_path(bin_dir):
        return ""
    best_key: tuple[tuple[int, ...], int, Any, tuple[int, ...]] | None = None
    best_ver = ""
    try:
        for child in sorted(bin_dir.iterdir()):
            if not child.is_dir():
                continue
            ver = _read_product_ide_version(child / "product.json")
            if not ver:
                if _PURE_HEX_DIR_RE.fullmatch(child.name):
                    continue
                cleaned = _HEX_COMMIT_SUFFIX_RE.sub("", child.name)
                m = _SEMVER_RE.match(cleaned)
                if not m:
                    continue
                ver = m.group(0).lstrip("vV")
            key = _parse_version_key(ver)
            if key is not None and (best_key is None or key > best_key):
                best_key = key
                best_ver = ver
    except OSError:
        return ""
    return best_ver


def _detect_windows_uninstall_version(name_keyword: str, *, exclude_keywords: tuple[str, ...] = ()) -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg
    except ImportError:
        return ""
    roots = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    kw = name_keyword.casefold()
    excl = tuple(e.casefold() for e in exclude_keywords if e)
    for hive, subkey in roots:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        cname = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, cname) as item:
                            dname, _ = winreg.QueryValueEx(item, "DisplayName")
                            if isinstance(dname, str):
                                low_name = dname.casefold()
                                if kw in low_name and not any(ex in low_name for ex in excl):
                                    dver, _ = winreg.QueryValueEx(item, "DisplayVersion")
                                    if isinstance(dver, str) and dver.strip():
                                        return dver.strip()
                    except OSError:
                        continue
        except OSError:
            continue
    return ""


def _detect_windows_msix_package(package_prefix: str) -> tuple[str, str]:
    """只读查询 HKCU MSIX 包注册表，支持带版本中缀的包名，返回 (最高版本, PackageRootFolder)。"""
    if os.name != "nt":
        return "", ""
    try:
        import winreg
    except ImportError:
        return "", ""
    key_path = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
    pat = re.compile(rf"^{re.escape(package_prefix)}(?:\.[^_]+)?_(\d+(?:\.\d+){{1,3}})_", re.I)
    best_key: tuple[int, ...] | None = None
    best_ver = ""
    best_root = ""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as root_key:
            count = winreg.QueryInfoKey(root_key)[0]
            for idx in range(count):
                try:
                    sub = winreg.EnumKey(root_key, idx)
                except OSError:
                    continue
                m = pat.match(sub)
                if not m:
                    continue
                ver = m.group(1)
                parts = tuple(int(x) for x in ver.split("."))
                if best_key is None or parts > best_key:
                    best_key = parts
                    best_ver = ver
                    best_root = ""
                    try:
                        with winreg.OpenKey(root_key, sub) as sub_key:
                            folder, _ = winreg.QueryValueEx(sub_key, "PackageRootFolder")
                            if isinstance(folder, str):
                                best_root = folder.strip()
                    except OSError:
                        best_root = ""
    except OSError:
        return "", ""
    return best_ver, best_root


def _detect_windows_msix_version(package_prefix: str) -> str:
    return _detect_windows_msix_package(package_prefix)[0]


def _detect_linux_dpkg_version(pkg_name: str) -> str:
    if os.name == "nt" or not shutil.which("dpkg-query"):
        return ""
    try:
        proc = subprocess.run(
            ["dpkg-query", "-W", "-f=${Version}", pkg_name],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0 or not proc.stdout.strip():
        return ""
    raw = proc.stdout.strip().split("-", 1)[0]
    m = _SEMVER_RE.search(raw)
    return m.group(0).lstrip("vV") if m else ""


def _detect_desktop_and_extensions() -> dict[str, Any]:
    """只读盘点本机桌面应用版本、远端服务版本、CC Switch 桌面版本与编辑器扩展版本。"""
    home = Path.home()
    desktop: dict[str, str] = {}
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData/Local"))
        agy_ver = (
            _read_pkg_json_version(local_app / "Programs/Antigravity/resources/app/package.json")
            or _read_asar_pkg_version(local_app / "Programs/Antigravity/resources/app.asar")
            or _detect_windows_uninstall_version("Antigravity", exclude_keywords=("antigravity ide",))
        )
        if agy_ver:
            desktop["antigravity"] = agy_ver
        agy_ide_ver = (
            _read_product_ide_version(local_app / "Programs/Antigravity IDE/resources/app/product.json")
            or _read_pkg_json_version(local_app / "Programs/Antigravity IDE/resources/app/package.json")
            or _detect_windows_uninstall_version("Antigravity IDE")
        )
        if agy_ide_ver:
            desktop["antigravity_ide"] = agy_ide_ver
        dsh_ver = (
            _read_pkg_json_version(local_app / "Programs/DeepSeek Harness/resources/app/package.json")
            or _read_asar_pkg_version(local_app / "Programs/DeepSeek Harness/resources/app.asar")
            or _read_pkg_json_version(local_app / "Programs/dsh-desk/resources/app/package.json")
            or _detect_windows_uninstall_version("DeepSeek Harness")
        )
        if dsh_ver:
            desktop["dsh"] = dsh_ver
        oc_ver = (
            _read_pkg_json_version(local_app / "Programs/ai.opencode.desktop/resources/app/package.json")
            or _detect_windows_uninstall_version("OpenCode")
        )
        if oc_ver:
            desktop["opencode"] = oc_ver
        cc_ver = _detect_windows_uninstall_version("CC Switch")
        if cc_ver:
            desktop["cc_switch"] = cc_ver
        codex_msix_ver, codex_msix_root = _detect_windows_msix_package("OpenAI.Codex")
        codex_ver = codex_msix_ver or _detect_windows_uninstall_version("Codex")
        if codex_ver:
            desktop["codex"] = codex_ver
        codex_rt_ver = _detect_windows_msix_version("OpenAI.CodexPrimaryRuntime")
        if codex_rt_ver:
            desktop["codex_primary_runtime"] = codex_rt_ver
        if codex_msix_root:
            bundled_exe = Path(codex_msix_root) / "app" / "resources" / "codex.exe"
            if bundled_exe.is_file():
                bundled_ver = catalog._probe_binary_version(str(bundled_exe))
                if bundled_ver:
                    desktop["codex_bundled_cli"] = bundled_ver
    else:
        agy_linux_ver = ""
        for opt_dir in (Path("/opt/antigravity"), Path("/opt/Antigravity")):
            agy_linux_ver = (
                _read_pkg_json_version(opt_dir / "resources/app/package.json")
                or _read_asar_pkg_version(opt_dir / "resources/app.asar")
            )
            if agy_linux_ver:
                break
        agy_linux_ver = agy_linux_ver or _detect_linux_dpkg_version("antigravity")
        if agy_linux_ver:
            desktop["antigravity"] = agy_linux_ver
        dsh_linux_ver = ""
        for opt_dir in (Path("/opt/DeepSeek Harness"), Path("/opt/dsh-desk")):
            dsh_linux_ver = (
                _read_pkg_json_version(opt_dir / "resources/app/package.json")
                or _read_asar_pkg_version(opt_dir / "resources/app.asar")
            )
            if dsh_linux_ver:
                break
        dsh_linux_ver = dsh_linux_ver or _detect_linux_dpkg_version("deepseek-harness") or _detect_linux_dpkg_version("dsh-desk")
        if dsh_linux_ver:
            desktop["dsh"] = dsh_linux_ver
        oc_linux_ver = _detect_linux_dpkg_version("opencode")
        if oc_linux_ver:
            desktop["opencode"] = oc_linux_ver
        ide_srv_ver = _detect_server_bin_version(home / ".antigravity-ide-server/bin")
        if ide_srv_ver:
            desktop["antigravity_ide_server"] = ide_srv_ver
        agy_srv_ver = _detect_server_bin_version(home / ".antigravity-server/bin")
        if agy_srv_ver:
            desktop["antigravity_server"] = agy_srv_ver
        cc_ver = _detect_linux_dpkg_version("cc-switch")
        if cc_ver:
            desktop["cc_switch"] = cc_ver

    extensions: dict[str, list[dict[str, str]]] = {}
    ext_roots = (
        ("vscode", home / ".vscode/extensions"),
        ("vscode_server", home / ".vscode-server/extensions"),
        ("antigravity_ide", home / ".antigravity-ide/extensions"),
        ("antigravity_ide_server", home / ".antigravity-ide-server/extensions"),
        ("antigravity", home / ".antigravity/extensions"),
        ("antigravity_server", home / ".antigravity-server/extensions"),
    )
    best_by_host_client: dict[tuple[str, str], tuple[tuple[tuple[int, ...], int, str, tuple[int, ...]] | None, dict[str, str]]] = {}
    for host, root in ext_roots:
        if not root.is_dir() or not core.is_safe_local_path(root):
            continue
        registry = _extension_registry(root)
        obsolete: dict[str, Any] = {}
        obs_path = root / ".obsolete"
        if obs_path.is_file() and core.is_safe_local_path(obs_path):
            try:
                loaded_obs = json.loads(core.read_bounded_bytes(obs_path, 512 * 1024).decode("utf-8-sig"))
                if isinstance(loaded_obs, dict):
                    obsolete = loaded_obs
            except (OSError, ValueError):
                obsolete = {}
        try:
            for child in sorted(root.iterdir()):
                if not child.is_dir() or obsolete.get(child.name):
                    continue
                low = child.name.casefold()
                for client, ext_id in VSIX_EXTENSION_IDS.items():
                    prefix = ext_id.casefold() + "-"
                    if low.startswith(prefix):
                        item = registry.get(ext_id.casefold(), {})
                        if item.get("relativeLocation") and item["relativeLocation"] != child.name:
                            continue
                        ver = _read_pkg_json_version(child / "package.json") or child.name[len(prefix) :]
                        if item.get("version") and item["version"] != ver:
                            continue
                        meta = item.get("metadata")
                        target = meta.get("targetPlatform") if isinstance(meta, dict) else ""
                        if not target or target in ("undefined", "universal"):
                            os_name = "win32" if os.name == "nt" else "linux"
                            arch = "arm64" if platform.machine().lower() in ("aarch64", "arm64") else "x64"
                            target = f"{os_name}-{arch}"
                        rec = {"host": host, "extension": ext_id, "version": ver, "target_platform": target}
                        vkey = _parse_version_key(ver)
                        pair = (host, client)
                        prev = best_by_host_client.get(pair)
                        if prev is None or (vkey is not None and (prev[0] is None or vkey > prev[0])):
                            best_by_host_client[pair] = (vkey, rec)
        except OSError:
            continue
    for (_host, client), (_vkey, rec) in best_by_host_client.items():
        extensions.setdefault(client, []).append(rec)

    return {"desktop_apps": desktop, "extensions": extensions}


def _run_help_text(exe: str, extra_args: tuple[str, ...]) -> str:
    try:
        proc = subprocess.run(
            [exe, *extra_args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        return ((proc.stdout or "") + "\n" + (proc.stderr or ""))[:131072]
    except (OSError, subprocess.SubprocessError):
        return ""


def _probe_codex_feature_stages(exe: str | None) -> dict[str, set[str]]:
    """只读解析 `codex features list` 获取 deprecated 与 removed 标志集合，未安装或解析失败时使用静态基线。"""
    deprecated = set(_CODEX_STATIC_DEPRECATED_FEATURES)
    removed = set(_CODEX_STATIC_REMOVED_FEATURES)
    if not exe:
        return {"deprecated": deprecated, "removed": removed}
    raw = _run_help_text(exe, ("features", "list"))
    for line in raw.splitlines():
        parts = [p.strip() for p in line.split("\t")]
        if len(parts) >= 3 and parts[1] in ("deprecated", "removed"):
            name, stage = parts[0], parts[1]
        else:
            m = _CODEX_FEATURE_LINE_RE.match(line.strip())
            if not m or m.group(2) not in ("deprecated", "removed"):
                continue
            name, stage = m.group(1), m.group(2)
        if stage == "deprecated":
            deprecated.add(name)
        elif stage == "removed":
            removed.add(name)
    return {"deprecated": deprecated, "removed": removed}


def _detect_deprecated_flags_in_help(help_txt: str, monitored: tuple[str, ...]) -> list[dict[str, Any]]:
    """在命令行 --help 文本中识别被上游标记为 Deprecated 的受监控参数段落。"""
    if not help_txt or not monitored:
        return []
    monitored_set = set(monitored)
    blocks: list[tuple[list[str], list[str]]] = []
    cur_flags: list[str] = []
    cur_lines: list[str] = []
    for raw_line in help_txt.splitlines():
        m_opt = _HELP_OPT_HEADER_RE.match(raw_line)
        if m_opt:
            if cur_flags:
                blocks.append((cur_flags, cur_lines))
            cur_flags = list(dict.fromkeys(_HELP_FLAG_TOKEN_RE.findall(m_opt.group(1))))
            cur_lines = [m_opt.group(2).strip()] if m_opt.group(2).strip() else []
            continue
        if cur_flags:
            if raw_line and not raw_line.startswith(" "):
                blocks.append((cur_flags, cur_lines))
                cur_flags = []
                cur_lines = []
            elif raw_line.strip():
                cur_lines.append(raw_line.strip())
    if cur_flags:
        blocks.append((cur_flags, cur_lines))

    seen_keys: set[tuple[str, ...]] = set()
    found: list[dict[str, Any]] = []
    for flist, desc_lines in blocks:
        matched = [f for f in flist if f in monitored_set]
        if not matched:
            continue
        joined = re.sub(r"\s+", " ", " ".join(desc_lines)).strip()
        if not re.search(r"\bdeprecated\b", joined, re.I):
            continue
        key = tuple(matched)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        found.append({"flags": matched, "detail": joined[:240]})
    return found


def _help_has_token(help_txt: str, token: str) -> bool:
    """按独立命令行标志边界匹配 --help 文本，避免 --mode 被 --model 子串误命中。"""
    if not help_txt or not token:
        return False
    return bool(re.search(rf"(?<![A-Za-z0-9_-]){re.escape(token)}(?![A-Za-z0-9_-])", help_txt))


def audit_client_adaptation(
    repo: Path,
    fleet: dict[str, Any],
    profile: dict[str, Any],
    *,
    help_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """核查五客户端更新后的命令行参数兼容性与新特性适配信号。"""
    baselines = (profile.get("client_capability_baselines") or {}).get("clients") or {}
    guide_path = repo / "docs" / "workflow-guide.md"
    guide_text = guide_path.read_text(encoding="utf-8-sig") if guide_path.is_file() else ""
    canon_to_base = {
        "agy": "antigravity",
        "codex": "codex",
        "claude": "claude",
        "dsh": "dsh",
        "opencode": "opencode",
    }

    per_client: dict[str, Any] = {}
    breaking_changes: list[dict[str, Any]] = []
    new_signals: list[dict[str, Any]] = []
    deprecated_signals: list[dict[str, Any]] = []
    sys_name = _detect_system_name()
    use_wsl_baseline = sys_name in ("wsl", "linux") or (os.name != "nt" and sys_name != "windows")

    for canon, bname in canon_to_base.items():
        cinfo = (fleet.get("clients") or {}).get(canon, {})
        base = baselines.get(bname) or {}
        help_txt = ""
        if help_overrides is not None:
            help_txt = help_overrides.get(canon, "")
        elif cinfo.get("installed") and cinfo.get("cli_path"):
            exe = str(cinfo["cli_path"])
            help_txt = _run_help_text(exe, ("--help",))
            if canon == "codex":
                help_txt += "\n" + _run_help_text(exe, ("exec", "--help"))
            elif canon == "dsh":
                help_txt += "\n" + _run_help_text(exe, ("--profile", "headless", "--help"))
            elif canon == "opencode":
                help_txt += "\n" + _run_help_text(exe, ("run", "--help"))

        missing_required: list[str] = []
        client_deprecated: list[dict[str, Any]] = []
        if help_txt:
            for alt_group in REQUIRED_CLI_FLAGS.get(canon, ()):
                if not any(_help_has_token(help_txt, flag) for flag in alt_group):
                    missing_required.append(" / ".join(alt_group))
            if missing_required:
                breaking_changes.append({"client": bname, "missing_flags": missing_required})
            client_deprecated = _detect_deprecated_flags_in_help(help_txt, MONITORED_CLI_FLAGS.get(canon, ()))
            if client_deprecated:
                deprecated_signals.append({"client": bname, "deprecated_flags": client_deprecated})

        known = (
            set(base.get("adapted_hook_events") or [])
            | set(base.get("adapted_native_modes") or [])
            | set((base.get("deferred_or_excluded_capabilities") or {}).keys())
            | {fl for grp in REQUIRED_CLI_FLAGS.get(canon, ()) for fl in grp}
        )
        watch_pool = list(dict.fromkeys([*(base.get("probe_watch_signals") or []), *BUILTIN_WATCH_SIGNALS.get(canon, ())]))
        detected_new: list[str] = []
        if help_txt:
            for sig in watch_pool:
                if _help_has_token(help_txt, sig) and sig not in known:
                    detected_new.append(sig)
            if detected_new:
                new_signals.append({"client": bname, "signals": detected_new})

        documented_cmds = (base.get("documented_commands") or {}).get("cli") or []
        missing_in_guide = [cmd for cmd in documented_cmds if (not guide_text) or (cmd not in guide_text)]

        wsl_tested_ver = str(base.get("tested_wsl_cli_version") or "").strip()
        tested_baseline_ver = (
            wsl_tested_ver
            if (use_wsl_baseline and wsl_tested_ver)
            else str(base.get("tested_cli_version") or "")
        )

        per_client[bname] = {
            "cli_inspected": bool(help_txt),
            "installed_version": cinfo.get("cli_version") or "",
            "tested_baseline_version": tested_baseline_ver,
            "missing_required_flags": missing_required,
            "deprecated_flags": client_deprecated,
            "new_capability_signals": detected_new,
            "adapted_hook_events": base.get("adapted_hook_events") or [],
            "missing_guide_highlights": missing_in_guide,
        }

    return {
        "ok": len(breaking_changes) == 0,
        "breaking_flag_changes": breaking_changes,
        "deprecated_flag_signals": deprecated_signals,
        "new_capability_signals": new_signals,
        "clients": per_client,
    }


def build_llm_recommendations(
    fleet: dict[str, Any],
    profile: dict[str, Any],
    *,
    offline: bool = False,
) -> dict[str, Any]:
    """汇总本机目录、CC Switch 卡片与官方模型文档，生成待用户审定的模型更新建议。"""
    matrix_models = (profile.get("subscription_matrix") or {}).get("models") or {}
    matrix_by_lower = {
        str(k).strip().casefold(): v
        for k, v in matrix_models.items()
        if isinstance(v, dict)
    }
    known_slugs = {k.casefold() for k in matrix_models}
    for m_cfg in matrix_models.values():
        if isinstance(m_cfg, dict) and m_cfg.get("served_version"):
            known_slugs.add(str(m_cfg["served_version"]).casefold())
    for c_rules in (profile.get("client_catalog_rules") or {}).values():
        if isinstance(c_rules, dict):
            for bm in c_rules.get("builtin_models") or []:
                if isinstance(bm, dict):
                    if bm.get("slug"):
                        known_slugs.add(str(bm["slug"]).casefold())
                    if bm.get("served_version"):
                        known_slugs.add(str(bm["served_version"]).casefold())

    retiring_res = [
        re.compile(pat, re.I)
        for pat in ((profile.get("excluded_or_retiring") or {}).get("agy_retiring_patterns") or [])
        if isinstance(pat, str)
    ]
    agy_blocked_tokens = tuple(
        str(t).strip().casefold()
        for t in (((profile.get("client_catalog_rules") or {}).get("agy") or {}).get("blocked_auto_tokens") or [])
        if str(t).strip()
    )
    agy_api_override = bool((((fleet.get("clients") or {}).get("agy")) or {}).get("api_override_active"))

    def _is_known_slug(canon_or_src: str, raw_slug: str) -> bool:
        low = raw_slug.casefold()
        if low in known_slugs:
            return True
        if canon_or_src == "opencode" and "/" in low:
            tail = low.split("/", 1)[1]
            if tail in known_slugs:
                return True
        if canon_or_src in ("agy", "antigravity"):
            stripped = _AGY_EFFORT_SUFFIX_RE.sub("", low)
            if stripped in known_slugs:
                return True
        return False

    unregistered_local: list[dict[str, str]] = []
    retiring_detected: list[dict[str, str]] = []
    context_window_drifts: list[dict[str, Any]] = []
    seen_window_drifts: set[tuple[str, str]] = set()
    for canon, cinfo in (fleet.get("clients") or {}).items():
        skip_unregistered = (canon == "agy" and agy_api_override)
        for m in cinfo.get("models") or []:
            slug = str(m.get("slug") or "").strip()
            src = str(m.get("source") or "")
            if not slug:
                continue
            if not skip_unregistered and src in ("local_catalog", "provider_card", "client_config") and not _is_known_slug(canon, slug):
                unregistered_local.append({"client": canon, "slug": slug, "source": src})
            if any(rx.search(slug) for rx in retiring_res):
                retiring_detected.append({"client": canon, "slug": slug, "source": src})
            if not skip_unregistered and src == "local_catalog":
                cat_def = m.get("context_window") if (type(m.get("context_window")) is int and m.get("context_window") > 0) else None
                cat_max_raw = m.get("max_context_window")
                cat_max = cat_max_raw if (type(cat_max_raw) is int and cat_max_raw > 0) else None
                if cat_def is not None or cat_max is not None:
                    low_slug = slug.casefold()
                    meta = matrix_by_lower.get(low_slug)
                    if isinstance(meta, dict) and catalog.model_supports_client(meta, canon):
                        prof_max_raw = meta.get("context_window")
                        prof_max = prof_max_raw if (type(prof_max_raw) is int and prof_max_raw > 0) else None
                        prof_def_raw = meta.get("catalog_default_context_window")
                        prof_def = prof_def_raw if (type(prof_def_raw) is int and prof_def_raw > 0) else prof_max
                        if (
                            (cat_def is not None and prof_def is not None and cat_def != prof_def)
                            or (cat_max is not None and prof_max is not None and cat_max != prof_max)
                        ) and (canon, low_slug) not in seen_window_drifts:
                            seen_window_drifts.add((canon, low_slug))
                            context_window_drifts.append({
                                "client": canon,
                                "slug": slug,
                                "profile_default_window": prof_def,
                                "catalog_default_window": cat_def,
                                "profile_max_window": prof_max,
                                "catalog_max_window": cat_max,
                            })

    online_checks: dict[str, Any] = {}
    online_candidates: list[dict[str, str]] = []
    ref_sources = (profile.get("capability_ledger") or {}).get("reference_sources") or {}
    excluded_vendors = (profile.get("excluded_or_retiring") or {}).get("excluded_vendors") or []
    claude_native_excluded = any(
        isinstance(item, dict)
        and str(item.get("vendor") or "") == "anthropic_native_claude"
        and str(item.get("status") or "").startswith("excluded")
        for item in excluded_vendors
    )

    if offline:
        for k, url in ref_sources.items():
            if k == "claude" and claude_native_excluded:
                online_checks[k] = {"status": "excluded_by_policy", "url": url, "new_candidates": []}
            else:
                online_checks[k] = {"status": "offline_skipped", "url": url, "new_candidates": []}
    else:
        def _probe_doc(item: tuple[str, str]) -> tuple[str, dict[str, Any]]:
            k, url = item
            if k == "claude" and claude_native_excluded:
                return k, {"status": "excluded_by_policy", "url": url, "new_candidates": []}
            body, err = _fetch_url_text(url)
            if body is None:
                return k, {"status": "unavailable", "error": err, "url": url, "new_candidates": []}
            rx = _LLM_CANDIDATE_PATTERNS.get(k)
            found: list[str] = []
            if rx is not None:
                noise = (
                    "-block", "-texture", "-retirement", "-quickstart", "-in", "-in-google", "-and-",
                    "-launch", "-release", "-guide", "-changelog", "-overview", "-migration", "-pricing", "-update",
                )
                for m in rx.findall(body):
                    low = m.casefold()
                    if any(low.endswith(suf) or suf in low for suf in noise):
                        continue
                    if any(r.search(m) for r in retiring_res):
                        continue
                    if k == "antigravity" and agy_blocked_tokens:
                        parts_set = set(re.split(r"[-_.]+", low))
                        if any(tok in parts_set for tok in agy_blocked_tokens):
                            continue
                    if not _is_known_slug(k, m) and low not in {x.casefold() for x in found}:
                        found.append(m)
            return k, {"status": "reachable", "url": url, "new_candidates": sorted(found)[:12]}

        with ThreadPoolExecutor(max_workers=5) as pool:
            for k, rec in pool.map(_probe_doc, ref_sources.items()):
                online_checks[k] = rec
                for cand in rec.get("new_candidates") or []:
                    online_candidates.append({"source": k, "slug": cand})

    proposals: list[dict[str, Any]] = []
    if unregistered_local:
        proposals.append({
            "kind": "register_local_models",
            "requires_user_approval": True,
            "summary": f"本机目录或供应商卡片发现 {len(unregistered_local)} 个未登记进 fleet_profile.json 的型号，建议审定后按需收录。",
            "items": unregistered_local[:12],
        })
    if retiring_detected:
        proposals.append({
            "kind": "retire_legacy_models",
            "requires_user_approval": True,
            "summary": f"检测到 {len(retiring_detected)} 个命中退役模式的型号，建议切换至现役主力型号。",
            "items": retiring_detected,
        })
    if online_candidates:
        proposals.append({
            "kind": "review_online_model_docs",
            "requires_user_approval": True,
            "summary": f"官方模型文档中发现 {len(online_candidates)} 个未收录候选型号，须结合本机实际目录核实后再决定是否更新推荐配置表。",
            "items": online_candidates[:16],
        })
    if context_window_drifts:
        proposals.append({
            "kind": "sync_model_context_windows",
            "requires_user_approval": True,
            "summary": f"本机目录检测到 {len(context_window_drifts)} 个已登记型号的官方上下文窗口与 fleet_profile.json 存在差异，建议审定后按需同步。",
            "items": context_window_drifts,
        })

    return {
        "requires_user_approval": True,
        "agy_api_override_filtered": agy_api_override,
        "unregistered_local_models": unregistered_local,
        "retiring_models_detected": retiring_detected,
        "context_window_drifts": context_window_drifts,
        "online_source_checks": online_checks,
        "recommended_profile_updates": proposals,
    }


def _parse_token_count(raw: Any) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw if raw > 0 else None
    text = str(raw).strip().replace("_", "")
    if not text:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kKmM])?", text)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit == "k":
        val *= 1000
    elif unit == "m":
        val *= 1000000
    out = int(val)
    return out if out > 0 else None


def _parse_compaction_buffer_ratio(raw: Any, context_window: int = 1050000) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        if raw <= 0:
            return 0.0
        return float(raw) if raw < 1.0 else (float(raw) / max(1, context_window))
    text = str(raw).strip()
    if not text:
        return None
    if text.endswith("%"):
        try:
            return float(text[:-1].strip()) / 100.0
        except ValueError:
            return None
    tok = _parse_token_count(text)
    if tok is not None:
        return tok / max(1, context_window)
    return None


def _audit_claude_agent_config(
    cc_info: dict[str, Any],
    profile: dict[str, Any],
    native: dict[str, Any],
    peer_envs: list[dict[str, Any]] | None,
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    """核查 Claude Code 与 CC Switch 卡片参数、输出上限、模型槽位与双侧一致性。"""
    card_tuning = cc_info.get("active_card_tuning") if isinstance(cc_info.get("active_card_tuning"), dict) else {}
    set_tuning = cc_info.get("claude_settings_tuning") if isinstance(cc_info.get("claude_settings_tuning"), dict) else {}
    proxy_active = "claude" in (cc_info.get("proxy_takeover") or [])
    set_has_provider = bool(str(set_tuning.get("model") or "").strip() or str(set_tuning.get("base_url") or "").strip())
    same_provider = (
        str(set_tuning.get("base_url") or "").strip().casefold()
        == str(card_tuning.get("base_url") or "").strip().casefold()
        and bool(str(set_tuning.get("base_url") or "").strip())
    )
    if proxy_active:
        tuning: dict[str, Any] = dict(card_tuning)
        for k, v in set_tuning.items():
            if not tuning.get(k) and v:
                tuning[k] = v
    elif set_has_provider:
        tuning = dict(set_tuning)
        if same_provider:
            for k, v in card_tuning.items():
                if isinstance(v, dict):
                    merged_sub = dict(tuning.get(k)) if isinstance(tuning.get(k), dict) else {}
                    for sk, sv in v.items():
                        if sv and not merged_sub.get(sk):
                            merged_sub[sk] = sv
                    if merged_sub:
                        tuning[k] = merged_sub
                elif v and not tuning.get(k):
                    tuning[k] = v
    else:
        tuning = dict(card_tuning)
    if not tuning.get("settings_effort_level") and set_tuning.get("settings_effort_level"):
        tuning["settings_effort_level"] = set_tuning["settings_effort_level"]

    claude_base_ctx = int((native.get("claude") or {}).get("context_window") or 1048576)
    claude_rec_compact = int((native.get("claude") or {}).get("auto_compact_window") or 786432)
    claude_max_ctx = _parse_token_count(tuning.get("max_context_tokens")) or claude_base_ctx
    claude_compact = _parse_token_count(tuning.get("auto_compact_window"))
    base_url = str(tuning.get("base_url") or "").strip()
    claude_model = str(tuning.get("model") or cc_info.get("effective_model") or cc_info.get("active_model") or "").strip()
    is_deepseek = "deepseek" in base_url.casefold() or "deepseek" in claude_model.casefold()
    excluded_vendors = (profile.get("excluded_or_retiring") or {}).get("excluded_vendors") or []
    native_claude_excluded = any(
        isinstance(it, dict)
        and str(it.get("vendor") or "") == "anthropic_native_claude"
        and str(it.get("status") or "").startswith("excluded")
        for it in excluded_vendors
    )
    if native_claude_excluded and (claude_model or base_url) and (not base_url or "api.anthropic.com" in base_url.casefold()):
        warnings.append({
            "client": "claude",
            "code": "claude_native_endpoint_fallback_risk",
            "detail": "策略已排除原生 Anthropic 端点，但当前 Claude Code 未绑定第三方 ANTHROPIC_BASE_URL 或仍指向 api.anthropic.com。",
            "recommended": {"ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic"},
        })

    if claude_compact is not None and claude_compact > int(claude_max_ctx * 0.85):
        warnings.append({
            "client": "claude",
            "code": "claude_auto_compact_headroom_low",
            "detail": (
                f"Claude Code 自动压缩窗口为 {claude_compact}（占总窗口 {claude_max_ctx} 的 "
                f"{claude_compact / claude_max_ctx:.1%}），余量不足 15%，易在压缩前触及上下文上限。"
            ),
            "recommended": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": str(claude_rec_compact)},
        })

    if is_deepseek:
        env_effort = str(tuning.get("effort_level") or "").strip().lower()
        if env_effort != "max":
            cur_eff = env_effort or str(tuning.get("settings_effort_level") or "未设置")
            warnings.append({
                "client": "claude",
                "code": "claude_deepseek_effort_suboptimal",
                "detail": (
                    f"Claude Code 接入 DeepSeek 时未在 env 中设置 CLAUDE_CODE_EFFORT_LEVEL=max（当前：{cur_eff}）；"
                    "DeepSeek 服务端会将 xhigh 向下映射为 high，且 Claude Code 不会跨会话持久化 max。"
                ),
                "recommended": {"CLAUDE_CODE_EFFORT_LEVEL": "max"},
            })
        caps = tuning.get("alias_capabilities") if isinstance(tuning.get("alias_capabilities"), dict) else {}
        has_cap_max = any("max_effort" in str(v).casefold() for v in caps.values())
        if str(tuning.get("always_enable_effort") or "").strip() != "1" and not has_cap_max:
            warnings.append({
                "client": "claude",
                "code": "claude_deepseek_effort_capability_unset",
                "detail": f"Claude Code 使用自定义模型名 {claude_model} 时未设置 CLAUDE_CODE_ALWAYS_ENABLE_EFFORT=1 或能力声明，可能未发送最高推理挡位参数。",
                "recommended": {"CLAUDE_CODE_ALWAYS_ENABLE_EFFORT": "1"},
            })
        ms_efforts = tuning.get("model_settings_efforts") if isinstance(tuning.get("model_settings_efforts"), dict) else {}
        subagent_m = str(tuning.get("subagent_model") or "").strip()
        ms_main_hit = next((v for k, v in ms_efforts.items() if claude_model and k.casefold() == claude_model.casefold()), "")
        ms_sub_hit = next((v for k, v in ms_efforts.items() if subagent_m and k.casefold() == subagent_m.casefold()), "")
        if ms_main_hit and str(ms_main_hit).strip().lower() != "max":
            warnings.append({
                "client": "claude",
                "code": "claude_model_settings_effort_override",
                "detail": f"Claude settings.json 的 modelSettings 将主模型 {claude_model} 挡位设为 {ms_main_hit}，可能覆盖 max 推理强度。",
                "recommended": {"modelSettings": {claude_model: {"effortLevel": "max"}}},
            })
        elif ms_sub_hit and str(ms_sub_hit).strip().lower() == "xhigh":
            warnings.append({
                "client": "claude",
                "code": "claude_model_settings_effort_override",
                "detail": f"Claude settings.json 的 modelSettings 将子代理模型 {subagent_m} 挡位设为 xhigh（DeepSeek 服务端会将 xhigh 向下映射为 high）。",
                "recommended": {"modelSettings": {subagent_m: {"effortLevel": "high"}}},
            })

    is_custom_model = bool(claude_model) and not claude_model.casefold().startswith("claude")
    claude_max_out = _parse_token_count(tuning.get("max_output_tokens"))
    if is_custom_model and (claude_max_out is None or claude_max_out < 64000):
        cur_out_text = claude_max_out if claude_max_out is not None else "未设置"
        if is_deepseek:
            detail_out = (
                f"Claude Code 客户端对自定义模型名 {claude_model} 本地默认发包上限为 32000（当前设置：{cur_out_text}）；"
                "DeepSeek 模型服务端真实最大输出为 393216（384K），虽会对主线程思考请求自动放宽上限，"
                "仍建议设置 CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000（Claude Code 客户端环境变量上限）以防子代理或非思考请求退回 32000 截断。"
            )
        else:
            detail_out = (
                f"Claude Code 对自定义模型名 {claude_model} 默认封顶单次输出 32000（当前设置："
                f"{cur_out_text}），长思维链或多文件输出易截断。"
            )
        warnings.append({
            "client": "claude",
            "code": "claude_custom_model_output_cap_default",
            "detail": detail_out,
            "recommended": {"CLAUDE_CODE_MAX_OUTPUT_TOKENS": "128000"},
        })

    alias_models = tuning.get("alias_models") if isinstance(tuning.get("alias_models"), dict) else {}
    if base_url and "api.anthropic.com" not in base_url.casefold():
        req_alias_keys: tuple[str, ...] = ("fable", "opus", "sonnet", "haiku") if "fable" in alias_models else ("opus", "sonnet", "haiku")
        missing_slots = [k for k in req_alias_keys if not str(alias_models.get(k) or "").strip()]
        if not str(tuning.get("subagent_model") or "").strip():
            missing_slots.append("subagent_model")
        if missing_slots:
            warnings.append({
                "client": "claude",
                "code": "claude_alias_slots_incomplete",
                "detail": f"第三方端点下缺少模型槽位映射：{', '.join(missing_slots)}，对应后台任务或子代理可能失败。",
                "recommended": {"missing_slots": missing_slots},
            })
        if is_deepseek and not proxy_active:
            non_ds_slots: dict[str, str] = {}
            slot_candidates = {
                "model": claude_model,
                "subagent_model": str(tuning.get("subagent_model") or "").strip(),
                **{k: str(alias_models.get(k) or "").strip() for k in ("fable", "opus", "sonnet", "haiku", "small_fast")},
            }
            for sk, sv in slot_candidates.items():
                if sv and not sv.casefold().startswith("deepseek"):
                    non_ds_slots[sk] = sv
            if non_ds_slots:
                warnings.append({
                    "client": "claude",
                    "code": "claude_alias_provider_mismatch",
                    "detail": f"Claude Code 当前锁定 DeepSeek 端点，但槽位 {', '.join(sorted(non_ds_slots))} 指向非 DeepSeek 型号：{non_ds_slots}。",
                    "recommended": {"deepseek_only_slots": sorted(non_ds_slots)},
                })
        if "[1m]" in claude_model.casefold():
            tier_1m_keys: tuple[str, ...] = ("fable", "opus", "sonnet") if "fable" in alias_models else ("opus", "sonnet")
            inconsistent_1m = [
                k for k in tier_1m_keys
                if str(alias_models.get(k) or "").strip() and "[1m]" not in str(alias_models.get(k) or "").casefold()
            ]
            if inconsistent_1m:
                warnings.append({
                    "client": "claude",
                    "code": "claude_1m_suffix_inconsistent",
                    "detail": f"主模型使用 1M 后缀，但槽位 {', '.join(inconsistent_1m)} 未携带 [1m]，切换别名时窗口声明不一致。",
                    "recommended": {"slots": inconsistent_1m},
                })

    if "[1m]" in claude_model.casefold() and "api.anthropic.com" not in base_url.casefold():
        matrix_models = (profile.get("subscription_matrix") or {}).get("models") or {}
        matrix_by_lower = {
            str(mk).strip().casefold(): mv
            for mk, mv in matrix_models.items()
            if isinstance(mv, dict)
        }
        sub_1m_rec: dict[str, str] = {}
        sub_1m_slots: list[str] = []
        for env_key, raw_slot in (
            ("CLAUDE_CODE_SUBAGENT_MODEL", str(tuning.get("subagent_model") or "").strip()),
            ("ANTHROPIC_DEFAULT_HAIKU_MODEL", str(alias_models.get("haiku") or "").strip()),
        ):
            if not raw_slot or "[1m]" in raw_slot.casefold():
                continue
            base_part, sep, eff_part = raw_slot.partition("#")
            base_slot = base_part.strip()
            eff_tail = eff_part.strip()
            if not base_slot or re.search(r"\[[^\[\]]+\]", base_slot):
                continue
            low_base = base_slot.casefold()
            base_meta = matrix_by_lower.get(low_base)
            base_ctx = base_meta.get("context_window") if isinstance(base_meta, dict) else None
            supports_1m = (
                f"{low_base}[1m]" in matrix_by_lower
                or (type(base_ctx) is int and base_ctx >= 1000000)
                or low_base.startswith("deepseek")
            )
            if not supports_1m:
                continue
            sub_1m_slots.append(env_key)
            sub_1m_rec[env_key] = f"{base_slot}[1m]#{eff_tail}" if (sep and eff_tail) else f"{base_slot}[1m]"
        if sub_1m_rec:
            warnings.append({
                "client": "claude",
                "code": "claude_subagent_1m_suffix_missing",
                "detail": (
                    f"主模型 {claude_model} 使用 [1m] 后缀，但子代理槽位 {', '.join(sub_1m_slots)} 未带 [1m]，"
                    "会使原生子代理回落至 200K 窗口并在约 150K–160K 触发自动压缩。"
                ),
                "recommended": sub_1m_rec,
            })

    wsl_claude_tuning: dict[str, Any] = {}
    for pe in peer_envs or []:
        if pe.get("system") == "wsl" and isinstance(pe.get("claude_settings_tuning"), dict):
            wsl_claude_tuning = pe["claude_settings_tuning"]
            break
    if (set_tuning.get("model") or set_tuning.get("base_url")) and (wsl_claude_tuning.get("model") or wsl_claude_tuning.get("base_url")):
        c_diffs: dict[str, dict[str, Any]] = {}
        for fld in ("base_url", "model", "subagent_model", "effort_level", "always_enable_effort", "auto_compact_window", "max_output_tokens"):
            lv = str(set_tuning.get(fld) or "").strip()
            rv = str(wsl_claude_tuning.get(fld) or "").strip()
            if fld in ("base_url", "subagent_model") and (not lv or not rv):
                continue
            cmp_l = lv.casefold().rstrip("/") if fld in ("base_url", "model", "subagent_model", "effort_level") else lv
            cmp_r = rv.casefold().rstrip("/") if fld in ("base_url", "model", "subagent_model", "effort_level") else rv
            if cmp_l != cmp_r:
                c_diffs[fld] = {"local": lv, "wsl": rv}
        l_aliases = set_tuning.get("alias_models") if isinstance(set_tuning.get("alias_models"), dict) else {}
        r_aliases = wsl_claude_tuning.get("alias_models") if isinstance(wsl_claude_tuning.get("alias_models"), dict) else {}
        if l_aliases and r_aliases:
            for ak in ("fable", "opus", "sonnet", "haiku", "small_fast"):
                la = str(l_aliases.get(ak) or "").strip()
                ra = str(r_aliases.get(ak) or "").strip()
                if la.casefold() != ra.casefold():
                    c_diffs[f"alias.{ak}"] = {"local": la, "wsl": ra}
        if c_diffs:
            warnings.append({
                "client": "claude",
                "code": "claude_dual_side_config_mismatch",
                "detail": f"Windows 与 WSL 双侧 Claude settings.json 参数存在差异：{', '.join(sorted(c_diffs.keys()))}。",
                "recommended": c_diffs,
            })

    return {
        "active_card": cc_info.get("active_card") or "",
        "model": claude_model,
        "base_url": base_url,
        "effort_level": tuning.get("effort_level") or "",
        "settings_effort_level": tuning.get("settings_effort_level") or "",
        "always_enable_effort": tuning.get("always_enable_effort") or "",
        "max_context_tokens": claude_max_ctx,
        "auto_compact_window": claude_compact,
        "max_output_tokens": claude_max_out,
        "alias_models": tuning.get("alias_models") or {},
    }


def _audit_codex_agent_config(
    fleet: dict[str, Any],
    cc_info: dict[str, Any],
    native: dict[str, Any],
    local_codex_cfg: dict[str, Any],
    peer_envs: list[dict[str, Any]] | None,
    codex_feature_stages: dict[str, set[str]] | None,
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    """核查 Codex 压缩余量、推理挡位、CC Switch 卡片模型一致性、双侧参数及废弃特性标志。"""
    codex_ctx = local_codex_cfg.get("context_window")
    codex_ac = local_codex_cfg.get("auto_compact_token_limit")
    codex_eff = str(local_codex_cfg.get("reasoning_effort") or "").strip()
    codex_model = str(local_codex_cfg.get("model") or "").strip()
    codex_rec_ac = int((native.get("codex") or {}).get("auto_compact_token_limit") or 650000)

    if local_codex_cfg.get("present") and isinstance(codex_ctx, int) and codex_ctx >= 500000:
        if codex_ac is None:
            warnings.append({
                "client": "codex",
                "code": "codex_auto_compact_limit_unset",
                "detail": f"Codex 总窗口已设为 {codex_ctx}，但未配置 model_auto_compact_token_limit，默认要到约 95% 才触发压缩。",
                "recommended": {"model_auto_compact_token_limit": codex_rec_ac},
            })
        elif isinstance(codex_ac, int) and codex_ac > int(codex_ctx * 0.85):
            warnings.append({
                "client": "codex",
                "code": "codex_auto_compact_headroom_low",
                "detail": f"Codex 自动压缩阈值 {codex_ac} 超过总窗口 {codex_ctx} 的 85%，建议留出更充裕压缩余量。",
                "recommended": {"model_auto_compact_token_limit": codex_rec_ac},
            })

    if codex_eff.lower() in ("persistent", "ultra"):
        warnings.append({
            "client": "codex",
            "code": "codex_persistent_effort_quota_notice",
            "detail": f"Codex 当前默认推理挡位为 {codex_eff}，常规短轮次配额与延迟开销偏高，建议日常默认使用 max。",
            "recommended": {"model_reasoning_effort": "max"},
        })

    cc_codex_model = str(cc_info.get("active_codex_card_model") or "").strip()
    if cc_codex_model and codex_model and cc_codex_model.casefold() != codex_model.casefold():
        warnings.append({
            "client": "codex",
            "code": "ccswitch_codex_card_model_mismatch",
            "detail": (
                f"CC Switch 中 Codex 激活卡片模型为 {cc_codex_model}，与当前 config.toml 中的 {codex_model} 不一致，"
                "在 CC Switch 中重新应用该卡片会导致模型配置回退。"
            ),
            "recommended": {"cc_switch_codex_card_model": codex_model},
        })

    wsl_codex_cfg: dict[str, Any] = {}
    for pe in peer_envs or []:
        if pe.get("system") == "wsl" and isinstance(pe.get("codex_config"), dict):
            wsl_codex_cfg = pe["codex_config"]
            break
    if local_codex_cfg.get("present") and wsl_codex_cfg.get("present"):
        diffs: dict[str, dict[str, Any]] = {}
        for fld in ("model", "reasoning_effort", "context_window", "auto_compact_token_limit"):
            lv = local_codex_cfg.get(fld)
            rv = wsl_codex_cfg.get(fld)
            if lv != rv:
                diffs[fld] = {"local": lv, "wsl": rv}
        if diffs:
            warnings.append({
                "client": "codex",
                "code": "codex_dual_side_config_mismatch",
                "detail": f"Windows 与 WSL 双侧 Codex config.toml 参数存在差异：{', '.join(sorted(diffs.keys()))}。",
                "recommended": diffs,
            })

    feat_stages = codex_feature_stages or {
        "deprecated": set(_CODEX_STATIC_DEPRECATED_FEATURES),
        "removed": set(_CODEX_STATIC_REMOVED_FEATURES),
    }
    deprecated_set = feat_stages.get("deprecated") or set()
    removed_set = feat_stages.get("removed") or set()
    for side_label, cfg_obj in (("local", local_codex_cfg), ("wsl", wsl_codex_cfg)):
        feats = cfg_obj.get("features") if isinstance(cfg_obj, dict) and isinstance(cfg_obj.get("features"), dict) else {}
        if not feats:
            continue
        legacy_hits = {k: _CODEX_LEGACY_FEATURE_ALIASES[k] for k in sorted(feats) if k in _CODEX_LEGACY_FEATURE_ALIASES}
        if legacy_hits:
            warnings.append({
                "client": "codex",
                "code": "codex_legacy_feature_flags",
                "side": side_label,
                "detail": f"Codex ({side_label}) config.toml [features] 仍使用遗留别名：{', '.join(f'{k} -> {v}' for k, v in legacy_hits.items())}。",
                "recommended": {"replace_features": legacy_hits},
            })
        dep_enabled = sorted(k for k, v in feats.items() if v is True and k in deprecated_set)
        if dep_enabled:
            warnings.append({
                "client": "codex",
                "code": "codex_deprecated_features",
                "side": side_label,
                "detail": f"Codex ({side_label}) config.toml [features] 仍启用已废弃标志：{', '.join(dep_enabled)}。",
                "recommended": {"remove_deprecated_features": dep_enabled},
            })
        rem_enabled = sorted(k for k, v in feats.items() if v is True and k in removed_set)
        if rem_enabled:
            warnings.append({
                "client": "codex",
                "code": "codex_removed_features",
                "side": side_label,
                "detail": f"Codex ({side_label}) config.toml [features] 仍启用已移除标志（运行期已静默失效）：{', '.join(rem_enabled)}。",
                "recommended": {"remove_obsolete_features": rem_enabled},
            })

    return {
        "local": local_codex_cfg,
        "wsl": wsl_codex_cfg if wsl_codex_cfg else None,
        "cc_switch_card_model": cc_codex_model or None,
        "cache_client_version": (fleet.get("clients") or {}).get("codex", {}).get("cache_client_version") or None,
        "wsl_cache_client_version": next(
            (
                ((pe.get("clients") or {}).get("codex") or {}).get("cache_client_version")
                for pe in (peer_envs or [])
                if pe.get("system") == "wsl"
            ),
            None,
        ),
    }


def _audit_antigravity_agent_config(
    fleet: dict[str, Any],
    cc_info: dict[str, Any],
    native: dict[str, Any],
    matrix_models: dict[str, Any],
    peer_envs: list[dict[str, Any]] | None,
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    """核查 Antigravity 双态认证、环境变量密钥覆盖与 CC Switch 接管卡片模型一致性。"""
    local_agy_client = (fleet.get("clients") or {}).get("agy") or {}
    agy_auth_mode = str(local_agy_client.get("auth_mode") or "").strip()
    agy_api_override = bool(local_agy_client.get("api_override_active"))
    agy_override_sources = [str(x) for x in (local_agy_client.get("api_override_sources") or []) if str(x).strip()]
    agy_cli_model = str(local_agy_client.get("cli_settings_model") or "").strip()
    cc_agy_model = str(cc_info.get("active_agy_card_model") or "").strip()
    cc_agy_takeover = bool(cc_info.get("agy_takeover_active"))
    if any(src.startswith("env_") for src in agy_override_sources):
        warnings.append({
            "client": "antigravity",
            "code": "agy_env_api_key_override",
            "detail": (
                f"检测到环境变量 API 密钥覆盖（{', '.join(s for s in agy_override_sources if s.startswith('env_'))}），"
                "当前无头会话将优先消耗 API 密钥而非 Google 账号订阅额度；系统已冻结账号模型基线树不被临时目录改写。"
            ),
            "recommended": {"clear_env_for_account_oauth": [s for s in agy_override_sources if s.startswith("env_")]},
        })
    if cc_agy_takeover and cc_agy_model and agy_cli_model and cc_agy_model.casefold() != agy_cli_model.casefold():
        warnings.append({
            "client": "antigravity",
            "code": "ccswitch_agy_card_model_mismatch",
            "detail": f"CC Switch 中 Antigravity 接管卡片模型为 {cc_agy_model}，与 antigravity-cli/settings.json 中的 {agy_cli_model} 不一致。",
            "recommended": {"antigravity_cli_model": cc_agy_model},
        })

    wsl_agy_client: dict[str, Any] = {}
    for pe in peer_envs or []:
        if pe.get("system") == "wsl":
            pe_clients = pe.get("clients") or {}
            if isinstance(pe_clients.get("antigravity"), dict):
                wsl_agy_client = pe_clients["antigravity"]
            break

    agy_models_checked = {
        slug: list((matrix_models.get(slug) or {}).get("supported_efforts") or [])
        for slug in ("gemini-4-neon", "gemini-4-carbon", "gemini-4-hydrogen")
    }
    return {
        "main_model_family": (native.get("antigravity") or {}).get("main_model_family", ""),
        "context_window": int((native.get("antigravity") or {}).get("context_window") or 512000),
        "supported_efforts_declared": agy_models_checked,
        "auth_mode": agy_auth_mode or ("account_oauth" if local_agy_client.get("auth_ready") else "none"),
        "api_override_active": agy_api_override,
        "api_override_sources": agy_override_sources,
        "baseline_model_tree_locked": True,
        "cc_switch_agy_card": cc_info.get("active_agy_card") or None,
        "cc_switch_agy_takeover": cc_agy_takeover,
        "wsl": {
            "auth_mode": str(wsl_agy_client.get("auth_mode") or ""),
            "api_override_active": bool(wsl_agy_client.get("api_override_active")),
            "api_override_sources": list(wsl_agy_client.get("api_override_sources") or []),
        } if wsl_agy_client else None,
    }


def _audit_dsh_agent_config(
    fleet: dict[str, Any],
    native: dict[str, Any],
    local_dsh_prof: dict[str, str],
    peer_envs: list[dict[str, Any]] | None,
    warnings: list[dict[str, Any]],
    dsh_baseline: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """核查 DeepSeek Harness 本侧及 WSL 双侧认证、默认 profile 与 CLI 版本一致性。"""
    local_dsh_client = (fleet.get("clients") or {}).get("dsh") or {}
    local_dsh_auth_mode = str(local_dsh_client.get("auth_mode") or "").strip()
    local_dsh_auth_source = str(local_dsh_client.get("auth_source") or "").strip()
    wsl_dsh_prof: dict[str, Any] = {}
    wsl_dsh_client: dict[str, Any] = {}
    for pe in peer_envs or []:
        if pe.get("system") == "wsl":
            if isinstance(pe.get("dsh_profile"), dict):
                wsl_dsh_prof = pe["dsh_profile"]
            pe_clients = pe.get("clients") or {}
            if isinstance(pe_clients.get("dsh"), dict):
                wsl_dsh_client = pe_clients["dsh"]
            break

    wsl_dsh_installed = bool(wsl_dsh_client.get("installed"))
    if wsl_dsh_installed:
        wsl_dsh_auth_ready = bool(wsl_dsh_client.get("auth_ready"))
        wsl_dsh_auth_mode = str(wsl_dsh_client.get("auth_mode") or "").strip()
        wsl_dsh_auth_source = str(wsl_dsh_client.get("auth_source") or "").strip()
        if not wsl_dsh_auth_ready:
            warnings.append({
                "client": "dsh",
                "code": "dsh_wsl_auth_unready",
                "detail": "WSL 侧已安装 DeepSeek Harness CLI，但未检测到 DEEPSEEK_API_KEY、.credentials.yaml 或有效 profile 配置。",
                "recommended": {"wsl_auth_ready": True},
            })
        local_has_prof = bool(local_dsh_prof.get("provider") or local_dsh_prof.get("model"))
        wsl_has_prof = bool(wsl_dsh_prof.get("provider") or wsl_dsh_prof.get("model"))
        if local_has_prof and not wsl_has_prof:
            warnings.append({
                "client": "dsh",
                "code": "dsh_wsl_profile_unconfigured",
                "detail": (
                    f"Windows 侧 DSH 已通过 {local_dsh_prof.get('source') or 'profile'} 配置默认提供方与模型"
                    f"（{local_dsh_prof.get('provider') or '-'}，{local_dsh_prof.get('model') or '-'}，{local_dsh_prof.get('effort') or '-'}），"
                    "但 WSL 侧 ~/.dsh/profiles/headless/cordis.patch.yml 尚未配置 agent-default-model，跨侧默认模型与推理挡位可能不一致。"
                ),
                "recommended": {
                    "wsl_headless_profile": {
                        "provider": local_dsh_prof.get("provider", ""),
                        "model": local_dsh_prof.get("model", ""),
                        "reasoningEffort": local_dsh_prof.get("effort", ""),
                    }
                },
            })
        elif local_has_prof and wsl_has_prof:
            dsh_diffs: dict[str, dict[str, str]] = {}
            for fld in ("provider", "model", "effort"):
                lv = str(local_dsh_prof.get(fld) or "").strip()
                rv = str(wsl_dsh_prof.get(fld) or "").strip()
                if lv != rv:
                    dsh_diffs[fld] = {"local": lv, "wsl": rv}
            if dsh_diffs:
                warnings.append({
                    "client": "dsh",
                    "code": "dsh_dual_side_profile_mismatch",
                    "detail": f"Windows 与 WSL 双侧 DSH cordis.patch.yml 默认配置存在差异：{', '.join(sorted(dsh_diffs.keys()))}。",
                    "recommended": dsh_diffs,
                })
        if local_dsh_auth_mode and wsl_dsh_auth_mode and local_dsh_auth_mode != wsl_dsh_auth_mode:
            warnings.append({
                "client": "dsh",
                "code": "dsh_dual_side_auth_mode_mismatch",
                "detail": (
                    f"Windows 与 WSL 双侧 DSH 自动认证解析模式不一致（Windows: {local_dsh_auth_mode} / {local_dsh_auth_source or '-'}，"
                    f"WSL: {wsl_dsh_auth_mode} / {wsl_dsh_auth_source or '-'}）；在 WSL 侧调用无头 DSH 时可能命中不同凭据通道。"
                ),
                "recommended": {"local_auth_mode": local_dsh_auth_mode, "wsl_auth_mode": wsl_dsh_auth_mode},
            })
        local_dsh_ver = str(local_dsh_client.get("cli_version") or "").strip()
        wsl_dsh_ver = str(wsl_dsh_client.get("cli_version") or "").strip()
        if local_dsh_ver and wsl_dsh_ver and local_dsh_ver != wsl_dsh_ver:
            win_base = str((dsh_baseline or {}).get("tested_cli_version") or "").strip()
            wsl_base = str((dsh_baseline or {}).get("tested_wsl_cli_version") or "").strip()
            lk = _parse_version_key(local_dsh_ver)
            rk = _parse_version_key(wsl_dsh_ver)
            same_triplet = False
            if lk is not None and rk is not None:
                t_len = max(len(lk[0]), len(rk[0]), 3)
                same_triplet = (lk[0] + (0,) * (t_len - len(lk[0]))) == (rk[0] + (0,) * (t_len - len(rk[0])))
            compat_dual_baseline = bool(
                win_base
                and wsl_base
                and same_triplet
                and compare_versions(local_dsh_ver, win_base) in ("current", "newer_than_release")
                and compare_versions(wsl_dsh_ver, wsl_base) in ("current", "newer_than_release")
            )
            if not compat_dual_baseline:
                warnings.append({
                    "client": "dsh",
                    "code": "dsh_dual_side_version_mismatch",
                    "detail": f"Windows 与 WSL 双侧 DSH CLI 版本不一致（Windows: {local_dsh_ver}，WSL: {wsl_dsh_ver}）。",
                    "recommended": {"local": local_dsh_ver, "wsl": wsl_dsh_ver},
                })

    return {
        "profile": local_dsh_prof,
        "local_auth": {
            "ready": bool(local_dsh_client.get("auth_ready")) if local_dsh_client else None,
            "auth_mode": local_dsh_auth_mode,
            "auth_source": local_dsh_auth_source,
        },
        "wsl": {
            "installed": wsl_dsh_installed,
            "cli_version": str(wsl_dsh_client.get("cli_version") or ""),
            "profile": wsl_dsh_prof,
            "auth_ready": bool(wsl_dsh_client.get("auth_ready")),
            "auth_mode": str(wsl_dsh_client.get("auth_mode") or ""),
            "auth_source": str(wsl_dsh_client.get("auth_source") or ""),
        } if wsl_dsh_installed or wsl_dsh_prof else None,
        "context_window": int((native.get("dsh") or {}).get("context_window") or 1048576),
    }


def _audit_opencode_agent_config(
    fleet: dict[str, Any],
    native: dict[str, Any],
    local_opencode_cfg: dict[str, Any] | None,
    peer_envs: list[dict[str, Any]] | None,
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    """核查 OpenCode opencode.json 的 272K 上下文限流解除状态、自动压缩余量缓冲区与供应商就绪态。"""
    oc_cfg = local_opencode_cfg if isinstance(local_opencode_cfg, dict) else {}
    local_oc_client = (fleet.get("clients") or {}).get("opencode") or {}
    oc_installed = bool(local_oc_client.get("installed"))
    oc_present = bool(oc_cfg.get("present"))

    plugins = [str(p).strip() for p in (oc_cfg.get("plugins") or []) if str(p).strip()]
    cap_plugin_disabled = "-opencode.provider.openai-context-caps" in plugins
    provs = oc_cfg.get("providers") if isinstance(oc_cfg.get("providers"), dict) else {}
    oai_models = ((provs.get("openai") or {}).get("models") or {}) if isinstance(provs.get("openai"), dict) else {}
    astra_entry = oai_models.get("gpt-6.3-astra") if isinstance(oai_models.get("gpt-6.3-astra"), dict) else {}
    astra_lim = astra_entry.get("limit") if isinstance(astra_entry.get("limit"), dict) else {}
    astra_ctx = astra_lim.get("context") if type(astra_lim.get("context")) is int else None
    astra_in = astra_lim.get("input") if type(astra_lim.get("input")) is int else None
    cap_272k_lifted = bool(
        cap_plugin_disabled
        and isinstance(astra_ctx, int)
        and astra_ctx >= 1000000
        and isinstance(astra_in, int)
        and astra_in > 272000
    )

    comp = oc_cfg.get("compaction") if isinstance(oc_cfg.get("compaction"), dict) else {}
    comp_auto = comp.get("auto")
    comp_buf = comp.get("buffer")
    buf_ratio = _parse_compaction_buffer_ratio(comp_buf, astra_ctx or 1050000)

    if oc_present or oc_installed:
        if not cap_272k_lifted:
            warnings.append({
                "client": "opencode",
                "code": "opencode_openai_272k_cap_active",
                "detail": (
                    "OpenCode 尚未在 opencode.json 中禁用内置 272K 上下文上限插件（-opencode.provider.openai-context-caps）"
                    "或未声明 gpt-6.3-astra 的 1.05M/922K 窗口规格。"
                ),
                "recommended": {
                    "plugins": ["-opencode.provider.openai-context-caps"],
                    "gpt-6.3-astra.limit": {"context": 1050000, "input": 922000, "output": 128000},
                },
            })
        if comp_auto is False or buf_ratio is None or buf_ratio < (0.15 - 1e-9):
            warnings.append({
                "client": "opencode",
                "code": "opencode_compaction_headroom_low",
                "detail": (
                    f"OpenCode 自动上下文压缩未启用或余量缓冲区低于 15%（auto={comp_auto!r}, buffer={comp_buf!r}），"
                    "长会话易在压缩前触及输入上限。"
                ),
                "recommended": {"compaction": {"auto": True, "buffer": "15%"}},
            })

    wsl_oc_client: dict[str, Any] = {}
    wsl_oc_cfg: dict[str, Any] = {}
    seen_wsl_oc_codes = {
        str(w.get("code") or "")
        for w in warnings
        if isinstance(w, dict) and str(w.get("client") or "").strip().lower() == "opencode"
    }
    for pe in peer_envs or []:
        if pe.get("system") == "wsl":
            pe_clients = pe.get("clients") or {}
            if isinstance(pe_clients.get("opencode"), dict):
                wsl_oc_client = pe_clients["opencode"]
            if isinstance(pe.get("opencode_config"), dict):
                wsl_oc_cfg = pe["opencode_config"]
            raw_pe_warnings = pe.get("agent_config_warnings")
            if not isinstance(raw_pe_warnings, list):
                pe_cfg_audit = pe.get("agent_config_audit")
                raw_pe_warnings = pe_cfg_audit.get("warnings") if isinstance(pe_cfg_audit, dict) else []
            if isinstance(raw_pe_warnings, list):
                for w in raw_pe_warnings:
                    if not isinstance(w, dict) or str(w.get("client") or "").strip().lower() != "opencode":
                        continue
                    raw_code = str(w.get("code") or "").strip() or "opencode_warning"
                    prefixed_code = raw_code if raw_code.startswith("wsl:") else f"wsl:{raw_code}"
                    if prefixed_code in seen_wsl_oc_codes:
                        continue
                    seen_wsl_oc_codes.add(prefixed_code)
                    raw_detail = str(w.get("detail") or "").strip()
                    detail_text = (
                        raw_detail
                        if (not raw_detail or raw_detail.lower().startswith("wsl"))
                        else f"WSL: {raw_detail}"
                    )
                    warnings.append({
                        **w,
                        "client": "opencode",
                        "side": "wsl",
                        "code": prefixed_code,
                        "detail": detail_text,
                    })
            break

    return {
        "present": oc_present,
        "installed": oc_installed,
        "auth_ready": bool(local_oc_client.get("auth_ready")) if local_oc_client else None,
        "ready_providers": list(local_oc_client.get("ready_providers") or []),
        "openai_272k_cap_lifted": cap_272k_lifted,
        "astra_context_limit": astra_ctx,
        "astra_input_limit": astra_in,
        "compaction": comp,
        "subagent_depth": oc_cfg.get("subagent_depth"),
        "context_window": int((native.get("opencode") or {}).get("context_window") or 1050000),
        "wsl": {
            "installed": bool(wsl_oc_client.get("installed")),
            "cli_version": str(wsl_oc_client.get("cli_version") or ""),
            "config_present": bool(wsl_oc_cfg.get("present")),
        } if (wsl_oc_client or wsl_oc_cfg) else None,
    }


def audit_agent_configs(
    fleet: dict[str, Any],
    cc_info: dict[str, Any],
    profile: dict[str, Any],
    *,
    local_codex_cfg: dict[str, Any],
    local_dsh_prof: dict[str, str],
    local_opencode_cfg: dict[str, Any] | None = None,
    peer_envs: list[dict[str, Any]] | None = None,
    codex_feature_stages: dict[str, set[str]] | None = None,
) -> dict[str, Any]:
    """纯只读核查五客户端模型、推理挡位与上下文压缩参数合理性（绝不改写任何外部配置文件）。"""
    warnings: list[dict[str, Any]] = []
    native = profile.get("native_agent_profiles") or {}
    matrix_models = (profile.get("subscription_matrix") or {}).get("models") or {}

    claude_report = _audit_claude_agent_config(cc_info, profile, native, peer_envs, warnings)
    codex_report = _audit_codex_agent_config(
        fleet, cc_info, native, local_codex_cfg, peer_envs, codex_feature_stages, warnings
    )
    agy_report = _audit_antigravity_agent_config(fleet, cc_info, native, matrix_models, peer_envs, warnings)
    dsh_baseline = ((profile.get("client_capability_baselines") or {}).get("clients") or {}).get("dsh") or {}
    dsh_report = _audit_dsh_agent_config(
        fleet, native, local_dsh_prof, peer_envs, warnings, dsh_baseline=dsh_baseline
    )
    opencode_report = _audit_opencode_agent_config(fleet, native, local_opencode_cfg, peer_envs, warnings)

    return {
        "ok": len(warnings) == 0,
        "warning_count": len(warnings),
        "warnings": warnings,
        "clients": {
            "antigravity": agy_report,
            "codex": codex_report,
            "claude": claude_report,
            "dsh": dsh_report,
            "opencode": opencode_report,
        },
    }


def _extract_trailing_json_dict(stdout_text: str) -> dict[str, Any] | None:
    return core.extract_trailing_json_object(stdout_text)


_WSL_SECRET_TOKEN_RE = re.compile(
    r"\b(?:sk-(?:proj-|ant-)?[A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z_-]{16,}|AKIA[0-9A-Z]{16}"
    r"|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|glpat-[A-Za-z0-9_-]{12,}"
    r"|hf_[A-Za-z0-9]{12,}|xox[baprs]-[A-Za-z0-9-]{12,}|ya29\.[0-9A-Za-z_-]{12,}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}"
    r"|Bearer\s+[A-Za-z0-9._~+/=-]{12,})\b"
)


def redact_secret_tokens(text: str) -> str:
    """仅遮蔽错误摘要中的密钥令牌（保留本机路径与排障上下文）。"""
    return _WSL_SECRET_TOKEN_RE.sub("<REDACTED>", text or "")


def _scan_wsl_peer(repo: Path, *, app: str, runtime_only: bool, no_zotero: bool) -> dict[str, Any] | None:
    if os.name != "nt" or not shutil.which("wsl"):
        return None
    resolved_repo = repo.resolve()
    expanded = deploy.expand_apps(app)
    norm_app = "all" if tuple(expanded) == deploy.ALL_CLIENTS else ",".join(expanded)
    try:
        proc = subprocess.run(
            ["wsl", "--cd", str(resolved_repo), "-e", "bash", "./install.sh", "--full-scan", "--offline",
             "--local-only", "--app", norm_app, *(["--runtime-only"] if runtime_only else []),
             *(["--no-zotero"] if no_zotero else [])],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
            check=False,
        )
        parsed = _extract_trailing_json_dict(proc.stdout)
        if proc.returncode != 0 or parsed is None:
            raw_err = (proc.stderr or proc.stdout or "wsl_scan_failed").strip()[:4096]
            return {"system": "wsl", "ok": False, "error": redact_secret_tokens(raw_err)[:240]}
        if parsed.get("environments"):
            env0 = parsed["environments"][0]
            env0["upgrade_audit_summary"] = (parsed.get("upgrade_audit") or {}).get("summary")
            peer_adapt = parsed.get("adaptation_audit") or {}
            env0["adaptation_ok"] = peer_adapt.get("ok", True)
            env0["breaking_flag_changes"] = peer_adapt.get("breaking_flag_changes") or []
            env0["deprecated_flag_signals"] = peer_adapt.get("deprecated_flag_signals") or []
            env0["new_capability_signals"] = peer_adapt.get("new_capability_signals") or []
            peer_agent_cfg = parsed.get("agent_config_audit") or {}
            env0["agent_config_warnings"] = peer_agent_cfg.get("warnings") or []
            return env0
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"system": "wsl", "ok": False, "error": type(exc).__name__}
    return None


def _build_side_cc_switch_audit(
    cc_info: dict[str, Any],
    *,
    system: str,
    installed_version: str,
    latest_version: str | None,
    version_status: str,
    tested_schema_version: int | None,
    codex_model: str = "",
) -> dict[str, Any]:
    side_warnings: list[dict[str, Any]] = [
        ({**w, "system": system} if "system" not in w else dict(w))
        if isinstance(w, dict)
        else {"system": system, "code": "ccswitch_warning", "detail": str(w)}
        for w in (cc_info.get("warnings") or [])
    ]
    schema_ver = cc_info.get("schema_version")
    if (
        cc_info.get("db_present")
        and isinstance(schema_ver, int)
        and isinstance(tested_schema_version, int)
        and schema_ver != tested_schema_version
    ):
        side_warnings.append({
            "system": system,
            "code": "ccswitch_schema_version_drift",
            "detail": f"{system} 侧 CC Switch 数据库 schema_version={schema_ver} 与已测试基线 {tested_schema_version} 不一致。",
        })
    cc_codex_model = str(cc_info.get("active_codex_card_model") or "").strip()
    if cc_codex_model and codex_model and cc_codex_model.casefold() != codex_model.casefold():
        side_warnings.append({
            "system": system,
            "client": "codex",
            "code": "ccswitch_codex_card_model_mismatch",
            "detail": f"{system} 侧 CC Switch 中 Codex 激活卡片模型为 {cc_codex_model}，与 config.toml 中的 {codex_model} 不一致。",
            "recommended": {"cc_switch_codex_card_model": codex_model},
        })
    claude_takeover = "claude" in (cc_info.get("proxy_takeover") or [])
    if cc_info.get("db_present") and cc_info.get("active_card") and not claude_takeover:
        card_t = cc_info.get("active_card_tuning") if isinstance(cc_info.get("active_card_tuning"), dict) else {}
        set_t = cc_info.get("claude_settings_tuning") if isinstance(cc_info.get("claude_settings_tuning"), dict) else {}
        drift_fields: list[str] = []
        for fld in ("model", "effort_level", "auto_compact_window", "max_output_tokens"):
            sv = str(set_t.get(fld) or "").strip()
            cv = str(card_t.get(fld) or "").strip()
            if not sv:
                continue
            cmp_s = sv.casefold() if fld in ("model", "effort_level") else sv
            cmp_c = cv.casefold() if fld in ("model", "effort_level") else cv
            if cmp_s != cmp_c:
                drift_fields.append(fld)
        if drift_fields:
            side_warnings.append({
                "system": system,
                "client": "claude",
                "code": "ccswitch_claude_card_settings_drift",
                "detail": (
                    f"{system} 侧实效 ~/.claude/settings.json 与 CC Switch 激活卡片 {cc_info['active_card']} "
                    f"在 {', '.join(drift_fields)} 上存在差异；重新应用卡片前建议同步卡片参数以免被旧快照覆盖。"
                ),
                "recommended": {"fields": drift_fields},
            })
    cards_by_app = cc_info.get("cards_by_app") if isinstance(cc_info.get("cards_by_app"), dict) else {}
    return {
        "system": system,
        "db_present": bool(cc_info.get("db_present")),
        "installed_version": installed_version,
        "latest_version": latest_version,
        "version_status": version_status,
        "schema_version": schema_ver,
        "tested_schema_version": tested_schema_version,
        "active_claude_card": cc_info.get("active_card", ""),
        "active_claude_model": cc_info.get("active_model", ""),
        "settings_model": cc_info.get("settings_model", ""),
        "active_codex_card": cc_info.get("active_codex_card", ""),
        "active_codex_card_model": cc_codex_model,
        "active_agy_card": cc_info.get("active_agy_card", ""),
        "active_agy_card_model": cc_info.get("active_agy_card_model", ""),
        "agy_takeover_active": bool(cc_info.get("agy_takeover_active")),
        "active_cards_by_app": cc_info.get("active_cards_by_app") or {},
        "card_counts_by_app": {app_k: len(items) for app_k, items in cards_by_app.items()},
        "mcp_servers": cc_info.get("mcp_servers") or [],
        "skill_count": int(cc_info.get("skill_count") or 0),
        "enabled_skills": cc_info.get("enabled_skills") or [],
        "prompt_counts_by_app": cc_info.get("prompt_counts_by_app") or {},
        "enabled_prompt_count": len(cc_info.get("enabled_prompts") or []),
        "proxy_takeover": cc_info.get("proxy_takeover") or [],
        "proxy_configs": cc_info.get("proxy_configs") or {},
        "warnings": side_warnings,
    }


def _compute_cross_side_version_lags(comparisons: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    """对比 Windows 与 WSL 同源载体（及同侧 CLI 与扩展）已安装版本，汇总滞后项。"""
    lags: list[dict[str, str]] = []
    pair_specs: list[tuple[str, str, str, str, str]] = [
        ("antigravity.cli", "wsl:antigravity.cli", "antigravity.cli", "windows", "wsl"),
        ("codex.cli", "wsl:codex.cli", "codex.cli", "windows", "wsl"),
        ("claude.cli", "wsl:claude.cli", "claude.cli", "windows", "wsl"),
        ("dsh.cli", "wsl:dsh.cli", "dsh.cli", "windows", "wsl"),
        ("opencode.cli", "wsl:opencode.cli", "opencode.cli", "windows", "wsl"),
        ("antigravity.desktop", "wsl:antigravity.desktop", "antigravity.desktop", "windows", "wsl"),
        ("antigravity.ide", "wsl:antigravity.ide_server", "antigravity.ide", "windows", "wsl"),
        ("cc_switch", "wsl:cc_switch", "cc_switch", "windows", "wsl"),
    ]
    for c in ("antigravity", "codex", "claude"):
        for win_h, wsl_h in (("vscode", "vscode_server"), ("antigravity_ide", "antigravity_ide_server")):
            wk = f"{win_h}:{c}.extension"
            lk = f"wsl:{wsl_h}:{c}.extension"
            if wk in comparisons and lk in comparisons:
                pair_specs.append((wk, lk, f"{c}.extension:{win_h}", "windows", "wsl"))
    for left_k, right_k, label, left_name, right_name in pair_specs:
        left_entry = comparisons.get(left_k) or {}
        right_entry = comparisons.get(right_k) or {}
        lv = str(left_entry.get("installed") or "").strip()
        rv = str(right_entry.get("installed") or "").strip()
        if not lv or not rv:
            continue
        res = compare_versions(lv, rv)
        if res == "update_available":
            if left_entry.get("status") not in ("current", "newer_than_release"):
                lags.append({"carrier": label, left_name: lv, right_name: rv, "lagging_side": left_name})
        elif res == "newer_than_release":
            if right_entry.get("status") not in ("current", "newer_than_release"):
                lags.append({"carrier": label, left_name: lv, right_name: rv, "lagging_side": right_name})
    return lags


def full_scan(
    repo: Path,
    targets: deploy.ClientTargets,
    *,
    python_exe: str = "",
    offline: bool = False,
    local_only: bool = False,
    probe_cli_help: bool = True,
    app: str = "all",
    runtime_only: bool = False,
    no_zotero: bool = False,
) -> dict[str, Any]:
    """统一执行双侧五客户端、CC Switch、公开版本、更新适配与全 LLM 模型更新建议核查。"""
    profile_path = repo / "template/skills/cae-interop/fleet_profile.json"
    profile = core.load_profile_with_local(profile_path) if profile_path.is_file() else {}
    system = _detect_system_name()

    fleet = catalog.discover_fleet(profile_path=profile_path)
    fleet_clients = fleet.get("clients") or {}
    cc_from_fleet = (fleet_clients.get("claude") or {}).get("cc_switch")
    default_claude = deploy.ClientTargets.resolve().claude
    use_fleet_cc = (
        isinstance(cc_from_fleet, dict)
        and "db_present" in cc_from_fleet
        and core.strip_win_extended_drive(targets.claude).absolute()
        == core.strip_win_extended_drive(default_claude).absolute()
    )
    cc_info = cc_from_fleet if use_fleet_cc else catalog.read_ccswitch_readonly(claude_home=targets.claude)
    local_codex_cfg = catalog.read_codex_config_readonly(targets.codex)
    local_dsh_prof = catalog.probe_dsh_profile_readonly(targets.dsh)
    local_opencode_cfg = catalog.read_opencode_config_readonly(targets.opencode)
    surfaces = _detect_desktop_and_extensions()
    upgrade_audit = deploy.audit_upgrade(repo, targets, python_exe=python_exe, clients=deploy.expand_apps(app),
                                         runtime_only=runtime_only, no_zotero=no_zotero)
    releases = fetch_public_releases(offline=offline)
    adaptation = audit_client_adaptation(
        repo,
        fleet,
        profile,
        help_overrides=None if probe_cli_help else {c: "" for c in ("agy", "codex", "claude", "dsh", "opencode")},
    )
    llm_rec = build_llm_recommendations(fleet, profile, offline=offline)

    agy_client = fleet_clients.get("agy") or {}
    codex_client = fleet_clients.get("codex") or {}
    claude_client = fleet_clients.get("claude") or {}
    dsh_client = fleet_clients.get("dsh") or {}
    opencode_client = fleet_clients.get("opencode") or {}

    local_env: dict[str, Any] = {
        "system": system,
        "ok": True,
        "python": fleet["python"],
        "clients": {
            "antigravity": agy_client,
            "codex": codex_client,
            "claude": claude_client,
            "dsh": dsh_client,
            "opencode": opencode_client,
        },
        "codex_config": local_codex_cfg,
        "claude_settings_tuning": cc_info.get("claude_settings_tuning") or {},
        "dsh_profile": local_dsh_prof,
        "opencode_config": local_opencode_cfg,
        "desktop_apps": surfaces["desktop_apps"],
        "extensions": surfaces["extensions"],
        "zotero_mcp": probe.detect_zotero_mcp(),
    }
    environments = [local_env]
    if not local_only and system == "windows":
        peer = _scan_wsl_peer(repo, app=app, runtime_only=runtime_only, no_zotero=no_zotero)
        if peer is not None:
            environments.append(peer)

    # 汇总五端与 CC Switch 版本比较
    agy_rel_key = "antigravity.cli:windows" if system == "windows" else "antigravity.cli:linux"
    comparisons = {
        "antigravity.cli": {
            "installed": agy_client.get("cli_version") or "",
            "latest": (releases.get(agy_rel_key) or {}).get("version"),
            "status": compare_versions(agy_client.get("cli_version"), (releases.get(agy_rel_key) or {}).get("version")),
        },
        "antigravity.desktop": {
            "installed": surfaces["desktop_apps"].get("antigravity", ""),
            "latest": (releases.get("antigravity.desktop") or {}).get("version"),
            "status": compare_versions(surfaces["desktop_apps"].get("antigravity"), (releases.get("antigravity.desktop") or {}).get("version")),
        },
        "codex.cli": {
            "installed": codex_client.get("cli_version") or "",
            "latest": (releases.get("codex.cli") or {}).get("version"),
            "status": compare_versions(codex_client.get("cli_version"), (releases.get("codex.cli") or {}).get("version")),
        },
        "claude.cli": {
            "installed": claude_client.get("cli_version") or "",
            "latest": (releases.get("claude.cli") or {}).get("version"),
            "status": compare_versions(claude_client.get("cli_version"), (releases.get("claude.cli") or {}).get("version")),
        },
        "dsh.cli": {
            "installed": dsh_client.get("cli_version") or "",
            "latest": (releases.get("dsh.cli") or {}).get("version"),
            "status": compare_versions(dsh_client.get("cli_version"), (releases.get("dsh.cli") or {}).get("version")),
        },
        "dsh.desktop": {
            "installed": surfaces["desktop_apps"].get("dsh", ""),
            "latest": (releases.get("dsh.desktop") or {}).get("version"),
            "status": compare_versions(surfaces["desktop_apps"].get("dsh"), (releases.get("dsh.desktop") or {}).get("version")),
        },
        "opencode.cli": {
            "installed": opencode_client.get("cli_version") or "",
            "latest": (releases.get("opencode.cli") or {}).get("version"),
            "status": compare_versions(opencode_client.get("cli_version"), (releases.get("opencode.cli") or {}).get("version")),
        },
        "cc_switch": {
            "installed": surfaces["desktop_apps"].get("cc_switch", ""),
            "latest": (releases.get("cc_switch") or {}).get("version"),
            "status": compare_versions(surfaces["desktop_apps"].get("cc_switch"), (releases.get("cc_switch") or {}).get("version")),
        },
    }
    for desk_field, comp_key, rel_key in (
        ("antigravity_ide", "antigravity.ide", "antigravity.ide"),
        ("antigravity_ide_server", "antigravity.ide_server", "antigravity.ide"),
        ("antigravity_server", "antigravity.server", "antigravity.server"),
        ("codex", "codex.desktop", "codex.desktop"),
        ("opencode", "opencode.desktop", "opencode.cli"),
    ):
        inst_val = surfaces["desktop_apps"].get(desk_field, "")
        if inst_val:
            lat_val = (releases.get(rel_key) or {}).get("version")
            comparisons[comp_key] = {
                "installed": inst_val,
                "latest": lat_val,
                "status": compare_versions(inst_val, lat_val),
            }
    _compare_extensions(environments, releases, comparisons, offline=offline)

    for peer_env in environments[1:]:
        if peer_env.get("system") != "wsl" or not peer_env.get("ok"):
            continue
        p_clients = peer_env.get("clients") or {}
        p_desktop = peer_env.get("desktop_apps") or {}
        wsl_pairs = (
            ("wsl:antigravity.cli", (p_clients.get("antigravity") or {}).get("cli_version") or "", (releases.get("antigravity.cli:linux") or {}).get("version")),
            ("wsl:codex.cli", (p_clients.get("codex") or {}).get("cli_version") or "", (releases.get("codex.cli") or {}).get("version")),
            ("wsl:claude.cli", (p_clients.get("claude") or {}).get("cli_version") or "", (releases.get("claude.cli") or {}).get("version")),
            ("wsl:dsh.cli", (p_clients.get("dsh") or {}).get("cli_version") or "", (releases.get("dsh.cli") or {}).get("version")),
            ("wsl:opencode.cli", (p_clients.get("opencode") or {}).get("cli_version") or "", (releases.get("opencode.cli") or {}).get("version")),
        )
        for ckey, inst_v, latest_v in wsl_pairs:
            comparisons[ckey] = {
                "installed": inst_v,
                "latest": latest_v,
                "status": compare_versions(inst_v, latest_v),
            }
        for desk_field, comp_key, rel_key in (
            ("antigravity", "wsl:antigravity.desktop", "antigravity.desktop"),
            ("antigravity_ide_server", "wsl:antigravity.ide_server", "antigravity.ide"),
            ("antigravity_server", "wsl:antigravity.server", "antigravity.server"),
            ("dsh", "wsl:dsh.desktop", "dsh.desktop"),
            ("opencode", "wsl:opencode.desktop", "opencode.cli"),
            ("cc_switch", "wsl:cc_switch", "cc_switch"),
        ):
            wsl_val = p_desktop.get(desk_field) or ""
            if wsl_val:
                lat_val = (releases.get(rel_key) or {}).get("version")
                comparisons[comp_key] = {
                    "installed": wsl_val,
                    "latest": lat_val,
                    "status": compare_versions(wsl_val, lat_val),
                }

    multiple_cli = []
    for env in environments:
        for client, details in (env.get("clients") or {}).items():
            copies = details.get("cli_installations") or []
            if len(copies) > 1:
                versions = [item["version"] for item in copies]
                multiple_cli.append({"system": env["system"], "client": client,
                                     "versions": versions, "selected": details.get("cli_version"),
                                     "version_mismatch": len(set(versions)) > 1})

    codex_cli_exe = (codex_client.get("cli_path") or "") if probe_cli_help else ""
    codex_feat_stages = _probe_codex_feature_stages(codex_cli_exe or None) if probe_cli_help else None
    agent_cfg_audit = audit_agent_configs(
        fleet,
        cc_info,
        profile,
        local_codex_cfg=local_codex_cfg,
        local_dsh_prof=local_dsh_prof,
        local_opencode_cfg=local_opencode_cfg,
        peer_envs=environments[1:],
        codex_feature_stages=codex_feat_stages,
    )

    cc_baseline = ((profile.get("capability_ledger") or {}).get("auxiliary_releases") or {}).get("cc_switch") or {}
    tested_cc_schema = cc_baseline.get("schema_version")
    local_cc_audit = _build_side_cc_switch_audit(
        cc_info,
        system=system,
        installed_version=surfaces["desktop_apps"].get("cc_switch", ""),
        latest_version=(releases.get("cc_switch") or {}).get("version"),
        version_status=comparisons["cc_switch"]["status"],
        tested_schema_version=tested_cc_schema if isinstance(tested_cc_schema, int) else None,
        codex_model=str(local_codex_cfg.get("model") or ""),
    )
    cc_warnings: list[dict[str, Any]] = list(local_cc_audit["warnings"])
    wsl_cc_audit: dict[str, Any] | None = None
    for peer_env in environments[1:]:
        if peer_env.get("system") != "wsl" or not peer_env.get("ok"):
            continue
        p_claude = (peer_env.get("clients") or {}).get("claude") or {}
        wsl_cc_raw = p_claude.get("cc_switch")
        if isinstance(wsl_cc_raw, dict) and "db_present" in wsl_cc_raw:
            wsl_cc_ver = str((peer_env.get("desktop_apps") or {}).get("cc_switch") or "")
            wsl_cc_comp = comparisons.get("wsl:cc_switch") or {}
            wsl_codex_m = str(((peer_env.get("codex_config") or {}).get("model")) or "")
            wsl_cc_audit = _build_side_cc_switch_audit(
                wsl_cc_raw,
                system="wsl",
                installed_version=wsl_cc_ver,
                latest_version=(releases.get("cc_switch") or {}).get("version"),
                version_status=str(wsl_cc_comp.get("status") or "unknown"),
                tested_schema_version=tested_cc_schema if isinstance(tested_cc_schema, int) else None,
                codex_model=wsl_codex_m,
            )
            cc_warnings.extend(wsl_cc_audit["warnings"])

            local_active_map = local_cc_audit.get("active_cards_by_app") or {}
            wsl_active_map = wsl_cc_audit.get("active_cards_by_app") or {}
            if local_cc_audit["db_present"] and wsl_cc_audit["db_present"] and (local_active_map or wsl_active_map):
                card_diffs: dict[str, Any] = {}
                for app_t in ("claude", "claude-desktop", "codex", "agy"):
                    la = local_active_map.get(app_t) or {}
                    ra = wsl_active_map.get(app_t) or {}
                    ln, lm = str(la.get("name") or ""), str(la.get("model") or "")
                    rn, rm = str(ra.get("name") or ""), str(ra.get("model") or "")
                    if ln != rn or lm.casefold() != rm.casefold():
                        card_diffs[app_t] = {"local": {"name": ln, "model": lm}, "wsl": {"name": rn, "model": rm}}
                if card_diffs:
                    cc_warnings.append({
                        "client": "cc_switch",
                        "code": "ccswitch_dual_side_active_card_mismatch",
                        "detail": f"Windows 与 WSL 双侧 CC Switch 激活卡片不一致：{', '.join(sorted(card_diffs))}。",
                        "recommended": card_diffs,
                    })

            def _mcp_by_app(mcp_list: list[dict[str, Any]]) -> dict[str, list[str]]:
                mapped: dict[str, list[str]] = {a: [] for a in ("claude", "codex", "agy", "dsh", "opencode")}
                for srv in mcp_list:
                    if not isinstance(srv, dict):
                        continue
                    sid = str(srv.get("id") or srv.get("name") or "").strip().casefold()
                    if not sid:
                        continue
                    for en_app in srv.get("enabled_apps") or []:
                        app_norm = str(en_app).strip().casefold()
                        if app_norm in mapped and sid not in mapped[app_norm]:
                            mapped[app_norm].append(sid)
                return {k: sorted(v) for k, v in mapped.items()}

            if local_cc_audit["db_present"] and wsl_cc_audit["db_present"]:
                l_mcp = _mcp_by_app(local_cc_audit.get("mcp_servers") or [])
                r_mcp = _mcp_by_app(wsl_cc_audit.get("mcp_servers") or [])
                mcp_diffs = {a: {"local": l_mcp[a], "wsl": r_mcp[a]} for a in l_mcp if l_mcp[a] != r_mcp[a]}
                if mcp_diffs:
                    cc_warnings.append({
                        "client": "cc_switch",
                        "code": "ccswitch_dual_side_mcp_mismatch",
                        "detail": f"Windows 与 WSL 双侧 CC Switch MCP 服务启用集合存在差异：{', '.join(sorted(mcp_diffs))}。",
                        "recommended": mcp_diffs,
                    })

    cross_side_lags = _compute_cross_side_version_lags(comparisons)
    for lag in cross_side_lags:
        if lag.get("carrier") == "cc_switch":
            cc_warnings.append({
                "client": "cc_switch",
                "code": "ccswitch_dual_side_version_lag",
                "detail": f"Windows ({lag['windows']}) 与 WSL ({lag['wsl']}) 的 CC Switch 版本不一致（{lag['lagging_side']} 侧滞后）。",
                "recommended": lag,
            })

    cc_switch_audit: dict[str, Any] = {
        **{k: v for k, v in local_cc_audit.items() if k not in ("system", "warnings")},
        "wsl": wsl_cc_audit,
        "warnings": cc_warnings,
    }

    updates_available = [k for k, v in comparisons.items() if v["status"] == "update_available"]

    merged_breaking = list(adaptation.get("breaking_flag_changes") or [])
    merged_deprecated = list(adaptation.get("deprecated_flag_signals") or [])
    merged_new_signals = list(adaptation.get("new_capability_signals") or [])
    peer_adapt_ok = True
    for e in environments[1:]:
        side_tag = str(e.get("system") or "wsl")
        if e.get("adaptation_ok") is False:
            peer_adapt_ok = False
        for item in e.get("breaking_flag_changes") or []:
            merged_breaking.append({**item, "side": side_tag} if isinstance(item, dict) else {"side": side_tag, "detail": str(item)})
        for item in e.get("deprecated_flag_signals") or []:
            merged_deprecated.append({**item, "side": side_tag} if isinstance(item, dict) else {"side": side_tag, "detail": str(item)})
        for item in e.get("new_capability_signals") or []:
            merged_new_signals.append({**item, "side": side_tag} if isinstance(item, dict) else {"side": side_tag, "detail": str(item)})
    adaptation = {
        **adaptation,
        "ok": bool(adaptation.get("ok", True)) and peer_adapt_ok and len(merged_breaking) == 0,
        "breaking_flag_changes": merged_breaking,
        "deprecated_flag_signals": merged_deprecated,
        "new_capability_signals": merged_new_signals,
    }

    wsl_aligned: bool | None = None
    for e in environments[1:]:
        if e.get("system") == "wsl" and isinstance(e.get("upgrade_audit_summary"), dict):
            wsl_aligned = bool(e["upgrade_audit_summary"].get("all_aligned", False))

    summary_block: dict[str, Any] = {
        "environments_checked": [e.get("system") for e in environments],
        "updates_available": updates_available,
        "cross_side_version_lags": cross_side_lags,
        "multiple_cli_installations": multiple_cli,
        "cc_switch_warning_count": len(cc_warnings),
        "agent_config_warning_count": agent_cfg_audit["warning_count"],
        "breaking_cli_changes": len(merged_breaking),
        "deprecated_cli_flags": len(merged_deprecated),
        "new_capability_signals": len(merged_new_signals),
        "llm_proposal_count": len(llm_rec["recommended_profile_updates"]),
        "local_upgrade_aligned": (upgrade_audit.get("summary") or {}).get("all_aligned", False),
    }
    if wsl_aligned is not None:
        summary_block["wsl_upgrade_aligned"] = wsl_aligned

    return {
        "schema": "cae_fleet_full_scan_v2",
        "scanned_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "online": not offline,
        "scope": "local" if local_only else "dual_side",
        "summary": summary_block,
        "environments": environments,
        "releases": releases,
        "version_comparisons": comparisons,
        "cc_switch_audit": cc_switch_audit,
        "agent_config_audit": agent_cfg_audit,
        "adaptation_audit": adaptation,
        "llm_recommendations": llm_rec,
        "upgrade_audit": upgrade_audit,
    }

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""上游环境与版本全量核查引擎：双侧四端载体盘点、固定公开源版本比较、CC Switch 冲突诊断、更新后适配检查与全 LLM 模型更新建议。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import datetime
import json
import os
from pathlib import Path
import platform
import re
import shutil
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
    "codex.cli": "https://api.github.com/repos/openai/codex/releases/latest",
    "claude.cli": "https://api.github.com/repos/anthropics/claude-code/releases/latest",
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
    "agy": (("--output-format",), ("--mode",), ("--sandbox",), ("--model",)),
    "codex": (("exec",), ("--json",), ("--ephemeral",), ("--skip-git-repo-check",)),
    "claude": (("--output-format",), ("--permission-mode",), ("--tools",), ("--model",)),
    "dsh": (("--profile",), ("--permission-mode",), ("--patch",), ("--json",)),
}

_SEMVER_RE = re.compile(
    r"v?(\d+(?:\.\d+){1,3})(?:-([A-Za-z]+)\.?(?:(\d+(?:\.\d+)*))?)?",
    re.I,
)
_LLM_CANDIDATE_PATTERNS: dict[str, re.Pattern[str]] = {
    "codex_models": re.compile(r"\bgpt-[4-9](?:\.\d+)*(?:-[a-z0-9]+){1,3}\b", re.I),
    "antigravity": re.compile(r"\bgemini-\d+(?:\.\d+)*(?:-[a-z0-9]+){1,3}\b", re.I),
    "claude": re.compile(r"\bclaude-(?:sonnet|opus|haiku)-\d+(?:[.-]\d+)*\b", re.I),
    "kimi": re.compile(r"\b(?:kimi-k\d+(?:\.\d+)*(?:-[a-z0-9]+)*|k\d+(?:\.\d+)+-[a-z0-9]+(?:\[1m\])?)\b", re.I),
    "deepseek": re.compile(r"\bdeepseek-(?:chat|reasoner|flash|v\d+(?:\.\d+)*(?:-[a-z0-9]+)*)\b", re.I),
}


def _parse_version_key(raw: str | None) -> tuple[tuple[int, ...], int, str, tuple[int, ...]] | None:
    if not raw or not isinstance(raw, str):
        return None
    m = _SEMVER_RE.search(raw.strip())
    if not m:
        return None
    nums = tuple(int(x) for x in m.group(1).split("."))
    if len(nums) < 4:
        nums = nums + (0,) * (4 - len(nums))
    pre_tag = (m.group(2) or "").lower()
    is_release = 0 if pre_tag else 1
    pre_nums = tuple(int(x) for x in m.group(3).split(".")) if m.group(3) else ()
    return nums, is_release, pre_tag, pre_nums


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
    if key in ("codex.cli", "claude.cli", "cc_switch"):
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
    if key == "antigravity.desktop":
        m = re.search(r"Antigravity\s+App[^0-9]{0,80}(\d+\.\d+\.\d+)", body, re.I)
        if m:
            return m.group(1)
        m2 = re.search(r'"version"\s*:\s*"(\d+\.\d+\.\d+)"', body)
        return m2.group(1) if m2 else None
    return None


def fetch_public_releases(*, offline: bool = False) -> dict[str, dict[str, Any]]:
    """仅从固定官方 HTTPS 公开源拉取四客户端与 CC Switch 最新版本元数据。"""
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
    if not asar_path.is_file() or not core.is_safe_local_path(asar_path):
        return ""
    try:
        with asar_path.open("rb") as fp:
            hdr = fp.read(16)
            if len(hdr) < 16:
                return ""
            _, _, _, json_len = struct.unpack("<IIII", hdr)
            if json_len <= 0 or json_len > 8 * 1024 * 1024:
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
            fp.seek(data_base + offset)
            pkg = json.loads(fp.read(size).decode("utf-8-sig"))
            return str(pkg.get("version") or "").strip() if isinstance(pkg, dict) else ""
    except (OSError, ValueError, KeyError, TypeError, struct.error):
        return ""


def _detect_server_bin_version(bin_dir: Path) -> str:
    if not bin_dir.is_dir() or not core.is_safe_local_path(bin_dir):
        return ""
    best_key: tuple[tuple[int, ...], int, str, tuple[int, ...]] | None = None
    best_ver = ""
    try:
        for child in sorted(bin_dir.iterdir()):
            if not child.is_dir():
                continue
            m = _SEMVER_RE.match(child.name)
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


def _detect_windows_uninstall_version(name_keyword: str) -> str:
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
    for hive, subkey in roots:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        cname = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, cname) as item:
                            dname, _ = winreg.QueryValueEx(item, "DisplayName")
                            if isinstance(dname, str) and kw in dname.casefold():
                                dver, _ = winreg.QueryValueEx(item, "DisplayVersion")
                                if isinstance(dver, str) and dver.strip():
                                    return dver.strip()
                    except OSError:
                        continue
        except OSError:
            continue
    return ""


def _detect_windows_msix_version(package_prefix: str) -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg
    except ImportError:
        return ""
    key_path = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
    pat = re.compile(rf"^{re.escape(package_prefix)}_(\d+(?:\.\d+){{1,3}})_", re.I)
    best_key: tuple[int, ...] | None = None
    best_ver = ""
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
    except OSError:
        return ""
    return best_ver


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
            or _detect_windows_uninstall_version("Antigravity")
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
            or _read_pkg_json_version(local_app / "Programs/dsh-desk/resources/app/package.json")
            or _detect_windows_uninstall_version("DeepSeek Harness")
        )
        if dsh_ver:
            desktop["dsh"] = dsh_ver
        cc_ver = _detect_windows_uninstall_version("CC Switch")
        if cc_ver:
            desktop["cc_switch"] = cc_ver
        codex_ver = _detect_windows_msix_version("OpenAI.Codex") or _detect_windows_uninstall_version("Codex")
        if codex_ver:
            desktop["codex"] = codex_ver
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
    """核查四客户端更新后的命令行参数兼容性与新特性适配信号。"""
    baselines = (profile.get("client_capability_baselines") or {}).get("clients") or {}
    guide_path = repo / "docs" / "workflow-guide.md"
    guide_text = guide_path.read_text(encoding="utf-8-sig") if guide_path.is_file() else ""
    canon_to_base = {"agy": "antigravity", "codex": "codex", "claude": "claude", "dsh": "dsh"}

    per_client: dict[str, Any] = {}
    breaking_changes: list[dict[str, Any]] = []
    new_signals: list[dict[str, Any]] = []

    for canon, bname in canon_to_base.items():
        cinfo = (fleet.get("clients") or {}).get(canon, {})
        base = baselines.get(bname) or {}
        help_txt = ""
        if help_overrides is not None and canon in help_overrides:
            help_txt = help_overrides[canon]
        elif cinfo.get("installed") and cinfo.get("cli_path"):
            exe = str(cinfo["cli_path"])
            help_txt = _run_help_text(exe, ("--help",))
            if canon == "codex":
                help_txt += "\n" + _run_help_text(exe, ("exec", "--help"))
            elif canon == "dsh":
                help_txt += "\n" + _run_help_text(exe, ("--profile", "headless", "--help"))

        missing_required: list[str] = []
        if help_txt:
            for alt_group in REQUIRED_CLI_FLAGS.get(canon, ()):
                if not any(_help_has_token(help_txt, flag) for flag in alt_group):
                    missing_required.append(" / ".join(alt_group))
            if missing_required:
                breaking_changes.append({"client": bname, "missing_flags": missing_required})

        known = (
            set(base.get("adapted_hook_events") or [])
            | set(base.get("adapted_native_modes") or [])
            | set((base.get("deferred_or_excluded_capabilities") or {}).keys())
        )
        detected_new: list[str] = []
        if help_txt:
            for sig in base.get("probe_watch_signals") or []:
                if _help_has_token(help_txt, sig) and sig not in known:
                    detected_new.append(sig)
            if detected_new:
                new_signals.append({"client": bname, "signals": detected_new})

        documented_cmds = (base.get("documented_commands") or {}).get("cli") or []
        missing_in_guide = [cmd for cmd in documented_cmds if (not guide_text) or (cmd not in guide_text)]

        per_client[bname] = {
            "cli_inspected": bool(help_txt),
            "installed_version": cinfo.get("cli_version") or "",
            "tested_baseline_version": base.get("tested_cli_version") or "",
            "missing_required_flags": missing_required,
            "new_capability_signals": detected_new,
            "adapted_hook_events": base.get("adapted_hook_events") or [],
            "missing_guide_highlights": missing_in_guide,
        }

    return {
        "ok": len(breaking_changes) == 0,
        "breaking_flag_changes": breaking_changes,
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

    unregistered_local: list[dict[str, str]] = []
    retiring_detected: list[dict[str, str]] = []
    for canon, cinfo in (fleet.get("clients") or {}).items():
        for m in cinfo.get("models") or []:
            slug = str(m.get("slug") or "").strip()
            src = str(m.get("source") or "")
            if not slug:
                continue
            if src in ("local_catalog", "provider_card", "client_config") and slug.casefold() not in known_slugs:
                unregistered_local.append({"client": canon, "slug": slug, "source": src})
            if any(rx.search(slug) for rx in retiring_res):
                retiring_detected.append({"client": canon, "slug": slug, "source": src})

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
                    if low not in known_slugs and low not in {x.casefold() for x in found}:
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

    return {
        "requires_user_approval": True,
        "unregistered_local_models": unregistered_local,
        "retiring_models_detected": retiring_detected,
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


def audit_agent_configs(
    fleet: dict[str, Any],
    cc_info: dict[str, Any],
    profile: dict[str, Any],
    *,
    local_codex_cfg: dict[str, Any],
    local_dsh_prof: dict[str, str],
    peer_envs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """纯只读核查四客户端模型、推理挡位与上下文压缩参数合理性（绝不改写任何外部配置文件）。"""
    warnings: list[dict[str, Any]] = []
    native = profile.get("native_agent_profiles") or {}
    matrix_models = (profile.get("subscription_matrix") or {}).get("models") or {}

    # 1. Claude Code 与 CC Switch 卡片参数健康核查（区分是否启用 proxy_takeover，防止跨供应商幽灵继承）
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

    if base_url and "api.anthropic.com" not in base_url.casefold():
        alias_models = tuning.get("alias_models") if isinstance(tuning.get("alias_models"), dict) else {}
        missing_slots = [k for k in ("opus", "sonnet", "haiku") if not str(alias_models.get(k) or "").strip()]
        if not str(tuning.get("subagent_model") or "").strip():
            missing_slots.append("subagent_model")
        if missing_slots:
            warnings.append({
                "client": "claude",
                "code": "claude_alias_slots_incomplete",
                "detail": f"第三方端点下缺少模型槽位映射：{', '.join(missing_slots)}，对应后台任务或子代理可能失败。",
                "recommended": {"missing_slots": missing_slots},
            })
        if "[1m]" in claude_model.casefold():
            inconsistent_1m = [
                k for k in ("opus", "sonnet")
                if str(alias_models.get(k) or "").strip() and "[1m]" not in str(alias_models.get(k) or "").casefold()
            ]
            if inconsistent_1m:
                warnings.append({
                    "client": "claude",
                    "code": "claude_1m_suffix_inconsistent",
                    "detail": f"主模型使用 1M 后缀，但槽位 {', '.join(inconsistent_1m)} 未携带 [1m]，切换别名时窗口声明不一致。",
                    "recommended": {"slots": inconsistent_1m},
                })

    wsl_claude_tuning: dict[str, Any] = {}
    for pe in peer_envs or []:
        if pe.get("system") == "wsl" and isinstance(pe.get("claude_settings_tuning"), dict):
            wsl_claude_tuning = pe["claude_settings_tuning"]
            break
    if (set_tuning.get("model") or set_tuning.get("base_url")) and (wsl_claude_tuning.get("model") or wsl_claude_tuning.get("base_url")):
        c_diffs: dict[str, dict[str, Any]] = {}
        for fld in ("model", "effort_level", "always_enable_effort", "auto_compact_window", "max_output_tokens"):
            lv = str(set_tuning.get(fld) or "").strip()
            rv = str(wsl_claude_tuning.get(fld) or "").strip()
            cmp_l = lv.casefold() if fld in ("model", "effort_level") else lv
            cmp_r = rv.casefold() if fld in ("model", "effort_level") else rv
            if cmp_l != cmp_r:
                c_diffs[fld] = {"local": lv, "wsl": rv}
        if c_diffs:
            warnings.append({
                "client": "claude",
                "code": "claude_dual_side_config_mismatch",
                "detail": f"Windows 与 WSL 双侧 Claude settings.json 参数存在差异：{', '.join(sorted(c_diffs.keys()))}。",
                "recommended": c_diffs,
            })

    # 2. Codex 参数、双侧一致性与 CC Switch 覆盖风险核查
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

    # 3. Antigravity 与 DSH 基线摘要
    agy_models_checked = {
        slug: list((matrix_models.get(slug) or {}).get("supported_efforts") or [])
        for slug in ("gemini-4-neon", "gemini-4-carbon", "gemini-4-hydrogen")
    }
    return {
        "ok": len(warnings) == 0,
        "warning_count": len(warnings),
        "warnings": warnings,
        "clients": {
            "antigravity": {
                "main_model_family": (native.get("antigravity") or {}).get("main_model_family", ""),
                "context_window": 512000,
                "supported_efforts_declared": agy_models_checked,
            },
            "codex": {
                "local": local_codex_cfg,
                "wsl": wsl_codex_cfg if wsl_codex_cfg else None,
                "cc_switch_card_model": cc_codex_model or None,
            },
            "claude": {
                "active_card": cc_info.get("active_card") or "",
                "model": claude_model,
                "base_url": base_url,
                "effort_level": tuning.get("effort_level") or "",
                "settings_effort_level": tuning.get("settings_effort_level") or "",
                "always_enable_effort": tuning.get("always_enable_effort") or "",
                "max_context_tokens": claude_max_ctx,
                "auto_compact_window": claude_compact,
                "max_output_tokens": claude_max_out,
            },
            "dsh": {
                "profile": local_dsh_prof,
                "context_window": int((native.get("dsh") or {}).get("context_window") or 1048576),
            },
        },
    }


def _scan_wsl_peer(repo: Path, *, app: str, runtime_only: bool, no_zotero: bool) -> dict[str, Any] | None:
    if os.name != "nt" or not shutil.which("wsl"):
        return None
    try:
        proc = subprocess.run(
            ["wsl", "--cd", str(repo), "-e", "bash", "./install.sh", "--full-scan", "--offline",
             "--local-only", "--app", app, *(["--runtime-only"] if runtime_only else []),
             *(["--no-zotero"] if no_zotero else [])],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {"system": "wsl", "ok": False, "error": (proc.stderr or "wsl_scan_failed").strip()[:240]}
        parsed = json.loads(proc.stdout)
        if isinstance(parsed, dict) and parsed.get("environments"):
            env0 = parsed["environments"][0]
            env0["upgrade_audit_summary"] = (parsed.get("upgrade_audit") or {}).get("summary")
            peer_adapt = parsed.get("adaptation_audit") or {}
            env0["adaptation_ok"] = peer_adapt.get("ok", True)
            env0["breaking_flag_changes"] = peer_adapt.get("breaking_flag_changes") or []
            return env0
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"system": "wsl", "ok": False, "error": type(exc).__name__}
    return None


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
    """统一执行双侧四客户端、CC Switch、公开版本、更新适配与全 LLM 模型更新建议核查。"""
    profile_path = repo / "template/skills/cae-interop/fleet_profile.json"
    profile = core.load_profile_with_local(profile_path) if profile_path.is_file() else {}
    system = _detect_system_name()

    fleet = catalog.discover_fleet(profile_path=profile_path)
    cc_info = catalog.read_ccswitch_readonly()
    local_codex_cfg = catalog.read_codex_config_readonly()
    local_dsh_prof = catalog.probe_dsh_profile_readonly()
    surfaces = _detect_desktop_and_extensions()
    upgrade_audit = deploy.audit_upgrade(repo, targets, python_exe=python_exe, clients=deploy.expand_apps(app),
                                         runtime_only=runtime_only, no_zotero=no_zotero)
    releases = fetch_public_releases(offline=offline)
    adaptation = audit_client_adaptation(
        repo,
        fleet,
        profile,
        help_overrides=None if probe_cli_help else {c: "" for c in ("agy", "codex", "claude", "dsh")},
    )
    llm_rec = build_llm_recommendations(fleet, profile, offline=offline)

    local_env: dict[str, Any] = {
        "system": system,
        "ok": True,
        "python": fleet["python"],
        "clients": {
            "antigravity": fleet["clients"]["agy"],
            "codex": fleet["clients"]["codex"],
            "claude": fleet["clients"]["claude"],
            "dsh": fleet["clients"]["dsh"],
        },
        "codex_config": local_codex_cfg,
        "claude_settings_tuning": cc_info.get("claude_settings_tuning") or {},
        "dsh_profile": local_dsh_prof,
        "desktop_apps": surfaces["desktop_apps"],
        "extensions": surfaces["extensions"],
        "zotero_mcp": probe.detect_zotero_mcp(),
    }
    environments = [local_env]
    if not local_only and system == "windows":
        peer = _scan_wsl_peer(repo, app=app, runtime_only=runtime_only, no_zotero=no_zotero)
        if peer is not None:
            environments.append(peer)

    # 汇总四端与 CC Switch 版本比较
    agy_rel_key = "antigravity.cli:windows" if system == "windows" else "antigravity.cli:linux"
    comparisons = {
        "antigravity.cli": {
            "installed": fleet["clients"]["agy"].get("cli_version") or "",
            "latest": (releases.get(agy_rel_key) or {}).get("version"),
            "status": compare_versions(fleet["clients"]["agy"].get("cli_version"), (releases.get(agy_rel_key) or {}).get("version")),
        },
        "antigravity.desktop": {
            "installed": surfaces["desktop_apps"].get("antigravity", ""),
            "latest": (releases.get("antigravity.desktop") or {}).get("version"),
            "status": compare_versions(surfaces["desktop_apps"].get("antigravity"), (releases.get("antigravity.desktop") or {}).get("version")),
        },
        "codex.cli": {
            "installed": fleet["clients"]["codex"].get("cli_version") or "",
            "latest": (releases.get("codex.cli") or {}).get("version"),
            "status": compare_versions(fleet["clients"]["codex"].get("cli_version"), (releases.get("codex.cli") or {}).get("version")),
        },
        "claude.cli": {
            "installed": fleet["clients"]["claude"].get("cli_version") or "",
            "latest": (releases.get("claude.cli") or {}).get("version"),
            "status": compare_versions(fleet["clients"]["claude"].get("cli_version"), (releases.get("claude.cli") or {}).get("version")),
        },
        "dsh.cli": {
            "installed": fleet["clients"]["dsh"].get("cli_version") or "",
            "latest": (releases.get("dsh.cli") or {}).get("version"),
            "status": compare_versions(fleet["clients"]["dsh"].get("cli_version"), (releases.get("dsh.cli") or {}).get("version")),
        },
        "dsh.desktop": {
            "installed": surfaces["desktop_apps"].get("dsh", ""),
            "latest": (releases.get("dsh.desktop") or {}).get("version"),
            "status": compare_versions(surfaces["desktop_apps"].get("dsh"), (releases.get("dsh.desktop") or {}).get("version")),
        },
        "cc_switch": {
            "installed": surfaces["desktop_apps"].get("cc_switch", ""),
            "latest": (releases.get("cc_switch") or {}).get("version"),
            "status": compare_versions(surfaces["desktop_apps"].get("cc_switch"), (releases.get("cc_switch") or {}).get("version")),
        },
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
        )
        for ckey, inst_v, latest_v in wsl_pairs:
            comparisons[ckey] = {
                "installed": inst_v,
                "latest": latest_v,
                "status": compare_versions(inst_v, latest_v),
            }
        wsl_agy_desk = p_desktop.get("antigravity") or ""
        if wsl_agy_desk:
            latest_agy_desk = (releases.get("antigravity.desktop") or {}).get("version")
            comparisons["wsl:antigravity.desktop"] = {
                "installed": wsl_agy_desk,
                "latest": latest_agy_desk,
                "status": compare_versions(wsl_agy_desk, latest_agy_desk),
            }
        wsl_cc = p_desktop.get("cc_switch") or ""
        if wsl_cc:
            latest_cc = (releases.get("cc_switch") or {}).get("version")
            comparisons["wsl:cc_switch"] = {
                "installed": wsl_cc,
                "latest": latest_cc,
                "status": compare_versions(wsl_cc, latest_cc),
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

    agent_cfg_audit = audit_agent_configs(
        fleet,
        cc_info,
        profile,
        local_codex_cfg=local_codex_cfg,
        local_dsh_prof=local_dsh_prof,
        peer_envs=environments[1:],
    )

    cc_warnings = list(cc_info.get("warnings") or [])
    for w in agent_cfg_audit["warnings"]:
        if w.get("code") == "ccswitch_codex_card_model_mismatch":
            cc_warnings.append(w)
    if cc_info.get("db_present") and cc_info.get("active_card"):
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
            cc_warnings.append({
                "client": "claude",
                "code": "ccswitch_claude_card_settings_drift",
                "detail": (
                    f"当前实效 ~/.claude/settings.json 与 CC Switch 激活卡片 {cc_info['active_card']} "
                    f"在 {', '.join(drift_fields)} 上存在差异；在 CC Switch 中重新应用该卡片前建议同步卡片参数以免被旧快照覆盖。"
                ),
                "recommended": {"fields": drift_fields},
            })

    cc_baseline = ((profile.get("capability_ledger") or {}).get("auxiliary_releases") or {}).get("cc_switch") or {}
    cc_switch_audit = {
        "db_present": cc_info["db_present"],
        "installed_version": surfaces["desktop_apps"].get("cc_switch", ""),
        "latest_version": (releases.get("cc_switch") or {}).get("version"),
        "version_status": comparisons["cc_switch"]["status"],
        "schema_version": cc_info["schema_version"],
        "tested_schema_version": cc_baseline.get("schema_version"),
        "active_claude_card": cc_info["active_card"],
        "active_claude_model": cc_info["active_model"],
        "settings_model": cc_info["settings_model"],
        "active_codex_card": cc_info.get("active_codex_card", ""),
        "active_codex_card_model": cc_info.get("active_codex_card_model", ""),
        "card_counts_by_app": {app: len(items) for app, items in cc_info["cards_by_app"].items()},
        "enabled_prompt_count": len(cc_info["enabled_prompts"]),
        "proxy_takeover": cc_info["proxy_takeover"],
        "warnings": cc_warnings,
    }

    updates_available = [k for k, v in comparisons.items() if v["status"] == "update_available"]

    peer_breaking = sum(len(e.get("breaking_flag_changes") or []) for e in environments[1:])
    wsl_aligned: bool | None = None
    for e in environments[1:]:
        if e.get("system") == "wsl" and isinstance(e.get("upgrade_audit_summary"), dict):
            wsl_aligned = bool(e["upgrade_audit_summary"].get("all_aligned", False))

    summary_block: dict[str, Any] = {
        "environments_checked": [e.get("system") for e in environments],
        "updates_available": updates_available,
        "multiple_cli_installations": multiple_cli,
        "cc_switch_warning_count": len(cc_warnings),
        "agent_config_warning_count": agent_cfg_audit["warning_count"],
        "breaking_cli_changes": len(adaptation["breaking_flag_changes"]) + peer_breaking,
        "new_capability_signals": len(adaptation["new_capability_signals"]),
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

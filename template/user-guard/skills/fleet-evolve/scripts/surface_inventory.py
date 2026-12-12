# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""本机应用、远程组件安装包及编辑器扩展的只读清点。只核对安装资料，不判定进程在线。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import stat
from typing import Callable
import xml.etree.ElementTree as ET
import zipfile


CLIENT_SURFACES = {
    "antigravity": ("app", "ide", "ide_server", "app_server", "extension"),
    "codex": ("app", "daemon", "extension"),
    "claude": ("app", "cc_switch", "extension"),
    "dsh": ("app", "extension"),
}
_VSIX = {
    "google.google-antigravity": "antigravity",
    "openai.chatgpt": "codex",
    "anthropic.claude-code": "claude",
}
_JETBRAINS = {"com.anthropic.code.plugin": "claude"}
_EDITORS = {
    "vscode": ".vscode",
    "vscode_insiders": ".vscode-insiders",
    "cursor": ".cursor",
    "antigravity_ide": ".antigravity-ide",
    "vscode_server": ".vscode-server",
    "vscode_insiders_server": ".vscode-server-insiders",
    "cursor_server": ".cursor-server",
    "antigravity_ide_server": ".antigravity-ide-server",
}
EXTENSION_HOSTS = (*_EDITORS, "jetbrains")
EXTENSION_HOST_SURFACES = ("vscode", "vscode_insiders", "vscode_server", "vscode_insiders_server")
_VERSION = re.compile(r"v?(\d{1,8}(?:\.\d{1,8}){1,3}(?:-(?:rc|alpha|beta|preview)(?:\.\d{1,8})?)?)", re.I)
_LIMIT = 2 * 1024 * 1024


def _version(value):
    match = _VERSION.fullmatch(value.strip()) if isinstance(value, str) else None
    return match[1] if match else None


def _kind(path: Path):
    """从祖先逐级检查，既不遍历指向别处的链接，也不打开网络共享。"""
    if (not path.is_absolute() or ".." in path.parts
            or str(path).replace("\\", "/").startswith("//")):
        return "unsafe"
    try:
        for part in (*reversed(path.parents), path):
            st = part.lstat()
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return "unsafe"
        if stat.S_ISDIR(st.st_mode):
            return "dir"
        return "file" if stat.S_ISREG(st.st_mode) else "unsafe"
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    except (OSError, ValueError, RuntimeError):
        return "unsafe"


def _children(path: Path):
    if _kind(path) != "dir":
        return []
    try:
        return sorted(path.iterdir(), key=lambda p: p.name.casefold())
    except OSError:
        return []


def _read(path: Path):
    if _kind(path) != "file":
        return None
    try:
        with path.open("rb") as stream:
            raw = stream.read(_LIMIT + 1)
        return raw if len(raw) <= _LIMIT else None
    except OSError:
        return None


def _json(path: Path):
    raw = _read(path)
    if raw:
        try:
            return json.loads(raw)
        except (ValueError, RecursionError):
            pass
    return None


def _row(client, surface, host, status, version, source, **values):
    if surface == "extension":
        values.setdefault("pinned", None)
        values.setdefault("prerelease", None)
    return dict(client=client, surface=surface, host=host, status=status,
                version=_version(version), source=source, **values)


def _build(product):
    commit = product.get("commit")
    if isinstance(commit, str) and re.fullmatch("[0-9a-fA-F]{40}", commit):
        return {"build_hash": hashlib.sha256(commit.lower().encode("ascii")).hexdigest()[:16]}
    return {}


def _codex_package_version(exe: Path):
    root = exe.parent.parent if exe.parent.name.lower() == "app" else exe.parent
    manifest = _read(root / "AppxManifest.xml")
    if not manifest or b"<!DOCTYPE" in manifest.upper() or b"<!ENTITY" in manifest.upper():
        return None
    try:
        package = ET.fromstring(manifest)
    except (ET.ParseError, ValueError, LookupError):
        return None
    identities = package.findall("{*}Identity")
    if (package.tag.rsplit("}", 1)[-1] == "Package" and len(identities) == 1
            and identities[0].get("Name") == "OpenAI.Codex"):
        version = identities[0].get("Version", "")
        if re.fullmatch(r"\d{1,8}(?:\.\d{1,8}){3}", version):
            return version
    return None


def _dsh_channel(exe: Path):
    """只接受官方 Windows 更新源与单一顶层标量，不解释复杂 YAML。"""
    from surface_releases import DSH_WINDOWS_FEED

    raw = _read(exe.parent / "resources/app-update.yml")
    if not raw:
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    fields = {}
    for line in text.splitlines():
        if (re.fullmatch(r"  - [^\r\n]+", line) and fields.get("publisherName") == ""
                and list(fields)[-1] == "publisherName"):
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if not sep or not re.fullmatch(r"[\w-]+", key) or key in fields:
            return None
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        fields[key] = value
    channel = fields.get("channel")
    if fields.get("url") == DSH_WINDOWS_FEED and channel in ("stable", "nightly"):
        return channel
    return None


def _applications(home, system, env, app_paths, read_version):
    local = Path(env.get("LOCALAPPDATA") or home / "AppData/Local")
    programs = local / "Programs"
    system_programs = Path(env.get("ProgramFiles") or "C:/Program Files")
    if system == "windows":
        defaults = {
            "antigravity": [base / "antigravity/Antigravity.exe" for base in (programs, system_programs)],
            "antigravity_ide": [base / "Antigravity IDE/Antigravity IDE.exe" for base in (programs, system_programs)],
            "codex": [local / "OpenAI/Codex/Codex.exe"],
            "claude": [local / "AnthropicClaude/Claude.exe", programs / "Claude/Claude.exe"],
            "dsh": [base / "DeepSeek Harness/DeepSeek Harness.exe" for base in (programs, system_programs)],
            "cc_switch": [base / "CC Switch/cc-switch.exe" for base in (programs, system_programs)],
        }
    else:
        data = Path(env.get("XDG_DATA_HOME") or home / ".local/share")
        defaults = {
            "antigravity": [data / "antigravity/antigravity"],
            "antigravity_ide": [data / "antigravity-ide/antigravity-ide"],
            "codex": [], "claude": [], "dsh": [], "cc_switch": [],
        }
        if env.get("PATH"):
            for base in (Path("/opt"), Path("/usr/share"), Path("/usr/local/share")):
                defaults["antigravity"].append(base / "antigravity/antigravity")
                defaults["antigravity_ide"].append(base / "antigravity-ide/antigravity-ide")
            defaults["dsh"].extend([Path("/opt/DeepSeek Harness/deepseek-harness"),
                                    Path("/opt/DeepSeek Harness/DeepSeek Harness")])
    for key, values in app_paths.items():
        key = {"agy": "antigravity", "agy_ide": "antigravity_ide", "cc-switch": "cc_switch"}.get(key, key)
        if key not in defaults:
            continue
        for value in values or ():
            if value:
                path = Path(value)
                is_ide = key == "antigravity" and path.stem.casefold() in {"antigravity-ide", "antigravity ide"}
                defaults["antigravity_ide" if is_ide else key].append(path)

    for key, paths in defaults.items():
        client, surface = {"antigravity_ide": ("antigravity", "ide"),
                           "cc_switch": ("claude", "cc_switch")}.get(key, (key, "app"))
        found = False
        uncertain = False
        for path in dict.fromkeys(paths):
            kind = _kind(path)
            if kind != "file":
                uncertain |= kind == "unsafe"
                continue
            # 同一应用的启动脚本和安装包不能重复计为两个可升级项目。
            if system != "windows" and surface == "app" and path.parent.name == "bin":
                raw = _read(path)
                if raw and raw.startswith(b"#!") and any(
                    target != path and _kind(target) == "file" and
                    re.search(rb"(?m)^\s*exec\s+" + re.escape(bytes(target)) + rb"(?:\s|$)", raw)
                    for target in paths
                ):
                    continue
            found = True
            if surface == "ide":
                product = _json(path.parent / "resources/app/product.json")
                if isinstance(product, dict):
                    # version 表示内嵌编辑器内核；本产品只取 ideVersion。
                    v = _version(product.get("ideVersion"))
                    if product.get("applicationName", "antigravity-ide") != "antigravity-ide":
                        yield _row(client, surface, system, "unknown", None, "product_mismatch")
                    else:
                        yield _row(client, surface, system, "installed", v, "ide_product", **_build(product))
                    continue
            try:
                version = read_version(str(path))
            except (OSError, ValueError, RuntimeError):
                version = None
            extra = {}
            if system == "windows" and client == "codex":
                extra["package_version"] = _codex_package_version(path)
            elif system == "windows" and client == "dsh":
                extra["release_channel"] = _dsh_channel(path)
            yield _row(client, surface, system, "installed", version, "desktop_metadata", **extra)
        if not found:
            yield _row(client, surface, system, "unknown" if uncertain else "not_found", None, "desktop_search")


def _google_servers(home, system, apps):
    ide_versions = [r for r in apps if r["surface"] == "ide" and r["status"] == "installed" and r["version"]]
    for folder, surface, legacy in (
        (".antigravity-ide-server", "ide_server", False),
        (".antigravity-hub-server", "app_server", False),
        (".antigravity-server", "app_server", True),
    ):
        base = home / folder / "bin"
        records = []
        for release in _children(base):
            if _kind(release) != "dir":
                continue
            if surface == "ide_server":
                product = _json(release / "product.json")
                valid = isinstance(product, dict) and product.get("applicationName") == "antigravity-ide"
                v = _version(product.get("ideVersion")) if valid else None
                build = _build(product) if valid else {}
                launcher = release / "bin/antigravity-ide-server"
                status = "unknown"
                if v and _kind(launcher) == "file":
                    same = [row for row in ide_versions if row["version"] == v]
                    status = "cached" if ide_versions and not same else "installed"
                    if (same and build and all(r.get("build_hash") and r["build_hash"] != build["build_hash"]
                                              for r in same)):
                        status = "incompatible"
                records.append(_row("antigravity", surface, system, status, v, "ide_server_product", **build))
            else:
                names = ("language_server", "language_server_linux_x64", "language_server_linux_arm64", "agy")
                present = any(_kind(release / name) == "file" for name in names)
                status = ("cached" if legacy else "installed") if present else "unknown"
                source = "legacy_language_server" if legacy else "hub_server_package"
                records.append(_row("antigravity", surface, system, status, release.name, source))
        if records:
            yield from records
        elif not legacy:
            status = "not_found" if _kind(base.parent) == "missing" else "unknown"
            yield _row("antigravity", surface, system, status, None, "server_search")


def _link_text(raw):
    """Windows readlink 返回扩展路径，仅将盘符形式还原为普通本地路径。"""
    if re.match(r"^\\\\\?\\[A-Za-z]:\\", raw):
        return raw[4:]
    return None if raw.replace("\\", "/").startswith("//") else raw


def _codex_daemon(home, system, env):
    root = Path(env.get("CODEX_HOME") or home / ".codex") / "packages/app-server-daemon"
    releases, current = root / "releases", root / "current"
    if _kind(root) != "dir":
        yield _row("codex", "daemon", system, "not_found" if _kind(root) == "missing" else "unknown",
                   None, "daemon_search")
        return
    # current 是上游约定的选择器。先核对链接原文，只接受同一 releases 目录的直接子目录。
    selected = current if _kind(current) == "dir" else None
    if selected is None:
        try:
            raw = _link_text(str(current.readlink()))
            target = current.parent / raw if raw else None
            if target and target.parent == releases and _kind(target) == "dir":
                selected = target
        except (ValueError, OSError):
            pass
    known = _children(releases)
    if selected == current:
        known.append(current)
    for release in known:
        if _kind(release) != "dir":
            continue
        metadata = _json(release / "codex-package.json")
        version = _version(metadata.get("version")) if isinstance(metadata, dict) else None
        binary = "codex.exe" if system == "windows" else "codex"
        exists = any(_kind(p) == "file" for p in (release / "bin" / binary, release / binary))
        status = "unknown"
        if version and exists:
            status = "installed" if release == selected else "cached"
        yield _row("codex", "daemon", system, status, version,
                   "daemon_current" if release == selected else "daemon_release")
    if selected is None:
        yield _row("codex", "daemon", system, "unknown", None, "daemon_current")


def _platform(value):
    if value in (None, "", "undefined"):
        return None
    if isinstance(value, str) and re.fullmatch(r"(?:win32|linux|alpine|darwin)-(?:x64|ia32|arm64|armhf)|universal|web", value):
        return value
    return "unknown"


def _extension_flags(data):
    if not isinstance(data, dict):
        data = {}
    return {key: data.get(field) if type(data.get(field)) is bool else None
            for key, field in (("pinned", "pinned"), ("prerelease", "isPreReleaseVersion"))}


def _vsix_rows(root: Path, host: str, system: str, arch: str | None):
    """以编辑器登记表、插件清单及失效标记交叉核对，不推定是否被用户启用。"""
    index = root / "extensions.json"
    entries = _json(index)
    has_index = isinstance(entries, list)
    broken = not has_index and _kind(index) != "missing"
    retired = _json(root / ".obsolete")
    broken |= not isinstance(retired, dict) and _kind(root / ".obsolete") != "missing"
    obsolete = {key.casefold() for key, val in retired.items() if val} if isinstance(retired, dict) else set()
    registry = {}
    matches = set()
    seen_ids = set()
    for item in entries if has_index else ():
        if not isinstance(item, dict):
            continue
        ident = item.get("identifier")
        key = str(ident.get("id", "")).casefold() if isinstance(ident, dict) else ""
        if key not in _VSIX:
            continue
        # 从不依据索引中的绝对路径打开文件，只在受检根目录核对其末段。
        location = item.get("location")
        name = item.get("relativeLocation")
        if not name and isinstance(location, dict):
            name = str(location.get("path", "")).replace("\\", "/").rstrip("/").split("/")[-1]
        data = item.get("metadata")
        platform = _platform(data.get("targetPlatform") if isinstance(data, dict) else None)
        registry[(key, _version(item.get("version")), str(name or "").casefold())] = (
            platform, _extension_flags(data))

    for directory in _children(root):
        leaf = directory.name.casefold()
        key = next((ext_id for ext_id in _VSIX if leaf == ext_id or leaf.startswith(ext_id + "-")), None)
        if not key:
            continue
        doc = _json(directory / "package.json")
        identifier = (f"{doc.get('publisher')}.{doc.get('name')}".casefold()
                      if isinstance(doc, dict) else None)
        if identifier != key:
            if identifier is None:
                seen_ids.add(key)
                yield _row(_VSIX[key], "extension", host, "unknown", None, "unreadable_package",
                           extension_id=key, target_platform=None, registered=None)
            continue
        seen_ids.add(key)
        version = _version(doc.get("version"))
        meta = doc.get("__metadata")
        packaged = _platform(meta.get("targetPlatform") if isinstance(meta, dict) else doc.get("targetPlatform"))
        entry = (key, version, leaf) if (key, version, leaf) in registry else (key, version, "")
        registered = entry in registry and leaf not in obsolete
        if entry in registry:
            matches.add(entry)
        indexed_target, flags = registry.get(entry, (None, _extension_flags(meta)))
        target = indexed_target or packaged
        if not version or broken or (target and packaged and target != packaged) or target == "unknown":
            status = "unknown"
        elif not registered:
            status = "cached"
        elif target not in (None, "universal", "web") and (
                target.split("-")[0] != ("win32" if system == "windows" else "linux")
                or arch and target.split("-")[1] != arch):
            status = "incompatible"
        else:
            status = "installed"
        yield _row(_VSIX[key], "extension", host, status, version,
                   "extensions_index" if registered else "extension_package",
                   extension_id=key, target_platform=target, registered=registered if has_index else None, **flags)
    for entry in sorted(registry.keys() - matches, key=str):
        key, version, _ = entry
        seen_ids.add(key)
        yield _row(_VSIX[key], "extension", host, "unknown", version, "index_without_package",
                   extension_id=key, target_platform=registry[entry][0], registered=True, **registry[entry][1])
    if broken:
        for key in sorted(_VSIX.keys() - seen_ids):
            yield _row(_VSIX[key], "extension", host, "unknown", None, "invalid_extension_index",
                       extension_id=key, target_platform=None, registered=None)


def _plugin_descriptor(path: Path):
    """只读插件标识与版本，禁止解压至磁盘或解析外部实体。"""
    try:
        if path.suffix == ".jar" and _kind(path) == "file":
            with zipfile.ZipFile(path) as jar:
                info = jar.getinfo("META-INF/plugin.xml")
                if info.file_size > _LIMIT:
                    return None
                data = jar.read(info)
        else:
            data = _read(path)
        if not data or b"<!ENTITY" in data.upper() or b"<!DOCTYPE" in data.upper():
            return None
        plugin = ET.fromstring(data)
        key = (plugin.findtext("id") or "").strip()
        if key in _JETBRAINS:
            return key, _version(plugin.findtext("version"))
    except (OSError, ValueError, LookupError, RuntimeError, ET.ParseError, zipfile.BadZipFile):
        pass
    return None


def _jetbrains(base: Path, system: str):
    for product in _children(base):
        for plugin in _children(product / "plugins"):
            if _kind(plugin) == "file" and plugin.suffix == ".jar":
                sources = [plugin]
            else:
                sources = [plugin / "META-INF/plugin.xml"]
                sources.extend(p for p in _children(plugin / "lib") if p.suffix == ".jar")
            for source in sources:
                descriptor = _plugin_descriptor(source)
                if descriptor:
                    key, version = descriptor
                    yield _row(_JETBRAINS[key], "extension", "jetbrains", "installed", version,
                               "jetbrains_descriptor", extension_id=key, target_platform=None, registered=None)
                    break


def _extensions(home, system, env, app_paths):
    hosts = {key: [home / name / "extensions"] for key, name in _EDITORS.items()}
    hosts["antigravity_ide"].append(home / ".antigravity/extensions")
    if env.get("VSCODE_EXTENSIONS"):
        hosts["vscode"].append(Path(env["VSCODE_EXTENSIONS"]))
    if env.get("VSCODE_AGENT_FOLDER"):
        hosts["vscode_server"].append(Path(env["VSCODE_AGENT_FOLDER"]) / "extensions")
    if env.get("VSCODE_PORTABLE"):
        hosts["vscode_portable"] = [Path(env["VSCODE_PORTABLE"]) / "extensions"]
    for host in ("vscode", "vscode_insiders", "cursor", "antigravity_ide"):
        for candidate in app_paths.get(host) or ():
            data = Path(candidate).parent / "data"
            if _kind(data) == "dir":
                hosts.setdefault(host + "_portable", []).append(data / "extensions")

    arch = env.get("PROCESSOR_ARCHITECTURE") if system == "windows" else env.get("HOSTTYPE")
    arch = {"amd64":"x64","x86_64":"x64","aarch64":"arm64","arm64":"arm64","x86":"ia32"}.get(str(arch).lower())
    if system == "windows":
        jetbrains = Path(env.get("APPDATA") or home / "AppData/Roaming") / "JetBrains"
    else:
        jetbrains = Path(env.get("XDG_DATA_HOME") or home / ".local/share") / "JetBrains"
    for host, roots in [*hosts.items(), ("jetbrains", [jetbrains])]:
        ids = _JETBRAINS if host == "jetbrains" else _VSIX
        emitted = set()
        unsafe = False
        for root in dict.fromkeys(roots):
            if _kind(root) == "unsafe":
                unsafe = True
                continue
            if _kind(root) != "dir":
                continue
            entries = (_jetbrains(root, system) if host == "jetbrains"
                       else _vsix_rows(root, host, system, arch))
            for row in entries:
                emitted.add(row["client"])
                yield row
        for client in CLIENT_SURFACES:
            if client in emitted:
                continue
            key = next((key for key, owner in ids.items() if owner == client), None)
            status = "unknown" if unsafe or not key else "not_found"
            yield _row(client, "extension", host, status, None,
                       "extension_search" if key else "no_verified_extension_id",
                       extension_id=key, target_platform=None, registered=None)


def _vscode_app_paths(home, system, env, app_paths):
    """扩展宿主的程序与便携目录共用同一组候选，避免漏掉系统级安装。"""
    result = {key: list(values or ()) for key, values in app_paths.items()}
    if system == "windows":
        roots = [Path(env.get("LOCALAPPDATA") or home / "AppData/Local") / "Programs"]
        roots.extend(Path(env[key]) for key in ("ProgramFiles", "ProgramFiles(x86)") if env.get(key))
        for root in roots:
            result.setdefault("vscode", []).append(root / "Microsoft VS Code/Code.exe")
            result.setdefault("vscode_insiders", []).append(root / "Microsoft VS Code Insiders/Code - Insiders.exe")
    else:
        roots = [Path(env.get("XDG_DATA_HOME") or home / ".local/share")]
        if env.get("PATH"):
            roots.extend([Path("/usr/share"), Path("/usr/local/share")])
        for root in roots:
            result.setdefault("vscode", []).append(root / "code/code")
            result.setdefault("vscode_insiders", []).append(root / "code-insiders/code-insiders")
    return result


def _selected_build(exe):
    # Windows 版本化安装会将资源放入 Code.exe 同级的构建前缀目录。
    xml = _read(exe.with_suffix(".VisualElementsManifest.xml"))
    if not xml:
        return None
    match = re.search(rb'Logo="([0-9a-f]{7,40})[\\/]resources[\\/]app[\\/]', xml, re.I)
    return match[1].decode("ascii").lower() if match else None


def _editor_product(folder, host, status, *, build=None, remote=False):
    product = _json(folder / "product.json")
    package = _json(folder / "package.json")
    product = product if isinstance(product, dict) else {}
    package = package if isinstance(package, dict) else {}
    version = _version(product.get("version")) or _version(package.get("version"))
    app = "code-insiders" if "insiders" in host else "code"
    identity = product.get("applicationName")
    if identity and identity != app:
        status = "incompatible"
    commit = product.get("commit")
    if isinstance(commit, str) and build and not commit.lower().startswith(build):
        status = "incompatible"
    if not version and status == "installed":
        status = "unknown"
    if remote:
        binary = "code-server-insiders" if "insiders" in host else "code-server"
        launchers = [folder / "bin" / binary, folder / "bin" / (binary + ".cmd"), folder / "out/server-main.js"]
        if not any(_kind(p) == "file" for p in launchers):
            status = "cached" if build else "unknown"
    fingerprint = _build(product) or _build({"commit":build})
    return _row("shared", "extension_host", host, status, version,
                "vscode_server_product" if remote else "vscode_product", **fingerprint)


def _extension_hosts(home, system, env, app_paths):
    for host in ("vscode","vscode_insiders"):
        products = []
        for exe in dict.fromkeys(map(Path, app_paths.get(host, []))):
            if _kind(exe) != "file":
                continue
            direct = exe.parent / "resources/app"
            builds = [p for p in _children(exe.parent)
                      if re.fullmatch("[0-9a-fA-F]{7,40}", p.name) and _kind(p) == "dir"]
            if _kind(direct) == "dir" or not builds:
                products.append(_editor_product(direct, host, "installed"))
            selected = _selected_build(exe)
            for build in builds:
                current = (build.name.casefold() == selected if selected
                           else len(builds) == 1 and _kind(direct) != "dir")
                products.append(_editor_product(build / "resources/app", host, "installed" if current else "cached",
                                                build=build.name.casefold()))
        yield from products or [_row("shared","extension_host",host,"not_found",None,"vscode_search")]

        server = host + "_server"
        roots = [home / _EDITORS[server]]
        if host == "vscode" and env.get("VSCODE_AGENT_FOLDER"):
            roots.append(Path(env["VSCODE_AGENT_FOLDER"]))
        records = []
        for root in dict.fromkeys(roots):
            for directory in _children(root / "bin"):
                if re.fullmatch("[0-9a-fA-F]{40}", directory.name) and _kind(directory) == "dir":
                    records.append(_editor_product(directory,server,"installed",build=directory.name.lower(),remote=True))
            for node in _children(root / "cli/servers"):
                match = re.fullmatch(r"(?:Stable|Insiders)-([0-9a-fA-F]{40})", node.name, re.I)
                if match and _kind(node) == "dir":
                    records.append(_editor_product(node / "server",server,"installed",build=match[1].lower(),remote=True))
        yield from records or [_row("shared","extension_host",server,"not_found",None,"vscode_server_search")]


def local_inventory(home: Path, *, system: str, environ: dict, app_paths: dict,
                    read_version: Callable[[str], str | None]) -> list[dict]:
    """只读本侧元数据。路径只用于查找，不进入公开结果。"""
    if system not in ("windows", "wsl", "linux"):
        raise ValueError("未知的系统类型")
    if system == "windows":
        # dict(os.environ) 在 Windows 上会将 ProgramFiles 等键转成大写。
        environ = dict(environ)
        for key in ("ProgramFiles", "ProgramFiles(x86)"):
            if key.upper() in environ:
                environ.setdefault(key, environ[key.upper()])
    home = Path(home)
    if _kind(home) != "dir":
        raise ValueError("扫描根须为安全的本机目录")
    app_paths = _vscode_app_paths(home, system, environ, app_paths)
    apps = list(_applications(home, system, environ, app_paths, read_version))
    return [*apps, *_google_servers(home, system, apps), *_codex_daemon(home, system, environ),
            *_extension_hosts(home, system, environ, app_paths),
            *_extensions(home, system, environ, app_paths)]

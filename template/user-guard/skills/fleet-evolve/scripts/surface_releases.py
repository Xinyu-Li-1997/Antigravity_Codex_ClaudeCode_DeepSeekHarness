# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""按产品与发行通道读取公开版本。只解析元数据，不执行安装脚本或加载用户配置。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from http.client import HTTPException
import json
import platform
import re
import struct
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
import xml.etree.ElementTree as ET
import zlib


_GOOGLE = "https://antigravity.google/download/"
# Google 的 install.ps1 和 install.sh 分别声明此地址与平台清单。
# 不执行脚本，也不跟随清单中的下载地址。
_MANIFEST = "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/"
_AGY_CLI = {
    "windows": _MANIFEST + "windows_amd64.json",
    "wsl": _MANIFEST + "linux_amd64.json",
    "linux": _MANIFEST + "linux_amd64.json",
}
_AGY_ARM = {key:url.replace("_amd64", "_arm64") for key,url in _AGY_CLI.items()}
_GOOGLE_TITLES = {
    "antigravity app": "antigravity.app",
    "antigravity ide (standalone)": "antigravity.ide",
    "antigravity ide": "antigravity.ide",
    "visual studio code": "extension:google.google-antigravity",
    "visual studio": "antigravity.extension:visual_studio",
    "jetbrains": "antigravity.extension:jetbrains",
    "zed": "antigravity.extension:zed",
    "xcode": "antigravity.extension:xcode",
    "eclipse": "antigravity.extension:eclipse",
    "antigravity sdk": "antigravity.sdk",
}
_GITHUB = {
    "codex.cli": "https://api.github.com/repos/openai/codex/releases/latest",
    "claude.cli": "https://api.github.com/repos/anthropics/claude-code/releases/latest",
    "claude.cc_switch": "https://api.github.com/repos/farion1231/cc-switch/releases/latest",
}
_DSH = "https://registry.npmjs.org/@deepseek-ai/dsh/latest"
DSH_WINDOWS_FEED = "https://download.deepseek.com/dsh-desk/feeds/win-x64/"
_DSH_FEEDS = {key:DSH_WINDOWS_FEED + key + ".yml" for key in ("stable","nightly")}
_MSIX = {arch:"https://persistent.oaistatic.com/codex-app-prod/ChatGPT-" + arch + ".msix"
         for arch in ("x64","arm64")}
_NPM = {
    "codex.sdk:npm": "@openai/codex-sdk",
    "claude.sdk:npm": "@anthropic-ai/claude-agent-sdk",
    "dsh.cli": "@deepseek-ai/dsh",
}
_NPM_URLS = {key:"https://registry.npmjs.org/" + name + "/latest" for key,name in _NPM.items()}
_PYPI = "https://pypi.org/pypi/claude-agent-sdk/json"
_MARKETPLACE = "https://marketplace.visualstudio.com/_apis/public/gallery/extensionquery"
_PLATFORMS = {"windows": "win32", "wsl": "linux", "linux": "linux"}
_EXTENSIONS = ("google.google-antigravity", "openai.chatgpt", "anthropic.claude-code")
_LISTINGS = {name: "https://marketplace.visualstudio.com/items?itemName=" + name for name in _EXTENSIONS}
# 无法用外部 CLI 的版本代表已安装的图形客户端、插件或实际运行中的服务。
_MANUAL = {
    "antigravity.app_server": ("https://antigravity.google/docs/features/", "managed_server"),
    "antigravity.ide_server": ("https://antigravity.google/docs/ide/extensions/", "managed_server"),
    "codex.app": ("https://learn.chatgpt.com/docs/enterprise/windows-deployment", "desktop"),
    "codex.daemon": ("https://github.com/openai/codex/tree/main/codex-rs/app-server-daemon", "running_service"),
    "claude.app": ("https://code.claude.com/docs/en/desktop", "desktop"),
    "claude.plugins": ("https://code.claude.com/docs/en/plugins/install", "marketplace_scope"),
    "dsh.app": ("https://github.com/deepseek-ai/deepseek-harness/tree/master/apps/desktop", "desktop_channel"),
    "dsh.web": ("https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/cli-help.md", "web_profile"),
}
_SOURCES = frozenset((_GOOGLE, *_AGY_CLI.values(), *_AGY_ARM.values(), *_GITHUB.values(),
                      *_NPM_URLS.values(), _PYPI, _MARKETPLACE, *_DSH_FEEDS.values(), *_MSIX.values()))
_LIMIT = 4 * 1024 * 1024
_VERSION = re.compile(
    r"[vV]?([0-9]{1,9}(?:\.[0-9]{1,9}){1,3})(?:-([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*))?"
    r"(?:\+[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)?"
)


def _version_key(raw):
    if not isinstance(raw, str) or len(raw) > 120:
        return None
    match = _VERSION.fullmatch(raw.strip())
    if not match:
        return None
    parts = tuple(map(int, match[1].split(".")))
    numbers = parts + (0,) * (4 - len(parts))
    if not match[2]:
        return numbers, 1, ()
    pre = re.sub(r"^(alpha|beta|rc)([0-9]+)$", r"\1.\2", match[2], flags=re.I)
    ids = tuple((0, int(s)) if s.isdigit() else (1, s) for s in pre.split("."))
    return numbers, 0, ids


def compare_versions(current, latest) -> str:
    """比较同一产品和通道的二至四段版本，构建元数据不参与先后排序。"""
    a, b = _version_key(current), _version_key(latest)
    if a is None or b is None:
        return "unknown"
    if a == b:
        return "current"
    return "update_available" if a < b else "newer_than_snapshot"


def _version(value, *, prerelease=False):
    key = _version_key(value)
    if not key or not prerelease and not key[1]:
        return None
    return value.strip().lstrip("vV")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _public_bytes(url: str, offset=None) -> bytes:
    if url not in _SOURCES or (url in _MSIX.values()) != (offset is not None):
        raise ValueError("版本来源不在固定清单内")
    # 不使用宿主认证、代理、Cookie 或自动重定向。市场查询仅含固定的公开 ID。
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    headers = {"User-Agent": "user-guard-release-check", "Accept-Encoding": "identity"}
    body = None
    if url == _MARKETPLACE:
        headers.update({"Content-Type": "application/json", "Accept": "application/json;api-version=3.0-preview.1"})
        # IncludeLatestPrereleaseAndStableVersionOnly | IncludeVersionProperties | IncludeVersions。
        # 仅取各平台两种最新通道，普通 latest 会在预发行更新后漏掉正式版本。
        body = json.dumps({"filters":[{"criteria":[{"filterType":7, "value":key} for key in _EXTENSIONS],
                                       "pageNumber":1, "pageSize":len(_EXTENSIONS)}], "flags":0x10011}).encode()
    limit = _LIMIT
    if offset is not None:
        limit = 65536
        headers["Range"] = f"bytes=-{limit}" if offset == -1 else f"bytes={offset}-{offset+limit-1}"
    request = Request(url, headers=headers, data=body)
    try:
        with opener.open(request, timeout=6) as response:
            if response.geturl() != url or response.status != (206 if offset is not None else 200):
                raise ValueError("版本响应来源或状态不符")
            if offset is not None:
                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
                if not match:
                    raise ValueError("缺少包内读取区间")
                first,last,total = map(int,match.groups())
                start = max(0,total-limit) if offset == -1 else offset
                if first != start or last != min(start+limit,total)-1 or last < first:
                    raise ValueError("包内读取区间不符")
            data = response.read(limit + 1)
            if len(data) > limit or offset is not None and len(data) != last-first+1:
                raise ValueError("版本响应超过上限")
            return data
    except HTTPError as exc:
        exc.close()
        raise


def _fetch(url):
    """只读取 MSIX 尾部和清单所在区间。服务器不支持部分读取时不接收完整包。"""
    if url not in _MSIX.values():
        return _public_bytes(url).decode("utf-8-sig")
    name = b"AppxManifest.xml"
    tail = _public_bytes(url, -1)
    pos = tail.rfind(name) - 46
    if pos < 0 or tail[pos:pos+4] != b"PK\x01\x02":
        raise ValueError("清单不在受限读取范围")
    central = struct.unpack_from("<4s6H3I5H2I",tail,pos)
    crc,packed,size,name_size = central[7:11]
    if (name_size != len(name) or central[4] not in (0,8) or size > 262144
            or packed > 65536 or central[-1] == 0xffffffff):
        raise ValueError("不支持的清单结构")
    entry = _public_bytes(url, central[-1])
    header = struct.unpack_from("<4s5H3I2H", entry)
    start = 30 + header[-2] + header[-1]
    if (header[0] != b"PK\x03\x04" or header[3] != central[4] or header[2] & 1
            or entry[30:30+header[-2]] != name or start + packed > len(entry)):
        raise ValueError("清单条目不一致")
    raw = entry[start:start+packed]
    if header[3] == 8:
        inflater = zlib.decompressobj(-15)
        raw = inflater.decompress(raw, size+1)
        if not inflater.eof or inflater.unused_data:
            raise ValueError("清单未完整解压")
    if len(raw) != size or zlib.crc32(raw) != crc:
        raise ValueError("清单字节完整性核对失败")
    return raw.decode("utf-8-sig")


def _msix_version(text, arch):
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        return None
    identities = ET.fromstring(text).findall("{*}Identity")
    if len(identities) != 1 or identities[0].get("Name") != "OpenAI.Codex":
        return None
    if identities[0].get("ProcessorArchitecture") != arch:
        return None
    return _version(identities[0].get("Version"))


def _desktop_feed(text):
    """仅读取顶层版本与分批发布比例，不解析或跟随安装包地址。"""
    versions = re.findall(r"(?m)^version:[ \t]*([^\r\n]*)",text)
    if len(versions) != 1:
        return None
    version = _version(versions[0].strip().strip("\"'"),prerelease=True)
    percent = re.findall(r"(?m)^stagingPercentage:[ \t]*(\d{1,3})[ \t]*\r?$",text)
    if len(percent) > 1 or percent and int(percent[0]) > 100:
        return None
    return {"version":version,"staging_percentage":int(percent[0]) if percent else None}


class _DownloadPage(HTMLParser):
    """仅配对当前标题下的版本标签，不将其他产品的版本套用到 CLI。"""
    def __init__(self):
        super().__init__()
        self.heading = None
        self.product = None
        self.versions = {}

    def handle_starttag(self, tag, attrs):
        if tag in ("h1","h2","h3","h4"):
            self.heading = []
            self.product = None

    def handle_data(self, data):
        if self.heading is not None:
            self.heading.append(data)
        elif self.product and (version := _version(data)):
            self.versions.setdefault(self.product,set()).add(version)
            self.product = None

    def handle_endtag(self, tag):
        if tag in ("h1","h2","h3","h4") and self.heading is not None:
            title = " ".join("".join(self.heading).split()).casefold()
            self.product = _GOOGLE_TITLES.get(title)
            self.heading = None


def _google_versions(text):
    parser = _DownloadPage()
    parser.feed(text)
    parser.close()
    return {key: next(iter(versions)) for key,versions in parser.versions.items() if len(versions) == 1}


def _cli_version(text):
    data = json.loads(text)
    if not isinstance(data, dict) or not re.fullmatch(r"[0-9a-fA-F]{128}", str(data.get("sha512", ""))):
        return None
    return _version(data.get("version"))


def _github_version(text):
    data = json.loads(text)
    if not isinstance(data,dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        return None
    tag = data.get("tag_name")
    return _version(tag.removeprefix("rust-")) if isinstance(tag, str) else None


def _market_versions(text):
    data = json.loads(text)
    available = {}
    for result in data["results"]:
        for item in result["extensions"]:
            key = (item["publisher"]["publisherName"] + "." + item["extensionName"]).casefold()
            if key not in _EXTENSIONS:
                continue
            for row in item["versions"]:
                properties = row.get("properties")
                if not isinstance(properties, list):
                    continue
                if any(p.get("key") == "Microsoft.VisualStudio.Code.PreRelease" and
                       str(p.get("value")).casefold() != "false" for p in properties):
                    continue
                version = _version(row.get("version"))
                platform = row.get("targetPlatform") or "universal"
                if not version or platform != "universal" and not re.fullmatch(r"(?:win32|linux)-(?:arm64|x64)", platform):
                    continue
                by_platform = available.setdefault(key, {})
                if platform not in by_platform or compare_versions(by_platform[platform], version) == "update_available":
                    by_platform[platform] = version
    return available


def _lookup(url):
    try:
        raw = _fetch(url)
        if url == _GOOGLE:
            return _google_versions(raw)
        if url == _MARKETPLACE:
            return _market_versions(raw)
        if url in _NPM_URLS.values():
            pkg = json.loads(raw)
            name = next(_NPM[k] for k,v in _NPM_URLS.items() if v == url)
            return _version(pkg["version"], prerelease=True) if pkg["name"] == name else None
        if url == _PYPI:
            info = json.loads(raw)["info"]
            return _version(info["version"]) if info["name"] == "claude-agent-sdk" and not info.get("yanked") else None
        if url in _MSIX.values():
            arch = next(k for k,v in _MSIX.items() if v == url)
            return _msix_version(raw, arch)
        if url in _DSH_FEEDS.values():
            return _desktop_feed(raw)
        if url in _GITHUB.values():
            return _github_version(raw)
        return _cli_version(raw)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, HTTPException,
            struct.error, ET.ParseError, zlib.error):
        return None


def release_catalog(*, online: bool, systems: set[str], extensions: set[str]) -> dict[str, dict]:
    """同一次巡检只拉取一次固定元数据。异构宿主可传 windows:arm64 或 wsl:x64。"""
    catalog = {}

    def add(key, source, channel, version=None, *, manual=False, **details):
        status = "manual" if manual or not online else ("verified" if version else "unknown")
        catalog[key] = {"version":version, "source":source, "channel":channel, "status":status, **details}

    for key, (source, channel) in _MANUAL.items():
        add(key, source, channel, manual=True)
    arch_names = {"amd64":"x64", "x86_64":"x64", "x64":"x64","aarch64":"arm64","arm64":"arm64"}
    host_arch = arch_names.get(platform.machine().lower())
    targets = {}
    for item in sorted(systems):
        side, _, suffix = item.partition(":")
        if side in _PLATFORMS:
            arch = arch_names.get(suffix.lower()) if suffix else host_arch
            targets[side] = arch if targets.get(side,arch) == arch else None
    requested = {name.casefold() for name in extensions if isinstance(name, str)
                 and re.fullmatch(r"[A-Za-z0-9_-]{1,80}\.[A-Za-z0-9_-]{1,100}", name)}
    urls = {_GOOGLE, *_NPM_URLS.values(), _PYPI, *_GITHUB.values()}
    # 固定查询两种架构的公开源，当前机器架构只用于本地选择。
    for side in targets:
        urls.update((_AGY_CLI[side], _AGY_ARM[side]))
    if "windows" in targets:
        urls.update((*_MSIX.values(), *_DSH_FEEDS.values()))
    if requested.intersection(_EXTENSIONS):
        urls.add(_MARKETPLACE)
    results = {}
    if online:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = dict(zip(sorted(urls), pool.map(_lookup, sorted(urls))))

    google = results.get(_GOOGLE) or {}
    for key in sorted(set(_GOOGLE_TITLES.values())):
        if not key.startswith("extension:"):
            add(key, _GOOGLE, "google_download", google.get(key))
    for side, arch in targets.items():
        url = (_AGY_ARM if arch == "arm64" else _AGY_CLI)[side] if arch else _GOOGLE
        add("antigravity.cli:" + side, url, "platform_manifest",
            results.get(url) if arch else None, target_arch=arch)
    entries = [catalog["antigravity.cli:" + side] for side in targets]
    versions = {entry["version"] for entry in entries}
    version = next(iter(versions)) if len(versions) == 1 else None
    add("antigravity.cli", entries[0]["source"] if entries else _GOOGLE, "platform_manifest", version)
    for name,url in _GITHUB.items():
        add(name, url, "github_latest", results.get(url))
    for key,url in _NPM_URLS.items():
        add(key, url, "npm_latest", results.get(url))
    add("claude.sdk:python", _PYPI, "pypi_latest", results.get(_PYPI))
    if "windows" in targets:
        arch = targets["windows"]
        if arch in _MSIX:
            url = _MSIX[arch]
            add("codex.app:windows", url, "msix_package", results.get(url), target_arch=arch)
        for channel,url in _DSH_FEEDS.items():
            rec = results.get(url) or {}
            add("dsh.app:windows:" + channel, url, channel, rec.get("version") if arch == "x64" else None,
                target_arch="x64", staging_percentage=rec.get("staging_percentage"), manual=arch!="x64")
    market = results.get(_MARKETPLACE) or {}
    for ext in sorted(requested):
        key = "extension:" + ext
        if ext not in _EXTENSIONS:
            add(key, "https://marketplace.visualstudio.com/vscode", "manual", manual=True)
        elif ext not in market and key in google:
            add(key, _GOOGLE, "google_download", google[key])
            for side in targets:
                add(f"{key}:{side}", _GOOGLE, "google_download", google[key], target_arch="universal")
        else:
            by_platform = market.get(ext, {})
            versions = set()
            for side, arch in targets.items():
                platform_id = f"{_PLATFORMS[side]}-{arch}"
                version = by_platform.get(platform_id, by_platform.get("universal"))
                versions.add(version)
                add(f"{key}:{side}", _LISTINGS[ext], "marketplace_release", version,
                    target_arch=arch if platform_id in by_platform else "universal" if version else arch)
            if not targets:
                versions.update(by_platform.values())
            add(key, _LISTINGS[ext], "marketplace_release", next(iter(versions)) if len(versions) == 1 else None)
    return catalog

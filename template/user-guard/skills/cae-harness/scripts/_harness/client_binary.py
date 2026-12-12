# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""本机 CLI 来源和版本探测。返回的路径只供本地执行，公开报告须去除路径。"""

from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
import time


_WINDOWS = os.name == "nt"
_BANNERS = {
    "codex": r"codex(?:[- ]cli)?",
    "agy": r"(?:agy|antigravity)(?:[- ]cli)?",
    "claude": r"claude(?: code)?",
    "dsh": r"(?:dsh|deepseek(?:[- ]harness)?(?:[- ]cli)?)",
}
_VERSION = r"(\d{1,8}\.\d{1,8}\.\d{1,8}(?:-[a-z0-9.-]+)?(?:\+[a-z0-9.-]+)?)"


def _local(raw: str) -> bool:
    """检查原始路径和链接指向，拒绝跨机共享、设备名和 Windows 挂载盘。"""
    path = raw.replace("\\", "/")
    if not path or path.startswith("//") or "\x00" in path:
        return False
    if _WINDOWS:
        return bool(re.match(r"^[A-Za-z]:/", path)) and ":" not in path[2:]
    return path.startswith("/") and not re.match(r"^/mnt/[A-Za-z](?:/|$)", path)


def _allowed(name: str, raw: str) -> bool:
    if not _local(raw):
        return False
    if not _WINDOWS:
        return Path(raw).name == name
    path = PureWindowsPath(raw)
    flat = path.as_posix().lower()
    if "/microsoft/windowsapps/" in flat or "/windowsapps/" in flat and "/app/resources/" not in flat:
        return False
    if name == "codex" and path.parent.name.lower() in {"codex", "app"}:
        return False
    if path.suffix.lower() in (".cmd", ".bat") and re.search(r'[&|<>^%!"]', raw):
        return False
    return path.name.lower() in {name + ext for ext in (".exe", ".cmd", ".bat")}


def _search_dirs():
    for item in os.get_exec_path():
        item = item.strip('"') if _WINDOWS else item
        if _local(item):
            yield Path(item)


def windows_codex_package() -> tuple[str | None, str | None]:
    """通过注册表只读读取当前用户的 Codex 应用包位置，不启动外部进程且零磁盘写入。"""
    try:
        import winreg

        key_path = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
        locations = []
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as root_key:
            count = winreg.QueryInfoKey(root_key)[0]
            for idx in range(count):
                try:
                    sub_name = winreg.EnumKey(root_key, idx)
                except OSError:
                    continue
                identity = re.fullmatch(r"OpenAI\.Codex_(\d+(?:\.\d+){3})_[\w.-]+", sub_name, re.I)
                if not identity:
                    continue
                try:
                    with winreg.OpenKey(root_key, sub_name) as sub_key:
                        loc, _ = winreg.QueryValueEx(sub_key, "PackageRootFolder")
                except OSError:
                    continue
                if isinstance(loc, str) and _local(loc.strip()) and ".." not in Path(loc.strip()).parts:
                    ver = tuple(int(part) for part in identity[1].split("."))
                    locations.append((ver, loc.strip()))
        for _, location in sorted(locations, reverse=True):
            app = Path(location) / "app"
            cli, desktop = app / "resources/codex.exe", app / "Codex.exe"
            cli = str(cli) if cli.is_file() else None
            desktop = str(desktop) if desktop.is_file() else None
            if cli or desktop:
                return cli, desktop
    except (ImportError, OSError, ValueError):
        pass
    return None, None


def _system_dirs(name: str, home: Path, *, include_msix=True):
    if not _WINDOWS:
        if name == "dsh":
            yield Path("/opt/DeepSeek Harness/resources/runtime/cli/bin")
        yield Path("/usr/local/bin")
        yield Path("/usr/bin")
        return
    local = home / "AppData/Local"
    if home == Path.home():
        local = Path(os.environ.get("LOCALAPPDATA") or local)
    if name == "agy":
        yield local / "Programs/Antigravity/bin"
    elif name == "dsh":
        yield local / "Programs/DeepSeek Harness/resources/runtime/cli/bin"
        yield Path(os.environ.get("ProgramFiles") or "C:/Program Files") / "DeepSeek Harness/resources/runtime/cli/bin"
    elif name == "codex":
        root = local / "OpenAI/Codex/bin"
        if _local(str(root)):
            yield root
            try:
                yield from sorted(p.parent for p in root.glob("*/codex.exe"))
            except OSError:
                pass
        if include_msix and home == Path.home():
            bundled, _ = windows_codex_package()
            if bundled:
                yield Path(bundled).parent


def _dsh_override():
    return os.environ.get("CAE_DSH_BINARY", "").strip()


def _locations(name, home, candidates, override):
    if override:
        yield "override", Path(override).expanduser()
        return
    directories = [("path", directory) for directory in _search_dirs()]
    if name == "codex":
        directories.append(("standalone", home / ".local/share/codex-package/bin"))
        directories.append(("cargo", home / ".cargo/bin"))
    elif name == "agy":
        directories.append(("gemini", home / ".gemini/bin"))
    elif name == "claude":
        directories.append(("npm", home / ".npm-global/bin"))
        if _WINDOWS:
            directories.append(("npm", home / "AppData/Roaming/npm"))
    directories.append(("local", home / ".local/bin"))
    directories.extend(("system", d) for d in _system_dirs(name, home, include_msix=not candidates))
    for source, directory in directories:
        if (_WINDOWS and name == "codex" and source == "system"
                and directory.name.lower() == "resources" and directory.parent.name.lower() == "app"):
            yield "msix", directory / "codex.exe"
            continue
        for suffix in ((".exe", ".cmd", ".bat") if _WINDOWS else ("",)):
            yield source, directory / (name + suffix)
    for item in candidates:
        source, value = item if isinstance(item, tuple) else ("additional", item)
        if value:
            yield source, Path(value)


def _executable(name, path, cwd, home):
    def in_working_tree(candidate):
        # 用户可从主目录或卷根目录启动，此时仍须允许独立安装位置。
        return candidate.parent == cwd or (
            cwd != home and cwd.parent != cwd and candidate.is_relative_to(cwd))

    if not _allowed(name, str(path)) or in_working_tree(path):
        return None
    try:
        resolved = path.resolve(strict=True)
        if not _local(str(resolved)) or in_working_tree(resolved):
            return None
        if _WINDOWS:
            if not _allowed(name, str(resolved)):
                return None
        else:
            if resolved.suffix.lower() in (".exe", ".cmd", ".bat") or not os.access(path, os.X_OK):
                return None
            if resolved.name.lower() in ("antigravity", "antigravity ide", "deepseek harness", "cc-switch"):
                return None
        if resolved.is_file():
            return resolved
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _probe(name, path, timeout):
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "COMSPEC", "APPDATA", "LOCALAPPDATA",
        "PATH", "PATHEXT", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "PROGRAMFILES",
    }}
    env.update(DISABLE_AUTOUPDATER="1", NO_COLOR="1")
    try:
        proc = subprocess.run([str(path), "--version"], cwd=path.parent, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except (OSError, ValueError, subprocess.SubprocessError):
        return None, "launch_error"
    if proc.returncode:
        return None, "exit_error"
    pattern = rf"^(?:{_BANNERS[name]}[\s:]+)?(?:version[\s:]+)?v?{_VERSION}(?=$|[\s(])"
    for output in (proc.stdout, proc.stderr):
        if match := re.match(pattern, (output or "").strip(), re.IGNORECASE):
            return match[1], "ok"
    return None, "unknown_version"


def _rank(name, version):
    """按主、次和修订版本排序。相同版本下正式版高于 DSH 发布候选版。"""
    if not version:
        return None
    base, sep, pre = version.partition("+")[0].partition("-")
    numbers = tuple(map(int, base.split(".")))
    if not sep:
        return (*numbers, 1, 0)
    if name == "dsh" and (rc := re.fullmatch(r"rc\.(\d{1,8})", pre, re.IGNORECASE)):
        return (*numbers, 0, int(rc[1]))
    return None


def resolve_client_binary(name: str, *, home: Path | None = None, candidates=()) -> dict:
    """优先最新稳定版，DSH 同时接受 rc。同版本保持 PATH 顺序，附加候选可附来源标签。"""
    if name not in _BANNERS:
        raise ValueError("未知客户端名称")
    home = Path.home() if home is None else Path(home)
    cwd = Path.cwd().resolve()
    seen = set()
    rows = []
    deadline = time.monotonic() + 6
    override = _dsh_override() if name == "dsh" else None
    for source, path in _locations(name, home, candidates, override):
        resolved = _executable(name, path, cwd, home)
        if not resolved or resolved in seen:
            continue
        seen.add(resolved)
        remaining = deadline - time.monotonic()
        version, status = (_probe(name, path, min(2.0, remaining))
                           if remaining > 0 else (None, "budget_exhausted"))
        rows.append(dict(path=str(path), source=source, version=version, status=status))
    if not rows:
        return dict(path=None, version=None, candidates=[], status="not_found")
    ranked = {i: rank for i, row in enumerate(rows) if (rank := _rank(name, row["version"]))}
    verified = all(row["version"] for row in rows)
    if override and verified:
        selected = rows[0]
    elif ranked:
        selected = rows[max(ranked, key=ranked.get)]
    else:
        return dict(path=None, version=None, candidates=rows, status="prerelease_only" if verified else "unverified")
    return dict(path=selected["path"], version=selected["version"], candidates=rows,
                status="ok" if verified else "partial")

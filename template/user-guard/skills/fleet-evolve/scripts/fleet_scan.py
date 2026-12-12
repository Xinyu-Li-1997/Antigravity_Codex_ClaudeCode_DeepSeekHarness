# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""手动全量巡检。执行入口仅为上游 install.py --full-scan，不写配置、不发起模型任务。"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import platform
import re
import shutil
import subprocess

from _harness.upstream_audit import discover_installed_models
from surface_inventory import (
    CLIENT_SURFACES, EXTENSION_HOSTS, EXTENSION_HOST_SURFACES, local_inventory, _kind, _json, _read, _dsh_channel,
)
from surface_releases import compare_versions, release_catalog

CLIENTS = ("antigravity", "codex", "claude", "dsh")
EXTENSIONS = {"google.google-antigravity", "openai.chatgpt", "anthropic.claude-code"}
# 不能从本机推断的账号、第三方商店和嵌入式入口也须在报告中占位。
MANUAL = {
    "antigravity": ("visual_studio", "zed", "xcode", "eclipse", "browser"),
    "codex": ("web", "github", "xcode", "chatgpt"),
    "claude": ("web", "github", "browser"),
    "dsh": ("remote",),
}
PROBLEMS = (ValueError, OSError, subprocess.SubprocessError, TypeError, KeyError, RuntimeError)


def _version(raw):
    return raw if isinstance(raw, str) and re.fullmatch(
        r"[vV]?[0-9]{1,9}(?:\.[0-9]{1,9}){1,3}(?:[-+][a-zA-Z0-9.+-]{1,48})?", raw) else None


def _entry(client, surface, host, status, source, version=None, **extra):
    return dict(client=client, surface=surface, host=host, status=status,
                version=_version(version), source=source, **extra)


def _run(argv, timeout=8):
    proc = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                          encoding="utf-8", errors="strict", timeout=timeout, check=True)
    return proc.stdout.strip()


def _daemon(binary, system):
    status, version = "unknown", None
    if binary:
        try:
            data = json.loads(_run([binary, "app-server", "daemon", "version"]))
            if isinstance(data, dict):
                version = _version(data.get("appServerVersion"))
                if data.get("status") == "running" and version:
                    status = "running"
                elif data.get("status") in ("stopped", "not_running"):
                    status = "stopped"
        except PROBLEMS:
            pass
    return _entry("codex", "running_daemon", system, status, "app_server_version", version)


def _dir_count(path, files=False):
    # 仅统计直接子目录或卡片。拒绝跟随通往其他位置的目录链接。
    kind = _kind(path)
    if kind != "dir":
        return 0 if kind == "missing" else None
    try:
        return sum(1 for p in path.iterdir() if
                   (_kind(p) == "file" and p.suffix in {".toml", ".md"} if files else _kind(p) == "dir"))
    except FileNotFoundError:
        return 0
    except OSError:
        return None


def _roots(home):
    return {
        "antigravity": home / ".gemini/config/plugins/user-guard",
        "codex": Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser(),
        "claude": Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude").expanduser(),
        "dsh": Path(os.environ.get("DSH_HOME") or home / ".dsh").expanduser(),
    }


def _configuration(system, home, audit, models):
    summary = audit.get("summary", {})
    roots = _roots(home)
    plugin_dirs = {"antigravity": roots["antigravity"].parent, "codex": roots["codex"] / "plugins/cache",
                   "claude": roots["claude"] / "plugins/cache", "dsh": roots["dsh"] / "profiles"}
    rows = []
    for client in CLIENTS:
        info = audit.get(client, {})
        matrix = audit.get("capability_matrix", {}).get(client, {})
        evaluated = client in summary.get("evaluated_clients", ())
        drift = info.get("drift_files", []) + info.get("shared_skill_drift", [])
        status = ("unknown" if not evaluated or audit.get("read_errors") else
                  "drift" if drift else "aligned")
        rows.append(_entry(client, "managed", system, status, "audit_upgrade", info.get("installed_version"),
                           evaluated=evaluated, drift_count=len(drift), hook_protocol=matrix.get("hook_protocol"),
                           hooks_aligned=info.get("hooks_aligned"), missing_modes=len(matrix.get("missing_mode_guide_entries", [])),
                           signal_count=len(matrix.get("actionable_signals", [])),
                           skill_dirs=_dir_count(roots[client] / "skills"),
                           agent_files=_dir_count(roots[client] / "agents", True) if client != "dsh" else None))
        hints = models.get("clients", {}).get(client, {})
        evidence = Counter(m["evidence"] for m in hints.get("models", []))
        rows.append(_entry(client, "models", system, "observed" if evidence else "unknown", "discover_models",
                           by_evidence=dict(evidence), issue_count=len(hints.get("issues", [])),
                           aligned=info.get("model_aligned"), account_verified=False))
        count = _dir_count(plugin_dirs[client])
        source = {"dsh": "profile_dirs", "antigravity": "plugin_dirs"}.get(client, "plugin_cache_dirs")
        rows.append(_entry(client, "plugins", system, "unknown" if count is None else
                           "observed" if count else "not_found", source, count=count))
        for target in MANUAL[client]:
            rows.append(_entry(client, "integration", target, "manual", "vendor_or_account"))
    rows.append(_entry("dsh", "web", system, "manual", "cli_entrypoint",
                       cli_present=bool(audit.get("dsh", {}).get("version"))))
    return rows


def _local(root, api, system):
    home = Path.home()
    errors = []
    try:
        detection = api.detect_installed_apps(verify_cli=True, local_only=True)
        detection["local_only"] = True
    except PROBLEMS:
        errors.append("detection")
        detection = {}
    try:
        audit = api.audit_upgrade_status(root, detection=detection) if detection else {}
    except PROBLEMS:
        errors.append("audit_upgrade")
        audit = {}
    try:
        models = discover_installed_models(repo_root=root)
    except PROBLEMS:
        errors.append("discover_models")
        models = {}
    paths = {}
    for client in (*CLIENTS, "cc_switch"):
        item = detection.get(client, {})
        paths[client] = [v for v in (item.get("native_desktop_binary"),
                                    item.get("native_binary") if client == "cc_switch" else None) if v]
    try:
        environ = dict(os.environ)
        environ.setdefault("HOSTTYPE", platform.machine())
        rows = local_inventory(home, system=system, environ=environ, app_paths=paths,
                               read_version=api._read_desktop_app_version)
    except PROBLEMS:
        errors.append("local_inventory")
        rows = []
    for client in CLIENTS:
        info = detection.get(client, {})
        version = info.get("cli_version")
        hints = models.get("clients", {}).get(client, {})
        candidates = info.get("cli_candidates", [])
        status = "installed" if version else ("unknown" if not info or candidates else "not_found")
        rows.append(_entry(client, "cli", system, status, "client_binary", version,
                           selected_source=hints.get("cli_source"), candidates=candidates,
                           multiple_versions=bool(hints.get("version_conflict")),
                           selection=info.get("cli_selection_status")))
    # 桌面包内置 CLI 跟随桌面包发行，不能与独立 npm 入口相互替代。
    dsh = detection.get("dsh", {})
    app, cli = dsh.get("native_desktop_binary"), dsh.get("native_binary")
    if app and cli and Path(cli).is_relative_to(Path(app).parent / "resources/runtime/cli"):
        channel = _dsh_channel(Path(app))
        embedded = next(r for r in rows if r["client"] == "dsh" and r["surface"] == "cli")
        embedded.update(bundled=True, release_channel=channel)
    rows.append(_daemon(detection.get("codex", {}).get("native_binary"), system))
    rows.extend(_configuration(system, home, audit, models))
    rows.extend(_sdks(system, home))
    if system == "wsl":
        ide = shutil.which("antigravity-ide")
        if ide and re.match(r"^/mnt/[a-z]/", ide, re.I):
            rows.append(_entry("antigravity", "ide_launcher", system, "interop", "windows_path"))
    if audit.get("read_errors"):
        errors.append("audit_read_error")
    summary = audit.get("summary", {})
    trust = audit.get("codex", {}).get("hooks_trust", {})
    architecture = {"amd64":"x64", "x86_64":"x64", "aarch64":"arm64", "arm64":"arm64"}.get(
        platform.machine().casefold(), "unknown")
    return dict(system=system, architecture=architecture, rows=rows, errors=errors,
                audit={k: summary.get(k) for k in (
                    "all_aligned", "evaluated_clients", "skipped_clients", "capabilities_unverified",
                    "codex_trust", "codex_hash_verified", "cc_switch_legacy_detected", "recommended_actions")},
                trust={k: trust.get(k) for k in ("managed_count", "trusted_count", "hash_verified")},
                zotero_mcp=bool(detection.get("zotero_mcp_detected")))

def _user_sdk_version(name, home):
    """隔离解释器不添加用户目录到 sys.path，仅核对对应发行包的 METADATA。"""
    from email.parser import BytesHeaderParser
    import site
    root = Path(site.getusersitepackages())
    if not root.is_relative_to(home) or _kind(root) != "dir":
        return None
    versions = set()
    for folder in root.glob(name.replace("-", "_") + "-*.dist-info"):
        raw = _read(folder / "METADATA")
        if raw:
            metadata = BytesHeaderParser().parsebytes(raw)
            actual = str(metadata.get("Name", "")).casefold().replace("_", "-")
            version = _version(metadata.get("Version"))
            if actual == name and version:
                versions.add(version)
    if len(versions) > 1:
        raise ValueError("用户目录中存在多个同名 SDK 版本")
    return next(iter(versions), None)


def _sdks(system, home):
    """只读解释器包元数据和常见全局 npm 根目录，不加载 SDK 或遍历其他工程。"""
    from importlib.metadata import PackageNotFoundError, version
    for client, name in (("antigravity", "google-antigravity"), ("claude", "claude-agent-sdk")):
        source = "python_metadata"
        try:
            found = _user_sdk_version(name, home)
            if found:
                source = "python_user_metadata"
            else:
                found = _version(version(name))
            status = "installed" if found else "unknown"
        except PackageNotFoundError:
            status, found = "not_found", None
        except PROBLEMS:
            status, found = "unknown", None
        yield _entry(client, "sdk", "python", status, source, found)
    roots = ([Path(os.environ.get("APPDATA") or home / "AppData/Roaming") / "npm/node_modules",
              Path(os.environ.get("ProgramFiles") or "C:/Program Files") / "nodejs/node_modules"]
             if system == "windows" else
             [home / ".npm-global/lib/node_modules", home / ".local/lib/node_modules",
              Path("/usr/local/lib/node_modules"), Path("/usr/lib/node_modules")])
    for client, name in (("codex", "@openai/codex-sdk"), ("claude", "@anthropic-ai/claude-agent-sdk")):
        seen = False
        for directory in roots:
            path = directory / name / "package.json"
            if _kind(path) == "missing":
                continue
            meta = _json(path)
            value = _version(meta.get("version")) if isinstance(meta, dict) and meta.get("name") == name else None
            seen = True
            yield _entry(client, "sdk", "npm", "installed" if value else "unknown", "global_package", value)
        if not seen:
            yield _entry(client, "sdk", "npm", "not_found", "global_package")


def _coverage(env):
    system = env["system"]
    expected = {(c, s, system) for c in CLIENTS for s in ("cli", "models", "managed", "plugins")}
    expected.update((c, s, system) for c in CLIENTS for s in CLIENT_SURFACES[c] if s != "extension")
    expected.update(("shared", "extension_host", h) for h in EXTENSION_HOST_SURFACES)
    expected.update((c, "extension", h) for c in CLIENTS for h in EXTENSION_HOSTS)
    expected.update((c, "integration", h) for c in CLIENTS for h in MANUAL[c])
    expected.update({("codex", "running_daemon", system), ("dsh", "web", system),
                     ("antigravity", "sdk", "python"), ("claude", "sdk", "python"),
                     ("claude", "sdk", "npm"), ("codex", "sdk", "npm")})
    observed = {(r["client"], r["surface"], r["host"]) for r in env["rows"] if r.get("status")}
    return {"expected": len(expected), "reported": len(expected & observed),
            "missing": [".".join(key) for key in sorted(expected - observed)]}


def _sides(root, api, system):
    """禁止通过 shell 拼指令。对侧只做一次离线本地读取，避免递归联机和唤醒关机的发行版。"""
    if system == "linux":
        return
    if system == "wsl":
        wsl = "/mnt/c/Windows/System32/wsl.exe"
        try:
            path = _run(["/usr/bin/wslpath", "-w", str(root / "install.py")])
            python = shutil.which("python.exe")
            if (not re.match(r"^[a-zA-Z]:\\", path) or not python or
                    not re.match(r"^/mnt/[a-z]/", python, re.I) or
                    "/windowsapps/" in python.casefold() or Path(python).resolve().is_relative_to(root)):
                raise ValueError()
            yield "windows", [python, "-I", "-B", "-X", "utf8", path], None
        except PROBLEMS:
            yield "windows", None, "peer_interop_unavailable"
    else:
        wsl = str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/wsl.exe")
        if not Path(wsl).is_file():
            return
    installed = api._wsl_distro_list(wsl)
    running = api._wsl_distro_list(wsl, "--running")
    if installed is None or running is None:
        yield "wsl", None, "enumeration_failed"
        return
    for distro in dict.fromkeys(installed + running):
        if system == "wsl" and distro.casefold() == os.environ.get("WSL_DISTRO_NAME", "").casefold():
            continue
        if distro not in running:
            yield "wsl", None, "stopped"
        elif distro.casefold().startswith(("docker-desktop", "rancher-desktop")):
            yield "wsl", None, "managed_appliance"
        else:
            launcher = [wsl, "--distribution", distro, "--exec"]
            try:
                winpath = str(root / "install.py")
                if system == "wsl":
                    winpath = _run(["/usr/bin/wslpath", "-w", winpath])
                if not re.match(r"^[A-Za-z]:\\", winpath):
                    raise ValueError()
                mapped = _run(launcher + ["/usr/bin/wslpath", "-u", winpath])
                if not mapped.startswith("/") or "\n" in mapped:
                    raise ValueError()
                yield "wsl", launcher + ["/usr/bin/python3", "-I", "-B", "-X", "utf8", mapped], None
            except PROBLEMS:
                yield "wsl", None, "peer_path_unavailable"


# 对侧是独立进程。只接收已知的枚举、数量、版本和短构建摘要。
# 不转发对侧的路径、诊断正文、发布目录或中间比较结果。
_CLI_SOURCES = set("override path standalone cargo gemini npm local system additional msix".split())
_ROW_SOURCES = set("""
    product_mismatch ide_product desktop_metadata desktop_search ide_server_product legacy_language_server
    hub_server_package server_search daemon_search daemon_current daemon_release unreadable_package
    extensions_index extension_package index_without_package invalid_extension_index jetbrains_descriptor
    extension_search no_verified_extension_id vscode_product vscode_server_product vscode_search
    vscode_server_search audit_upgrade discover_models plugin_dirs profile_dirs plugin_cache_dirs
    vendor_or_account cli_entrypoint client_binary app_server_version python_metadata python_user_metadata
    global_package windows_path
""".split())
_ACTIONS = set("""
    sync_antigravity_plugin review_antigravity_models fix_antigravity_manifest sync_codex
    sync_codex_model_defaults refresh_codex_model_catalog review_codex_hook_trust fix_codex_package_isolation
    sync_claude sync_claude_model_defaults fix_claude_fallback_alias review_claude_router_primary sync_dsh
    sync_cc_router disable_ccswitch_prompts align_ccswitch_card start_cc_router inspect_ccswitch_schema
    review_ccswitch_schema repair_unreadable_configs
""".split())
_ERRORS = {"detection", "audit_upgrade", "discover_models", "local_inventory", "audit_read_error"}
_EVIDENCE = {"local_catalog", "client_config", "provider_config", "profile_candidate"}
_PLATFORMS = {"universal", "web", "unknown"} | {
    f"{os_name}-{arch}" for os_name in ("win32","linux","alpine","darwin")
    for arch in ("x64","ia32","arm64","armhf")}
_PEER_VERSION = re.compile(
    r"v?[0-9]{1,9}(?:\.[0-9]{1,9}){1,3}(?:-(?:rc|alpha|beta|preview)"
    r"(?:\.?[0-9]{1,9}(?:\.[0-9]{1,9}){0,3})?)?(?:\+[0-9]{1,12})?", re.I)


def _project(doc, rules, required=()):
    if not isinstance(doc, dict) or not all(key in doc for key in required):
        raise ValueError("缺少必要字段")
    projected = {}
    for key, rule in rules.items():
        if key not in doc:
            continue
        value = doc[key]
        if value is None and key not in required:
            projected[key] = None
            continue
        if rule is bool:
            valid = type(value) is bool
        elif rule is int:
            valid = type(value) is int and 0 <= value <= 2**31-1
        elif isinstance(rule, re.Pattern):
            valid = isinstance(value,str) and rule.fullmatch(value)
        elif isinstance(rule,list):
            valid = isinstance(value,list) and all(isinstance(v,str) and v in rule[0] for v in value)
        else:
            valid = isinstance(value,str) and value in rule
        if not valid:
            raise ValueError("报告字段格式不符")
        projected[key] = value
    return projected


def _project_row(row,system):
    fields = {
        "client": (*CLIENTS,"shared"), "source":_ROW_SOURCES, "version":_PEER_VERSION,
        "surface": {"app","cli","ide","ide_server","app_server","extension","extension_host",
                    "integration","models","managed","plugins","sdk","cc_switch","ide_launcher",
                    "web","daemon","running_daemon"},
        "host": {system,"python","npm",*EXTENSION_HOSTS,*EXTENSION_HOST_SURFACES,
                 *(h for names in MANUAL.values() for h in names),
                 *(h+"_portable" for h in EXTENSION_HOSTS)},
        "status": {"installed","unknown","observed","not_found","incompatible","running",
                   "stopped","cached","interop","aligned","drift","manual"},
        "release_channel":{"stable","nightly"}, "build_hash":re.compile("[a-f0-9]{16}"),
        "extension_id": EXTENSIONS | {"com.anthropic.code.plugin"}, "target_platform":_PLATFORMS,
        "selection":{"not_found","prerelease_only","unverified","ok","partial"},
        "selected_source":_CLI_SOURCES, "package_version":_PEER_VERSION,
        "hook_protocol":{"plugin_lifecycle_hooks","hooks_json_lifecycle","settings_json_lifecycle",
                         "no_lifecycle_hooks","lifecycle_hooks"},
        **dict.fromkeys(("evaluated","hooks_aligned","multiple_versions","aligned","cli_present",
                         "bundled","registered","pinned","prerelease","account_verified"),bool),
        **dict.fromkeys(("count","issue_count","missing_modes","signal_count","drift_count",
                         "skill_dirs","agent_files"),int),
    }
    out = _project(row,fields,("client","host","surface","status","source"))
    if "version" not in out or out.get("account_verified"):
        raise ValueError("版本缺失或声明了未经验证的账号")
    if "by_evidence" in row:
        values = row["by_evidence"]
        if not isinstance(values,dict) or not values.keys() <= _EVIDENCE:
            raise ValueError("未知证据类别")
        out["by_evidence"] = _project(values,dict.fromkeys(_EVIDENCE,int),values)
    if out["surface"] == "cli":
        candidates = row.get("candidates")
        if not isinstance(candidates,list):
            raise ValueError("客户端候选格式错误")
        rules = {"source":_CLI_SOURCES, "version":_PEER_VERSION, "selected":bool,
                 "distribution":{"msix_bundled","desktop_managed","desktop_bundled","standalone","npm","other"},
                 "status":{"ok","launch_error","timeout","exit_error","unknown_version","budget_exhausted"}}
        out["candidates"] = [_project(c,rules,("source","status")) for c in candidates]
    return out


def _peer_report(system, raw):
    doc = json.loads(raw)
    if (not isinstance(doc,dict) or type(doc.get("schema")) is not int or doc["schema"] != 1
            or doc.get("scope") != "local" or doc.get("online") is not False
            or not isinstance(doc.get("environments"),list)):
        raise ValueError("对侧巡检协议不符")
    env, = doc["environments"]
    summary = _project(doc["summary"],{"inventory_complete":bool},("inventory_complete",))
    out = _project(env,{"system":{system}, "errors":[_ERRORS], "architecture":{"x64","arm64","unknown"},
                        "zotero_mcp":bool}, ("system","errors","architecture"))
    if not isinstance(env.get("rows"),list):
        raise ValueError("缺少检测记录")
    out["rows"] = [_project_row(row,system) for row in env["rows"]]
    out["audit"] = _project(env.get("audit",{}),{
        "all_aligned":bool, "codex_hash_verified":bool, "cc_switch_legacy_detected":bool,
        "evaluated_clients":[CLIENTS], "skipped_clients":[CLIENTS], "capabilities_unverified":[CLIENTS],
        "codex_trust":{"slots_recorded","not_applicable","untrusted_or_partial","unrecorded"},
        "recommended_actions":[_ACTIONS]})
    out["trust"] = _project(env.get("trust",{}),{"managed_count":int,"trusted_count":int,"hash_verified":bool})
    if not summary["inventory_complete"]:
        out["errors"].append("partial_peer_scan")
    return out


def _peer(system, argv, reason):
    if argv:
        try:
            try:
                raw = _run([*argv, "--full-scan", "--offline", "--local-only"], timeout=100)
            except subprocess.CalledProcessError as exc:
                if exc.returncode != 2 or not exc.stdout:
                    raise
                raw = exc.stdout
        except PROBLEMS:
            reason = "peer_scan_failed"
        else:
            try:
                return _peer_report(system,raw)
            except (ValueError, TypeError, KeyError, RecursionError):
                reason = "invalid_peer_report"
    return dict(system=system, rows=[], errors=[reason], audit={})


def _sources(root):
    profile = json.loads((root / "template/user-guard/skills/cae-harness/fleet_profile.json").read_bytes())
    baselines = profile["client_capability_baselines"]["clients"]
    values = {}
    for c in CLIENTS:
        values[c + ".cli"] = baselines[c].get("tested_cli_version")
        values[c + ".app"] = baselines[c].get("tested_desktop_version")
    values["claude.cc_switch"] = profile["capability_ledger"]["auxiliary_releases"]["cc_switch"]["version"]
    return values


def _key(row, system):
    client, surface = row["client"], row["surface"]
    if client == "codex" and surface == "app" and system == "windows" and row.get("package_version"):
        return "codex.app:windows"
    if client == "dsh" and surface in ("app", "cli") and row.get("release_channel"):
        return f"dsh.app:{system}:" + row["release_channel"]
    if client == "dsh" and surface == "cli" and row.get("bundled"):
        return "dsh.app"
    if surface == "sdk" and client in {"claude", "codex"}:
        return f"{client}.sdk:" + row["host"]
    if surface == "extension":
        if row["host"] == "jetbrains":
            return client + ".extension:jetbrains"
        ext = row.get("extension_id")
        if ext in EXTENSIONS:
            return "extension:" + ext + ":" + system
    if client == "antigravity" and surface == "integration":
        return "antigravity.extension:" + row["host"]
    if surface == "cli" and client == "antigravity":
        return "antigravity.cli:" + system
    return client + "." + surface


def _match_ide(environments):
    desktop = [r for env in environments if env["system"] == "windows" for r in env["rows"]
               if r["status"] == "installed"]
    windows = [r for r in desktop if r["surface"] == "ide"]
    for env in environments:
        if env["system"] != "wsl":
            continue
        for row in env["rows"]:
            if row["surface"] == "ide_launcher" and len(windows) == 1:
                row.update(provider="windows", provider_version=windows[0]["version"])
            if row["surface"] == "extension_host" and row["host"].endswith("_server") and row["status"] == "installed":
                builds = {r["build_hash"] for r in desktop if r["surface"] == "extension_host"
                          and r["host"] == row["host"].removesuffix("_server") and r.get("build_hash")}
                key = row.get("build_hash")
                row["windows_editor"] = ("unknown" if not key or not builds else
                                         "build_matched" if key in builds else "different_build")
            if row["surface"] != "ide_server" or row["status"] == "not_found":
                continue
            key = row.get("build_hash")
            peers = [w for w in windows if row.get("version") and row["version"] == w["version"]]
            hashes = {w["build_hash"] for w in peers if w.get("build_hash")}
            row["windows_ide"] = ("other_version" if windows and not peers and row["version"] else
                                  "unknown" if not key or not hashes else
                                  "build_matched" if key in hashes else "build_mismatch")
        # 保留旧包以供回退。另有匹配的安装包时，旧构建不代表正在使用。
        for field in ("windows_ide", "windows_editor"):
            matched = {r["host"] for r in env["rows"] if r.get(field) == "build_matched"}
            for row in env["rows"]:
                if row["host"] in matched and row.get(field) in ("different_build", "other_version"):
                    if row["status"] == "installed":
                        row["status"] = "cached"


def _assess(env, catalog, baseline):
    for row in env["rows"]:
        # 对侧的中间报告是离线本地结果。先清除派生值，再按合并后的构建归属判定。
        for field in ("comparison", "compared_version", "release_key"):
            row.pop(field, None)
        key = _key(row, env["system"])
        if key not in catalog and ":" in key and key.startswith("extension:"):
            key = key.rsplit(":", 1)[0]
        if key in catalog:
            row["release_key"] = key
        ref = catalog.get(key, {})
        snapshot = baseline.get("dsh.app" if row.get("bundled") else row["client"] + "." + row["surface"])
        if snapshot and row.get("version"):
            row["baseline"] = snapshot
            row["vs_baseline"] = compare_versions(row["version"], snapshot)
        if row["status"] in {"running", "installed"}:
            current = row.get("package_version") if key == "codex.app:windows" else row["version"]
            row["compared_version"] = current
            row["comparison"] = (compare_versions(current, ref.get("version"))
                                 if ref.get("status") == "verified" and not row.get("prerelease") else "unknown")
        if row["surface"] == "cli":
            for cand in row["candidates"]:
                cand["vs_selected"] = compare_versions(cand.get("version"), row["version"])
        if row["surface"] in {"running_daemon", "daemon"}:
            selected = next((r["version"] for r in env["rows"] if r["surface"] == "cli"
                             and r["client"] == "codex"), None)
            row["vs_selected_cli"] = compare_versions(row.get("version"), selected)


def scan(root, api, *, offline, local_only):
    system = "windows" if os.name == "nt" else ("wsl" if api._is_wsl() else "linux")
    environments = [_local(root, api, system)]
    if not local_only:
        for side, command, reason in _sides(root, api, system):
            environments.append(_peer(side, command, reason))
    systems = {e["system"] + ":" + e.get("architecture", "unknown") for e in environments if e["rows"]}
    catalog = release_catalog(online=not offline, systems=systems,
                              extensions=set(EXTENSIONS))
    baseline = _sources(root)
    _match_ide(environments)
    updates, unverified, gaps, conflicts = [], [], [], []
    counts = Counter()
    for idx, env in enumerate(environments, 1):
        env["id"] = label = f"{env['system']}-{idx}"
        env["coverage"] = _coverage(env)
        _assess(env, catalog, baseline)
        if env["errors"] or env["coverage"]["missing"]:
            gaps.append(label)
        for row in env["rows"]:
            counts[row["status"]] += 1
            item = ".".join((label, row["client"], row["surface"], row["host"]))
            if (row.get("multiple_versions") or row.get("windows_editor") == "different_build" and row["status"] != "cached"
                    or row.get("windows_ide") in {"build_mismatch","other_version"} and row["status"] != "cached"
                    or row["status"] in {"installed", "running"} and row.get("vs_selected_cli") in
                    {"update_available", "newer_than_snapshot"}):
                conflicts.append(item)
            if row.get("comparison") == "update_available":
                updates.append(item)
            elif row.get("comparison") in ("unknown", "newer_than_snapshot") or row["status"] in (
                    "unknown", "manual", "incompatible", "drift") or row.get("windows_ide") == "build_mismatch":
                unverified.append(item)
    return dict(schema=1, scanned_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                scope="local" if local_only else "all", online=not offline,
                summary=dict(conflicts=conflicts, inventory_complete=not gaps, incomplete_environments=gaps,
                             status_counts=dict(counts), updates=updates, needs_review=unverified,
                             unavailable_sources=[k for k, v in catalog.items() if v["status"] == "unknown"]),
                environments=environments, releases=catalog)

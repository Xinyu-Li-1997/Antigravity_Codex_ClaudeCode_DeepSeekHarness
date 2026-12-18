# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""受管规则区段合并、动态子代理卡片生成与无 PreToolUse 钩子配置渲染。"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import re
import shlex
import sys
import tomllib
from pathlib import Path
from typing import Any

MANAGED_START = "<!-- user-guard:managed:start -->"
MANAGED_END = "<!-- user-guard:managed:end -->"
ZOTERO_ENV = {"ZOTERO_LOCAL": "true", "PYTHON_DOTENV_DISABLED": "1", "NO_PROXY": "localhost,127.0.0.1"}

_CLIENT_BLOCK_RE = re.compile(r"<!--\s*@client:([A-Za-z,|\s]+?)\s*-->([\s\S]*?)<!--\s*@/client\s*-->")
_PLATFORM_BLOCK_RE = re.compile(r"<!--\s*@platform:([A-Za-z,|\s]+?)\s*-->([\s\S]*?)<!--\s*@/platform\s*-->")
_MODE_BLOCK_RE = re.compile(r"<!--\s*@mode:([A-Za-z_,|\s]+?)\s*-->([\s\S]*?)<!--\s*@/mode\s*-->")
_LEFTOVER_DIRECTIVE_RE = re.compile(r"<!--\s*@/?(?:client|platform|mode)\b")
_LEFTOVER_PLACEHOLDER_RE = re.compile(r"\{\{[A-Za-z0-9_:]+\}\}")

_VALID_CLIENT_TAGS = frozenset({"antigravity", "agy", "codex", "claude", "dsh", "hooks"})
_VALID_PLATFORM_TAGS = frozenset({"windows", "posix", "linux", "wsl"})
_VALID_MODE_TAGS = frozenset({"full", "runtime_only"})

_CLIENT_SCOPES: dict[str, set[str]] = {
    "antigravity": {"antigravity", "agy", "hooks"},
    "codex": {"codex", "hooks"},
    "claude": {"claude", "hooks"},
    "dsh": {"dsh"},
}


@dataclass(frozen=True)
class RenderContext:
    client: str
    platform: str
    python_exe: str
    client_home: Path
    runtime_only: bool = False


def make_render_context(
    client: str,
    *,
    python_exe: str = "",
    client_home: Path | None = None,
    platform_name: str = "",
    runtime_only: bool = False,
) -> RenderContext:
    if client not in _CLIENT_SCOPES:
        raise ValueError(f"不支持的渲染客户端: {client}")
    plat = (platform_name or ("windows" if os.name == "nt" else "posix")).strip().lower()
    if plat in ("linux", "wsl", "darwin"):
        plat = "posix"
    if plat not in ("windows", "posix"):
        raise ValueError(f"不支持的目标平台: {platform_name}")
    default_home = (
        Path.home() / ".gemini/config/plugins/user-guard"
        if client == "antigravity"
        else Path.home() / f".{client}"
    )
    return RenderContext(
        client=client,
        platform=plat,
        python_exe=python_exe or sys.executable,
        client_home=client_home or default_home,
        runtime_only=runtime_only,
    )


def _as_context(client_or_ctx: str | RenderContext) -> RenderContext:
    if isinstance(client_or_ctx, RenderContext):
        return client_or_ctx
    return make_render_context(client_or_ctx)


def _format_script_cmd(ctx: RenderContext, rel_script: str) -> str:
    py_norm = ctx.python_exe.replace("\\", "/")
    skills_norm = (ctx.client_home / "skills").as_posix()
    script_norm = f"{skills_norm}/{rel_script.lstrip('/')}"
    if ctx.platform == "windows":
        return f'& "{py_norm}" -B -X utf8 "{script_norm}"'
    return f'"{py_norm}" -B -X utf8 "{script_norm}"'


def render_text(template_text: str, client_or_ctx: str | RenderContext) -> str:
    """按目标客户端与平台渲染条件块与固定占位符，严格拒绝未知标签、未闭合标记与残留占位符。"""
    ctx = _as_context(client_or_ctx)
    allowed_clients = _CLIENT_SCOPES[ctx.client]

    def _sub_client(match: re.Match[str]) -> str:
        tags = {t.strip().lower() for t in re.split(r"[,|]", match.group(1)) if t.strip()}
        unknown = tags - _VALID_CLIENT_TAGS
        if unknown:
            raise ValueError(f"模板包含未知 @client 标签: {sorted(unknown)}")
        return match.group(2) if (tags & allowed_clients) else ""

    def _sub_platform(match: re.Match[str]) -> str:
        tags = {t.strip().lower() for t in re.split(r"[,|]", match.group(1)) if t.strip()}
        unknown = tags - _VALID_PLATFORM_TAGS
        if unknown:
            raise ValueError(f"模板包含未知 @platform 标签: {sorted(unknown)}")
        norm_tags = {"posix" if t in ("linux", "wsl") else t for t in tags}
        return match.group(2) if (ctx.platform in norm_tags) else ""

    active_mode = "runtime_only" if ctx.runtime_only else "full"

    def _sub_mode(match: re.Match[str]) -> str:
        tags = {t.strip().lower() for t in re.split(r"[,|]", match.group(1)) if t.strip()}
        unknown = tags - _VALID_MODE_TAGS
        if unknown:
            raise ValueError(f"模板包含未知 @mode 标签: {sorted(unknown)}")
        return match.group(2) if (active_mode in tags) else ""

    rendered = _CLIENT_BLOCK_RE.sub(_sub_client, template_text)
    rendered = _PLATFORM_BLOCK_RE.sub(_sub_platform, rendered)
    rendered = _MODE_BLOCK_RE.sub(_sub_mode, rendered)
    if _LEFTOVER_DIRECTIVE_RE.search(rendered):
        raise ValueError(f"模板存在未闭合或格式错误的条件标记（client={ctx.client}, platform={ctx.platform}）")

    skills_norm = (ctx.client_home / "skills").as_posix()
    replacements = {
        "{{SHELL}}": "powershell" if ctx.platform == "windows" else "bash",
        "{{SKILLS_DIR}}": skills_norm,
        "{{PEER_CMD}}": _format_script_cmd(ctx, "cae-interop/scripts/peer_agent.py"),
        "{{HISTORY_CMD}}": _format_script_cmd(ctx, "cae-history/scripts/cae_history.py"),
        "{{AXIOMS_CMD}}": _format_script_cmd(ctx, "cae-axioms/scripts/cae_axioms.py"),
        "{{PEER_EXAMPLE_TARGET}}": "claude" if ctx.client == "codex" else "codex",
    }
    for token, value in replacements.items():
        if token in rendered:
            rendered = rendered.replace(token, value)

    leftover = _LEFTOVER_PLACEHOLDER_RE.findall(rendered)
    if leftover:
        raise ValueError(f"模板存在未解析的占位符: {sorted(set(leftover))}")

    return re.sub(r"\n{3,}", "\n\n", rendered).strip() + "\n"


def render_client_rules(template_text: str, client_or_ctx: str | RenderContext) -> str:
    """按目标客户端与平台渲染共用规则并确保带有受管区段起止标记。"""
    rendered = render_text(template_text, client_or_ctx)
    if MANAGED_START not in rendered:
        rendered = f"{MANAGED_START}\n{rendered}{MANAGED_END}\n"
    return rendered


def _managed_bounds(text: str) -> tuple[int, int] | None:
    """只接受一对独占整行且次序正确的标记，损坏时保留文件供人工检查。"""
    if MANAGED_START not in text and MANAGED_END not in text:
        return None
    start = text.find(MANAGED_START)
    end = text.find(MANAGED_END) + len(MANAGED_END)
    if (text.count(MANAGED_START) != 1 or text.count(MANAGED_END) != 1 or end <= start
            or (start and text[start - 1] not in "\r\n\ufeff")
            or (end < len(text) and text[end] not in "\r\n")):
        raise ValueError("规则文件的受管标记不完整、重复或顺序错误")
    return start, end


def merge_managed_fence(existing_text: str | None, managed_block: str) -> str:
    """仅替换标记之间的规则，保留原编码标记、行尾及正文空白。"""
    original = existing_text or ""
    bounds = _managed_bounds(original)
    line_end = re.search(r"\r\n|\r|\n", original)
    nl = line_end.group() if line_end else "\n"
    block = managed_block.strip().replace("\r\n", "\n").replace("\n", nl)
    if _managed_bounds(block) != (0, len(block)):
        raise ValueError("规则模板缺少完整的受管区段")
    if bounds:
        start, end = bounds
        return original[:start] + block + original[end:]
    prefix = "\ufeff" if original.startswith("\ufeff") else ""
    return prefix + block + nl + original[len(prefix):]


def strip_managed_fence(existing_text: str) -> str:
    """卸载时精确移除受管区段，完整保留用户自定义内容。"""
    bounds = _managed_bounds(existing_text)
    if bounds is None:
        return existing_text
    start, end = bounds
    suffix = re.sub(r"^(?:\r\n|\r|\n)", "", existing_text[end:], count=1)
    return existing_text[:start] + suffix


def _toml_str(value: str) -> str:
    out: list[str] = ['"']
    for ch in value:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\f":
            out.append("\\f")
        elif ch == "\r":
            out.append("\\r")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def render_agent_cards(spec_path: Path, client_or_ctx: str | RenderContext) -> dict[str, str]:
    """从唯一基准文件 agents_spec.json 动态生成各端代理卡片，按目标环境渲染命令并校验 TOML 合法性。"""
    ctx = _as_context(client_or_ctx)
    client = ctx.client
    if client == "dsh":
        return {}
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    agents: dict[str, Any] = spec.get("agents") or {}
    self_peer = {"antigravity": "peer-agy", "codex": "peer-codex", "claude": "peer-claude"}[client]
    files: dict[str, str] = {}

    for name, cfg in agents.items():
        if name == self_peer:
            continue
        summary = render_text(str(cfg.get("summary") or "").strip(), ctx).strip()
        intro = render_text(str(cfg.get("role_intro") or "").strip(), ctx).strip()
        invariants = [
            render_text(str(x).strip(), ctx).strip()
            for x in (cfg.get("core_invariants") or [])
            if str(x).strip()
        ]
        body = intro + "\n\n" + "\n".join(f"- {line}" for line in invariants) + "\n"

        if client == "antigravity":
            cmeta = cfg.get("antigravity") or {}
            tools = cmeta.get("tools") or []
            fm = [
                "---",
                f"name: {name}",
                f"description: {json.dumps(summary, ensure_ascii=False)}",
                f"subagent: {'true' if cmeta.get('subagent', True) else 'false'}",
                f"mainAgent: {'true' if cmeta.get('mainAgent', True) else 'false'}",
                f"tools: {json.dumps(tools, ensure_ascii=False)}",
                "---",
                "",
            ]
            files[f"{name}.md"] = "\n".join(fm) + body

        elif client == "claude":
            cmeta = cfg.get("claude") or {}
            tools = ", ".join(cmeta.get("tools") or [])
            disallowed = ", ".join(cmeta.get("disallowedTools") or [])
            fm = [
                "---",
                f"name: {name}",
                f"description: {json.dumps(summary, ensure_ascii=False)}",
                f"tools: {tools}",
            ]
            if disallowed:
                fm.append(f"disallowedTools: {disallowed}")
            if cmeta.get("permissionMode"):
                fm.append(f"permissionMode: {cmeta['permissionMode']}")
            if cmeta.get("maxTurns"):
                fm.append(f"maxTurns: {cmeta['maxTurns']}")
            if cmeta.get("model"):
                fm.append(f"model: {cmeta['model']}")
            fm.extend(["---", ""])
            files[f"{name}.md"] = "\n".join(fm) + body

        elif client == "codex":
            cmeta = cfg.get("codex") or {}
            sandbox = str(cmeta.get("sandbox_mode") or "read-only")
            safe_body = body.replace("\r\n", "\n").replace("\r", "\n").strip().replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
            lines = [
                f"name = {_toml_str(name)}",
                f"description = {_toml_str(summary)}",
                f"sandbox_mode = {_toml_str(sandbox)}",
                f'developer_instructions = """\n{safe_body}\n"""',
            ]
            feats = cmeta.get("features") or {}
            if feats:
                lines.append("")
                lines.append("[features]")
                for fk, fv in feats.items():
                    lines.append(f"{fk} = {'true' if fv else 'false'}")
            toml_text = "\n".join(lines) + "\n"
            tomllib.loads(toml_text)
            files[f"{name}.toml"] = toml_text

    return files


def _quoted_cmd(python_exe: str, script_path: str, extra: str) -> str:
    py_norm = python_exe.replace("\\", "/")
    sc_norm = script_path.replace("\\", "/")
    py = f'"{py_norm}"' if any(ch in py_norm for ch in (" ", "/", ":")) else py_norm
    sc = f'"{sc_norm}"' if any(ch in sc_norm for ch in (" ", "~", ":")) else sc_norm
    return f"{py} -X utf8 -I -B {sc} {extra}".strip()


def render_hooks_json(client: str, python_exe: str, client_home: Path | None = None) -> dict[str, Any]:
    """生成仅含会话连续性与历史归档事件的钩子配置（彻底移除 PreToolUse；DSH 显式返回空对象）。"""
    if client == "dsh":
        return {}
    if client == "antigravity":
        agy_hook = f"{client_home.as_posix()}/hooks/uguard_hook.py" if client_home else "./hooks/uguard_hook.py"
        return {
            "user-guard-lifecycle": {
                "SessionStart": [
                    {
                        "type": "command",
                        "command": _quoted_cmd(python_exe, agy_hook, "--client antigravity --event SessionStart"),
                        "timeout": 20,
                    }
                ],
                "PreInvocation": [
                    {
                        "type": "command",
                        "command": _quoted_cmd(python_exe, agy_hook, "--client antigravity --event PreInvocation"),
                        "timeout": 15,
                    }
                ],
                "Stop": [
                    {
                        "type": "command",
                        "command": _quoted_cmd(python_exe, agy_hook, "--client antigravity --event Stop"),
                        "timeout": 12,
                    }
                ],
            }
        }

    base = str((client_home or Path(f"~/.{client}")).as_posix())
    hook_script = f"{base}/hooks/uguard_hook.py"
    state_dir = f"{base}/hooks/state"
    log_dir = f"{base}/hooks/logs"

    def entry(event: str, timeout: int, msg: str) -> dict[str, Any]:
        extra = f'--client {client} --event {event} --state-dir "{state_dir}" --log-dir "{log_dir}"'
        return {"type": "command", "command": _quoted_cmd(python_exe, hook_script, extra), "timeout": timeout, "statusMessage": msg}

    return {
        "hooks": {
            "SessionStart": [{"matcher": "^(compact|resume)$", "hooks": [entry("SessionStart", 30, "静默恢复本会话用户原话与课题基准")]}],
            "PostCompact": [{"hooks": [entry("PostCompact", 10, "记录压缩计数与交接提示")]}],
            "UserPromptSubmit": [{"hooks": [entry("UserPromptSubmit", 10, "记录用户原话并注入课题基准")]}],
            "Stop": [{"hooks": [entry("Stop", 12, "检查空回复并触发轻量历史归档")]}],
        }
    }


_HOOK_SCRIPTS = {
    "uguard_hook.py", "status_guard.py", "reply_repeat_guard.py", "handoff_gate.py",
    "session_context_loader.py", "user_words.py",
}


def _read_settings(raw: str | None) -> dict[str, Any]:
    """修改配置前拒绝重复字段或非标准常量，避免重新序列化时丢失原意。"""
    def object_fields(pairs):
        values = {}
        for key, value in pairs:
            if key in values:
                raise ValueError("JSON 配置中含有重复字段")
            values[key] = value
        return values

    def invalid_constant(token):
        raise ValueError(f"配置中的常量 {token} 不符合 JSON 格式")

    if raw is None or not raw.strip():
        return {}
    data = json.loads(raw, object_pairs_hook=object_fields, parse_constant=invalid_constant)
    if not isinstance(data, dict):
        raise ValueError("JSON 配置的根节点必须为对象")
    return data


def _managed_command(command: Any, hooks_dir: Path | None) -> bool:
    """识别由 Python 直接执行的受管脚本，忽略参数或提示文字中的同名词。"""
    if not isinstance(command, str):
        return False
    try:
        tokens = shlex.split(command.replace("\\", "/"))
    except ValueError:
        return False
    if not tokens or not re.fullmatch(r"(?:python(?:3(?:\.\d+)?)?|py)(?:\.exe)?", Path(tokens[0]).name, re.I):
        return False
    it = iter(tokens[1:])
    for token in it:
        if token in ("-X", "-W"):
            next(it, None)
            continue
        if token in ("-c", "-m"):
            return False
        if token.startswith("-"):
            continue
        script = Path(token).expanduser()
        if script.name.lower() not in _HOOK_SCRIPTS:
            return False
        if script.parent in (Path("."), Path("hooks")):
            return True
        if hooks_dir is not None:
            norm_parent = str(script.parent).replace("\\", "/").rstrip("/").casefold()
            norm_hooks = str(hooks_dir.expanduser()).replace("\\", "/").rstrip("/").casefold()
            if norm_parent == norm_hooks:
                return True
        return False
    return False


def merge_settings_hooks(
    existing_raw: str | None,
    desired_hooks: dict[str, Any],
    *,
    remove_only: bool = False,
    hooks_dir: Path | None = None,
    section: str = "hooks",
) -> str:
    """逐条更新命令，保留同一匹配组中的个人钩子、匹配条件和其他配置。"""
    data = _read_settings(existing_raw)
    if not isinstance(data.get(section, {}), dict):
        raise ValueError(f"钩子配置根节点和 {section} 必须为 JSON 对象")
    if remove_only and not data.get(section):
        return existing_raw if existing_raw is not None else "{}"
    cleaned: dict[str, list[Any]] = {}
    for event, groups in data.get(section, {}).items():
        if not isinstance(groups, list):
            raise ValueError(f"事件 {event} 的钩子配置须为列表")
        kept = []
        for group in groups:
            if not isinstance(group, dict):
                raise ValueError(f"事件 {event} 的钩子条目须为对象")
            if "hooks" not in group:
                if not _managed_command(group.get("command"), hooks_dir):
                    kept.append(group)
                continue
            entries = group["hooks"]
            if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
                raise ValueError(f"事件 {event} 的 hooks 须为对象列表")
            custom = [e for e in entries if not _managed_command(e.get("command"), hooks_dir)]
            if custom or not entries:
                kept.append({**group, "hooks": custom})
        if kept or not groups:
            cleaned[event] = kept

    if not remove_only:
        for event, groups in desired_hooks.get(section, {}).items():
            cleaned.setdefault(event, []).extend(groups)
    result = dict(data)
    if cleaned:
        result[section] = cleaned
    else:
        result.pop(section, None)
    if existing_raw is not None and data == result:
        return existing_raw
    return json.dumps(result, ensure_ascii=False, indent=2) + "\n"


def _add_codex_hooks(text: str, parsed: dict[str, Any], nl: str) -> str:
    """以 TOML 解析结果检查表头、带引号的键和点号键，保留原文注释。"""
    features = parsed.get("features", {})
    if not isinstance(features, dict):
        raise ValueError("Codex features 必须为 TOML 表")
    if "codex_hooks" in features:
        return text
    expected = {**parsed, "features": {**features, "codex_hooks": True}}
    candidates = []
    for match in re.finditer(r"""(?m)^[ \t]*\[[ \t]*(?:features|'features'|"features")[ \t]*\][ \t]*(?:#[^\r\n]*)?(?=\r?$)""", text):
        pos = match.end()
        candidates.append(text[:pos] + nl + "codex_hooks = true" + text[pos:])
    if "features" not in parsed:
        candidates.append(text + (nl if text else "") + "[features]" + nl + "codex_hooks = true" + nl)
    else:
        candidates.append("features.codex_hooks = true" + nl + text)
        for match in re.finditer(r"""(?m)^[ \t]*(?:features|'features'|"features")[ \t]*=[ \t]*\{""", text):
            candidates.append(text[:match.end()] + "codex_hooks = true" +
                              (", " if features else "") + text[match.end():])
    for candidate in candidates:
        try:
            if tomllib.loads(candidate) == expected:
                return candidate
        except tomllib.TOMLDecodeError:
            continue
    raise ValueError("无法在保留现有 Codex 配置的前提下补齐 features.codex_hooks")


def _codex_inline_zotero_table(zotero_exe: str) -> str:
    env = ", ".join(f"{k} = {_toml_str(v)}" for k, v in ZOTERO_ENV.items())
    return f"{{command = {_toml_str(zotero_exe)}, env = {{{env}}}}}"


def merge_codex_config_toml(existing_raw: str | None, *, zotero_exe: str | None = None) -> str:
    """保留显式选择，仅补齐缺少的配置，提交前重新解析并核对内容。"""
    original = existing_raw or ""
    nl = "\r\n" if "\r\n" in original else "\n"
    parsed = tomllib.loads(original)
    text = _add_codex_hooks(original, parsed, nl)
    servers = parsed.get("mcp_servers", {})
    if zotero_exe and "mcp_servers" in parsed and not isinstance(servers, dict):
        raise ValueError("Codex 的 mcp_servers 必须为 TOML 表")
    if zotero_exe and isinstance(servers, dict) and "zotero" not in servers:
        expected = tomllib.loads(text)
        expected["mcp_servers"] = {**servers, "zotero": {"command": zotero_exe, "env": dict(ZOTERO_ENV)}}
        env_lines = nl.join(f"{k} = {_toml_str(v)}" for k, v in ZOTERO_ENV.items())
        candidates = [
            text + nl + "[mcp_servers.zotero]" + nl + f"command = {_toml_str(zotero_exe)}" + nl
            + nl + "[mcp_servers.zotero.env]" + nl + env_lines + nl,
        ]
        inline = _codex_inline_zotero_table(zotero_exe)
        for match in re.finditer(r"""(?m)^[ \t]*(?:mcp_servers|'mcp_servers'|"mcp_servers")[ \t]*=[ \t]*\{""", text):
            pos = match.end()
            candidates.append(text[:pos] + "zotero = " + inline + (", " if servers else "") + text[pos:])
        for candidate in candidates:
            try:
                if tomllib.loads(candidate) == expected:
                    return candidate
            except tomllib.TOMLDecodeError:
                continue
        raise ValueError("无法在保留现有 Codex 配置的前提下补齐 mcp_servers.zotero")
    return text


def merge_agy_zotero_mcp(existing_raw: str | None, zotero_exe: str | None) -> str | None:
    """仅在 Antigravity mcp_config.json 尚未配置 zotero 时补齐，已有则保持不动。"""
    if not zotero_exe:
        return None
    data = _read_settings(existing_raw)
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("mcpServers 必须为对象")
    if "zotero" in servers:
        return None
    servers["zotero"] = {"command": zotero_exe, "args": [], "env": dict(ZOTERO_ENV)}
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def merge_agy_plugin_enabled(existing_raw: str | None, *, remove_only: bool = False) -> str | None:
    """在 Antigravity config.json 中非破坏性确保 user-guard 插件启用状态，已有显式设置则保持原样。"""
    data = _read_settings(existing_raw)
    plugins = data.get("plugins", {})
    if not isinstance(plugins, dict) or not isinstance(plugins.get("user-guard", {}), dict):
        raise ValueError("Antigravity 的 plugins 与 user-guard 须为对象")
    ug = plugins.get("user-guard", {})
    if "enabled" in ug and type(ug["enabled"]) is not bool:
        raise ValueError("user-guard.enabled 须为布尔值")

    if remove_only:
        if "enabled" not in ug:
            return None
        ug.pop("enabled")
        if not ug:
            plugins.pop("user-guard")
        if not plugins:
            data.pop("plugins", None)
        return json.dumps(data, ensure_ascii=False, indent=2) + "\n"

    if "enabled" in ug:
        return None
    data["plugins"] = plugins
    plugins["user-guard"] = {**ug, "enabled": True}
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"

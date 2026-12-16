# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""受管规则区段合并、动态子代理卡片生成与无 PreToolUse 钩子配置渲染。"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import re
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


def merge_managed_fence(existing_text: str | None, managed_block: str) -> str:
    """非破坏性合并受管区段，保留起止标记外的用户自定义规则且重复合并完全幂等。"""
    block = managed_block.strip()
    if not existing_text or not existing_text.strip():
        return block + "\n"
    norm = existing_text.replace("\r\n", "\n").replace("\r", "\n")
    s_idx = norm.find(MANAGED_START)
    e_idx = norm.find(MANAGED_END, s_idx) if s_idx >= 0 else -1
    if s_idx >= 0 and e_idx >= 0:
        before = norm[:s_idx].strip()
        after = norm[e_idx + len(MANAGED_END) :].strip()
        parts = [p for p in (before, block, after) if p]
        return "\n\n".join(parts) + "\n"
    return block + "\n\n" + norm.strip() + "\n"


def strip_managed_fence(existing_text: str) -> str:
    """卸载时精确移除受管区段，完整保留用户自定义内容。"""
    norm = existing_text.replace("\r\n", "\n").replace("\r", "\n")
    s_idx = norm.find(MANAGED_START)
    e_idx = norm.find(MANAGED_END, s_idx) if s_idx >= 0 else -1
    if s_idx < 0 or e_idx < 0:
        return norm
    before = norm[:s_idx].rstrip()
    after = norm[e_idx + len(MANAGED_END) :].lstrip()
    parts = [p for p in (before, after) if p]
    return ("\n\n".join(parts) + "\n") if parts else ""


def _toml_str(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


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


def merge_claude_settings_hooks(existing_raw: str | None, desired_hooks: dict[str, Any], *, remove_only: bool = False) -> str:
    """在 Claude settings.json 中精准更新受管钩子（清除旧 PreToolUse），保留用户供应商配置与自定义钩子。"""
    data = json.loads(existing_raw) if (existing_raw and existing_raw.strip()) else {}
    if not isinstance(data, dict):
        raise ValueError("Claude settings.json 根节点必须为 JSON 对象")
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}

    managed_cmd_re = re.compile(
        r'(?:^|[\s"\'/\\])(?:hooks[/\\])?(?:uguard_hook|status_guard|reply_repeat_guard|handoff_gate|session_context_loader|user_words)\.py(?=$|[\s"\'])',
        re.I,
    )
    python_invoker_re = re.compile(r'(?:^|[\s"\'/\\])(?:python(?:3(?:\.\d+)?)?(?:\.exe)?|py(?:\.exe)?)(?=$|[\s"\'])', re.I)

    def _extract_commands(node: Any) -> list[str]:
        cmds: list[str] = []
        if isinstance(node, dict):
            if isinstance(node.get("command"), str):
                cmds.append(node["command"])
            for v in node.values():
                if isinstance(v, (dict, list)):
                    cmds.extend(_extract_commands(v))
        elif isinstance(node, list):
            for it in node:
                cmds.extend(_extract_commands(it))
        return cmds

    def _is_managed_item(item: Any) -> bool:
        for cmd in _extract_commands(item):
            norm = cmd.replace("\\", "/")
            if not managed_cmd_re.search(norm):
                continue
            if "hooks/" in norm.lower() or python_invoker_re.search(norm):
                return True
        return False

    cleaned: dict[str, list[Any]] = {}
    for ev, entries in hooks.items():
        if not isinstance(entries, list):
            continue
        kept = [it for it in entries if not _is_managed_item(it)]
        if kept:
            cleaned[ev] = kept

    if not remove_only:
        for ev, entries in (desired_hooks.get("hooks") or {}).items():
            cleaned.setdefault(ev, []).extend(entries)

    if cleaned:
        data["hooks"] = cleaned
    else:
        data.pop("hooks", None)
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def merge_codex_config_toml(existing_raw: str | None, *, zotero_exe: str | None = None) -> str:
    """非破坏性确保 Codex config.toml 开启 codex_hooks 并在缺失时补齐 Zotero MCP。"""
    text = (existing_raw or "").replace("\r\n", "\n").replace("\r", "\n")
    if not re.search(r"(?m)^\s*codex_hooks\s*=", text):
        if re.search(r"(?m)^\[features\]\s*$", text):
            text = re.sub(r"(?m)^(\[features\]\s*)$", r"\1\ncodex_hooks = true", text, count=1)
        else:
            text = (text.rstrip() + "\n\n[features]\ncodex_hooks = true\n").lstrip()

    if zotero_exe and not re.search(r"(?m)^\[mcp_servers\.zotero\]\s*$", text):
        env_lines = "\n".join(f"{k} = {_toml_str(v)}" for k, v in ZOTERO_ENV.items())
        block = f"\n[mcp_servers.zotero]\ncommand = {_toml_str(zotero_exe)}\n\n[mcp_servers.zotero.env]\n{env_lines}\n"
        text = text.rstrip() + "\n" + block

    return text.rstrip() + "\n"


def merge_agy_zotero_mcp(existing_raw: str | None, zotero_exe: str | None) -> str | None:
    """仅在 Antigravity mcp_config.json 尚未配置 zotero 时补齐，已有则保持不动。"""
    if not zotero_exe:
        return None
    data = json.loads(existing_raw) if (existing_raw and existing_raw.strip()) else {}
    if not isinstance(data, dict):
        raise ValueError("mcp_config.json 根节点必须为对象")
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict) or servers.get("zotero"):
        return None
    servers["zotero"] = {"command": zotero_exe, "args": [], "env": dict(ZOTERO_ENV)}
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def merge_agy_plugin_enabled(existing_raw: str | None, *, remove_only: bool = False) -> str | None:
    """在 Antigravity config.json 中非破坏性确保 user-guard 插件启用状态，已有显式设置则保持原样。"""
    data = json.loads(existing_raw) if (existing_raw and existing_raw.strip()) else {}
    if not isinstance(data, dict):
        raise ValueError("Antigravity config.json 根节点必须为对象")
    plugins = data.get("plugins")

    if remove_only:
        if not isinstance(plugins, dict) or "user-guard" not in plugins:
            return None
        updated_plugins = dict(plugins)
        updated_plugins.pop("user-guard", None)
        if updated_plugins:
            data["plugins"] = updated_plugins
        else:
            data.pop("plugins", None)
        return json.dumps(data, ensure_ascii=False, indent=2) + "\n"

    if not isinstance(plugins, dict):
        plugins = {}
        data["plugins"] = plugins
    ug = plugins.get("user-guard")
    if isinstance(ug, dict) and isinstance(ug.get("enabled"), bool):
        return None
    merged_ug = dict(ug) if isinstance(ug, dict) else {}
    merged_ug["enabled"] = True
    plugins["user-guard"] = merged_ug
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"

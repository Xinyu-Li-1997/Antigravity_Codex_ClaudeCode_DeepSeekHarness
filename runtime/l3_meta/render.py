# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""受管规则区段合并、动态子代理卡片、自定义命令渲染与无破坏客户端配置合并。"""

from __future__ import annotations

import copy
from dataclasses import dataclass
import json
import os
import re
import shlex
import sys
import tomllib
from pathlib import Path
from typing import Any

from runtime.l0_core import core
from runtime.l2_interop import catalog

MANAGED_START = "<!-- user-guard:managed:start -->"
MANAGED_END = "<!-- user-guard:managed:end -->"
MANAGED_COMMAND_MARKER = "<!-- user-guard:managed-command -->"
OPENCODE_OWNERSHIP_FILE = ".user-guard-opencode.json"
AGY_OWNERSHIP_FILE = ".user-guard-antigravity.json"
REPO_GITHUB_URL = "https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness"
ZOTERO_ENV = {"ZOTERO_LOCAL": "true", "PYTHON_DOTENV_DISABLED": "1", "NO_PROXY": "localhost,127.0.0.1"}
MANAGED_COMMAND_FILES: tuple[str, ...] = (
    "grill-me.md",
    "review.md",
    "clean-review.md",
    "peer-card.md",
    "self-check.md",
)

_CLIENT_BLOCK_RE = re.compile(r"<!--\s*@client:([A-Za-z,|\s]+?)\s*-->([\s\S]*?)<!--\s*@/client\s*-->")
_PLATFORM_BLOCK_RE = re.compile(r"<!--\s*@platform:([A-Za-z,|\s]+?)\s*-->([\s\S]*?)<!--\s*@/platform\s*-->")
_MODE_BLOCK_RE = re.compile(r"<!--\s*@mode:([A-Za-z_,|\s]+?)\s*-->([\s\S]*?)<!--\s*@/mode\s*-->")
_LEFTOVER_DIRECTIVE_RE = re.compile(r"<!--\s*@/?(?:client|platform|mode)\b")
_LEFTOVER_PLACEHOLDER_RE = re.compile(r"\{\{[A-Za-z0-9_:]+\}\}")

_VALID_CLIENT_TAGS = frozenset({"antigravity", "agy", "codex", "claude", "dsh", "opencode", "oc", "hooks"})
_VALID_PLATFORM_TAGS = frozenset({"windows", "posix", "linux", "wsl"})
_VALID_MODE_TAGS = frozenset({"full", "runtime_only"})

_CLIENT_SCOPES: dict[str, set[str]] = {
    "antigravity": {"antigravity", "agy", "hooks"},
    "codex": {"codex", "hooks"},
    "claude": {"claude", "hooks"},
    "dsh": {"dsh"},
    "opencode": {"opencode", "oc"},
}

_OPENCODE_MANAGED_PLUGIN = "-opencode.provider.openai-context-caps"
_OPENCODE_MANAGED_DEFAULTS: dict[str, Any] = {
    "$schema": "https://opencode.ai/config.json",
    "share": "disabled",
    "warming": False,
    "experimental": {
        "subagent_depth": 1,
    },
    "compaction": {
        "auto": True,
        "buffer": "15%",
    },
    "providers": {
        "openai": {
            "models": {
                "gpt-6.3-astra": {
                    "limit": {"context": 1050000, "input": 922000, "output": 128000},
                },
            },
        },
        "google-ai-plan": {
            "models": {
                "gemini-4-neon": {"limit": {"context": 1048576, "output": 65536}},
                "gemini-4-carbon": {"limit": {"context": 1048576, "output": 65536}},
                "gemini-4-hydrogen": {"limit": {"context": 1048576, "output": 65536}},
            },
        },
        "deepseek": {
            "package": "@opencode/ai/providers/openai-compatible",
            "baseURL": "https://api.deepseek.com/v1",
            "env": ["DEEPSEEK_API_KEY"],
            "compatibility": {
                "reasoningField": "reasoning_content",
                "requireReasoning": True,
                "maxTokensField": "max_tokens",
            },
            "models": {
                "deepseek-flash": {"limit": {"context": 1048576, "output": 393216}},
                "deepseek-v4-pro": {"limit": {"context": 1048576, "output": 393216}},
            },
        },
        "opencode": {
            "models": {
                "deepseek-v4.1-flash-free": {
                    "limit": {"context": 200000, "output": 32000},
                },
            },
        },
    },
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
    if client_home is not None:
        resolved_home = client_home
    elif client == "antigravity":
        resolved_home = Path.home() / ".gemini/config/plugins/user-guard"
    elif client == "opencode":
        resolved_home = core.strip_win_extended_drive(catalog.resolve_opencode_config_dir()).expanduser().absolute()
    else:
        resolved_home = Path.home() / f".{client}"
    return RenderContext(
        client=client,
        platform=plat,
        python_exe=python_exe or sys.executable,
        client_home=resolved_home,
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
            or (start and text[:start] != "\ufeff" and text[start - 1] not in "\r\n")
            or (start + len(MANAGED_START) >= len(text) or text[start + len(MANAGED_START)] not in "\r\n")
            or text[end - len(MANAGED_END) - 1] not in "\r\n"
            or (end < len(text) and text[end] not in "\r\n")):
        raise ValueError("规则文件的受管标记不完整、重复或顺序错误")
    return start, end


def merge_managed_fence(existing_text: str | None, managed_block: str) -> str:
    """仅替换标记之间的规则，保留原编码标记、行尾及正文空白。"""
    original = existing_text or ""
    bounds = _managed_bounds(original)
    line_end = re.search(r"\r\n|\r|\n", original)
    nl = line_end.group() if line_end else "\n"
    block = managed_block.strip("\r\n").replace("\r\n", "\n").replace("\n", nl)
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


def _format_opencode_permissions_yaml(perms: list[dict[str, Any]]) -> list[str]:
    if not perms:
        return []
    lines = ["permissions:"]
    for rule in perms:
        act = str(rule.get("action") or "*").strip()
        act_yaml = act if re.fullmatch(r"[A-Za-z0-9_.-]+", act) else json.dumps(act, ensure_ascii=False)
        res = str(rule.get("resource") or "*").strip()
        eff = str(rule.get("effect") or "deny").strip()
        lines.extend([
            f"  - action: {act_yaml}",
            f"    resource: {json.dumps(res, ensure_ascii=False)}",
            f"    effect: {eff}",
        ])
    return lines


def render_agent_cards(spec_path: Path, client_or_ctx: str | RenderContext) -> dict[str, str]:
    """从唯一基准文件 agents_spec.json 动态生成四端原生只读与净室代理卡片，并校验 TOML 语法与权限边界。"""
    ctx = _as_context(client_or_ctx)
    client = ctx.client
    if client == "dsh":
        return {}
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    agents: dict[str, Any] = spec.get("agents") or {}
    files: dict[str, str] = {}

    for name, cfg in agents.items():
        if name.startswith("peer-"):
            raise ValueError(f"禁止渲染已退役的跨端包装卡片: {name}")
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
            tools = list(cmeta.get("tools") or [])
            if "finish" in tools:
                raise ValueError(f"Antigravity 子代理卡片禁止声明未映射挂起工具 finish: {name}")
            fm = [
                "---",
                f"name: {name}",
                f"description: {json.dumps(summary, ensure_ascii=False)}",
                f"subagent: {'true' if cmeta.get('subagent', True) else 'false'}",
                f"mainAgent: {'true' if cmeta.get('mainAgent', False) else 'false'}",
            ]
            if "inheritCustomizations" in cmeta:
                fm.append(f"inheritCustomizations: {'true' if cmeta['inheritCustomizations'] else 'false'}")
            if "inheritMcp" in cmeta:
                fm.append(f"inheritMcp: {'true' if cmeta['inheritMcp'] else 'false'}")
            fm.extend([
                f"tools: {json.dumps(tools, ensure_ascii=False)}",
                "---",
                "",
            ])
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
            if cmeta.get("omitClaudeMd") is True:
                fm.append("omitClaudeMd: true")
            fm.extend(["---", ""])
            files[f"{name}.md"] = "\n".join(fm) + body

        elif client == "codex":
            cmeta = cfg.get("codex") or {}
            sandbox = str(cmeta.get("sandbox_mode") or "read-only")
            safe_body = body.replace("\r\n", "\n").replace("\r", "\n").strip().replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
            lines = [
                f"name = {_toml_str(name)}",
                f"description = {_toml_str(summary)}",
            ]
            if cmeta.get("model"):
                lines.append(f"model = {_toml_str(str(cmeta['model']))}")
            if cmeta.get("model_reasoning_effort"):
                lines.append(f"model_reasoning_effort = {_toml_str(str(cmeta['model_reasoning_effort']))}")
            lines.extend([
                f"sandbox_mode = {_toml_str(sandbox)}",
                f'developer_instructions = """\n{safe_body}\n"""',
            ])
            feats = cmeta.get("features") or {}
            if feats:
                lines.append("")
                lines.append("[features]")
                for fk, fv in feats.items():
                    lines.append(f"{fk} = {'true' if fv else 'false'}")
            toml_text = "\n".join(lines) + "\n"
            tomllib.loads(toml_text)
            files[f"{name}.toml"] = toml_text

        elif client == "opencode":
            cmeta = cfg.get("opencode") or {}
            mode = str(cmeta.get("mode") or "subagent").strip()
            fm = [
                "---",
                f"description: {json.dumps(summary, ensure_ascii=False)}",
                f"mode: {mode}",
            ]
            if cmeta.get("hidden") is True:
                fm.append("hidden: true")
            perms = [p for p in (cmeta.get("permissions") or []) if isinstance(p, dict)]
            fm.extend(_format_opencode_permissions_yaml(perms))
            fm.extend(["---", ""])
            files[f"{name}.md"] = "\n".join(fm) + body

    return files


def parse_command_template(raw_text: str, source_name: str = "") -> tuple[dict[str, Any], str]:
    """解析受管命令模板顶部的 YAML 元数据块（description、agent、subagent）与正文。"""
    norm = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    if not norm.startswith("---\n"):
        raise ValueError(f"命令模板缺少顶部 YAML 元数据块: {source_name}")
    end_idx = norm.find("\n---\n", 4)
    if end_idx < 0:
        raise ValueError(f"命令模板 YAML 元数据块未闭合: {source_name}")
    header_raw = norm[4:end_idx]
    body_raw = norm[end_idx + 5:]
    meta: dict[str, Any] = {}
    for raw_line in header_raw.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise ValueError(f"命令模板元数据行格式非法 ({source_name}): {raw_line!r}")
        key, val_raw = line.split(":", 1)
        k = key.strip()
        v = val_raw.strip()
        if not k or not v:
            raise ValueError(f"命令模板元数据键值不能为空 ({source_name}): {raw_line!r}")
        if v.startswith('"') and v.endswith('"'):
            meta[k] = json.loads(v)
        elif v in ("true", "false"):
            meta[k] = (v == "true")
        else:
            meta[k] = v
    if not isinstance(meta.get("description"), str) or not meta["description"].strip():
        raise ValueError(f"命令模板缺少非空 description: {source_name}")
    if not isinstance(meta.get("agent"), str) or not meta["agent"].strip():
        raise ValueError(f"命令模板缺少非空 agent: {source_name}")
    if type(meta.get("subagent")) is not bool:
        raise ValueError(f"命令模板 subagent 须为布尔值: {source_name}")
    if not body_raw.strip():
        raise ValueError(f"命令模板正文不能为空: {source_name}")
    return meta, body_raw


_DEPLOYED_MD_LINK_RE = re.compile(
    r"""(`[^`]*`)|(\[[^\]]+\]\()(?P<url><[^>\n]+>|[^)\s]+)(?P<tail>(?:\s+(?:"[^"]*"|'[^']*'))?\))"""
)


def rewrite_deployed_checklist_links(
    raw_markdown: str,
    *,
    plugin_version: str = "7.0.0",
    active_skills: set[str] | frozenset[str] = frozenset(),
) -> str:
    """将 docs/author-inquiry-checklist.md 中的仓内相对链接重写为受管技能相对路径或固定版本仓库链接。"""
    ver_clean = (plugin_version or "7.0.0").strip().lstrip("vV") or "7.0.0"
    tag_ref = f"V{ver_clean}"
    out_lines: list[str] = []
    in_fence = False

    def _replace_link(match: re.Match[str]) -> str:
        if match.group(1) is not None:
            return match.group(1)
        raw_url = match.group("url")
        wrapped = raw_url.startswith("<") and raw_url.endswith(">")
        inner = raw_url[1:-1] if wrapped else raw_url
        if inner.startswith(("http://", "https://", "mailto:", "file://", "conversation://", "#")):
            return match.group(0)
        path_part, sep, frag = inner.partition("#")
        suffix = f"#{frag}" if sep else ""
        repo_parts: list[str] = ["docs"]
        for seg in path_part.split("/"):
            if not seg or seg == ".":
                continue
            if seg == "..":
                if repo_parts:
                    repo_parts.pop()
            else:
                repo_parts.append(seg)
        if len(repo_parts) >= 4 and repo_parts[0] == "template" and repo_parts[1] == "skills" and repo_parts[2] in active_skills:
            rewritten = "../../" + "/".join(repo_parts[2:]) + suffix
        else:
            rewritten = f"{REPO_GITHUB_URL}/blob/{tag_ref}/{'/'.join(repo_parts)}{suffix}"
        final_url = f"<{rewritten}>" if wrapped else rewritten
        return f"{match.group(2)}{final_url}{match.group('tail')}"

    for line in raw_markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.strip().startswith(("```", "~~~")):
            in_fence = not in_fence
            out_lines.append(line)
            continue
        out_lines.append(line if in_fence else _DEPLOYED_MD_LINK_RE.sub(_replace_link, line))
    return "\n".join(out_lines)


def is_managed_command_file(raw: bytes) -> bool:
    """仅识别模板末尾独占一行的受管注释，保留正文中引用标记的私人命令。"""
    try:
        text = raw.decode("utf-8-sig").rstrip("\r\n")
    except UnicodeDecodeError:
        return False
    return text.endswith(("\n" + MANAGED_COMMAND_MARKER, "\r" + MANAGED_COMMAND_MARKER)) or text == MANAGED_COMMAND_MARKER


def render_command_templates(commands_dir: Path, client_or_ctx: str | RenderContext) -> dict[str, str]:
    """为 OpenCode（完整 V2 frontmatter）与 Claude Code 渲染受管自定义斜杠命令模板。"""
    ctx = _as_context(client_or_ctx)
    if ctx.client not in ("opencode", "claude"):
        return {}
    out: dict[str, str] = {}
    for fname in MANAGED_COMMAND_FILES:
        fpath = commands_dir / fname
        if not fpath.is_file():
            raise ValueError(f"缺少受管命令模板: {fpath}")
        meta, body_raw = parse_command_template(fpath.read_text(encoding="utf-8-sig"), fname)
        rendered_body = render_text(body_raw, ctx).replace(
            "(../../docs/author-inquiry-checklist.md)",
            "(../skills/cae-interop/references/author-inquiry-checklist.md)",
        )
        desc_json = json.dumps(str(meta["description"]).strip(), ensure_ascii=False)
        if ctx.client == "opencode":
            fm = [
                "---",
                f"description: {desc_json}",
                f"agent: {meta['agent']}",
                f"subagent: {'true' if meta['subagent'] else 'false'}",
                "---",
                "",
            ]
        else:
            fm = [
                "---",
                f"description: {desc_json}",
                "---",
                "",
            ]
        body_norm = rendered_body if rendered_body.endswith("\n") else (rendered_body + "\n")
        out[fname] = "\n".join(fm) + body_norm + "\n" + MANAGED_COMMAND_MARKER + "\n"
    return out


def render_agy_self_check_skill(commands_dir: Path, client_or_ctx: str | RenderContext) -> str:
    """为 Antigravity 渲染带 disable-model-invocation: true 的手动 /self-check 斜杠技能并重写清单相对链接。"""
    ctx = _as_context(client_or_ctx)
    fpath = commands_dir / "self-check.md"
    if not fpath.is_file():
        raise ValueError(f"缺少受管命令模板: {fpath}")
    meta, body_raw = parse_command_template(fpath.read_text(encoding="utf-8-sig"), "self-check.md")
    rendered_body = render_text(body_raw, ctx).replace(
        "(../../docs/author-inquiry-checklist.md)",
        "(../cae-interop/references/author-inquiry-checklist.md)",
    )
    base_desc = str(meta["description"]).strip().rstrip("。.")
    full_desc = f"{base_desc}。仅在用户显式输入斜杠命令时手动触发；常规自动推理回合勿加载。"
    fm = [
        "---",
        "name: self-check",
        f"description: {json.dumps(full_desc, ensure_ascii=False)}",
        "disable-model-invocation: true",
        "---",
        "",
    ]
    body_norm = rendered_body if rendered_body.endswith("\n") else (rendered_body + "\n")
    return "\n".join(fm) + "# 维护者元思维自检（手动斜杠技能）\n\n" + body_norm


_UNSAFE_CMD_PATH_CHARS = frozenset({"\x00", "\r", "\n", '"'})
_SHELL_QUOTE_CHARS = frozenset(" ~:()&;$'`|<>!*?[]{}")


def _validate_cmd_path(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or any(ch in value for ch in _UNSAFE_CMD_PATH_CHARS):
        raise ValueError(f"{label}包含非法控制字符或引号: {value!r}")
    return value


def _quoted_cmd(python_exe: str, script_path: str, extra: str) -> str:
    _validate_cmd_path(python_exe, "Python 解释器路径")
    _validate_cmd_path(script_path, "钩子脚本路径")
    py_norm = python_exe.replace("\\", "/")
    sc_norm = script_path.replace("\\", "/")
    py = f'"{py_norm}"' if any(ch in py_norm for ch in (*_SHELL_QUOTE_CHARS, "/")) else py_norm
    sc = f'"{sc_norm}"' if any(ch in sc_norm for ch in _SHELL_QUOTE_CHARS) else sc_norm
    return f"{py} -X utf8 -I -B {sc} {extra}".strip()


def render_hooks_json(client: str, python_exe: str, client_home: Path | None = None) -> dict[str, Any]:
    """生成仅含会话连续性与历史归档事件的钩子配置（彻底移除 PreToolUse；DSH 与 OpenCode 显式返回空对象）。"""
    if client in ("dsh", "opencode"):
        return {}
    _validate_cmd_path(python_exe, "Python 解释器路径")
    if client_home is not None:
        _validate_cmd_path(str(client_home), "客户端目录路径")
    if client == "antigravity":
        agy_hook = "./hooks/uguard_hook.py"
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
    _validate_cmd_path(base, "客户端目录路径")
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
    "background_status.py", "read_delegation_guard.py", "receipts_stop.py",
}

_CROSS_MACHINE_HOOKS_DIR_RE = re.compile(
    r"^(?:[a-z]:/users/[^/]+|/home/[^/]+|/users/[^/]+|/root|~)"
    r"/(?:\.claude|\.codex|\.gemini/config/plugins/user-guard)/hooks$",
    re.I,
)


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
        raw_script = Path(token)
        if raw_script.name.lower() not in _HOOK_SCRIPTS:
            return False
        raw_parent = str(raw_script.parent).replace("\\", "/").rstrip("/")
        if raw_script.parent in (Path("."), Path("hooks")):
            return True
        if _CROSS_MACHINE_HOOKS_DIR_RE.fullmatch(raw_parent):
            return True
        script = raw_script.expanduser()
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


def _merge_defaults_dict(target: dict[str, Any], defaults: dict[str, Any], *, path_prefix: str = "") -> dict[str, Any]:
    out = copy.deepcopy(target)
    for key, def_val in defaults.items():
        cur_path = f"{path_prefix}.{key}" if path_prefix else key
        if isinstance(def_val, dict):
            if key not in out:
                out[key] = copy.deepcopy(def_val)
            elif isinstance(out[key], dict):
                out[key] = _merge_defaults_dict(out[key], def_val, path_prefix=cur_path)
            else:
                raise ValueError(f"opencode.json 字段 {cur_path} 必须为 JSON 对象")
        else:
            if key not in out:
                out[key] = copy.deepcopy(def_val)
    return out


def _strip_defaults_dict(target: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(target)
    for key, def_val in defaults.items():
        if key not in out:
            continue
        cur_val = out[key]
        if isinstance(def_val, dict):
            if isinstance(cur_val, dict):
                cleaned_sub = _strip_defaults_dict(cur_val, def_val)
                if cleaned_sub:
                    out[key] = cleaned_sub
                else:
                    out.pop(key)
        else:
            if type(cur_val) is type(def_val) and cur_val == def_val:
                out.pop(key)
    return out


def _read_opencode_config(existing_text: str | None) -> dict[str, Any]:
    data = _read_settings(existing_text)
    if "plugins" in data and (
        not isinstance(data["plugins"], list) or not all(isinstance(x, str) for x in data["plugins"])
    ):
        raise ValueError("opencode.json 的 plugins 必须为字符串列表")
    for name in ("experimental", "compaction", "providers"):
        if name in data and not isinstance(data[name], dict):
            raise ValueError(f"opencode.json 的 {name} 必须为 JSON 对象")
    for obj in (data, data.get("experimental", {})):
        if "subagent_depth" in obj and type(obj["subagent_depth"]) is not int:
            raise ValueError("opencode.json 的 subagent_depth 必须为整数")
    return data


def merge_opencode_config(existing_text: str | None, *, strip: bool = False) -> str:
    """合并或比对默认配置。实际卸载应按归属清单调用 strip_opencode_config_with_ownership。"""
    if not strip:
        return build_opencode_ownership(existing_text)[0]
    if existing_text is None:
        return "{}\n"
    data = _read_opencode_config(existing_text)
    result = _strip_defaults_dict(data, _OPENCODE_MANAGED_DEFAULTS)
    if result.get("subagent_depth") == 1:
        result.pop("subagent_depth")
    if _OPENCODE_MANAGED_PLUGIN in result.get("plugins", []):
        result["plugins"].remove(_OPENCODE_MANAGED_PLUGIN)
        if not result["plugins"]:
            result.pop("plugins")
    if data == result:
        return existing_text
    return json.dumps(result, ensure_ascii=False, indent=2) + "\n"


def _migrate_opencode_depth(data: dict[str, Any], owned: set[tuple[str, ...]]) -> None:
    """先确定两处字段的归属，再迁移用户值。旧受管默认值由后续补齐步骤统一处理。"""
    old = ("subagent_depth",)
    new = ("experimental", "subagent_depth")
    legacy = data.pop("subagent_depth", None)
    current = data.get("experimental", {}).get("subagent_depth")
    managed_legacy = old in owned and legacy == 1
    owned.discard(old)
    if current != _OPENCODE_MANAGED_DEFAULTS["experimental"]["subagent_depth"]:
        owned.discard(new)
    if legacy is None or managed_legacy:
        return
    if current is not None and new not in owned and current != legacy:
        raise ValueError("opencode.json 的 subagent_depth 与 experimental.subagent_depth 用户设置冲突")
    data.setdefault("experimental", {})["subagent_depth"] = legacy
    owned.discard(new)


def _collect_all_leaf_paths(defaults: dict[str, Any], prefix: tuple[str, ...] = ()) -> list[list[str]]:
    out: list[list[str]] = []
    for key, val in defaults.items():
        cur = (*prefix, key)
        if isinstance(val, dict):
            out.extend(_collect_all_leaf_paths(val, cur))
        else:
            out.append(list(cur))
    return out


def _collect_added_leaf_paths(
    existing: dict[str, Any],
    defaults: dict[str, Any],
    preserved_empty: set[tuple[str, ...]],
    prefix: tuple[str, ...] = (),
) -> list[list[str]]:
    out: list[list[str]] = []
    for key, def_val in defaults.items():
        cur = (*prefix, key)
        if isinstance(def_val, dict):
            if key not in existing:
                out.extend(_collect_all_leaf_paths(def_val, cur))
            elif isinstance(existing[key], dict):
                if not existing[key]:
                    preserved_empty.add(cur)
                out.extend(_collect_added_leaf_paths(existing[key], def_val, preserved_empty, cur))
        elif key not in existing:
            out.append(list(cur))
    return sorted(out)


def _lookup_default_leaf(path_segs: list[str]) -> tuple[bool, Any]:
    if path_segs == ["subagent_depth"]:
        return True, 1  # 旧版清单可直接用于卸载，只回退其原位置的受管默认值。
    cur: Any = _OPENCODE_MANAGED_DEFAULTS
    for seg in path_segs:
        if not isinstance(cur, dict) or seg not in cur:
            return False, None
        cur = cur[seg]
    if isinstance(cur, dict):
        return False, None
    return True, cur


def parse_opencode_ownership(raw_text: str | None) -> dict[str, Any] | None:
    """解析并校验 .user-guard-opencode.json 归属清单。"""
    if raw_text is None:
        return None
    obj = _read_settings(raw_text)
    if type(obj.get("schema")) is not int or obj["schema"] != 1:
        raise ValueError("OpenCode 归属清单版本无效")
    created_file = obj.get("created_file")
    added_plugin = obj.get("added_plugin")
    if type(created_file) is not bool or type(added_plugin) is not bool:
        raise ValueError("OpenCode 归属清单字段类型无效")
    result: dict[str, Any] = {"schema": 1, "created_file": created_file, "added_plugin": added_plugin}
    for field in ("added_paths", "preserved_empty"):
        if field == "preserved_empty" and field not in obj:
            continue
        entries = obj.get(field)
        if not isinstance(entries, list):
            raise ValueError(f"OpenCode 归属清单 {field} 必须为列表")
        seen: set[tuple[str, ...]] = set()
        for entry in entries:
            if not isinstance(entry, list) or not entry or not all(isinstance(s, str) and s for s in entry):
                raise ValueError(f"OpenCode 归属清单 {field} 条目格式无效")
            seen.add(tuple(entry))
        result[field] = [list(p) for p in sorted(seen)]
    return result


def build_opencode_ownership(
    existing_oc_raw: str | None,
    existing_ownership_raw: str | None = None,
) -> tuple[str, str]:
    """先迁移用户配置，再以迁移后缺失的默认项更新归属清单。"""
    original = _read_opencode_config(existing_oc_raw)
    prev = parse_opencode_ownership(existing_ownership_raw)
    if existing_oc_raw is None:
        prev = None
    owned = {tuple(p) for p in prev["added_paths"]} if prev else set()
    # 旧清单无空容器记录。仅保存本次补入默认值的空对象和空插件列表的路径。
    preserved_empty = {tuple(p) for p in prev.get("preserved_empty", [])} if prev else set()
    if original.get("plugins") == []:
        preserved_empty.add(("plugins",))
    data = copy.deepcopy(original)
    _migrate_opencode_depth(data, owned)
    result = _merge_defaults_dict(data, _OPENCODE_MANAGED_DEFAULTS)
    owned.update(tuple(p) for p in _collect_added_leaf_paths(data, _OPENCODE_MANAGED_DEFAULTS, preserved_empty))
    plugins = result.setdefault("plugins", [])
    new_plugin = _OPENCODE_MANAGED_PLUGIN not in plugins
    if new_plugin:
        plugins.append(_OPENCODE_MANAGED_PLUGIN)
    merged_oc = existing_oc_raw if original == result and existing_oc_raw is not None else (
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
    ownership_obj = {
        "schema": 1,
        "created_file": prev["created_file"] if prev else existing_oc_raw is None,
        "added_paths": [list(p) for p in sorted(owned)],
        "added_plugin": new_plugin or bool(prev and prev["added_plugin"]),
    }
    if preserved_empty:
        ownership_obj["preserved_empty"] = [list(p) for p in sorted(preserved_empty)]
    if existing_ownership_raw is not None and _read_settings(existing_ownership_raw) == ownership_obj:
        return merged_oc, existing_ownership_raw
    return merged_oc, json.dumps(ownership_obj, ensure_ascii=False, indent=2) + "\n"


def strip_opencode_config_with_ownership(
    existing_text: str,
    ownership_raw: str | None,
) -> tuple[str, bool]:
    """按独立归属清单精确剥离本安装器写入的默认字段与插件；缺失归属清单时保留用户自配项且不误删文件。"""
    data = _read_opencode_config(existing_text)
    own = parse_opencode_ownership(ownership_raw)
    if own is None:
        return existing_text, False

    preserved_empty = {tuple(p) for p in own.get("preserved_empty", [])}
    result = copy.deepcopy(data)
    for path_segs in own["added_paths"]:
        ok_def, def_val = _lookup_default_leaf(path_segs)
        if not ok_def:
            continue
        trail: list[tuple[dict[str, Any], str]] = []
        cur: Any = result
        found = True
        for seg in path_segs[:-1]:
            if not isinstance(cur, dict) or seg not in cur or not isinstance(cur[seg], dict):
                found = False
                break
            trail.append((cur, seg))
            cur = cur[seg]
        leaf_key = path_segs[-1]
        if not found or not isinstance(cur, dict) or leaf_key not in cur:
            continue
        cur_val = cur[leaf_key]
        if type(cur_val) is type(def_val) and cur_val == def_val:
            cur.pop(leaf_key)
            for index in reversed(range(len(trail))):
                if tuple(path_segs[:index + 1]) in preserved_empty:
                    break
                parent_dict, parent_key = trail[index]
                if isinstance(parent_dict.get(parent_key), dict) and not parent_dict[parent_key]:
                    parent_dict.pop(parent_key)
                else:
                    break

    if own["added_plugin"] and "plugins" in result and isinstance(result["plugins"], list):
        if _OPENCODE_MANAGED_PLUGIN in result["plugins"]:
            kept_plugins = [p for p in result["plugins"] if p != _OPENCODE_MANAGED_PLUGIN]
            if kept_plugins or ("plugins",) in preserved_empty:
                result["plugins"] = kept_plugins
            else:
                result.pop("plugins")

    should_delete = bool(own["created_file"] and not result)
    if data == result:
        return existing_text, should_delete
    return json.dumps(result, ensure_ascii=False, indent=2) + "\n", should_delete


def _add_codex_hooks(text: str, parsed: dict[str, Any], nl: str) -> str:
    """以 TOML 解析结果检查表头、带引号的键和点号键，支持遗留 codex_hooks -> hooks 无损迁移并保留原文注释。"""
    features = parsed.get("features", {})
    if not isinstance(features, dict):
        raise ValueError("Codex features 必须为 TOML 表")
    if "hooks" in features:
        return text
    section_re = re.compile(
        r"""(?m)^[ \t]*\[[ \t]*(?:features|'features'|"features")[ \t]*\][ \t]*(?:#[^\r\n]*)?(?=\r?$)"""
    )
    if "codex_hooks" in features:
        if features["codex_hooks"] is not True:
            return text
        migrated_features = {k: v for k, v in features.items() if k != "codex_hooks"}
        migrated_features["hooks"] = True
        expected_migrated = {**parsed, "features": migrated_features}
        migrate_candidates: list[str] = []
        key_true_re = re.compile(
            r"""(?m)^([ \t]*)(?:codex_hooks|'codex_hooks'|"codex_hooks")([ \t]*=[ \t]*true\b)"""
        )
        for match in section_re.finditer(text):
            pos = match.end()
            migrate_candidates.append(text[:pos] + key_true_re.sub(r"\1hooks\2", text[pos:], count=1))
        dotted_re = re.compile(
            r"""(?m)^([ \t]*(?:features|'features'|"features")[ \t]*\.[ \t]*)(?:codex_hooks|'codex_hooks'|"codex_hooks")([ \t]*=[ \t]*true\b)"""
        )
        for match in dotted_re.finditer(text):
            migrate_candidates.append(
                text[:match.start()] + match.group(1) + "hooks" + match.group(2) + text[match.end():]
            )
        inline_re = re.compile(
            r"""(?m)^([ \t]*(?:features|'features'|"features")[ \t]*=[ \t]*\{[^\r\n]*?)(?:codex_hooks|'codex_hooks'|"codex_hooks")([ \t]*=[ \t]*true\b)"""
        )
        for match in inline_re.finditer(text):
            migrate_candidates.append(
                text[:match.start()] + match.group(1) + "hooks" + match.group(2) + text[match.end():]
            )
        migrate_candidates.append(key_true_re.sub(r"\1hooks\2", text, count=1))
        for candidate in migrate_candidates:
            if candidate == text:
                continue
            try:
                if tomllib.loads(candidate) == expected_migrated:
                    return candidate
            except tomllib.TOMLDecodeError:
                continue
        return text

    expected = {**parsed, "features": {**features, "hooks": True}}
    candidates = []
    for match in section_re.finditer(text):
        pos = match.end()
        candidates.append(text[:pos] + nl + "hooks = true" + text[pos:])
    if "features" not in parsed:
        sep = "" if not text else (nl if text.endswith(("\n", "\r")) else nl + nl)
        candidates.append(text + sep + "[features]" + nl + "hooks = true" + nl)
    else:
        candidates.append("features.hooks = true" + nl + text)
        for match in re.finditer(r"""(?m)^[ \t]*(?:features|'features'|"features")[ \t]*=[ \t]*\{""", text):
            candidates.append(text[:match.end()] + "hooks = true" +
                              (", " if features else "") + text[match.end():])
    for candidate in candidates:
        try:
            if tomllib.loads(candidate) == expected:
                return candidate
        except tomllib.TOMLDecodeError:
            continue
    raise ValueError("无法在保留现有 Codex 配置的前提下补齐 features.hooks")


def _has_zotero_server(servers: dict[str, Any]) -> bool:
    for key, val in servers.items():
        if str(key).strip().casefold() in ("zotero", "zotero-mcp", "zotero_mcp"):
            return True
        if isinstance(val, dict) and "zotero-mcp" in str(val.get("command") or "").casefold():
            return True
    return False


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
    if zotero_exe and isinstance(servers, dict) and not _has_zotero_server(servers):
        expected = tomllib.loads(text)
        expected["mcp_servers"] = {**servers, "zotero": {"command": zotero_exe, "env": dict(ZOTERO_ENV)}}
        env_lines = nl.join(f"{k} = {_toml_str(v)}" for k, v in ZOTERO_ENV.items())
        sep = "" if not text else (nl if text.endswith(("\n", "\r")) else nl + nl)
        candidates = [
            text + sep + "[mcp_servers.zotero]" + nl + f"command = {_toml_str(zotero_exe)}" + nl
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
    if _has_zotero_server(servers):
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

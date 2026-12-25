# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""受管规则区段合并、动态子代理卡片、跨 Shell 安全命令渲染与无破坏客户端配置合并。"""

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
USER_GUARD_MANIFEST_FILE = ".user-guard-manifest.json"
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
_VALID_PLATFORM_TAGS = frozenset({"windows", "win32", "posix", "linux", "wsl"})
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
}
_OPENCODE_RETIRED_DEFAULTS: dict[str, Any] = {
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


def _normalize_platform_name(platform_name: str = "") -> str:
    plat = (platform_name or ("windows" if os.name == "nt" else "posix")).strip().lower()
    if plat in ("posix", "linux", "wsl", "darwin"):
        return "posix"
    if plat in ("windows", "win32", "nt"):
        return "windows"
    raise ValueError(f"不支持的目标平台: {platform_name}")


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
    plat = _normalize_platform_name(platform_name)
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


_CONTROL_CMD_CHARS = frozenset({"\x00", "\r", "\n"})
_WIN_SHELL_QUOTE_CHARS = frozenset(" ~:()&;$'`|<>!*?[]{}")


def _validate_cmd_path(value: str, label: str, *, platform_name: str = "") -> str:
    plat = _normalize_platform_name(platform_name) if platform_name else ("windows" if os.name == "nt" else "posix")
    bad_chars = _CONTROL_CMD_CHARS | ({'"'} if plat == "windows" else set())
    if not isinstance(value, str) or not value.strip() or any(ch in value for ch in bad_chars):
        raise ValueError(f"{label}包含非法控制字符或引号: {value!r}")
    return value


def _git_bash_double_quote_arg(raw_path: str, *, always_quote: bool = False) -> str:
    """生成兼容 Windows Git Bash (POSIX sh) 与 cmd.exe 的正斜杠双引号参数（严禁 PowerShell & 调用符）。"""
    norm = raw_path.replace("\\", "/")
    escaped = norm.replace("$", "\\$").replace("`", "\\`")
    if always_quote or any(ch in norm for ch in _WIN_SHELL_QUOTE_CHARS):
        return f'"{escaped}"'
    return escaped


def _powershell_double_quote_arg(raw_path: str) -> str:
    """在 PowerShell 专属代码块内安全包裹双引号路径，转义反引号与 $ 防止子表达式展开。"""
    norm = raw_path.replace("\\", "/")
    escaped = norm.replace("`", "``").replace("$", "`$")
    return f'"{escaped}"'


def _posix_single_quote(token: str) -> str:
    """基于 shlex.quote 生成零双引号暴露的 POSIX 单引号转义（内部单引号采用 '\\'' 而非 '\"'\"'）。"""
    return shlex.quote(token).replace("'\"'\"'", "'\\''")


def format_posix_command(*tokens: str) -> str:
    """在 POSIX 平台下对全部命令参数统一执行单引号安全包裹，阻断反引号与 $ 展开注入。"""
    out: list[str] = []
    for idx, tok in enumerate(tokens):
        _validate_cmd_path(tok, f"POSIX 命令参数[{idx}]", platform_name="posix")
        out.append(_posix_single_quote(tok))
    return " ".join(out)


def _client_shell_tag(ctx: RenderContext) -> str:
    """返回目标客户端在目标平台上的代码块语言标记：Windows Claude 使用 Git Bash (sh)，其余 Windows 端使用 powershell。"""
    if ctx.platform == "posix":
        return "bash"
    if ctx.client == "claude":
        return "sh"
    return "powershell"


def _format_script_cmd(ctx: RenderContext, rel_script: str) -> str:
    _validate_cmd_path(ctx.python_exe, "Python 解释器路径", platform_name=ctx.platform)
    skills_norm = (ctx.client_home / "skills").as_posix()
    script_norm = f"{skills_norm}/{rel_script.lstrip('/')}"
    _validate_cmd_path(script_norm, "技能脚本路径", platform_name=ctx.platform)

    if ctx.platform == "posix":
        return f"{_posix_single_quote(ctx.python_exe)} -B -X utf8 {_posix_single_quote(script_norm)}"
    if ctx.client == "claude":
        py_q = _git_bash_double_quote_arg(ctx.python_exe, always_quote=True)
        sc_q = _git_bash_double_quote_arg(script_norm, always_quote=True)
        return f"{py_q} -B -X utf8 {sc_q}"
    py_ps = _powershell_double_quote_arg(ctx.python_exe)
    sc_ps = _powershell_double_quote_arg(script_norm)
    return f"& {py_ps} -B -X utf8 {sc_ps}"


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
        norm_tags = {"posix" if t in ("linux", "wsl") else ("windows" if t == "win32" else t) for t in tags}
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
        "{{SHELL}}": _client_shell_tag(ctx),
        "{{SKILLS_DIR}}": skills_norm,
        "{{PEER_CMD}}": _format_script_cmd(ctx, "cae-interop/scripts/peer_agent.py"),
        "{{SLICE_BUDGET_CMD}}": _format_script_cmd(ctx, "cae-interop/scripts/slice_budget.py"),
        "{{R6_VERIFY_CMD}}": _format_script_cmd(ctx, "cae-interop/scripts/r6_verify.py"),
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


def _yaml_scalar_or_key(token: str) -> str:
    return token if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", token) else json.dumps(token, ensure_ascii=False)


def _format_opencode_permission_yaml(perm: dict[str, Any]) -> list[str]:
    if not isinstance(perm, dict) or not perm:
        raise ValueError("OpenCode 子代理卡片必须声明非空 permission 映射对象")
    lines = ["permission:"]
    for key, val in perm.items():
        k_str = _yaml_scalar_or_key(str(key))
        if isinstance(val, dict):
            if not val:
                raise ValueError(f"OpenCode permission.{key} 子映射不能为空")
            lines.append(f"  {k_str}:")
            for sub_k, sub_v in val.items():
                if not isinstance(sub_v, str) or sub_v not in ("allow", "deny", "ask"):
                    raise ValueError(f"OpenCode permission.{key}.{sub_k} 动作值无效: {sub_v!r}")
                lines.append(f"    {_yaml_scalar_or_key(str(sub_k))}: {sub_v}")
        elif isinstance(val, str) and val in ("allow", "deny", "ask"):
            lines.append(f"  {k_str}: {val}")
        else:
            raise ValueError(f"OpenCode permission.{key} 值类型无效: {val!r}")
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
            if "search_web" in tools:
                raise ValueError(f"Antigravity 只读子代理卡片禁止声明外部检索工具 search_web: {name}")
            fm = [
                "---",
                f"name: {name}",
                f"description: {json.dumps(summary, ensure_ascii=False)}",
                f"subagent: {'true' if cmeta.get('subagent', True) else 'false'}",
                f"mainAgent: {'true' if cmeta.get('mainAgent', False) else 'false'}",
            ]
            if "inheritCustomizations" in cmeta:
                fm.append(f"inheritCustomizations: {'true' if cmeta['inheritCustomizations'] else 'false'}")
            fm.append(f"inheritMcp: {'true' if cmeta.get('inheritMcp', False) else 'false'}")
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
            if cmeta.get("model"):
                raise ValueError(f"Codex 只读子代理卡片须继承父会话模型，禁止硬编码 model: {name}")
            sandbox = str(cmeta.get("sandbox_mode") or "read-only")
            safe_body = body.replace("\r\n", "\n").replace("\r", "\n").strip().replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
            lines = [
                f"name = {_toml_str(name)}",
                f"description = {_toml_str(summary)}",
            ]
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
            if "permissions" in cmeta:
                raise ValueError(f"OpenCode 子代理卡片已废除旧 permissions 数组，须改用 permission 对象: {name}")
            mode = str(cmeta.get("mode") or "subagent").strip()
            fm = [
                "---",
                f"description: {json.dumps(summary, ensure_ascii=False)}",
                f"mode: {mode}",
            ]
            if cmeta.get("hidden") is True:
                fm.append("hidden: true")
            perm_obj = cmeta.get("permission")
            if not isinstance(perm_obj, dict):
                raise ValueError(f"OpenCode 子代理卡片缺少 permission 对象: {name}")
            fm.extend(_format_opencode_permission_yaml(perm_obj))
            fm.extend(["---", ""])
            files[f"{name}.md"] = "\n".join(fm) + body

    return files


def is_managed_command_file(raw: bytes) -> bool:
    """仅识别模板末尾独占一行的受管注释，保留正文中引用标记的私人命令。"""
    try:
        text = raw.decode("utf-8-sig").rstrip("\r\n")
    except UnicodeDecodeError:
        return False
    return text.endswith(("\n" + MANAGED_COMMAND_MARKER, "\r" + MANAGED_COMMAND_MARKER)) or text == MANAGED_COMMAND_MARKER


def _infer_hook_platform(python_exe: str, platform_name: str = "") -> str:
    if platform_name and platform_name.strip():
        return _normalize_platform_name(platform_name)
    if isinstance(python_exe, str) and python_exe.startswith("/") and not python_exe.startswith("//"):
        return "posix"
    return _normalize_platform_name("")


def _quoted_cmd(
    python_exe: str,
    script_path: str,
    extra_args: list[str] | str,
    *,
    platform_name: str = "",
    client: str = "",
) -> str:
    """按目标平台与客户端执行器 Shell 渲染安全钩子命令：POSIX 使用 shlex.quote 单引号，Windows 使用双引号无 & 前缀。"""
    plat = _infer_hook_platform(python_exe, platform_name)
    _validate_cmd_path(python_exe, "Python 解释器路径", platform_name=plat)
    _validate_cmd_path(script_path, "钩子脚本路径", platform_name=plat)

    if isinstance(extra_args, str):
        extra_str = extra_args.strip()
        extra_tokens: list[str] | None = None
    else:
        extra_tokens = [str(x) for x in extra_args]
        extra_str = ""

    if plat == "posix":
        py_q = _posix_single_quote(python_exe)
        sc_q = _posix_single_quote(script_path)
        if extra_tokens is not None:
            tail = " ".join(_posix_single_quote(tok) for tok in extra_tokens)
        else:
            tail = extra_str
        return f"{py_q} -X utf8 -I -B {sc_q} {tail}".strip()

    # Windows (Claude Code 为 Git Bash POSIX sh，Antigravity 与 Codex 为原生/cmd 兼容执行器；均严禁 & 调用符前缀)
    py_norm = python_exe.replace("\\", "/")
    sc_norm = script_path.replace("\\", "/")
    if client == "claude":
        py_q = _git_bash_double_quote_arg(py_norm, always_quote=any(ch in py_norm for ch in (*_WIN_SHELL_QUOTE_CHARS, "/")))
        sc_q = _git_bash_double_quote_arg(sc_norm, always_quote=any(ch in sc_norm for ch in _WIN_SHELL_QUOTE_CHARS))
        if extra_tokens is not None:
            tail_parts = [
                _git_bash_double_quote_arg(tok, always_quote=any(ch in tok for ch in (*_WIN_SHELL_QUOTE_CHARS, "/")))
                if (idx > 0 and extra_tokens[idx - 1] == "--state-dir")
                else tok
                for idx, tok in enumerate(extra_tokens)
            ]
            tail = " ".join(tail_parts)
        else:
            tail = extra_str
        return f"{py_q} -X utf8 -I -B {sc_q} {tail}".strip()

    py_q = f'"{py_norm}"' if any(ch in py_norm for ch in (*_WIN_SHELL_QUOTE_CHARS, "/")) else py_norm
    sc_q = f'"{sc_norm}"' if any(ch in sc_norm for ch in _WIN_SHELL_QUOTE_CHARS) else sc_norm
    if extra_tokens is not None:
        tail_parts = []
        for idx, tok in enumerate(extra_tokens):
            if idx > 0 and extra_tokens[idx - 1] == "--state-dir":
                t_norm = tok.replace("\\", "/")
                tail_parts.append(f'"{t_norm}"')
            else:
                tail_parts.append(tok)
        tail = " ".join(tail_parts)
    else:
        tail = extra_str
    return f"{py_q} -X utf8 -I -B {sc_q} {tail}".strip()


def render_hooks_json(
    client: str,
    python_exe: str,
    client_home: Path | None = None,
    *,
    platform_name: str = "",
) -> dict[str, Any]:
    """生成仅含连续性恢复与历史归档事件的钩子配置（退订 PostCompact，移除 --log-dir，全源接管 SessionStart）。"""
    if client in ("dsh", "opencode"):
        return {}
    plat = _infer_hook_platform(python_exe, platform_name)
    _validate_cmd_path(python_exe, "Python 解释器路径", platform_name=plat)
    if client_home is not None:
        _validate_cmd_path(str(client_home), "客户端目录路径", platform_name=plat)

    if client == "antigravity":
        agy_hook = "./hooks/uguard_hook.py"
        return {
            "user-guard-lifecycle": {
                "SessionStart": [
                    {
                        "type": "command",
                        "command": _quoted_cmd(
                            python_exe,
                            agy_hook,
                            ["--client", "antigravity", "--event", "SessionStart"],
                            platform_name=plat,
                            client="antigravity",
                        ),
                        "timeout": 20,
                    }
                ],
                "PreInvocation": [
                    {
                        "type": "command",
                        "command": _quoted_cmd(
                            python_exe,
                            agy_hook,
                            ["--client", "antigravity", "--event", "PreInvocation"],
                            platform_name=plat,
                            client="antigravity",
                        ),
                        "timeout": 15,
                    }
                ],
                "Stop": [
                    {
                        "type": "command",
                        "command": _quoted_cmd(
                            python_exe,
                            agy_hook,
                            ["--client", "antigravity", "--event", "Stop"],
                            platform_name=plat,
                            client="antigravity",
                        ),
                        "timeout": 12,
                    }
                ],
            }
        }

    base = str((client_home or Path(f"~/.{client}")).as_posix())
    _validate_cmd_path(base, "客户端目录路径", platform_name=plat)
    hook_script = f"{base}/hooks/uguard_hook.py"
    state_dir = f"{base}/hooks/state"

    def entry(event: str, timeout: int, msg: str) -> dict[str, Any]:
        extra = ["--client", client, "--event", event, "--state-dir", state_dir]
        return {
            "type": "command",
            "command": _quoted_cmd(python_exe, hook_script, extra, platform_name=plat, client=client),
            "timeout": timeout,
            "statusMessage": msg,
        }

    return {
        "hooks": {
            "SessionStart": [{"hooks": [entry("SessionStart", 30, "静默恢复本会话用户原话与课题基准")]}],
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
    _strip_retired_opencode_providers(result, owned_paths=None, preserved_empty=set())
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


def _lookup_leaf_in_dict(root_dict: dict[str, Any], path_segs: list[str] | tuple[str, ...]) -> tuple[bool, Any]:
    cur: Any = root_dict
    for seg in path_segs:
        if not isinstance(cur, dict) or seg not in cur:
            return False, None
        cur = cur[seg]
    if isinstance(cur, dict):
        return False, None
    return True, cur


def _lookup_default_leaf(path_segs: list[str]) -> tuple[bool, Any]:
    if path_segs == ["subagent_depth"]:
        return True, 1
    ok, val = _lookup_leaf_in_dict(_OPENCODE_MANAGED_DEFAULTS, path_segs)
    if ok:
        return True, val
    return _lookup_leaf_in_dict(_OPENCODE_RETIRED_DEFAULTS, path_segs)


def _pop_leaf_if_equal(
    root: dict[str, Any],
    path_segs: tuple[str, ...],
    expected_val: Any,
    preserved_empty: set[tuple[str, ...]],
    *,
    stop_depth: int = 0,
) -> bool:
    trail: list[tuple[dict[str, Any], str]] = []
    cur: Any = root
    for seg in path_segs[:-1]:
        if not isinstance(cur, dict) or seg not in cur or not isinstance(cur[seg], dict):
            return False
        trail.append((cur, seg))
        cur = cur[seg]
    leaf_key = path_segs[-1]
    if not isinstance(cur, dict) or leaf_key not in cur:
        return False
    cur_val = cur[leaf_key]
    if not (type(cur_val) is type(expected_val) and cur_val == expected_val):
        return False
    cur.pop(leaf_key)
    for index in reversed(range(stop_depth, len(trail))):
        if path_segs[: index + 1] in preserved_empty:
            break
        parent_dict, parent_key = trail[index]
        if isinstance(parent_dict.get(parent_key), dict) and not parent_dict[parent_key]:
            parent_dict.pop(parent_key)
        else:
            break
    return True


def _strip_retired_opencode_providers(
    result: dict[str, Any],
    *,
    owned_paths: set[tuple[str, ...]] | None,
    preserved_empty: set[tuple[str, ...]],
) -> None:
    """按供应商级原子规则剥离已退役的 providers.* 默认项，存在保留模型或非受管兄弟键时整组保留协议元数据。"""
    providers = result.get("providers")
    if not isinstance(providers, dict):
        return
    retired_providers = _OPENCODE_RETIRED_DEFAULTS.get("providers")
    if not isinstance(retired_providers, dict):
        return

    touched_any = False
    for prov, prov_defaults in retired_providers.items():
        if prov not in providers or not isinstance(providers[prov], dict):
            continue
        prov_obj = providers[prov]
        touched_prov = False

        # 1. 先剥离值仍等于已退役默认项的 providers.<prov>.models.<m>.* 叶子，models 变空且未受保护则弹出
        models_defaults = prov_defaults.get("models")
        if isinstance(models_defaults, dict):
            for leaf_list in _collect_all_leaf_paths(models_defaults, ("providers", prov, "models")):
                leaf_path = tuple(leaf_list)
                if owned_paths is not None and leaf_path not in owned_paths:
                    continue
                ok_def, def_val = _lookup_leaf_in_dict(_OPENCODE_RETIRED_DEFAULTS, leaf_path)
                if ok_def and _pop_leaf_if_equal(result, leaf_path, def_val, preserved_empty, stop_depth=2):
                    touched_prov = True

        # 2. 检查是否仍保留非空 models（含 preserved_empty 保护的空 models）或用户自添非受管兄弟键
        models_val = prov_obj.get("models")
        has_kept_models = (
            ("providers", prov, "models") in preserved_empty
            or (isinstance(models_val, dict) and bool(models_val))
            or ("models" in prov_obj and not isinstance(models_val, dict))
        )
        proto_defaults = {k: v for k, v in prov_defaults.items() if k != "models"}
        has_unmanaged_sibling = any(
            k != "models" and k not in proto_defaults for k in prov_obj
        )
        if not has_unmanaged_sibling:
            for pk, pdef in proto_defaults.items():
                if pk not in prov_obj:
                    continue
                if isinstance(pdef, dict):
                    pval = prov_obj[pk]
                    if not isinstance(pval, dict) or any(sk not in pdef for sk in pval):
                        has_unmanaged_sibling = True
                        break

        if not has_kept_models and not has_unmanaged_sibling and proto_defaults:
            proto_leaves = [
                tuple(lp) for lp in _collect_all_leaf_paths(proto_defaults, ("providers", prov))
            ]
            proto_has_user_retained = False
            for leaf_path in proto_leaves:
                cur: Any = result
                exists = True
                for seg in leaf_path:
                    if not isinstance(cur, dict) or seg not in cur:
                        exists = False
                        break
                    cur = cur[seg]
                if not exists:
                    continue
                ok_def, def_val = _lookup_leaf_in_dict(_OPENCODE_RETIRED_DEFAULTS, leaf_path)
                is_owned = (owned_paths is None) or (leaf_path in owned_paths)
                is_default_val = ok_def and type(cur) is type(def_val) and cur == def_val
                if not (is_owned and is_default_val):
                    proto_has_user_retained = True
                    break
            if not proto_has_user_retained:
                for leaf_path in proto_leaves:
                    if owned_paths is not None and leaf_path not in owned_paths:
                        continue
                    ok_def, def_val = _lookup_leaf_in_dict(_OPENCODE_RETIRED_DEFAULTS, leaf_path)
                    if ok_def and _pop_leaf_if_equal(result, leaf_path, def_val, preserved_empty, stop_depth=2):
                        touched_prov = True

        if touched_prov:
            touched_any = True
            if not prov_obj and ("providers", prov) not in preserved_empty:
                providers.pop(prov, None)

    if touched_any and not providers and ("providers",) not in preserved_empty:
        result.pop("providers", None)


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
    """先迁移用户配置并平滑清理已退役的受管 providers.* 默认项，再以当前默认项更新归属清单。"""
    original = _read_opencode_config(existing_oc_raw)
    prev = parse_opencode_ownership(existing_ownership_raw)
    if existing_oc_raw is None:
        prev = None
    owned = {tuple(p) for p in prev["added_paths"]} if prev else set()
    preserved_empty = {tuple(p) for p in prev.get("preserved_empty", [])} if prev else set()
    if original.get("plugins") == []:
        preserved_empty.add(("plugins",))
    data = copy.deepcopy(original)
    _migrate_opencode_depth(data, owned)
    retired_leaf_paths = {tuple(p) for p in _collect_all_leaf_paths(_OPENCODE_RETIRED_DEFAULTS)}
    if owned & retired_leaf_paths:
        _strip_retired_opencode_providers(data, owned_paths=owned, preserved_empty=preserved_empty)
    owned.difference_update(retired_leaf_paths)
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
    owned_provider_paths: set[tuple[str, ...]] = set()
    for path_segs in own["added_paths"]:
        if path_segs and path_segs[0] == "providers":
            owned_provider_paths.add(tuple(path_segs))
            continue
        ok_def, def_val = _lookup_default_leaf(path_segs)
        if not ok_def:
            continue
        _pop_leaf_if_equal(result, tuple(path_segs), def_val, preserved_empty, stop_depth=0)

    if owned_provider_paths:
        _strip_retired_opencode_providers(
            result,
            owned_paths=owned_provider_paths,
            preserved_empty=preserved_empty,
        )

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


def build_codex_config_ownership(
    existing_raw: str | None,
    *,
    zotero_exe: str | None = None,
    prev_ownership: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """合并 Codex config.toml 并生成精确归属元数据，供卸载时仅回退安装器新增的受管区段。"""
    original = existing_raw or ""
    parsed = tomllib.loads(original)
    prev = prev_ownership if (isinstance(prev_ownership, dict) and existing_raw is not None) else None

    features = parsed.get("features") if isinstance(parsed.get("features"), dict) else {}
    had_features_table = "features" in parsed
    had_hooks_key = ("hooks" in features) or ("codex_hooks" in features)

    servers = parsed.get("mcp_servers") if isinstance(parsed.get("mcp_servers"), dict) else {}
    had_mcp_table = "mcp_servers" in parsed
    had_zotero = _has_zotero_server(servers) if isinstance(parsed.get("mcp_servers"), dict) else False

    merged = merge_codex_config_toml(existing_raw, zotero_exe=zotero_exe)
    merged_parsed = tomllib.loads(merged)

    added_hooks = (not had_hooks_key and merged_parsed.get("features", {}).get("hooks") is True) or bool(
        prev and prev.get("added_features_hooks")
    )
    created_features = (not had_features_table and "features" in merged_parsed) or bool(
        prev and prev.get("created_features_table")
    )
    added_zotero = (
        bool(zotero_exe)
        and not had_zotero
        and isinstance(merged_parsed.get("mcp_servers", {}).get("zotero"), dict)
    ) or bool(prev and prev.get("added_mcp_zotero"))
    created_mcp = (not had_mcp_table and "mcp_servers" in merged_parsed) or bool(
        prev and prev.get("created_mcp_table")
    )
    ownership = {
        "created_file": bool(prev["created_file"]) if (prev and "created_file" in prev) else (existing_raw is None),
        "created_features_table": created_features,
        "added_features_hooks": added_hooks,
        "created_mcp_table": created_mcp,
        "added_mcp_zotero": added_zotero,
    }
    return merged, ownership


def _serialize_minimal_toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return repr(val)
    if isinstance(val, str):
        return _toml_str(val)
    if isinstance(val, list):
        return "[" + ", ".join(_serialize_minimal_toml_value(x) for x in val) + "]"
    raise ValueError(f"不支持直接序列化 TOML 值类型: {type(val).__name__}")


def _serialize_clean_toml_dict(data: dict[str, Any], nl: str, prefix: tuple[str, ...] = ()) -> str:
    scalars: list[str] = []
    subtables: list[str] = []
    for k, v in data.items():
        k_fmt = k if re.fullmatch(r"[A-Za-z0-9_-]+", str(k)) else _toml_str(str(k))
        if isinstance(v, dict):
            cur = (*prefix, k_fmt)
            if not v:
                subtables.append(f"[{'.'.join(cur)}]{nl}")
            else:
                has_direct_scalars = any(not isinstance(sv, dict) for sv in v.values())
                nested = _serialize_clean_toml_dict(v, nl, cur)
                if has_direct_scalars:
                    subtables.append(f"[{'.'.join(cur)}]{nl}{nested}")
                else:
                    subtables.append(nested)
        else:
            scalars.append(f"{k_fmt} = {_serialize_minimal_toml_value(v)}{nl}")
    parts = []
    if scalars:
        parts.append("".join(scalars))
    if subtables:
        parts.append(nl.join(s.rstrip("\r\n") + nl for s in subtables))
    return nl.join(p.rstrip("\r\n") for p in parts if p).rstrip("\r\n") + (nl if parts else "")


def strip_codex_config_toml_with_ownership(
    existing_raw: str,
    ownership: dict[str, Any] | None,
) -> tuple[str, bool]:
    """按归属记录精确回退安装器写入 Codex config.toml 的受管区段，完整保留用户自定义配置、注释与行尾。"""
    parsed = tomllib.loads(existing_raw)
    if not isinstance(ownership, dict):
        return existing_raw, False

    expected = copy.deepcopy(parsed)
    if ownership.get("added_features_hooks") and isinstance(expected.get("features"), dict):
        if expected["features"].get("hooks") is True:
            expected["features"].pop("hooks", None)
            if not expected["features"] and ownership.get("created_features_table"):
                expected.pop("features", None)

    if ownership.get("added_mcp_zotero") and isinstance(expected.get("mcp_servers"), dict):
        z_entry = expected["mcp_servers"].get("zotero")
        if isinstance(z_entry, dict) and z_entry.get("env") == ZOTERO_ENV:
            expected["mcp_servers"].pop("zotero", None)
            if not expected["mcp_servers"] and ownership.get("created_mcp_table"):
                expected.pop("mcp_servers", None)

    if expected == parsed:
        return existing_raw, bool(ownership.get("created_file") and not expected)
    if ownership.get("created_file") and not expected:
        return "", True

    nl = "\r\n" if "\r\n" in existing_raw else "\n"
    candidate = existing_raw

    # 1. 移除受管补入的 [mcp_servers.zotero.env] 与 [mcp_servers.zotero] 块或内联 zotero 项
    if "zotero" not in (expected.get("mcp_servers") or {}) and "zotero" in (parsed.get("mcp_servers") or {}):
        candidate = re.sub(
            r"(?ms)(?:\r?\n)*^[ \t]*\[mcp_servers\.zotero\.env\][ \t]*\r?\n(?:(?![ \t]*\[)[^\r\n]*\r?\n?)*",
            "",
            candidate,
        )
        candidate = re.sub(
            r"(?ms)(?:\r?\n)*^[ \t]*\[mcp_servers\.zotero\][ \t]*\r?\n(?:(?![ \t]*\[)[^\r\n]*\r?\n?)*",
            "",
            candidate,
        )
        candidate = re.sub(
            r"""(?x)\b(?:zotero|'zotero'|"zotero")[ \t]*=[ \t]*\{command[ \t]*=[ \t]*"[^"]*",[ \t]*env[ \t]*=[ \t]*\{[^}]*\}\}(?:,[ \t]*)?""",
            "",
            candidate,
        )

    # 2. 移除受管补入的 hooks = true（及由安装器新建的空 [features] 表头）
    if "hooks" not in (expected.get("features") or {}) and (parsed.get("features") or {}).get("hooks") is True:
        if "features" not in expected:
            candidate = re.sub(
                r"""(?ms)(?:\r?\n)*^[ \t]*\[[ \t]*(?:features|'features'|"features")[ \t]*\][ \t]*(?:#[^\r\n]*)?\r?\n[ \t]*hooks[ \t]*=[ \t]*true[ \t]*\r?\n?""",
                "",
                candidate,
                count=1,
            )
        candidate = re.sub(r"(?m)^[ \t]*hooks[ \t]*=[ \t]*true[ \t]*\r?\n?", "", candidate, count=1)
        candidate = re.sub(
            r"""(?m)^[ \t]*(?:features|'features'|"features")[ \t]*\.[ \t]*hooks[ \t]*=[ \t]*true[ \t]*\r?\n?""",
            "",
            candidate,
            count=1,
        )
        candidate = re.sub(r"""\bhooks[ \t]*=[ \t]*true(?:,[ \t]*)?""", "", candidate, count=1)

    if candidate and not candidate.endswith(("\n", "\r")) and existing_raw.endswith(("\n", "\r")):
        candidate += nl

    try:
        if tomllib.loads(candidate) == expected:
            return candidate, False
    except tomllib.TOMLDecodeError:
        pass

    fallback = _serialize_clean_toml_dict(expected, nl)
    if tomllib.loads(fallback) != expected:
        raise ValueError("无法精确回退 Codex config.toml 受管字段")
    return fallback, False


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
    """处理历史 Antigravity config.json 中 user-guard 插件启用项（V8+ 默认仅在卸载时 remove_only=True 清理残留）。"""
    data = _read_settings(existing_raw)
    plugins = data.get("plugins", {})
    if not isinstance(plugins, dict) or not isinstance(plugins.get("user-guard", {}), dict):
        raise ValueError("Antigravity 的 plugins 与 user-guard 须为对象")
    ug = plugins.get("user-guard", {})
    if "enabled" in ug and type(ug["enabled"]) is not bool:
        raise ValueError("user-guard.enabled 须为布尔值")

    if remove_only:
        if "user-guard" not in plugins:
            return None
        ug_copy = dict(ug)
        ug_copy.pop("enabled", None)
        if ug_copy:
            plugins["user-guard"] = ug_copy
        else:
            plugins.pop("user-guard", None)
        if not plugins:
            data.pop("plugins", None)
        return json.dumps(data, ensure_ascii=False, indent=2) + "\n"

    if "enabled" in ug:
        return None
    data["plugins"] = plugins
    plugins["user-guard"] = {**ug, "enabled": True}
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"

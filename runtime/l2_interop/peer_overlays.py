# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五端命令、批处理参数及临时会话环境。"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import sys
from pathlib import Path, PureWindowsPath
from typing import Any

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if not __package__ and (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file():
    if str(_SCRIPTS.parent.parent) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
    from runtime.l2_interop import catalog
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    if _exc.__traceback__.tb_next is not None:
        raise
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    import core  # type: ignore[no-redef]
    import catalog


_DSH_SKILL_PLUGINS: tuple[str, ...] = ("skill", "skill-filesystem", "tool-skill", "upstream-skills")
_DSH_SUBAGENT_PLUGINS: tuple[str, ...] = (
    "subagent",
    "agent-team",
    "tool-agent-team",
    "subagent-spawn-in-process",
    "subagent-fork-in-process",
    "tool-subagent-control",
    "tool-subagent",
    "tool-subagent-fork",
)
_DSH_CLEAN_ISOLATION_PLUGINS: tuple[str, ...] = (
    "web",
    "web-search-deepseek",
    "web-deepseek-api",
    "web-fetch-http",
    "tool-web",
    "mcp-resources",
)

_OPENCODE_READONLY_ENV_FLAGS: dict[str, str] = {
    "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
}
_OPENCODE_CLEAN_ENV_FLAGS: dict[str, str] = {
    "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE_SKILLS": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE_PROMPT": "1",
}

_CMD_META_RE = re.compile(r'[&|<>^%"!\r\n\x00]')
_SAFE_CODEX_EFFORT_ARG_RE = re.compile(
    r'(?:model_reasoning_effort="[a-z]+"|windows\.sandbox="(?:elevated|unelevated)")'
)
_NPM_SHIM_SCRIPT_RE = re.compile(
    r'(?:"%_prog%"|"(?:%~dp0|%dp0%)[\\/]*node\.exe"|\bnode(?:\.exe)?)\s+'
    r'"(?:%~dp0|%dp0%)[\\/]*([^"\r\n]+\.(?:js|mjs|cjs))"\s+%\*',
    re.I,
)
_NPM_SHIM_SET_LINE_RE = re.compile(r"^\s*@?set\s+", re.I)
_NPM_SHIM_ALLOWED_SET_RE = re.compile(r'^\s*@?set\s+"?(?:dp0|_prog|pathext)=', re.I)

_FORBIDDEN_YAML_BREAK_CHARS: tuple[str, ...] = ("\x85", "\u2028", "\u2029", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x00")


def _is_batch_wrapper(exe: str) -> bool:
    leaf = PureWindowsPath(str(exe or "").replace("/", "\\")).name.rstrip(" .").lower()
    return leaf.endswith((".cmd", ".bat"))


def _resolve_npm_cmd_shim(exe: str) -> list[str] | None:
    """将标准 npm `.cmd` 包装脚本直接解析为 [node_exe, entry_js]，绕开 cmd.exe 解释层。"""
    if not exe or not _is_batch_wrapper(exe):
        return None
    cmd_path = Path(exe)
    if not core.is_safe_local_path(cmd_path) or not cmd_path.is_file():
        return None
    try:
        text = core.read_bounded_bytes(cmd_path, 64 * 1024).decode("utf-8-sig", errors="replace")
    except (OSError, ValueError):
        return None
    active_lines: list[str] = []
    for ln in text.splitlines():
        if re.match(r"^\s*(?:@\s*)?(?:rem\b|::)", ln, re.I):
            continue
        if _NPM_SHIM_SET_LINE_RE.match(ln) and not _NPM_SHIM_ALLOWED_SET_RE.match(ln):
            return None
        active_lines.append(ln)
    active_text = "\n".join(active_lines)
    if re.search(r"(?i)ELECTRON_RUN_AS_NODE", active_text):
        return None
    m = _NPM_SHIM_SCRIPT_RE.search(active_text)
    if not m:
        return None
    rel_script = m.group(1).strip().replace("\\", "/")
    if not rel_script or "\x00" in rel_script:
        return None
    try:
        entry_js = (cmd_path.parent / rel_script).resolve()
    except OSError:
        return None
    if not core.is_safe_local_path(entry_js) or not entry_js.is_file():
        return None
    node_candidates: list[Path] = [cmd_path.parent / "node.exe"]
    if os.name != "nt":
        node_candidates.append(cmd_path.parent / "node")
    for name in (("node.exe", "node") if os.name == "nt" else ("node", "node.exe")):
        found = shutil.which(name)
        if found:
            node_candidates.append(Path(found))
    for cand in node_candidates:
        if core.is_safe_local_path(cand) and cand.is_file() and not _is_batch_wrapper(str(cand)):
            return [str(cand), str(entry_js)]
    return None


def _validate_batch_argv(cmd: list[str], *, allow_dry_placeholder: bool = False) -> None:
    """调用 Windows `.cmd` 或 `.bat` 包装器时拦截一切含 cmd.exe 元字符的可执行路径与非白名单参数。"""
    if not cmd or not _is_batch_wrapper(cmd[0]):
        return
    if _CMD_META_RE.search(cmd[0]):
        raise ValueError(f"Windows 批处理包装器拒绝包含 cmd.exe 元字符的可执行路径: {cmd[0]!r}")
    for arg in cmd[1:]:
        if _SAFE_CODEX_EFFORT_ARG_RE.fullmatch(arg):
            continue
        if allow_dry_placeholder and arg == "<temp_dsh_overlay.json>":
            continue
        if _CMD_META_RE.search(arg):
            raise ValueError(f"Windows 批处理包装器拒绝包含 cmd.exe 元字符的参数: {arg!r}")


def build_dsh_patch_overlay(
    *,
    model: str = "",
    effort: str = "",
    dsh_auth: str = "native",
    ephemeral_root: str | Path = "",
    skills: bool = True,
) -> list[dict[str, Any]]:
    """构造供 DSH `0.2.2+`、`0.3.0+` 与 `0.4.0+` `--patch <file.json>` 使用的覆盖层数组。"""
    model_clean = catalog.validate_model_name(model)
    effort_clean = catalog.validate_effort(effort, "dsh")
    overlay: list[dict[str, Any]] = []
    patch_cfg: dict[str, Any] = {}
    if dsh_auth == "account":
        overlay.extend({"id": name, "disabled": False} for name in ("credentials", "authorization", "deepseek-account"))
        patch_cfg["provider"] = "deepseek-account"
    elif dsh_auth == "saved":
        overlay.extend({"id": name, "disabled": False} for name in ("credentials", "authorization"))
        patch_cfg["provider"] = "deepseek-official"
    if model_clean:
        patch_cfg["model"] = model_clean
    if effort_clean:
        patch_cfg["reasoningEffort"] = effort_clean
    if patch_cfg:
        if ("reasoningEffort" in patch_cfg or "provider" in patch_cfg) and not model_clean:
            raise ValueError("DSH 指定推理挡位或认证覆盖时必须同时指定 --model")
        if "provider" not in patch_cfg:
            patch_cfg["provider"] = "deepseek-official"
        overlay.append({"id": "agent-default-model", "config": patch_cfg})
    overlay.extend({"id": name, "disabled": True} for name in _DSH_SUBAGENT_PLUGINS)
    if not skills:
        overlay.extend({"id": name, "disabled": True} for name in (*_DSH_SKILL_PLUGINS, *_DSH_CLEAN_ISOLATION_PLUGINS))
    root_text = str(ephemeral_root).strip()
    if root_text:
        base_root = Path(root_text)
        overlay.append({"id": "session-persistence-jsonl", "config": {"root": str(base_root / "sessions")}})
        overlay.append({"id": "spill-local", "config": {"root": str(base_root / "spills")}})
        overlay.append({"id": "storage-json", "config": {"root": str(base_root / "storages")}})
    return overlay


def format_opencode_model_selector(model: str, effort: str = "") -> str:
    """组装 OpenCode `<provider>/<model>` 与可选 `#<effort>` 选择器，冲突、无供应商前缀或非法字符直接报错拒绝。"""
    base, inline_var = catalog.split_model_and_variant(model, "opencode")
    eff_clean = catalog.validate_effort(effort, "opencode")
    if inline_var and eff_clean and inline_var != eff_clean:
        raise ValueError(f"OpenCode 模型内联挡位 #{inline_var} 与显式 --effort {eff_clean} 冲突")
    eff = eff_clean or inline_var
    if not base:
        if eff:
            raise ValueError("OpenCode 指定推理挡位时必须同时指定 --model")
        return ""
    prov_part, sep, mod_part = base.partition("/")
    if not sep or not prov_part.strip() or not mod_part.strip():
        raise ValueError(f"OpenCode 模型选择器必须包含 <provider>/<model>: {model!r}")
    return f"{base}#{eff}" if eff else base


_OPENCODE_REQUIRED_READ_DENIES: tuple[str, ...] = (
    "*.env",
    "*.env.*",
    "*.env*",
    "*.pem",
    "*.key",
    "*.vtk",
    "*.cgns",
    "*.h5",
)
_OPENCODE_ALLOWED_READ_ALLOWS: frozenset[str] = frozenset({"*", "*.env.example"})
_OPENCODE_PERMISSION_TOP_DENIES: tuple[str, ...] = ("*", "grep", "edit", "bash", "webfetch", "task")
_OPENCODE_PERMISSION_KEYS: frozenset[str] = frozenset({
    "*",
    "read",
    "grep",
    "glob",
    "edit",
    "bash",
    "webfetch",
    "task",
    "skill",
})


def build_opencode_readonly_overlay(agent_name: str, *, skills: bool = True) -> dict[str, Any]:
    """构造 OpenCode V2 `OPENCODE_CONFIG_CONTENT` 只读代理覆盖配置（采用 permission 映射对象格式）。"""
    permission: dict[str, Any] = {
        "*": "deny",
        "read": {
            "*": "allow",
            "*.env": "deny",
            "*.env.*": "deny",
            "*.env*": "deny",
            "*.pem": "deny",
            "*.key": "deny",
            "*.vtk": "deny",
            "*.cgns": "deny",
            "*.h5": "deny",
            "*.env.example": "allow",
        },
        "grep": "deny",
        "glob": "allow",
        "edit": "deny",
        "bash": "deny",
        "webfetch": "deny",
        "task": "deny",
        "skill": "allow" if skills else "deny",
    }
    desc = (
        "Temporary read-only auditor overlay (skills enabled)"
        if skills
        else "Temporary cleanroom read-only auditor overlay (skills disabled)"
    )
    return {
        "agents": {
            agent_name: {
                "description": desc,
                "mode": "all",
                "hidden": True,
                "permission": permission,
            }
        }
    }


def _opencode_agent_card_present(agent_name: str, config_dir: Path | None = None) -> bool:
    cdir = catalog.resolve_opencode_config_dir(config_dir)
    card = cdir / "agents" / f"{agent_name}.md"
    return catalog._nonempty_safe_file(card, min_bytes=1)


def _strip_yaml_comment(text: str) -> str:
    in_sq = False
    in_dq = False
    esc = False
    for idx, ch in enumerate(text):
        if esc:
            esc = False
            continue
        if in_dq:
            if ch == "\\":
                esc = True
            elif ch == '"':
                in_dq = False
            continue
        if in_sq:
            if ch == "'":
                in_sq = False
            continue
        if ch == '"':
            in_dq = True
        elif ch == "'":
            in_sq = True
        elif ch == "#" and (idx == 0 or text[idx - 1] in (" ", "\t")):
            return text[:idx].rstrip()
    return text.rstrip()


def _parse_yaml_scalar(raw: str) -> Any:
    val = _strip_yaml_comment(raw).strip()
    if not val:
        return ""
    if val[0] == '"':
        if len(val) < 2 or val[-1] != '"':
            raise ValueError("未闭合的 YAML 双引号标量")
        parsed = json.loads(val)
        if isinstance(parsed, (dict, list)):
            raise ValueError("标量不应为复合对象")
        return parsed
    if val[0] == "'":
        if len(val) < 2 or val[-1] != "'":
            raise ValueError("未闭合的 YAML 单引号标量")
        inner = val[1:-1]
        if "'" in inner.replace("''", ""):
            raise ValueError("YAML 单引号转义非法")
        return inner.replace("''", "'")
    if any(ch in val for ch in ('"', "'", "{", "}", "[", "]")):
        raise ValueError("未加引号的 YAML 标量包含引号或括号")
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    return val


def _split_yaml_mapping_line(content: str) -> tuple[str, str] | None:
    if not content:
        return None
    if content[0] == '"':
        esc = False
        end_q = -1
        for idx in range(1, len(content)):
            ch = content[idx]
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                end_q = idx
                break
        if end_q < 1:
            return None
        key_obj = json.loads(content[: end_q + 1])
        if not isinstance(key_obj, str) or not key_obj:
            return None
        tail = content[end_q + 1 :].lstrip(" \t")
        if not tail.startswith(":"):
            return None
        after_colon = tail[1:]
        if after_colon and after_colon[0] not in (" ", "\t"):
            return None
        return key_obj, after_colon.strip()
    if content[0] == "'":
        idx = 1
        end_q = -1
        while idx < len(content):
            if content[idx] == "'":
                if idx + 1 < len(content) and content[idx + 1] == "'":
                    idx += 2
                    continue
                end_q = idx
                break
            idx += 1
        if end_q < 1:
            return None
        key_str = content[1:end_q].replace("''", "'")
        if not key_str:
            return None
        tail = content[end_q + 1 :].lstrip(" \t")
        if not tail.startswith(":"):
            return None
        after_colon = tail[1:]
        if after_colon and after_colon[0] not in (" ", "\t"):
            return None
        return key_str, after_colon.strip()
    m_kv = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)[ \t]*:(?:$|[ \t]+(.*)$)", content)
    if not m_kv:
        return None
    return m_kv.group(1), (m_kv.group(2) or "").strip()


def _parse_opencode_frontmatter(text: str) -> dict[str, Any] | None:
    if any(ch in text for ch in _FORBIDDEN_YAML_BREAK_CHARS):
        return None
    norm = text.replace("\r\n", "\n")
    if "\r" in norm:
        return None
    lines = norm.split("\n")
    if not lines or not re.fullmatch(r"---[ \t]*", lines[0]):
        return None
    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if re.fullmatch(r"---[ \t]*", lines[idx]):
            end_idx = idx
            break
    if end_idx is None:
        return None
    meta: dict[str, Any] = {}
    cur_top_map: dict[str, Any] | None = None
    top_map_indent = -1
    cur_sub_map: dict[str, Any] | None = None
    sub_map_indent = -1
    try:
        for raw_ln in lines[1:end_idx]:
            if "\t" in raw_ln[: len(raw_ln) - len(raw_ln.lstrip(" \t"))]:
                return None
            stripped_comment = _strip_yaml_comment(raw_ln)
            if not stripped_comment.strip():
                continue
            indent = len(stripped_comment) - len(stripped_comment.lstrip(" "))
            content = stripped_comment.lstrip(" ")
            if content.startswith("-"):
                return None
            if indent == 0:
                if (cur_top_map is not None and not cur_top_map) or (cur_sub_map is not None and not cur_sub_map):
                    return None
                cur_top_map = None
                top_map_indent = -1
                cur_sub_map = None
                sub_map_indent = -1
                kv = _split_yaml_mapping_line(content)
                if kv is None:
                    return None
                key, rest = kv
                if key in meta:
                    return None
                if not rest:
                    cur_top_map = {}
                    meta[key] = cur_top_map
                else:
                    meta[key] = _parse_yaml_scalar(rest)
            else:
                if cur_top_map is None:
                    return None
                if top_map_indent < 0:
                    top_map_indent = indent
                if indent == top_map_indent:
                    if cur_sub_map is not None and not cur_sub_map:
                        return None
                    cur_sub_map = None
                    sub_map_indent = -1
                    kv = _split_yaml_mapping_line(content)
                    if kv is None:
                        return None
                    k1, rest1 = kv
                    if k1 in cur_top_map:
                        return None
                    if not rest1:
                        cur_sub_map = {}
                        cur_top_map[k1] = cur_sub_map
                    else:
                        cur_top_map[k1] = _parse_yaml_scalar(rest1)
                elif indent > top_map_indent:
                    if cur_sub_map is None:
                        return None
                    if sub_map_indent < 0:
                        sub_map_indent = indent
                    elif indent != sub_map_indent:
                        return None
                    kv = _split_yaml_mapping_line(content)
                    if kv is None:
                        return None
                    k2, rest2 = kv
                    if not rest2 or k2 in cur_sub_map:
                        return None
                    cur_sub_map[k2] = _parse_yaml_scalar(rest2)
                else:
                    return None
    except (ValueError, RecursionError):
        return None
    if (cur_top_map is not None and not cur_top_map) or (cur_sub_map is not None and not cur_sub_map):
        return None
    return meta


def _check_opencode_card(
    card: Path,
    expected_permission: dict[str, Any] | None = None,
    *,
    skills: bool | None = None,
) -> bool:
    """按标准 frontmatter permission 二级映射结构校验 OpenCode 受管只读代理卡片，拒绝旧版 permissions 数组。"""
    if not core.is_safe_local_path(card):
        return False
    try:
        raw_text = core.read_bounded_bytes(card, 256 * 1024).decode("utf-8-sig")
        meta = _parse_opencode_frontmatter(raw_text)
    except (OSError, ValueError, RecursionError):
        return False
    if not isinstance(meta, dict):
        return False
    allowed_top_keys = {"name", "description", "mode", "hidden", "permission"}
    if set(meta.keys()) - allowed_top_keys:
        return False
    if meta.get("mode") != "all":
        return False
    if "description" in meta and not isinstance(meta["description"], str):
        return False
    if "name" in meta and (not isinstance(meta["name"], str) or meta["name"] != card.stem):
        return False
    if "hidden" in meta and type(meta["hidden"]) is not bool:
        return False
    if card.stem == "readonly-clean" and "hidden" in meta and meta["hidden"] is not True:
        return False
    if expected_permission is None:
        eff_skills = (card.stem != "readonly-clean") if skills is None else bool(skills)
        expected_permission = build_opencode_readonly_overlay(card.stem, skills=eff_skills)["agents"][card.stem]["permission"]
    if not isinstance(expected_permission, dict):
        return False
    exp_skill = ("allow" if skills else "deny") if skills is not None else expected_permission.get("skill")
    if card.stem == "readonly-clean" and exp_skill != "deny":
        return False
    if exp_skill not in ("allow", "deny"):
        return False
    raw_perm = meta.get("permission")
    if not isinstance(raw_perm, dict) or set(raw_perm.keys()) != _OPENCODE_PERMISSION_KEYS:
        return False
    for deny_key in _OPENCODE_PERMISSION_TOP_DENIES:
        if raw_perm.get(deny_key) != "deny":
            return False
    if raw_perm.get("glob") != "allow" or raw_perm.get("skill") != exp_skill:
        return False
    read_map = raw_perm.get("read")
    if not isinstance(read_map, dict) or not read_map:
        return False
    exp_read = expected_permission.get("read") if isinstance(expected_permission.get("read"), dict) else {}
    allowed_read_allows = {
        k for k, v in exp_read.items() if isinstance(k, str) and v == "allow"
    } or set(_OPENCODE_ALLOWED_READ_ALLOWS)
    required_read_denies = set(_OPENCODE_REQUIRED_READ_DENIES) | {
        k for k, v in exp_read.items() if isinstance(k, str) and v == "deny"
    }
    for rk, rv in read_map.items():
        if not isinstance(rk, str) or not rk or rv not in ("allow", "deny"):
            return False
        if rv == "allow" and rk not in allowed_read_allows:
            return False
    if read_map.get("*") != "allow":
        return False
    read_keys = list(read_map.keys())
    star_idx = read_keys.index("*")
    for req_deny in required_read_denies:
        if read_map.get(req_deny) != "deny" or read_keys.index(req_deny) <= star_idx:
            return False
    return True


def _build_opencode_mcp_disable_overlay(
    config_dir: Path | None = None,
    *,
    existing_obj: dict[str, Any] | None = None,
    agent_name: str = "",
    issues: list[str] | None = None,
) -> dict[str, Any] | None:
    """合并磁盘 opencode.json 与输入环境变量 OPENCODE_CONFIG_CONTENT 中的 mcp.servers，对未停用服务生成停用覆盖字典。"""
    problems = issues if issues is not None else []
    cdir = catalog.resolve_opencode_config_dir(config_dir)
    cfg_file = cdir / "opencode.json"
    disk: Any = {}
    try:
        if not core.is_safe_local_path(cfg_file):
            raise ValueError("不安全的 OpenCode 配置文件路径")
        if os.path.lexists(core.win_fs_path(cfg_file)):
            disk = json.loads(core.read_bounded_bytes(cfg_file, 2 * 1024 * 1024).decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        problems.append("unreadable_config")
    merged_servers: dict[str, dict[str, Any]] = {}
    for obj in (disk, existing_obj if existing_obj is not None else {}):
        if not isinstance(obj, dict):
            problems.append("invalid_config")
            continue
        if agent_name:
            for key in ("agents", "agent"):
                agents_cfg = obj.get(key, {})
                if not isinstance(agents_cfg, dict) or agent_name in agents_cfg:
                    problems.append("agent_override")
        mcp_obj = obj.get("mcp", {})
        if not isinstance(mcp_obj, dict) or (set(mcp_obj.keys()) - {"servers"}):
            problems.append("invalid_mcp")
            continue
        servers = mcp_obj.get("servers", {})
        if not isinstance(servers, dict):
            problems.append("invalid_mcp")
            continue
        for name, srv_cfg in servers.items():
            if not isinstance(name, str) or not name.strip() or not isinstance(srv_cfg, dict) or any(
                k in srv_cfg and type(srv_cfg[k]) is not bool for k in ("enabled", "disabled")
            ):
                problems.append("invalid_mcp_server")
                continue
            prev = merged_servers.get(name)
            try:
                merged_servers[name] = core.deep_merge_dict(prev, srv_cfg) if isinstance(prev, dict) else copy.deepcopy(srv_cfg)
            except RecursionError as exc:
                raise ValueError("OpenCode MCP 服务配置嵌套过深") from exc
    if not merged_servers:
        return None
    disabled_servers: dict[str, dict[str, Any]] = {}
    for name, srv_cfg in merged_servers.items():
        already_disabled = srv_cfg.get("disabled") is True and srv_cfg.get("enabled") is False
        if already_disabled:
            continue
        patched = {**srv_cfg, "disabled": True, "enabled": False}
        disabled_servers[name] = patched
    if not disabled_servers:
        return None
    return {"mcp": {"servers": disabled_servers}}


def _build_opencode_env_overlay(
    *,
    headless: bool,
    readonly: bool,
    skills: bool,
    model_selector: str = "",
    config_dir: Path | None = None,
    base_env: dict[str, str] | None = None,
    issues: list[str] | None = None,
) -> tuple[dict[str, str], dict[str, Any] | None]:
    """生成 OpenCode 子进程隔离环境变量，按需写入只读代理覆盖、只读预设外部 MCP 停用覆盖及交互模式模型选择。"""
    extra_env: dict[str, str] = {}
    overlay: dict[str, Any] | None = None
    eff_cfg_dir = config_dir
    if eff_cfg_dir is None and base_env is not None:
        env_cdir = str(base_env.get("OPENCODE_CONFIG_DIR") or "").strip()
        if env_cdir:
            eff_cfg_dir = Path(env_cdir)
    existing_raw = str((base_env if base_env is not None else os.environ).get("OPENCODE_CONFIG_CONTENT") or "").strip()
    existing_obj: dict[str, Any] | None = None
    if existing_raw:
        try:
            parsed_existing = json.loads(existing_raw)
            json.dumps(parsed_existing, allow_nan=False)
        except (ValueError, RecursionError) as exc:
            raise ValueError("OPENCODE_CONFIG_CONTENT 必须为合法 JSON 对象") from exc
        if not isinstance(parsed_existing, dict):
            raise ValueError("OPENCODE_CONFIG_CONTENT 必须为 JSON 对象")
        existing_obj = parsed_existing
    if readonly:
        extra_env.update(_OPENCODE_READONLY_ENV_FLAGS)
    if not skills:
        extra_env.update(_OPENCODE_CLEAN_ENV_FLAGS)
    if headless and readonly:
        agent_name = "readonly-auditor" if skills else "readonly-clean"
        card = catalog.resolve_opencode_config_dir(eff_cfg_dir) / "agents" / f"{agent_name}.md"
        rules = build_opencode_readonly_overlay(agent_name, skills=skills)
        if not _opencode_agent_card_present(agent_name, config_dir=eff_cfg_dir):
            overlay = rules
            if issues is not None and (not core.is_safe_local_path(card) or os.path.lexists(core.win_fs_path(card))):
                issues.append("unreadable_card")
        elif issues is not None and not _check_opencode_card(card, rules["agents"][agent_name]["permission"], skills=skills):
            issues.append("unverified_card")
        mcp_overlay = _build_opencode_mcp_disable_overlay(
            config_dir=eff_cfg_dir,
            existing_obj=existing_obj,
            agent_name=agent_name,
            issues=issues,
        )
        if mcp_overlay is not None:
            overlay = {**(overlay or {}), **mcp_overlay}
    elif not headless and model_selector:
        overlay = {"model": model_selector}
    if overlay is not None:
        try:
            merged_overlay = core.deep_merge_dict(existing_obj, overlay) if existing_obj is not None else overlay
            extra_env["OPENCODE_CONFIG_CONTENT"] = json.dumps(
                merged_overlay, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            )
        except RecursionError as exc:
            raise ValueError("OpenCode 配置嵌套过深") from exc
    return extra_env, overlay


def build_command(
    target: str,
    prompt: str = "",
    *,
    binary: str = "",
    model: str = "",
    effort: str = "",
    headed: bool = False,
    skills: bool = True,
    readonly: bool | None = None,
    cwd: str = ".",
    timeout: float = 0,
    dsh_auth: str = "native",
    dsh_patch_path: str = "",
    dsh_ephemeral_root: str = "",
) -> list[str]:
    canon = catalog.canonical_target(target)
    eff_readonly = (not headed) if readonly is None else bool(readonly)
    model_clean = catalog.validate_model_name(model)
    effort_clean = catalog.validate_effort(effort, canon)
    exe = binary or canon
    resolved_prefix = _resolve_npm_cmd_shim(exe)
    cmd: list[str] = list(resolved_prefix) if resolved_prefix else [exe]

    if canon == "agy":
        if headed:
            if not skills:
                raise ValueError("Antigravity 交互窗口模式不支持禁用技能（--disable-slash-commands 仅限无头打印模式），请改用后台 --preset clean 或保留技能启动交互模式。")
        else:
            print_timeout = f"{max(1, math.ceil(timeout))}s" if timeout > 0 else "0s"
            cmd.extend(["--input-format", "stream-json", "--output-format", "stream-json", "--print-timeout", print_timeout, "--no-server"])
            if not skills:
                cmd.append("--disable-slash-commands")
        cmd.extend(["--mode", "plan", "--sandbox"] if eff_readonly else ["--mode", "accept-edits"])
        if model_clean:
            cmd.extend(["--model", model_clean])
        if effort_clean:
            cmd.extend(["--effort", effort_clean])
        if headed and prompt:
            cmd.extend(["-i=" + prompt] if prompt.startswith("-") else ["-i", prompt])

    elif canon == "codex":
        if headed:
            cmd.extend(["-C", str(cwd), "-s", "read-only" if eff_readonly else "workspace-write"])
            if not skills:
                cmd.extend(["--enable", "skip_host_skill_discovery"])
            if model_clean:
                cmd.extend(["-m", model_clean])
            if effort_clean:
                cmd.extend(["--effort", effort_clean])
            if prompt:
                cmd.extend(["--", prompt])
        else:
            codex_sb = "read-only" if eff_readonly else "workspace-write"
            cmd.extend([
                "-a", "never", "exec", "--json", "-s", codex_sb,
                "--skip-git-repo-check", "-C", str(cwd),
                "--no-subagents", "--disable", "multi_agent_v2", "--disable", "multi_agent",
            ])
            if effort_clean:
                cmd.extend(["--effort", effort_clean])
            if model_clean:
                cmd.extend(["-m", model_clean])
            if not skills:
                cmd.extend([
                    "--enable", "skip_host_skill_discovery", "--ignore-user-config",
                    "--web-search", "disabled", "--no-read-memories", "--ignore-rules",
                    "--disable", "plugins", "--disable", "apps",
                    "--disable", "browser_use", "--disable", "computer_use",
                ])
                if os.name == "nt":
                    win_sb = catalog.read_codex_config_readonly().get("windows_sandbox")
                    if win_sb in ("elevated", "unelevated"):
                        cmd.extend(["-c", f'windows.sandbox="{win_sb}"'])
            cmd.append("--ephemeral")

    elif canon == "claude":
        if headed:
            if eff_readonly or not skills:
                raise ValueError("Claude Code 桌面交互模式（--desktop）不支持强制只读或禁用技能，请改用后台无头模式或使用默认 --preset interactive。")
            cmd.append("--desktop")
        else:
            cmd.extend(["-p", "--output-format", "stream-json", "--verbose", "--permission-prompts", "none"])
            if not skills:
                cmd.extend(["--disable-slash-commands", "--safe-mode"])
            if eff_readonly:
                cmd.extend(["--permission-mode", "dontAsk", "--tools", "Read,Grep,Glob"])
            else:
                cmd.extend(["--permission-mode", "acceptEdits"])
            if model_clean:
                cmd.extend(["--model", model_clean])
            if effort_clean:
                cmd.extend(["--effort", effort_clean])
            cmd.append("--no-session-persistence")

    elif canon == "dsh":
        if headed:
            if eff_readonly or not skills:
                raise ValueError("DSH 交互窗口模式（dsh web）不支持强制只读或禁用技能，请改用后台无头模式或使用默认 --preset interactive。")
            cmd.append("web")
        else:
            cmd.extend(["--profile", "headless"])
            overlay = build_dsh_patch_overlay(
                model=model_clean,
                effort=effort_clean,
                dsh_auth=dsh_auth,
                ephemeral_root=dsh_ephemeral_root or "<temp_dsh_ephemeral_dir>",
                skills=skills,
            )
            if overlay:
                cmd.extend(["--patch", dsh_patch_path or "<temp_dsh_overlay.json>"])
            cmd.extend(["--json", "--permission-mode", "read-only" if eff_readonly else "workspace-write", "--approval-policy", "never"])
            cmd.append("-")

    elif canon == "opencode":
        selector = format_opencode_model_selector(model_clean, effort_clean)
        if headed:
            if eff_readonly or not skills:
                raise ValueError("OpenCode 交互窗口模式不支持强制只读或禁用技能，请改用后台无头模式或使用默认 --preset interactive。")
            # OpenCode v2.6.5 顶层交互命令不接受 --model，模型与挡位经 OPENCODE_CONFIG_CONTENT 传入
            if prompt:
                cmd.extend(["--prompt=" + prompt] if prompt.startswith("-") else ["--prompt", prompt])
        else:
            cmd.extend(["run", "--standalone", "--format", "json", "--archived"])
            if eff_readonly:
                cmd.extend(["--agent", "readonly-auditor" if skills else "readonly-clean"])
            else:
                cmd.extend(["--agent", "build", "--auto"])
            if selector:
                cmd.extend(["--model", selector])

    if _is_batch_wrapper(cmd[0]):
        if _CMD_META_RE.search(str(cwd)):
            raise ValueError(f"Windows 批处理包装器拒绝包含 cmd.exe 元字符的工作目录: {cwd!r}")
        _validate_batch_argv(
            cmd,
            allow_dry_placeholder=(canon == "dsh" and not headed and not dsh_patch_path),
        )

    return cmd


def _prepare_stdin_payload(canon: str, prompt: str) -> str:
    if canon == "agy":
        return json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    return prompt

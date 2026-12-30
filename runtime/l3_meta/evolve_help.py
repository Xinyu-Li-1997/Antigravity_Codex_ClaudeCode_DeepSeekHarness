# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五端 CLI `--help` 声明区解析状态机、参数适配核查与跨侧版本滞后对比辅助模块（Python 3.14 标准库）。"""

from __future__ import annotations

import os, re, sys
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

from runtime.l0_core import core

REQUIRED_CLI_FLAGS: dict[str, tuple[tuple[str, ...], ...]] = {
    "agy": (("--input-format",), ("--output-format",), ("--print-timeout",), ("--disable-slash-commands",), ("--mode",), ("--sandbox",), ("--model",), ("--effort",), ("--no-server",)),
    "codex": (("-a",), ("exec",), ("--json",), ("-s",), ("-C",), ("-m",), ("--enable",), ("-c",), ("--ephemeral",), ("--skip-git-repo-check",), ("--effort",), ("--no-subagents",), ("--disable",), ("--ignore-user-config",), ("--web-search",), ("--no-read-memories",), ("--ignore-rules",)),
    "claude": (("-p",), ("--output-format",), ("--verbose",), ("--permission-mode",), ("--permission-prompts",), ("--tools",), ("--model",), ("--effort",), ("--disable-slash-commands",), ("--no-session-persistence",), ("--safe-mode",)),
    "dsh": (("--profile",), ("--permission-mode",), ("--patch",), ("--json",), ("--approval-policy",)),
    "opencode": (("--standalone",), ("run",), ("--format",), ("--archived",), ("--model",), ("--agent",), ("--auto",)),
}

HEADLESS_SUBCOMMAND_HELP_ARGS: dict[str, tuple[str, ...]] = {
    "codex": ("exec", "--help"),
    "dsh": ("--profile", "headless", "--help"),
    "opencode": ("run", "--help"),
}

REQUIRED_TOP_CLI_FLAGS: dict[str, tuple[tuple[str, ...], ...]] = {
    "agy": REQUIRED_CLI_FLAGS["agy"],
    "codex": (("-a",), ("exec",), ("-s",), ("-C",), ("-m",), ("--enable",), ("-c",), ("--disable",)),
    "claude": REQUIRED_CLI_FLAGS["claude"],
    "dsh": (("--profile",), ("--patch",)),
    "opencode": (("--standalone",), ("run",), ("--auto",)),
}

REQUIRED_SUB_CLI_FLAGS: dict[str, tuple[tuple[str, ...], ...]] = {
    "agy": (),
    "codex": (
        ("--json",), ("-s",), ("-C",), ("-m",), ("--enable",), ("-c",),
        ("--ephemeral",), ("--skip-git-repo-check",), ("--effort",), ("--no-subagents",),
        ("--disable",), ("--ignore-user-config",), ("--web-search",), ("--no-read-memories",), ("--ignore-rules",),
    ),
    "claude": (),
    "dsh": (("--permission-mode",), ("--json",), ("--approval-policy",)),
    "opencode": (("--format",), ("--archived",), ("--model",), ("--agent",)),
}

MONITORED_CLI_FLAGS: dict[str, tuple[str, ...]] = {
    "agy": ("-i", "--input-format", "--output-format", "--print-timeout", "--disable-slash-commands", "--mode", "--sandbox", "--model", "--effort", "--agent", "--settings", "--json-schema", "--no-server", "acp"),
    "codex": ("-a", "--ask-for-approval", "exec", "--json", "-s", "--sandbox", "-c", "--config", "--skip-git-repo-check", "-C", "-m", "--model", "--enable", "--disable", "--no-subagents", "--ephemeral", "-p", "--profile", "--strict-config", "-o", "--output-last-message", "--effort", "--ignore-user-config", "--web-search", "--no-read-memories", "--ignore-rules", "--dangerously-bypass-hook-trust"),
    "claude": ("-p", "--output-format", "--verbose", "--disable-slash-commands", "--permission-mode", "--permission-prompts", "--tools", "--model", "--effort", "--no-session-persistence", "--desktop", "--autocompact", "--safe-mode", "--restricted"),
    "dsh": ("--profile", "--patch", "--json", "--permission-mode", "--approval-policy", "web", "--dump-config", "--dump-default-config", "--dump-config-schema"),
    "opencode": ("--standalone", "--auto", "--model", "--prompt", "run", "--agent", "--format", "--archived", "--worktree", "session"),
}

BUILTIN_WATCH_SIGNALS: dict[str, tuple[str, ...]] = {
    "agy": ("--dangerously-skip-permissions", "--agent", "--settings", "--json-schema", "--no-server", "acp"),
    "codex": ("--effort", "--reasoning-effort", "--no-skills", "--disable-skills", "--strict-config", "--ignore-user-config", "--output-last-message", "--dangerously-bypass-hook-trust", "remote-control"),
    "claude": ("--safe-mode", "--restricted", "--include-hook-events", "--strict-mcp-config", "ultrareview", "--autocompact"),
    "dsh": ("--from-default-profile", "--session-id", "--add-dir", "rescue"),
    "opencode": ("--hooks", "--sandbox", "--readonly", "--no-skills"),
}

_KNOWN_ADAPTED_CAPABILITIES: dict[str, frozenset[str]] = {
    "agy": frozenset({"--dangerously-skip-permissions", "--no-server", "--agent", "--settings", "--json-schema", "acp"}),
    "codex": frozenset({"--effort", "--strict-config", "--ignore-user-config", "-o", "--output-last-message", "--dangerously-bypass-hook-trust", "remote-control"}),
    "claude": frozenset({"--include-hook-events", "--strict-mcp-config", "ultrareview", "--autocompact", "--safe-mode", "--restricted"}),
    "dsh": frozenset({"--patch", "--from-default-profile", "--session-id", "--add-dir", "rescue"}),
    "opencode": frozenset(),
}

_FLAG_TOK_PAT = r"(?:--[A-Za-z0-9][A-Za-z0-9_-]*|-[A-Za-z0-9])"
_HELP_OPT_HEADER_RE = re.compile(
    rf"^[ \t]{{1,12}}((?:-[A-Za-z0-9](?:<[^>\r\n]+>|\[[^\]\r\n]+\])?,\s*)?{_FLAG_TOK_PAT})(?![A-Za-z0-9_-])(.*)$"
)
_HELP_FLAG_TOKEN_RE = re.compile(rf"(?<![A-Za-z0-9_-]){_FLAG_TOK_PAT}(?![A-Za-z0-9_-])")
_COMPACT_FLAGS_RE = re.compile(rf"{_FLAG_TOK_PAT}(?:[ \t]+{_FLAG_TOK_PAT})*")
_COMPACT_OPT_LINE_RE = re.compile(rf"{_FLAG_TOK_PAT}(?:[ \t]+{_FLAG_TOK_PAT}){{2,}}")
_COMPACT_STUB_CMDS = frozenset({"exec", "run", "web", "acp", "models", "debug", "conversations", "clean", "session", "delete", "remote-control", "ultrareview", "rescue"})
_OPT_SIG_STEP_RE = re.compile(
    rf"({_FLAG_TOK_PAT})(?![A-Za-z0-9_-])"
    r"(?:(?:=|[ \t]*)(?:<[^>\r\n]+>(?:\.\.\.)?|(?!(?i:\[(?:deprecated|removed|obsolete)\b))\[[^\]\r\n]+\](?:\.\.\.)?)|"
    r"(?:=|[ \t]+)(?:(?!(?i:deprecated|removed|obsolete)\b)[A-Z][A-Z0-9_|-]*\b(?:\.\.\.)?|"
    r"(?:string|int|number|bool|boolean|path|choice)(?=[ \t]*(?:[,|]|$))))?"
)
_DEPRECATED_TAIL_RE = re.compile(r"^[(\[]?(?:deprecated|removed|obsolete)\b", re.I)
_REMOVED_DESC_RE = re.compile(r"^[\[(]?(?:removed|obsolete)\b", re.I)
_REMOVED_CLAUSE_RE = re.compile(
    r"[\[(]\s*(?:removed|obsolete)\b|\b(?:was|is|has\s+been|deprecated\s+and)\s+(?:removed|obsolete)\b",
    re.I,
)
_CMD_ARG_TOK = rf"(?:(?:<[^>\r\n]+>|(?!(?i:\[(?:deprecated|removed|obsolete)\b))\[[^\]\r\n]+\])(?:\.\.\.)?|{_FLAG_TOK_PAT})"
_CMD_ARG_SEQ_RE = re.compile(rf"^{_CMD_ARG_TOK}(?:[ \t]+{_CMD_ARG_TOK})*$")
_HELP_CMD_HEADER_RE = re.compile(r"^[ \t]{1,12}([a-z][a-z0-9_-]*(?:,[ \t]*[a-z][a-z0-9_-]*)*)(?=$|[ \t])")
_DECL_NOUN_PAT = r"(?:options?|flags?|(?:sub)?commands?|arguments?|parameters?|switches?|positionals?)"
_NON_DECL_MOD_PAT = (
    r"(?:examples?|notes?|remarks?|caveats?|troubleshooting|migration|guides?|faq|hints?|tips?|"
    r"warnings?|errors?|see|also|environment|configuration|authors?|license|on|of|for|about|to|from|in|with|into)"
)
_CMD_SECTION_RE = re.compile(
    rf"^(?:(?!(?i:{_NON_DECL_MOD_PAT})\b)[A-Za-z][A-Za-z0-9_/-]*\s+){{0,4}}(?:sub)?commands?\s*:?\s*$",
    re.I,
)
_FORMAL_DECL_SECTION_RE = re.compile(
    rf"^(?:(?!(?i:{_NON_DECL_MOD_PAT})\b)[A-Za-z][A-Za-z0-9_/-]*\s+){{0,4}}{_DECL_NOUN_PAT}\s*:?\s*$",
    re.I,
)
_USAGE_OPT_PLACEHOLDER_RE = re.compile(r"^\[(?:[A-Za-z0-9_-]*[-_])?(?:options?|flags?)(?:\.\.\.)?\]$", re.I)
_ATTACHED_SHORT_OPT_RE = re.compile(r"^-[A-Za-z0-9](?:<[^>\r\n]+>(?:\.\.\.)?|\[[^\]\r\n]+\](?:\.\.\.)?|=.*)$")
_USAGE_TOKEN_RE = re.compile(r"(?:<[^<>\r\n]+>|[^\s<]+|<)+")
_BARE_SUBCMD_TOK_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
_USAGE_ARG_TYPE_WORDS = frozenset({"string", "int", "number", "bool", "boolean", "path", "choice", "or"})
_REMOVED_SECTION_RE = re.compile(rf"^(?:removed|obsolete)\b.*(?:\b{_DECL_NOUN_PAT}\b|:)\s*$", re.I)
_DEPRECATED_SECTION_RE = re.compile(rf"^deprecated\b.*(?:\b{_DECL_NOUN_PAT}\b|:)\s*$", re.I)
_PROSE_HDR_PAT = (
    r"(?:(?:usage[ \t]+)?(?:notes?|remarks?|description|caveats?|troubleshooting)|"
    r"migration(?:\s+guides?)?|configuration(?:\s+files?)?|see\s+also|environment(?:\s+variables?)?|authors?|license)"
)
_PROSE_QUALIFIED_COLON_PAT = (
    r"(?!(?:removed|obsolete|deprecated|available|global|common|general|all)?\s*"
    rf"{_DECL_NOUN_PAT}\b)"
    r"(?!usage\s+of\b|removed\b|obsolete\b|deprecated\b)"
    r"(?:[A-Za-z][A-Za-z0-9_-]*[ \t]+){0,2}"
    r"(?:notes?|remarks?|caveats?|description|troubleshooting|migration|guides?|configuration)"
    r"(?:[ \t]+[^ \t\r\n:]+){0,8}[ \t]*:"
)
_EXAMPLE_QUALIFIED_COLON_PAT = (
    r"(?!(?:removed|obsolete|deprecated|available|global|common|general|all)?\s*"
    rf"{_DECL_NOUN_PAT}\b)"
    r"(?!usage\s+of\b|removed\b|obsolete\b|deprecated\b)"
    r"(?:[A-Za-z][A-Za-z0-9_-]*[ \t]+){0,2}examples?"
    r"(?:[ \t]+[^ \t\r\n:]+){0,8}[ \t]*:"
)
_EXAMPLE_HDR_RE = re.compile(
    rf"^(?:(?:usage[ \t]+)?examples?(?:\s*:(?:\s+.*)?|\s*)|{_EXAMPLE_QUALIFIED_COLON_PAT}(?:\s+.*)?)$",
    re.I,
)
_PROSE_SECTION_RE = re.compile(rf"^(?:{_PROSE_HDR_PAT}\s*:?|{_PROSE_QUALIFIED_COLON_PAT})\s*$", re.I)
_SUB_HDR_RE = re.compile(
    rf"^(?:(?:usage[ \t]+)?examples?(?:\s*:(?:\s+.*)?|\s*)|{_EXAMPLE_QUALIFIED_COLON_PAT}(?:\s+.*)?|{_PROSE_HDR_PAT}(?:\s*:(?:\s+.*)?|\s*)|{_PROSE_QUALIFIED_COLON_PAT}(?:\s+.*)?)$",
    re.I,
)
_SELF_ITEM_NOUN_PAT = r"(?:(?:cli|command[- ]line)\s+)?(?:option|flag|parameter|argument|(?:sub)?command|switch|alias)"
_NEGATED_DEPRECATION_PREFIX_RE = re.compile(
    r"(?:\b(?:not|never|neither|nor)\s+(?:yet\s+|currently\s+|being\s+)?|\bnon[-_\s]+)$",
    re.I,
)
_USAGE_BOOL_FLAGS = frozenset({
    "-h", "-v", "-V", "-B", "-I", "--help", "--version", "--verbose", "--json",
    "--standalone", "--auto", "--archived", "--ephemeral", "--worktree", "--desktop",
    "--autocompact", "--safe-mode", "--restricted", "--no-server", "--no-subagents",
    "--no-read-memories", "--no-session-persistence", "--no-skills", "--readonly",
    "--hooks", "--disable-slash-commands", "--disable-skills", "--skip-git-repo-check",
    "--ignore-user-config", "--ignore-rules", "--strict-config", "--strict-mcp-config",
    "--include-hook-events", "--dangerously-skip-permissions", "--dangerously-bypass-hook-trust",
    "--from-default-profile", "--dump-config", "--dump-default-config", "--dump-config-schema",
})
_USAGE_VALUE_FLAGS = frozenset({
    "-i", "--input-format", "--output-format", "--print-timeout", "--mode",
    "-m", "--model", "--effort", "--reasoning-effort", "--agent", "--settings",
    "--json-schema", "-a", "--ask-for-approval", "-s", "-c", "--config", "-C",
    "--enable", "--disable", "--profile", "-o", "--output-last-message",
    "--web-search", "--permission-mode", "--permission-prompts", "--tools",
    "--patch", "--approval-policy", "--session-id", "--add-dir", "--prompt",
    "--format",
})
_CLIENT_BOOL_FLAGS: dict[str, frozenset[str]] = {
    "agy": frozenset({"--sandbox"}),
    "antigravity": frozenset({"--sandbox"}),
    "claude": frozenset({"-p", "--print"}),
}
_CLIENT_VALUE_FLAGS: dict[str, frozenset[str]] = {
    "codex": frozenset({"--sandbox", "-p"}),
    "opencode": frozenset({"--sandbox"}),
}
_SUB_CMD_STOPWORDS = frozenset({
    "this", "that", "it", "which", "is", "was", "are", "were", "be", "been", "has", "have", "had",
    "support", "removed", "obsolete", "deprecated", "for", "with", "from", "and", "or", "the",
})

_CODEX_LEGACY_FEATURE_ALIASES: dict[str, str] = {"codex_hooks": "hooks"}
_CODEX_STATIC_DEPRECATED_FEATURES: frozenset[str] = frozenset({"multi_agent", "use_legacy_landlock", "web_search_cached", "web_search_request"})
_CODEX_STATIC_REMOVED_FEATURES: frozenset[str] = frozenset(
    "analytics_plan_history apply_patch_freeform apply_patch_preserve_line_endings apps_mcp_path_override "
    "code_mode_buffered_exec code_mode_host_grpc code_mode_tool_description_first codex_git_commit "
    "collaboration_modes defer_environment_context elevated_windows_sandbox enable_fanout "
    "experimental_windows_sandbox external_migration guardian_ext guardian_native_action_framing "
    "guardianv2.thread_context image_detail_original item_ids js_repl js_repl_tools_only "
    "local_thread_store_shared_compression multi_agent_mode personality plugin_discovery_prefetch "
    "plugin_hooks realtime_conversation remote_compaction_v2 remote_control remote_models request_rule "
    "resize_all_images responses_websockets responses_websockets_v2 search_tool send_async_message "
    "shell_zsh_fork skill_env_var_dependency_prompt skill_search sqlite stable_environment_tools steer "
    "terminal_resize_reflow tool_search tool_search_always_defer_mcp_tools transcript_v2 tui_app_server "
    "unavailable_dummy_tools undo unified_exec_zsh_fork use_linux_sandbox_bwrap workspace_owner_usage_nudge worktrees".split()
)
_CODEX_FEATURE_LINE_RE = re.compile(r"^(\S+)\s+(stable|experimental|under development|deprecated|removed)\s+(true|false)\s*$")


def compare_versions(installed: str | None, target: str | None) -> str:
    """比较已安装版本与目标版本，返回 current、update_available、newer_than_release 或 unknown。"""
    a = core.parse_version_key(installed)
    b = core.parse_version_key(target)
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


def probe_codex_feature_stages(
    exe: str | None, *, run_help_fn: Callable[[str, tuple[str, ...]], str],
) -> dict[str, set[str]]:
    """只读解析 codex features list 获取废弃与移除标志集合。"""
    deprecated = set(_CODEX_STATIC_DEPRECATED_FEATURES)
    removed = set(_CODEX_STATIC_REMOVED_FEATURES)
    if not exe:
        return {"deprecated": deprecated, "removed": removed}
    raw = run_help_fn(exe, ("features", "list"))
    for line in raw.splitlines():
        m = _CODEX_FEATURE_LINE_RE.fullmatch(line.strip())
        if not m:
            continue
        name, stage, _ = m.groups()
        deprecated.discard(name)
        removed.discard(name)
        if stage == "deprecated":
            deprecated.add(name)
        elif stage == "removed":
            removed.add(name)
    return {"deprecated": deprecated, "removed": removed}


def _extract_sig_flags_and_arity(text: str) -> tuple[list[str], str, bool, str]:
    parts = re.split(r"(?<![,| \t])  +|\t", text.lstrip(" \t"), maxsplit=1)
    col, out, pos = parts[0], [], 0
    saw_arg, has_val_arg = False, False
    while pos < len(col):
        m = _OPT_SIG_STEP_RE.match(col, pos)
        if not m:
            break
        if m.group(1) not in out:
            out.append(m.group(1))
        arg_raw = m.group(0)[len(m.group(1)):].lstrip(" =\t")
        if arg_raw:
            saw_arg = True
            if not arg_raw.startswith("[") and arg_raw.lower() not in ("bool", "boolean"):
                has_val_arg = True
        pos = m.end()
        m_sep = re.match(r"[ \t]*(?:,|\|)[ \t]*", col[pos:])
        if not m_sep or not _OPT_SIG_STEP_RE.match(col, pos + m_sep.end()):
            break
        pos += m_sep.end()
    tail, right = col[pos:].strip(), (parts[1].strip() if len(parts) > 1 else "")
    sig_ok = bool(out) and (not tail or bool(_DEPRECATED_TAIL_RE.match(tail)))
    arity = "value" if has_val_arg else ("bool" if not saw_arg else "unknown")
    return out, (f"{tail} {right}".strip() if (tail and right) else (tail or right)), sig_ok, arity


def _extract_sig_flags(text: str) -> tuple[list[str], str, bool]:
    flags, desc, sig_ok, _ = _extract_sig_flags_and_arity(text)
    return flags, desc, sig_ok


def _is_bool_cli_flag(flag: str) -> bool:
    if flag in _USAGE_BOOL_FLAGS:
        return True
    if flag.startswith("--"):
        low = flag.lower()
        return low in _USAGE_BOOL_FLAGS or low.startswith(("--no-", "--skip-", "--ignore-", "--dump-"))
    return False


def _cli_flag_arity(
    flag: str,
    *,
    cli_prog: str = "",
    extra_value_flags: frozenset[str] | set[str] = frozenset(),
    extra_bool_flags: frozenset[str] | set[str] = frozenset(),
) -> str:
    norm = flag.lower() if flag.startswith("--") else flag
    low_prog = cli_prog.strip().lower()
    if norm in _CLIENT_VALUE_FLAGS.get(low_prog, frozenset()):
        return "value"
    if norm in _CLIENT_BOOL_FLAGS.get(low_prog, frozenset()) or _is_bool_cli_flag(flag):
        return "bool"
    if norm in _USAGE_VALUE_FLAGS or flag in extra_value_flags or norm in extra_value_flags:
        return "value"
    if flag in extra_bool_flags or norm in extra_bool_flags:
        return "bool"
    return "unknown"


def _consume_cli_option_step(
    toks: tuple[str, ...] | list[str],
    idx: int,
    *,
    cli_prog: str = "",
    extra_value_flags: frozenset[str] | set[str] = frozenset(),
    extra_bool_flags: frozenset[str] | set[str] = frozenset(),
    expected_next_subcmd: str | None = None,
    stop_on_bracket: bool = False,
) -> int:
    tok = toks[idx]
    if "=" in tok or _ATTACHED_SHORT_OPT_RE.fullmatch(tok):
        return idx + 1
    arity = _cli_flag_arity(
        tok,
        cli_prog=cli_prog,
        extra_value_flags=extra_value_flags,
        extra_bool_flags=extra_bool_flags,
    )
    if arity == "bool" or idx + 1 >= len(toks):
        return idx + 1
    nxt = toks[idx + 1]
    if nxt.startswith("-") or (stop_on_bracket and nxt.startswith("[")) or _USAGE_OPT_PLACEHOLDER_RE.fullmatch(nxt):
        return idx + 1
    if arity == "value" or nxt.startswith("<"):
        return idx + 2
    is_sub_cand = bool(_BARE_SUBCMD_TOK_RE.fullmatch(nxt)) and (
        (nxt == expected_next_subcmd)
        if expected_next_subcmd is not None
        else ((nxt not in _USAGE_ARG_TYPE_WORDS) if stop_on_bracket else (nxt in _COMPACT_STUB_CMDS))
    )
    return (idx + 1) if is_sub_cand else (idx + 2)


def _is_usage_section_header(s_val: str) -> bool:
    low_s = s_val.lower()
    return (low_s.startswith(("usage:", "usage of ")) or low_s == "usage") and not bool(_SUB_HDR_RE.match(s_val))


def _is_decl_section_header(s_val: str) -> bool:
    return bool(
        _is_usage_section_header(s_val)
        or _REMOVED_SECTION_RE.match(s_val)
        or _DEPRECATED_SECTION_RE.match(s_val)
        or _FORMAL_DECL_SECTION_RE.match(s_val)
    )


def _prescan_help_option_arity(help_txt: str) -> tuple[frozenset[str], frozenset[str]]:
    val_flags: set[str] = set()
    bool_flags: set[str] = set()
    in_skip = False
    skip_ind = 0
    opt_ind: int | None = None
    sub_parent_ind: int | None = None
    sub_hdr_ind: int | None = None

    for ln in help_txt.splitlines():
        s = ln.strip()
        ind = len(ln) - len(ln.lstrip(" \t"))
        if not s:
            continue
        is_non_decl_colon = s.endswith(":") and not s.startswith("-") and not _is_decl_section_header(s)
        is_prose_hdr = bool(_SUB_HDR_RE.match(s) or (ind == 0 and _PROSE_SECTION_RE.match(s)) or is_non_decl_colon)
        if sub_parent_ind is not None:
            if sub_hdr_ind is not None and ind > sub_hdr_ind:
                continue
            if ind == 0 and not s.startswith("-") and not is_prose_hdr and not _is_decl_section_header(s):
                sub_parent_ind = sub_hdr_ind = opt_ind = None
                in_skip, skip_ind = True, 0
                continue
            if ind <= sub_parent_ind or (sub_hdr_ind is not None and ind < sub_hdr_ind):
                sub_parent_ind = sub_hdr_ind = None
            else:
                continue
        if in_skip:
            if ind > skip_ind:
                continue
            if is_prose_hdr:
                skip_ind = ind
                continue
            if ind < skip_ind or (not s.startswith("-") and _is_decl_section_header(s)):
                in_skip = False
                opt_ind = None
            else:
                continue
        if is_prose_hdr:
            if opt_ind is not None and ind > opt_ind:
                sub_parent_ind = opt_ind if sub_parent_ind is None else min(sub_parent_ind, opt_ind)
                sub_hdr_ind = ind if sub_hdr_ind is None else min(sub_hdr_ind, ind)
            else:
                opt_ind = sub_parent_ind = sub_hdr_ind = None
                in_skip, skip_ind = True, ind
            continue
        if ind == 0 and not s.startswith("-"):
            opt_ind = None
        if s.lower().startswith(("usage:", "usage of ")):
            for m_u in re.finditer(rf"({_FLAG_TOK_PAT})[ \t]*<[^>\r\n]+>", s):
                f_tok = m_u.group(1)
                if not _is_bool_cli_flag(f_tok):
                    val_flags.add(f_tok.lower() if f_tok.startswith("--") else f_tok)
            continue
        if _HELP_OPT_HEADER_RE.match(ln) and not _COMPACT_OPT_LINE_RE.fullmatch(s):
            if opt_ind is not None and ind > opt_ind and not (ind == opt_ind + 4 and s.startswith("--")):
                continue
            flags, _, sig_ok, arity = _extract_sig_flags_and_arity(ln)
            if sig_ok:
                opt_ind = ind
                norm_fs = [(f.lower() if f.startswith("--") else f) for f in flags]
                if arity == "value":
                    val_flags.update(f for f in norm_fs if not _is_bool_cli_flag(f))
                elif arity == "bool":
                    bool_flags.update(norm_fs)
    bool_flags -= val_flags
    return frozenset(val_flags), frozenset(bool_flags)


def _extract_subcmd_path_from_args(
    args: tuple[str, ...] | list[str],
    *,
    cli_prog: str = "",
    extra_value_flags: frozenset[str] | set[str] = frozenset(),
    extra_bool_flags: frozenset[str] | set[str] = frozenset(),
) -> tuple[str, ...]:
    """跳过前置命令行选项及其参数值，提取无头帮助调用对应的目标子命令路径。"""
    sub_list: list[str] = []
    idx, n = 0, len(args)
    while idx < n:
        tok = args[idx]
        if tok.startswith("-"):
            if sub_list:
                break
            idx = _consume_cli_option_step(
                args,
                idx,
                cli_prog=cli_prog,
                extra_value_flags=extra_value_flags,
                extra_bool_flags=extra_bool_flags,
            )
            continue
        sub_list.append(tok)
        idx += 1
    return tuple(sub_list)


def _parse_usage_line_path(
    raw_u: str,
    *,
    active_progs: set[str],
    expected_subcmd_path: tuple[str, ...] | None,
    cli_prog: str = "",
    extra_value_flags: frozenset[str] | set[str] = frozenset(),
    extra_bool_flags: frozenset[str] | set[str] = frozenset(),
) -> tuple[str, tuple[str, ...] | None, str, str]:
    """解析 Usage 行命令层级，区分空标题、折行参数续行与带精确子命令路径的命令用法行。"""
    if re.match(r"(?i)^usage\s*:\s*$", raw_u) or raw_u.lower() == "usage":
        return "header_only", None, "", ""
    if m_of := re.match(r"(?i)^usage\s+of\s+([^\s:]+):?\s*(.*)$", raw_u):
        rest = f"{m_of.group(1)} {m_of.group(2)}".strip()
    elif m_u := re.match(r"(?i)^usage\s*:\s*(.+)$", raw_u):
        rest = m_u.group(1).strip()
    elif m_or := re.match(r"(?i)^or\s*:\s*(.+)$", raw_u):
        rest = m_or.group(1).strip()
    else:
        rest = raw_u
    toks = _USAGE_TOKEN_RE.findall(rest)
    if not toks:
        return "header_only", None, "", ""
    t0 = toks[0]
    if t0[0] in "-<[{|(":
        return "continuation", None, "", rest
    prog_stem = re.sub(
        r"\.(?:exe|cmd|bat|ps1|sh)$",
        "",
        t0.replace("\\", "/").rsplit("/", 1)[-1],
        flags=re.I,
    ).lower()
    eff_prog = cli_prog or prog_stem or (next(iter(active_progs)) if len(active_progs) == 1 else "")
    sub_list: list[str] = []
    if expected_subcmd_path and prog_stem == expected_subcmd_path[0] and prog_stem not in active_progs:
        sub_list.append(prog_stem)
    idx, n_toks = 1, len(toks)
    while idx < n_toks:
        tok = toks[idx]
        if _USAGE_OPT_PLACEHOLDER_RE.fullmatch(tok):
            idx += 1
            continue
        if tok.startswith("[-"):
            while idx < n_toks and "]" not in toks[idx]:
                idx += 1
            if idx < n_toks:
                idx += 1
            continue
        if (
            _HELP_FLAG_TOKEN_RE.fullmatch(tok)
            or re.match(rf"^{_FLAG_TOK_PAT}=", tok)
            or _ATTACHED_SHORT_OPT_RE.fullmatch(tok)
        ):
            exp_nxt = (
                expected_subcmd_path[len(sub_list)]
                if (expected_subcmd_path and len(sub_list) < len(expected_subcmd_path))
                else None
            )
            idx = _consume_cli_option_step(
                toks,
                idx,
                cli_prog=eff_prog,
                extra_value_flags=extra_value_flags,
                extra_bool_flags=extra_bool_flags,
                expected_next_subcmd=exp_nxt,
                stop_on_bracket=True,
            )
            continue
        if _BARE_SUBCMD_TOK_RE.fullmatch(tok) and tok != "or":
            sub_list.append(tok)
            idx += 1
        else:
            break
    norm_u = raw_u if raw_u.lower().startswith("usage") else f"Usage: {rest}"
    return "command", tuple(sub_list), prog_stem, norm_u


def _truncate_usage_at_subcmd(
    norm_u: str,
    *,
    target_depth: int,
    active_progs: set[str],
    expected_subcmd_path: tuple[str, ...] | None,
    cli_prog: str = "",
    extra_value_flags: frozenset[str] | set[str] = frozenset(),
    extra_bool_flags: frozenset[str] | set[str] = frozenset(),
) -> str:
    """截取命令 Usage 行在指定层级子命令之前的前缀部分，保留顶层选项并隔离下级子命令专属选项。"""
    m_u = re.match(r"(?i)^usage\s*:\s*(.+)$", norm_u)
    rest = m_u.group(1).strip() if m_u else norm_u.strip()
    toks = _USAGE_TOKEN_RE.findall(rest)
    if not toks:
        return ""
    prog_stem = re.sub(
        r"\.(?:exe|cmd|bat|ps1|sh)$",
        "",
        toks[0].replace("\\", "/").rsplit("/", 1)[-1],
        flags=re.I,
    ).lower()
    eff_prog = cli_prog or prog_stem or (next(iter(active_progs)) if len(active_progs) == 1 else "")
    sub_count = 1 if (expected_subcmd_path and prog_stem == expected_subcmd_path[0] and prog_stem not in active_progs) else 0
    if sub_count > target_depth:
        return ""
    idx, n_toks = 1, len(toks)
    while idx < n_toks:
        tok = toks[idx]
        if _USAGE_OPT_PLACEHOLDER_RE.fullmatch(tok):
            idx += 1
            continue
        if tok.startswith("[-"):
            while idx < n_toks and "]" not in toks[idx]:
                idx += 1
            if idx < n_toks:
                idx += 1
            continue
        if (
            _HELP_FLAG_TOKEN_RE.fullmatch(tok)
            or re.match(rf"^{_FLAG_TOK_PAT}=", tok)
            or _ATTACHED_SHORT_OPT_RE.fullmatch(tok)
        ):
            exp_nxt = (
                expected_subcmd_path[sub_count]
                if (expected_subcmd_path and sub_count < len(expected_subcmd_path))
                else None
            )
            idx = _consume_cli_option_step(
                toks,
                idx,
                cli_prog=eff_prog,
                extra_value_flags=extra_value_flags,
                extra_bool_flags=extra_bool_flags,
                expected_next_subcmd=exp_nxt,
                stop_on_bracket=True,
            )
            continue
        if _BARE_SUBCMD_TOK_RE.fullmatch(tok) and tok != "or":
            if sub_count == target_depth:
                return f"Usage: {' '.join(toks[:idx])}"
            sub_count += 1
            idx += 1
        else:
            break
    return ""


def _desc_has_lifecycle_predicate(lines: list[str], toks: list[str], *, removed_only: bool) -> bool:
    """判定说明文本是否针对当前选项或命令本身声明已废弃或已移除（区分将来计划移除与已经移除，排除修饰其他名词宾语的功能描述）。"""
    joined = re.sub(r"\s+", " ", " ".join(lines)).strip()
    if not joined:
        return False
    future_rem_pat = (
        r"(?:(?:will(?:\s+soon)?\s+be|to\s+be)\s+(?:removed|obsolete)"
        r"|(?:scheduled|planned)\s+(?:for\s+removal|to\s+be\s+(?:removed|obsolete)))"
    )
    kw_pat = r"(?:removed|obsolete)" if removed_only else rf"(?:deprecated|removed|obsolete|{future_rem_pat})"
    caps_pat = r"(?:REMOVED|OBSOLETE)" if removed_only else r"(?:DEPRECATED|REMOVED|OBSOLETE)"
    tag_tail = r"in|since|from|as|by|and|or|use|see|is|was|has" if removed_only else r"in|since|from|as|by|and|or|use|see|is|was|has|will"
    coord_dep_pat = (
        r"(?:(?:deprecated|obsolete)"
        r"(?:\s*\([^)\r\n]{1,40}\)|\s+(?:in|since|from|as|at|on|by|for|with|after|before|due|via|per|without)(?![A-Za-z0-9_-])[^;!?\r\n,()]{0,60}?){0,2}"
        r"|legacy\b[^;!?\r\n,()]{0,40}?)"
        r"\s*(?:[,;]\s*(?:and\s+)?|\band\s+)"
        r"(?:(?:was|is|has(?:\s+already)?\s+been)\s+)?"
        r"(?:(?:now|currently|already|officially)\s+)?"
    )
    post_kw_tail_pat = (
        rf"(?=$|\s*[:;,.\-—()\[\]]|\s+{_SELF_ITEM_NOUN_PAT}(?![A-Za-z0-9_-])|"
        r"\s+(?:in|since|from|as|by|for|to|with|at|on|under|after|before|because|due|via|per|without|"
        r"and|or|but|use|using|prefer|see|replace|replaced|instead|please|now|already|officially)(?![A-Za-z0-9_-]))"
    )
    tag_re = re.compile(
        rf"[\[(]\s*(?:{coord_dep_pat})?(?P<kw>{kw_pat})(?=\s*[\]):;,.\-—]|\s+(?:{tag_tail})(?![A-Za-z0-9_-]))",
        re.I,
    )
    caps_tag_re = re.compile(rf"(?:^|(?<=[ \t]))(?P<kw>{caps_pat})(?=\s*(?:[:;,.\-—)\]]|$))")
    colon_lbl_re = re.compile(rf"^(?P<kw>{kw_pat})\s*:", re.I)
    lead_aux = r"(?:was|is|has(?:\s+already)?\s+been)"
    lead_pred_re = re.compile(
        rf"^(?:{lead_aux}\s+)?(?:{coord_dep_pat})?(?P<kw>{kw_pat})(?![A-Za-z0-9_-]){post_kw_tail_pat}",
        re.I,
    )
    subj_alts = [rf"(?:^|\b(?:this|the|that)\s+){_SELF_ITEM_NOUN_PAT}", r"^it"]
    own_esc = [re.escape(t) for t in toks if t]
    own_subj_pat = ""
    if own_esc:
        own_union = "|".join(own_esc)
        own_subj_pat = rf"(?:^|\b(?:this|the)\s+)[`'\"\[]?(?:{own_union})[`'\"\]]?(?:\s+{_SELF_ITEM_NOUN_PAT})?"
        subj_alts.append(own_subj_pat)
    subj_aux = r"(?:is|was|has(?:\s+already)?\s+been)" if removed_only else r"(?:is|was|has(?:\s+already)?\s+been|will(?:\s+soon)?\s+be)"
    base_kw = r"(?:removed|obsolete)" if removed_only else r"(?:deprecated|removed|obsolete)"
    subj_body = (
        rf"{subj_aux}(?:\s+(?:now|currently|already|officially|marked(?:\s+as)?))?"
        rf"\s+(?:{coord_dep_pat})?(?P<kw>{base_kw})\b{post_kw_tail_pat}"
    )
    if not removed_only:
        subj_body = rf"(?:{subj_body}|(?:(?:is|are|was|were)\s+)?(?P<fkw>{future_rem_pat})\b)"
    subj_pred_re = re.compile(rf"(?:{'|'.join(subj_alts)})\s+{subj_body}", re.I)
    own_subj_pred_re = re.compile(rf"{own_subj_pat}\s+{subj_body}", re.I) if own_subj_pat else None
    subord_obj_re = re.compile(r"\bwhether\b|(?<!^)\b(?:if|when|whenever|unless|until)\b", re.I)
    tail_cond_re = re.compile(r"\b(?:if|when|whenever|unless|until)\b", re.I)

    def _prefix_clear(prefix: str) -> bool:
        return (
            not _NEGATED_DEPRECATION_PREFIX_RE.search(prefix)
            and not any(f not in toks for f in _HELP_FLAG_TOKEN_RE.findall(prefix))
        )

    def _subj_match_clear(m: re.Match[str], cl_str: str) -> bool:
        kw_pos = m.start("kw") if m.groupdict().get("kw") is not None else m.start("fkw")
        if not _prefix_clear(cl_str[:kw_pos]):
            return False
        subj_pre = cl_str[:m.start()]
        if subord_obj_re.search(subj_pre) or tail_cond_re.search(re.split(r"[,:]", subj_pre)[-1]):
            return False
        return True

    def _split_top_semicolons(cl_txt: str) -> list[str]:
        parts: list[str] = []
        cur_start, depth = 0, 0
        for idx_ch, ch in enumerate(cl_txt):
            if ch in "([":
                depth += 1
            elif ch in ")]":
                depth = max(0, depth - 1)
            elif ch == ";" and depth == 0:
                parts.append(cl_txt[cur_start:idx_ch])
                cur_start = idx_ch + 1
        parts.append(cl_txt[cur_start:])
        return parts

    for raw_cl in re.split(r"(?:\.(?=\s|$)|(?<!\d)\.(?!\d)|[!?])+", joined):
        semi_parts = _split_top_semicolons(raw_cl)
        sub_clauses: list[tuple[str, str]] = [(raw_cl, "")]
        if len(semi_parts) > 1:
            acc_pre = ""
            for sp_idx, sp in enumerate(semi_parts):
                sub_clauses.append((sp, acc_pre))
                acc_pre = f"{acc_pre};{sp}" if sp_idx > 0 else sp
        for sub_cl, semi_pre in sub_clauses:
            cl_s = sub_cl.strip()
            if not cl_s:
                continue
            if not semi_pre or _prefix_clear(semi_pre):
                if any(_prefix_clear(cl_s[:m.start("kw")]) for m in tag_re.finditer(cl_s)):
                    return True
                if any(
                    _prefix_clear(cl_s[:m.start("kw")])
                    and (m.start("kw") == 0 or bool(re.search(r"[:;,(\[-]\s*$", cl_s[:m.start("kw")])))
                    for m in caps_tag_re.finditer(cl_s)
                ):
                    return True
                if colon_lbl_re.match(cl_s):
                    return True
                cand_lead = re.sub(r"^and\s+", "", cl_s, flags=re.I) if semi_pre else cl_s
                m_lp = lead_pred_re.match(cand_lead)
                if m_lp is not None and _prefix_clear(cand_lead[:m_lp.start("kw")]):
                    return True
                if any(_subj_match_clear(m, cl_s) for m in subj_pred_re.finditer(cl_s)):
                    return True
            elif own_subj_pred_re is not None and any(_subj_match_clear(m, cl_s) for m in own_subj_pred_re.finditer(cl_s)):
                return True
    return False


def _scan_help_declarations(
    help_txt: str,
    *,
    inline_subcmds: frozenset[str] = frozenset(),
    cli_prog: str = "",
    expected_subcmd_path: tuple[str, ...] | None = None,
) -> tuple[list[str], set[str], set[str], set[str], list[tuple[list[str], list[str]]]]:
    usage_lines, declared_flags, declared_cmds, removed_tokens, blocks = [], set(), set(), set(), []
    cur_tokens, cur_lines, cur_extra_flags, rej_toks, rej_lines = [], [], [], [], []
    opt_ind = cmd_ind = sub_parent_ind = sub_hdr_ind = rej_ind = None
    prose_sec_ind = 0
    lifecycle_stack: list[tuple[int, str]] = []
    in_examples = in_prose_sec = in_usage = in_opt_desc = in_cmd_sec = False
    cur_is_opt = opt_short = sub_saw_blank = sub_is_examples = example_cont = usage_cur_matched = rej_sub_skip = False
    saw_command_usage = saw_matched_expected_usage = pending_new_usage_block = saw_non_usage_since_block = False
    usage_block_matched = not expected_subcmd_path
    base_usage_path: tuple[str, ...] | None = expected_subcmd_path
    doc_val_flags, doc_bool_flags = _prescan_help_option_arity(help_txt)
    active_progs: set[str] = set()
    if cli_prog:
        low_prog = cli_prog.strip().lower()
        active_progs.add(low_prog)
        if low_prog == "agy":
            active_progs.add("antigravity")
        elif low_prog == "antigravity":
            active_progs.add("agy")
        elif low_prog == "opencode":
            active_progs.add("opencode-cli")
        elif low_prog == "opencode-cli":
            active_progs.add("opencode")

    def _in_removed_sec() -> bool:
        return any(kind == "removed" for _, kind in lifecycle_stack)

    def _in_deprecated_sec() -> bool:
        return (not _in_removed_sec()) and any(kind == "deprecated" for _, kind in lifecycle_stack)

    def _is_removed(lines: list[str], toks: list[str]) -> bool:
        return _desc_has_lifecycle_predicate(lines, toks, removed_only=True)

    def _scope_active() -> bool:
        return not (expected_subcmd_path is not None and saw_command_usage and not usage_block_matched)

    def _flush_rej() -> None:
        nonlocal rej_ind, rej_toks, rej_lines, rej_sub_skip, saw_non_usage_since_block
        if rej_toks:
            saw_non_usage_since_block = True
        rem_sec = _in_removed_sec()
        if _scope_active() and rej_toks and (rem_sec or _is_removed(rej_lines, rej_toks)):
            removed_tokens.update(rej_toks)
            eff_rej_lines = [*rej_lines, ". [REMOVED]"] if (rem_sec and not _is_removed(rej_lines, rej_toks)) else rej_lines
            blocks.append((rej_toks, eff_rej_lines))
        rej_ind, rej_toks, rej_lines, rej_sub_skip = None, [], [], False

    def _flush() -> None:
        nonlocal cur_tokens, cur_lines, cur_extra_flags, cur_is_opt, saw_non_usage_since_block
        _flush_rej()
        if cur_tokens:
            saw_non_usage_since_block = True
        if _scope_active() and cur_tokens:
            rem_sec = _in_removed_sec()
            if rem_sec or _is_removed(cur_lines, cur_tokens):
                removed_tokens.update(cur_tokens)
                eff_lines = [*cur_lines, ". [REMOVED]"] if (rem_sec and not _is_removed(cur_lines, cur_tokens)) else cur_lines
                blocks.append((cur_tokens, eff_lines))
            else:
                (declared_flags if cur_is_opt else declared_cmds).update(cur_tokens)
                if cur_extra_flags:
                    declared_flags.update(cur_extra_flags)
                eff_cur_lines = [*cur_lines, ". [DEPRECATED]"] if _in_deprecated_sec() else cur_lines
                blocks.append((cur_tokens, eff_cur_lines))
        cur_tokens, cur_lines, cur_extra_flags, cur_is_opt = [], [], [], False

    def _aligned_long_opt(ind_v: int, s_v: str, raw_ln: str) -> bool:
        return bool(
            in_opt_desc and opt_short and opt_ind is not None and ind_v == opt_ind + 4
            and s_v.startswith("--") and _extract_sig_flags(raw_ln)[2]
        )

    for ln in help_txt.splitlines():
        s = ln.strip()
        ind = len(ln) - len(ln.lstrip(" \t"))
        if rej_ind is not None and s:
            if ind > rej_ind:
                if _SUB_HDR_RE.match(s):
                    rej_sub_skip = True
                elif not rej_sub_skip:
                    rej_lines.append(s)
                continue
            _flush_rej()
        def _is_formal_top_section(s_val: str) -> bool:
            return bool(_is_decl_section_header(s_val) or _PROSE_SECTION_RE.match(s_val))

        def _record_usage_line(s_val: str) -> None:
            nonlocal base_usage_path, usage_cur_matched, saw_command_usage, saw_matched_expected_usage
            nonlocal pending_new_usage_block, usage_block_matched, saw_non_usage_since_block
            rem_sec = _in_removed_sec()
            low_sv = s_val.lower()
            if not rem_sec and (low_sv.startswith(("usage:", "usage of ")) or low_sv == "usage") and saw_non_usage_since_block:
                pending_new_usage_block = True
            u_kind, u_path, u_prog, norm_u = _parse_usage_line_path(
                s_val,
                active_progs=active_progs,
                expected_subcmd_path=expected_subcmd_path,
                cli_prog=cli_prog,
                extra_value_flags=doc_val_flags,
                extra_bool_flags=doc_bool_flags,
            )
            if u_kind == "header_only":
                usage_cur_matched = False
                return
            if u_kind == "continuation":
                if usage_cur_matched:
                    if rem_sec:
                        if _scope_active():
                            removed_tokens.update(_HELP_FLAG_TOKEN_RE.findall(s_val))
                    else:
                        usage_lines.append(s_val)
                return
            assert u_path is not None
            if rem_sec:
                prog_ok = (
                    (not u_prog)
                    or (not active_progs)
                    or (u_prog in active_progs)
                    or bool(expected_subcmd_path and u_prog == expected_subcmd_path[0])
                )
                if not prog_ok or not _scope_active():
                    usage_cur_matched = False
                    return
                eff_base = base_usage_path if base_usage_path is not None else u_path
                usage_cur_matched = (u_path == eff_base)
                if usage_cur_matched:
                    removed_tokens.update(_HELP_FLAG_TOKEN_RE.findall(norm_u))
                elif len(u_path) > len(eff_base) and u_path[:len(eff_base)] == eff_base:
                    child_cmd = u_path[len(eff_base)]
                    if child_cmd in inline_subcmds and len(u_path) == len(eff_base) + 1:
                        removed_tokens.update(_HELP_FLAG_TOKEN_RE.findall(norm_u))
                    else:
                        pref_u = _truncate_usage_at_subcmd(
                            norm_u,
                            target_depth=len(eff_base),
                            active_progs=active_progs,
                            expected_subcmd_path=expected_subcmd_path,
                            cli_prog=cli_prog,
                            extra_value_flags=doc_val_flags,
                            extra_bool_flags=doc_bool_flags,
                        )
                        if pref_u:
                            removed_tokens.update(_HELP_FLAG_TOKEN_RE.findall(pref_u))
                return
            if pending_new_usage_block:
                pending_new_usage_block = False
                usage_block_matched = False
                saw_non_usage_since_block = False
            saw_command_usage = True
            if u_prog and not active_progs:
                active_progs.add(u_prog)
            prog_ok = (
                (not u_prog)
                or (u_prog in active_progs)
                or bool(expected_subcmd_path and u_prog == expected_subcmd_path[0])
            )
            if not prog_ok:
                usage_cur_matched = False
                return
            if base_usage_path is None:
                base_usage_path = u_path
            usage_cur_matched = (u_path == base_usage_path)
            if expected_subcmd_path is not None:
                if u_path == expected_subcmd_path:
                    saw_matched_expected_usage = True
                    usage_block_matched = True
            else:
                usage_block_matched = True
            if usage_cur_matched:
                usage_lines.append(norm_u)
            elif len(u_path) > len(base_usage_path) and u_path[:len(base_usage_path)] == base_usage_path:
                child_cmd = u_path[len(base_usage_path)]
                declared_cmds.add(child_cmd)
                if child_cmd in inline_subcmds and len(u_path) == len(base_usage_path) + 1:
                    usage_lines.append(norm_u)
                else:
                    pref_u = _truncate_usage_at_subcmd(
                        norm_u,
                        target_depth=len(base_usage_path),
                        active_progs=active_progs,
                        expected_subcmd_path=expected_subcmd_path,
                        cli_prog=cli_prog,
                        extra_value_flags=doc_val_flags,
                        extra_bool_flags=doc_bool_flags,
                    )
                    if pref_u:
                        usage_lines.append(pref_u)

        is_non_decl_colon = bool(s and not s.startswith("-") and s.endswith(":") and not _is_decl_section_header(s))
        is_sub_hdr = bool(_SUB_HDR_RE.match(s))
        if in_examples or in_prose_sec:
            if in_examples and example_cont:
                example_cont = bool(s) and s.endswith("\\")
                continue
            if not s:
                continue
            if ind > prose_sec_ind:
                if in_examples:
                    example_cont = s.endswith("\\")
                continue
            if is_sub_hdr or _PROSE_SECTION_RE.match(s) or is_non_decl_colon:
                while lifecycle_stack and lifecycle_stack[-1][0] >= ind:
                    lifecycle_stack.pop()
                is_ex_hdr = bool(_EXAMPLE_HDR_RE.match(s))
                in_examples, in_prose_sec = is_ex_hdr, (not is_ex_hdr)
                prose_sec_ind = ind
                example_cont = False
                continue
            if not s.startswith("-") and _is_decl_section_header(s):
                pass
            elif ind < prose_sec_ind:
                in_examples = in_prose_sec = example_cont = False
                prose_sec_ind = 0
            else:
                if in_examples:
                    example_cont = s.endswith("\\")
                continue

        if sub_parent_ind is not None:
            if not s:
                sub_saw_blank = True
                continue
            if sub_hdr_ind is not None and ind > sub_hdr_ind:
                continue
            if (
                ind == 0
                and not s.startswith("-")
                and not is_sub_hdr
                and not is_non_decl_colon
                and not _is_formal_top_section(s)
            ):
                _flush()
                lifecycle_stack.clear()
                in_examples, in_prose_sec = sub_is_examples, (not sub_is_examples)
                prose_sec_ind = 0
                example_cont = s.endswith("\\") if sub_is_examples else False
                in_usage = in_opt_desc = in_cmd_sec = opt_short = False
                opt_ind = cmd_ind = sub_parent_ind = sub_hdr_ind = None
                sub_saw_blank = sub_is_examples = False
                continue
            if (
                ind <= sub_parent_ind
                or (sub_hdr_ind is not None and ind < sub_hdr_ind)
                or (
                    sub_is_examples
                    and sub_saw_blank
                    and (sub_hdr_ind is None or ind <= sub_hdr_ind)
                    and _aligned_long_opt(ind, s, ln)
                    and bool(_extract_sig_flags(ln)[1])
                )
            ):
                exited_via_dedent = ind > sub_parent_ind
                sub_parent_ind, sub_hdr_ind, sub_saw_blank, sub_is_examples = None, None, False, False
                if exited_via_dedent and _HELP_OPT_HEADER_RE.match(ln) and _extract_sig_flags(ln)[2]:
                    in_opt_desc = False
            elif sub_hdr_ind is not None and ind == sub_hdr_ind and (is_sub_hdr or is_non_decl_colon):
                sub_is_examples = bool(_EXAMPLE_HDR_RE.match(s))
                sub_saw_blank = False
                continue
            else:
                continue

        if is_sub_hdr and not (in_examples or in_prose_sec):
            is_ex_hdr = bool(_EXAMPLE_HDR_RE.match(s))
            if in_opt_desc and opt_ind is not None and ind > opt_ind:
                sub_parent_ind = opt_ind if sub_parent_ind is None else min(sub_parent_ind, opt_ind)
                sub_hdr_ind = ind if sub_hdr_ind is None else min(sub_hdr_ind, ind)
                sub_saw_blank, sub_is_examples = False, (sub_is_examples or is_ex_hdr)
            elif cur_tokens and not cur_is_opt and cmd_ind is not None and ind > cmd_ind:
                sub_parent_ind = cmd_ind if sub_parent_ind is None else min(sub_parent_ind, cmd_ind)
                sub_hdr_ind = ind if sub_hdr_ind is None else min(sub_hdr_ind, ind)
                sub_saw_blank, sub_is_examples = False, (sub_is_examples or is_ex_hdr)
            else:
                _flush()
                while lifecycle_stack and lifecycle_stack[-1][0] >= ind:
                    lifecycle_stack.pop()
                in_examples, in_prose_sec = is_ex_hdr, (not is_ex_hdr)
                prose_sec_ind = ind
                in_usage = in_opt_desc = in_cmd_sec = opt_short = example_cont = False
                opt_ind = cmd_ind = sub_parent_ind = sub_hdr_ind = None
                sub_saw_blank = sub_is_examples = False
            continue
        if s and not s.startswith("-") and (
            ind == 0
            or ((in_examples or in_prose_sec) and ind <= prose_sec_ind and _is_decl_section_header(s))
            or (
                s.endswith(":")
                and (not in_opt_desc or opt_ind is None or ind <= opt_ind)
                and (not (cur_tokens and not cur_is_opt) or cmd_ind is None or ind <= cmd_ind)
            )
        ):
            _flush()
            while lifecycle_stack and lifecycle_stack[-1][0] >= ind:
                lifecycle_stack.pop()
            in_examples = in_prose_sec = in_opt_desc = opt_short = example_cont = False
            prose_sec_ind = 0
            opt_ind = cmd_ind = sub_parent_ind = sub_hdr_ind = None
            sub_saw_blank = sub_is_examples = False
            if _is_usage_section_header(s):
                in_usage, in_cmd_sec = True, False
                _record_usage_line(s)
            elif _REMOVED_SECTION_RE.match(s):
                saw_non_usage_since_block = True
                lifecycle_stack.append((ind, "removed"))
                in_usage = False
                in_cmd_sec = bool(re.search(r"(?:sub)?commands?\b", s, re.I))
            elif _DEPRECATED_SECTION_RE.match(s):
                saw_non_usage_since_block = True
                lifecycle_stack.append((ind, "deprecated"))
                in_usage = False
                in_cmd_sec = bool(re.search(r"(?:sub)?commands?\b", s, re.I))
            elif _FORMAL_DECL_SECTION_RE.match(s):
                saw_non_usage_since_block = True
                in_usage, in_cmd_sec = False, bool(_CMD_SECTION_RE.match(s))
            elif s.endswith(":") or _PROSE_SECTION_RE.match(s) or _EXAMPLE_HDR_RE.match(s):
                saw_non_usage_since_block = True
                is_ex_hdr = bool(_EXAMPLE_HDR_RE.match(s))
                in_examples, in_prose_sec, prose_sec_ind = is_ex_hdr, (not is_ex_hdr), ind
                in_usage = in_cmd_sec = False
            else:
                in_usage = in_cmd_sec = False
            continue
        if in_examples or in_prose_sec or sub_parent_ind is not None:
            continue
        if not s:
            in_usage = False
            continue
        if in_usage and ind > 0 and s.startswith("-") and (
            not usage_cur_matched or not re.search(r"(?<![,| \t])  +|\t", s)
        ):
            _record_usage_line(s)
            continue
        if in_opt_desc and opt_ind is not None and ind > opt_ind and not _aligned_long_opt(ind, s, ln):
            if _HELP_OPT_HEADER_RE.match(ln):
                opt_short, rej_ind = False, ind
                continue
            cur_lines.append(s)
            if ind <= opt_ind + 4:
                opt_short = False
            continue
        if cur_tokens and not cur_is_opt and cmd_ind is not None and ind > cmd_ind:
            m_sub = _HELP_CMD_HEADER_RE.match(ln)
            is_sub_cmd = False
            if m_sub:
                sub_after = ln[m_sub.end():]
                sub_tail = sub_after.strip()
                sub_toks = [c.strip() for c in m_sub.group(1).split(",") if c.strip()]
                p_sub = re.split(r"  +|\t", sub_tail, maxsplit=1)
                sub_rem = re.sub(rf"^(?:{_CMD_ARG_TOK}[ \t]+)+", "", sub_tail)
                non_stop = bool(sub_toks and sub_toks[0] not in _SUB_CMD_STOPWORDS)
                is_sub_cmd = bool(
                    re.match(r"^(?:[ \t]{2,}|\t)", sub_after)
                    or (len(p_sub) > 1 and _CMD_ARG_SEQ_RE.fullmatch(p_sub[0].strip()))
                    or (bool(sub_tail) and bool(_CMD_ARG_SEQ_RE.fullmatch(sub_tail)))
                    or (non_stop and bool(re.match(rf"^{_CMD_ARG_TOK}(?=$|[ \t])", sub_tail)))
                    or (
                        non_stop
                        and (
                            _DEPRECATED_TAIL_RE.match(sub_tail)
                            or _DEPRECATED_TAIL_RE.match(sub_rem)
                            or _is_removed([sub_tail], sub_toks)
                            or (bool(sub_rem) and _is_removed([sub_rem], sub_toks))
                        )
                    )
                )
            if _HELP_OPT_HEADER_RE.match(ln) or is_sub_cmd:
                rej_ind = ind
                continue
            cur_lines.append(s)
            continue
        if _HELP_OPT_HEADER_RE.match(ln):
            flags, rest, sig_ok = (list(dict.fromkeys(s.split())), "", True) if _COMPACT_OPT_LINE_RE.fullmatch(s) else _extract_sig_flags(ln)
            _flush()
            if sig_ok:
                in_usage, in_opt_desc, opt_ind = False, True, ind
                opt_short = bool(flags and len(flags[0]) == 2 and flags[0].startswith("-"))
                cur_tokens, cur_lines, cur_is_opt = flags, ([rest] if rest else []), True
            else:
                in_usage, in_opt_desc, opt_short, opt_ind = False, False, False, None
                rej_ind, rej_toks, rej_lines = ind, flags, ([rest] if rest else [])
            continue
        if not in_opt_desc and s.lower().startswith("usage:"):
            _flush()
            in_usage, in_cmd_sec = True, False
            _record_usage_line(s)
            continue
        if in_usage:
            _record_usage_line(s)
            continue
        if not in_opt_desc and in_cmd_sec and (cmd_ind is None or ind <= cmd_ind):
            m_cmd = _HELP_CMD_HEADER_RE.match(ln)
            if m_cmd:
                cmds = [c.strip() for c in m_cmd.group(1).split(",") if c.strip()]
                after = ln[m_cmd.end():]
                if len(cmds) == 1 and cmds[0] in active_progs:
                    rem_after = after
                    for exp_sub in (expected_subcmd_path or ()):
                        m_exp = re.match(rf"^[ \t]{re.escape(exp_sub)}(?=$|[ \t])", rem_after)
                        if not m_exp:
                            rem_after = ""
                            break
                        rem_after = rem_after[m_exp.end():]
                    if rem_after and (
                        m_pref_sub := re.match(
                            r"^[ \t]([a-z][a-z0-9_-]*(?:,[ \t]*[a-z][a-z0-9_-]*)*)(?=$|[ \t])",
                            rem_after,
                        )
                    ):
                        cand_cmds = [c.strip() for c in m_pref_sub.group(1).split(",") if c.strip()]
                        if cand_cmds and cand_cmds[0] not in _SUB_CMD_STOPWORDS:
                            cmds = cand_cmds
                            after = rem_after[m_pref_sub.end():]
                tail_s = after.strip()
                if not tail_s or re.match(r"^(?:[ \t]{2,}|\t)", after) or _DEPRECATED_TAIL_RE.match(tail_s):
                    cmd_ok, cmd_sig, cmd_desc = True, "", tail_s
                else:
                    parts_c = re.split(r"  +|\t", tail_s, maxsplit=1)
                    cmd_sig = parts_c[0].strip()
                    cmd_desc = parts_c[1].strip() if len(parts_c) > 1 else ""
                    cmd_ok = bool(_CMD_ARG_SEQ_RE.fullmatch(cmd_sig))
                _flush()
                if cmd_ok:
                    cmd_ind = ind
                    if inline_subcmds and inline_subcmds.intersection(cmds) and cmd_sig and _COMPACT_FLAGS_RE.fullmatch(cmd_sig):
                        cur_extra_flags = cmd_sig.split()
                    cur_tokens, cur_lines = cmds, ([cmd_desc] if cmd_desc else [])
                else:
                    cmd_ind, rej_ind, rej_toks, rej_lines = None, ind, cmds, ([tail_s] if tail_s else [])
                continue
        if cur_tokens:
            cur_lines.append(s)
    _flush()
    if expected_subcmd_path and saw_command_usage and not saw_matched_expected_usage:
        return [], set(), set(), set(), []
    return usage_lines, declared_flags, declared_cmds, removed_tokens, blocks


def _detect_deprecated_flags_in_help(
    help_txt: str,
    monitored: tuple[str, ...],
    *,
    cli_prog: str = "",
    expected_subcmd_path: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    if not help_txt or not monitored:
        return []
    monitored_set = set(monitored)
    _, _, _, _, blocks = _scan_help_declarations(
        help_txt,
        cli_prog=cli_prog,
        expected_subcmd_path=expected_subcmd_path,
    )
    seen_keys: set[tuple[str, ...]] = set()
    found: list[dict[str, Any]] = []
    for tlist, desc_lines in blocks:
        matched = [t for t in tlist if t in monitored_set]
        if not matched:
            continue
        if not _desc_has_lifecycle_predicate(desc_lines, tlist, removed_only=False):
            continue
        joined = re.sub(r"\s+", " ", " ".join(desc_lines)).strip()
        was_rem_tag = bool(re.search(r"(?:\s*\.\s*\[REMOVED\])+$", joined))
        clean_detail = re.sub(r"(?:\s*\.\s*\[(?:DEPRECATED|REMOVED)\])+$", "", joined).strip() or (
            "[REMOVED]" if was_rem_tag else "[DEPRECATED]"
        )
        key = tuple(matched)
        if key not in seen_keys:
            seen_keys.add(key)
            found.append({"flags": matched, "detail": clean_detail[:240]})
    return found


def _help_has_token(
    help_txt: str,
    token: str,
    *,
    cli_prog: str = "",
    extra_value_flags: frozenset[str] | set[str] = frozenset(),
) -> bool:
    if not help_txt or not token:
        return False
    if token.startswith("-"):
        return bool(re.search(rf"(?<![A-Za-z0-9_./:=-]){re.escape(token)}(?![A-Za-z0-9_-])", help_txt))
    cleaned = re.sub(r"(?i)^\s*usage(?:\s+of)?\s*:?\s*\S+", "", help_txt)
    cleaned = re.sub(rf"{_FLAG_TOK_PAT}=(?:<[^>\r\n]*>|\S+)", " ", cleaned)
    cleaned = re.sub(r"\[-[^\]\r\n]*\]", " ", cleaned)
    cleaned = re.sub(r"-[A-Za-z0-9](?:<[^>\r\n]*>|\[[^\]\r\n]*\])", " ", cleaned)
    low_prog = cli_prog.strip().lower()
    val_set = set(_USAGE_VALUE_FLAGS) | set(_CLIENT_VALUE_FLAGS.get(low_prog, frozenset())) | {
        f for f in extra_value_flags if not _is_bool_cli_flag(f)
    }
    val_set -= set(_CLIENT_BOOL_FLAGS.get(low_prog, frozenset()))
    if val_set:
        short_vs = sorted({re.escape(f) for f in val_set if len(f) == 2 and f.startswith("-")})
        long_vs = sorted({re.escape(f) for f in val_set if f.startswith("--")})
        if short_vs:
            cleaned = re.sub(rf"(?<![A-Za-z0-9_-])(?:{'|'.join(short_vs)})[ \t]+(?:<[^>\r\n]*>|(?![-\[])\S+)", " ", cleaned)
        if long_vs:
            cleaned = re.sub(rf"(?i)(?<![A-Za-z0-9_-])(?:{'|'.join(long_vs)})[ \t]+(?:<[^>\r\n]*>|(?![-\[])\S+)", " ", cleaned)
    cleaned = re.sub(r"<[^>\r\n]*>", " ", cleaned)
    return bool(re.search(rf"(?<![A-Za-z0-9_./:=<-]){re.escape(token)}(?![A-Za-z0-9_./:>=-])", cleaned))


def _is_compact_help_stub(help_txt: str) -> bool:
    s = help_txt.strip()
    if not s or "\n" in s:
        return False
    toks = s.split()
    return bool(toks) and all((_HELP_FLAG_TOKEN_RE.fullmatch(t) is not None) or (t in _COMPACT_STUB_CMDS) for t in toks)


def _help_declares_required(
    help_txt: str,
    token: str,
    *,
    inline_subcmds: frozenset[str] = frozenset(),
    cli_prog: str = "",
    expected_subcmd_path: tuple[str, ...] | None = None,
) -> bool:
    if not help_txt or not token:
        return False
    if _is_compact_help_stub(help_txt):
        return token in help_txt.split()
    doc_vals, _ = _prescan_help_option_arity(help_txt)
    usage_lines, declared_flags, declared_cmds, removed_tokens, _ = _scan_help_declarations(
        help_txt,
        inline_subcmds=inline_subcmds,
        cli_prog=cli_prog,
        expected_subcmd_path=expected_subcmd_path,
    )
    if token in removed_tokens:
        return False
    return token in (declared_flags if token.startswith("-") else declared_cmds) or any(
        _help_has_token(u, token, cli_prog=cli_prog, extra_value_flags=doc_vals) for u in usage_lines
    )


def _help_matches_subcmd_usage(
    help_txt: str,
    *,
    cli_prog: str = "",
    expected_subcmd_path: tuple[str, ...] | None = None,
) -> bool:
    if not help_txt:
        return False
    if not expected_subcmd_path or _is_compact_help_stub(help_txt):
        return True
    u_lines, d_flags, d_cmds, r_toks, blks = _scan_help_declarations(
        help_txt,
        cli_prog=cli_prog,
        expected_subcmd_path=expected_subcmd_path,
    )
    if u_lines or d_flags or d_cmds or r_toks or blks:
        return True
    u_any, _, _, _, _ = _scan_help_declarations(help_txt, cli_prog="", expected_subcmd_path=None)
    return not bool(u_any)


def audit_client_adaptation_impl(
    repo: Path,
    fleet: dict[str, Any],
    profile: dict[str, Any],
    *,
    help_overrides: dict[str, Any] | None = None,
    run_help_fn: Callable[[str, tuple[str, ...]], str],
    detect_system_fn: Callable[[], str],
    os_name: str | None = None,
) -> dict[str, Any]:
    """核查五客户端更新后的命令行参数兼容性与新特性适配信号（原生兼容 Schema v2，分命令独立校验顶层与无头子命令）。"""
    baselines = (profile.get("client_capability_baselines") or {}).get("clients") or {}
    clients_v2 = profile.get("clients") if isinstance(profile.get("clients"), dict) else {}
    guide_path = repo / "docs" / "workflow-guide.md"
    guide_text = guide_path.read_text(encoding="utf-8-sig") if guide_path.is_file() else ""
    canon_to_base = {"agy": "antigravity", "codex": "codex", "claude": "claude", "dsh": "dsh", "opencode": "opencode"}

    per_client: dict[str, Any] = {}
    breaking_changes: list[dict[str, Any]] = []
    new_signals: list[dict[str, Any]] = []
    deprecated_signals: list[dict[str, Any]] = []
    sys_name = detect_system_fn()
    eff_os_name = os.name if os_name is None else os_name
    use_wsl_baseline = sys_name in ("wsl", "linux") or (eff_os_name != "nt" and sys_name != "windows")

    for canon, bname in canon_to_base.items():
        cinfo = (fleet.get("clients") or {}).get(canon) or (fleet.get("clients") or {}).get(bname) or {}
        base = baselines.get(bname) or {}
        c_v2 = clients_v2.get(canon) if isinstance(clients_v2.get(canon), dict) else {}
        sub_args = HEADLESS_SUBCOMMAND_HELP_ARGS.get(canon)
        split_help_mode = False
        top_help = ""
        sub_help = ""
        if help_overrides is not None:
            ov_val = help_overrides.get(canon, "")
            if isinstance(ov_val, dict):
                split_help_mode = sub_args is not None
                top_help = str(ov_val.get("top") or "").rstrip()
                sub_help = str(ov_val.get("sub") or "").rstrip()
            else:
                top_help = str(ov_val or "").rstrip()
                sub_help = top_help
        elif cinfo.get("installed") and cinfo.get("cli_path"):
            exe = str(cinfo["cli_path"])
            split_help_mode = sub_args is not None
            top_help = (run_help_fn(exe, ("--help",)) or "").rstrip()
            if sub_args is not None:
                sub_help = (run_help_fn(exe, sub_args) or "").rstrip()
            else:
                sub_help = top_help

        sub_cmd_path = _extract_subcmd_path_from_args(sub_args or (), cli_prog=canon)
        sub_usage_ok = (
            _help_matches_subcmd_usage(sub_help, cli_prog=canon, expected_subcmd_path=sub_cmd_path)
            if split_help_mode
            else True
        )
        seg_pairs = (
            [(s_txt, s_path) for s_txt, s_path in ((top_help, ()), (sub_help, sub_cmd_path)) if s_txt]
            if split_help_mode
            else ([(top_help, ())] if top_help else [])
        )
        cli_inspected = bool(top_help and sub_help and sub_usage_ok) if split_help_mode else bool(top_help)

        missing_required: list[str] = []
        client_deprecated: list[dict[str, Any]] = []
        inspected = canon in help_overrides if help_overrides is not None else bool(cinfo.get("installed"))
        if inspected:
            top_reqs = set(REQUIRED_TOP_CLI_FLAGS.get(canon, ()))
            sub_reqs = set(REQUIRED_SUB_CLI_FLAGS.get(canon, ()))
            if split_help_mode:
                for alt_group in REQUIRED_CLI_FLAGS.get(canon, ()):
                    need_sub = alt_group in sub_reqs
                    need_top = alt_group in top_reqs
                    ok_grp = True
                    if need_top and not any(
                        _help_declares_required(top_help, flag, cli_prog=canon, expected_subcmd_path=())
                        for flag in alt_group
                    ):
                        ok_grp = False
                    if need_sub and not any(
                        _help_declares_required(sub_help, flag, cli_prog=canon, expected_subcmd_path=sub_cmd_path)
                        for flag in alt_group
                    ):
                        ok_grp = False
                    if not ok_grp:
                        missing_required.append(" / ".join(alt_group))
            else:
                target_sub = (
                    frozenset({sub_args[0]})
                    if (sub_args and not sub_args[0].startswith("-"))
                    else frozenset()
                )
                for alt_group in REQUIRED_CLI_FLAGS.get(canon, ()):
                    allow_inline = target_sub if (alt_group in sub_reqs) else frozenset()
                    if not any(
                        _help_declares_required(
                            top_help,
                            flag,
                            inline_subcmds=allow_inline,
                            cli_prog=canon,
                            expected_subcmd_path=(),
                        )
                        for flag in alt_group
                    ):
                        missing_required.append(" / ".join(alt_group))
            if missing_required:
                breaking_changes.append({"client": bname, "missing_flags": missing_required})
            seen_dep_keys: set[tuple[str, ...]] = set()
            for seg, seg_path in seg_pairs:
                for dep_item in _detect_deprecated_flags_in_help(
                    seg,
                    MONITORED_CLI_FLAGS.get(canon, ()),
                    cli_prog=canon,
                    expected_subcmd_path=seg_path,
                ):
                    dkey = tuple(dep_item["flags"])
                    if dkey not in seen_dep_keys:
                        seen_dep_keys.add(dkey)
                        client_deprecated.append(dep_item)
            if client_deprecated:
                deprecated_signals.append({"client": bname, "deprecated_flags": client_deprecated})

        known = (
            set(base.get("adapted_hook_events") or []) | set(base.get("adapted_native_modes") or [])
            | set((base.get("deferred_or_excluded_capabilities") or {}).keys())
            | set(_KNOWN_ADAPTED_CAPABILITIES.get(canon, frozenset())) | {fl for grp in REQUIRED_CLI_FLAGS.get(canon, ()) for fl in grp}
        )
        watch_pool = list(dict.fromkeys([*(base.get("probe_watch_signals") or []), *BUILTIN_WATCH_SIGNALS.get(canon, ())]))
        detected_new: list[str] = []
        for seg, seg_path in seg_pairs:
            stub_toks = set(seg.split()) if _is_compact_help_stub(seg) else None
            seg_vals = frozenset() if stub_toks is not None else _prescan_help_option_arity(seg)[0]
            u_lines, d_flags, d_cmds, r_toks, _ = (
                ([], set(), set(), set(), [])
                if stub_toks is not None
                else _scan_help_declarations(seg, cli_prog=canon, expected_subcmd_path=seg_path)
            )
            for sig in watch_pool:
                if sig in known or sig in detected_new:
                    continue
                if (sig in stub_toks) if stub_toks is not None else (
                    sig not in r_toks and (
                        sig in (d_flags if sig.startswith("-") else d_cmds)
                        or any(_help_has_token(u, sig, cli_prog=canon, extra_value_flags=seg_vals) for u in u_lines)
                    )
                ):
                    detected_new.append(sig)
        if detected_new:
            new_signals.append({"client": bname, "signals": detected_new})

        documented_cmds = (base.get("documented_commands") or {}).get("cli") or []
        missing_in_guide = [cmd for cmd in documented_cmds if (not guide_text) or (cmd not in guide_text)]
        wsl_tested_ver = str(base.get("tested_wsl_cli_version") or "").strip()
        tested_baseline_ver = wsl_tested_ver if (use_wsl_baseline and wsl_tested_ver) else str(base.get("tested_cli_version") or "")

        per_client[bname] = {
            "cli_inspected": cli_inspected, "installed_version": cinfo.get("cli_version") or "",
            "tested_baseline_version": tested_baseline_ver, "hook_protocol": str(c_v2.get("hook_protocol") or ""),
            "missing_required_flags": missing_required, "deprecated_flags": client_deprecated,
            "new_capability_signals": detected_new, "missing_guide_highlights": missing_in_guide,
        }

    return {
        "ok": len(breaking_changes) == 0, "breaking_flag_changes": breaking_changes,
        "deprecated_flag_signals": deprecated_signals, "new_capability_signals": new_signals, "clients": per_client,
    }


def _build_side_cc_switch_audit(
    cc_info: dict[str, Any], *, system: str, installed_version: str, latest_version: str | None,
    version_status: str, tested_schema_version: int | None, codex_model: str = "",
) -> dict[str, Any]:
    side_warnings: list[dict[str, Any]] = [
        ({**w, "system": system} if "system" not in w else dict(w))
        if isinstance(w, dict)
        else {"system": system, "code": "ccswitch_warning", "detail": str(w)}
        for w in (cc_info.get("warnings") or [])
    ]
    schema_ver = cc_info.get("schema_version")
    if cc_info.get("db_present") and isinstance(schema_ver, int) and isinstance(tested_schema_version, int) and schema_ver != tested_schema_version:
        side_warnings.append({
            "system": system, "code": "ccswitch_schema_version_drift",
            "detail": f"{system} 侧 CC Switch 数据库 schema_version={schema_ver} 与已测试基线 {tested_schema_version} 不一致。",
        })
    cc_codex_model = str(cc_info.get("active_codex_card_model") or "").strip()
    if cc_codex_model and codex_model and cc_codex_model.casefold() != codex_model.casefold():
        side_warnings.append({
            "system": system, "client": "codex", "code": "ccswitch_codex_card_model_mismatch",
            "detail": f"{system} 侧 CC Switch 中 Codex 激活卡片模型为 {cc_codex_model}，与 config.toml 中的 {codex_model} 不一致。",
            "recommended": {"cc_switch_codex_card_model": codex_model},
        })
    claude_takeover = "claude" in (cc_info.get("proxy_takeover") or [])
    if cc_info.get("db_present") and cc_info.get("active_card") and not claude_takeover:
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
            side_warnings.append({
                "system": system, "client": "claude", "code": "ccswitch_claude_card_settings_drift",
                "detail": f"{system} 侧实效 ~/.claude/settings.json 与 CC Switch 激活卡片 {cc_info['active_card']} 在 {', '.join(drift_fields)} 上存在差异；重新应用卡片前建议同步卡片参数以免被旧快照覆盖。",
                "recommended": {"fields": drift_fields},
            })
    cards_by_app = cc_info.get("cards_by_app") if isinstance(cc_info.get("cards_by_app"), dict) else {}
    return {
        "system": system, "db_present": bool(cc_info.get("db_present")),
        "installed_version": installed_version, "latest_version": latest_version,
        "version_status": version_status, "schema_version": schema_ver, "tested_schema_version": tested_schema_version,
        "active_claude_card": cc_info.get("active_card", ""), "active_claude_model": cc_info.get("active_model", ""),
        "settings_model": cc_info.get("settings_model", ""), "active_codex_card": cc_info.get("active_codex_card", ""),
        "active_codex_card_model": cc_codex_model, "active_agy_card": cc_info.get("active_agy_card", ""),
        "active_agy_card_model": cc_info.get("active_agy_card_model", ""),
        "agy_takeover_active": bool(cc_info.get("agy_takeover_active")),
        "active_cards_by_app": cc_info.get("active_cards_by_app") or {},
        "card_counts_by_app": {app_k: len(items) for app_k, items in cards_by_app.items()},
        "mcp_servers": cc_info.get("mcp_servers") or [], "skill_count": int(cc_info.get("skill_count") or 0),
        "enabled_skills": cc_info.get("enabled_skills") or [], "prompt_counts_by_app": cc_info.get("prompt_counts_by_app") or {},
        "enabled_prompt_count": len(cc_info.get("enabled_prompts") or []),
        "proxy_takeover": cc_info.get("proxy_takeover") or [], "proxy_configs": cc_info.get("proxy_configs") or {},
        "warnings": side_warnings,
    }


def _compute_cross_side_version_lags(comparisons: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    """对比 Windows 与 WSL 同源载体已安装版本，汇总滞后项。"""
    lags: list[dict[str, str]] = []
    pair_specs: list[tuple[str, str, str, str, str]] = [
        *((f"{c}.cli", f"wsl:{c}.cli", f"{c}.cli", "windows", "wsl") for c in ("antigravity", "codex", "claude", "dsh", "opencode")),
        ("antigravity.desktop", "wsl:antigravity.desktop", "antigravity.desktop", "windows", "wsl"),
        ("antigravity.ide", "wsl:antigravity.ide_server", "antigravity.ide", "windows", "wsl"),
        ("dsh.desktop", "wsl:dsh.desktop", "dsh.desktop", "windows", "wsl"),
        ("opencode.desktop", "wsl:opencode.desktop", "opencode.desktop", "windows", "wsl"),
        ("cc_switch", "wsl:cc_switch", "cc_switch", "windows", "wsl"),
    ]
    for c in ("antigravity", "codex", "claude"):
        for win_h, wsl_h in (("vscode", "vscode_server"), ("antigravity_ide", "antigravity_ide_server")):
            wk = f"{win_h}:{c}.extension"
            lk = f"wsl:{wsl_h}:{c}.extension"
            if wk in comparisons and lk in comparisons:
                pair_specs.append((wk, lk, f"{c}.extension:{win_h}", "windows", "wsl"))
    for left_k, right_k, label, left_name, right_name in pair_specs:
        left_entry = comparisons.get(left_k) or {}
        right_entry = comparisons.get(right_k) or {}
        lv = str(left_entry.get("installed") or "").strip()
        rv = str(right_entry.get("installed") or "").strip()
        if not lv or not rv:
            continue
        res = compare_versions(lv, rv)
        if res == "update_available":
            if left_entry.get("status") not in ("current", "newer_than_release"):
                lags.append({"carrier": label, left_name: lv, right_name: rv, "lagging_side": left_name})
        elif res == "newer_than_release":
            if right_entry.get("status") not in ("current", "newer_than_release"):
                lags.append({"carrier": label, left_name: lv, right_name: rv, "lagging_side": right_name})
    return lags

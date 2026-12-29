# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""会话原话增量记录、四节结构化保活课题基准、污染与否决回执置顶告警及压缩后静默上下文恢复。"""

from __future__ import annotations

import codecs
import contextlib
import datetime
import hashlib
import json
import os
import re
import stat
import sys
import threading
import weakref
from pathlib import Path
from typing import Any, Iterator

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.l1_continuity import transcript
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    from _lib import core, transcript  # type: ignore[no-redef]

DEFAULT_TOTAL_BUDGET = 8000
DEFAULT_ITEM_BUDGET = 1400
DEFAULT_ANCHOR_BUDGET = 2048
CONTEXT_TOKEN_ADVISORY_THRESHOLD = 360_000
TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD = 400
SESSION_HEALTH_MARKER = "<!-- user-guard:session-health -->"
RECEIPT_ALERT_MARKER = "<!-- user-guard:receipt-alert -->"
COORDINATOR_DUTY_REMINDER = (
    "压缩后主会话须保持统筹调度与原文件行号复核职责，禁止亲自循环编辑大文件或跑重型回归，优先拆为 <= 40% 净窗口短分片委派子代理。"
)
REDACTED_SECRET_TOKEN = "<REDACTED_SECRET>"
_CURSOR_PERSIST_STRIDE = 16384
_PHASE_STATE_BYTES = 64 * 1024
_CONSTRAINT_HINT_RE = re.compile(r"(?:不要|严禁|禁止|必须|务必|别|注意|一并|所有|全部|不是|不能|不得|？|\?)")
_PEM_KEY_BLOCK_RE = re.compile(
    r"-----BEGIN[ \t]+(?P<label>(?:[A-Z0-9][A-Z0-9-]*[ \t]+)*PRIVATE[ \t]+KEY(?:[ \t]+BLOCK)?)-----"
    r".*?(?:(?P<end>-----END[ \t]+(?P=label)-----)|\Z)",
    re.I | re.S,
)
_BEARER_TOKEN_RE = re.compile(r"(\bBearer[ \t]+)[A-Za-z0-9._~+/=-]{16,}", re.I | re.ASCII)
_STD_SECRET_TOKEN_RE = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9_.-])sk-[A-Za-z0-9_-]{16,}"
    r"|(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9_]{20,}"
    r"|(?<![A-Za-z0-9_])github_pat_[A-Za-z0-9_]{20,}"
    r"|(?<![A-Za-z0-9_])AIza[A-Za-z0-9_-]{20,}"
    r"|(?<![A-Za-z0-9_])AKIA[A-Z0-9]{16,32}(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])ya29\.[A-Za-z0-9_-][A-Za-z0-9_.-]{14,}[A-Za-z0-9_-]"
    r")"
)
_URL_USERINFO_PASS_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9+.-]{1,15}://[^/\s:@\"'`<>]+:)"
    r"(?!<REDACTED_SECRET>@)([^\s\"'`<>/#?]+)"
    r"(@[A-Za-z0-9.\[\]-]+)"
)
_PASSWD_KV_RE = re.compile(
    r"((?:[\"']?(?:密码|口令)|(?<![A-Za-z0-9_])[\"']?(?:password|passwd))(?![A-Za-z0-9_])[\"']?"
    r"[ \t]*(?:[：:]|=(?!=))[ \t]*)"
    r"(?!<REDACTED_SECRET>|[\"']<REDACTED_SECRET>[\"'])"
    r"(\"[^\"\r\n]*\"|'[^'\r\n]*'|[A-Za-z_][A-Za-z0-9_.]*\([^()\r\n]*\)|[^\s\"',;})\]>，。；！？、]+|[\"'])",
    re.I,
)
_PASSWORD_COLON_RE = re.compile(r"(?:password|passwd)[ \t]*:[ \t]*", re.I)
_PASSWORD_QUOTED_RE = re.compile(r"""(?:"[^"\r\n]*"?|'[^'\r\n]*'?|`[^`\r\n]*`?)""")
_PASSWORD_VALUE_END_RE = re.compile(r"[\s,;})\]>，。；！？、]|\Z")
_PYTHON_TYPE = r"(?:str|bytes|int|float|bool|(?:typing\.)?Any|None|Path)"
_PYTHON_UNION = rf"{_PYTHON_TYPE}(?: \| {_PYTHON_TYPE})*"
_PYTHON_GENERIC_RE = re.compile(
    r"(?:(?:typing|collections\.abc)\.)?"
    r"(?:Optional|Union|Literal|Annotated|Final|ClassVar|Sequence|Mapping|Iterable|Callable|list|dict|set|tuple|frozenset)"
)
_PYTHON_ARGUMENT = rf"(?:{_PYTHON_UNION}|\.\.\.)"
_PYTHON_ARGUMENTS_RE = re.compile(rf"{_PYTHON_ARGUMENT}(?: , {_PYTHON_ARGUMENT})*")
_PYTHON_LITERAL = r"""(?:True|False|None|-?[0-9]+|"[^"\r\n]*"|'[^'\r\n]*')"""
_PYTHON_LITERALS_RE = re.compile(rf"{_PYTHON_LITERAL}(?: , {_PYTHON_LITERAL})*")
_PYTHON_COLON_VALUE_RE = re.compile(rf"""{_PYTHON_UNION}(?: = (?:None|\.\.\.|""|''))?""")
_COLON_PART_RE = re.compile(
    r"""[ \t]*("[^"\r\n]*"|'[^'\r\n]*'|[\[\],|=]|[^\s"'\[\],|=;})>，。；！？、`]+)"""
)
_PYTHON_TYPE_END_RE = re.compile(r"[ \t]*(?:[,)\r\n]|\Z)|[ \t]+#")
_INLINE_TYPE_END_RE = re.compile(r"`(?=\s|[,.;:!?，。；：！？、)\]}]|\Z)")
_PROSE_TYPE_EXAMPLE_RE = re.compile(
    rf"(?<=类型(?:注解|标注)[ \t])(?:password|passwd)[ \t]*:[ \t]*{_PYTHON_TYPE}(?=[ \t]+[\u4e00-\u9fff])"
)
_RECEIPT_STEM_RE = re.compile(r"^\d{8}_\d{6}_([A-Za-z0-9_-]+)_([A-Za-z0-9_-]+)$")
_HELD_PHASE_LOCKS = threading.local()
_PHASE_THREAD_LOCKS_GUARD = threading.Lock()
_PHASE_THREAD_LOCKS: weakref.WeakValueDictionary[str, threading.RLock] = weakref.WeakValueDictionary()

_SECRET_PARAM = r"(?:password|passwd|api[_-]?key|(?:client[_-])?secret|(?:access[_-])?token)"
_URL_QUERY_SECRET_RE = re.compile(rf"([?&]{_SECRET_PARAM}=)[^\s&#\"'`<>]+", re.I)
_CLI_PASSWD_ARG_RE = re.compile(
    rf"((?:(?<![A-Za-z0-9_-])sshpass[ \t]+-p|(?<![A-Za-z0-9_-])--{_SECRET_PARAM})(?:[ \t]+|=))"
    r"(?!<REDACTED_SECRET>|[\"']<REDACTED_SECRET>[\"'])"
    r"(\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s\"',;})\]>]+)",
    re.I,
)
_EXPECT_SEND_PASS_RE = re.compile(
    r"(\bsend(?:[ \t]+--)?[ \t]+)"
    r"(\"[^\"\r\n]*\\r\"|'[^'\r\n]*\\r')",
    re.I,
)
_LEGACY_VETO_SUMMARY_RE = re.compile(r"(?:暂不建议封版|不建议封版|审查否决|阻断放行|未通过审查)")
_LEGACY_NEEDS_EVIDENCE_RE = re.compile(r"待补证据")

_SEC1_HEADING_RE = re.compile(r"^(?:一[、.\s]|1[、.\s)]|modeling_premises\b)", re.I)
_SEC2_HEADING_RE = re.compile(r"^(?:二[、.\s]|2[、.\s)]|active_batch\b)", re.I)
_SEC3_HEADING_RE = re.compile(r"^(?:三[、.\s]|3[、.\s)]|pending_parameters\b)", re.I)
_SEC4_HEADING_RE = re.compile(r"^(?:四[、.\s]|4[、.\s)]|rejected_branches\b)", re.I)

_REJECT_VERDICT_TOKENS = frozenset({
    "REJECT",
    "REVIEW_REJECTED",
    "VETOED",
    "REJECTED",
    "REJECTED_SCOPE_VIOLATION",
    "REJECTED_VERIFY_FAILED",
})


def _password_token_end(match: re.Match[str], parsed_end: int, inline: bool) -> int:
    """跨过已解析的类型前缀和引号内的空白，只保留词元末尾未配对的句读。"""
    text, pos = match.string, match.start(2)
    end = pos
    closing = {"(": ")", "[": "]", "{": "}"}
    brackets: list[str] = []
    while pos < len(text):
        char = text[pos]
        if char in "\r\n" or (pos >= parsed_end and char.isspace() and not inline):
            break
        if char == "`" and inline:
            inline = False
        elif quoted := _PASSWORD_QUOTED_RE.match(text, pos):
            # 缺少闭合引号时，匹配一直延伸到本行末尾。
            pos = end = quoted.end()
            continue
        elif char in closing:
            brackets.append(closing[char])
        elif char in ")]}":
            if not brackets or brackets[-1] != char:
                pos += 1
                continue
            brackets.pop()
        elif char in ",;，。；！？、" or char.isspace():
            pos += 1
            continue
        pos += 1
        end = pos
    return end


def _password_colon_value(match: re.Match[str], inline: bool) -> tuple[int, bool]:
    """确定完整值的末尾，逐层核对泛型参数后再核对联合类型和默认值。"""
    text, end = match.string, match.start(2)
    parts: list[str] = []
    stack: list[tuple[str, list[str]]] = []
    valid = True
    while token := _COLON_PART_RE.match(text, end):
        word = token[1]
        if not stack:
            if word in (",", "]"):
                break
            if token.start(1) > end and word not in ("|", "=", "[") and parts[-1] not in ("|", "="):
                break
        end = token.end()
        if word == "[":
            name = parts.pop() if parts else ""
            # Callable 的首个参数可以是方括号包围的参数类型列表。
            if not _PYTHON_GENERIC_RE.fullmatch(name) and not (not name and stack and stack[-1][0] == "Callable"):
                valid = False
            stack.append((name.rsplit(".", 1)[-1], parts))
            parts = []
        elif word == "]":
            args = " ".join(parts)
            name, parts = stack.pop()
            rule = _PYTHON_LITERALS_RE if name == "Literal" else _PYTHON_ARGUMENTS_RE
            if (name or args) and not rule.fullmatch(args):
                valid = False
            # 已核对的泛型在外层只占一个类型位置。
            parts.append("Any")
        else:
            parts.append(word)
    start = match.start()
    if valid and not stack and _PYTHON_COLON_VALUE_RE.fullmatch(" ".join(parts)):
        if inline:
            if _INLINE_TYPE_END_RE.match(text, end):
                return end, True
        elif _PYTHON_TYPE_END_RE.match(text, end) or _PROSE_TYPE_EXAMPLE_RE.match(text, start):
            return end, True
    # 运算符后的未闭合引号和反引号不会被类型解析器接收。
    if stack or (parts and parts[-1] in ("|", "=")):
        while end < len(text) and text[end] in " \t":
            end += 1
    return _password_token_end(match, max(end, match.end()), inline), False


def mask_sensitive_user_text(text: str) -> str:
    """按单条记录或单个字段脱敏，未闭合私钥只掩蔽到本字符串末尾。"""
    if not isinstance(text, str) or not text:
        return ""
    out = _PEM_KEY_BLOCK_RE.sub(
        lambda m: REDACTED_SECRET_TOKEN + ("" if m["end"] else "[UNCLOSED_PRIVATE_KEY]"), text
    )
    out = _BEARER_TOKEN_RE.sub(rf"\1{REDACTED_SECRET_TOKEN}", out)
    out = _CLI_PASSWD_ARG_RE.sub(rf"\1{REDACTED_SECRET_TOKEN}", out)
    out = _URL_USERINFO_PASS_RE.sub(rf"\1{REDACTED_SECRET_TOKEN}\3", out)
    out = _URL_QUERY_SECRET_RE.sub(rf"\1{REDACTED_SECRET_TOKEN}", out)
    out = _STD_SECRET_TOKEN_RE.sub(REDACTED_SECRET_TOKEN, out)
    out = _EXPECT_SEND_PASS_RE.sub(rf'\1"{REDACTED_SECRET_TOKEN}\\r"', out)

    def _replace_kv(match: re.Match[str]) -> str:
        prefix, raw_val = match.group(1), match.group(2)
        tail = ""
        while raw_val and (
            raw_val[-1] in ",;"
            or (raw_val[-1] == "}" and "{" not in raw_val)
            or (raw_val[-1] == "]" and "[" not in raw_val)
            or (raw_val[-1] == ")" and "(" not in raw_val)
        ):
            tail = raw_val[-1] + tail
            raw_val = raw_val[:-1]
        if not raw_val:
            return match.group(0)
        if len(raw_val) >= 2 and raw_val[0] in ('"', "'") and raw_val[-1] == raw_val[0]:
            qch = raw_val[0]
            inner = raw_val[1:-1]
            if not inner or inner == REDACTED_SECRET_TOKEN:
                return match.group(0)
            return f"{prefix}{qch}{REDACTED_SECRET_TOKEN}{qch}{tail}"
        if "(" in raw_val and raw_val.endswith(")"):
            return match.group(0)
        return f"{prefix}{REDACTED_SECRET_TOKEN}{tail}"

    chunks: list[str] = []
    pos = 0
    while match := _PASSWD_KV_RE.search(out, pos):
        chunks.append(out[pos:match.start()])
        inline = match.start() > 0 and out[match.start() - 1] == "`"
        if _PASSWORD_COLON_RE.fullmatch(match[1]) and match[2][0] not in "\"'":
            pos, annotation = _password_colon_value(match, inline)
            chunks.append(out[match.start():pos] if annotation else match[1] + REDACTED_SECRET_TOKEN)
        else:
            pos = match.end()
            if match[2] in ('"', "'") or "`" in match[2] or not _PASSWORD_VALUE_END_RE.match(out, pos):
                pos = _password_token_end(match, pos, inline)
            chunks.append(_replace_kv(match) if pos == match.end() else match[1] + REDACTED_SECRET_TOKEN)
    return "".join(chunks) + out[pos:]


def _clip(text: str, limit: int, ratio: float = 0.55) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    marker = " …[中段已折叠]… "
    if limit <= len(marker) + 2:
        return text[: max(0, limit - 1)] + "…"
    room = limit - len(marker)
    head = max(1, min(room - 1, int(room * ratio)))
    return text[:head] + marker + text[-(room - head) :]


def _tail_clip(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _session_file(path: Path) -> Path:
    """严格隔离会话文件名，在 Windows 同名异大小写冲突时自动派生独立哈希文件名。"""
    if os.name != "nt" or not core.is_safe_local_path(path.parent):
        return path
    separate = path.with_name("~" + hashlib.sha256(path.name.encode()).hexdigest() + path.suffix)
    if core.win_fs_path(separate).exists():
        return separate
    fs = core.win_fs_path(path)
    if fs.exists() and core.is_safe_local_path(path) and fs.resolve().name != path.name:
        return separate
    return path


def _user_words_file(state_dir: Path, session_id: str) -> Path:
    return _session_file(state_dir / "user-words" / f"{session_id}.jsonl")


def _read_last_recorded_user_word(path: Path, turn_key: str = "") -> str | None:
    """在文件锁内读取原话文件末尾最后一条记录；单行超 16KB 或结构异常时返回 None 触发全量回退。"""
    try:
        fs_path = core.win_fs_path(core.strip_win_extended_drive(path).expanduser().absolute())
        st = fs_path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            return None
        if st.st_size == 0:
            return ""
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with transcript._open_binary(fs_path, flags) as fp:
            if not os.path.samestat(os.fstat(fp.fileno()), st):
                return None
            tail_len = min(st.st_size, 16384)
            fp.seek(st.st_size - tail_len)
            chunk = fp.read(tail_len)
            if turn_key and tail_len < st.st_size and turn_key.encode() not in chunk:
                fp.seek(0)
                key_bytes = turn_key.encode()
                last = ""
                for _, _, raw, _ in core.iter_jsonl_lf_lines(fp):
                    if key_bytes in raw:
                        item = json.loads(raw)
                        if isinstance(item, dict) and item.get("turn_key") == turn_key:
                            last = item.get("content")
                return last
        lines = [ln for ln in chunk.split(b"\n") if ln.strip()]
        if not lines:
            return ""
        if tail_len < st.st_size and len(lines) == 1 and not chunk.startswith(b"\n"):
            return None
        if turn_key:
            for raw in reversed(lines):
                if turn_key.encode() not in raw:
                    continue
                item = json.loads(raw)
                if isinstance(item, dict) and item.get("turn_key") == turn_key:
                    return item.get("content")
            return None if tail_len < st.st_size else ""
        row = json.loads(lines[-1].decode("utf-8", errors="replace"))
        if isinstance(row, dict) and isinstance(row.get("content"), str):
            return row["content"]
    except (OSError, ValueError, RecursionError):
        return None
    return None


def append_user_prompt(state_dir: Path, session_id: str, text: str, *, turn_key: str = "") -> bool:
    """首次独占创建，已有日志只追加；不同轮次同文凭 turn_key 保留。"""
    cleaned = mask_sensitive_user_text(transcript.clean_user_text(text))
    if not cleaned or not transcript.valid_session_id(session_id):
        return False
    lock_file = state_dir / "user-words" / f".{session_id}.lock"
    with core.advisory_file_lock(lock_file, timeout_sec=1.5, dir_mode=0o700):
        target = core.strip_win_extended_drive(_user_words_file(state_dir, session_id)).expanduser().absolute()
        fs_target = core.win_fs_path(target)
        entry: dict[str, str] = {
            "content": cleaned,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        }
        if turn_key:
            entry["turn_key"] = turn_key
        line = core.sanitize_surrogates(json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8")
        if len(line) > core.CODEX_META_MAX_LINE_BYTES:
            raise ValueError("本轮原话超出可读记录上限")
        if not core.is_safe_local_path(target):
            raise ValueError("原话文件路径不安全")
        try:
            st = fs_target.lstat()
        except FileNotFoundError:
            core.write_new_bytes(target, line, dir_mode=0o700)
            return True
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError("原话文件须为独立普通文件")
        last = _read_last_recorded_user_word(target, turn_key)
        if last is None:
            records = load_recorded_user_words(state_dir, session_id)
            last = next(
                (item["content"] for item in reversed(records) if not turn_key or item.get("turn_key") == turn_key),
                "",
            )
        if last == cleaned:
            return False
        flags = os.O_RDWR | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with transcript._open_binary(fs_target, flags, "r+b") as fp:
            opened = os.fstat(fp.fileno())
            if not os.path.samestat(st, opened) or opened.st_nlink != 1 or opened.st_size != st.st_size:
                raise ValueError("追加前原话文件已变化")
            if st.st_size:
                fp.seek(-1, os.SEEK_END)
                if fp.read(1) != b"\n":
                    line = b"\n" + line
            if fp.write(line) != len(line):
                raise OSError("原话追加不完整")
            fp.flush()
    return True


def load_recorded_user_words(state_dir: Path, session_id: str) -> list[dict[str, str]]:
    if not transcript.valid_session_id(session_id):
        return []
    path = core.strip_win_extended_drive(_user_words_file(state_dir, session_id)).expanduser().absolute()
    fs_path = core.win_fs_path(path)
    if not (core.is_safe_local_path(path) and fs_path.is_file()):
        return []
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    try:
        with fs_path.open("rb") as fp:
            for _s, _e, raw, _c in core.iter_jsonl_lf_lines(fp):
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if isinstance(row, dict) and isinstance(row.get("content"), str) and row["content"].strip():
                    item: dict[str, str] = {
                        "content": row["content"],
                        "timestamp": str(row.get("timestamp") or ""),
                    }
                    if isinstance(row.get("turn_key"), str) and re.fullmatch("[0-9a-f]{64}", row["turn_key"]):
                        item["turn_key"] = row["turn_key"]
                        identity = (item["turn_key"], item["content"])
                        if identity in seen:
                            continue
                        seen.add(identity)
                    records.append(item)
    except OSError:
        return []
    return records


def _prevent_frontmatter_setext_h2(text: str) -> str:
    """在拼接标题前缀后为首段 YAML frontmatter 闭合 --- 上方补空行，防止紧贴元数据行被误解析为 Setext 二级标题。"""
    lines = text.split("\n")
    if len(lines) < 3 or lines[0].strip() != "---":
        return text
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            if lines[idx - 1].strip():
                lines.insert(idx, "")
            return "\n".join(lines)
        if lines[idx].lstrip().startswith("# ") and ":" not in lines[idx]:
            break
    return text


def _classify_anchor_section_role(heading: str, index: int, total: int) -> int:
    """识别四节结构化锚点的章节槽位（1..4）；第 2、3、4 节享有高于第 1 节的余量保活优先级。"""
    h = heading.strip()
    if _SEC2_HEADING_RE.match(h):
        return 2
    if _SEC3_HEADING_RE.match(h):
        return 3
    if _SEC4_HEADING_RE.match(h):
        return 4
    if _SEC1_HEADING_RE.match(h):
        return 1
    if total == 4 and 0 <= index < 4:
        return index + 1
    return 1 if index == 0 else min(4, index + 1)


def _anchor_prefix(text: str, chars: int, nbytes: int | None) -> str:
    """只取完整 UTF-8 字符，末端不完整的编码留在解码器未消费区。"""
    prefix = text[:max(0, chars)]
    if nbytes is None:
        return prefix
    return codecs.utf_8_decode(prefix.encode("utf-8")[:max(0, nbytes)], "strict", False)[0]


def _truncate_section_tail_with_lines(
    title: str,
    raw_body: str,
    heading_line: int,
    quota: int,
    byte_quota: int | None,
    source_rel: str,
) -> str:
    """按原文件行号标注省略范围，标题始终作为整体分配。"""
    lines = raw_body.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    end = heading_line + len(lines)
    first = next((i for i, line in enumerate(lines) if line.strip()), len(lines))
    if first == len(lines):
        return title
    start = heading_line + first + 1
    lines = lines[first:]
    body = "\n".join(lines)
    head = title + "\n"

    def fits(text: str) -> bool:
        return len(text) <= quota and (byte_quota is None or len(text.encode()) <= byte_quota)

    def with_note(note: str) -> str:
        room = None if byte_quota is None else byte_quota - len((head + note).encode())
        snippet = _anchor_prefix(body, quota - len(head + note), room).rstrip()
        return head + snippet + note if snippet else head + note.lstrip()

    def pointer(line: int) -> str:
        return f"\n…[本节尾部已截断，完整内容见 {source_rel}#L{line}-L{end}（本节 #L{heading_line}-L{end}）]"

    if fits(head + body):
        return head + body
    if not fits(head + pointer(end) + " " * 5):
        short = f" …[{source_rel}#L{heading_line}-L{end}]"
        if fits(head + short):
            return with_note(short)
        return title

    used = len(head)
    used_bytes = len(head.encode())
    kept = 0
    for i, line in enumerate(lines):
        note = pointer(min(end, start + i + 1))
        used += len(line) + int(i > 0)
        used_bytes += len(line.encode()) + int(i > 0)
        if used + len(note) > quota or (byte_quota is not None and used_bytes + len(note.encode()) > byte_quota):
            break
        kept += 1
    if kept:
        return head + "\n".join(lines[:kept]) + pointer(start + kept)
    return with_note(pointer(start))


def format_project_anchors(
    anchor_text: str,
    max_chars: int = DEFAULT_ANCHOR_BUDGET,
    *,
    source_rel: str = ".cae/project_anchors.md",
    max_bytes: int | None = None,
) -> str:
    """保留字符配额，可另设 UTF-8 字节上限。先保各节标题，再依次分配第 2、3、4、1 节正文。"""
    if not isinstance(anchor_text, str) or max_chars <= 0 or (max_bytes is not None and max_bytes <= 0):
        return ""
    raw = anchor_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    norm = raw.strip()
    if len(norm) <= max_chars and (max_bytes is None or len(norm.encode()) <= max_bytes):
        return norm
    offset = raw.count("\n", 0, len(raw) - len(raw.lstrip()))
    sections = core.parse_project_anchors(norm).get("h2_sections") or []
    all_lines = norm.split("\n")
    if not sections:
        note = f"\n…[尾部已截断，详见 {source_rel}#L{offset + 1}-L{offset + len(all_lines)}]"
        if max_chars <= len(note) + 8 or (max_bytes is not None and max_bytes <= len(note.encode()) + 8):
            note = "…"
        if max_bytes is not None and max_bytes < len(note.encode()):
            note = ""
        room = None if max_bytes is None else max_bytes - len(note.encode())
        return _anchor_prefix(norm, max_chars - len(note), room).rstrip() + note

    titles = [f"## {sec['heading']}" for sec in sections]
    n_sec = len(titles)
    sep = "\n\n"
    pool = max_chars - sum(map(len, titles)) - 2 * (n_sec - 1)
    byte_pool = None if max_bytes is None else max_bytes - sum(len(t.encode()) for t in titles) - 2 * (n_sec - 1)
    if pool < 0 or (byte_pool is not None and byte_pool < 0):
        # 紧凑排版仍放不下全部标题时，只返回能完整容纳的标题。
        left, available = max_chars, max_bytes
        kept: list[str] = []
        for title in titles:
            cost = ("\n" if kept else "") + title
            if len(cost) <= left and (available is None or len(cost.encode()) <= available):
                kept.append(title)
                left -= len(cost)
                if available is not None:
                    available -= len(cost.encode())
        return "\n".join(kept)

    preamble = "\n".join(all_lines[:int(sections[0]["heading_line"]) - 1]).strip()
    if preamble:
        cap = max(64, max_chars // 7)
        byte_cap = None if max_bytes is None else max(64, max_bytes // 7)
        if len(preamble) > cap or (byte_cap is not None and len(preamble.encode()) > byte_cap):
            preamble = _anchor_prefix(preamble, cap - 1, None if byte_cap is None else byte_cap - 3).rstrip() + "…"
        before = preamble + sep
        if pool - len(before) < max(0, n_sec * 48 - sum(map(len, titles))) or (
            byte_pool is not None and byte_pool - len(before.encode()) < n_sec * 48
        ):
            preamble = ""
        else:
            pool -= len(before)
            if byte_pool is not None:
                byte_pool -= len(before.encode())

    roles = [_classify_anchor_section_role(str(sec["heading"]), i, n_sec) for i, sec in enumerate(sections)]
    order = sorted(range(n_sec), key=lambda i: (roles[i] not in (2, 3, 4), roles[i], i))
    rendered = titles.copy()
    for i in order:
        title = titles[i]
        sec = sections[i]
        part = _truncate_section_tail_with_lines(
            title, str(sec.get("raw_body") or ""), offset + int(sec["heading_line"]),
            len(title) + pool, None if byte_pool is None else len(title.encode()) + byte_pool, source_rel,
        )
        rendered[i] = part
        pool -= len(part) - len(title)
        if byte_pool is not None:
            byte_pool -= len(part.encode()) - len(title.encode())
    return sep.join(([preamble] if preamble else []) + rendered)


_ANCHOR_PREFIX = "### 课题基准声明\n\n"


def load_project_anchors(
    cwd: Path, max_chars: int = DEFAULT_ANCHOR_BUDGET, *, max_bytes: int = DEFAULT_ANCHOR_BUDGET,
) -> str:
    """按注入总字节配额读取基准，包装标题与 YAML 闭合行前的空行均计入。"""
    room = max_bytes - len(_ANCHOR_PREFIX.encode())
    if max_chars <= 0 or room <= 0:
        return ""
    base_cwd = core.strip_win_extended_drive(cwd).expanduser().absolute()
    for rel in (".cae/project_anchors.md", "project_anchors.md"):
        cand = base_cwd / rel
        if core.is_safe_local_path(cand) and core.win_fs_path(cand).is_file():
            try:
                raw_text = core.read_bounded_bytes(
                    cand, 262144, allow_zero_nlink=core._is_cloud_sync_path(cand),
                ).decode("utf-8-sig", errors="replace")
                if raw_text.strip():
                    formatted = format_project_anchors(raw_text, max_chars, max_bytes=room, source_rel=rel)
                    safe = _prevent_frontmatter_setext_h2(formatted)
                    if len(safe.encode()) > room or len(safe) > max_chars:
                        formatted = format_project_anchors(raw_text, max_chars - 1, max_bytes=room - 1, source_rel=rel)
                        safe = _prevent_frontmatter_setext_h2(formatted)
                    return _ANCHOR_PREFIX + safe if safe else ""
            except (OSError, ValueError):
                continue
    return ""


def _is_pid_alive(pid: Any) -> bool:
    """跨平台只读检测进程 PID 是否仍在运行（不向目标进程发送控制信号）。"""
    if type(pid) is not int or pid <= 0 or pid > 0x7FFFFFFF:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        open_proc = kernel32.OpenProcess
        open_proc.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        open_proc.restype = wintypes.HANDLE
        wait = kernel32.WaitForSingleObject
        wait.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        wait.restype = wintypes.DWORD
        close_h = kernel32.CloseHandle
        close_h.argtypes = (wintypes.HANDLE,)
        close_h.restype = wintypes.BOOL

        handle = open_proc(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            return wait(handle, 0) == 258  # WAIT_TIMEOUT，进程尚未终止
        finally:
            close_h(handle)

    proc_status = Path(f"/proc/{pid}/status")
    with contextlib.suppress(OSError):
        for ln in proc_status.read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.startswith("State:"):
                return "\tZ" not in ln and " Z " not in ln
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _classify_receipt_status(data: dict[str, Any], raw_summary: str) -> str:
    """分列调用失败、技术裁定、自检和回滚，不从退出码推定采用结果。"""
    verdict = str(data.get("verdict") or "").strip().lower()
    rev_tok = str(data.get("review_decision_token") or "").strip().upper()
    error = data.get("error_code")
    code = data.get("exit_code")
    process_code = data.get("process_exit_code")
    vcode = data.get("verify_exit_code")
    states = []
    if verdict == "rejected_scope_violation" or data.get("scope_violation"):
        states.append("越界已拒绝")
    if (
        data.get("timed_out") is True
        or verdict in ("rejected_timeout_dirty", "rejected_timeout")
        or error == "timeout"
        or ("timed_out" not in data and code == 124)
    ):
        states.append("超时")
    if type(code) is not int:
        states.append("退出码未知")
    elif code:
        states.append(f"退出码 {code}")
    elif process_code is not None and (type(process_code) is not int or process_code != 0):
        states.append("进程异常")
    elif error or verdict in ("failed_process", "stopped_quota_or_auth"):
        states.append("调用失败")
    if data.get("cleanup_status") in ("failed", "missing_conversation_id", "missing_session_id", "pending"):
        states.append("清理未确认")
    if type(vcode) is int and vcode != 0:
        states.append(f"自检失败 rc={vcode}")
    elif verdict == "rejected_verify_failed":
        states.append("自检失败")
    elif (data.get("verify_cmd") or vcode is not None) and type(vcode) is not int:
        states.append("自检结果未知")
    rollback = data.get("rollback_status")
    if rollback == "rolled_back":
        states.append("已回滚")
    elif rollback == "not_attempted_shared":
        states.append("共享目录未回滚")
    elif rollback == "partial_failed":
        states.append("回滚未完成")
    elif rollback not in ("not_required", None):
        states.append("回滚未确认")

    text = str(data.get("final_text") or raw_summary)
    parsed_tok = core.parse_terminal_verdict(text)
    explicit = data.get("review_decision_explicit")
    if explicit is None:
        if parsed_tok is not None and not rev_tok:
            rev_tok = parsed_tok
        explicit = parsed_tok == "APPROVE" if rev_tok == "APPROVE" else (parsed_tok is not None)
    use_legacy_summary = (
        "review_decision_explicit" not in data
        and parsed_tok is None
        and not verdict
        and rev_tok not in ("APPROVE", "REJECT", "NEEDS_EVIDENCE")
    )
    if (
        verdict in ("review_rejected", "vetoed", "rejected", "reject")
        or rev_tok == "REJECT"
        or (use_legacy_summary and _LEGACY_VETO_SUMMARY_RE.search(raw_summary))
    ):
        states.append("审查否决")
    elif (
        verdict == "needs_evidence"
        or rev_tok == "NEEDS_EVIDENCE"
        or (use_legacy_summary and _LEGACY_NEEDS_EVIDENCE_RE.search(raw_summary))
    ):
        states.append("待补证据")
    if states:
        base_status = "，".join(states)
    elif rev_tok == "APPROVE" and explicit is True and verdict in ("", "review_approved"):
        base_status = "审查通过"
    elif verdict in ("verified_pending_review", "accepted_verified") and vcode == 0:
        base_status = "自检通过，待审查"
    elif verdict in ("pending_review", "accepted_pending_review"):
        base_status = "待审查"
    else:
        base_status = "调用完成，未裁定"
    if bool(data.get("compaction_detected", False)) and not raw_summary.lstrip().startswith("[COMPACTED"):
        return f"{base_status}，含内部有损压缩"
    return base_status


def _normalize_receipt_dict(data: dict[str, Any], default_id: str = "") -> dict[str, Any]:
    """基于 core.SUBAGENT_RECEIPT_KEYS 对齐子代理回执核心遥测键与摘要信息。"""
    norm: dict[str, Any] = {k: data.get(k) for k in core.SUBAGENT_RECEIPT_KEYS if k in data}
    for extra_k in (
        "receipt_id",
        "target",
        "timestamp",
        "summary",
        "error_detail",
        "final_text",
        "pid",
        "timed_out",
        "scope_violation",
        "verify_exit_code",
        "verify_cmd",
        "rollback_status",
        "cleanup_status",
        "review_decision_explicit",
    ):
        if extra_k in data:
            norm[extra_k] = data[extra_k]
    norm["receipt_id"] = str(data.get("receipt_id") or default_id or "unknown-receipt")
    return norm


def load_recent_receipt_objects(
    cwd: Path,
    explicit_receipts: list[dict[str, Any]] | None = None,
    *,
    max_items: int = 8,
) -> tuple[list[dict[str, Any]], list[str]]:
    """从显式回执列表及 core.local_state_receipt_dir(cwd) 等本地目录收集近期结构化回执与孤儿流日志条目。"""
    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    if isinstance(explicit_receipts, list):
        for idx, item in enumerate(explicit_receipts, start=1):
            if not isinstance(item, dict):
                continue
            norm = _normalize_receipt_dict(item, default_id=f"explicit-{idx}")
            rid_key = os.path.normcase(norm["receipt_id"])
            if rid_key not in seen_ids:
                seen_ids.add(rid_key)
                results.append(norm)

    base_cwd = core.strip_win_extended_drive(cwd).expanduser().absolute()
    json_files: list[Path] = []
    stream_map: dict[str, tuple[str, Path]] = {}
    seen_json: set[str] = set()
    stream_suffix = ".stream.jsonl"
    cand_dirs: list[Path] = [
        base_cwd / ".agents/subagent_receipts",
        base_cwd / "state/receipts",
        base_cwd / ".cae/cloud_status",
    ]
    local_rdir = core.local_state_receipt_dir(base_cwd)
    if local_rdir is not None:
        cand_dirs.insert(0, local_rdir)

    for rdir in cand_dirs:
        fs_rdir = core.win_fs_path(rdir)
        if not (core.is_safe_local_path(rdir) and fs_rdir.is_dir()):
            continue
        try:
            for entry in fs_rdir.iterdir():
                clean_entry = core.strip_win_extended_drive(entry)
                if not (core.is_safe_local_path(clean_entry) and core.win_fs_path(clean_entry).is_file()):
                    continue
                low_name = clean_entry.name.lower()
                if low_name.endswith(".json"):
                    norm_stem = clean_entry.name[:-5]
                    for sfx in (".final", ".running", "_finished", "_started"):
                        if norm_stem.lower().endswith(sfx):
                            norm_stem = norm_stem[: -len(sfx)]
                            break
                    dedup_key = f"{os.path.normcase(norm_stem)}::{low_name}"
                    if dedup_key not in seen_json:
                        seen_json.add(dedup_key)
                        json_files.append(clean_entry)
                elif low_name.endswith(stream_suffix):
                    base_raw = re.sub(r"^receipt_", "", clean_entry.name[: -len(stream_suffix)], flags=re.I)
                    base_key = os.path.normcase(base_raw)
                    if base_raw and base_key not in stream_map:
                        stream_map[base_key] = (base_raw, clean_entry)
        except OSError:
            continue

    def _safe_mtime_path(p: Path) -> float:
        try:
            return core.win_fs_path(p).stat().st_mtime
        except OSError:
            return 0.0

    def _json_priority(p: Path) -> tuple[bool, int, float, str]:
        ln = p.name.lower()
        if ln.endswith(".final.json"):
            rank = 4
        elif ln.endswith((".running.json", "_started.json")):
            rank = 1
        elif ln.endswith("_finished.json"):
            rank = 2
        else:
            rank = 3
        return (p.parent == local_rdir, rank, _safe_mtime_path(p), p.name.lower())

    disk_entries: list[tuple[bool, float, str, dict[str, Any]]] = []
    valid_json_bases: set[str] = set()
    invalid_json_bases: set[str] = set()
    for fp in sorted(json_files, key=_json_priority, reverse=True):
        stem_clean = fp.name[:-5]
        for sfx in (".final", ".running", "_finished", "_started"):
            if stem_clean.lower().endswith(sfx):
                stem_clean = stem_clean[: -len(sfx)]
                break
        if stem_clean.lower().startswith("receipt_"):
            stem_clean = stem_clean[8:]
        base_key = os.path.normcase(stem_clean)
        if base_key in valid_json_bases:
            continue
        try:
            data = json.loads(
                core.read_bounded_bytes(
                    fp,
                    65536,
                    allow_zero_nlink=core._is_cloud_sync_path(fp),
                ).decode("utf-8-sig")
            )
        except (OSError, ValueError, RecursionError):
            invalid_json_bases.add(base_key)
            continue
        if not isinstance(data, dict):
            invalid_json_bases.add(base_key)
            continue
        valid_json_bases.add(base_key)
        norm = _normalize_receipt_dict(data, default_id=stem_clean)
        disk_entries.append((fp.parent == local_rdir, _safe_mtime_path(fp), stem_clean.lower(), norm))

    for _local, _mt, _stem, norm in sorted(disk_entries, key=lambda kv: kv[:3], reverse=True):
        rid_key = os.path.normcase(norm["receipt_id"])
        if rid_key not in seen_ids:
            seen_ids.add(rid_key)
            results.append(norm)
        if len(results) >= max_items:
            break

    orphan_lines: list[tuple[float, str, str]] = []
    for base_key, (base_raw, sfp) in stream_map.items():
        if base_key in valid_json_bases:
            continue
        m_stem = _RECEIPT_STEM_RE.match(base_raw)
        target = m_stem.group(1) if m_stem else "subagent"
        rid = m_stem.group(2) if m_stem else base_raw
        reason = "回执超限或损坏，回退流日志" if base_key in invalid_json_bases else "中断无终态回执"
        orphan_lines.append((_safe_mtime_path(sfp), base_key, f"- [{target}] {rid} ({reason}): 流日志 {sfp.name}"))
    orphan_lines.sort(key=lambda kv: (kv[0], kv[1]), reverse=True)
    return results[:max_items], [ln for _mt, _base_key, ln in orphan_lines[:max_items]]


def _receipt_alert_badges(data: dict[str, Any]) -> list[str]:
    """检测子代理回执是否命中上下文有损压缩（compaction_detected / exit_code==5）或审查否决（REJECT）。"""
    badges: list[str] = []
    verdict_u = str(data.get("verdict") or "").strip().upper()
    rev_tok_u = str(data.get("review_decision_token") or "").strip().upper()
    parsed_tok = core.parse_terminal_verdict(str(data.get("final_text") or data.get("summary") or ""))
    is_compacted = (
        data.get("compaction_detected") is True
        or data.get("exit_code") == 5
        or "COMPACT" in verdict_u
    )
    is_rejected = (
        verdict_u in _REJECT_VERDICT_TOKENS
        or rev_tok_u == "REJECT"
        or parsed_tok == "REJECT"
    )
    if is_compacted:
        badges.append("[COMPACTED]")
    if is_rejected:
        badges.append("REJECT")
    return badges


def build_top_receipt_alert(
    receipts: list[dict[str, Any]], max_chars: int = 900, *, _shown: set[int] | None = None,
) -> str:
    """对存在有损压缩或 REJECT 的子代理回执生成置顶醒目告警块，声明磁盘原文件优先级高于自动压缩摘要。"""
    if not receipts or max_chars <= 0:
        return ""
    alert_items: list[tuple[int, str, str, str]] = []
    for index, data in enumerate(receipts):
        if not isinstance(data, dict):
            continue
        badges = _receipt_alert_badges(data)
        if not badges:
            continue
        rid = mask_sensitive_user_text(str(data.get("receipt_id") or "unknown-receipt").strip())
        code = data.get("exit_code")
        badge_str = " / ".join(badges) + (f" | exit_code={code}" if type(code) is int else "")
        raw_sum = str(data.get("summary") or data.get("error_detail") or data.get("final_text") or "").strip()
        clean_sum = mask_sensitive_user_text(raw_sum).replace("\n", " ").strip() or "详见磁盘原始回执文件"
        alert_items.append((index, rid, badge_str, clean_sum))
    if not alert_items:
        return ""

    header = (
        f"{RECEIPT_ALERT_MARKER}\n"
        "### 【置顶告警：子代理有损压缩与审查否决回执】\n"
        "磁盘原文件（含 `.cae/project_anchors.md`、源码与原始回执 JSON）优先级高于自动压缩摘要；"
        "严禁采信有损压缩降级结论或忽略以下否决项："
    )
    if len(header) >= max_chars:
        return _tail_clip(header, max_chars)

    room = max_chars - len(header)
    per_item_cap = max(80, (room // len(alert_items)) - 32)
    lines = [header]
    used = len(header)
    for index, rid, badge_str, clean_sum in alert_items:
        prefix = f"- `{rid}` [{badge_str}]: "
        avail = min(per_item_cap, max_chars - used - len(prefix) - 1)
        if avail < 12:
            short_line = f"- `{rid}` [{badge_str}]"
            if used + len(short_line) + 1 > max_chars:
                continue
            lines.append(short_line)
        else:
            lines.append(prefix + _tail_clip(clean_sum, avail))
        if _shown is not None:
            _shown.add(index)
        used += len(lines[-1]) + 1
    return "\n".join(lines) if len(lines) > 1 else ""


def _format_receipts_section(
    receipts: list[dict[str, Any]],
    orphan_lines: list[str],
    *,
    max_items: int = 5,
    max_chars: int = 1600,
) -> str:
    rendered_items: list[str] = []
    for data in receipts[:max_items]:
        target = mask_sensitive_user_text(
            str(data.get("target") or data.get("client") or data.get("preset") or "subagent")
        )
        rid = mask_sensitive_user_text(str(data.get("receipt_id") or "unknown-receipt"))
        raw_status = str(data.get("status") or "").strip().lower()
        if raw_status in ("running", "started"):
            pid = data.get("pid")
            status = "运行中" if _is_pid_alive(pid) else "中断未完成"
            raw_summary = str(data.get("summary") or "").strip() or (
                f"pid={pid}" if type(pid) is int else "未写入终态回执"
            )
        else:
            raw_summary = str(data.get("summary") or data.get("error_detail") or "").strip()
            status = _classify_receipt_status(data, raw_summary)
        summary = _tail_clip(mask_sensitive_user_text(raw_summary).replace("\n", " "), 240)
        rendered_items.append(f"- [{target}] {rid} ({status}): {summary}")
    for orphan in orphan_lines:
        if len(rendered_items) >= max_items:
            break
        rendered_items.append(mask_sensitive_user_text(orphan))
    if not rendered_items or max_chars <= 0:
        return ""
    lines: list[str] = ["### 近期子代理回执"]
    used = len(lines[0])
    for item in rendered_items[:max_items]:
        if used + len(item) + 1 > max_chars:
            break
        lines.append(item)
        used += len(item) + 1
    return "\n".join(lines) if len(lines) > 1 else ""


def _mask_user_records(records: list[dict[str, str]]) -> list[dict[str, str]]:
    """合并或拼接前逐条处理正文、题干和元数据，私钥边界不跨字段。"""
    return [
        {key: mask_sensitive_user_text(value) for key, value in row.items()}
        for row in records
    ]


def _format_user_window(records: list[dict[str, str]], limit: int) -> str:
    """预算足够时保留原文；预算不足时优先保住尾轮与关键约束。"""
    if not records or limit <= 0:
        return ""
    title = "### 本会话用户原话\n"
    records = _mask_user_records(records)
    bodies = [r["content"] for r in records]
    headers: list[str] = []
    questions: dict[int, str] = {}
    for i, row in enumerate(records, 1):
        source = row.get("source", "")
        headers.append(f"\n#### 轮次 {i}" + (f"（{source}）" if source else "") + "\n")
        if row.get("question"):
            questions[i - 1] = "题目（仅供核对） " + row["question"] + "\n"
    room = limit - len(title)
    if sum(map(len, headers)) + sum(map(len, bodies)) + sum(map(len, questions.values())) <= room:
        return title + "".join(h + questions.get(i, "") + bodies[i] for i, h in enumerate(headers))

    for i, question in questions.items():
        if len(question) > room // 3:
            question = _clip(question, room // 4) + "（题干不完整，须回查）\n"
        headers[i] += question
    note = "原话有省略，请回查完整记录。\n"
    if room < len(note) + len(headers[-1]) + 16:
        return "原话不完整，须回查原记录。"[:limit]
    room -= len(note)
    gap = "\n…[已省略]…\n"
    last = len(records) - 1
    main = [i for i, b in enumerate(bodies) if i != last and not transcript.is_low_signal_ping(b)]
    priority = [last, *main[:1]]
    priority.extend(
        i for i in reversed(main[1:]) if _CONSTRAINT_HINT_RE.search(bodies[i]) or records[i].get("source") == "提问卡"
    )
    priority.extend(reversed(main[1:]))
    priority.extend(reversed(range(last)))
    cap = min(DEFAULT_ITEM_BUDGET, max(120, room // min(14, len(main) + 1)))
    chosen: dict[int, str] = {}
    for i in dict.fromkeys(priority):
        available = room - len(headers[i]) - (len(gap) if chosen else 0)
        if available < 16:
            continue
        size = min(available, cap)
        if i == last:
            size = available if len(bodies[i]) <= available else max(size, available // 2)
        body = bodies[i]
        if len(body) > size:
            body = transcript.condense_user_instruction(body)
        chosen[i] = headers[i] + _clip(body, size)
        room -= len(chosen[i]) + (len(gap) if len(chosen) > 1 else 0)

    parts = [title, note]
    prev = -1
    for i in sorted(chosen):
        if prev >= 0 and i > prev + 1:
            parts.append(gap)
        parts.append(chosen[i])
        prev = i
    return "".join(parts)


def _is_initial_prompt_submission_event(payload: dict[str, Any]) -> bool:
    """仅将用户提交或首轮调用视为候选提交事件。"""
    raw_inv = payload.get("invocationNum", 0)
    if isinstance(raw_inv, bool):
        inv_num = 1
    else:
        try:
            inv_num = int(raw_inv or 0)
        except (TypeError, ValueError, OverflowError):
            inv_num = 1
    event = str(payload.get("hook_event_name") or payload.get("hookEventName") or payload.get("event") or "").strip()
    if event == "UserPromptSubmit":
        return True
    if event == "PreInvocation":
        return inv_num == 0
    if event:
        return False
    if any(k in payload for k in ("source", "terminationReason", "stopReason", "stop_hook_active", "continuationActive")):
        return False
    return ("prompt" in payload or "lastUserInput" in payload) and inv_num == 0


def _reconcile_transcript_and_local_words(
    transcript_rows: list[dict[str, str]],
    local_rows: list[dict[str, str]],
) -> list[dict[str, str]]:
    """以会话转录为主序对齐本机增量记录，仅补入压缩前历史前缀与尚未刷入转录的尾部新记录。"""
    if not local_rows:
        return list(transcript_rows)
    if not transcript_rows:
        return list(local_rows)

    def identity(row: dict[str, str]) -> str:
        if key := row.get("turn_key"):
            return key
        if row.get("timestamp") and transcript.is_low_signal_ping(row["content"]):
            return "time:" + row["timestamp"]
        return ""

    # 每个转录位置最多匹配一次。优先轮次键或短指令的时间戳，兼容只有一侧带标识的旧记录。
    positions: dict[tuple[str, str], list[int]] = {}
    for pos in reversed(range(len(transcript_rows))):
        tx = transcript_rows[pos]
        positions.setdefault((tx["content"], ""), []).append(pos)
        if ident := identity(tx):
            positions.setdefault((tx["content"], ident), []).append(pos)

    merged: list[dict[str, str]] = []
    start = 0
    for local in local_rows:
        content = local["content"]
        ident = identity(local)
        for candidate in (ident, "") if ident else ("",):
            indexes = positions.get((content, candidate), [])
            while indexes and indexes[-1] < start:
                indexes.pop()
            if not indexes:
                continue
            pos = indexes[-1]
            tx = transcript_rows[pos]
            if not transcript._shard_word_matches(local, tx):
                continue
            if not (local.get("turn_key") or tx.get("turn_key")) and ident and identity(tx) not in ("", ident):
                continue
            merged.extend(transcript_rows[start:pos])
            merged.append({**local, **tx})
            start = pos + 1
            break
        else:
            merged.append(local)
    merged.extend(transcript_rows[start:])
    return merged


def resolve_user_words(
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    submitted: str | None = None,
) -> list[dict[str, str]]:
    """按单源优先级整合会话转录、本机增量日志与 Codex 只读快照，仅补入已确证的当前用户提交。"""
    sid = transcript._declared_session(payload)
    if sid is None:
        return []
    tp_path = transcript.resolve_payload_transcript_path(payload, client=client)
    records: list[dict[str, str]] = []
    if tp_path is not None:
        records = _mask_user_records(transcript.extract_user_words_from_jsonl(tp_path, sid))
    recorded = _mask_user_records(load_recorded_user_words(state_dir, sid)) if sid else []
    if client == "codex" and tp_path is not None and sid:
        prior_raw = transcript.extract_codex_prior_shard_user_words(tp_path, sid)
        if prior_raw:
            prior_masked = _mask_user_records(prior_raw)
            rec_iter = iter(recorded)
            prior_covered = all(any(transcript._shard_word_matches(p, x) for x in rec_iter) for p in prior_masked)
            if not prior_covered:
                records = transcript.merge_codex_shard_user_words(prior_masked, records)

    if submitted is None:
        use_payload = not (client == "antigravity" and tp_path is not None)
        submitted = transcript.submitted_user_text(payload) if use_payload and _is_initial_prompt_submission_event(payload) else ""
    submitted = mask_sensitive_user_text(submitted)
    turn_key = transcript.user_turn_key(payload) if submitted else ""

    def current(item: dict[str, str]) -> bool:
        return item["content"] == submitted and (not turn_key or item.get("turn_key") == turn_key)

    if not records and not recorded and client == "codex" and sid:
        rollout_words = transcript.extract_codex_rollout_user_words(sid)
        records = _mask_user_records(rollout_words or transcript.extract_codex_sqlite_user_words(sid))

    stamp = ""
    if turn_key and (any(map(current, recorded[:-1])) or any(map(current, records[:-1]))):
        submitted = ""
    if submitted and recorded and current(recorded[-1]):
        if any(r["content"] == submitted and (not turn_key or not r.get("turn_key")) for r in records[:-1]):
            submitted = ""
        elif turn_key:
            stamp = recorded.pop()["timestamp"]

    records = _reconcile_transcript_and_local_words(records, recorded)

    if submitted:
        if records and current(records[-1]):
            records[-1]["source"] = "本轮提交"
        else:
            entry: dict[str, str] = {"content": submitted, "timestamp": stamp, "source": "本轮提交"}
            if turn_key:
                entry["turn_key"] = turn_key
            records.append(entry)
    return records


def _extract_session_id(payload: dict[str, Any]) -> str:
    return transcript._declared_session(payload) or ""


def _resolve_cwd(payload: dict[str, Any], *, plugin_root: Path | None = None) -> Path:
    resolved = transcript.resolve_workspace_cwd(payload, plugin_root=plugin_root)
    if resolved is not None:
        return resolved
    return core.strip_win_extended_drive(Path(os.getcwd())).expanduser().absolute()


def _load_health_policy(state_dir: Path) -> tuple[str, int]:
    """读取用户可选保留的会话健康提示阈值配置（缺省返回 ('advisory', 2)）。"""
    for sub in ("policy.json", "handoff/policy.json"):
        cand = core.strip_win_extended_drive(state_dir / sub).expanduser().absolute()
        if core.is_safe_local_path(cand) and core.win_fs_path(cand).is_file():
            try:
                obj = json.loads(core.read_bounded_bytes(cand, 16384).decode("utf-8-sig"))
                if isinstance(obj, dict):
                    mode = "off" if str(obj.get("mode") or "").strip().lower() == "off" else "advisory"
                    raw_lim = obj.get("compact_limit", 0)
                    lim = raw_lim if type(raw_lim) is int and raw_lim >= 0 else 0
                    return mode, lim
            except (OSError, ValueError):
                pass
    return "advisory", 2


def _resolve_session_activity(
    payload: dict[str, Any],
    state_dir: Path,
    _activity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if isinstance(_activity, dict):
        return _activity
    sid = _extract_session_id(payload)
    tp_path = transcript.resolve_payload_transcript_path(payload)
    if tp_path is None or not sid:
        return {}
    st = load_phase_anchor_state(state_dir, sid)
    prev_cursor = st.get("cursor") if isinstance(st.get("cursor"), dict) else None
    return transcript.inspect_turn_activity(tp_path, sid, prev_cursor=prev_cursor, _path_verified=True)


def _build_session_health_advisory(
    state_dir: Path,
    sid: str,
    act: dict[str, Any],
    *,
    include_compactions: bool,
    compaction_count: int = 0,
) -> str:
    mode, compact_limit = _load_health_policy(state_dir)
    if mode == "off":
        return ""
    tokens = int(act.get("latest_context_tokens", 0))
    total_steps = int(act.get("total_tool_steps", 0))
    reasons: list[str] = []
    if tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD:
        reasons.append(f"单步上下文占用 {tokens} tokens（阈值 {CONTEXT_TOKEN_ADVISORY_THRESHOLD}）")
    if total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD:
        reasons.append(f"累计工具步数 {total_steps} 步（阈值 {TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD}）")
    if include_compactions:
        compactions = max(compaction_count, int(act.get("checkpoint_count", 0)))
        if compact_limit > 0 and compactions >= compact_limit:
            reasons.append(f"已压缩 {compactions} 次（阈值 {compact_limit}）")
    if not reasons:
        return ""
    return (
        f"{SESSION_HEALTH_MARKER}\n"
        f"【user-guard 会话提醒】当前会话{'、'.join(reasons)}，上下文较长时后段注意力可能下降；"
        "主会话请保持统筹调度职责（禁止亲自循环编辑大文件或跑重型回归，优先拆短分片委派子代理），"
        "建议本阶段结束后将已确认结论与已否决方案更新至 `.cae/project_anchors.md`，再整理摘要开启新会话。"
    )


def _build_agy_user_markdown_health(
    state_dir: Path,
    act: dict[str, Any],
    st: dict[str, Any],
) -> str:
    """生成仅面向人类 UI 渲染的 Antigravity 分级健康提醒（模型上下文 0 Token 消耗）。"""
    mode, compact_limit = _load_health_policy(state_dir)
    if mode == "off":
        return ""
    tokens = int(act.get("latest_context_tokens", 0))
    total_steps = int(act.get("total_tool_steps", 0))
    compactions = max(int(st.get("compaction_count", 0)), int(act.get("checkpoint_count", 0)))
    prev_compacted_adv = int(st.get("last_health_advisory_compaction", 0))

    compaction_trigger = compact_limit > 0 and compactions >= compact_limit and compactions > prev_compacted_adv
    saturation_trigger = (
        not bool(st.get("saturation_advisory_emitted", False))
        and (tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD or total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD)
    )
    if not (compaction_trigger or saturation_trigger):
        return ""

    if tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD or total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD:
        st["saturation_advisory_emitted"] = True
    if compaction_trigger:
        st["last_health_advisory_compaction"] = compactions
        st["saturation_advisory_emitted"] = True

    reasons: list[str] = []
    if tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD:
        reasons.append(f"单步上下文占用 {tokens} tokens（阈值 {CONTEXT_TOKEN_ADVISORY_THRESHOLD}）")
    if total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD:
        reasons.append(f"累计工具步数 {total_steps} 步（阈值 {TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD}）")
    if compact_limit > 0 and compactions >= compact_limit:
        reasons.append(f"已压缩 {compactions} 次（阈值 {compact_limit}）")

    if compact_limit > 0 and compactions >= compact_limit + 2:
        prefix = "**【user-guard 会话提醒（高频压缩）】**"
        advice = "早期多轮推理细节已历经多次有损压缩，建议尽快将定稿结论写入 `.cae/project_anchors.md` 并开启新会话。"
    elif compact_limit > 0 and compactions == compact_limit + 1:
        prefix = "**【user-guard 会话提醒（多次压缩）】**"
        advice = "上下文已连续多次压缩，早期细节保持度下降，建议尽快收尾当前任务、更新 `.cae/project_anchors.md` 并开启新会话。"
    else:
        prefix = "**【user-guard 会话提醒】**"
        advice = "上下文较长时后段注意力可能下降，建议本阶段结束后将已确认结论与已否决方案更新至 `.cae/project_anchors.md`，再整理摘要开启新会话。"
    return f"{prefix} 当前会话{'、'.join(reasons)}；{advice}"


def build_recovery_context(
    cwd: Path,
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    max_total_chars: int = DEFAULT_TOTAL_BUDGET,
    recent_receipts: list[dict[str, Any]] | None = None,
    _activity: dict[str, Any] | None = None,
    _suppress_health: bool | None = None,
    _submitted: str | None = None,
    _included: set[str] | None = None,
) -> str:
    """拼装压缩或续接恢复上下文：置顶污染/否决回执告警 + 四节结构化保活活档案 + 用户原话 + 近期回执。"""
    raw_budget = payload.get("injection_budget_chars") or payload.get("injectionBudgetChars")
    if type(raw_budget) is int and raw_budget > 0:
        limit = min(max_total_chars, raw_budget) if max_total_chars != DEFAULT_TOTAL_BUDGET else raw_budget
    else:
        limit = max_total_chars
    if limit <= 0:
        return ""

    sid = _extract_session_id(payload)
    payload_receipts = payload.get("recent_subagent_receipts") or payload.get("recentSubagentReceipts")
    merged_explicit: list[dict[str, Any]] = []
    if isinstance(recent_receipts, list):
        merged_explicit.extend(r for r in recent_receipts if isinstance(r, dict))
    if isinstance(payload_receipts, list):
        merged_explicit.extend(r for r in payload_receipts if isinstance(r, dict))

    receipt_objs, orphan_lines = load_recent_receipt_objects(
        cwd,
        merged_explicit if merged_explicit else None,
        max_items=8,
    )
    shown: set[int] = set()
    top_alert = build_top_receipt_alert(receipt_objs, max_chars=min(limit, 900, max(240, limit * 2 // 5)), _shown=shown)

    records = resolve_user_words(payload, client=client, state_dir=state_dir, submitted=_submitted)
    header = (
        "<!-- user-guard:recovery -->\n"
        "以下为恢复记录。请核对原话、适用范围及后续撤销，摘要和回执不产生新授权。\n"
        f"{COORDINATOR_DUTY_REMINDER}"
    )

    used = 0
    top_blocks: list[str] = []
    if top_alert:
        top_blocks.append(top_alert)
        used += len(top_alert)

    if used + len(header) + (2 if top_blocks else 0) + 96 <= limit:
        used += len(header) + (2 if top_blocks else 0)
        include_header = True
    else:
        include_header = False

    remaining = max(0, limit - used)
    user_reserve = min(max(256, remaining // 3), 1200) if records else 0
    anchor_cap = min(DEFAULT_ANCHOR_BUDGET, remaining - user_reserve - 2)
    anchors = load_project_anchors(cwd, max_bytes=anchor_cap) if anchor_cap >= 64 else ""

    remaining_receipts = [r for i, r in enumerate(receipt_objs) if i not in shown]
    remaining_receipts.sort(key=lambda r: not _receipt_alert_badges(r))
    act = _resolve_session_activity(payload, state_dir, _activity)
    st = load_phase_anchor_state(state_dir, sid) if sid else {}
    if client == "antigravity":
        _suppress_health = True
    elif _suppress_health is None:
        _suppress_health = bool(st.get("saturation_advisory_emitted", False))
    health_note = (
        ""
        if _suppress_health
        else _build_session_health_advisory(
            state_dir,
            sid,
            act,
            include_compactions=True,
            compaction_count=int(st.get("compaction_count", 0)),
        )
    )

    if not (top_alert or records or anchors or remaining_receipts or orphan_lines or health_note):
        return ""

    blocks: list[str] = list(top_blocks)
    if include_header:
        blocks.append(header)

    def _current_len() -> int:
        return sum(len(b) for b in blocks) + (2 * max(0, len(blocks) - 1))

    if anchors:
        sep = 2 if blocks else 0
        if _current_len() + sep + len(anchors) <= limit:
            blocks.append(anchors)
            if _included is not None:
                _included.add("anchors")

    if records:
        sep = 2 if blocks else 0
        avail_user = limit - _current_len() - sep
        if avail_user >= 48:
            u_win = _format_user_window(records, avail_user)
            if u_win and _current_len() + sep + len(u_win) <= limit:
                blocks.append(u_win)

    if remaining_receipts or orphan_lines:
        sep = 2 if blocks else 0
        avail_rcpt = min(1600, limit - _current_len() - sep)
        if avail_rcpt >= 80:
            rcpt_sec = _format_receipts_section(remaining_receipts, orphan_lines, max_chars=avail_rcpt)
            if rcpt_sec and _current_len() + sep + len(rcpt_sec) <= limit:
                blocks.append(rcpt_sec)

    if health_note:
        sep = 2 if blocks else 0
        if _current_len() + sep + len(health_note) <= limit:
            blocks.append(health_note)
            if _included is not None:
                _included.add("health")

    out = "\n\n".join(b for b in blocks if b)
    return out[:limit] if len(out) > limit else out


def _agy_inject(text: str, *, user_markdown: str = "") -> dict[str, Any]:
    """组装 Antigravity injectSteps；无注入文本且无用户侧提醒时返回空字典 {}（对应标准输出 {}\\n）。"""
    if not text and not user_markdown:
        return {}
    msg: dict[str, Any] = {"systemMessage": text}
    if user_markdown:
        msg["metadata"] = {"user_markdown": mask_sensitive_user_text(user_markdown)}
    return {"injectSteps": [{"systemMessage": msg}]}


def _phase_anchor_file(state_dir: Path, sid: str) -> Path:
    return _session_file(state_dir / "phase_anchor" / f"{transcript.safe_session_key(sid)}.json")


def _phase_anchor_lock_file(state_dir: Path, sid: str) -> Path:
    return state_dir / "phase_anchor" / f".{transcript.safe_session_key(sid)}.lock"


@contextlib.contextmanager
def phase_anchor_lock(state_dir: Path, sid: str) -> Iterator[None]:
    """按 session_id 严格隔离保护会话状态文件读改写临界区，支持同线程重入并防止跨进程并发覆盖。"""
    if not sid:
        yield
        return
    lock_file = _phase_anchor_lock_file(state_dir, sid)
    lock_key = os.path.normcase(str(core.strip_win_extended_drive(lock_file).expanduser().absolute()))
    with _PHASE_THREAD_LOCKS_GUARD:
        tlock = _PHASE_THREAD_LOCKS.get(lock_key)
        if tlock is None:
            tlock = threading.RLock()
            _PHASE_THREAD_LOCKS[lock_key] = tlock
    with tlock:
        held: set[str] | None = getattr(_HELD_PHASE_LOCKS, "keys", None)
        if held is None:
            held = set()
            _HELD_PHASE_LOCKS.keys = held
        if lock_key in held:
            yield
            return
        with contextlib.ExitStack() as stack:
            stack.enter_context(core.advisory_file_lock(lock_file, timeout_sec=1.5, dir_mode=0o700))
            held.add(lock_key)
            try:
                yield
            finally:
                held.discard(lock_key)


def load_phase_anchor_state(state_dir: Path, sid: str) -> dict[str, Any]:
    """按 session_id 严格隔离读取本会话压缩点、锚点注入状态与增量游标。"""
    default: dict[str, Any] = {
        "session_id": sid,
        "last_checkpoint_step": -1,
        "compaction_count": 0,
        "anchors_injected": False,
        "saturation_advisory_emitted": False,
        "last_health_advisory_compaction": 0,
        "last_recorded_prompt_digest": "",
        "last_recorded_turn_key": "",
        "cursor": None,
    }
    if not sid:
        return default
    path = core.strip_win_extended_drive(_phase_anchor_file(state_dir, sid)).expanduser().absolute()
    if core.is_safe_local_path(path) and core.win_fs_path(path).is_file():
        try:
            saved = json.loads(core.read_bounded_bytes(path, _PHASE_STATE_BYTES).decode("utf-8-sig"))
            if isinstance(saved, dict):
                saved_sid = saved.get("session_id")
                if isinstance(saved_sid, str) and saved_sid and saved_sid != sid:
                    return default
                cleaned_saved: dict[str, Any] = {}
                for field, initial in default.items():
                    val = saved.get(field, initial)
                    if initial is not None and type(val) is not type(initial):
                        val = initial
                    cleaned_saved[field] = val
                cleaned_saved["session_id"] = sid
                cursor = saved.get("cursor")
                cleaned_saved["cursor"] = None
                if isinstance(cursor, dict) and transcript._valid_cursor_counts(cursor) and all(
                    type(cursor[key]) is type(value)
                    for key, value in _cursor_snapshot({}).items()
                    if value is not None and key in cursor
                ):
                    cleaned_saved["cursor"] = cursor
                return cleaned_saved
        except (OSError, ValueError, RecursionError):
            pass
    return default


def _cursor_snapshot(act: dict[str, Any]) -> dict[str, Any]:
    return {
        "scan_offset": int(act.get("scan_offset", 0)),
        "user_turn_count": int(act.get("user_turn_count", 0)),
        "substantive_user_turns": int(act.get("substantive_user_turns", 0)),
        "turn_tool_steps": int(act.get("turn_tool_steps", 0)),
        "total_tool_steps": int(act.get("total_tool_steps", 0)),
        "checkpoint_count": int(act.get("checkpoint_count", 0)),
        "latest_context_tokens": int(act.get("latest_context_tokens", 0)),
        "latest_checkpoint_step": int(act.get("latest_checkpoint_step", -1)),
        "last_user_digest": str(act.get("last_user_digest") or ""),
        "seen_user_step_keys": list(act.get("seen_user_step_keys") or []),
        "latest_user_step": int(act.get("latest_user_step", -1)),
        "unindexed_user_input": bool(act.get("unindexed_user_input")),
        "pending_cards": list(act.get("pending_cards") or []),
        "pending_card_session": act.get("pending_card_session", ""),
        "file_id": str(act.get("file_id") or ""),
        "mtime_ns": int(act.get("mtime_ns", 0)),
        "ctime_ns": int(act.get("ctime_ns", 0)),
        "boundary_digest": str(act.get("boundary_digest") or ""),
    }


def save_phase_anchor_state(state_dir: Path, sid: str, state: dict[str, Any]) -> None:
    if not sid:
        return
    try:
        with phase_anchor_lock(state_dir, sid):
            payload_state = {
                "session_id": sid,
                "last_checkpoint_step": int(state.get("last_checkpoint_step", -1)),
                "compaction_count": int(state.get("compaction_count", 0)),
                "anchors_injected": bool(state.get("anchors_injected", False)),
                "saturation_advisory_emitted": bool(state.get("saturation_advisory_emitted", False)),
                "last_health_advisory_compaction": int(state.get("last_health_advisory_compaction", 0)),
                "last_recorded_prompt_digest": str(state.get("last_recorded_prompt_digest") or ""),
                "last_recorded_turn_key": str(state.get("last_recorded_turn_key") or ""),
                "cursor": state.get("cursor"),
            }

            def encode(data: dict[str, Any]) -> bytes:
                return core.sanitize_surrogates(
                    json.dumps(data, ensure_ascii=False, separators=(",", ":"))
                ).encode("utf-8")

            raw = encode(payload_state)
            cursor = payload_state["cursor"]
            if len(raw) > _PHASE_STATE_BYTES and isinstance(cursor, dict):
                # 先缩短去重历史，避免长会话反复全量扫描并丢失跨调用待答卡。
                recent = cursor.get("seen_user_step_keys")
                while len(raw) > _PHASE_STATE_BYTES and isinstance(recent, list) and recent:
                    recent = recent[(len(recent) + 1) // 2:]
                    payload_state["cursor"] = {**cursor, "seen_user_step_keys": recent}
                    raw = encode(payload_state)
            if len(raw) > _PHASE_STATE_BYTES:
                raw = encode({**payload_state, "cursor": None})
            if len(raw) <= _PHASE_STATE_BYTES:
                core.atomic_write_bytes(
                    _phase_anchor_file(state_dir, sid),
                    raw,
                    reject_hardlink=True,
                    dir_mode=0o700,
                )
    except (TimeoutError, OSError, ValueError, RecursionError):
        pass


def _resolve_last_recorded_digest(state_dir: Path, sid: str, st: dict[str, Any]) -> str:
    prev_digest = str(st.get("last_recorded_prompt_digest") or "")
    if prev_digest or not sid or not transcript.valid_session_id(sid):
        return prev_digest
    uw_target = core.strip_win_extended_drive(_user_words_file(state_dir, sid)).expanduser().absolute()
    if core.is_safe_local_path(uw_target) and core.win_fs_path(uw_target).is_file():
        last_disk = _read_last_recorded_user_word(uw_target)
        if last_disk is None:
            ex_words = load_recorded_user_words(state_dir, sid)
            last_disk = ex_words[-1].get("content", "") if ex_words else ""
        if last_disk:
            return hashlib.sha256(
                mask_sensitive_user_text(last_disk).encode("utf-8", errors="replace")
            ).hexdigest()
    return ""


def handle_post_tool_use(payload: dict[str, Any], *, client: str, state_dir: Path) -> dict[str, Any]:
    """处理 PostToolUse 提问卡（ask_question 等）用户答复，完整记录全部多题答案与备注并静默返回 {}。"""
    del client
    if transcript.is_subagent_payload(payload):
        return {}
    sid = _extract_session_id(payload)
    if not sid or not transcript.valid_session_id(sid):
        return {}
    tool_call = payload.get("toolCall")
    names = transcript._card_entry_names(payload)
    if isinstance(tool_call, dict):
        names.extend(transcript._card_entry_names(tool_call))
    if not names or len(set(names)) != 1 or names[0] not in transcript._QUESTION_CARD_NAMES:
        return {}
    items = transcript.extract_question_card_answers(payload)
    if not items:
        return {}
    formatted = transcript.format_question_card_answers(items, include_single_question=True)
    if not formatted:
        return {}
    call_id = transcript._card_call_id(payload, tool_call if isinstance(tool_call, dict) else {})
    if call_id is None:
        return {}
    turn_key = hashlib.sha256(f"card:{call_id}".encode("utf-8")).hexdigest() if call_id else ""
    with contextlib.suppress(TimeoutError, OSError, ValueError):
        append_user_prompt(state_dir, sid, formatted, turn_key=turn_key)
    return {}


def handle_prompt_submit(
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    plugin_root: Path | None = None,
) -> dict[str, Any]:
    """记录真实用户输入（防后台异步唤醒旧 lastUserInput 穿透），按需执行首次课题基准注入或新 CHECKPOINT 恢复。"""
    if transcript.is_subagent_payload(payload):
        return {}
    sid = _extract_session_id(payload)
    if not sid:
        return {}
    raw_inv = payload.get("invocationNum", 0)
    if isinstance(raw_inv, bool):
        inv_num = 1
    else:
        try:
            inv_num = int(raw_inv or 0)
        except (TypeError, ValueError, OverflowError):
            inv_num = 1

    is_agy_followup = client == "antigravity" and inv_num != 0
    cwd = _resolve_cwd(payload, plugin_root=plugin_root)
    tp_path = transcript.resolve_payload_transcript_path(payload, client=client, workspace=cwd)
    tp_verified = tp_path is not None

    try:
        with phase_anchor_lock(state_dir, sid):
            st = load_phase_anchor_state(state_dir, sid)
            prompt_digest_updated = False
            events: list[tuple[str, str, bool]] = []
            prev_cursor = st.get("cursor") if isinstance(st.get("cursor"), dict) else None
            cursor_migrated = isinstance(prev_cursor, dict) and not all(
                k in prev_cursor for k in ("total_tool_steps", "checkpoint_count", "latest_context_tokens")
            )
            prev_offset = int(prev_cursor.get("scan_offset", 0)) if prev_cursor else 0
            prev_turn = int(prev_cursor.get("user_turn_count", 0)) if prev_cursor else 0
            truncated = False

            if tp_verified and tp_path is not None:
                act = transcript.inspect_turn_activity(
                    tp_path, sid, prev_cursor=prev_cursor, _path_verified=True,
                    new_user_events=events if client == "antigravity" else None,
                )
                if act.get("cursor_reset"):
                    truncated = True
                    st["last_checkpoint_step"] = -1
                st["cursor"] = _cursor_snapshot(act)
                if events and not prev_cursor and st.get("last_recorded_prompt_digest"):
                    # 转录晚于钩子载荷落盘时，仅跳过逐条一致的已记录前缀。
                    matched = 0
                    for saved, (text, key, _) in zip(load_recorded_user_words(state_dir, sid), events):
                        if saved.get("turn_key", key) != key or saved["content"] != mask_sensitive_user_text(text):
                            break
                        matched += 1
                    del events[:matched]
            else:
                act = {
                    "user_turn_count": 0,
                    "substantive_user_turns": 0,
                    "turn_tool_steps": 0,
                    "total_tool_steps": 0,
                    "checkpoint_count": 0,
                    "latest_context_tokens": 0,
                    "latest_checkpoint_step": -1,
                    "file_size": 0,
                    "scan_offset": 0,
                    "last_user_digest": "",
                }

            # 带步号的转录只认新增 USER_INPUT 和答卡。旧版无步号转录仅首轮兼容显式提交。
            submitted = ""
            named_event = payload.get("hook_event_name") or payload.get("hookEventName") or payload.get("event")
            fallback = (not tp_verified and (not named_event or _is_initial_prompt_submission_event(payload))) or (
                inv_num == 0 and act.get("unindexed_user_input") and act["latest_user_step"] < 0
            )
            if client != "antigravity" or fallback:
                candidate = transcript.submitted_user_text(payload)
                if candidate:
                    events.append((candidate, transcript.user_turn_key(payload), False))
            for text, turn_key, is_card in events:
                masked = mask_sensitive_user_text(text)
                if not masked or not transcript.valid_session_id(sid):
                    continue
                digest = hashlib.sha256(masked.encode("utf-8", errors="replace")).hexdigest()
                prev_key = st.get("last_recorded_turn_key")
                if client == "antigravity" and fallback and not is_card:
                    prev_digest = _resolve_last_recorded_digest(state_dir, sid, st)
                    if prev_digest == digest and not (turn_key and prev_key and turn_key != prev_key):
                        continue
                    if is_agy_followup and any(
                        item["content"] == masked and (not turn_key or item.get("turn_key") == turn_key)
                        for item in load_recorded_user_words(state_dir, sid)
                    ):
                        continue
                append_user_prompt(state_dir, sid, masked, turn_key=turn_key)
                if not is_card:
                    if client != "antigravity" or (not tp_verified and not is_agy_followup):
                        submitted = masked
                    if digest != st.get("last_recorded_prompt_digest") or turn_key != prev_key:
                        st["last_recorded_prompt_digest"] = digest
                        st["last_recorded_turn_key"] = turn_key
                        prompt_digest_updated = True

            # 1. Antigravity 新压缩 CHECKPOINT：恢复置顶告警 + 四节结构化锚点 + 用户原话
            if client == "antigravity" and tp_verified:
                latest_cp = int(act.get("latest_checkpoint_step", -1))
                if latest_cp > int(st.get("last_checkpoint_step", -1)):
                    st["compaction_count"] = max(
                        int(st.get("compaction_count", 0)) + 1,
                        int(act.get("checkpoint_count", 0)),
                    )
                    included: set[str] = set()
                    ctx = build_recovery_context(
                        cwd,
                        payload,
                        client=client,
                        state_dir=state_dir,
                        max_total_chars=7600,
                        _activity=act,
                        _suppress_health=True,
                        _submitted=submitted,
                        _included=included,
                    )
                    health_md = _build_agy_user_markdown_health(state_dir, act, st)
                    st["last_checkpoint_step"] = latest_cp
                    if "anchors" in included:
                        st["anchors_injected"] = True
                    save_phase_anchor_state(state_dir, sid, st)
                    return _agy_inject(ctx, user_markdown=health_md)

            cursor_changed = tp_verified and client == "antigravity" and st["cursor"] != prev_cursor
            if is_agy_followup:
                if prompt_digest_updated or cursor_changed:
                    save_phase_anchor_state(state_dir, sid, st)
                return {}

            # 2. 首次注入课题基准声明（若存在污染/否决回执同样置顶告警）
            receipt_objs, _orphans = load_recent_receipt_objects(cwd, max_items=8)
            top_alert = build_top_receipt_alert(receipt_objs, max_chars=900)
            anchors = load_project_anchors(cwd)
            if (anchors or top_alert) and not st.get("anchors_injected"):
                st["anchors_injected"] = bool(anchors)
                first_ctx = "\n\n".join(b for b in (top_alert, anchors) if b)
                if client == "antigravity":
                    health_md = _build_agy_user_markdown_health(state_dir, act, st)
                    save_phase_anchor_state(state_dir, sid, st)
                    return _agy_inject(first_ctx, user_markdown=health_md)
                saturation_note = ""
                if not st.get("saturation_advisory_emitted", False):
                    saturation_note = _build_session_health_advisory(
                        state_dir,
                        sid,
                        act,
                        include_compactions=False,
                        compaction_count=int(st.get("compaction_count", 0)),
                    )
                injected_text = first_ctx
                if saturation_note:
                    st["saturation_advisory_emitted"] = True
                    injected_text = f"{first_ctx}\n\n{saturation_note}"
                save_phase_anchor_state(state_dir, sid, st)
                return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": injected_text}}

            # 3. 长会话健康提醒
            if client == "antigravity":
                health_md = _build_agy_user_markdown_health(state_dir, act, st)
                if health_md:
                    save_phase_anchor_state(state_dir, sid, st)
                    return _agy_inject("", user_markdown=health_md)
            elif not st.get("saturation_advisory_emitted", False):
                saturation_note = _build_session_health_advisory(
                    state_dir,
                    sid,
                    act,
                    include_compactions=False,
                    compaction_count=int(st.get("compaction_count", 0)),
                )
                if saturation_note:
                    st["saturation_advisory_emitted"] = True
                    save_phase_anchor_state(state_dir, sid, st)
                    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": saturation_note}}

            if prompt_digest_updated or cursor_changed or (
                tp_verified
                and (
                    truncated
                    or cursor_migrated
                    or act["user_turn_count"] != prev_turn
                    or int(act["scan_offset"]) - prev_offset >= _CURSOR_PERSIST_STRIDE
                )
            ):
                save_phase_anchor_state(state_dir, sid, st)
    except (TimeoutError, OSError):
        return {}

    return {}


def handle_session_start(
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    hook_event: str = "SessionStart",
    force_recovery: bool = False,
    plugin_root: Path | None = None,
) -> dict[str, Any]:
    """SessionStart / SessionRestoreAfterCompaction：置顶污染与否决告警，恢复四节结构化课题基准与用户原话。"""
    if transcript.is_subagent_payload(payload):
        return {}
    cwd = _resolve_cwd(payload, plugin_root=plugin_root)
    source = str(payload.get("source") or "").casefold()
    is_compaction = (
        force_recovery
        or hook_event == "SessionRestoreAfterCompaction"
        or source in ("compact", "compaction", "restore")
        or str(payload.get("isCompaction")).strip().casefold() in ("true", "1")
    )
    is_recovery = is_compaction or source == "resume"
    default_budget = 7600 if client == "antigravity" else DEFAULT_TOTAL_BUDGET
    raw_budget = payload.get("injection_budget_chars") or payload.get("injectionBudgetChars")
    budget = raw_budget if (type(raw_budget) is int and raw_budget > 0) else default_budget

    sid = _extract_session_id(payload)
    agy_health_md = ""
    if sid:
        with contextlib.suppress(TimeoutError, OSError, ValueError):
            with phase_anchor_lock(state_dir, sid):
                st = load_phase_anchor_state(state_dir, sid)
                if is_compaction:
                    st["compaction_count"] = int(st.get("compaction_count", 0)) + 1
                if client == "antigravity" and is_recovery:
                    act = _resolve_session_activity(payload, state_dir)
                    agy_health_md = _build_agy_user_markdown_health(state_dir, act, st)
                save_phase_anchor_state(state_dir, sid, st)

    included: set[str] = set()
    if is_recovery:
        ctx = build_recovery_context(
            cwd,
            payload,
            client=client,
            state_dir=state_dir,
            max_total_chars=budget,
            _submitted="",
            _included=included,
        )
    else:
        payload_receipts = payload.get("recent_subagent_receipts") or payload.get("recentSubagentReceipts")
        explicit_rcpts = [r for r in payload_receipts if isinstance(r, dict)] if isinstance(payload_receipts, list) else None
        receipt_objs, _orphans = load_recent_receipt_objects(cwd, explicit_rcpts, max_items=8)
        top_alert = build_top_receipt_alert(receipt_objs, max_chars=min(budget, 900, max(240, budget * 2 // 5)))
        anchor_room = max(0, budget - (len(top_alert) + 2 if top_alert else 0))
        anchors = load_project_anchors(cwd, max_bytes=min(DEFAULT_ANCHOR_BUDGET, anchor_room))
        ctx = "\n\n".join(b for b in (top_alert, anchors) if b)
        if anchors:
            included.add("anchors")

    if not ctx and not agy_health_md:
        return {}

    has_anchors_in_ctx = "anchors" in included
    has_health_in_ctx = "health" in included
    if (has_anchors_in_ctx or has_health_in_ctx) and sid:
        with contextlib.suppress(TimeoutError, OSError, ValueError):
            with phase_anchor_lock(state_dir, sid):
                st = load_phase_anchor_state(state_dir, sid)
                dirty = False
                if has_anchors_in_ctx and not st.get("anchors_injected"):
                    st["anchors_injected"] = True
                    dirty = True
                if has_health_in_ctx and not st.get("saturation_advisory_emitted"):
                    st["saturation_advisory_emitted"] = True
                    dirty = True
                if dirty:
                    save_phase_anchor_state(state_dir, sid, st)

    if client == "antigravity":
        return _agy_inject(ctx, user_markdown=agy_health_md)
    return {"hookSpecificOutput": {"hookEventName": hook_event, "additionalContext": ctx}}

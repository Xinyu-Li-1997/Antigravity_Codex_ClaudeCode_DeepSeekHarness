# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
shell_lex.py - Shared shell lexing, quoting, ANSI-C $'...' decoding, and substitution extraction.
Pure Python standard library only.
"""

import base64
import binascii
import os
import re
import shlex
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


WRAPPER_VALUE_FLAGS: Dict[str, Tuple[str, ...]] = {
    "wsl": ("-d", "--distribution", "-u", "--user", "--cd"),
    "sudo": (
        "-u", "--user", "-g", "--group", "-h", "--host", "-p", "--prompt",
        "-r", "--role", "-t", "--type", "-C", "--close-from",
        "-T", "--command-timeout", "-D", "--chdir", "-R", "--chroot",
    ),
    "timeout": ("-k", "--kill-after", "-s", "--signal"),
    "nice": ("-n", "--adjustment"),
    "nohup": (),
    "env": ("-u", "--unset", "-C", "--chdir"),
    "uv_global": ("--directory", "--project", "--config-file"),
    "uv_run": (
        "--python", "-p", "--with", "--with-editable", "--with-requirements",
        "--directory", "--project", "--env-file", "--package",
    ),
    "exec": ("-a",),
    "systemd-run": (
        "-p", "--property", "--unit", "-u", "--slice", "--working-directory",
        "-E", "--setenv", "--uid", "--gid", "--service-type", "--description",
    ),
}
SUBSYSTEM_WRAPPER_NAMES = frozenset({"wsl", "wsl.exe", "ssh", "ssh.exe", "docker", "docker.exe", "podman"})


def unquote_split_string_payload(inner: str) -> str:
    """剥离 Windows shlex(posix=False) 拆解 --split-string="..." 后残留的开头或成对引号。"""
    s = inner.strip()
    if not s or s[0] not in ("'", '"'):
        return s
    q = s[0]
    if len(s) >= 2 and s[-1] == q:
        body = s[1:-1]
        return body.replace('\\"', '"') if q == '"' else body.replace("''", "'")
    end = s.find(q, 1)
    if end != -1:
        head = s[1:end]
        head = head.replace('\\"', '"') if q == '"' else head.replace("''", "'")
        return head + s[end + 1 :]
    return s[1:]


def consume_leading_wrapper(
    tokens: List[str],
    idx: int,
    *,
    unquote: Optional[Callable[[str], str]] = None,
    allow_subsystem: bool = True,
    allow_wsl_only: bool = False,
    allow_exec: bool = False,
    allow_systemd_run: bool = False,
) -> Optional[Dict[str, Any]]:
    """统一剥离单个前导命令包装器（command/nohup/nice/uv run/sudo/timeout/wsl/exec/systemd-run）。

    返回 dict:
      - next_idx: int
      - wrapper: str
      - lookup_only: bool (command -v / -V)
      - chdir: Optional[str] (由 sudo -D / wsl --cd 捕获的未展开目录参数)
      - used_subsystem: bool
      - saw_no_pager_env: bool (systemd-run -E GIT_PAGER=...)
    若 tokens[idx] 不是支持的包装器则返回 None。
    """
    n = len(tokens)
    if idx >= n:
        return None
    norm = unquote if unquote is not None else (lambda s: s)
    raw = norm(tokens[idx])
    head = Path(raw.replace("\\", "/")).name.lower()
    head_stem = head[:-4] if head.endswith(".exe") else head

    if head_stem == "command":
        j = idx + 1
        lookup_only = False
        while j < n and norm(tokens[j]).startswith("-"):
            fl = norm(tokens[j])
            j += 1
            if fl == "--":
                break
            if fl in ("-v", "-V") or (not fl.startswith("--") and any(c in fl[1:] for c in ("v", "V"))):
                lookup_only = True
                break
        return {
            "next_idx": j, "wrapper": "command", "lookup_only": lookup_only,
            "chdir": None, "used_subsystem": False, "saw_no_pager_env": False,
        }

    if head_stem == "nohup":
        j = idx + 1
        if j < n and norm(tokens[j]) == "--":
            j += 1
        return {
            "next_idx": j, "wrapper": "nohup", "lookup_only": False,
            "chdir": None, "used_subsystem": False, "saw_no_pager_env": False,
        }

    if head_stem == "nice":
        j = idx + 1
        while j < n and norm(tokens[j]).startswith("-"):
            fl = norm(tokens[j])
            j += 1
            if fl == "--":
                break
            if fl in WRAPPER_VALUE_FLAGS["nice"] and j < n:
                j += 1
        return {
            "next_idx": j, "wrapper": "nice", "lookup_only": False,
            "chdir": None, "used_subsystem": False, "saw_no_pager_env": False,
        }

    if head_stem == "uv" and idx + 1 < n:
        j = idx + 1
        chdir_val: Optional[str] = None
        while j < n and norm(tokens[j]).startswith("-"):
            fl = norm(tokens[j])
            j += 1
            if fl.startswith("--directory="):
                chdir_val = fl.split("=", 1)[1]
            elif fl in WRAPPER_VALUE_FLAGS["uv_global"] and j < n:
                if fl == "--directory":
                    chdir_val = tokens[j]
                j += 1
        if j < n and norm(tokens[j]).lower() == "run":
            j += 1
            while j < n and norm(tokens[j]).startswith("-"):
                fl = norm(tokens[j])
                j += 1
                if fl == "--":
                    break
                if fl.startswith("--directory="):
                    chdir_val = fl.split("=", 1)[1]
                elif fl in WRAPPER_VALUE_FLAGS["uv_run"] and j < n:
                    if fl == "--directory":
                        chdir_val = tokens[j]
                    j += 1
            return {
                "next_idx": j, "wrapper": "uv", "lookup_only": False,
                "chdir": chdir_val, "used_subsystem": False, "saw_no_pager_env": False,
            }
        return None

    if head_stem == "sudo":
        j = idx + 1
        chdir_val = None
        while j < n and norm(tokens[j]).startswith("-"):
            fl = norm(tokens[j])
            j += 1
            if fl == "--":
                break
            if fl.startswith("--chdir="):
                chdir_val = fl.split("=", 1)[1]
            elif fl in WRAPPER_VALUE_FLAGS["sudo"] and j < n:
                if fl in ("-D", "--chdir"):
                    chdir_val = tokens[j]
                j += 1
        return {
            "next_idx": j, "wrapper": "sudo", "lookup_only": False,
            "chdir": chdir_val, "used_subsystem": False, "saw_no_pager_env": False,
        }

    if head_stem == "timeout":
        j = idx + 1
        while j < n and norm(tokens[j]).startswith("-"):
            fl = norm(tokens[j]).lower()
            j += 1
            if fl == "--":
                break
            if fl in WRAPPER_VALUE_FLAGS["timeout"] and j < n:
                j += 1
        if j < n:
            j += 1  # 跳过时长参数
        return {
            "next_idx": j, "wrapper": "timeout", "lookup_only": False,
            "chdir": None, "used_subsystem": False, "saw_no_pager_env": False,
        }

    is_sub = (head in ("wsl", "wsl.exe")) if allow_wsl_only else (allow_subsystem and head in SUBSYSTEM_WRAPPER_NAMES)
    if is_sub:
        j = idx + 1
        chdir_val = None
        while j < n and norm(tokens[j]).startswith("-"):
            fl = norm(tokens[j])
            fl_low = fl.lower()
            j += 1
            if fl_low in ("--", "-e", "--exec"):
                break
            if fl_low.startswith("--cd="):
                chdir_val = fl.split("=", 1)[1]
            elif fl_low in WRAPPER_VALUE_FLAGS["wsl"] and j < n:
                if fl_low == "--cd":
                    chdir_val = tokens[j]
                j += 1
        return {
            "next_idx": j, "wrapper": head_stem, "lookup_only": False,
            "chdir": chdir_val, "used_subsystem": True, "saw_no_pager_env": False,
        }

    if allow_exec and head_stem == "exec":
        j = idx + 1
        while j < n and norm(tokens[j]).startswith("-"):
            fl = norm(tokens[j])
            j += 1
            if fl == "--":
                break
            if fl in WRAPPER_VALUE_FLAGS["exec"] and j < n:
                j += 1
        return {
            "next_idx": j, "wrapper": "exec", "lookup_only": False,
            "chdir": None, "used_subsystem": False, "saw_no_pager_env": False,
        }

    if allow_systemd_run and head_stem == "systemd-run":
        j = idx + 1
        saw_no_pager = False
        while j < n and norm(tokens[j]).startswith("-"):
            fl = norm(tokens[j])
            j += 1
            if fl == "--":
                break
            if re.search(r"(?:^|=)(?:GIT_PAGER|PAGER)=", fl, re.I):
                saw_no_pager = True
            if fl in WRAPPER_VALUE_FLAGS["systemd-run"] and j < n:
                if fl in ("-E", "--setenv") and re.match(r"^(?:GIT_PAGER|PAGER)=", norm(tokens[j]), re.I):
                    saw_no_pager = True
                j += 1
        return {
            "next_idx": j, "wrapper": "systemd-run", "lookup_only": False,
            "chdir": None, "used_subsystem": False, "saw_no_pager_env": saw_no_pager,
        }

    return None


def _tokenize_preserving_ansi_c(segment: str) -> Optional[List[str]]:
    """在含 $'...' ANSI-C 引号时按真实词边界切分并解码词元，防止 shlex.split 误拆单引号。"""
    if "$'" not in segment:
        return None
    out: List[str] = []
    n = len(segment)
    idx = 0
    while idx < n:
        while idx < n and segment[idx] in " \t\r\n":
            idx += 1
        if idx >= n:
            break
        if segment[idx] in ";|&<>()":
            op_end = idx + 1
            if op_end < n and segment[op_end] == segment[idx]:
                op_end += 1
            out.append(segment[idx:op_end])
            idx = op_end
            continue
        w_res = _read_unquoted_shell_word(segment, idx)
        if w_res is None:
            return None
        word, next_idx = w_res
        if word:
            out.append(word)
        idx = next_idx
    return out


def safe_split_tokens(segment: str) -> List[str]:
    ansi_tokens = _tokenize_preserving_ansi_c(segment)
    if ansi_tokens is not None:
        return ansi_tokens
    try:
        tokens = shlex.split(segment, posix=(os.name != "nt"))
    except ValueError:
        tokens = segment.split()
    return [t.strip("\"'") for t in tokens if t.strip("\"'")]


def decode_ansi_c_quotes(text: str, start_idx: int) -> Optional[Tuple[str, int]]:
    """解码 Bash/Zsh ANSI-C $'...' 引号字面量，遇 \0 / \x00 按 C-string argv 语义截断有效载荷。"""
    n = len(text)
    if start_idx + 1 >= n or text[start_idx : start_idx + 2] != "$'":
        return None
    idx = start_idx + 2
    out: List[str] = []
    byte_buf = bytearray()
    nul_seen = False
    simple_escapes = {
        "\\": "\\", "'": "'", '"': '"', "?": "?", "a": "\a", "b": "\b",
        "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
    }

    def _flush_bytes() -> None:
        if byte_buf:
            try:
                out.append(byte_buf.decode("utf-8"))
            except UnicodeDecodeError:
                out.append(byte_buf.decode("latin-1"))
            byte_buf.clear()

    while idx < n:
        ch = text[idx]
        if ch == "'":
            if not nul_seen:
                _flush_bytes()
            return "".join(out), idx + 1
        if ch == "\\" and idx + 1 < n:
            nxt = text[idx + 1]
            if nxt == "x" and idx + 2 < n:
                m_hex = re.match(r"[0-9a-fA-F]{1,2}", text[idx + 2 : idx + 4])
                if m_hex:
                    val = int(m_hex.group(0), 16)
                    if not nul_seen:
                        if val == 0:
                            _flush_bytes()
                            nul_seen = True
                        else:
                            byte_buf.append(val)
                    idx += 2 + len(m_hex.group(0))
                    continue
            if nxt in "01234567":
                m_oct = re.match(r"[0-7]{1,3}", text[idx + 1 : idx + 4])
                if m_oct:
                    val = int(m_oct.group(0), 8) & 0xFF
                    if not nul_seen:
                        if val == 0:
                            _flush_bytes()
                            nul_seen = True
                        else:
                            byte_buf.append(val)
                    idx += 1 + len(m_oct.group(0))
                    continue
            if not nul_seen:
                _flush_bytes()
            if nxt in simple_escapes:
                if not nul_seen:
                    out.append(simple_escapes[nxt])
                idx += 2
                continue
            if nxt in ("u", "U"):
                width = 4 if nxt == "u" else 8
                m_u = re.match(rf"[0-9a-fA-F]{{1,{width}}}", text[idx + 2 : idx + 2 + width])
                if m_u:
                    cp = int(m_u.group(0), 16)
                    if not nul_seen:
                        if cp == 0:
                            nul_seen = True
                        else:
                            out.append("\ufffd" if (cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF) else chr(cp))
                    idx += 2 + len(m_u.group(0))
                    continue
            if nxt == "c" and idx + 2 < n:
                ctrl = ord(text[idx + 2]) & 0x1F
                if not nul_seen:
                    if ctrl == 0:
                        nul_seen = True
                    else:
                        out.append(chr(ctrl))
                idx += 3
                continue
            if not nul_seen:
                if nxt == "\x00":
                    nul_seen = True
                else:
                    out.append("\\" + nxt)
            idx += 2
            continue
        if not nul_seen:
            _flush_bytes()
            if ch == "\x00":
                nul_seen = True
            else:
                out.append(ch)
        idx += 1
    return None


def unquote_shell_word(raw_tok: str) -> str:
    """展开复合拼接的引号/ANSI-C 引号词元（如 '"."/../../outside/a'），保留 Windows 盘符路径反斜杠。"""
    s = raw_tok.strip()
    if not s:
        return ""
    n = len(s)
    idx = 0
    parts: List[str] = []
    while idx < n:
        if s[idx : idx + 2] == "$'":
            ansi = decode_ansi_c_quotes(s, idx)
            if ansi is not None:
                parts.append(ansi[0])
                idx = ansi[1]
                continue
        if s[idx] in ("'", '"'):
            q = s[idx]
            idx += 1
            while idx < n:
                c = s[idx]
                if q == '"' and c == "\\" and idx + 1 < n:
                    nxt = s[idx + 1]
                    if nxt in ('"', "\\", "$", "`"):
                        parts.append(nxt)
                    else:
                        parts.append("\\" + nxt)
                    idx += 2
                    continue
                if q == "'" and c == "'" and idx + 1 < n and s[idx + 1] == "'":
                    parts.append("'")
                    idx += 2
                    continue
                if c == q:
                    idx += 1
                    break
                parts.append(c)
                idx += 1
            continue
        if s[idx] == "\\" and idx + 1 < n and s[idx + 1] in " \t;|&<>()\"'":
            parts.append(s[idx + 1])
            idx += 2
            continue
        parts.append(s[idx])
        idx += 1
    return "".join(parts)


def read_quoted_arg(text: str, start_idx: int) -> Optional[Tuple[str, int, str]]:
    """从 start_idx 读取单引号、双引号或 ANSI-C $'...' 包裹的参数内容，返回 (inner_content, end_idx, quote_char)"""
    n = len(text)
    if start_idx + 1 < n and text[start_idx : start_idx + 2] == "$'":
        ansi = decode_ansi_c_quotes(text, start_idx)
        return (ansi[0], ansi[1], "$'") if ansi is not None else None
    if start_idx >= n or text[start_idx] not in ("'", '"'):
        return None
    q = text[start_idx]
    idx = start_idx + 1
    buf: List[str] = []
    while idx < n:
        ch = text[idx]
        if q == '"':
            if ch == "\\" and idx + 1 < n:
                nxt = text[idx + 1]
                if nxt == "\n":
                    idx += 2
                    continue
                if nxt in ('"', "\\", "$", "`"):
                    buf.append(nxt)
                else:
                    buf.append("\\" + nxt)
                idx += 2
                continue
            if ch == '"':
                return "".join(buf), idx + 1, q
        else:
            # POSIX bash '\''、shlex.quote 生成的 '"'"' 与 PowerShell '' 单引号转义兼容
            if ch == "'" and idx + 4 < n and text[idx : idx + 5] == "'\"'\"'":
                buf.append("'")
                idx += 5
                continue
            if ch == "'" and idx + 3 < n and text[idx : idx + 4] == "'\\''":
                buf.append("'")
                idx += 4
                continue
            if ch == "'" and idx + 1 < n and text[idx + 1] == "'":
                buf.append("'")
                idx += 2
                continue
            if ch == "'":
                return "".join(buf), idx + 1, q
        buf.append(ch)
        idx += 1
    return None


def pos_inside_quotes(text: str, target_pos: int, *, backslash_escape: bool = True) -> bool:
    in_single = False
    in_ansi_single = False
    in_double = False
    idx = 0
    limit = min(target_pos, len(text))
    while idx < limit:
        ch = text[idx]
        if ch == "\\" and (in_ansi_single or (in_double and backslash_escape)) and idx + 1 < limit:
            idx += 2
            continue
        if not backslash_escape and ch == "`" and in_double and idx + 1 < limit:
            idx += 2
            continue
        if (
            backslash_escape
            and ch == "\\"
            and not in_single
            and not in_ansi_single
            and not in_double
            and idx + 1 < len(text)
            and text[idx + 1] in "\"'$\\` \t\r\n;|&<>()#"
        ):
            idx += 2
            continue
        if (
            not in_single
            and not in_ansi_single
            and not in_double
            and ch == "#"
            and (idx == 0 or text[idx - 1] in " \t\r\n;|&({")
        ):
            nl = text.find("\n", idx)
            if nl == -1 or nl > target_pos:
                return True
            idx = nl + 1
            continue
        if not in_single and not in_ansi_single and not in_double and ch == "$" and idx + 1 < limit and text[idx + 1] == "'":
            in_ansi_single = True
            idx += 2
            continue
        if in_single and ch == "'" and idx + 1 < len(text) and text[idx + 1] == "'":
            idx += 2
            continue
        if ch == "'" and in_ansi_single:
            in_ansi_single = False
        elif ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single and not in_ansi_single:
            in_double = not in_double
        idx += 1
    return in_single or in_ansi_single or in_double


_HEREDOC_OP_RE = re.compile(
    r"<<(-?)\s*(?:(['\"])([^'\"\r\n]+)\2|\\([A-Za-z_][A-Za-z0-9_.-]*)|([A-Za-z_][A-Za-z0-9_.-]*))(?=$|[\s;|&)#<>])"
)
_SHELL_HEREDOC_INTERPRETERS = frozenset({
    "bash", "sh", "zsh", "dash", "ksh", "mksh", "ash", "csh", "tcsh",
    "pwsh", "powershell", "cmd", "eval", "source",
})
_SCRIPT_HEREDOC_INTERPRETERS = frozenset({
    "perl", "ruby", "node", "nodejs", "deno", "bun", "lua", "php",
    "julia", "rscript", "osascript", "cscript", "wscript",
    "python", "python3", "py", "awk", "gawk", "mawk", "nawk",
    "tclsh", "expect", "sqlite3", "octave",
})


def _is_script_or_python_heredoc_head(head: str) -> bool:
    return head in _SCRIPT_HEREDOC_INTERPRETERS or bool(re.fullmatch(r"python[0-9.]+", head))


def _line_has_unquoted_pipe_after(line: str, start_pos: int) -> bool:
    """检测 Heredoc 操作符同行后续是否存在未加引号的管道符 `|`（如 `cat << 'EOF' | bash`）。"""
    in_s = in_as = in_d = False
    i = start_pos
    n = len(line)
    while i < n:
        ch = line[i]
        if in_as:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "'":
                in_as = False
            i += 1
            continue
        if in_s:
            if ch == "'":
                in_s = False
            i += 1
            continue
        if in_d:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_d = False
            i += 1
            continue
        if ch == "#" and (i == 0 or line[i - 1] in " \t\r\n;|&({"):
            return False
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "$" and i + 1 < n and line[i + 1] == "'":
            in_as = True
            i += 2
            continue
        if ch == "'":
            in_s = True
            i += 1
            continue
        if ch == '"':
            in_d = True
            i += 1
            continue
        if ch == "|" and (i + 1 >= n or line[i + 1] != "|"):
            return True
        i += 1
    return False


def _clause_receiver_head_before(line: str, hd_pos: int) -> str:
    """提取同一行 `<<` 之前当前子句经去引号与剥离前导包装器后的真实接收命令名（小写去 `.exe`）。"""
    prefix = line[:hd_pos]
    last_sep = -1
    in_s = False
    in_as = False
    in_d = False
    j = 0
    plen = len(prefix)
    while j < plen:
        ch = prefix[j]
        if in_as:
            if ch == "\\" and j + 1 < plen:
                j += 2
                continue
            if ch == "'":
                in_as = False
            j += 1
            continue
        if in_s:
            if ch == "'":
                in_s = False
            j += 1
            continue
        if in_d:
            if ch == "\\" and j + 1 < plen:
                j += 2
                continue
            if ch == '"':
                in_d = False
            j += 1
            continue
        if ch == "$" and j + 1 < plen and prefix[j + 1] == "'":
            in_as = True
            j += 2
            continue
        if ch == "'":
            in_s = True
            j += 1
            continue
        if ch == '"':
            in_d = True
            j += 1
            continue
        if ch == "\\" and j + 1 < plen:
            j += 2
            continue
        if ch in ";&|({":
            last_sep = j
        j += 1
    seg = prefix[last_sep + 1 :].strip()
    if not seg:
        return ""
    tokens = safe_split_tokens(seg)
    k = 0
    while k < len(tokens):
        w = unquote_shell_word(tokens[k])
        wl = w.replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe")
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w):
            k += 1
            continue
        if wl in ("&", "call", "if", "then", "else", "elif", "while", "until", "do", "!"):
            k += 1
            continue
        if wl == "env":
            k += 1
            while k < len(tokens) and (tokens[k].startswith("-") or "=" in tokens[k]):
                fl = tokens[k]
                k += 1
                if fl == "--":
                    break
                if fl in WRAPPER_VALUE_FLAGS["env"] and k < len(tokens):
                    k += 1
            continue
        wrapper = consume_leading_wrapper(
            tokens, k, unquote=unquote_shell_word, allow_subsystem=True,
            allow_wsl_only=False, allow_exec=True, allow_systemd_run=True,
        )
        if wrapper is not None:
            if wrapper["lookup_only"]:
                return ""
            k = wrapper["next_idx"]
            continue
        return wl
    return ""


def _has_heredoc_closing_line(lines: List[str], start_idx: int, delim: str, allow_tabs: bool) -> bool:
    for scan_i in range(start_idx, len(lines)):
        stripped = lines[scan_i].rstrip("\r\n")
        cand = stripped.lstrip("\t") if allow_tabs else stripped
        if cand == delim:
            return True
    return False


def _strip_quoted_heredoc_bodies(cmd_str: str) -> str:
    """将闭合且无后续管道的数据接收 Heredoc 正文剥离；对注释、`$'`、续行空接收端、管道解释器及脚本标准输入严格 Fail-Closed 保留审计可见性。"""
    if "<<" not in cmd_str or "\n" not in cmd_str:
        return cmd_str
    # 先合并引号外行尾反斜杠续行，阻断跨行空接收端绕过
    cmd_joined = re.sub(r"(?<!\\)\\\r?\n", " ", cmd_str)
    lines = cmd_joined.splitlines(keepends=True)
    out_lines: List[str] = []
    idx = 0
    total = len(lines)
    in_sq = False
    in_ansi_sq = False
    in_dq = False
    while idx < total:
        line = lines[idx]
        out_lines.append(line)
        idx += 1
        pending_heredocs: List[Tuple[str, bool, str]] = []
        pos = 0
        ln_len = len(line)
        while pos < ln_len:
            c = line[pos]
            if in_ansi_sq:
                if c == "\\" and pos + 1 < ln_len:
                    pos += 2
                    continue
                if c == "'":
                    in_ansi_sq = False
                pos += 1
                continue
            if in_sq:
                if c == "'":
                    in_sq = False
                pos += 1
                continue
            if in_dq:
                if c == "\\" and pos + 1 < ln_len:
                    pos += 2
                    continue
                if c == '"':
                    in_dq = False
                pos += 1
                continue
            if c == "#" and (pos == 0 or line[pos - 1] in " \t\r\n;|&({"):
                break
            if c == "\\" and pos + 1 < ln_len:
                pos += 2
                continue
            if c == "$" and pos + 1 < ln_len and line[pos + 1] == "'":
                in_ansi_sq = True
                pos += 2
                continue
            if c == "'":
                in_sq = True
                pos += 1
                continue
            if c == '"':
                in_dq = True
                pos += 1
                continue
            if line[pos : pos + 3] == "<<<":
                pos += 3
                continue
            if line[pos : pos + 2] == "<<":
                m_hd = _HEREDOC_OP_RE.match(line, pos)
                if m_hd:
                    q_delim = m_hd.group(3) or m_hd.group(4)
                    allow_tabs = m_hd.group(1) == "-"
                    if q_delim and _has_heredoc_closing_line(lines, idx, q_delim, allow_tabs):
                        recv_head = _clause_receiver_head_before(line, pos)
                        piped_after = _line_has_unquoted_pipe_after(line, m_hd.end())
                        if piped_after or not recv_head or recv_head in _SHELL_HEREDOC_INTERPRETERS:
                            mode = "shell_exec"
                        elif _is_script_or_python_heredoc_head(recv_head):
                            mode = "script_exec"
                        else:
                            mode = "strip"
                        pending_heredocs.append((q_delim, allow_tabs, mode))
                    pos = m_hd.end()
                    continue
            pos += 1
        for delim, allow_tabs, mode in pending_heredocs:
            emitted_script_marker = False
            while idx < total:
                body_line = lines[idx]
                idx += 1
                stripped = body_line.rstrip("\r\n")
                cand = stripped.lstrip("\t") if allow_tabs else stripped
                if cand == delim:
                    break
                if mode == "shell_exec":
                    out_lines.append(body_line)
                elif mode == "script_exec" and not emitted_script_marker:
                    out_lines.append("__UGUARD_STDIN_SCRIPT_BODY__\n")
                    emitted_script_marker = True
    return "".join(out_lines)


def split_shell_clauses(cmd_str: str, *, backslash_escape: bool = True) -> List[str]:
    """切分引号外的命令分组，保留命令替换和函数调用中的内嵌括号。"""
    cmd_str = _strip_quoted_heredoc_bodies(cmd_str)
    clauses: List[str] = []
    buf: List[str] = []
    quote_ch: Optional[str] = None
    embedded_parens = 0
    embedded_braces = 0
    i = 0
    n = len(cmd_str)
    while i < n:
        ch = cmd_str[i]
        if quote_ch:
            if quote_ch == "'" and ch == "'" and i + 1 < n and cmd_str[i + 1] == "'":
                buf.extend(("'", "'"))
                i += 2
                continue
            buf.append(ch)
            if ch == "\\" and (quote_ch == "$'" or (quote_ch == '"' and backslash_escape)) and i + 1 < n:
                buf.append(cmd_str[i + 1])
                i += 2
                continue
            if not backslash_escape and ch == "`" and quote_ch == '"' and i + 1 < n:
                buf.append(cmd_str[i + 1])
                i += 2
                continue
            if ch == ("'" if quote_ch == "$'" else quote_ch):
                quote_ch = None
            i += 1
            continue

        if ch == "$" and i + 1 < n and cmd_str[i + 1] == "'":
            quote_ch = "$'"
            buf.extend(("$", "'"))
            i += 2
            continue

        if ch == "$" and i + 1 < n and cmd_str[i + 1] == "{":
            embedded_braces += 1
            buf.extend(("$", "{"))
            i += 2
            continue

        if ch in ("'", '"'):
            quote_ch = ch
            buf.append(ch)
            i += 1
            continue

        if backslash_escape and ch == "\\" and i + 1 < n:
            if cmd_str[i + 1] == "\r" and i + 2 < n and cmd_str[i + 2] == "\n":
                buf.append(" ")
                i += 3
                continue
            if cmd_str[i + 1] == "\n":
                buf.append(" ")
                i += 2
                continue
            if cmd_str[i + 1] in ";&|{}()\"'#":
                buf.extend((ch, cmd_str[i + 1]))
                i += 2
                continue

        if not embedded_braces and ch == "#" and (i == 0 or cmd_str[i - 1] in " \t\r\n;|&({"):
            nl = cmd_str.find("\n", i)
            if nl == -1:
                break
            i = nl
            continue

        if embedded_braces:
            if ch == "{":
                embedded_braces += 1
            elif ch == "}":
                embedded_braces -= 1
            buf.append(ch)
            i += 1
            continue

        if ch == "(":
            previous = buf[-1] if buf else ""
            # %(refname) 等 Git 格式占位符也属于当前参数。
            if embedded_parens or (previous and (previous.isalnum() or previous in "$<>_:%")):
                embedded_parens += 1
                buf.append(ch)
            else:
                seg = "".join(buf).strip()
                if seg:
                    clauses.append(seg)
                buf = []
            i += 1
            continue

        if ch == ")" and embedded_parens:
            embedded_parens -= 1
            buf.append(ch)
            i += 1
            continue

        if embedded_parens:
            buf.append(ch)
            i += 1
            continue

        if ch in ("\n", ";", "{", "}", ")"):
            seg = "".join(buf).strip()
            if seg:
                clauses.append(seg)
            buf = []
            i += 1
            continue

        if ch in ("&", "|"):
            if i + 1 < n and cmd_str[i + 1] == ch:
                seg = "".join(buf).strip()
                if seg:
                    clauses.append(seg)
                buf = []
                i += 2
                continue
            if ch == "|" or (ch == "&" and (i == 0 or cmd_str[i - 1] not in "><")):
                seg = "".join(buf).strip()
                if seg:
                    clauses.append(seg)
                buf = []
                i += 1
                continue

        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        clauses.append(tail)
    return clauses


def join_powershell_line_continuations(cmd_str: str) -> str:
    """安全合并 PowerShell 引号外行尾反引号续行（` + 可选空白 + 换行）。

    仅当引号外所有反引号均严格处于同行非空内容之后的行尾续行位置时才合并，
    避免吞掉 POSIX 多行反引号命令替换（例如 `echo `\nrm -rf /outside\n``）。
    """
    if "`" not in cmd_str or ("\n" not in cmd_str and "\r" not in cmd_str):
        return cmd_str
    spans: List[Tuple[int, int]] = []
    quote_ch: Optional[str] = None
    line_has_non_ws = False
    i = 0
    n = len(cmd_str)
    while i < n:
        ch = cmd_str[i]
        if quote_ch:
            if quote_ch == "'" and ch == "'" and i + 1 < n and cmd_str[i + 1] == "'":
                i += 2
                continue
            if ch == "\\" and quote_ch == "$'" and i + 1 < n:
                i += 2
                continue
            if ch == "`" and quote_ch == '"' and i + 1 < n:
                i += 2
                continue
            if ch == ("'" if quote_ch == "$'" else quote_ch):
                quote_ch = None
            if ch in ("\n", "\r"):
                line_has_non_ws = False
            else:
                line_has_non_ws = True
            i += 1
            continue
        if ch == "$" and i + 1 < n and cmd_str[i + 1] == "'":
            quote_ch = "$'"
            line_has_non_ws = True
            i += 2
            continue
        if ch in ("'", '"'):
            quote_ch = ch
            line_has_non_ws = True
            i += 1
            continue
        if ch == "#" and (i == 0 or cmd_str[i - 1] in " \t\r\n;|&({"):
            nl = cmd_str.find("\n", i)
            if nl == -1:
                break
            line_has_non_ws = False
            i = nl + 1
            continue
        if ch == "`":
            j = i + 1
            while j < n and cmd_str[j] in " \t":
                j += 1
            if line_has_non_ws and j < n and cmd_str[j] in ("\r", "\n"):
                end_j = j + 2 if (cmd_str[j] == "\r" and j + 1 < n and cmd_str[j + 1] == "\n") else j + 1
                spans.append((i, end_j))
                line_has_non_ws = False
                i = end_j
                continue
            # 存在非行尾续行的反引号（如 POSIX 命令替换或 PowerShell 字符转义），保守不合并。
            return cmd_str
        if ch in ("\n", "\r"):
            line_has_non_ws = False
        elif ch not in " \t":
            line_has_non_ws = True
        i += 1
    if not spans:
        return cmd_str
    parts: List[str] = []
    pos = 0
    for start, end in spans:
        parts.append(cmd_str[pos:start])
        parts.append(" ")
        pos = end
    parts.append(cmd_str[pos:])
    return "".join(parts)


def strip_quoted_segments(clause: str, *, backslash_escape: bool = True) -> str:
    """屏蔽引号（含 ANSI-C $'...'）内字符串文本并保持等长偏移，防止引号内 `>` 触发重定向误判"""
    out: List[str] = []
    quote_ch: Optional[str] = None
    i = 0
    n = len(clause)
    while i < n:
        ch = clause[i]
        if quote_ch:
            if quote_ch == "'" and ch == "'" and i + 1 < n and clause[i + 1] == "'":
                out.append("  ")
                i += 2
                continue
            if ch == "\\" and (quote_ch == "$'" or (quote_ch == '"' and backslash_escape)) and i + 1 < n:
                out.append("  ")
                i += 2
                continue
            if not backslash_escape and ch == "`" and quote_ch == '"' and i + 1 < n:
                out.append("  ")
                i += 2
                continue
            if ch == ("'" if quote_ch == "$'" else quote_ch):
                quote_ch = None
            out.append(" ")
            i += 1
            continue
        if ch == "$" and i + 1 < n and clause[i + 1] == "'":
            quote_ch = "$'"
            out.append("  ")
            i += 2
            continue
        if backslash_escape and ch == "\\" and i + 1 < n and clause[i + 1] in ("'", '"', "$", "\\", ">", "<", "#"):
            out.append("  ")
            i += 2
            continue
        if ch == "#" and (i == 0 or clause[i - 1] in " \t\r\n;|&({"):
            nl = clause.find("\n", i)
            end = n if nl == -1 else nl
            out.append(" " * (end - i))
            i = end
            continue
        if ch in ("'", '"'):
            quote_ch = ch
            out.append(" ")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def extract_cmd_substitutions(clause: str, *, backslash_escape: bool = True) -> List[str]:
    """提取非单引号区间的 $(...)、${ cmd; }、成对反引号及非引号区间的 <(...) / >(...) 进程替换表达式"""
    clause = _strip_quoted_heredoc_bodies(clause)
    subs: List[str] = []
    in_single = False
    in_ansi_single = False
    in_double = False
    i = 0
    n = len(clause)
    while i < n:
        ch = clause[i]
        if backslash_escape and ch == "\\" and not in_single and i + 1 < n:
            i += 2
            continue
        if not backslash_escape and ch == "`" and in_double and i + 1 < n:
            i += 2
            continue
        if not in_single and not in_ansi_single and not in_double and ch == "#" and (i == 0 or clause[i - 1] in " \t\r\n;|&({"):
            nl = clause.find("\n", i)
            if nl == -1:
                break
            i = nl + 1
            continue
        if not in_single and not in_ansi_single and not in_double and ch == "$" and i + 1 < n and clause[i + 1] == "'":
            in_ansi_single = True
            i += 2
            continue
        if in_single and ch == "'" and i + 1 < n and clause[i + 1] == "'":
            i += 2
            continue
        if ch == "'" and in_ansi_single:
            in_ansi_single = False
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            i += 1
            continue
        if ch == '"' and not in_single and not in_ansi_single:
            in_double = not in_double
            i += 1
            continue
        if not in_single and not in_ansi_single:
            # Bash 5.3+ / mksh 非派生命令替换: ${ cmd; } 或 ${|cmd;}
            if ch == "$" and i + 2 < n and clause[i + 1] == "{" and clause[i + 2] in (" ", "\t", "\n", "|"):
                b_depth = 1
                j = i + 2
                s_q = a_q = d_q = False
                while j < n and b_depth > 0:
                    c2 = clause[j]
                    if backslash_escape and c2 == "\\" and not s_q and j + 1 < n:
                        j += 2
                        continue
                    if not s_q and not a_q and not d_q and c2 == "$" and j + 1 < n and clause[j + 1] == "'":
                        a_q = True
                        j += 2
                        continue
                    if c2 == "'" and a_q:
                        a_q = False
                    elif c2 == "'" and not d_q:
                        s_q = not s_q
                    elif c2 == '"' and not s_q and not a_q:
                        d_q = not d_q
                    elif not s_q and not a_q and not d_q:
                        if c2 == "#" and (j == i + 2 or clause[j - 1] in " \t\r\n;|&({"):
                            nl2 = clause.find("\n", j)
                            if nl2 == -1:
                                j = n
                                break
                            j = nl2 + 1
                            continue
                        if c2 == "{":
                            b_depth += 1
                        elif c2 == "}":
                            b_depth -= 1
                    j += 1
                if b_depth == 0:
                    inner_nf = clause[i + 2 : j - 1].lstrip("|").strip()
                    if inner_nf:
                        subs.append(inner_nf)
                    i = j
                    continue
            # POSIX XCU §2.6.3 算术展开消歧：仅当内层首个匹配的 ')' 后紧邻第二个 ')' 时才属于 $(( expr ))，
            # 否则（如 $((echo a); rm -rf /outside)）必须回退按外层 $( ... ) 命令替换提取！
            if ch == "$" and i + 2 < n and clause[i + 1 : i + 3] == "((":
                inner_parens = 0
                j = i + 3
                s_q = a_q = d_q = False
                is_true_arith = False
                arith_end = -1
                while j < n:
                    c2 = clause[j]
                    if backslash_escape and c2 == "\\" and not s_q and j + 1 < n:
                        j += 2
                        continue
                    if not s_q and not a_q and not d_q and c2 == "$" and j + 1 < n and clause[j + 1] == "'":
                        a_q = True
                        j += 2
                        continue
                    if c2 == "'" and a_q:
                        a_q = False
                    elif c2 == "'" and not d_q:
                        s_q = not s_q
                    elif c2 == '"' and not s_q and not a_q:
                        d_q = not d_q
                    elif not s_q and not a_q and not d_q:
                        if c2 == "(":
                            inner_parens += 1
                        elif c2 == ")":
                            if inner_parens > 0:
                                inner_parens -= 1
                            else:
                                if j + 1 < n and clause[j + 1] == ")":
                                    is_true_arith = True
                                    arith_end = j + 2
                                break
                    j += 1
                if is_true_arith and arith_end > i + 3:
                    arith_inner = clause[i + 3 : arith_end - 2]
                    if "$(" in arith_inner or "`" in arith_inner or "${" in arith_inner:
                        subs.extend(extract_cmd_substitutions(arith_inner, backslash_escape=backslash_escape))
                    i = arith_end
                    continue
            is_cmd_sub = ch == "$" and i + 1 < n and clause[i + 1] == "("
            is_proc_sub = not in_double and ch in ("<", ">", "=") and i + 1 < n and clause[i + 1] == "("
            if is_cmd_sub or is_proc_sub:
                depth = 1
                j = i + 2
                s_q = False
                a_q = False
                d_q = False
                while j < n and depth > 0:
                    c2 = clause[j]
                    if backslash_escape and c2 == "\\" and not s_q and j + 1 < n:
                        j += 2
                        continue
                    if not backslash_escape and c2 == "`" and d_q and j + 1 < n:
                        j += 2
                        continue
                    if s_q and c2 == "'" and j + 1 < n and clause[j + 1] == "'":
                        j += 2
                        continue
                    if not s_q and not a_q and not d_q and c2 == "#" and (j == i + 2 or clause[j - 1] in " \t\r\n;|&({"):
                        nl = clause.find("\n", j)
                        if nl == -1:
                            j = n
                            break
                        j = nl + 1
                        continue
                    if not s_q and not a_q and not d_q and c2 == "$" and j + 1 < n and clause[j + 1] == "'":
                        a_q = True
                        j += 2
                        continue
                    if c2 == "'" and a_q:
                        a_q = False
                    elif c2 == "'" and not d_q:
                        s_q = not s_q
                    elif c2 == '"' and not s_q and not a_q:
                        d_q = not d_q
                    elif not s_q and not a_q and not d_q:
                        if c2 == "(":
                            depth += 1
                        elif c2 == ")":
                            depth -= 1
                    j += 1
                if depth == 0:
                    inner = clause[i + 2 : j - 1].strip()
                    if inner:
                        subs.append(inner)
                    i = j
                    continue
            if ch == "`" and i + 1 < n:
                j = i + 1
                bt_chars: List[str] = []
                closed_bt = False
                while j < n:
                    c2 = clause[j]
                    if c2 == "\\" and j + 1 < n:
                        nxt = clause[j + 1]
                        if nxt in ("`", "\\", "$"):
                            bt_chars.append(nxt)
                        elif in_double and nxt == '"':
                            bt_chars.append('"')
                        elif nxt == "\n":
                            pass
                        else:
                            bt_chars.append("\\" + nxt)
                        j += 2
                        continue
                    if c2 == "`":
                        closed_bt = True
                        j += 1
                        break
                    bt_chars.append(c2)
                    j += 1
                if closed_bt:
                    inner = "".join(bt_chars).strip()
                    if inner and inner not in ("r", "n", "t", "0"):
                        subs.append(inner)
                    i = j
                    continue
        i += 1
    return subs


READONLY_GIT_SUBCOMMANDS = frozenset({
    "status", "log", "show", "diff", "rev-parse", "ls-files",
    "cat-file", "grep", "blame", "describe", "shortlog", "reflog",
})


INVALID_ENCODED_COMMAND = "\x00__INVALID_ENCODED_COMMAND__"


_SHELL_BIN_PREFIX_RE = r"""(?:"[^"\r\n]*[\\/]|'[^'\r\n]*[\\/]|[^\s"';|&()]+[\\/]|["'])?"""


def _read_unquoted_shell_word(text: str, start_idx: int) -> Optional[Tuple[str, int]]:
    """读取首个非空白 Shell 词元（兼容拼接引号与反斜杠转义），返回 (unquoted_word, end_idx)。"""
    n = len(text)
    idx = start_idx
    while idx < n and text[idx] in " \t":
        idx += 1
    if idx >= n or text[idx] in "\r\n;|&<>()":
        return None
    word_start = idx
    while idx < n and text[idx] not in " \t\r\n;|&<>()":
        if text[idx : idx + 2] == "$'":
            ansi = decode_ansi_c_quotes(text, idx)
            if ansi is None:
                return None
            idx = ansi[1]
            continue
        if text[idx] in ("'", '"'):
            q = read_quoted_arg(text, idx)
            if q is None:
                return None
            idx = q[1]
            continue
        if text[idx] == "\\" and idx + 1 < n:
            idx += 2
            continue
        idx += 1
    if idx <= word_start:
        return None
    return unquote_shell_word(text[word_start:idx]), idx


_POSITIONAL_PARAM_REF_RE = re.compile(r"\$(?:[0-9@*]|\{[0-9@*][^}]*\}|argv\b)", re.IGNORECASE)


_POSIX_SHELL_NAMES = ("bash", "sh", "zsh", "dash", "ksh", "mksh", "ash")
_ALL_SHELL_WRAPPER_NAMES = (*_POSIX_SHELL_NAMES, "pwsh", "powershell", "cmd", "wsl", "eval", "exec", "env", "command")
_SAFE_UNQUOTED_WRAPPER_TOKEN_RE = re.compile(r"^[A-Za-z0-9_./:+=-]+$")


def _normalize_leading_ansi_command(cmd: str) -> str:
    """归一化前导壳命令与选项词中的拼接引号、反斜杠转义及 $'...'（防 'ba'sh / b\ash / bash $'-c' 绕过拆壳）。"""
    if not any(ch in cmd for ch in ("'", '"', "\\")):
        return cmd
    out_parts: List[str] = []
    idx = 0
    n = len(cmd)
    seen_shell = False
    for _ in range(12):
        ws_start = idx
        while idx < n and cmd[idx] in " \t":
            idx += 1
        out_parts.append(cmd[ws_start:idx])
        if idx >= n:
            break
        if cmd[idx] == "&" and idx + 1 < n and cmd[idx + 1] in " \t":
            out_parts.append("&")
            idx += 1
            continue
        w = _read_unquoted_shell_word(cmd, idx)
        if w is None:
            break
        unq, end_idx = w
        raw_seg = cmd[idx:end_idx]
        idx = end_idx
        if re.match(r"^[A-Za-z_]\w*=", unq):
            out_parts.append(raw_seg)
            continue
        base_low = Path(unq.replace("\\", "/")).name.lower().removesuffix(".exe")
        if not seen_shell:
            if base_low in _ALL_SHELL_WRAPPER_NAMES and _SAFE_UNQUOTED_WRAPPER_TOKEN_RE.fullmatch(unq):
                out_parts.append(unq)
                if base_low in (*_POSIX_SHELL_NAMES, "pwsh", "powershell", "cmd"):
                    seen_shell = True
                continue
            out_parts.append(raw_seg)
            break
        # 已定位壳解释器后，继续归一化其开关词（如 $'-c'、"-"c、'/c'），直至命中首个脚本参数即停止
        if (unq.startswith(("-", "+")) or (base_low.startswith("/") and len(unq) <= 4)) and _SAFE_UNQUOTED_WRAPPER_TOKEN_RE.fullmatch(unq):
            out_parts.append(unq)
            low_fl = unq.lower()
            if (
                re.fullmatch(r"-[a-z]*c", low_fl)
                or low_fl in ("/c", "/k", "-ec", "-enc")
                or low_fl.startswith(("-c", "-enc"))
            ):
                out_parts.append(cmd[idx:])
                return "".join(out_parts)
            continue
        out_parts.append(raw_seg)
        break
    out_parts.append(cmd[idx:])
    return "".join(out_parts)


def unwrap_shell_script(cmd: str) -> Optional[Tuple[str, str]]:
    """提取壳包装的内层脚本及外层同子句尾随部分（重定向或位置参数），返回 (inner_script, outer_tail)。"""
    cmd = _normalize_leading_ansi_command(cmd)
    lead_prefix = (
        r"^\s*(?:&\s+)?(?:[A-Za-z_]\w*=\S+\s+)*"
        r"(?:(?:eval|exec)\b(?:\s+(?:-[cl]|-a\s+\S+|--))*\s+)*"
        rf"""(?:{_SHELL_BIN_PREFIX_RE}wsl(?:\.exe)?["']?\b(?:\s+(?:-(?:d|u)|--(?:distribution|user|cd))\s+(?:"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|\S+)|\s+(?:--|-e|--exec|-[A-Za-z]+))*\s+)?"""
    )
    _ps_enc_sw = r"(?:ec|e(?:n(?:c(?:o(?:d(?:e(?:d(?:c(?:o(?:m(?:m(?:a(?:n(?:d)?)?)?)?)?)?)?)?)?)?)?)?)?)"
    _ps_cmd_sw = r"c(?:o(?:m(?:m(?:a(?:n(?:d)?)?)?)?)?)?"
    m_enc = re.match(
        lead_prefix
        + rf"""{_SHELL_BIN_PREFIX_RE}(?:pwsh(?:\.exe)?|powershell(?:\.exe)?)\b["']?"""
        + rf"(?:\s+(?:-(?:ExecutionPolicy|ep|WindowStyle|w|InputFormat|OutputFormat|ConfigurationName|WorkingDirectory|Version|v)\s+\S+|-(?!{_ps_enc_sw}\b)[A-Za-z]+))*"
        + rf"""\s+["']?-{_ps_enc_sw}["']?(?:\s+|$)""",
        cmd,
        re.IGNORECASE,
    )
    if m_enc:
        rest = cmd[m_enc.end() :].strip()
        if not rest:
            return INVALID_ENCODED_COMMAND, ""
        if rest[0] in ("'", '"') or rest.startswith("$'"):
            q_enc = read_quoted_arg(rest, 0)
            if not q_enc:
                return INVALID_ENCODED_COMMAND, ""
            raw_b64_seg = rest[: q_enc[1]]
            b64_raw = q_enc[0].strip()
            enc_tail = rest[q_enc[1] :].strip()
        else:
            m_b64 = re.match(r"^([^\s;|&<>()]+)(.*)$", rest, re.DOTALL)
            if not m_b64:
                return INVALID_ENCODED_COMMAND, ""
            raw_b64_seg = m_b64.group(1)
            b64_raw = raw_b64_seg.strip()
            enc_tail = m_b64.group(2).strip()
        if enc_tail:
            if enc_tail.startswith((";", "|")) or (enc_tail.startswith("&") and not enc_tail.startswith("&>")):
                return None
            if len(split_shell_clauses("true " + enc_tail)) > 1:
                return None
        if (
            not b64_raw
            or "$" in b64_raw
            or (not raw_b64_seg.startswith("'") and "$" in raw_b64_seg)
            or re.search(r"%[A-Za-z_][A-Za-z_0-9]*%", b64_raw)
        ):
            return INVALID_ENCODED_COMMAND, ""
        try:
            raw_bytes = base64.b64decode(b64_raw, validate=True)
            if not raw_bytes or len(raw_bytes) % 2 != 0:
                return INVALID_ENCODED_COMMAND, ""
            decoded = raw_bytes.decode("utf-16-le")
            if not decoded.strip() or "\x00" in decoded:
                return INVALID_ENCODED_COMMAND, ""
            return decoded, enc_tail
        except (binascii.Error, ValueError, UnicodeDecodeError):
            return INVALID_ENCODED_COMMAND, ""

    _posix_sh_opts = r"(?:\s+(?:--[a-z-]+\b|[+-][oO]\s+\S+|-[A-Za-z]*[oO]\b\s+\S+|-(?![A-Za-z]*c\b)[A-Za-z]+|\+[A-Za-z]+))*"
    _ps_sh_opts = (
        rf"(?:\s+(?:-(?:ExecutionPolicy|ep|WindowStyle|w|InputFormat|OutputFormat|ConfigurationName|WorkingDirectory|Version|v)\s+\S+"
        rf"|-(?!(?:[A-Za-z]*c|{_ps_cmd_sw})\b)[A-Za-z]+))*"
    )
    _cmd_sh_opts = r"(?:\s+/(?![ck]\b)[A-Za-z](?::[A-Za-z]+)?)*"
    m = re.match(
        lead_prefix
        + rf"""{_SHELL_BIN_PREFIX_RE}(?:"""
        + rf"""(?P<sh_posix>bash|sh|zsh|dash|ksh|mksh|ash)\b["']?{_posix_sh_opts}\s+(?P<sw_posix>["']?-[A-Za-z]*c["']?)"""
        + rf"""|(?P<sh_ps>pwsh(?:\.exe)?|powershell(?:\.exe)?)\b["']?{_ps_sh_opts}\s+(?P<sw_ps>["']?-(?:{_ps_cmd_sw})["']?)"""
        + rf"""|(?P<sh_cmd>cmd(?:\.exe)?)\b["']?{_cmd_sh_opts}\s+(?P<sw_cmd>["']?/[ck]["']?)"""
        + r""")\s+""",
        cmd,
        re.IGNORECASE,
    )
    if not m:
        return None
    sh_raw = m.group("sh_posix") or m.group("sh_ps") or m.group("sh_cmd") or ""
    sw_raw = m.group("sw_posix") or m.group("sw_ps") or m.group("sw_cmd") or ""
    sh_low = sh_raw.lower().removesuffix(".exe")
    sw_low = sw_raw.strip("\"'").lower()
    if sh_low in _POSIX_SHELL_NAMES and not re.fullmatch(r"-[a-z]*c", sw_low):
        return None
    if sh_low in ("pwsh", "powershell") and not (sw_low.startswith("-c") and "-command".startswith(sw_low)):
        return None
    if sh_low == "cmd" and sw_low not in ("/c", "/k"):
        return None

    arg_idx = m.end()
    while arg_idx < len(cmd) and cmd[arg_idx] in " \t":
        arg_idx += 1
    if arg_idx >= len(cmd):
        return None

    q_res = read_quoted_arg(cmd, arg_idx)
    if q_res is None:
        if sh_low in ("pwsh", "powershell", "cmd"):
            rest = cmd[arg_idx:].strip()
            return (rest, "") if rest else None
        word_res = _read_unquoted_shell_word(cmd, arg_idx)
        if word_res is None:
            return None
        first_word, end_w = word_res
        tail = cmd[end_w:].strip()
        if tail:
            if tail.startswith((";", "|")) or (tail.startswith("&") and not tail.startswith("&>")):
                return None
            if len(split_shell_clauses("true " + tail)) > 1:
                return None
        return (first_word, tail) if first_word else None

    inner_parts = [q_res[0]]
    end_q = q_res[1]
    while end_q < len(cmd) and cmd[end_q] not in " \t\r\n;|&<>()":
        nxt_q = read_quoted_arg(cmd, end_q)
        if nxt_q is not None:
            inner_parts.append(nxt_q[0])
            end_q = nxt_q[1]
            continue
        if cmd[end_q] == "\\" and end_q + 1 < len(cmd):
            inner_parts.append(cmd[end_q + 1])
            end_q += 2
            continue
        inner_parts.append(cmd[end_q])
        end_q += 1
    tail = cmd[end_q:].strip()
    if tail:
        if tail.startswith((";", "|")) or (tail.startswith("&") and not tail.startswith("&>")):
            return None
        if len(split_shell_clauses("true " + tail)) > 1:
            return None
    return "".join(inner_parts), tail


def _combine_unwrapped_with_tail(inner: str, outer_tail: str) -> str:
    """当外层携带重定向或位置参数（$0/$@/$1 走私）时将其拼入内层递归检查串。"""
    tail = (outer_tail or "").strip()
    if not tail:
        return inner
    if _POSITIONAL_PARAM_REF_RE.search(inner):
        tail_tokens = safe_split_tokens(tail)
        extra_clauses = [tail]
        if len(tail_tokens) >= 2:
            extra_clauses.append(" ".join(shlex.quote(t) for t in tail_tokens[1:]))
        return inner + "\n" + "\n".join(extra_clauses)
    return inner + " " + tail


def peel_shell_command(
    clause: str, *, respect_pager: bool = False, stop_at_timeout: bool = False,
) -> Tuple[List[str], Optional[str]]:
    """剥离命令前缀，返回可检查的参数列表或需要递归检查的内层脚本。"""
    pair = unwrap_shell_script(clause)
    if pair and pair[0]:
        if pair[0] == INVALID_ENCODED_COMMAND:
            return [INVALID_ENCODED_COMMAND], None
        return [], _combine_unwrapped_with_tail(pair[0], pair[1])

    tokens = safe_split_tokens(clause)
    index = 0
    while index < len(tokens):
        token = unquote_shell_word(tokens[index])
        head = Path(token.replace(chr(92), "/")).name.lower().removesuffix(".exe")
        if re.match(r"^[A-Za-z_]\w*=", token):
            if respect_pager and token.split("=", 1)[0].upper() in ("GIT_PAGER", "PAGER"):
                return [], None
            index += 1
            continue
        if head in ("&", "call", "if", "then", "else", "elif", "while", "until", "do", "!"):
            index += 1
            continue
        if stop_at_timeout and head == "timeout":
            return [], None
        if head == "eval":
            rest_eval = tokens[index + 1 :]
            if rest_eval and rest_eval[0] == "--":
                rest_eval = rest_eval[1:]
            return ([], " ".join(rest_eval)) if rest_eval else ([], None)
        if head in (*_POSIX_SHELL_NAMES, "pwsh", "powershell", "cmd"):
            shell_tokens = [unquote_shell_word(tokens[index])] + list(tokens[index + 1 :])
            pair = unwrap_shell_script(" ".join(shlex.quote(t) for t in shell_tokens))
            if pair and pair[0]:
                if pair[0] == INVALID_ENCODED_COMMAND:
                    return [INVALID_ENCODED_COMMAND], None
                return [], _combine_unwrapped_with_tail(pair[0], pair[1])
            marker = re.search(
                r"\b(?:(?:ba|z|da|mk|k|a)?sh|pwsh|powershell)(?:\.exe)?\s+(?:-(?!ec\b)[A-Za-z]*c|-command)\s+",
                clause,
                re.I,
            )
            if marker:
                return [], unquote_shell_word(clause[marker.end():].strip())
            flags = ("/c", "/k") if head == "cmd" else ("-command",)
            for flag_index, flag in enumerate(shell_tokens[1:], 1):
                low = flag.lower()
                if low in ("-ec", "-enc") or low.startswith("-encoded"):
                    return [INVALID_ENCODED_COMMAND], None
                if low in flags or (head not in ("cmd", "pwsh", "powershell") and re.fullmatch(r"-[a-z]*c", low)):
                    return [], " ".join(shell_tokens[flag_index + 1:])
            return shell_tokens, None
        if head == "env":
            index += 1
            while index < len(tokens) and (tokens[index].startswith("-") or "=" in tokens[index]):
                flag = tokens[index]
                index += 1
                if flag == "--":
                    break
                if respect_pager and re.search(r"(?:^|=)(?:GIT_PAGER|PAGER)=", flag, re.I):
                    return [], None
                if flag in WRAPPER_VALUE_FLAGS["env"] and index < len(tokens):
                    index += 1
            continue
        wrapper = consume_leading_wrapper(
            tokens, index, unquote=unquote_shell_word, allow_subsystem=False,
            allow_wsl_only=True, allow_exec=True, allow_systemd_run=True,
        )
        if wrapper is None:
            return tokens[index:], None
        if wrapper["lookup_only"] or (respect_pager and wrapper["saw_no_pager_env"]):
            return [], None
        index = wrapper["next_idx"]
    return [], None


_SAFE_GIT_CONFIG_EXACT = frozenset({
    "core.quotepath", "core.abbrev", "core.autocrlf", "core.safecrlf", "core.filemode",
    "core.precomposeunicode", "core.protectntfs", "core.trustctime",
    "diff.algorithm", "diff.renames", "diff.mnemonicprefix", "diff.noprefix", "diff.submodule",
    "diff.colorwords", "diff.compactionheuristic", "diff.indentheuristic", "diff.wsErrorHighlight".lower(),
    "fetch.parallel", "gc.auto",
})
_SAFE_GIT_CONFIG_PREFIXES = ("color.", "log.", "i18n.", "status.", "advice.")


_SAFE_NONEXEC_PAGER_VALUES = frozenset({"", "cat", "false", "off", "0", "none"})


def _is_safe_readonly_git_config(raw_kv: str) -> bool:
    """严格白名单校验 git -c <key>=<val>，阻断 textconv / gpg.program / core.editor 及任意外部 pager 命令。"""
    text = str(raw_kv or "")
    if "=" not in text:
        return False
    cfg_k, cfg_v = text.split("=", 1)
    cfg_k = cfg_k.strip().lower()
    cfg_v_clean = cfg_v.strip().strip("\"'").lower()
    if not cfg_k:
        return False
    if cfg_k == "core.pager" or cfg_k.startswith("pager."):
        return cfg_v_clean in _SAFE_NONEXEC_PAGER_VALUES
    if cfg_k in _SAFE_GIT_CONFIG_EXACT:
        return True
    return cfg_k.startswith(_SAFE_GIT_CONFIG_PREFIXES)


def parse_readonly_git_prefix(tokens: List[str]) -> Tuple[bool, Optional[str], List[str]]:
    """
    检查参数序列是否为纯只读 git 子命令前缀：
    返回 (is_readonly_git, explicit_git_cwd, remaining_subcommand_args)。
    """
    if not tokens:
        return False, None, []
    head = tokens[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    if head.endswith(".exe"):
        head = head[:-4]
    if head != "git":
        return False, None, []
    idx = 1
    git_cwd: Optional[str] = None
    subcmd = ""
    while idx < len(tokens):
        tok = tokens[idx]
        low = tok.lower()
        if tok in ("-P", "--no-pager", "--no-optional-locks", "--bare"):
            idx += 1
            continue
        if tok == "-C":
            if idx + 1 >= len(tokens) or not tokens[idx + 1]:
                return False, None, []
            git_cwd = os.path.join(git_cwd, tokens[idx + 1]) if git_cwd else tokens[idx + 1]
            idx += 2
            continue
        if tok.startswith("-C") and len(tok) > 2:
            git_cwd = os.path.join(git_cwd, tok[2:]) if git_cwd else tok[2:]
            idx += 1
            continue
        if tok in ("-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"):
            if idx + 1 >= len(tokens):
                return False, None, []
            if tok == "-c":
                if not _is_safe_readonly_git_config(tokens[idx + 1]):
                    return False, None, []
            else:
                return False, None, []
            idx += 2
            continue
        if low.startswith(("--git-dir=", "--work-tree=", "-c")):
            if low.startswith("-c") and len(tok) > 2:
                if not _is_safe_readonly_git_config(tok[2:]):
                    return False, None, []
                idx += 1
                continue
            return False, None, []
        if tok.startswith("-"):
            return False, None, []
        subcmd = low
        idx += 1
        break
    if subcmd not in READONLY_GIT_SUBCOMMANDS:
        return False, git_cwd, []
    rest = tokens[idx:]
    if subcmd == "reflog":
        first_pos = next((a.lower() for a in rest if a and not a.startswith("-")), "show")
        if first_pos not in ("show", "exists") or any(
            a.lower() in ("--updateref", "--rewrite", "--stale-fix", "--all") and first_pos != "show"
            for a in rest
        ):
            return False, git_cwd, rest
    for arg in rest:
        al = arg.lower()
        if al == "--output" or al.startswith("--output=") or (subcmd not in ("ls-files", "grep") and (arg == "-o" or (arg.startswith("-o") and not arg.startswith("--")))):
            return False, git_cwd, rest
        if al.startswith("--ext-diff") or al in ("--textconv", "--filters"):
            return False, git_cwd, rest
        if subcmd == "grep" and (
            (arg.startswith("-") and not arg.startswith("--") and "O" in arg[1:])
            or al == "--open-files-in-pager"
            or al.startswith("--open-files-in-pager=")
        ):
            return False, git_cwd, rest
    return True, git_cwd, rest


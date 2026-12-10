# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_axiom_lib.lean_gate - 零依赖纯核 Lean 4 静态预检（失败即短路）+ 真内核 KernelAudit 驱动。"""

from __future__ import annotations

import hashlib
import heapq
import json
import os
import re
import shutil
import subprocess
import tempfile
import time as _time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .contract import (
    ALLOWED_LEAN_AXIOMS,
    BUILTIN_GOLDEN_DEFN_HASHES,
    BUILTIN_GOLDEN_IND_HASHES,
    BUILTIN_GOLDEN_TYPE_HASHES,
    BUILTIN_META_LEAN_MODULES,
    FORBIDDEN_LEAN_IMPORTS,
    FORBIDDEN_LEAN_TOKENS,
    GOLDEN_LEAN_VERSION_PREFIX,
    KERNEL_AUDIT_DRIVER_SHA256,
    LOGIC_CORE_GOLDEN_TYPE_HASHES,
    OBJECTIVE_ROLES,
    PROFILE_LEAN_MODULES,
    REQUIRED_THEOREMS,
    RESERVED_LOGIC_NAMES,
    GateError,
    _NONINTERACTIVE_ENV,
    _camel_to_snake,
    _default_lean_dir,
    _is_link_or_reparse,
    _kernel_audit_driver_path,
    _reject_links,
    compute_bytes_hashes,
)


def _strip_lean_comments_and_strings(source: str) -> str:
    """剥离 Lean 4 行注释 --、可嵌套块注释 /- ... -/、普通/原始字符串与字符字面量，并保留插值字符串 {...} 内嵌代码。"""
    out: List[str] = []
    idx = 0
    n = len(source)
    block_depth = 0
    interp_stack: List[int] = []  # 栈顶 0 表示插值字面量段，>=1 表示 {...} 内嵌表达式花括号嵌套深度
    just_closed_char_lit = False
    while idx < n:
        prev_was_char_lit = just_closed_char_lit
        just_closed_char_lit = False
        ch = source[idx]
        nxt = source[idx + 1] if idx + 1 < n else ""
        if block_depth > 0:
            if ch == "/" and nxt == "-":
                block_depth += 1
                out.append("  ")
                idx += 2
            elif ch == "-" and nxt == "/":
                block_depth -= 1
                out.append("  ")
                idx += 2
            elif ch == "\n":
                out.append("\n")
                idx += 1
            else:
                out.append(" ")
                idx += 1
            continue
        if interp_stack and interp_stack[-1] == 0:
            if ch == "\\" and idx + 1 < n:
                out.append(" \n" if nxt == "\n" else "  ")
                idx += 2
            elif ch == "{":
                interp_stack[-1] = 1
                out.append(" ")
                idx += 1
            elif ch == '"':
                interp_stack.pop()
                out.append(" ")
                idx += 1
            elif ch == "\n":
                out.append("\n")
                idx += 1
            else:
                out.append(" ")
                idx += 1
            continue
        if ch == "/" and nxt == "-":
            block_depth = 1
            out.append("  ")
            idx += 2
            continue
        if ch == "-" and nxt == "-":
            while idx < n and source[idx] != "\n":
                out.append(" ")
                idx += 1
            continue
        # Lean 4 原始字符串 r#*"..."#*（内部不解析反斜杠转义；未闭合则 fail-closed 保留后续代码）
        if ch == "r":
            prev_ch = source[idx - 1] if idx > 0 else ""
            if prev_was_char_lit or not (prev_ch.isalnum() or prev_ch in ("_", "'")):
                j = idx + 1
                while j < n and source[j] == "#":
                    j += 1
                if j < n and source[j] == '"':
                    hashes = j - (idx + 1)
                    closing = '"' + ("#" * hashes)
                    end_pos = source.find(closing, j + 1)
                    if end_pos != -1:
                        seg_end = end_pos + len(closing)
                        out.append("".join("\n" if c == "\n" else " " for c in source[idx:seg_end]))
                        idx = seg_end
                        continue
                    # 未闭合原始字符串：不吞后续代码，仅擦除起始定界符
                    out.append(" " * (j + 1 - idx))
                    idx = j + 1
                    continue
        # Lean 4 插值字符串 <ident>!"..."（保留 {...} 内嵌代码，且排除紧邻闭合字符字面量 'a'!"{" 的前缀取反场景）
        if ch == "!" and nxt == '"':
            prev_ch = source[idx - 1] if idx > 0 else ""
            if not prev_was_char_lit and (prev_ch.isalnum() or prev_ch in ("_", "'")):
                interp_stack.append(0)
                out.append("  ")
                idx += 2
                continue
        # 普通字符串字面量（未闭合则 fail-closed 保留后续代码）
        if ch == '"':
            j = idx + 1
            closed = False
            while j < n:
                if source[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if source[j] == '"':
                    closed = True
                    j += 1
                    break
                j += 1
            if closed:
                out.append("".join("\n" if c == "\n" else " " for c in source[idx:j]))
                idx = j
            else:
                out.append(" ")
                idx += 1
            continue
        # Lean 4 字符字面量：区分标识符撇号后缀与真实字符字面量（含紧邻闭合字符字面量后的 'a''"' 场景）
        if ch == "'":
            prev_ch = source[idx - 1] if idx > 0 else ""
            if prev_was_char_lit or not (prev_ch.isalnum() or prev_ch in ("_", "'")):
                j = idx + 1
                if j < n and source[j] == "\\":
                    j += 1
                    if j < n and source[j] in ("x", "u"):
                        j += 1
                        while j < n and source[j] in "0123456789abcdefABCDEF":
                            j += 1
                    elif j < n:
                        j += 1
                elif j < n and source[j] not in ("\n", "'"):
                    j += 1
                if j < n and source[j] == "'":
                    out.append(" " * (j - idx + 1))
                    idx = j + 1
                    just_closed_char_lit = True
                    continue
        if interp_stack:
            if ch == "{":
                interp_stack[-1] += 1
                out.append(ch)
                idx += 1
                continue
            if ch == "}":
                interp_stack[-1] -= 1
                out.append(" " if interp_stack[-1] == 0 else ch)
                idx += 1
                continue
        out.append(ch)
        idx += 1
    return "".join(out)


_NONEMPTY_FORBIDDEN_TOP_OPS = (
    "→",
    "->",
    "↔",
    "<->",
    "∨",
    "\\/",
    "⊕",
    "¬",
    "∀",
    "∃",
    "=>",
    "|",
    ",",
)

_NONEMPTY_FORBIDDEN_TOP_WORDS = frozenset({
    "fun", "forall", "Sum", "Option", "List", "Or", "Not", "Empty", "PEmpty", "False", "Unit", "PUnit",
})
_NONEMPTY_VACUOUS_ARG_WORDS = frozenset({"Empty", "PEmpty", "False"})
_VACUOUS_PROP_ARG_RE = re.compile(
    r"(?:\bNot\s+True\b|¬\s*True\b|(?:->|→)\s*False\b"
    r"|\b(?:true\s*=\s*false|false\s*=\s*true|True\s*=\s*False|False\s*=\s*True)\b"
    r"|\b([A-Za-z0-9_']+)\s*(?:≠|!=)\s*\1\b)"
)


def _has_vacuous_prop_subexpr(arg_text: str) -> bool:
    if _VACUOUS_PROP_ARG_RE.search(arg_text):
        return True
    for m_num_eq in re.finditer(r"(?<![A-Za-z0-9_'])(\d+)\s*=\s*(\d+)(?![A-Za-z0-9_'])", arg_text):
        if int(m_num_eq.group(1)) != int(m_num_eq.group(2)):
            return True
    return False


def _collect_vacuous_local_aliases(decl_blocks: List[str]) -> Set[str]:
    """扫描同模块 abbrev/def 声明，传递识别指向 Empty/PEmpty/False 或矛盾命题（如 0 = 1、Not True）的局部别名。"""
    alias_defs: Dict[str, str] = {}
    decl_re = re.compile(
        r"^\s*(?:@\[[^\]]*\]\s*)*(?:private\s+|protected\s+|noncomputable\s+)*(?:abbrev|def)\s+([A-Za-z_][A-Za-z0-9_']*)\b(.*)$",
        re.S,
    )
    for blk in decl_blocks:
        if ":=" not in blk:
            continue
        m = decl_re.match(blk)
        if not m:
            continue
        name = m.group(1)
        rhs = blk.split(":=", 1)[1]
        alias_defs[name] = rhs
    vacuous: Set[str] = set(_NONEMPTY_VACUOUS_ARG_WORDS)
    changed = True
    while changed:
        changed = False
        for name, rhs in alias_defs.items():
            if name in vacuous:
                continue
            rhs_words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_']*", rhs))
            if (rhs_words & vacuous) or _has_vacuous_prop_subexpr(rhs):
                vacuous.add(name)
                changed = True
    return vacuous - _NONEMPTY_VACUOUS_ARG_WORDS


def _match_strict_nonempty_type(
    type_expr: str,
    target_name: str,
    *,
    vacuous_aliases: Optional[Set[str]] = None,
) -> bool:
    """严格匹配无外层联结词且括号顶层无函数箭头/析取包装的 Nonempty S 或 Nonempty (S args...)。"""
    norm = re.sub(r"\s+", " ", type_expr).strip()
    if norm == f"Nonempty {target_name}":
        return True
    prefix = f"Nonempty ({target_name}"
    if not norm.startswith(prefix):
        return False
    after_name_idx = len(prefix)
    if after_name_idx >= len(norm) or norm[after_name_idx] not in (" ", ")"):
        return False
    open_idx = norm.index("(")
    depth = 0
    top_level_chars: List[str] = []
    for idx in range(open_idx, len(norm)):
        ch = norm[idx]
        if ch == "(":
            depth += 1
            if depth == 2:
                top_level_chars.append(" ")
        elif ch == ")":
            depth -= 1
            if depth == 0:
                if idx != len(norm) - 1:
                    return False
                break
            if depth < 0:
                return False
        elif depth == 1:
            top_level_chars.append(ch)
    else:
        return False
    top_segment = "".join(top_level_chars)
    for op in _NONEMPTY_FORBIDDEN_TOP_OPS:
        if op in top_segment:
            return False
    top_words = re.findall(r"[A-Za-z_][A-Za-z0-9_']*", top_segment)
    if any(w in _NONEMPTY_FORBIDDEN_TOP_WORDS for w in top_words):
        return False
    arg_tail = norm[after_name_idx:]
    forbidden_arg_words = _NONEMPTY_VACUOUS_ARG_WORDS | (vacuous_aliases or set())
    all_arg_words = re.findall(r"[A-Za-z_][A-Za-z0-9_']*", arg_tail)
    if any(w in forbidden_arg_words for w in all_arg_words):
        return False
    if _has_vacuous_prop_subexpr(arg_tail):
        return False
    return True


def _find_strict_nonempty_witness(
    decl_blocks: List[str],
    target_name: str,
    *,
    vacuous_aliases: Optional[Set[str]] = None,
) -> Optional[str]:
    """要求存在零前提绑定器的 theorem/example，其整个返回类型严格为 Nonempty target_name / Nonempty (target_name ...)。"""
    header_re = re.compile(
        r"^\s*(?:@\[[^\]]*\]\s*)*(?:private\s+|protected\s+)?(?:theorem\s+([A-Za-z_][A-Za-z0-9_']*)|example)\s*:(.*)$",
        re.S,
    )
    for block in decl_blocks:
        if ":=" not in block:
            continue
        header = block.split(":=", 1)[0]
        m = header_re.match(header)
        if not m:
            continue
        thm_name = m.group(1) or "example"
        type_expr = m.group(2)
        if _match_strict_nonempty_type(type_expr, target_name, vacuous_aliases=vacuous_aliases):
            return thm_name
    return None


def _parse_inductive_ctors(decl_blocks: List[str], ind_name: str) -> List[str]:
    ind_re = re.compile(rf"^\s*(?:@\[[^\]]*\]\s*)*(?:private\s+|protected\s+)?inductive\s+{re.escape(ind_name)}\b")
    for block in decl_blocks:
        if ind_re.match(block):
            ctors: List[str] = []
            for line in block.splitlines()[1:]:
                m = re.match(r"^\s*\|\s*(.+)$", line)
                if not m:
                    continue
                for seg in m.group(1).split("|"):
                    m_name = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_']*)\b", seg)
                    if m_name:
                        ctors.append(m_name.group(1))
            return ctors
    return []


def _verify_kernel_driver_bytes() -> Tuple[Path, bytes]:
    drv = _reject_links(_kernel_audit_driver_path(), label="Lean 真内核审计驱动")
    if not drv.is_file():
        raise GateError("LEAN_DRIVER_MISSING", f"缺少受控 Lean 真内核审计驱动: {drv}")
    raw_bytes = drv.read_bytes()
    norm_bytes = raw_bytes.replace(b"\r\n", b"\n")
    actual_sha = hashlib.sha256(norm_bytes).hexdigest()
    if actual_sha != KERNEL_AUDIT_DRIVER_SHA256:
        raise GateError(
            "LEAN_DRIVER_TAMPERED",
            f"受控 Lean 真内核审计驱动 SHA-256 校验不匹配（预期 {KERNEL_AUDIT_DRIVER_SHA256[:16]}...，实际 {actual_sha[:16]}...）",
            {"expected_sha256": KERNEL_AUDIT_DRIVER_SHA256, "actual_sha256": actual_sha},
        )
    return drv, norm_bytes


def _verify_kernel_driver() -> Path:
    drv, _ = _verify_kernel_driver_bytes()
    return drv


def _find_lean_executable(explicit_cmd: str = "") -> Optional[str]:
    if explicit_cmd:
        cand = Path(explicit_cmd).expanduser()
        if cand.is_file():
            return str(cand.resolve())
        found = shutil.which(explicit_cmd)
        if found:
            return found
        return None
    found = shutil.which("lean")
    if found:
        return found
    elan_bin = Path.home() / ".elan" / "bin" / ("lean.exe" if os.name == "nt" else "lean")
    if elan_bin.is_file():
        return str(elan_bin)
    return None


def _to_wsl_path(win_path: Path) -> str:
    resolved = win_path.resolve()
    drive = resolved.drive.rstrip(":").lower()
    if drive and len(drive) == 1:
        rest = resolved.as_posix().split(":", 1)[1]
        return f"/mnt/{drive}{rest}"
    return resolved.as_posix()


def _probe_lean_version_and_libdir(
    *,
    lean_exe: str,
    use_wsl: bool,
    wsl_distro: Optional[str] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """返回 (版本, 标准库路径)；diagnostics 非空时写入失败分类、耗时与 stderr 尾部，供报告如实区分超时与工具链缺失。"""
    if use_wsl:
        probe = _probe_wsl_lean_toolchain(wsl_distro, lean_exe=lean_exe)
    else:
        probe = _probe_native_lean_toolchain(lean_exe)
    if diagnostics is not None:
        diagnostics.update(probe)
    return probe.get("version"), probe.get("libdir")


# 单次元数据探测（定位 lean、读取版本与标准库路径）的超时上限。WSL 实测冷启动约 10 秒、热启动约 4 秒，
# 全量回归高负载下需留足余量；超时只影响诊断归类，任何失败均判定不通过，不改变核验语义。
_WSL_LIST_TIMEOUT_SEC = 30
_WSL_METADATA_PROBE_TIMEOUT_SEC = 60
_WSL_INNER_LEAN_TIMEOUT_SEC = 25
_NATIVE_LEAN_PROBE_TIMEOUT_SEC = 30
_WSL_DISTRO_ENV = "CAE_AXIOMS_WSL_DISTRO"
# 容器工具内置的 WSL 发行版不承载用户工具链，自动选择时一律跳过。
_WSL_CONTAINER_DISTRO_PREFIXES = ("docker-desktop", "rancher-desktop", "podman")
_STDERR_TAIL_CHARS = 600


def _stderr_tail(text: Optional[str]) -> str:
    return (text or "").strip()[-_STDERR_TAIL_CHARS:]


def _decode_wsl_list_output(raw: bytes) -> str:
    """wsl.exe --list 重定向输出可能是带或不带 BOM 的 UTF-16，也可能是 UTF-8。"""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    if b"\0" in raw:
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def _is_container_wsl_distro(name: str) -> bool:
    lowered = name.strip().lower()
    return any(lowered.startswith(prefix) for prefix in _WSL_CONTAINER_DISTRO_PREFIXES)


def _parse_wsl_list_verbose(text: str) -> Tuple[Optional[str], List[str]]:
    """解析 `wsl --list --verbose`：默认发行版以行首 `*` 标记，与界面语言无关；首行为表头。"""
    default: Optional[str] = None
    names: List[str] = []
    lines = [ln.replace("\x00", "").strip().lstrip("\ufeff").strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    for line in lines[1:]:
        is_default = line.startswith("*")
        tokens = line.lstrip("*").split()
        if not tokens:
            continue
        name = tokens[0]
        names.append(name)
        if is_default and default is None:
            default = name
    return default, names


def _select_wsl_distro() -> Tuple[Optional[str], Dict[str, Any]]:
    """三级规则选择 WSL 发行版：环境变量严格指定 → 非容器默认发行版 → 首个非容器发行版。"""
    requested = os.environ.get(_WSL_DISTRO_ENV, "").strip()
    info: Dict[str, Any] = {
        "requested": requested or None,
        "default": None,
        "installed": [],
        "selected": None,
        "selection": None,
    }
    wsl_exe = shutil.which("wsl") or shutil.which("wsl.exe")
    if not wsl_exe:
        info.update(failure="wsl_unavailable", detail="未找到 wsl 可执行文件")
        return None, info
    try:
        proc = subprocess.run(
            [wsl_exe, "--list", "--verbose"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=_WSL_LIST_TIMEOUT_SEC,
        )
    except subprocess.TimeoutExpired:
        info.update(failure="probe_timeout", detail=f"wsl --list --verbose 超过 {_WSL_LIST_TIMEOUT_SEC} 秒未返回")
        return None, info
    except OSError as exc:
        info.update(failure="wsl_unavailable", detail=str(exc))
        return None, info
    if proc.returncode != 0:
        info.update(
            failure="wsl_unavailable",
            detail=f"wsl --list --verbose 退出码 {proc.returncode}",
            stderr_tail=_stderr_tail(_decode_wsl_list_output(proc.stderr or b"")),
        )
        return None, info
    default, names = _parse_wsl_list_verbose(_decode_wsl_list_output(proc.stdout or b""))
    info["default"] = default
    info["installed"] = names
    if requested:
        if requested in names:
            info.update(selected=requested, selection="env")
            return requested, info
        info.update(failure="wsl_distro_not_found", detail=f"{_WSL_DISTRO_ENV}={requested} 未安装")
        return None, info
    if default and not _is_container_wsl_distro(default):
        info.update(selected=default, selection="default")
        return default, info
    for name in names:
        if not _is_container_wsl_distro(name):
            info.update(selected=name, selection="first_non_container")
            return name, info
    info.update(failure="wsl_no_usable_distro", detail="仅检测到容器工具内置发行版或未安装任何发行版")
    return None, info


# 在 WSL 内一次完成 lean 定位、版本与标准库路径读取，避免重复跨越 WSL 边界；结果以单行 JSON 返回。
_WSL_LEAN_PROBE_SCRIPT = (
    "import json, pathlib, shutil, subprocess, sys\n"
    "timeout = float(sys.argv[1]) if len(sys.argv) > 1 else 25.0\n"
    "hint = sys.argv[2] if len(sys.argv) > 2 else ''\n"
    "exe = hint if hint and pathlib.Path(hint).is_file() else (shutil.which('lean') or str(pathlib.Path.home() / '.elan' / 'bin' / 'lean'))\n"
    "out = {'lean_exe': exe if pathlib.Path(exe).is_file() else None}\n"
    "if not out['lean_exe']:\n"
    "    out['failure'] = 'lean_not_found'\n"
    "else:\n"
    "    try:\n"
    "        v = subprocess.run([exe, '--version'], capture_output=True, text=True, timeout=timeout)\n"
    "        l = subprocess.run([exe, '--print-libdir'], capture_output=True, text=True, timeout=timeout)\n"
    "    except subprocess.TimeoutExpired as e:\n"
    "        out['failure'] = 'probe_timeout'\n"
    "        out['detail'] = 'WSL 内 lean 调用超过 %s 秒未返回' % timeout\n"
    "    else:\n"
    "        vtxt = (v.stdout or v.stderr or '').strip()\n"
    "        out['version'] = vtxt.splitlines()[0].strip() if v.returncode == 0 and vtxt else None\n"
    "        out['libdir'] = l.stdout.strip() if l.returncode == 0 and l.stdout.strip() else None\n"
    "        if not out['libdir']:\n"
    "            out['failure'] = 'lean_exec_failed'\n"
    "            out['detail'] = 'lean --print-libdir 退出码 %s' % l.returncode\n"
    "            out['stderr_tail'] = (l.stderr or '').strip()[-600:]\n"
    "print(json.dumps(out, ensure_ascii=False))\n"
)


def _probe_wsl_lean_toolchain(wsl_distro: Optional[str], *, lean_exe: str = "") -> Dict[str, Any]:
    """单次 WSL 调用完成 lean 定位与元数据探测，并按失败原因分类。"""
    result: Dict[str, Any] = {
        "transport": "wsl",
        "wsl_distro": wsl_distro,
        "lean_exe": None,
        "version": None,
        "libdir": None,
        "failure": None,
        "detail": None,
        "stderr_tail": "",
        "elapsed_sec": 0.0,
    }
    if not wsl_distro:
        result.update(failure="wsl_no_usable_distro", detail="未选定可用的 WSL 发行版")
        return result
    cmd = [
        "wsl", "-d", wsl_distro, "--exec", "python3", "-B", "-X", "utf8", "-c", _WSL_LEAN_PROBE_SCRIPT,
        str(_WSL_INNER_LEAN_TIMEOUT_SEC),
    ]
    if lean_exe:
        cmd.append(lean_exe)
    started = _time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            env={**os.environ, **_NONINTERACTIVE_ENV},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_WSL_METADATA_PROBE_TIMEOUT_SEC,
        )
    except subprocess.TimeoutExpired as exc:
        result.update(
            failure="probe_timeout",
            detail=f"WSL 发行版 {wsl_distro} 元数据探测超过 {_WSL_METADATA_PROBE_TIMEOUT_SEC} 秒未返回",
            stderr_tail=_stderr_tail(exc.stderr if isinstance(exc.stderr, str) else None),
        )
        result["elapsed_sec"] = round(_time.monotonic() - started, 2)
        return result
    except OSError as exc:
        result.update(failure="wsl_unavailable", detail=str(exc))
        result["elapsed_sec"] = round(_time.monotonic() - started, 2)
        return result
    result["elapsed_sec"] = round(_time.monotonic() - started, 2)
    result["stderr_tail"] = _stderr_tail(proc.stderr)
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    payload: Optional[Dict[str, Any]] = None
    if lines and lines[-1].startswith("{"):
        try:
            loaded = json.loads(lines[-1])
            payload = loaded if isinstance(loaded, dict) else None
        except ValueError:
            payload = None
    if payload is None:
        stderr_low = (proc.stderr or "").lower()
        if proc.returncode == 127 or "python3: not found" in stderr_low or "no such file or directory" in stderr_low:
            result.update(failure="wsl_python3_missing", detail=f"WSL 发行版 {wsl_distro} 内无法启动 python3（退出码 {proc.returncode}）")
        else:
            result.update(failure="wsl_transport_failed", detail=f"WSL 探测未返回结构化结果（退出码 {proc.returncode}）")
        return result
    for key in ("lean_exe", "version", "libdir", "failure", "detail"):
        if payload.get(key):
            result[key] = payload[key]
    if payload.get("stderr_tail"):
        result["stderr_tail"] = _stderr_tail(str(payload["stderr_tail"]))
    if not result["failure"] and not result["libdir"]:
        result.update(failure="lean_exec_failed", detail="未取得 Lean 标准库路径")
    return result


def _probe_native_lean_toolchain(lean_exe: str) -> Dict[str, Any]:
    """本机路径读取 lean 版本与标准库路径，并按失败原因分类。"""
    env = {**os.environ, **_NONINTERACTIVE_ENV}
    result: Dict[str, Any] = {
        "transport": "native",
        "lean_exe": lean_exe,
        "version": None,
        "libdir": None,
        "failure": None,
        "detail": None,
        "stderr_tail": "",
        "elapsed_sec": 0.0,
    }
    started = _time.monotonic()
    try:
        p_ver = subprocess.run(
            [lean_exe, "--version"],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_NATIVE_LEAN_PROBE_TIMEOUT_SEC,
        )
        p_lib = subprocess.run(
            [lean_exe, "--print-libdir"],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_NATIVE_LEAN_PROBE_TIMEOUT_SEC,
        )
    except subprocess.TimeoutExpired:
        result.update(failure="probe_timeout", detail=f"本机 lean 调用超过 {_NATIVE_LEAN_PROBE_TIMEOUT_SEC} 秒未返回")
        result["elapsed_sec"] = round(_time.monotonic() - started, 2)
        return result
    except (OSError, subprocess.SubprocessError) as exc:
        result.update(failure="lean_exec_failed", detail=str(exc))
        result["elapsed_sec"] = round(_time.monotonic() - started, 2)
        return result
    result["elapsed_sec"] = round(_time.monotonic() - started, 2)
    ver_text = (p_ver.stdout.strip() or p_ver.stderr.strip())
    result["version"] = ver_text.splitlines()[0].strip() if p_ver.returncode == 0 and ver_text else None
    result["libdir"] = p_lib.stdout.strip() if p_lib.returncode == 0 and p_lib.stdout.strip() else None
    if not result["libdir"]:
        result.update(
            failure="lean_exec_failed",
            detail=f"lean --print-libdir 退出码 {p_lib.returncode}",
            stderr_tail=_stderr_tail(p_lib.stderr),
        )
    return result


# 探测失败分类到报告违规码的映射；lean_not_found 维持既有 not_installed 状态且不追加违规。
_LEAN_PROBE_FAILURE_CODES = {
    "probe_timeout": ("LEAN_PROBE_TIMEOUT", "Lean 工具链探测超时（非工具链缺失，可在负载降低后复跑）"),
    "wsl_unavailable": ("WSL_UNAVAILABLE", "WSL 不可用"),
    "wsl_distro_not_found": ("WSL_DISTRO_NOT_FOUND", "指定的 WSL 发行版未安装"),
    "wsl_no_usable_distro": ("WSL_NO_USABLE_DISTRO", "未找到可用的非容器 WSL 发行版"),
    "wsl_python3_missing": ("WSL_PYTHON3_MISSING", "WSL 发行版内缺少 python3"),
    "wsl_transport_failed": ("WSL_TRANSPORT_FAILED", "WSL 探测未返回结构化结果"),
    "lean_exec_failed": ("LEAN_LIBDIR_UNAVAILABLE", "无法获取 Lean 标准库路径（lean --print-libdir）"),
}


def _check_set_option_lexical(cleaned: str, fname: str) -> List[Dict[str, Any]]:
    """词法级检查整份源码全部 set_option（含跨行、分号拼接与 `set_option ... in` 局部作用域形式）。"""
    violations: List[Dict[str, Any]] = []
    lines = cleaned.splitlines()
    for m in re.finditer(r"(?<![A-Za-z0-9_'])\bset_option\b(?![A-Za-z0-9_'])", cleaned):
        start = m.start()
        lineno = cleaned.count("\n", 0, start) + 1
        line_text = lines[lineno - 1] if lineno - 1 < len(lines) else ""
        # 必须整行独占且精确为 `set_option autoImplicit false`，且下一非空词元不得是 `in`
        if not re.match(r"^\s*set_option\s+autoImplicit\s+false\s*$", line_text):
            violations.append({
                "file": fname,
                "line": lineno,
                "code": "FORBIDDEN_SET_OPTION",
                "detail": f"仅允许独占行白名单 `set_option autoImplicit false`，拒绝: {line_text.strip()}",
            })
            continue
        after_line = cleaned[m.end() :]
        after_nl = after_line.split("\n", 1)[1] if "\n" in after_line else ""
        if re.match(r"^\s*in\b", after_nl):
            violations.append({
                "file": fname,
                "line": lineno,
                "code": "FORBIDDEN_SET_OPTION",
                "detail": "禁止使用跨行 `set_option ... in` 局部作用域形式",
            })
    return violations


_RESERVED_LEAN_STDLIB_ROOTS = frozenset({"Init", "Lean", "Lake"})
_FORBIDDEN_LOCAL_MODULE_ROOTS = frozenset(FORBIDDEN_LEAN_IMPORTS) | _RESERVED_LEAN_STDLIB_ROOTS
_FORBIDDEN_LOCAL_MODULE_ROOTS_FOLDED = frozenset(name.casefold() for name in _FORBIDDEN_LOCAL_MODULE_ROOTS)
_LEAN_IMPORT_RE = re.compile(r"(?<![\w'.])\bimport\s+(?:all\s+)?([^\s;()\[\]{}]+)", re.UNICODE)
_FORBIDDEN_LEAN_ATTR_RE = re.compile(
    r"(?:@|\battribute\s+)\[[^\]]*\b(?:init|builtin_init|command_elab|term_elab|attr_elab|macro|macro_elab|elab)\b"
)


def _is_valid_flat_lean_module_name(stem: str) -> bool:
    """校验扁平目录内 .lean 文件基名为合法单段 Lean 标识符（拒点号、空白、法式引号及非法符号）。"""
    if not stem or "." in stem or "«" in stem or "»" in stem:
        return False
    first = stem[0]
    if not (first == "_" or first.isalpha()):
        return False
    for ch in stem[1:]:
        if not (ch == "_" or ch == "'" or ch.isalnum()):
            return False
    return True


def _validate_local_lean_module_name(stem: str, filename: str) -> Optional[Dict[str, Any]]:
    """统一校验本地 Lean 模块名：大小写不敏感拦截标准库/禁用包保留名（防 Windows NTFS 劫持）与非法扁平文件名。"""
    if stem in _FORBIDDEN_LOCAL_MODULE_ROOTS or stem.casefold() in _FORBIDDEN_LOCAL_MODULE_ROOTS_FOLDED:
        return {
            "file": filename,
            "line": 1,
            "code": "FORBIDDEN_LOCAL_MODULE_NAME",
            "detail": f"禁止本地 Lean 模块文件占用标准库或禁用包保留名（含大小写变体）: {filename}",
        }
    if not _is_valid_flat_lean_module_name(stem):
        return {
            "file": filename,
            "line": 1,
            "code": "INVALID_LOCAL_MODULE_NAME",
            "detail": f"禁止含点号或非法字符的扁平 Lean 模块文件名: {filename}",
        }
    return None


def _validate_local_lean_module_identity(fpath: Path) -> Optional[Dict[str, Any]]:
    """暂存与编译前统一校验本地模块身份：拒符号链接、标准库/禁用包保留名（含大小写变体）及含点号/非法扁平文件名。"""
    if _is_link_or_reparse(fpath):
        return {"file": fpath.name, "line": 1, "code": "SYMLINK_REJECTED", "detail": "禁止符号链接"}
    return _validate_local_lean_module_name(fpath.stem, fpath.name)


def _validate_local_lean_file_set(lean_files: List[Path]) -> Tuple[List[Path], List[Dict[str, Any]]]:
    """批量校验本地 Lean 模块文件集合身份及同目录大小写不敏感重名碰撞。"""
    valid: List[Path] = []
    violations: List[Dict[str, Any]] = []
    seen_folded: Dict[str, str] = {}
    for fpath in lean_files:
        ident_viol = _validate_local_lean_module_identity(fpath)
        if ident_viol is not None:
            violations.append(ident_viol)
            continue
        folded = fpath.stem.casefold()
        if folded in seen_folded and seen_folded[folded] != fpath.name:
            violations.append({
                "file": fpath.name,
                "line": 1,
                "code": "INVALID_LOCAL_MODULE_NAME",
                "detail": f"同目录存在大小写碰撞的 Lean 模块文件名: {seen_folded[folded]} 与 {fpath.name}",
            })
            continue
        seen_folded[folded] = fpath.name
        valid.append(fpath)
    return valid, violations


def _compute_transitive_local_imports(deps_by_module: Dict[str, Set[str]]) -> Dict[str, List[str]]:
    """计算同目录每个 Lean 模块的传递本地导入依赖闭包（不含自身，按字典序稳定排序）。"""
    out: Dict[str, List[str]] = {}
    for mod in sorted(deps_by_module.keys()):
        visited: Set[str] = set()
        stack = list(deps_by_module.get(mod) or ())
        while stack:
            cur = stack.pop()
            if cur == mod or cur in visited:
                continue
            visited.add(cur)
            stack.extend(deps_by_module.get(cur) or ())
        out[mod] = sorted(visited)
    return out


def _extract_true_cycle_members(
    nodes: Set[str],
    deps_by_module: Dict[str, Set[str]],
) -> List[str]:
    """使用 Tarjan 强连通分量精确提取位于至少一个有向环上的模块（不误报两环间的单向桥节点）。"""
    adj: Dict[str, List[str]] = {
        m: sorted(d for d in (deps_by_module.get(m) or set()) if d in nodes)
        for m in sorted(nodes)
    }
    index_counter = 0
    indices: Dict[str, int] = {}
    lowlink: Dict[str, int] = {}
    stack: List[str] = []
    on_stack: Set[str] = set()
    cycle_nodes: Set[str] = set()

    def strongconnect(v: str) -> None:
        nonlocal index_counter
        indices[v] = index_counter
        lowlink[v] = index_counter
        index_counter += 1
        stack.append(v)
        on_stack.add(v)
        for w in adj[v]:
            if w not in indices:
                strongconnect(w)
                if lowlink[w] < lowlink[v]:
                    lowlink[v] = lowlink[w]
            elif w in on_stack:
                if indices[w] < lowlink[v]:
                    lowlink[v] = indices[w]
        if lowlink[v] == indices[v]:
            scc: List[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                scc.append(w)
                if w == v:
                    break
            if len(scc) > 1 or (len(scc) == 1 and v in adj[v]):
                cycle_nodes.update(scc)

    for v in sorted(nodes):
        if v not in indices:
            strongconnect(v)
    return sorted(cycle_nodes)


def _topo_sort_lean_modules(
    module_names: List[str],
    deps_by_module: Dict[str, Set[str]],
) -> Tuple[List[str], List[str]]:
    """对同批 Lean 模块按 import 依赖做确定性拓扑排序（依赖先行，词典序打破平局；有环以 SCC 精确返回环成员）。"""
    mod_set = set(module_names)
    indegree: Dict[str, int] = {m: 0 for m in mod_set}
    dependents: Dict[str, List[str]] = {m: [] for m in mod_set}
    for mod in sorted(mod_set):
        local_deps = sorted(d for d in (deps_by_module.get(mod) or set()) if d in mod_set)
        indegree[mod] = len(local_deps)
        for dep in local_deps:
            dependents[dep].append(mod)

    heap: List[str] = [m for m, deg in indegree.items() if deg == 0]
    heapq.heapify(heap)
    ordered: List[str] = []
    while heap:
        cur = heapq.heappop(heap)
        ordered.append(cur)
        for nxt in dependents[cur]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                heapq.heappush(heap, nxt)

    if len(ordered) == len(mod_set):
        return ordered, []

    remaining = {m for m in mod_set if indegree[m] > 0}
    cycle_mods = _extract_true_cycle_members(remaining, deps_by_module)
    if not cycle_mods:
        cycle_mods = sorted(remaining)
    return ordered, cycle_mods


def _run_kernel_audit_from_spec(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Native 与 WSL2 共用的单源隔离内核审计执行器（在洁净临时目录执行 header-batch、拓扑现编 .olean 与 audit-batch）。"""
    lean_exe = str(cfg["lean_exe"])
    libdir = str(cfg["libdir"])
    driver_arg = str(cfg.get("driver") or "")
    driver_source = cfg.get("driver_source")
    allowed_import_modules = set(cfg.get("allowed_imports") or ("Init",))
    file_specs = list(cfg.get("files") or [])

    pre_viols: List[Dict[str, Any]] = []
    seen_folded: Dict[str, str] = {}
    for item in file_specs:
        mod = str(item["module"])
        fname = str(item["name"])
        viol = _validate_local_lean_module_name(mod, fname)
        if viol is not None:
            pre_viols.append(viol)
            continue
        folded = mod.casefold()
        if folded in seen_folded and seen_folded[folded] != fname:
            pre_viols.append({
                "file": fname,
                "line": 1,
                "code": "INVALID_LOCAL_MODULE_NAME",
                "detail": f"同目录存在大小写碰撞的 Lean 模块文件名: {seen_folded[folded]} 与 {fname}",
            })
            continue
        seen_folded[folded] = fname
    if pre_viols:
        return {
            "ok": False,
            "stage": "parse_header",
            "violations": pre_viols,
            "modules": [],
        }

    env = {**os.environ, **_NONINTERACTIVE_ENV}
    with tempfile.TemporaryDirectory(prefix="axiom-kernel-audit-") as tmp_dir:
        tmp_path = Path(tmp_dir)
        env["LEAN_PATH"] = f"{tmp_dir}{os.pathsep}{libdir}"
        if isinstance(driver_source, str) and driver_source:
            # 将已通过 SHA-256 验签的驱动字节直接写入本次私有临时目录，消除验签与 Lean 读取间的 TOCTOU 竞态
            staged_driver = tmp_path / "__KernelAuditDriver__.lean"
            staged_driver.write_text(driver_source, encoding="utf-8", newline="\n")
            if os.name == "posix":
                try:
                    os.chmod(staged_driver, 0o600)
                except OSError:
                    pass
            driver = str(staged_driver)
        else:
            driver = driver_arg
        staged: List[Tuple[str, Path, str]] = []
        for item in file_specs:
            mod = str(item["module"])
            raw = str(item["source"])
            dst = tmp_path / str(item["name"])
            dst.write_text(raw, encoding="utf-8", newline="\n")
            src_sha = hashlib.sha256(raw.replace("\r\n", "\n").encode("utf-8")).hexdigest()
            staged.append((mod, dst, src_sha))

        # 第一步：编译前调用 Lean.Parser.parseHeader 校验全部显式与隐式导入（越权即硬短路，绝不编译！）
        header_proc = subprocess.run(
            [lean_exe, "--run", driver, "header-batch", *(str(dst) for _, dst, _ in staged)],
            cwd=tmp_dir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        header_out_lines = [ln for ln in header_proc.stdout.splitlines() if ln.strip()]
        if header_proc.returncode != 0 or not header_out_lines or not header_out_lines[-1].startswith("{"):
            return {
                "ok": False,
                "stage": "parse_header",
                "error": (header_proc.stderr.strip() or header_proc.stdout.strip())[-600:],
                "modules": [],
            }
        header_rep = json.loads(header_out_lines[-1])
        staged_by_mod = {mod: (mod, dst, src_sha) for mod, dst, src_sha in staged}
        local_mods = set(staged_by_mod.keys())
        header_deps: Dict[str, Set[str]] = {m: set() for m in local_mods}
        header_violations: List[Dict[str, Any]] = []
        for hitem in header_rep.get("files", []):
            hfile = Path(str(hitem.get("file") or "")).name
            hmod = Path(hfile).stem
            for err in hitem.get("parse_errors", []):
                header_violations.append({
                    "file": hfile,
                    "line": 1,
                    "code": "HEADER_PARSE_ERROR",
                    "detail": f"Parser.parseHeader 诊断错误: {err}",
                })
            for imp in hitem.get("imports", []):
                if imp not in allowed_import_modules:
                    header_violations.append({
                        "file": hfile,
                        "line": 1,
                        "code": "FORBIDDEN_HEADER_IMPORT",
                        "detail": f"Parser.parseHeader 检出未授权导入: {imp}（白名单: {sorted(allowed_import_modules)}）",
                    })
                elif imp != "Init" and hmod in header_deps and imp in local_mods:
                    header_deps[hmod].add(imp)
        if header_violations:
            return {
                "ok": False,
                "stage": "parse_header",
                "violations": header_violations,
                "modules": [],
            }

        ordered_mods, cycle_mods = _topo_sort_lean_modules(list(local_mods), header_deps)
        if cycle_mods:
            return {
                "ok": False,
                "stage": "parse_header",
                "violations": [
                    {
                        "file": f"{cm}.lean",
                        "line": 1,
                        "code": "CYCLIC_LEAN_IMPORT",
                        "detail": f"Parser.parseHeader 检测到同目录 Lean 模块循环导入（含自导入）: {', '.join(cycle_mods)}",
                    }
                    for cm in cycle_mods
                ],
                "modules": [],
            }
        staged = [staged_by_mod[m] for m in ordered_mods]

        # 第二步：在洁净临时目录逐模块现编 .olean 并双哈希绑定
        compile_results: Dict[str, Dict[str, Any]] = {}
        compiled_pairs: List[str] = []
        all_compiled = True
        for mod_name, dst, src_sha in staged:
            olean_path = tmp_path / f"{mod_name}.olean"
            cproc = subprocess.run(
                [lean_exe, "-o", str(olean_path), str(dst)],
                cwd=tmp_dir,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
            )
            olean_sha = hashlib.sha256(olean_path.read_bytes()).hexdigest() if (cproc.returncode == 0 and olean_path.is_file()) else None
            compile_results[mod_name] = {
                "file": dst.name,
                "module": mod_name,
                "returncode": cproc.returncode,
                "source_sha256": src_sha,
                "olean_sha256": olean_sha,
                "stderr_tail": (cproc.stderr.strip() or cproc.stdout.strip())[-600:],
            }
            if cproc.returncode == 0 and olean_sha:
                compiled_pairs.extend([mod_name, str(dst)])
            else:
                all_compiled = False

        header_deps_sorted = {m: sorted(ds) for m, ds in sorted(header_deps.items())}
        if not all_compiled:
            return {
                "ok": False,
                "stage": "compile_olean",
                "compile_order": ordered_mods,
                "header_deps": header_deps_sorted,
                "compile_results": compile_results,
                "modules": [],
            }

        # 第三步：单次启动 KernelAudit.lean audit-batch 完成内核重放、安全/扩展属性与全量 collectAxioms 校验
        audit_proc = subprocess.run(
            [lean_exe, "--run", driver, "audit-batch", *compiled_pairs],
            cwd=tmp_dir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        audit_lines = [ln for ln in audit_proc.stdout.splitlines() if ln.strip()]
        if not audit_lines or not audit_lines[-1].startswith("{"):
            return {
                "ok": False,
                "stage": "kernel_audit",
                "compile_order": ordered_mods,
                "header_deps": header_deps_sorted,
                "compile_results": compile_results,
                "error": (audit_proc.stderr.strip() or audit_proc.stdout.strip())[-600:],
                "modules": [],
            }
        audit_rep = json.loads(audit_lines[-1])
        return {
            "ok": bool(audit_rep.get("ok")) and audit_proc.returncode == 0,
            "audit_returncode": audit_proc.returncode,
            "stage": "kernel_audit",
            "compile_order": ordered_mods,
            "header_deps": header_deps_sorted,
            "compile_results": compile_results,
            "modules": audit_rep.get("modules", []),
        }


def _run_kernel_audit_native(
    lean_files: List[Path],
    raw_sources: Dict[str, str],
    driver_path: Path,
    *,
    lean_exe: str,
    libdir: str,
    allowed_import_modules: Set[str],
    driver_source: Optional[str] = None,
) -> Dict[str, Any]:
    """在洁净空临时目录 + 隔离 LEAN_PATH 中执行 AST 头部检查、现编 .olean 与真内核 KernelAudit 审计。"""
    _, pre_viols = _validate_local_lean_file_set(lean_files)
    if pre_viols:
        return {
            "ok": False,
            "stage": "parse_header",
            "violations": pre_viols,
            "modules": [],
        }
    return _run_kernel_audit_from_spec({
        "lean_exe": lean_exe,
        "libdir": libdir,
        "driver": str(driver_path),
        "driver_source": driver_source,
        "allowed_imports": sorted(allowed_import_modules),
        "files": [{"module": p.stem, "name": p.name, "source": raw_sources[p.name]} for p in lean_files],
    })


def _run_kernel_audit_wsl(
    lean_files: List[Path],
    raw_sources: Dict[str, str],
    driver_path: Path,
    *,
    lean_exe: str,
    libdir: str,
    allowed_import_modules: Set[str],
    driver_source: Optional[str] = None,
    wsl_distro: Optional[str] = None,
) -> Dict[str, Any]:
    """通过 WSL2 原生临时目录复用同源 _run_kernel_audit_from_spec 执行隔离编译与 KernelAudit 审计。"""
    _, pre_viols = _validate_local_lean_file_set(lean_files)
    if pre_viols:
        return {
            "ok": False,
            "stage": "parse_header",
            "violations": pre_viols,
            "modules": [],
        }

    env = {**os.environ, **_NONINTERACTIVE_ENV}
    payload_in = {
        "scripts_dir": _to_wsl_path(Path(__file__).resolve().parents[1]),
        "lean_exe": lean_exe,
        "libdir": libdir,
        "driver": _to_wsl_path(driver_path),
        "driver_source": driver_source,
        "allowed_imports": sorted(allowed_import_modules),
        "files": [{"module": p.stem, "name": p.name, "source": raw_sources[p.name]} for p in lean_files],
    }
    wsl_bootstrap = (
        "import json, sys; cfg = json.loads(sys.stdin.read()); "
        "sys.path.insert(0, cfg['scripts_dir']); "
        "from _axiom_lib.lean_gate import _run_kernel_audit_from_spec; "
        "print(json.dumps(_run_kernel_audit_from_spec(cfg), ensure_ascii=False))"
    )
    wsl_cmd = ["wsl", "-d", wsl_distro, "--exec"] if wsl_distro else ["wsl", "--"]
    try:
        proc = subprocess.run(
            [*wsl_cmd, "python3", "-B", "-X", "utf8", "-c", wsl_bootstrap],
            input=json.dumps(payload_in, ensure_ascii=False),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "stage": "wsl_transport", "error": str(exc), "modules": []}
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if proc.returncode != 0 or not lines or not lines[-1].startswith("{"):
        return {
            "ok": False,
            "stage": "wsl_transport",
            "error": (proc.stderr.strip() or proc.stdout.strip())[-600:],
            "modules": [],
        }
    return json.loads(lines[-1])


def _evaluate_kernel_audit_modules(
    kernel_rep: Dict[str, Any],
    *,
    expected_modules: List[str],
    allowed_import_modules: Set[str],
    lean_version: Optional[str],
    is_default_dir: bool,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, List[str]], Dict[str, List[str]], Dict[str, Any]]:
    """将 KernelAudit.lean 的原始内核结构化输出转化为严格违例列表、逐文件结果、无歧义定理索引与黄金基线核验摘要。"""
    violations: List[Dict[str, Any]] = []
    file_results: List[Dict[str, Any]] = []
    kernel_theorems: Dict[str, Dict[str, Any]] = {}
    kernel_defns: Dict[str, List[str]] = {}
    ambiguous_short_names: Dict[str, List[str]] = {}
    golden_target_mods = (
        [m for m in expected_modules if m in BUILTIN_GOLDEN_TYPE_HASHES]
        if is_default_dir
        else (["LogicCore"] if "LogicCore" in expected_modules else [])
    )
    golden_cnt = sum(len(BUILTIN_GOLDEN_TYPE_HASHES[m]) for m in golden_target_mods)
    golden_summary: Dict[str, Any] = {
        "expected_version_prefix": GOLDEN_LEAN_VERSION_PREFIX,
        "detected_version": lean_version,
        "checked": False,
        "checked_count": 0,
        "expected_count": golden_cnt if golden_cnt > 0 else len(LOGIC_CORE_GOLDEN_TYPE_HASHES),
        "checked_modules": [],
        "status": "not_applicable",
    }
    compile_results = kernel_rep.get("compile_results") or {}

    if kernel_rep.get("violations"):
        violations.extend(kernel_rep["violations"])

    if kernel_rep.get("stage") == "compile_olean":
        for mod, cres in compile_results.items():
            ok_c = cres.get("returncode") == 0 and bool(cres.get("olean_sha256"))
            file_results.append({
                "file": cres.get("file", f"{mod}.lean"),
                "returncode": cres.get("returncode", -1),
                "ok": False,
                "axioms_ok": False,
                "axioms_used": [],
                "checked_axioms_count": 0,
                "expected_axioms_count": 0,
                "missing_axiom_theorems": [],
                "disallowed_axioms": [],
                "source_sha256": cres.get("source_sha256"),
                "olean_sha256": cres.get("olean_sha256"),
                "replay_ok": False,
                "stderr_tail": cres.get("stderr_tail", ""),
            })
            if not ok_c:
                violations.append({
                    "file": cres.get("file", f"{mod}.lean"),
                    "line": 1,
                    "code": "LEAN_COMPILE_FAILED",
                    "detail": f"Lean 编译失败: {cres.get('stderr_tail', '')[:240]}",
                })
        return violations, file_results, kernel_theorems, kernel_defns, ambiguous_short_names, golden_summary

    if not kernel_rep.get("modules") and not kernel_rep.get("ok"):
        violations.append({
            "file": "KernelAudit.lean",
            "line": 1,
            "code": "KERNEL_AUDIT_EXEC_FAILED",
            "detail": str(kernel_rep.get("error") or f"真内核审计阶段 {kernel_rep.get('stage')} 失败"),
        })
        return violations, file_results, kernel_theorems, kernel_defns, ambiguous_short_names, golden_summary

    audit_rc = kernel_rep.get("audit_returncode")
    if audit_rc is not None and audit_rc != 0:
        violations.append({
            "file": "KernelAudit.lean",
            "line": 1,
            "code": "KERNEL_AUDIT_NONZERO_EXIT",
            "detail": f"KernelAudit 审计进程返回非零退出码 {audit_rc}",
        })
    elif not kernel_rep.get("ok") and not violations:
        violations.append({
            "file": "KernelAudit.lean",
            "line": 1,
            "code": "KERNEL_AUDIT_EXEC_FAILED",
            "detail": str(kernel_rep.get("error") or f"真内核审计阶段 {kernel_rep.get('stage')} 返回 ok=False"),
        })

    returned_mods = [str(m.get("module") or "") for m in (kernel_rep.get("modules") or [])]
    if len(returned_mods) != len(set(returned_mods)) or set(returned_mods) != set(expected_modules):
        violations.append({
            "file": "KernelAudit.lean",
            "line": 1,
            "code": "KERNEL_MODULE_SET_MISMATCH",
            "detail": f"真内核返回模块集合 {returned_mods} 与待审集合 {expected_modules} 不一致（禁止遗漏或重复模块）",
        })

    version_matches_golden = bool(lean_version and f"version {GOLDEN_LEAN_VERSION_PREFIX}" in lean_version)
    if golden_target_mods and is_default_dir:
        if not lean_version:
            golden_summary["status"] = "version_unavailable"
            violations.append({
                "file": f"{golden_target_mods[0]}.lean",
                "line": 1,
                "code": "LEAN_VERSION_UNAVAILABLE",
                "detail": f"无法获取 Lean 编译器版本信息，拒绝跳过内置骨架 {golden_cnt} 条黄金类型签名校验",
            })
        elif not version_matches_golden:
            golden_summary["status"] = "version_mismatch_skipped"
            violations.append({
                "file": f"{golden_target_mods[0]}.lean",
                "line": 1,
                "code": "GOLDEN_BASELINE_VERSION_MISMATCH",
                "detail": f"当前 Lean 版本 {lean_version!r} 与黄金基线版本前缀 {GOLDEN_LEAN_VERSION_PREFIX!r} 不匹配，拒绝静默跳过 {golden_cnt} 条黄金签名校验",
            })
        else:
            golden_summary["checked"] = True
            golden_summary["status"] = "verified"
    elif golden_target_mods:
        if version_matches_golden:
            golden_summary["checked"] = True
            golden_summary["status"] = "verified"
        else:
            golden_summary["status"] = "custom_dir_version_mismatch_skipped"
            golden_summary["warning"] = (
                f"自定义 --lean-dir 包含 {golden_target_mods}，但当前 Lean 版本 {lean_version or 'unknown'!r} "
                f"与黄金基线前缀 {GOLDEN_LEAN_VERSION_PREFIX!r} 不匹配，已跳过内置 {golden_cnt} 条黄金类型签名比对"
            )

    for m in kernel_rep.get("modules", []):
        mod_name = str(m.get("module") or "")
        fname = f"{mod_name}.lean"
        cres = compile_results.get(mod_name, {})
        mod_ok = True

        if not m.get("replay_ok"):
            mod_ok = False
            violations.append({
                "file": fname,
                "line": 1,
                "code": "KERNEL_REPLAY_FAILED",
                "detail": f"Lean Kernel.Environment.replay 重放失败: {m.get('replay_error') or m.get('error') or 'unknown'}",
            })

        if int(m.get("constant_count") or 0) <= 0:
            mod_ok = False
            violations.append({
                "file": fname,
                "line": 1,
                "code": "EMPTY_MODULE_CONSTANTS",
                "detail": f"模块 {mod_name} 内核常量集合为空",
            })

        for imp in m.get("module_imports", []):
            if imp not in allowed_import_modules:
                mod_ok = False
                violations.append({
                    "file": fname,
                    "line": 1,
                    "code": "FORBIDDEN_HEADER_IMPORT",
                    "detail": f"模块内核导入表含未授权模块: {imp}",
                })

        if m.get("axiom_decls"):
            mod_ok = False
            violations.append({
                "file": fname,
                "line": 1,
                "code": "KERNEL_FORBIDDEN_AXIOM_DECL",
                "detail": f"内核检出自定义公理常量: {m['axiom_decls']}",
            })

        if m.get("extern_decls") or m.get("opaque_decls"):
            mod_ok = False
            violations.append({
                "file": fname,
                "line": 1,
                "code": "KERNEL_FORBIDDEN_EXTERN_OR_OPAQUE",
                "detail": f"内核检出 extern/opaque/partial 常量: extern={m.get('extern_decls')}, opaque={m.get('opaque_decls')}",
            })

        if m.get("unsafe_decls") or m.get("implemented_by_decls"):
            mod_ok = False
            violations.append({
                "file": fname,
                "line": 1,
                "code": "KERNEL_UNSAFE_OR_PARTIAL",
                "detail": f"内核检出 unsafe 或 @[implemented_by] 常量: unsafe={m.get('unsafe_decls')}, implemented_by={m.get('implemented_by_decls')}",
            })

        if m.get("imports_match") is False:
            mod_ok = False
            violations.append({
                "file": fname,
                "line": 1,
                "code": "KERNEL_HEADER_IMPORT_MISMATCH",
                "detail": f"源码头部导入 {m.get('header_imports')} 与 .olean 实际模块导入 {m.get('module_imports')} 不一致",
            })

        if m.get("csimp_decls") or m.get("init_decls"):
            mod_ok = False
            violations.append({
                "file": fname,
                "line": 1,
                "code": "KERNEL_FORBIDDEN_INIT_OR_CSIMP",
                "detail": f"内核检出 initialize 或 @[csimp] 扩展常量: init={m.get('init_decls')}, csimp={m.get('csimp_decls')}",
            })

        all_axioms = list(m.get("all_axioms") or [])
        disallowed = sorted({a for a in all_axioms if a not in ALLOWED_LEAN_AXIOMS})
        if disallowed:
            mod_ok = False
            violations.append({
                "file": fname,
                "line": 1,
                "code": "DISALLOWED_KERNEL_AXIOM",
                "detail": f"Lean.collectAxioms 传递闭包检出非白名单公理: {disallowed}",
            })

        # 内核级 _root_.Nonempty 见证与归纳类型构造子核验（覆盖公开与私有用户归纳类型）
        nonempty_by_target: Dict[str, str] = {}
        for item in m.get("nonempty_targets", []):
            if ":" in item:
                tgt, thm = item.split(":", 1)
                nonempty_by_target[tgt] = thm
        found_objective_role = False
        kernel_ind_hashes: Dict[str, str] = {}
        for ind in m.get("inductives", []):
            ind_full = str(ind.get("name") or "")
            ctors_full = list(ind.get("ctors") or [])
            ctor_types = list(ind.get("ctor_types") or [])
            ind_payload = (
                str(ind.get("type_repr") or "") + "\0" + "\0".join(ctors_full) + "\0" + "\0".join(ctor_types)
            ).encode("utf-8")
            kernel_ind_hashes[ind_full] = hashlib.sha256(ind_payload).hexdigest()[:16]
            if int(ind.get("num_indices") or 0) > 0:
                mod_ok = False
                violations.append({
                    "file": fname,
                    "line": 1,
                    "code": "INDEXED_INDUCTIVE_UNVERIFIED",
                    "detail": f"内核检出带索引参数的归纳类型 {ind_full}（num_indices={ind.get('num_indices')}），单点 Nonempty 见证无法覆盖全部索引纤维",
                })
            if not ctors_full:
                mod_ok = False
                violations.append({
                    "file": fname,
                    "line": 1,
                    "code": "EMPTY_INDUCTIVE_TYPE",
                    "detail": f"内核检出无构造子的空归纳类型: {ind_full}",
                })
            if ind_full not in nonempty_by_target:
                mod_ok = False
                violations.append({
                    "file": fname,
                    "line": 1,
                    "code": "KERNEL_MISSING_NONEMPTY_WITNESS",
                    "detail": f"内核未找到针对 {ind_full} 的零前提 _root_.Nonempty 构造性定理（已防御命名空间 Nonempty 阴影与私有空结构）",
                })
            if mod_name == "LogicCore" and not ind.get("is_private") and (ind_full == "ObjectiveRole" or ind_full.endswith(".ObjectiveRole")):
                found_objective_role = True
                short_ctors = {_camel_to_snake(c.split(".")[-1]) for c in ctors_full}
                if short_ctors != set(OBJECTIVE_ROLES):
                    mod_ok = False
                    violations.append({
                        "file": fname,
                        "line": 1,
                        "code": "ROLE_DRIFT",
                        "detail": f"内核 LogicCore.ObjectiveRole 构造子 {sorted(short_ctors)} 与状态机 {sorted(OBJECTIVE_ROLES)} 不一致",
                    })
        if mod_name == "LogicCore" and not found_objective_role:
            mod_ok = False
            violations.append({
                "file": fname,
                "line": 1,
                "code": "ROLE_DRIFT",
                "detail": "内核 LogicCore 缺少必需归纳类型 ObjectiveRole（无法核验与状态机 OBJECTIVE_ROLES 对齐）",
            })

        # 以 full_name 为主键建索引，短名冲突严禁静默覆盖并登记为歧义短名
        mod_thms: Dict[str, Any] = {}
        short_to_fulls: Dict[str, List[str]] = {}
        for t in m.get("theorems", []):
            full_name = str(t.get("name") or "")
            short_name = full_name.split(".")[-1]
            type_repr = str(t.get("type_repr") or "")
            type_sha = hashlib.sha256(type_repr.encode("utf-8")).hexdigest()[:16]
            t_entry = {
                "full_name": full_name,
                "axioms": list(t.get("axioms") or []),
                "has_false_hyp": bool(t.get("has_false_hyp")),
                "trivial_true": bool(t.get("trivial_true")),
                "type_sha256": type_sha,
            }
            mod_thms[full_name] = t_entry
            short_to_fulls.setdefault(short_name, []).append(full_name)
            if t_entry["has_false_hyp"] or t_entry["trivial_true"]:
                mod_ok = False
                violations.append({
                    "file": fname,
                    "line": 1,
                    "code": "VACUOUS_THEOREM_SIGNATURE",
                    "detail": f"内核定理 {mod_name}.{full_name} 含 False 前件或退化为 True 结论",
                })

        ambig_list: List[str] = []
        for sname, fulls in short_to_fulls.items():
            if len(fulls) == 1:
                mod_thms.setdefault(sname, mod_thms[fulls[0]])
            else:
                ambig_list.append(sname)
        ambiguous_short_names[mod_name] = sorted(ambig_list)
        kernel_theorems[mod_name] = mod_thms
        kernel_defns[mod_name] = [str(d) for d in m.get("defn_names", [])]
        kernel_defn_hashes: Dict[str, str] = {}
        for d_item in m.get("defns", []):
            if not isinstance(d_item, dict):
                continue
            d_name = str(d_item.get("name") or "")
            d_payload = (str(d_item.get("type_repr") or "") + "\0" + str(d_item.get("value_repr") or "")).encode("utf-8")
            kernel_defn_hashes[d_name] = hashlib.sha256(d_payload).hexdigest()[:16]

        if mod_name in REQUIRED_THEOREMS and (is_default_dir or mod_name == "LogicCore"):
            mod_golden = BUILTIN_GOLDEN_TYPE_HASHES.get(mod_name) or {}
            mod_golden_defns = BUILTIN_GOLDEN_DEFN_HASHES.get(mod_name) or {}
            mod_golden_inds = BUILTIN_GOLDEN_IND_HASHES.get(mod_name) or {}
            mod_golden_checked = False
            for req in REQUIRED_THEOREMS[mod_name]:
                if req in ambig_list:
                    mod_ok = False
                    violations.append({
                        "file": fname,
                        "line": 1,
                        "code": "AMBIGUOUS_THEOREM_NAME",
                        "detail": f"内核模块 {mod_name} 存在多个同短名必含定理 {req!r}: {short_to_fulls.get(req)}",
                    })
                    continue
                tinfo = mod_thms.get(req)
                if not tinfo:
                    mod_ok = False
                    if mod_name in golden_target_mods and version_matches_golden and req in mod_golden:
                        golden_summary["status"] = "mismatch"
                    violations.append({
                        "file": fname,
                        "line": 1,
                        "code": "MISSING_REQUIRED_THEOREM",
                        "detail": f"内核模块 {mod_name} 缺少必含 thmInfo 定理: {req}",
                    })
                    continue
                if mod_name in golden_target_mods and version_matches_golden and req in mod_golden:
                    mod_golden_checked = True
                    golden_summary["checked_count"] = int(golden_summary["checked_count"]) + 1
                    expected_sig = mod_golden[req]
                    if tinfo["type_sha256"] != expected_sig:
                        mod_ok = False
                        golden_summary["status"] = "mismatch"
                        violations.append({
                            "file": fname,
                            "line": 1,
                            "code": "GOLDEN_SIGNATURE_MISMATCH",
                            "detail": f"内核定理 {mod_name}.{req} ({tinfo['full_name']}) 类型签名哈希 {tinfo['type_sha256']} 与黄金基线 {expected_sig} 不符",
                        })
            if mod_name in golden_target_mods and version_matches_golden:
                for d_full, exp_dhash in mod_golden_defns.items():
                    act_dhash = kernel_defn_hashes.get(d_full)
                    if act_dhash != exp_dhash:
                        mod_ok = False
                        golden_summary["status"] = "mismatch"
                        violations.append({
                            "file": fname,
                            "line": 1,
                            "code": "GOLDEN_DEFINITION_MISMATCH",
                            "detail": f"内置骨架定义 {d_full} 的内核类型/定义体哈希 {act_dhash!r} 与黄金基线 {exp_dhash!r} 不符（防保留签名退化定义体）",
                        })
                for ind_full, exp_ihash in mod_golden_inds.items():
                    act_ihash = kernel_ind_hashes.get(ind_full)
                    if act_ihash != exp_ihash:
                        mod_ok = False
                        golden_summary["status"] = "mismatch"
                        violations.append({
                            "file": fname,
                            "line": 1,
                            "code": "GOLDEN_INDUCTIVE_MISMATCH",
                            "detail": f"内置骨架结构/归纳类型 {ind_full} 的构造子签名哈希 {act_ihash!r} 与黄金基线 {exp_ihash!r} 不符",
                        })
            if mod_golden_checked and mod_name not in golden_summary["checked_modules"]:
                golden_summary["checked_modules"].append(mod_name)

        if not m.get("ok") and mod_ok:
            mod_ok = False
            violations.append({
                "file": fname,
                "line": 1,
                "code": "KERNEL_AUDIT_MODULE_FAILED",
                "detail": f"KernelAudit 驱动对模块 {mod_name} 返回 fail-closed 状态 ok=false: {m.get('error') or 'unspecified'}",
            })

        pub_count = len(m.get("theorems", []))
        file_results.append({
            "file": fname,
            "returncode": 0 if mod_ok else 2,
            "ok": mod_ok,
            "axioms_ok": len(disallowed) == 0,
            "axioms_used": sorted(set(all_axioms)),
            "checked_axioms_count": pub_count,
            "expected_axioms_count": pub_count,
            "missing_axiom_theorems": [],
            "disallowed_axioms": disallowed,
            "constant_count": int(m.get("constant_count") or 0),
            "replay_ok": bool(m.get("replay_ok")),
            "source_sha256": cres.get("source_sha256"),
            "olean_sha256": cres.get("olean_sha256"),
            "stderr_tail": "",
        })

    return violations, file_results, kernel_theorems, kernel_defns, ambiguous_short_names, golden_summary


def audit_lean_suite(
    lean_dir: Optional[Path] = None,
    *,
    run_lean: bool = False,
    lean_cmd: str = "",
    wsl_lean: bool = False,
    profile: str = "cae",
    allow_static_bypass_for_kernel_test: bool = False,
) -> Dict[str, Any]:
    """核验纯核 Lean 4 骨架：词法/AST 静态预检（失败即硬短路）+ 受控真内核 KernelAudit.lean 校验。"""
    if wsl_lean and not run_lean:
        raise GateError(
            "INVALID_ARG",
            "--wsl-lean 必须配合 --run-lean 使用，不能单独传入",
        )
    if allow_static_bypass_for_kernel_test and not run_lean:
        raise GateError(
            "INVALID_STATIC_BYPASS",
            "allow_static_bypass_for_kernel_test 仅允许配合 run_lean=True 用于真内核对抗测试，禁止离线跳过静态预检",
        )
    prof = profile if profile in PROFILE_LEAN_MODULES else "cae"
    root = _reject_links(lean_dir or _default_lean_dir(), label="Lean 目录")
    if not root.is_dir():
        raise GateError("LEAN_DIR_MISSING", f"Lean 目录不存在: {root}")
    is_default_dir = (lean_dir is None) or (root.resolve() == _default_lean_dir().resolve())
    all_lean_files = sorted(p for p in root.glob("*.lean") if _is_link_or_reparse(p) or p.is_file())
    if is_default_dir and prof in PROFILE_LEAN_MODULES:
        allowed_mods = set(PROFILE_LEAN_MODULES[prof])
        lean_files = [p for p in all_lean_files if p.stem in allowed_mods]
    else:
        lean_files = all_lean_files
    if not lean_files:
        raise GateError("LEAN_FILES_MISSING", f"Lean 目录下未找到 .lean 文件: {root}")

    valid_lean_files, violations = _validate_local_lean_file_set(lean_files)

    local_modules: Set[str] = {p.stem for p in valid_lean_files}
    allowed_imports: Set[str] = {"Init"} | local_modules
    static_local_deps: Dict[str, Set[str]] = {p.stem: set() for p in valid_lean_files}

    theorem_index: Dict[str, List[str]] = {}
    public_theorem_index: Dict[str, List[str]] = {}
    structure_index: Dict[str, List[str]] = {}
    inductive_index: Dict[str, List[str]] = {}
    nonempty_witnesses: Dict[str, List[str]] = {}
    raw_sources: Dict[str, str] = {}
    source_paths: Dict[str, str] = {}
    source_hashes: Dict[str, str] = {}
    source_hash_records: Dict[str, Dict[str, Any]] = {}

    for fpath in valid_lean_files:
        raw_bytes = fpath.read_bytes()
        hrec = compute_bytes_hashes(raw_bytes, fpath)
        raw = raw_bytes.decode("utf-8-sig", errors="replace")
        raw_sources[fpath.name] = raw
        source_paths[fpath.stem] = str(fpath.resolve())
        source_hashes[fpath.stem] = hrec["artifact_sha256"]
        source_hash_records[fpath.stem] = hrec
        cleaned = _strip_lean_comments_and_strings(raw)
        module = fpath.stem

        if not allow_static_bypass_for_kernel_test:
            violations.extend(_check_set_option_lexical(cleaned, fpath.name))
            m_auto = re.search(r"(?m)^\s*set_option\s+autoImplicit\s+false\s*$", cleaned)
            m_first_decl = re.search(
                r"(?m)^\s*(?:@\[[^\]]*\]\s*)*(?:private\s+|protected\s+|noncomputable\s+)*"
                r"(?:theorem|lemma|def|abbrev|structure|inductive|class|instance|axiom|opaque|example)\b",
                cleaned,
            )
            if m_auto is not None and m_first_decl is not None and m_auto.start() > m_first_decl.start():
                violations.append({
                    "file": fpath.name,
                    "line": cleaned.count("\n", 0, m_auto.start()) + 1,
                    "code": "LATE_AUTO_IMPLICIT_OPTION",
                    "detail": f"{fpath.name} 将 `set_option autoImplicit false` 置于首个声明之后，前序声明可能受隐式自动绑定污染",
                })
            elif is_default_dir and not m_auto:
                violations.append({
                    "file": fpath.name,
                    "line": 1,
                    "code": "MISSING_AUTO_IMPLICIT_FALSE",
                    "detail": f"内置纯核 Lean 骨架 {fpath.name} 必须在首个声明之前显式声明独占行 `set_option autoImplicit false`",
                })
            for m_imp in _LEAN_IMPORT_RE.finditer(cleaned):
                target_mod = m_imp.group(1)
                imp_lineno = cleaned.count("\n", 0, m_imp.start()) + 1
                top = target_mod.split(".", 1)[0]
                if top in FORBIDDEN_LEAN_IMPORTS or target_mod not in allowed_imports:
                    violations.append({
                        "file": fpath.name,
                        "line": imp_lineno,
                        "code": "FORBIDDEN_IMPORT",
                        "detail": f"零依赖纯核 Lean 骨架禁止外部导入: import {target_mod}（白名单: {sorted(allowed_imports)}）",
                    })
                elif target_mod != "Init" and target_mod in local_modules:
                    static_local_deps.setdefault(module, set()).add(target_mod)
            for m_attr in _FORBIDDEN_LEAN_ATTR_RE.finditer(cleaned):
                attr_lineno = cleaned.count("\n", 0, m_attr.start()) + 1
                violations.append({
                    "file": fpath.name,
                    "line": attr_lineno,
                    "code": "FORBIDDEN_LEAN_ATTR",
                    "detail": f"禁止使用初始化器或元编程属性标注: {m_attr.group(0)}",
                })
            for lineno, line in enumerate(cleaned.splitlines(), 1):
                if "«" in line or "»" in line:
                    violations.append({
                        "file": fpath.name,
                        "line": lineno,
                        "code": "FORBIDDEN_QUOTED_IDENT",
                        "detail": "纯核 Lean 骨架禁止使用法式引号标识符 «...» 以防绕过定理索引与公理核验",
                    })
                if re.search(r"(?<![A-Za-z0-9_'.])#(?:exit|eval|reduce)\b", line):
                    violations.append({
                        "file": fpath.name,
                        "line": lineno,
                        "code": "FORBIDDEN_LEAN_DIRECTIVE",
                        "detail": "禁止使用 #exit 提前截断内核检查或 #eval / #reduce 在编译期执行求值",
                    })
                for tok in FORBIDDEN_LEAN_TOKENS:
                    if re.search(rf"(?<![A-Za-z0-9_'])\b{re.escape(tok)}\b(?![A-Za-z0-9_'])", line):
                        violations.append({
                            "file": fpath.name,
                            "line": lineno,
                            "code": "FORBIDDEN_LEAN_TOKEN",
                            "detail": f"检测到禁止词元 '{tok}'",
                        })
                m_shadow = re.match(
                    r"^\s*(?:@\[[^\]]*\]\s*)*(?:private\s+|protected\s+)?(?:def|abbrev|structure|inductive|class)\s+([A-Za-z_][A-Za-z0-9_']*)\b",
                    line,
                )
                if m_shadow and m_shadow.group(1) in RESERVED_LOGIC_NAMES:
                    violations.append({
                        "file": fpath.name,
                        "line": lineno,
                        "code": "FORBIDDEN_SHADOW_RESERVED_NAME",
                        "detail": f"禁止在模块内重定义阴影核心逻辑保留名 '{m_shadow.group(1)}'",
                    })

        structs = re.findall(r"(?m)^\s*(?:@\[[^\]]*\]\s*)*(?:private\s+|protected\s+)?(?:structure|class)\s+([A-Za-z_][A-Za-z0-9_']*)\b", cleaned)
        inductives = re.findall(r"(?m)^\s*(?:@\[[^\]]*\]\s*)*(?:private\s+|protected\s+)?inductive\s+([A-Za-z_][A-Za-z0-9_']*)\b", cleaned)
        all_theorems = re.findall(r"(?m)^\s*(?:@\[[^\]]*\]\s*)*(?:private\s+|protected\s+)?theorem\s+([A-Za-z_][A-Za-z0-9_']*)\b", cleaned)
        pub_theorems = re.findall(r"(?m)^\s*(?:@\[[^\]]*\]\s*)*(?:protected\s+)?theorem\s+([A-Za-z_][A-Za-z0-9_']*)\b", cleaned)
        structure_index[module] = structs
        inductive_index[module] = inductives
        theorem_index[module] = all_theorems
        public_theorem_index[module] = pub_theorems

        if not allow_static_bypass_for_kernel_test:
            seen_type_names: Set[str] = set()
            for tname in (*structs, *inductives):
                if tname in seen_type_names:
                    violations.append({
                        "file": fpath.name,
                        "line": 1,
                        "code": "DUPLICATE_TYPE_NAME",
                        "detail": f"同一文件内禁止重复声明同名类型 '{tname}'（防跨命名空间错绑 Nonempty 见证）",
                    })
                seen_type_names.add(tname)

            decl_blocks = re.split(
                r"(?m)(?=^\s*(?:@\[[^\]]*\]\s*)*(?:private\s+|protected\s+)?(?:theorem|example|def|abbrev|structure|class|inductive|namespace|end)\b)",
                cleaned,
            )

            vacuous_aliases = _collect_vacuous_local_aliases(decl_blocks)
            witness_hits: List[str] = []
            for sname in structs:
                hit = _find_strict_nonempty_witness(decl_blocks, sname, vacuous_aliases=vacuous_aliases)
                if hit:
                    witness_hits.append(f"{sname}:{hit}")
                else:
                    violations.append({
                        "file": fpath.name,
                        "line": 1,
                        "code": "MISSING_NONEMPTY_WITNESS",
                        "detail": f"正面结构体 {sname} 缺少零前提绑定器、类型严格为 Nonempty {sname} 的构造性实例定理",
                    })
            for iname in inductives:
                ctors = _parse_inductive_ctors(decl_blocks, iname)
                if not ctors:
                    violations.append({
                        "file": fpath.name,
                        "line": 1,
                        "code": "EMPTY_INDUCTIVE_TYPE",
                        "detail": f"归纳类型 {iname} 不含任何构造子，存在空类型退化风险",
                    })
                hit = _find_strict_nonempty_witness(decl_blocks, iname, vacuous_aliases=vacuous_aliases)
                if hit:
                    witness_hits.append(f"{iname}:{hit}")
                else:
                    violations.append({
                        "file": fpath.name,
                        "line": 1,
                        "code": "MISSING_NONEMPTY_WITNESS",
                        "detail": f"归纳类型 {iname} 缺少零前提绑定器的构造性 Nonempty 实例定理",
                    })
            nonempty_witnesses[module] = witness_hits

            if module == "LogicCore":
                role_ctors = _parse_inductive_ctors(decl_blocks, "ObjectiveRole")
                lean_role_set = {_camel_to_snake(c) for c in role_ctors}
                if lean_role_set != set(OBJECTIVE_ROLES):
                    violations.append({
                        "file": fpath.name,
                        "line": 1,
                        "code": "ROLE_DRIFT",
                        "detail": (
                            f"LogicCore.ObjectiveRole 构造子集合 {sorted(lean_role_set)} "
                            f"与状态机 OBJECTIVE_ROLES {sorted(OBJECTIVE_ROLES)} 不一致"
                        ),
                    })
            if module in REQUIRED_THEOREMS and (is_default_dir or module == "LogicCore"):
                pub_set = set(pub_theorems)
                for req in REQUIRED_THEOREMS[module]:
                    if req not in pub_set:
                        violations.append({
                            "file": fpath.name,
                            "line": 1,
                            "code": "MISSING_REQUIRED_THEOREM",
                            "detail": f"模块 {module} 缺少契约必含公开定理: {req}",
                        })
        else:
            nonempty_witnesses[module] = []

    if is_default_dir:
        present_modules = {p.stem for p in lean_files}
        for core_mod in PROFILE_LEAN_MODULES[prof]:
            if core_mod not in present_modules:
                violations.append({
                    "file": f"{core_mod}.lean",
                    "line": 1,
                    "code": "MISSING_CORE_MODULE",
                    "detail": f"默认骨架目录（profile={prof}）缺少核心 Lean 模块: {core_mod}.lean",
                })

    compile_order: List[str] = [p.stem for p in valid_lean_files]
    compile_lean_files: List[Path] = list(valid_lean_files)
    if not allow_static_bypass_for_kernel_test and valid_lean_files:
        ordered_mods, cycle_mods = _topo_sort_lean_modules(
            [p.stem for p in valid_lean_files],
            static_local_deps,
        )
        if cycle_mods:
            compile_order = []
            for cm in cycle_mods:
                violations.append({
                    "file": f"{cm}.lean",
                    "line": 1,
                    "code": "CYCLIC_LEAN_IMPORT",
                    "detail": f"检测到同目录 Lean 模块循环导入（含自导入）: {', '.join(cycle_mods)}",
                })
        else:
            compile_order = ordered_mods
            by_mod = {p.stem: p for p in valid_lean_files}
            compile_lean_files = [by_mod[m] for m in ordered_mods]

    static_ok = len(violations) == 0
    compiler_info: Dict[str, Any] = {
        "requested": bool(run_lean),
        "executed": False,
        "status": "not_requested",
        "executable": None,
        "version": None,
        "driver_sha256": KERNEL_AUDIT_DRIVER_SHA256,
        "transport": "wsl" if wsl_lean else "native",
        "files": [],
    }
    kernel_theorems: Dict[str, Dict[str, Any]] = {}
    kernel_defns: Dict[str, List[str]] = {}
    ambiguous_short_names: Dict[str, List[str]] = {}
    default_expected_golden_cnt = (
        sum(len(BUILTIN_GOLDEN_TYPE_HASHES.get(m, {})) for m in PROFILE_LEAN_MODULES[prof])
        if is_default_dir
        else len(LOGIC_CORE_GOLDEN_TYPE_HASHES)
    )
    golden_summary: Dict[str, Any] = {
        "expected_version_prefix": GOLDEN_LEAN_VERSION_PREFIX,
        "detected_version": None,
        "checked": False,
        "checked_count": 0,
        "expected_count": default_expected_golden_cnt,
        "checked_modules": [],
        "status": "not_requested",
    }

    effective_local_deps: Dict[str, Set[str]] = {m: set(ds) for m, ds in static_local_deps.items()}

    # 静态预检硬短路：一旦静态预检失败，严禁启动真实 Lean 编译器执行不可信源码
    if run_lean and not static_ok:
        compiler_info["status"] = "skipped_due_to_static_violations"
    elif run_lean:
        driver_path, verified_driver_bytes = _verify_kernel_driver_bytes()
        verified_driver_source = verified_driver_bytes.decode("utf-8")
        if wsl_lean:
            wsl_distro, distro_info = _select_wsl_distro()
            compiler_info["wsl_distro"] = wsl_distro
            compiler_info["wsl_distro_selection"] = distro_info
            if wsl_distro:
                probe_diag = _probe_wsl_lean_toolchain(wsl_distro)
            else:
                probe_diag = {
                    "transport": "wsl",
                    "lean_exe": None,
                    "version": None,
                    "libdir": None,
                    "failure": distro_info.get("failure") or "wsl_no_usable_distro",
                    "detail": distro_info.get("detail"),
                    "stderr_tail": distro_info.get("stderr_tail", ""),
                    "elapsed_sec": 0.0,
                }
            lean_exe = probe_diag.get("lean_exe")
        else:
            wsl_distro = None
            probe_diag = {}
            lean_exe = _find_lean_executable(lean_cmd)
            if not lean_exe:
                probe_diag = {"transport": "native", "failure": "lean_not_found", "detail": "本机未找到 lean 可执行文件"}

        probe_failure = probe_diag.get("failure")
        if not lean_exe and probe_failure in (None, "lean_not_found"):
            compiler_info["status"] = "not_installed"
            compiler_info["probe"] = probe_diag
        elif not lean_exe:
            compiler_info["status"] = "failed"
            compiler_info["probe"] = probe_diag
            code, detail = _LEAN_PROBE_FAILURE_CODES.get(probe_failure, ("LEAN_PROBE_FAILED", "Lean 工具链探测失败"))
            violations.append({
                "file": "KernelAudit.lean",
                "line": 1,
                "code": code,
                "detail": f"{detail}：{probe_diag.get('detail') or probe_failure}",
            })
        else:
            if wsl_lean:
                ver, libdir = probe_diag.get("version"), probe_diag.get("libdir")
            else:
                ver, libdir = _probe_lean_version_and_libdir(lean_exe=lean_exe, use_wsl=False, diagnostics=probe_diag)
            compiler_info["executable"] = f"wsl:{lean_exe}" if wsl_lean else lean_exe
            compiler_info["version"] = ver
            if probe_diag:
                compiler_info["probe"] = probe_diag
            if not libdir:
                compiler_info["status"] = "failed"
                code, detail = _LEAN_PROBE_FAILURE_CODES.get(
                    probe_diag.get("failure") or "lean_exec_failed",
                    ("LEAN_LIBDIR_UNAVAILABLE", "无法获取 Lean 标准库路径（lean --print-libdir）"),
                )
                violations.append({
                    "file": "KernelAudit.lean",
                    "line": 1,
                    "code": code,
                    "detail": detail if code == "LEAN_LIBDIR_UNAVAILABLE" else f"{detail}：{probe_diag.get('detail') or ''}".rstrip("："),
                })
            else:
                compiler_info["executed"] = True
                if wsl_lean:
                    krep = _run_kernel_audit_wsl(
                        compile_lean_files,
                        raw_sources,
                        driver_path,
                        lean_exe=lean_exe,
                        libdir=libdir,
                        allowed_import_modules=allowed_imports,
                        driver_source=verified_driver_source,
                        wsl_distro=wsl_distro,
                    )
                else:
                    krep = _run_kernel_audit_native(
                        compile_lean_files,
                        raw_sources,
                        driver_path,
                        lean_exe=lean_exe,
                        libdir=libdir,
                        allowed_import_modules=allowed_imports,
                        driver_source=verified_driver_source,
                    )
                k_viols, file_results, kernel_theorems, kernel_defns, ambiguous_short_names, golden_summary = _evaluate_kernel_audit_modules(
                    krep,
                    expected_modules=[p.stem for p in compile_lean_files],
                    allowed_import_modules=allowed_imports,
                    lean_version=ver,
                    is_default_dir=is_default_dir,
                )
                if isinstance(krep.get("compile_order"), list):
                    compile_order = [str(m) for m in krep["compile_order"]]
                if isinstance(krep.get("header_deps"), dict):
                    effective_local_deps = {
                        str(m): {str(d) for d in (ds or []) if str(d) in local_modules}
                        for m, ds in krep["header_deps"].items()
                    }
                violations.extend(k_viols)
                compiler_info["files"] = file_results
                compiler_info["golden_signature"] = golden_summary
                all_files_ok = bool(krep.get("ok")) and bool(file_results) and all(f["ok"] for f in file_results) and not k_viols
                compiler_info["status"] = "passed" if all_files_ok else "failed"

    local_direct_imports = {m: sorted(ds) for m, ds in sorted(effective_local_deps.items())}
    local_transitive_imports = _compute_transitive_local_imports(effective_local_deps)

    ast_ok = static_ok
    overall_ok = (len(violations) == 0) and (not run_lean or compiler_info["status"] == "passed")
    builtin_meta_source_hashes: List[str] = []
    default_dir = _default_lean_dir()
    if default_dir.is_dir():
        for bmod in sorted(BUILTIN_META_LEAN_MODULES):
            bp = default_dir / f"{bmod}.lean"
            if bp.is_file() and not _is_link_or_reparse(bp):
                try:
                    builtin_meta_source_hashes.append(compute_bytes_hashes(bp.read_bytes(), bp)["artifact_sha256"])
                except OSError:
                    pass

    return {
        "ok": overall_ok,
        "ast_gate_ok": ast_ok,
        "is_default_dir": is_default_dir,
        "builtin_meta_source_hashes": sorted(set(builtin_meta_source_hashes)),
        "lean_dir": str(root),
        "checked_files": [p.name for p in lean_files],
        "compile_order": compile_order,
        "local_direct_imports": local_direct_imports,
        "local_transitive_imports": local_transitive_imports,
        "source_paths": source_paths,
        "source_hashes": source_hashes,
        "source_hash_records": source_hash_records,
        "structures": structure_index,
        "inductives": inductive_index,
        "theorems": theorem_index,
        "public_theorems": public_theorem_index,
        "kernel_theorems": kernel_theorems,
        "kernel_defns": kernel_defns,
        "ambiguous_short_names": ambiguous_short_names,
        "nonempty_witnesses": nonempty_witnesses,
        "violation_count": len(violations),
        "violations": violations,
        "lean_compiler": compiler_info,
    }

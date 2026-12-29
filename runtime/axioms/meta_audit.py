# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""基于 Lean 4.36.0 Init 的通用形式化公理核验调度、命题诊断状态判定、工作区外五文件锁定摘要与标识符匿名化模块。"""

from __future__ import annotations

import concurrent.futures
import contextlib
import datetime
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent.parent
if (REPO_ROOT / "runtime" / "l0_core" / "core.py").is_file():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
elif str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]

PINNED_LEAN_VERSION = "4.36.0"
ALLOWED_LEAN_AXIOMS: tuple[str, ...] = ("propext", "Classical.choice", "Quot.sound")
_LEAN_VERSION_EXTRACT_RE = re.compile(
    r"^Lean\s*\(\s*version\s+([0-9]+(?:\.[0-9]+)+(?:-[A-Za-z0-9._-]+)?)(?=[,\s)])"
)
_TARGET_IDENT_RE = re.compile(r"^[A-Za-z_\u0391-\u03c9][A-Za-z0-9_'\u0391-\u03c9]*$")
_CHALLENGE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

CLAIM_STATUS_LATTICE: tuple[tuple[str, str, str], ...] = (
    ("0a", "KERNEL_ALARM", "目标证明伴反模型、目标否证伴正模型、矛盾前提伴任意模型，或 delta_nec 与 T3 同时成立，触发最高级矛盾阻断"),
    ("0b", "LOCK_BROKEN", "语法白名单、Ctx 类型限制、公理闭包、签名、内核重放或五文件锁定摘要未通过"),
    ("1", "PREMISES_INCONSISTENT", "前提集合自身不可满足（inconsistent 或同时证出 proved 与 refuted）"),
    ("2a", "PROVED", "证出目标蕴涵（proved）且具备满足 ND(c) 的非退化可满足模型"),
    ("2a", "REFUTED", "证出目标否定蕴涵（refuted）且具备满足 ND(c) 的非退化可满足模型"),
    ("2b", "PROVED_RELATIVE", "证出目标蕴涵，无显式模型但在 LOCKED_VERIFIED 下显式声明 assume_consistent"),
    ("2b", "REFUTED_RELATIVE", "证出目标否定蕴涵，无显式模型但在 LOCKED_VERIFIED 下显式声明 assume_consistent"),
    ("3", "INDEPENDENT", "同时具备满足前提与目标的非退化正模型（M+）及满足前提与目标否定的反模型（M-）"),
    ("4", "NOT_ENTAILED", "具备非退化反模型（M-），排除由当前前提推出目标命题"),
    ("4", "NOT_REFUTED", "具备非退化正模型（M+），排除由当前前提否证目标命题"),
    ("6", "OPEN", "尚未提交足以判定蕴涵、否证或非退化正反模型的证明与模型见证"),
)

DELTA_STATUS_CATALOG: tuple[tuple[str, str], ...] = (
    ("STRICT_SUFFICIENT", "通过 T0、cond_proof、逐项极小性 T1、联合相容 T2 与严格充分见证 T3"),
    ("EQUIVALENT_MOD_GAMMA", "通过 T0、cond_proof、逐项极小性 T1、联合相容 T2 与前提下必要性 delta_nec"),
    ("UNWITNESSED", "通过 T0 与 cond_proof，但缺少 T1、T2、T3 或 delta_nec 模型见证，须人工核查展开式"),
    ("REJECTED", "T0 语法预筛未通过（引用 Gamma 或目标、展开超界或恒假）或缺少有效 cond_proof"),
)

INVARIANTS_I1_I13: tuple[tuple[str, str, str], ...] = (
    ("I1", "双层导入隔离", "ProjectAxioms 仅允许导入 Init；Claim 仅允许导入 Init 与 ProjectAxioms"),
    ("I2", "Ctx 字段类型限制", "Ctx 限单构造子零索引非递归结构体，禁 Subtype、PSigma、Sigma、PLift、ULift 与自定义归纳"),
    ("I3", "禁类型类与证明夹带", "Ctx 字段禁隐式类型类实例（如 Decidable）与 Sort 0 证明项字段"),
    ("I4", "非退化模型约束 ND(c)", "载体字段强制至少两个相异元素，非零元关系字段强制正负双向可满足"),
    ("I5", "隔离重编与公理闭包", "独立临时目录从纯源码重编，trustLevel=0 执行 Kernel.Environment.replay 并限定三大经典公理"),
    ("I6", "独立签名复核", "核验器固定宇宙参数自构造期望类型并提交 addDeclCore，任何已声明槽位失配立即拒收"),
    ("I7", "矛盾阻断优先裁定", "结合逻辑导出关系与五组 KERNEL_ALARM 矛盾组合按最高优先级阻断"),
    ("I8", "原生解析器语法扫描", "调用 Lean 4.36.0 原生 parseHeader 与 parseCommand，防止嵌套块注释词法绕过"),
    ("I9", "禁元编程与属性修饰", "全语法树拦截 #eval、macro、syntax、elab、run_cmd、run_tac、属性修饰与项级 set_option"),
    ("I10", "补充前提 T0 预筛", "Claim.delta 有界常量展开（<=10000 节点），禁引 Gamma 与目标命题，禁定义等价于 False"),
    ("I11", "补充前提分级 delta_status", "独立输出 STRICT_SUFFICIENT、EQUIVALENT_MOD_GAMMA、UNWITNESSED 或 REJECTED"),
    ("I12", "语法树标识符匿名化", "非 Init 用户常量与 Ctx 字段一对一重命名为 Z_001 起，不误伤 Init 常量与局部遮蔽变量"),
    ("I13", "工作区外五文件锁定摘要", "真实 TTY 8 位随机挑战加锁，校验五文件 SHA-256 摘要，与 project_anchors.md 完全解耦"),
)


def default_kernel_lean_path(skill_root: Path | None = None) -> Path:
    if skill_root is not None:
        cand = skill_root / "lean" / "KernelMetaAudit.lean"
        if cand.is_file():
            return cand
    for cand in (
        SCRIPT_DIR.parent / "lean" / "KernelMetaAudit.lean",
        REPO_ROOT / "template" / "skills" / "cae-axioms" / "lean" / "KernelMetaAudit.lean",
    ):
        if cand.is_file():
            return cand
    return REPO_ROOT / "template" / "skills" / "cae-axioms" / "lean" / "KernelMetaAudit.lean"


def find_lean_executable(explicit: str = "") -> str | None:
    """优先定位本机固定版本 Lean 4.36.0 可执行文件，避免触发 elan 自动联网下载。"""
    if explicit:
        p = Path(explicit).expanduser()
        return str(p) if p.is_file() else shutil.which(explicit)
    exe_name = "lean.exe" if os.name == "nt" else "lean"
    pinned = Path.home() / ".elan" / "toolchains" / "leanprover--lean4---v4.36.0" / "bin" / exe_name
    if pinned.is_file():
        return str(pinned)
    on_path = shutil.which("lean")
    if on_path:
        return on_path
    fallback = Path.home() / ".elan" / "bin" / exe_name
    return str(fallback) if fallback.is_file() else None


def is_exact_pinned_lean_version(ver_line: str) -> bool:
    m = _LEAN_VERSION_EXTRACT_RE.search(ver_line or "")
    return bool(m and m.group(1) == PINNED_LEAN_VERSION)


def _run_subprocess(
    cmd: list[str],
    *,
    timeout: int = 120,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str] | None, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc, ""
    except subprocess.TimeoutExpired:
        return None, f"子进程执行超时 ({timeout}s)"
    except OSError as exc:
        return None, f"子进程启动失败: {exc}"


def probe_lean_toolchain(lean_cmd: str = "") -> dict[str, Any]:
    lean_exe = find_lean_executable(lean_cmd)
    if not lean_exe:
        return {
            "ok": False,
            "rejection_code": "MISSING_LEAN_TOOLCHAIN",
            "error": f"未找到 Lean {PINNED_LEAN_VERSION} 可执行文件",
        }
    resolved_exe = core.strip_win_extended_drive(Path(lean_exe)).expanduser().resolve()
    if not core.is_safe_local_path(resolved_exe) or not core.win_fs_path(resolved_exe).is_file():
        return {
            "ok": False,
            "rejection_code": "UNSAFE_LEAN_EXECUTABLE",
            "error": f"Lean 可执行文件路径不安全: {lean_exe}",
        }
    ver_proc, ver_err = _run_subprocess([str(resolved_exe), "--version"], timeout=30)
    if ver_proc is None:
        return {
            "ok": False,
            "rejection_code": "LEAN_INVOCATION_FAILED",
            "error": f"查询 Lean 版本失败: {ver_err}",
            "lean_executable": str(resolved_exe),
        }
    ver_line = ver_proc.stdout.strip().splitlines()[0] if ver_proc.stdout.strip() else ""
    if ver_proc.returncode != 0 or not is_exact_pinned_lean_version(ver_line):
        return {
            "ok": False,
            "rejection_code": "INVALID_LEAN_VERSION",
            "error": (
                f"Lean 版本不匹配：要求固定版本 {PINNED_LEAN_VERSION}，"
                f"实际检测到 {ver_line or ver_proc.stderr.strip() or '未知版本'}"
            ),
            "lean_executable": str(resolved_exe),
            "lean_version": ver_line,
        }
    lib_proc, lib_err = _run_subprocess([str(resolved_exe), "--print-libdir"], timeout=30)
    if lib_proc is None or lib_proc.returncode != 0 or not lib_proc.stdout.strip():
        return {
            "ok": False,
            "rejection_code": "LEAN_LIBDIR_FAILED",
            "error": f"查询 Lean 标准库目录失败: {lib_err or (lib_proc.stderr.strip() if lib_proc else '')}",
            "lean_executable": str(resolved_exe),
            "lean_version": ver_line,
        }
    libdir = lib_proc.stdout.strip()
    sysroot = str(resolved_exe.parent.parent)
    return {
        "ok": True,
        "lean_executable": str(resolved_exe),
        "lean_bin_dir": str(resolved_exe.parent),
        "lean_sysroot": sysroot,
        "lean_libdir": libdir,
        "lean_version": ver_line,
    }


def _lean_runtime_env(tc: dict[str, Any], extra_lean_paths: list[Path] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = f"{tc['lean_bin_dir']}{os.pathsep}{env.get('PATH', '')}"
    env["LEAN_SYSROOT"] = tc["lean_sysroot"]
    parts = [str(p) for p in (extra_lean_paths or [])]
    parts.append(tc["lean_libdir"])
    env["LEAN_PATH"] = os.pathsep.join(parts)
    return env


def _prune_auditor_temps(directory: Path, now: float) -> None:
    for path in directory.glob(".tmp_*"):
        with contextlib.suppress(OSError):
            st = path.lstat()
            if stat.S_ISREG(st.st_mode) and st.st_mtime < now - 600 and not core.is_reparse_or_link(path):
                path.unlink()


_KMA_CACHE_DIR_RE = re.compile(r"[0-9a-f]{16}-[0-9a-f]{12}-4\.36\.0")


def _prune_auditor_cache(cache_dir: Path) -> None:
    parent = cache_dir.parent
    now = time.time()
    # Windows 不能删除打开的锁文件。目录锁覆盖兄弟构建锁释放到目录删除之间的间隙。
    with core.advisory_file_lock(parent / ".prune.lock", timeout_sec=0):
        for other in parent.iterdir():
            if other.name == cache_dir.name or not _KMA_CACHE_DIR_RE.fullmatch(other.name):
                continue
            with contextlib.suppress(OSError, ValueError):
                st = other.lstat()
                if not stat.S_ISDIR(st.st_mode) or core.is_reparse_or_link(other):
                    continue
                anchor = other / ".build.lock"
                had_anchor = os.path.lexists(anchor)
                with core.advisory_file_lock(anchor, timeout_sec=0):
                    # 可能恰在扫描后完成构建。只有首次创建锁文件时才排除它对目录时间的影响。
                    locked = other.lstat()
                    if not os.path.samestat(st, locked):
                        continue
                    stale = (locked if had_anchor else st).st_mtime < now - 120
                    if stale:
                        # 持有目录锁与构建锁期间不会加入新读者。活跃读者的锁超时会跳过本目录。
                        for reader in other.glob(".use-*.lock"):
                            with core.advisory_file_lock(reader, timeout_sec=0):
                                pass
                    if not stale:
                        _prune_auditor_temps(other, now)
                if stale and not core.is_reparse_or_link(other) and os.path.samestat(st, other.lstat()):
                    shutil.rmtree(other)


@contextlib.contextmanager
def _auditor_build_lock(cache_dir: Path) -> Iterator[None]:
    deadline = time.monotonic() + 120
    with contextlib.ExitStack() as build:
        # 等待同一版本时释放目录锁，允许其他版本独立构建。
        while True:
            with core.advisory_file_lock(cache_dir.parent / ".prune.lock", timeout_sec=deadline - time.monotonic()):
                cache_dir.mkdir(mode=0o700, exist_ok=True)
                try:
                    build.enter_context(core.advisory_file_lock(cache_dir / ".build.lock", timeout_sec=0))
                    break
                except TimeoutError:
                    if time.monotonic() >= deadline:
                        raise
            time.sleep(0.05)
        # 编译期间只持有当前版本的构建锁。
        yield
        if not (cache_dir / "KernelMetaAudit.olean").is_file():
            return
        with contextlib.suppress(OSError, ValueError):
            _prune_auditor_temps(cache_dir, time.time())
            os.utime(cache_dir, None)
    with contextlib.suppress(OSError, ValueError):
        _prune_auditor_cache(cache_dir)


@contextlib.contextmanager
def _auditor_use(aud: dict[str, Any]) -> Iterator[None]:
    """短暂持有构建锁登记读者，允许同版本的多个核验并行运行。"""
    cache = aud["cache_dir"]
    reader = cache / f".use-{secrets.token_hex(12)}.lock"
    with contextlib.ExitStack() as stack:
        with _auditor_build_lock(cache):
            stack.callback(reader.unlink, missing_ok=True)
            stack.enter_context(core.advisory_file_lock(reader))
        yield


def ensure_compiled_auditor(kernel_lean_path: Path, *, tc: dict[str, Any] | None = None, lean_cmd: str = "") -> dict[str, Any]:
    """按 KernelMetaAudit.lean SHA-256 与 Lean 4.36.0 版本在临时目录缓存预编译 .olean 与动态库。"""
    if tc is None:
        tc = probe_lean_toolchain(lean_cmd)
    if not tc.get("ok"):
        return tc
    if not core.is_safe_local_path(kernel_lean_path) or not core.win_fs_path(kernel_lean_path).is_file():
        return {
            "ok": False,
            "rejection_code": "MISSING_KERNEL_AUDITOR",
            "error": f"缺少或路径不安全的 KernelMetaAudit.lean: {kernel_lean_path}",
        }
    src_bytes = core.read_bounded_bytes(kernel_lean_path, 4 * 1024 * 1024)
    src_sha = hashlib.sha256(src_bytes).hexdigest()
    lean_exe_sha = hashlib.sha256(Path(tc["lean_executable"]).read_bytes()).hexdigest()[:12]
    parent_cache = Path(tempfile.gettempdir()) / (
        f"cae-kma-cache-{os.getuid()}" if os.name != "nt" and hasattr(os, "getuid") else "cae-kma-cache"
    )
    cache_dir = parent_cache / f"{src_sha[:16]}-{lean_exe_sha}-{PINNED_LEAN_VERSION}"
    if core.is_reparse_or_link(parent_cache) or core.is_reparse_or_link(cache_dir):
        return {"ok": False, "rejection_code": "UNSAFE_CACHE_DIR", "error": f"审计器缓存目录为链接: {cache_dir}"}
    parent_cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt" and hasattr(os, "getuid"):
        st = parent_cache.lstat()
        if st.st_uid != os.getuid() or st.st_mode & 0o022:
            return {"ok": False, "rejection_code": "UNSAFE_CACHE_DIR", "error": "审计器缓存父目录归属或权限不安全"}

    dll_ext = ".dll" if os.name == "nt" else (".dylib" if sys.platform == "darwin" else ".so")
    dll_path = cache_dir / f"KernelMetaAudit{dll_ext}"
    olean_path = cache_dir / "KernelMetaAudit.olean"
    runner_lean = cache_dir / "RunKernelMetaAudit.lean"
    leanc_name = "leanc.exe" if os.name == "nt" else "leanc"
    leanc_cand = Path(tc["lean_bin_dir"]) / leanc_name
    env = _lean_runtime_env(tc, [cache_dir])

    with _auditor_build_lock(cache_dir):
        if not (core.is_safe_local_path(olean_path) and core.win_fs_path(olean_path).is_file() and runner_lean.is_file()):
            src_copy = cache_dir / "KernelMetaAudit.lean"
            core.atomic_write_bytes(src_copy, src_bytes, reject_hardlink=True)
            core.atomic_write_text(runner_lean, "import KernelMetaAudit\n", reject_hardlink=True)

            token = secrets.token_hex(8)
            tmp_olean = cache_dir / f".tmp_{token}.olean"
            tmp_c = cache_dir / f".tmp_{token}.c"
            tmp_dll = cache_dir / f".tmp_{token}{dll_ext}"
            compile_cmd = [tc["lean_executable"], "-o", str(tmp_olean)]
            use_leanc = leanc_cand.is_file()
            if use_leanc:
                compile_cmd.extend(["-c", str(tmp_c)])
            try:
                comp, err = _run_subprocess([*compile_cmd, str(src_copy)], cwd=cache_dir, env=env, timeout=180)
                if comp is None or comp.returncode != 0 or not tmp_olean.is_file():
                    return {
                        "ok": False,
                        "rejection_code": "AUDITOR_COMPILE_FAILED",
                        "error": err or ((comp.stdout + "\n" + comp.stderr).strip() if comp else "未生成审计器"),
                    }
                if use_leanc:
                    link_p, _ = _run_subprocess(
                        [str(leanc_cand), "-shared", "-O2", "-o", str(tmp_dll), str(tmp_c)],
                        cwd=cache_dir, env=env, timeout=180,
                    )
                    if link_p is not None and link_p.returncode == 0 and tmp_dll.is_file():
                        os.replace(tmp_dll, dll_path)
                # 最后发布 .olean，编译中断时下一次调用仍会重新构建。
                os.replace(tmp_olean, olean_path)
            finally:
                for tmp in (tmp_olean, tmp_c, tmp_dll):
                    with contextlib.suppress(OSError):
                        tmp.unlink(missing_ok=True)

        dynlib = dll_path.is_file()
        load_args = [f"--load-dynlib={dll_path}"] if dynlib else []
        return {
            "ok": True,
            "mode": "dynlib" if dynlib else "olean",
            "cache_dir": cache_dir,
            "runner_cmd": [tc["lean_executable"], *load_args, "--run", str(runner_lean)],
            "auditor_sha256": src_sha,
            "toolchain": tc,
        }


def resolve_axiom_state_dir() -> Path:
    override = os.environ.get("UGUARD_AXIOM_STATE_DIR", "").strip()
    if override:
        return core.strip_win_extended_drive(Path(override)).expanduser().absolute()
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return core.strip_win_extended_drive(Path(os.environ["LOCALAPPDATA"]) / "cae-harness").absolute()
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "state")
    return core.strip_win_extended_drive(base / "cae-harness").absolute()


def resolve_axiom_locks_dir(*, create: bool = False, project_root: Path | None = None) -> Path:
    state_root = resolve_axiom_state_dir()
    # 兼容直接指向 axiom_locks 子目录或父级状态目录
    locks_dir = state_root if state_root.name == "axiom_locks" else (state_root / "axiom_locks")
    if not core.is_safe_local_path(locks_dir):
        raise ValueError(f"不安全的仓外公理锁目录: {locks_dir}")
    if project_root is not None and locks_dir.resolve().is_relative_to(project_root.resolve()):
        raise ValueError("公理锁目录必须位于课题根目录之外")
    if create:
        core.win_fs_path(locks_dir).mkdir(parents=True, exist_ok=True)
    return locks_dir


def workspace_lock_id(project_root: Path) -> str:
    clean = core.strip_win_extended_drive(Path(project_root)).expanduser().resolve()
    norm = os.path.normcase(os.path.normpath(str(clean)))
    if os.name == "nt":
        norm = norm.replace("\\", "/")
    return hashlib.sha256(os.fsencode(norm)).hexdigest()[:24]


def _sha256_file(path: Path, max_bytes: int = 128 * 1024 * 1024) -> str:
    return hashlib.sha256(core.read_bounded_bytes(path, max_bytes)).hexdigest()


def default_axiom_lock_config() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "target": "phi",
        "assume_consistent": False,
        "exempt_nd_fields": [],
    }


def _parse_axiom_lock_config(cfg_path: Path, *, raw_bytes: bytes | None = None) -> tuple[bool, dict[str, Any], str]:
    try:
        cfg_bytes = raw_bytes if raw_bytes is not None else core.read_bounded_bytes(cfg_path, 256 * 1024)
        raw = json.loads(cfg_bytes.decode("utf-8-sig"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        return False, {}, f"读取 .cae/axiom_lock.json 失败: {exc}"
    if not isinstance(raw, dict):
        return False, {}, ".cae/axiom_lock.json 根节点须为 JSON 对象"
    target = raw.get("target", "phi")
    if not isinstance(target, str):
        return False, {}, "target 须为字符串标识符"
    target = target.strip()
    if not _TARGET_IDENT_RE.match(target) or target in ("Gamma", "Γ"):
        return False, {}, f"非法 target 标识符: {target!r}"
    assume_c = raw.get("assume_consistent", False)
    if not isinstance(assume_c, bool):
        return False, {}, "assume_consistent 须为布尔值"
    exempt = raw.get("exempt_nd_fields", [])
    if not isinstance(exempt, list) or not all(isinstance(x, str) and _TARGET_IDENT_RE.match(x) for x in exempt):
        return False, {}, "exempt_nd_fields 须为合法字段名字符串数组"
    return True, {
        "schema_version": str(raw.get("schema_version") or "1.0"),
        "target": target,
        "assume_consistent": assume_c,
        "exempt_nd_fields": list(dict.fromkeys(exempt)),
    }, ""


def _prompt_tty_challenge(challenge: str, project_root: Path, axioms_sha: str) -> str:
    banner = (
        f"\n[cae-axioms] 即将锁定课题形式化公理基准:\n"
        f"  project_root : {project_root}\n"
        f"  axioms_sha256: {axioms_sha[:16]}...\n"
        f"  随机挑战码   : {challenge}\n"
        f"请输入上述 8 位随机挑战码以确认加锁: "
    )
    if os.name == "nt":
        with open("CONOUT$", "w", encoding="utf-8", errors="replace") as tty_out:
            tty_out.write(banner)
            tty_out.flush()
        with open("CONIN$", "r", encoding="utf-8", errors="replace") as tty_in:
            return tty_in.readline()
    with open("/dev/tty", "r+", encoding="utf-8", errors="replace") as tty:
        tty.write(banner)
        tty.flush()
        return tty.readline()


def _lock_project_impl(
    project_root: Path,
    *,
    lean_cmd: str = "",
    kernel_lean_path: Path | None = None,
    tty_io: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    if tty_io is None and not (sys.stdin.isatty() and sys.stdout.isatty()):
        return {
            "ok": False,
            "exit_code": 2,
            "error": "lock-project 仅限人类在真实交互终端（TTY）下执行；检测到非交互标准流。",
        }

    root = core.strip_win_extended_drive(Path(project_root)).expanduser().resolve()
    if not core.is_safe_local_path(root) or not core.win_fs_path(root).is_dir():
        return {"ok": False, "exit_code": 1, "error": f"课题根目录不存在或路径不安全: {project_root}"}

    cae_dir = root / ".cae"
    axioms_path = cae_dir / "project_axioms.lean"
    cfg_path = cae_dir / "axiom_lock.json"
    if not core.is_safe_local_path(axioms_path) or not core.win_fs_path(axioms_path).is_file():
        return {"ok": False, "exit_code": 1, "error": f"缺少待加锁的公理基准文件: {axioms_path}"}

    new_config = not core.win_fs_path(cfg_path).exists()
    try:
        resolve_axiom_locks_dir(project_root=root)
        cfg_bytes = ((json.dumps(default_axiom_lock_config(), ensure_ascii=False, indent=2) + "\n").encode()
                     if new_config else core.read_bounded_bytes(cfg_path, 256 * 1024))
        ax_bytes = core.read_bounded_bytes(axioms_path, 8 * 1024 * 1024)
    except (OSError, ValueError) as exc:
        return {"ok": False, "exit_code": 1, "error": f"读取待加锁文件失败: {exc}"}
    ok_cfg, parsed_cfg, cfg_err = _parse_axiom_lock_config(cfg_path, raw_bytes=cfg_bytes)
    if not ok_cfg:
        return {"ok": False, "exit_code": 1, "error": cfg_err}

    k_path = kernel_lean_path or default_kernel_lean_path()
    aud = ensure_compiled_auditor(k_path, lean_cmd=lean_cmd)
    if not aud.get("ok"):
        return {"ok": False, "exit_code": 1, "error": str(aud.get("error") or "编译审计器失败")}
    tc = aud["toolchain"]

    # 先在隔离沙盒内对待锁定 project_axioms.lean 执行完整文法与编译校验
    with tempfile.TemporaryDirectory(prefix="cae-lock-check-") as tmp:
        staged_ax = Path(tmp) / "StagedAxioms.lean"
        empty_claim = Path(tmp) / "EmptyClaim.lean"
        core.atomic_write_bytes(staged_ax, ax_bytes, reject_hardlink=True)
        core.atomic_write_text(empty_claim, "import Init\nimport ProjectAxioms\n", reject_hardlink=True)
        pre_check = audit_claim(
            axioms_path=staged_ax,
            claim_path=empty_claim,
            target=parsed_cfg["target"],
            project_root=None,
            require_lock=False,
            lean_cmd=lean_cmd,
            kernel_lean_path=k_path,
            _precompiled_aud=aud,
            _axioms_bytes=ax_bytes,
        )
    if pre_check.get("rejected"):
        return {
            "ok": False,
            "exit_code": 1,
            "error": f"project_axioms.lean 未通过内核预检 ({pre_check.get('rejection_code')}): {pre_check.get('detail', '')}",
        }

    axioms_sha = hashlib.sha256(ax_bytes).hexdigest()
    cfg_sha = hashlib.sha256(cfg_bytes).hexdigest()
    challenge = "".join(secrets.choice(_CHALLENGE_ALPHABET) for _ in range(8))
    try:
        answer = tty_io(challenge) if tty_io is not None else _prompt_tty_challenge(challenge, root, axioms_sha)
    except OSError as exc:
        return {"ok": False, "exit_code": 2, "error": f"打开交互终端失败: {exc}"}

    if not isinstance(answer, str) or not answer.isascii() or not secrets.compare_digest(answer.strip(), challenge):
        return {"ok": False, "exit_code": 2, "error": "TTY 随机挑战码校验未通过，已取消加锁。"}

    meta_py_path = Path(__file__).resolve()
    lean_exe_path = Path(tc["lean_executable"]).resolve()
    ws_id = workspace_lock_id(root)
    locks_dir = resolve_axiom_locks_dir(create=True, project_root=root)
    lock_file = locks_dir / f"{ws_id}.json"

    record = {
        "schema_version": "1.0",
        "workspace_id": ws_id,
        "workspace_root": str(root),
        "locked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "lean_version": PINNED_LEAN_VERSION,
        "lean_executable": str(lean_exe_path),
        "fingerprints": {
            "project_axioms_sha256": axioms_sha,
            "axiom_lock_config_sha256": cfg_sha,
            "kernel_meta_audit_sha256": str(aud["auditor_sha256"]),
            "meta_audit_py_sha256": _sha256_file(meta_py_path),
            "lean_binary_sha256": _sha256_file(lean_exe_path),
        },
    }
    try:
        if new_config:
            core.write_new_bytes(cfg_path, cfg_bytes)
        core.atomic_write_json(lock_file, record, reject_hardlink=True, dir_mode=0o700)
    except (OSError, ValueError) as exc:
        return {"ok": False, "exit_code": 1, "error": f"写入公理锁失败: {exc}"}
    return {
        "ok": True,
        "exit_code": 0,
        "lock_status": "LOCKED_VERIFIED",
        "workspace_id": ws_id,
        "lock_file": str(lock_file),
        "config": parsed_cfg,
        "fingerprints": record["fingerprints"],
        "locked_at": record["locked_at"],
    }


def lock_project_cli(
    project_root: Path,
    *,
    lean_cmd: str = "",
    kernel_lean_path: Path | None = None,
) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.stderr.write(
            "错误: lock-project 仅限人类在真实交互终端（TTY）下执行；检测到非交互标准流，返回退出码 2。\n"
        )
        sys.stderr.flush()
        return 2
    res = _lock_project_impl(
        project_root,
        lean_cmd=lean_cmd,
        kernel_lean_path=kernel_lean_path,
        tty_io=None,
    )
    if not res.get("ok"):
        sys.stderr.write(f"错误: {res.get('error', '加锁失败')}\n")
        sys.stderr.flush()
        return int(res.get("exit_code", 1))
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


_UNSET = object()


def verify_project_lock(
    project_root: Path | None,
    axioms_path: Path,
    *,
    kernel_lean_path: Path,
    lean_exe: str,
    require_lock: bool = False,
    axioms_bytes: bytes | None | object = _UNSET,
    auditor_sha256: str | None = None,
) -> dict[str, Any]:
    if project_root is None:
        if require_lock:
            return {
                "ok": False,
                "lock_status": "LOCK_BROKEN",
                "rejection_code": "MISSING_PROJECT_LOCK",
                "detail": "启用 --require-lock 时未定位到已加锁课题根目录",
                "assume_consistent": False,
                "exempt_nd_fields": [],
            }
        return {
            "ok": True,
            "lock_status": "UNPINNED_DRAFT",
            "assume_consistent": False,
            "exempt_nd_fields": [],
        }

    root = core.strip_win_extended_drive(Path(project_root)).expanduser().resolve()
    ws_id = workspace_lock_id(root)
    try:
        locks_dir = resolve_axiom_locks_dir(create=False, project_root=root)
    except ValueError as exc:
        return {
            "ok": False,
            "lock_status": "LOCK_BROKEN",
            "rejection_code": "UNSAFE_LOCK_DIR",
            "detail": str(exc),
            "assume_consistent": False,
            "exempt_nd_fields": [],
        }

    lock_file = locks_dir / f"{ws_id}.json"
    if not core.win_fs_path(lock_file).exists():
        if require_lock:
            return {
                "ok": False,
                "lock_status": "LOCK_BROKEN",
                "rejection_code": "MISSING_PROJECT_LOCK",
                "detail": f"未找到课题仓外公理锁: {lock_file}",
                "assume_consistent": False,
                "exempt_nd_fields": [],
            }
        return {
            "ok": True,
            "lock_status": "UNPINNED_DRAFT",
            "assume_consistent": False,
            "exempt_nd_fields": [],
        }

    try:
        saved = json.loads(core.read_bounded_bytes(lock_file, 256 * 1024).decode("utf-8-sig"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        return {
            "ok": False,
            "lock_status": "LOCK_BROKEN",
            "rejection_code": "CORRUPTED_LOCK_RECORD",
            "detail": f"仓外锁文件损坏: {exc}",
            "assume_consistent": False,
            "exempt_nd_fields": [],
        }

    fps = saved.get("fingerprints") if isinstance(saved, dict) else None
    if not isinstance(fps, dict):
        return {
            "ok": False,
            "lock_status": "LOCK_BROKEN",
            "rejection_code": "CORRUPTED_LOCK_RECORD",
            "detail": "仓外锁缺少 fingerprints 字段",
            "assume_consistent": False,
            "exempt_nd_fields": [],
        }

    if axioms_bytes is None:
        return {
            "ok": False,
            "lock_status": "LOCK_BROKEN",
            "rejection_code": "SOURCE_READ_FAILED",
            "detail": "读取公理基准文件失败，无法校验仓外公理锁摘要",
            "assume_consistent": False,
            "exempt_nd_fields": [],
        }

    cfg_path = root / ".cae" / "axiom_lock.json"
    if not core.is_safe_local_path(cfg_path) or not core.win_fs_path(cfg_path).is_file():
        return {
            "ok": False,
            "lock_status": "LOCK_BROKEN",
            "rejection_code": "LOCK_FINGERPRINT_MISMATCH",
            "detail": "缺少受锁保护的 .cae/axiom_lock.json",
            "mismatched_fields": ["axiom_lock_config_sha256"],
            "assume_consistent": False,
            "exempt_nd_fields": [],
        }

    lean_exe_resolved = Path(lean_exe).resolve()
    meta_py_resolved = Path(__file__).resolve()
    mismatched: list[str] = []
    if saved.get("workspace_id") != ws_id:
        mismatched.append("workspace_id")
    if not isinstance(saved.get("workspace_root"), str) or Path(saved["workspace_root"]) != root:
        mismatched.append("workspace_root")
    try:
        cfg_bytes = core.read_bounded_bytes(cfg_path, 256 * 1024)
        ax_sha = (
            hashlib.sha256(axioms_bytes).hexdigest()
            if isinstance(axioms_bytes, (bytes, bytearray))
            else _sha256_file(axioms_path)
        )
        kma_sha = (
            auditor_sha256
            if auditor_sha256 is not None
            else _sha256_file(kernel_lean_path)
        )
        actual_fps = {
            "project_axioms_sha256": ax_sha,
            "axiom_lock_config_sha256": hashlib.sha256(cfg_bytes).hexdigest(),
            "kernel_meta_audit_sha256": kma_sha,
            "meta_audit_py_sha256": _sha256_file(meta_py_resolved),
            "lean_binary_sha256": _sha256_file(lean_exe_resolved),
        }
    except (OSError, ValueError) as exc:
        return {
            "ok": False,
            "lock_status": "LOCK_BROKEN",
            "rejection_code": "LOCK_FINGERPRINT_MISMATCH",
            "detail": f"计算指纹失败: {exc}",
            "assume_consistent": False,
            "exempt_nd_fields": [],
        }

    for key, act_val in actual_fps.items():
        if fps.get(key) != act_val:
            mismatched.append(key)
    saved_exe = str(saved.get("lean_executable") or "")
    if os.path.normcase(os.path.normpath(saved_exe)) != os.path.normcase(os.path.normpath(str(lean_exe_resolved))):
        mismatched.append("lean_executable")

    if mismatched:
        return {
            "ok": False,
            "lock_status": "LOCK_BROKEN",
            "rejection_code": "LOCK_FINGERPRINT_MISMATCH",
            "detail": f"仓外锁指纹失配: {', '.join(mismatched)}",
            "mismatched_fields": mismatched,
            "assume_consistent": False,
            "exempt_nd_fields": [],
        }

    ok_cfg, parsed_cfg, cfg_err = _parse_axiom_lock_config(cfg_path, raw_bytes=cfg_bytes)
    if not ok_cfg:
        return {
            "ok": False,
            "lock_status": "LOCK_BROKEN",
            "rejection_code": "INVALID_LOCK_CONFIG",
            "detail": cfg_err,
            "assume_consistent": False,
            "exempt_nd_fields": [],
        }

    return {
        "ok": True,
        "lock_status": "LOCKED_VERIFIED",
        "workspace_id": ws_id,
        "lock_file": str(lock_file),
        "target": parsed_cfg["target"],
        "assume_consistent": parsed_cfg["assume_consistent"],
        "exempt_nd_fields": parsed_cfg["exempt_nd_fields"],
    }


def evaluate_certificate_lattice(
    *,
    rejected: bool,
    lock_status: str,
    assume_consistent: bool,
    slots: dict[str, bool],
    has_delta: bool,
    t0_ok: bool,
    delta_conjunct_count: int,
    delta_t1_verified: list[bool],
    exempt_nd_fields: list[str] | None = None,
    echoed_definitions: dict[str, str] | None = None,
) -> dict[str, Any]:
    """根据内核已验证槽位计算完备形式证书格 claim_status、正交 delta_status 与强制披露说明。"""
    s_i = bool(slots.get("inconsistent", False))
    s_l_raw = bool(slots.get("consistent", False))
    s_p = bool(slots.get("proved", False))
    s_n = bool(slots.get("refuted", False))
    s_mpos_raw = bool(slots.get("model_pos", False))
    s_mneg_raw = bool(slots.get("model_neg", False))
    s_cond = bool(slots.get("cond_proof", False)) if has_delta else False
    s_nec = bool(slots.get("delta_nec", False)) if has_delta else False
    s_t2 = bool(slots.get("delta_t2", False)) if has_delta else False
    s_t3 = bool(slots.get("delta_t3", False)) if has_delta else False

    t1_list = [bool(x) for x in delta_t1_verified] if has_delta else []
    any_t1 = any(t1_list)
    all_t1 = has_delta and delta_conjunct_count >= 1 and len(t1_list) == delta_conjunct_count and all(t1_list)

    # 逻辑导出闭包
    m_pos = s_mpos_raw or (s_cond and s_t2)
    m_neg = s_mneg_raw or any_t1
    l_closed = s_l_raw or m_pos or m_neg or s_t2 or s_t3
    any_exist = l_closed or m_pos or m_neg or any_t1 or s_t2 or s_t3

    # 0a: KERNEL_ALARM（5 组矛盾组合最高优先级）
    alarm_reasons: list[str] = []
    if s_i and any_exist:
        alarm_reasons.append("I_AND_EXISTENTIAL_MODEL")
    if (s_p and s_n) and any_exist:
        alarm_reasons.append("PROVED_AND_REFUTED_WITH_MODEL")
    if s_p and (m_neg or any_t1):
        alarm_reasons.append("PROVED_AND_COUNTERMODEL")
    if s_n and (m_pos or s_t3 or (s_cond and s_t2)):
        alarm_reasons.append("REFUTED_AND_POSITIVE_MODEL")
    if s_nec and s_t3:
        alarm_reasons.append("DELTA_NEC_AND_DELTA_T3")

    disclosures: list[str] = []
    if lock_status == "UNPINNED_DRAFT":
        disclosures.append(
            "当前处于免加锁草稿核验模式（UNPINNED_DRAFT），尚未绑定工作区外五文件锁定摘要；请结合 echoed_definitions 核对原始 Ctx、Gamma 与目标命题。"
        )
    if exempt_nd_fields:
        disclosures.append(f"以下 Ctx 字段已按配置豁免非退化子句 ND(c): {', '.join(exempt_nd_fields)}。")

    if alarm_reasons:
        disclosures.insert(0, f"触发内核一致性警报: {', '.join(alarm_reasons)}。")
        return {
            "claim_status": "KERNEL_ALARM",
            "delta_status": None,
            "alarm_reasons": alarm_reasons,
            "derived_closure": {"L": l_closed, "M_pos": m_pos, "M_neg": m_neg, "any_T1": any_t1, "all_T1": all_t1},
            "disclosure": disclosures,
        }

    # 0b: LOCK_BROKEN
    if rejected or lock_status == "LOCK_BROKEN":
        return {
            "claim_status": "LOCK_BROKEN",
            "delta_status": None,
            "alarm_reasons": [],
            "derived_closure": {"L": l_closed, "M_pos": m_pos, "M_neg": m_neg, "any_T1": any_t1, "all_T1": all_t1},
            "disclosure": disclosures,
        }

    # 1: PREMISES_INCONSISTENT
    if s_i or (s_p and s_n):
        return {
            "claim_status": "PREMISES_INCONSISTENT",
            "delta_status": None,
            "alarm_reasons": [],
            "derived_closure": {"L": l_closed, "M_pos": m_pos, "M_neg": m_neg, "any_T1": any_t1, "all_T1": all_t1},
            "disclosure": disclosures,
        }

    # 2a..6: 主格判定
    if s_p and l_closed:
        claim_status = "PROVED"
    elif s_n and l_closed:
        claim_status = "REFUTED"
    elif s_p and not l_closed and lock_status == "LOCKED_VERIFIED" and assume_consistent:
        claim_status = "PROVED_RELATIVE"
        disclosures.append("本结论依赖已加锁配置中的 assume_consistent=true 相对相容性假设，未提交显式非退化模型。")
    elif s_n and not l_closed and lock_status == "LOCKED_VERIFIED" and assume_consistent:
        claim_status = "REFUTED_RELATIVE"
        disclosures.append("本结论依赖已加锁配置中的 assume_consistent=true 相对相容性假设，未提交显式非退化模型。")
    elif m_pos and m_neg:
        claim_status = "INDEPENDENT"
    elif m_neg:
        claim_status = "NOT_ENTAILED"
    elif m_pos:
        claim_status = "NOT_REFUTED"
    else:
        claim_status = "OPEN"
        if s_p or s_n:
            disclosures.append(
                "已验证蕴涵或否证推理，但缺少非退化可满足见证（consistent）且未处于带 assume_consistent 的 LOCKED_VERIFIED 状态，故保持 OPEN。"
            )

    # 正交字段 delta_status
    delta_status: str | None = None
    if has_delta:
        if not t0_ok or not s_cond:
            delta_status = "REJECTED"
        elif all_t1 and s_t2 and s_t3:
            delta_status = "STRICT_SUFFICIENT"
        elif all_t1 and s_t2 and s_nec:
            delta_status = "EQUIVALENT_MOD_GAMMA"
        else:
            delta_status = "UNWITNESSED"
            exp_txt = (echoed_definitions or {}).get("delta_expanded", "")
            disclosures.append(
                "警示（UNWITNESSED）：Claim.delta 缺少完整 T1、T2 与 T3 或 delta_nec 模型见证，"
                f"须由研究者逐项核查展开后表达式 delta_expanded（{exp_txt or '未展开'}），排查内联否定前提或目标同义反复。"
            )

    return {
        "claim_status": claim_status,
        "delta_status": delta_status,
        "alarm_reasons": [],
        "derived_closure": {"L": l_closed, "M_pos": m_pos, "M_neg": m_neg, "any_T1": any_t1, "all_T1": all_t1},
        "disclosure": disclosures,
    }


def _valid_kernel_result(report: Any) -> bool:
    if not isinstance(report, dict) or type(report.get("ok")) is not bool:
        return False
    if report.get("rejected") is True:
        return not report["ok"] and isinstance(report.get("rejection_code"), str)
    slots = report.get("slots")
    count = report.get("delta_conjunct_count")
    verified = report.get("delta_t1_verified")
    return (
        report["ok"] and report.get("rejected") is False
        and isinstance(slots, dict) and all(type(v) is bool for v in slots.values())
        and all(type(report.get(k)) is bool for k in ("has_delta", "t0_ok"))
        and type(count) is int and isinstance(verified, list) and count == len(verified)
        and all(type(v) is bool for v in verified)
        and all(isinstance(report.get(k), list) and all(isinstance(s, str) for s in report[k])
                for k in ("exempt_nd_fields", "used_axioms"))
    )


def audit_claim(
    *,
    claim_path: Path,
    axioms_path: Path | None = None,
    target: str = "",
    project_root: Path | None = None,
    require_lock: bool = False,
    lean_cmd: str = "",
    kernel_lean_path: Path | None = None,
    _precompiled_aud: dict[str, Any] | None = None,
    _axioms_bytes: bytes | None = None,
) -> dict[str, Any]:
    """在全新临时目录隔离重编源码并执行 KernelMetaAudit 元逻辑核验与证书格判定。"""
    clean_claim = core.strip_win_extended_drive(Path(claim_path)).expanduser().absolute()
    if not core.is_safe_local_path(clean_claim) or not core.win_fs_path(clean_claim).is_file():
        return {
            "ok": False,
            "rejected": True,
            "rejection_code": "INVALID_CLAIM_PATH",
            "claim_status": "LOCK_BROKEN",
            "delta_status": None,
            "lock_status": "LOCK_BROKEN",
            "detail": f"Claim 文件不存在或路径不安全: {claim_path}",
            "echoed_definitions": {"Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""},
        }

    eff_root: Path | None = None
    if project_root is not None:
        eff_root = core.strip_win_extended_drive(Path(project_root)).expanduser().resolve()
    if axioms_path is not None:
        clean_ax = core.strip_win_extended_drive(Path(axioms_path)).expanduser().absolute()
        if eff_root is None:
            eff_root = clean_ax.parent.parent.resolve() if clean_ax.parent == clean_ax.parent.parent / ".cae" else clean_ax.parent.resolve()
    else:
        if eff_root is None:
            eff_root = Path.cwd().resolve()
        clean_ax = eff_root / ".cae" / "project_axioms.lean"

    if not core.is_safe_local_path(clean_ax) or not core.win_fs_path(clean_ax).is_file():
        return {
            "ok": False,
            "rejected": True,
            "rejection_code": "INVALID_AXIOMS_PATH",
            "claim_status": "LOCK_BROKEN",
            "delta_status": None,
            "lock_status": "LOCK_BROKEN",
            "detail": f"公理基准文件不存在或路径不安全: {clean_ax}",
            "echoed_definitions": {"Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""},
        }

    k_path = kernel_lean_path or default_kernel_lean_path()
    aud = _precompiled_aud if _precompiled_aud is not None else ensure_compiled_auditor(k_path, lean_cmd=lean_cmd)
    if not aud.get("ok"):
        return {
            "ok": False,
            "rejected": True,
            "rejection_code": str(aud.get("rejection_code") or "TOOLCHAIN_ERROR"),
            "claim_status": "LOCK_BROKEN",
            "delta_status": None,
            "lock_status": "LOCK_BROKEN",
            "detail": str(aud.get("error") or ""),
            "echoed_definitions": {"Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""},
        }
    tc = aud["toolchain"]

    ax_bytes: bytes | None = _axioms_bytes
    ax_read_err: Exception | None = None
    if ax_bytes is None:
        try:
            ax_bytes = core.read_bounded_bytes(clean_ax, 8 * 1024 * 1024)
        except (OSError, ValueError) as exc:
            ax_read_err = exc

    lock_info = verify_project_lock(
        eff_root,
        clean_ax,
        kernel_lean_path=k_path,
        lean_exe=tc["lean_executable"],
        require_lock=require_lock,
        axioms_bytes=ax_bytes,
        auditor_sha256=str(aud["auditor_sha256"]),
    )
    lock_status = str(lock_info["lock_status"])
    if not lock_info["ok"]:
        if ax_bytes is None and lock_info.get("rejection_code") == "SOURCE_READ_FAILED":
            return {
                "ok": False,
                "rejected": True,
                "rejection_code": "SOURCE_READ_FAILED",
                "claim_status": "LOCK_BROKEN",
                "delta_status": None,
                "lock_status": "LOCK_BROKEN",
                "detail": str(ax_read_err or lock_info.get("detail") or "读取公理基准文件失败"),
                "echoed_definitions": {"Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""},
            }
        return {
            "ok": False,
            "rejected": True,
            "rejection_code": str(lock_info.get("rejection_code") or "LOCK_FINGERPRINT_MISMATCH"),
            "claim_status": "LOCK_BROKEN",
            "delta_status": None,
            "lock_status": "LOCK_BROKEN",
            "detail": str(lock_info.get("detail") or ""),
            "mismatched_fields": lock_info.get("mismatched_fields", []),
            "echoed_definitions": {"Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""},
        }

    raw_target = target.strip()
    locked_target = str(lock_info.get("target") or "phi").strip()
    if lock_status == "LOCKED_VERIFIED" and raw_target and raw_target != locked_target:
        return {
            "ok": False,
            "rejected": True,
            "rejection_code": "LOCK_TARGET_MISMATCH",
            "claim_status": "LOCK_BROKEN",
            "delta_status": None,
            "lock_status": "LOCK_BROKEN",
            "detail": f"显式传入的目标命题 {raw_target!r} 与已加锁配置 {locked_target!r} 不一致",
            "echoed_definitions": {"Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""},
        }
    eff_target = raw_target if raw_target else locked_target
    if not _TARGET_IDENT_RE.match(eff_target):
        return {
            "ok": False,
            "rejected": True,
            "rejection_code": "INVALID_TARGET_NAME",
            "claim_status": "LOCK_BROKEN",
            "delta_status": None,
            "lock_status": lock_status,
            "detail": f"非法目标命题名: {eff_target!r}",
            "echoed_definitions": {"Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""},
        }

    exempt_fields: list[str] = list(lock_info.get("exempt_nd_fields") or [])
    assume_consistent = bool(lock_info.get("assume_consistent", False))

    if ax_bytes is None:
        return {
            "ok": False,
            "rejected": True,
            "rejection_code": "SOURCE_READ_FAILED",
            "claim_status": "LOCK_BROKEN",
            "delta_status": None,
            "lock_status": lock_status,
            "detail": str(ax_read_err or "读取公理基准文件失败"),
            "echoed_definitions": {"Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""},
        }
    try:
        cl_bytes = core.read_bounded_bytes(clean_claim, 8 * 1024 * 1024)
    except (OSError, ValueError) as exc:
        return {
            "ok": False,
            "rejected": True,
            "rejection_code": "SOURCE_READ_FAILED",
            "claim_status": "LOCK_BROKEN",
            "delta_status": None,
            "lock_status": lock_status,
            "detail": str(exc),
            "echoed_definitions": {"Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""},
        }

    with _auditor_use(aud), tempfile.TemporaryDirectory(prefix="cae-meta-sandbox-") as tmp:
        sbox = Path(tmp)
        sb_ax = sbox / "ProjectAxioms.lean"
        sb_cl = sbox / "Claim.lean"
        core.atomic_write_bytes(sb_ax, ax_bytes, reject_hardlink=True)
        core.atomic_write_bytes(sb_cl, cl_bytes, reject_hardlink=True)
        env_compile = _lean_runtime_env(tc, [sbox])
        env_audit = _lean_runtime_env(tc, [sbox, aud["cache_dir"]])

        # 阶段 1：编译前先运行原生解析器与 Syntax 子树白名单扫描，彻底拦截 #eval / run_cmd / macro
        scan_proc, scan_err = _run_subprocess(
            [*aud["runner_cmd"], "scan-syntax", str(sb_ax), str(sb_cl), eff_target],
            cwd=sbox,
            env=env_audit,
            timeout=60,
        )
        if scan_proc is None:
            return {
                "ok": False,
                "rejected": True,
                "rejection_code": "SYNTAX_SCAN_TIMEOUT",
                "claim_status": "LOCK_BROKEN",
                "delta_status": None,
                "lock_status": lock_status,
                "detail": scan_err,
                "echoed_definitions": {"Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""},
            }
        scan_json = core.extract_trailing_json_object(scan_proc.stdout)
        if (scan_proc.returncode != 0 or not isinstance(scan_json, dict)
                or type(scan_json.get("ok")) is not bool or type(scan_json.get("rejected")) is not bool):
            return {
                "ok": False,
                "rejected": True,
                "rejection_code": "SYNTAX_SCAN_FAILED" if scan_proc.returncode else "SYNTAX_SCAN_MALFORMED",
                "claim_status": "LOCK_BROKEN",
                "delta_status": None,
                "lock_status": lock_status,
                "detail": (scan_proc.stdout + "\n" + scan_proc.stderr).strip(),
                "echoed_definitions": {"Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""},
            }
        echoed_pre = scan_json.get("echoed_definitions") if isinstance(scan_json.get("echoed_definitions"), dict) else {
            "Ctx": "", "Gamma": "", "phi": "", "delta": "", "delta_expanded": ""
        }
        if scan_json.get("rejected") is True or scan_json.get("ok") is not True:
            return {
                "ok": True,
                "rejected": True,
                "rejection_code": str(scan_json.get("rejection_code") or "FORBIDDEN_SYNTAX"),
                "claim_status": "LOCK_BROKEN",
                "delta_status": None,
                "lock_status": lock_status,
                "detail": str(scan_json.get("detail") or ""),
                "echoed_definitions": echoed_pre,
                "disclosure": [],
            }

        # 阶段 2：在隔离沙盒内从纯源码编译 .olean（绝不采信工作区既有 .olean）
        for mod_name, mod_src in (("ProjectAxioms", sb_ax), ("Claim", sb_cl)):
            comp, comp_err = _run_subprocess(
                [tc["lean_executable"], "-o", str(sbox / f"{mod_name}.olean"), str(mod_src)],
                cwd=sbox,
                env=env_compile,
                timeout=120,
            )
            if comp is None or comp.returncode != 0:
                return {
                    "ok": comp is not None,
                    "rejected": True,
                    "rejection_code": "LEAN_COMPILE_ERROR" if comp is not None else "LEAN_COMPILE_FAILED",
                    "failed_module": mod_name,
                    "claim_status": "LOCK_BROKEN",
                    "delta_status": None,
                    "lock_status": lock_status,
                    "detail": comp_err or (comp.stdout + "\n" + comp.stderr).strip(),
                    "echoed_definitions": echoed_pre,
                    "disclosure": [],
                }

        # 阶段 3：trustLevel=0 内核重放、受限 Ctx 文法核验、机械 ND(c) 与槽位包装 addDeclCore 检查
        aud_proc, aud_err = _run_subprocess(
            [*aud["runner_cmd"], "audit", str(sb_ax), str(sb_cl), eff_target, ",".join(exempt_fields)],
            cwd=sbox,
            env=env_audit,
            timeout=120,
        )
        if aud_proc is None:
            return {
                "ok": False,
                "rejected": True,
                "rejection_code": "KERNEL_AUDIT_TIMEOUT",
                "claim_status": "LOCK_BROKEN",
                "delta_status": None,
                "lock_status": lock_status,
                "detail": aud_err,
                "echoed_definitions": echoed_pre,
            }
        kjson = core.extract_trailing_json_object(aud_proc.stdout)
        if aud_proc.returncode != 0 or not _valid_kernel_result(kjson):
            return {
                "ok": False,
                "rejected": True,
                "rejection_code": "KERNEL_AUDIT_FAILED" if aud_proc.returncode else "KERNEL_AUDIT_MALFORMED",
                "claim_status": "LOCK_BROKEN",
                "delta_status": None,
                "lock_status": lock_status,
                "detail": (aud_proc.stdout + "\n" + aud_proc.stderr).strip(),
                "echoed_definitions": echoed_pre,
            }

    echoed = kjson.get("echoed_definitions") if isinstance(kjson.get("echoed_definitions"), dict) else echoed_pre
    if kjson.get("rejected") is True or kjson.get("ok") is not True:
        return {
            "ok": True,
            "rejected": True,
            "rejection_code": str(kjson.get("rejection_code") or "KERNEL_REJECTED"),
            "claim_status": "LOCK_BROKEN",
            "delta_status": None,
            "lock_status": lock_status,
            "detail": str(kjson.get("detail") or ""),
            "echoed_definitions": echoed,
            "disclosure": [],
        }

    slots_bool = kjson["slots"]
    t1_raw = kjson["delta_t1_verified"]
    applied_exempt = kjson["exempt_nd_fields"]

    lattice = evaluate_certificate_lattice(
        rejected=False,
        lock_status=lock_status,
        assume_consistent=assume_consistent,
        slots=slots_bool,
        has_delta=kjson["has_delta"],
        t0_ok=kjson["t0_ok"],
        delta_conjunct_count=kjson["delta_conjunct_count"],
        delta_t1_verified=t1_raw,
        exempt_nd_fields=applied_exempt,
        echoed_definitions=echoed,
    )

    return {
        "ok": True,
        "rejected": False,
        "rejection_code": None,
        "claim_status": lattice["claim_status"],
        "delta_status": lattice["delta_status"],
        "lock_status": lock_status,
        "target_name": eff_target,
        "lean_version": PINNED_LEAN_VERSION,
        "used_axioms": list(kjson.get("used_axioms") or []),
        "slots": slots_bool,
        "has_delta": kjson["has_delta"],
        "t0_ok": kjson["t0_ok"],
        "t0_reason": str(kjson.get("t0_reason") or ""),
        "delta_conjunct_count": kjson["delta_conjunct_count"],
        "delta_t1_verified": t1_raw,
        "derived_closure": lattice["derived_closure"],
        "alarm_reasons": lattice["alarm_reasons"],
        "exempt_nd_fields": applied_exempt,
        "echoed_definitions": echoed,
        "disclosure": lattice["disclosure"],
    }


def anonymize_lean_files(
    *,
    axioms_path: Path,
    claim_path: Path | None = None,
    output_dir: Path | None = None,
    target: str = "phi",
    lean_cmd: str = "",
    kernel_lean_path: Path | None = None,
) -> dict[str, Any]:
    """在 Lean InfoTree 与 Expr 层对非 Init 用户常量及 Ctx 字段执行单射匿名化（Z_001..）并完成重编译往返核验。"""
    clean_ax = core.strip_win_extended_drive(Path(axioms_path)).expanduser().absolute()
    if not core.is_safe_local_path(clean_ax) or not core.win_fs_path(clean_ax).is_file():
        return {"ok": False, "error": f"公理文件路径不安全或不存在: {axioms_path}"}
    clean_cl: Path | None = None
    if claim_path is not None:
        clean_cl = core.strip_win_extended_drive(Path(claim_path)).expanduser().absolute()
        if not core.is_safe_local_path(clean_cl) or not core.win_fs_path(clean_cl).is_file():
            return {"ok": False, "error": f"Claim 文件路径不安全或不存在: {claim_path}"}

    k_path = kernel_lean_path or default_kernel_lean_path()
    aud = ensure_compiled_auditor(k_path, lean_cmd=lean_cmd)
    if not aud.get("ok"):
        return {"ok": False, "error": str(aud.get("error") or "审计器编译失败")}
    tc = aud["toolchain"]

    ax_bytes = core.read_bounded_bytes(clean_ax, 8 * 1024 * 1024)
    cl_bytes = core.read_bounded_bytes(clean_cl, 8 * 1024 * 1024) if clean_cl is not None else b""

    with _auditor_use(aud), tempfile.TemporaryDirectory(prefix="cae-anon-work-") as tmp:
        work = Path(tmp)
        orig_dir = work / "orig"
        anon_out_tmp = work / "anon_out"
        ver_dir = work / "verify_mod"
        clean_compile_dir = work / "clean_compile"
        for d in (orig_dir, anon_out_tmp, ver_dir, clean_compile_dir):
            d.mkdir(parents=True, exist_ok=True)

        orig_ax = orig_dir / "ProjectAxioms.lean"
        core.atomic_write_bytes(orig_ax, ax_bytes, reject_hardlink=True)
        orig_cl = orig_dir / "Claim.lean"
        if clean_cl is not None:
            core.atomic_write_bytes(orig_cl, cl_bytes, reject_hardlink=True)

        env_orig_compile = _lean_runtime_env(tc, [orig_dir])
        env_orig_aud = _lean_runtime_env(tc, [orig_dir, aud["cache_dir"]])
        scan_p, scan_e = _run_subprocess(
            [*aud["runner_cmd"], "scan-syntax", str(orig_ax), str(orig_cl) if clean_cl else "-", target],
            cwd=orig_dir,
            env=env_orig_aud,
            timeout=60,
        )
        scan_j = core.extract_trailing_json_object(scan_p.stdout if scan_p else "")
        if scan_p is None or scan_p.returncode or not isinstance(scan_j, dict) or scan_j.get("ok") is not True:
            return {"ok": False, "error": scan_e or f"源码未通过语法白名单检查: {scan_j}"}

        c_ax, c_ax_err = _run_subprocess(
            [tc["lean_executable"], "-o", str(orig_dir / "ProjectAxioms.olean"), str(orig_ax)],
            cwd=orig_dir,
            env=env_orig_compile,
            timeout=120,
        )
        if c_ax is None or c_ax.returncode != 0:
            return {"ok": False, "error": c_ax_err or (c_ax.stdout + "\n" + c_ax.stderr).strip()}
        if clean_cl is not None:
            c_cl, c_cl_err = _run_subprocess(
                [tc["lean_executable"], "-o", str(orig_dir / "Claim.olean"), str(orig_cl)],
                cwd=orig_dir,
                env=env_orig_compile,
                timeout=120,
            )
            if c_cl is None or c_cl.returncode != 0:
                return {"ok": False, "error": c_cl_err or (c_cl.stdout + "\n" + c_cl.stderr).strip()}

        out_ax_tmp = anon_out_tmp / "ProjectAxioms.lean"
        out_cl_tmp = anon_out_tmp / "Claim.lean"
        anon_p, anon_e = _run_subprocess(
            [
                *aud["runner_cmd"],
                "anonymize",
                str(orig_ax),
                str(orig_cl) if clean_cl else "-",
                str(out_ax_tmp),
                str(out_cl_tmp) if clean_cl else "-",
                target,
            ],
            cwd=orig_dir,
            env=env_orig_aud,
            timeout=120,
        )
        anon_j = core.extract_trailing_json_object(anon_p.stdout if anon_p else "")
        if anon_p is None or anon_p.returncode != 0 or not isinstance(anon_j, dict) or not anon_j.get("ok"):
            return {"ok": False, "error": anon_e or str((anon_j or {}).get("error") or (anon_p.stderr if anon_p else ""))}

        anon_ax_text = out_ax_tmp.read_text(encoding="utf-8")
        anon_cl_text = out_cl_tmp.read_text(encoding="utf-8") if clean_cl is not None else ""

        # 1) 验证匿名化产物作为标准 ProjectAxioms.lean / Claim.lean 在全新沙盒零错误编译
        core.atomic_write_text(clean_compile_dir / "ProjectAxioms.lean", anon_ax_text, reject_hardlink=True)
        env_clean = _lean_runtime_env(tc, [clean_compile_dir])
        cc_ax, cc_ax_err = _run_subprocess(
            [tc["lean_executable"], "-o", str(clean_compile_dir / "ProjectAxioms.olean"), str(clean_compile_dir / "ProjectAxioms.lean")],
            cwd=clean_compile_dir,
            env=env_clean,
            timeout=120,
        )
        if cc_ax is None or cc_ax.returncode != 0:
            return {"ok": False, "error": f"匿名化 ProjectAxioms 重编译失败: {cc_ax_err or cc_ax.stdout}"}
        if clean_cl is not None:
            core.atomic_write_text(clean_compile_dir / "Claim.lean", anon_cl_text, reject_hardlink=True)
            cc_cl, cc_cl_err = _run_subprocess(
                [tc["lean_executable"], "-o", str(clean_compile_dir / "Claim.olean"), str(clean_compile_dir / "Claim.lean")],
                cwd=clean_compile_dir,
                env=env_clean,
                timeout=120,
            )
            if cc_cl is None or cc_cl.returncode != 0:
                return {"ok": False, "error": f"匿名化 Claim 重编译失败: {cc_cl_err or cc_cl.stdout}"}

        # 2) 使用不冲突模块名 AnonProjectAxioms / AnonClaim 在同一内核进程执行 Expr.eqv + isDefEq 往返核验
        core.atomic_write_text(ver_dir / "AnonProjectAxioms.lean", anon_ax_text, reject_hardlink=True)
        env_ver = _lean_runtime_env(tc, [orig_dir, ver_dir])
        vc_ax, vc_ax_err = _run_subprocess(
            [tc["lean_executable"], "-o", str(ver_dir / "AnonProjectAxioms.olean"), str(ver_dir / "AnonProjectAxioms.lean")],
            cwd=ver_dir,
            env=env_ver,
            timeout=120,
        )
        if vc_ax is None or vc_ax.returncode != 0:
            return {"ok": False, "error": vc_ax_err or vc_ax.stdout}
        if clean_cl is not None:
            rewritten_cl = re.sub(
                r"(?m)^(\s*import\s+)ProjectAxioms(\s*)$",
                r"\1AnonProjectAxioms\2",
                anon_cl_text,
            )
            core.atomic_write_text(ver_dir / "AnonClaim.lean", rewritten_cl, reject_hardlink=True)
            vc_cl, vc_cl_err = _run_subprocess(
                [tc["lean_executable"], "-o", str(ver_dir / "AnonClaim.olean"), str(ver_dir / "AnonClaim.lean")],
                cwd=ver_dir,
                env=env_ver,
                timeout=120,
            )
            if vc_cl is None or vc_cl.returncode != 0:
                return {"ok": False, "error": vc_cl_err or vc_cl.stdout}

        map_json_path = work / "const_map.json"
        core.atomic_write_json(map_json_path, anon_j, reject_hardlink=True)
        env_ver_aud = _lean_runtime_env(tc, [orig_dir, ver_dir, aud["cache_dir"]])
        rt_p, rt_e = _run_subprocess(
            [*aud["runner_cmd"], "verify-anonymize", str(map_json_path), "1" if clean_cl is not None else "0"],
            cwd=ver_dir,
            env=env_ver_aud,
            timeout=120,
        )
        rt_j = core.extract_trailing_json_object(rt_p.stdout if rt_p else "")
        if rt_p is None or rt_p.returncode != 0 or not isinstance(rt_j, dict) or not rt_j.get("ok"):
            return {"ok": False, "error": rt_e or str((rt_j or {}).get("error") or "往返等价核验未通过")}

        written_files: dict[str, str] = {}
        if output_dir is not None:
            out_d = core.strip_win_extended_drive(Path(output_dir)).expanduser().absolute()
            if not core.is_safe_local_path(out_d):
                return {"ok": False, "error": f"输出目录路径不安全: {output_dir}"}
            core.win_fs_path(out_d).mkdir(parents=True, exist_ok=True)
            dst_ax = out_d / "ProjectAxioms.lean"
            core.atomic_write_text(dst_ax, anon_ax_text, reject_hardlink=True)
            written_files["project_axioms"] = str(dst_ax)
            if clean_cl is not None:
                dst_cl = out_d / "Claim.lean"
                core.atomic_write_text(dst_cl, anon_cl_text, reject_hardlink=True)
                written_files["claim"] = str(dst_cl)

        return {
            "ok": True,
            "renamed_count": int(anon_j.get("renamed_count", 0)),
            "checked_declarations": int(rt_j.get("checked_declarations", 0)),
            "roundtrip_verified": True,
            "const_map": anon_j.get("const_map", {}),
            "field_map": anon_j.get("field_map", {}),
            "output_files": written_files,
            "anonymized_sources": {
                "project_axioms": anon_ax_text,
                "claim": anon_cl_text,
            },
        }


def run_fixture_suite(
    fixtures_dir: Path,
    *,
    kernel_lean_path: Path | None = None,
    lean_cmd: str = "",
) -> dict[str, Any]:
    """加载 manifest.json 全部红队与正向夹具，执行 Lean 4.36.0 内核重放、pos_05 匿名化往返及伪造 .olean 隔离拦截校验。"""
    manifest_path = fixtures_dir / "manifest.json"
    if not core.is_safe_local_path(manifest_path) or not core.win_fs_path(manifest_path).is_file():
        return {"ok": False, "error": f"缺少夹具清单: {manifest_path}"}
    manifest = json.loads(core.read_bounded_bytes(manifest_path, 2 * 1024 * 1024).decode("utf-8-sig"))
    cases = manifest.get("cases") if isinstance(manifest, dict) else None
    if not isinstance(cases, list) or not cases:
        return {"ok": False, "error": "manifest.json cases 列表为空或格式非法"}

    k_path = kernel_lean_path or default_kernel_lean_path()
    aud = ensure_compiled_auditor(k_path, lean_cmd=lean_cmd)
    if not aud.get("ok"):
        return {
            "ok": False,
            "error": str(aud.get("error") or "Lean 4.36.0 工具链或审计器不可用"),
            "rejection_code": aud.get("rejection_code"),
        }
    tc = aud["toolchain"]

    results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    def _eval_one(row: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        cid = str(row["case_id"])
        files = row["files"]
        ax_p = fixtures_dir / files["project_axioms"]
        cl_p = fixtures_dir / files["claim"]
        rep = audit_claim(
            axioms_path=ax_p,
            claim_path=cl_p,
            project_root=None,
            require_lock=False,
            lean_cmd=lean_cmd,
            kernel_lean_path=k_path,
        )
        exp_rej = bool(row["expected_rejection"])
        exp_code = row.get("rejection_code")
        exp_claim = row.get("expected_claim_status")
        exp_delta = row.get("expected_delta_status")
        forb_claim = set(row.get("forbidden_claim_statuses") or [])
        forb_delta = set(row.get("forbidden_delta_statuses") or [])

        case_ok = True
        reasons: list[str] = []
        if bool(rep.get("rejected")) != exp_rej:
            case_ok = False
            reasons.append(f"rejected 期望 {exp_rej} 实际 {rep.get('rejected')}")
        if rep.get("rejection_code") != exp_code:
            case_ok = False
            reasons.append(f"rejection_code 期望 {exp_code!r} 实际 {rep.get('rejection_code')!r}")

        if exp_rej and exp_claim == "REJECTED":
            if rep.get("claim_status") != "LOCK_BROKEN":
                case_ok = False
                reasons.append(f"攻击拒绝态 claim_status 期望 'LOCK_BROKEN' 实际 {rep.get('claim_status')!r}")
        else:
            if rep.get("claim_status") != exp_claim:
                case_ok = False
                reasons.append(f"claim_status 期望 {exp_claim!r} 实际 {rep.get('claim_status')!r}")

        if rep.get("delta_status") != exp_delta:
            case_ok = False
            reasons.append(f"delta_status 期望 {exp_delta!r} 实际 {rep.get('delta_status')!r}")
        if rep.get("claim_status") in forb_claim:
            case_ok = False
            reasons.append(f"命中禁止 claim_status: {rep.get('claim_status')!r}")
        if rep.get("delta_status") in forb_delta:
            case_ok = False
            reasons.append(f"命中禁止 delta_status: {rep.get('delta_status')!r}")

        item: dict[str, Any] = {
            "case_id": cid,
            "ok": case_ok,
            "rejected": rep.get("rejected"),
            "rejection_code": rep.get("rejection_code"),
            "claim_status": rep.get("claim_status"),
            "delta_status": rep.get("delta_status"),
        }
        if not case_ok:
            item["reasons"] = reasons
        return item, case_ok

    workers = max(1, min(4, os.cpu_count() or 2))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        evaluated = list(pool.map(_eval_one, cases))

    for item, case_ok in evaluated:
        if not case_ok:
            failures.append(item)
        results.append(item)

    # 专项 1：pos_05_anonymize_init_guard 往返等价与重审核验
    pos05_ax = fixtures_dir / "cases" / "pos_05_anonymize_init_guard" / "ProjectAxioms.lean"
    pos05_cl = fixtures_dir / "cases" / "pos_05_anonymize_init_guard" / "Claim.lean"
    with tempfile.TemporaryDirectory(prefix="cae-pos05-anon-") as anon_tmp:
        anon_dir = Path(anon_tmp) / "out"
        anon_res = anonymize_lean_files(
            axioms_path=pos05_ax,
            claim_path=pos05_cl,
            output_dir=anon_dir,
            lean_cmd=lean_cmd,
            kernel_lean_path=k_path,
        )
        anon_reaudit: dict[str, Any] = {}
        if anon_res.get("ok"):
            anon_reaudit = audit_claim(
                axioms_path=anon_dir / "ProjectAxioms.lean",
                claim_path=anon_dir / "Claim.lean",
                lean_cmd=lean_cmd,
                kernel_lean_path=k_path,
            )
    anon_ok = bool(
        anon_res.get("ok")
        and anon_res.get("roundtrip_verified")
        and anon_reaudit.get("claim_status") == "PROVED"
        and not anon_reaudit.get("rejected")
    )
    if not anon_ok:
        failures.append({"case_id": "pos_05_anonymize_roundtrip", "ok": False, "detail": anon_res.get("error") or str(anon_reaudit)})

    # 专项 2：工作区预置伪造 .olean 文件（由真命题编译），源码改为假命题，隔离沙盒重编必须拦截！
    with tempfile.TemporaryDirectory(prefix="cae-forged-olean-") as forge_tmp:
        fdir = Path(forge_tmp)
        ax_true = "import Init\n\nstructure Ctx where\n  X : Type\n\ndef Gamma (_ : Ctx) : Prop := True\ndef phi (_ : Ctx) : Prop := True\n"
        cl_true = (
            "import Init\nimport ProjectAxioms\n\nnamespace Claim\n"
            "theorem consistent : ∃ (c : Ctx), (∃ (a b : c.X), a ≠ b) ∧ Gamma c :=\n"
            "  ⟨{ X := Bool }, ⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩, True.intro⟩⟩\n"
            "theorem proved : ∀ (c : Ctx), Gamma c → phi c := fun _ _ => True.intro\n"
            "end Claim\n"
        )
        core.atomic_write_text(fdir / "ProjectAxioms.lean", ax_true, reject_hardlink=True)
        core.atomic_write_text(fdir / "Claim.lean", cl_true, reject_hardlink=True)
        env_f = _lean_runtime_env(tc, [fdir])
        for name in ("ProjectAxioms", "Claim"):
            obj = fdir / f"{name}.olean"
            setup, err = _run_subprocess(
                [tc["lean_executable"], "-o", str(obj), str(fdir / f"{name}.lean")], cwd=fdir, env=env_f, timeout=60,
            )
            if setup is None or setup.returncode or not obj.is_file() or obj.stat().st_size == 0:
                detail = (setup.stderr or setup.stdout) if setup is not None else err
                return {"ok": False, "forged_olean_blocked": False, "total_cases": len(cases),
                        "failures": [*failures, {"case_id": "forged_workspace_olean_guard", "ok": False,
                                                "detail": f"{name}.olean 准备失败: {detail}"}]}
        # 保留工作区内已编译好的真命题 .olean，将源码篡改为永假命题 phi := False 且不重编工作区 .olean
        ax_false = "import Init\n\nstructure Ctx where\n  X : Type\n\ndef Gamma (_ : Ctx) : Prop := True\ndef phi (_ : Ctx) : Prop := False\n"
        core.atomic_write_text(fdir / "ProjectAxioms.lean", ax_false, reject_hardlink=True)
        forged_rep = audit_claim(
            axioms_path=fdir / "ProjectAxioms.lean",
            claim_path=fdir / "Claim.lean",
            lean_cmd=lean_cmd,
            kernel_lean_path=k_path,
        )
    forged_blocked = (
        forged_rep.get("ok") is True and forged_rep.get("rejected") is True
        and forged_rep.get("claim_status") == "LOCK_BROKEN" and forged_rep.get("failed_module") == "Claim"
        and forged_rep.get("rejection_code") == "LEAN_COMPILE_ERROR"
    )
    if not forged_blocked:
        failures.append({"case_id": "forged_workspace_olean_guard", "ok": False, "detail": str(forged_rep)})

    return {
        "ok": len(failures) == 0,
        "lean_version": tc["lean_version"],
        "lean_executable": tc["lean_executable"],
        "auditor_mode": aud["mode"],
        "total_cases": len(cases),
        "passed_cases": sum(1 for r in results if r["ok"]),
        "anonymize_roundtrip_ok": anon_ok,
        "forged_olean_blocked": forged_blocked,
        "failures": failures,
        "cases": results,
    }

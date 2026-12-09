#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""四端对称互调薄驱动 (peer_agent.py)。

提供单一纯标准库实现的 Antigravity、Codex、Claude Code 与 DeepSeek Harness 跨端对等调用驱动：
1. 真实账号登录态保护 (Zero-Fake-Home / No-Bare)：严禁伪造临时配置目录，保持系统级认证；
2. 四端原生 CLI 参数装配与读写沙箱边界；
3. 标准输入 (stdin) 写入与即时发送 EOF (stdin.close) 解耦；
4. 进程树级联终止 (Windows taskkill / POSIX killpg) 杜绝孤儿进程；
5. 原子结构化完工回执 (subagent_receipts/*.json, <= 2 KB)。
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


# ─────────────────────────────────────────────────────────────────────────────
# 常量定义与规范
# ─────────────────────────────────────────────────────────────────────────────

SUPPORTED_TARGETS = frozenset({"agy", "antigravity", "codex", "claude", "dsh", "deepseek"})

RECEIPT_SCHEMA_VERSION = 1
RECEIPT_MAX_BYTES = 2048


def canonical_target_name(target: str) -> str:
    """归一化目标代理端名称。"""
    t = target.strip().lower()
    if t in ("agy", "antigravity"):
        return "agy"
    if t in ("dsh", "deepseek"):
        return "dsh"
    if t in ("codex", "claude"):
        return t
    raise ValueError(f"不支持的目标代理端: {target} (有效值: agy, codex, claude, dsh)")


def resolve_target_binary(canon: str) -> str:
    """解析目标客户端真实可执行文件路径（兼容 PATH 未收录的标准用户级安装位置与 Windows .CMD/.EXE）。"""
    found = shutil.which(canon)
    if found:
        return found
    home = Path.home()
    local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
    candidates_map: Dict[str, Sequence[Path]] = {
        "agy": (
            home / ".gemini" / "bin" / ("agy.exe" if os.name == "nt" else "agy"),
            local_app / "Programs" / "antigravity" / "bin" / "agy.cmd",
            local_app / "Programs" / "Antigravity" / "bin" / "agy.cmd",
        ),
        "codex": (
            home / ".local" / "share" / "codex-package" / "bin" / ("codex.exe" if os.name == "nt" else "codex"),
            home / ".local" / "bin" / ("codex.exe" if os.name == "nt" else "codex"),
        ),
        "claude": (
            home / ".local" / "bin" / ("claude.exe" if os.name == "nt" else "claude"),
        ),
        "dsh": (
            local_app / "Programs" / "DeepSeek Harness" / "resources" / "runtime" / "cli" / "bin" / "dsh.CMD",
            home / ".local" / "bin" / ("dsh.cmd" if os.name == "nt" else "dsh"),
        ),
    }
    for cand in candidates_map.get(canon, ()):
        if cand.is_file():
            return str(cand)
    return canon


# ─────────────────────────────────────────────────────────────────────────────
# 进程树跨平台级联终止
# ─────────────────────────────────────────────────────────────────────────────

def terminate_process_tree(pid: int) -> None:
    """跨平台干净级联终止子进程树，杜绝游离孤儿进程。"""
    if not isinstance(pid, int) or pid <= 0:
        return
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass
    else:
        try:
            pgid = os.getpgid(pid)
            os.killpg(pgid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            try:
                os.kill(pid, signal.SIGTERM)
            except (OSError, ProcessLookupError):
                pass


def kill_process_tree(pid: int) -> None:
    """强制终止子进程树别名。"""
    terminate_process_tree(pid)


# ─────────────────────────────────────────────────────────────────────────────
# CLI 参数装配器 (契约装配，零伪造配置目录)
# ─────────────────────────────────────────────────────────────────────────────

def build_command(
    target: str,
    prompt: str = "",
    *,
    model: str = "",
    effort: str = "",
    headed: bool = False,
    skills: bool = True,
    readonly: bool = True,
    resume: str = "",
    cwd: str = ".",
    timeout: float = 0,
) -> List[str]:
    """依据目标客户端原生规范装配子进程启动命令。"""
    canon = canonical_target_name(target)
    cmd: List[str] = []

    if canon == "agy":
        cmd.append("agy")
        if headed:
            cmd.append("-i")
            if model:
                cmd.extend(["--model", model])
            if effort:
                cmd.extend(["--effort", effort])
            if resume:
                cmd.extend(["--resume", resume])
            if prompt:
                cmd.append(prompt)
        else:
            timeout_str = f"{int(timeout)}s" if timeout > 0 else "0s"
            cmd.extend([
                "-p",
                "--input-format", "stream-json",
                "--output-format", "stream-json",
                "--print-timeout", timeout_str,
            ])
            if not skills:
                cmd.append("--disable-slash-commands")
            if readonly:
                cmd.extend(["--mode", "plan", "--sandbox"])
            else:
                cmd.extend(["--mode", "accept-edits"])
            if model:
                cmd.extend(["--model", model])
            if effort:
                cmd.extend(["--effort", effort])
            if resume:
                cmd.extend(["--resume", resume])

    elif canon == "codex":
        cmd.append("codex")
        if headed:
            cmd.extend(["-C", str(cwd)])
            if model:
                cmd.extend(["-m", model])
            if effort:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            if prompt:
                cmd.append(prompt)
        else:
            cmd.extend(["exec", "--json"])
            cmd.extend(["-s", "read-only" if readonly else "workspace-write"])
            cmd.extend(["-c", 'approval_policy="never"'])
            cmd.append("--skip-git-repo-check")
            cmd.extend(["-C", str(cwd)])
            if effort:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            if model:
                cmd.extend(["-m", model])
            if not skills:
                cmd.extend(["-c", "features.skills=false"])
            if resume:
                cmd.extend(["resume", resume])
            else:
                cmd.append("--ephemeral")

    elif canon == "claude":
        cmd.append("claude")
        if headed:
            cmd.append("--desktop")
        else:
            # 铁律：严禁添加 --bare，否则切断系统 Keychain/OAuth 登录态
            cmd.extend(["-p", "--output-format", "stream-json", "--verbose"])
            if not skills:
                cmd.append("--disable-slash-commands")
            if readonly:
                cmd.extend(["--permission-mode", "dontAsk", "--tools", "Read,Grep,Glob"])
            else:
                cmd.extend(["--permission-mode", "acceptEdits"])
            if model:
                cmd.extend(["--model", model])
            if effort:
                cmd.extend(["--effort", effort])
            if resume:
                cmd.extend(["--resume", resume])
            else:
                cmd.append("--no-session-persistence")

    elif canon == "dsh":
        cmd.append("dsh")
        if headed:
            cmd.append("tui")
        else:
            cmd.extend(["--profile", "headless", "--json"])
            cmd.extend(["--permission-mode", "read-only" if readonly else "workspace-write"])
            cmd.extend(["--approval-policy", "never"])
            if model or effort:
                patch: Dict[str, Any] = {}
                if model:
                    patch["model"] = model
                if effort:
                    patch["reasoningEffort"] = effort
                cmd.extend(["--patch", json.dumps(patch)])

    return cmd


# ─────────────────────────────────────────────────────────────────────────────
# 原子完工回执 (<= 2 KB 刚性预算落盘)
# ─────────────────────────────────────────────────────────────────────────────

def write_atomic_receipt(cwd: Path, receipt_data: Dict[str, Any]) -> Path:
    """原子落盘完工回执至 subagent_receipts/ 目录，严格控制在 2048 字节以内。"""
    receipt_dir = cwd / "subagent_receipts"
    receipt_dir.mkdir(parents=True, exist_ok=True)

    ts_slug = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    target = str(receipt_data.get("target") or "unknown")
    rid = str(receipt_data.get("receipt_id") or uuid.uuid4().hex[:8])
    filename = f"{ts_slug}_{target}_{rid}.json"
    target_path = receipt_dir / filename

    raw_json = json.dumps(receipt_data, ensure_ascii=False, indent=2).encode("utf-8")
    if len(raw_json) > RECEIPT_MAX_BYTES:
        trimmed = dict(receipt_data)
        summary = str(trimmed.get("summary") or "")
        excess = len(raw_json) - RECEIPT_MAX_BYTES + 32
        trimmed["summary"] = summary[:max(0, len(summary) - excess)] + "..."
        if "key_findings" in trimmed and isinstance(trimmed["key_findings"], list):
            trimmed["key_findings"] = trimmed["key_findings"][:2]
        raw_json = json.dumps(trimmed, ensure_ascii=False, indent=2).encode("utf-8")
        if len(raw_json) > RECEIPT_MAX_BYTES:
            trimmed["summary"] = trimmed["summary"][:120] + "..."
            trimmed.pop("key_findings", None)
            raw_json = json.dumps(trimmed, ensure_ascii=False).encode("utf-8")

    fd, tmp_file = tempfile.mkstemp(prefix=".rcpt_", suffix=".tmp", dir=str(receipt_dir))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw_json)
        os.replace(tmp_file, target_path)
    finally:
        if os.path.exists(tmp_file):
            try:
                os.unlink(tmp_file)
            except OSError:
                pass

    return target_path


# ─────────────────────────────────────────────────────────────────────────────
# 核心执行引擎 (流式读取、stdin EOF、级联终止)
# ─────────────────────────────────────────────────────────────────────────────

def run_peer_agent(
    target: str,
    prompt: str,
    *,
    model: str = "",
    effort: str = "",
    headed: bool = False,
    skills: bool = True,
    readonly: bool = True,
    resume: str = "",
    cwd: str = ".",
    timeout: float = 0,
    dry_run: bool = False,
) -> Tuple[int, Dict[str, Any]]:
    """启动跨端对等子代理并完成执行生命周期。"""
    cmd = build_command(
        target,
        prompt,
        model=model,
        effort=effort,
        headed=headed,
        skills=skills,
        readonly=readonly,
        resume=resume,
        cwd=cwd,
        timeout=timeout,
    )

    work_path = Path(cwd).resolve()
    canon_target = canonical_target_name(target)
    ts_now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    receipt_id = f"rcpt_{int(time.time())}_{canon_target}_{uuid.uuid4().hex[:6]}"

    if dry_run:
        dry_payload = {
            "status": "dry_run",
            "target": canon_target,
            "cmd": cmd,
            "cwd": str(work_path),
            "readonly": readonly,
            "skills": skills,
            "timeout": timeout,
        }
        print(json.dumps(dry_payload, ensure_ascii=False, indent=2))
        return 0, dry_payload

    start_time = time.monotonic()
    proc: Optional[subprocess.Popen] = None
    stdout_chunks: List[str] = []
    stderr_chunks: List[str] = []
    exit_code = 1
    cancelled = threading.Event()

    def _cleanup_handler(signum: Any = None, frame: Any = None) -> None:
        cancelled.set()
        if proc and proc.pid:
            terminate_process_tree(proc.pid)

    old_sigint = signal.signal(signal.SIGINT, _cleanup_handler) if hasattr(signal, "SIGINT") else None
    old_sigterm = signal.signal(signal.SIGTERM, _cleanup_handler) if hasattr(signal, "SIGTERM") else None

    # 保留真实账号环境变量，严禁注入临时虚假 CODEX_HOME / CLAUDE_CONFIG_DIR / DSH_HOME
    safe_env = os.environ.copy()
    exec_cmd = list(cmd)
    if exec_cmd:
        exec_cmd[0] = resolve_target_binary(canon_target)

    temp_patch_file: Optional[str] = None
    if canon_target == "dsh" and not headed:
        if "--patch" in exec_cmd:
            p_idx = exec_cmd.index("--patch")
            if p_idx + 1 < len(exec_cmd):
                raw_patch = exec_cmd[p_idx + 1]
                if raw_patch.startswith("{"):
                    try:
                        p_obj = json.loads(raw_patch)
                    except ValueError:
                        p_obj = {}
                    patch_overlay = [
                        {
                            "id": "agent-default-model",
                            "name": "@deepseek-ai/dsh-agent-default-model",
                            "config": p_obj,
                        }
                    ]
                    p_fd, temp_patch_file = tempfile.mkstemp(prefix="dsh_peer_", suffix=".json")
                    with os.fdopen(p_fd, "w", encoding="utf-8") as pf:
                        json.dump(patch_overlay, pf, ensure_ascii=False)
                    exec_cmd[p_idx + 1] = temp_patch_file
        if exec_cmd[-1] != "-":
            exec_cmd.append("-")

    try:
        if headed:
            proc = subprocess.Popen(
                exec_cmd,
                cwd=str(work_path),
                env=safe_env,
            )
            wait_timeout = timeout if timeout > 0 else None
            try:
                exit_code = proc.wait(timeout=wait_timeout)
            except subprocess.TimeoutExpired:
                terminate_process_tree(proc.pid)
                exit_code = 124
        else:
            proc = subprocess.Popen(
                exec_cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(work_path),
                env=safe_env,
                text=True,
                encoding="utf-8",
                errors="replace",
            )

            # 写入提示词并立即发送 EOF (stdin.close)；agy stream-json 封装为单行 NDJSON
            if proc.stdin:
                try:
                    if prompt:
                        stdin_payload = (
                            json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
                            if canon_target == "agy"
                            else prompt
                        )
                        proc.stdin.write(stdin_payload)
                        proc.stdin.flush()
                finally:
                    proc.stdin.close()

            # 读取标准输出与标准错误
            def _read_stream(stream: io.TextIOBase, sink: List[str]) -> None:
                try:
                    for line in iter(stream.readline, ""):
                        sink.append(line)
                        sys.stdout.write(line)
                        sys.stdout.flush()
                except (OSError, ValueError):
                    pass
                finally:
                    with contextlib.suppress(Exception):
                        stream.close()

            t_out = threading.Thread(target=_read_stream, args=(proc.stdout, stdout_chunks), daemon=True)
            t_err = threading.Thread(target=_read_stream, args=(proc.stderr, stderr_chunks), daemon=True)
            t_out.start()
            t_err.start()

            wait_timeout = timeout if timeout > 0 else None
            try:
                exit_code = proc.wait(timeout=wait_timeout)
            except subprocess.TimeoutExpired:
                terminate_process_tree(proc.pid)
                exit_code = 124
            t_out.join(timeout=2.0)
            t_err.join(timeout=2.0)

    except KeyboardInterrupt:
        if proc and proc.pid:
            terminate_process_tree(proc.pid)
        exit_code = 130
        raise
    finally:
        if temp_patch_file and os.path.exists(temp_patch_file):
            with contextlib.suppress(OSError):
                os.unlink(temp_patch_file)
        if old_sigint is not None:
            signal.signal(signal.SIGINT, old_sigint)
        if old_sigterm is not None:
            signal.signal(signal.SIGTERM, old_sigterm)

    duration_sec = round(time.monotonic() - start_time, 2)
    raw_out = "".join(stdout_chunks).strip()
    raw_err = "".join(stderr_chunks).strip()

    # 提取结构化摘要
    summary = "执行完成。" if exit_code == 0 else f"子进程退出，返回码: {exit_code}"
    key_findings: List[Dict[str, Any]] = []

    if raw_out:
        lines = [line.strip() for line in raw_out.splitlines() if line.strip()]
        for l in reversed(lines):
            if l.startswith("{") and l.endswith("}"):
                try:
                    parsed = json.loads(l)
                    if isinstance(parsed, dict) and "content" in parsed:
                        summary = str(parsed["content"])[:300]
                        break
                    if isinstance(parsed, dict) and "summary" in parsed:
                        summary = str(parsed["summary"])[:300]
                        break
                except Exception:
                    continue
        if summary == "执行完成。" and lines:
            summary = lines[-1][:300]

    receipt_doc: Dict[str, Any] = {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "receipt_id": receipt_id,
        "timestamp": ts_now,
        "target": canon_target,
        "model": model,
        "effort": effort,
        "readonly": readonly,
        "exit_code": exit_code,
        "duration_sec": duration_sec,
        "summary": summary,
        "key_findings": key_findings,
    }

    try:
        write_atomic_receipt(work_path, receipt_doc)
    except Exception as exc:
        sys.stderr.write(f"完工回执落盘告警: {exc}\n")

    return exit_code, receipt_doc


# ─────────────────────────────────────────────────────────────────────────────
# 命令行接口解析 (CLI Argument Parser)
# ─────────────────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    """构建 peer_agent CLI 命令行解析器。"""
    parser = argparse.ArgumentParser(
        prog="peer_agent.py",
        description="四端真实账号对称互调薄驱动 (Antigravity / Codex / Claude Code / DeepSeek Harness)。",
    )
    parser.add_argument(
        "--target",
        required=True,
        choices=["agy", "antigravity", "codex", "claude", "dsh", "deepseek"],
        help="目标对等子代理端代号 (agy|codex|claude|dsh)",
    )
    parser.add_argument(
        "--prompt",
        default="",
        help="任务提示词。若未显式指定，则从标准输入 (sys.stdin) 完整读取",
    )
    parser.add_argument(
        "--model",
        default="",
        help="指定调用的模型标识 (可选)",
    )
    parser.add_argument(
        "--effort",
        default="",
        help="推理努力度挡位 (low|medium|high|xhigh 等)",
    )

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--headless", action="store_true", default=True, help="无头后台静默执行 (默认)")
    mode_group.add_argument("--headed", action="store_true", default=False, help="唤起有头交互式终端或桌面客户端")

    skill_group = parser.add_mutually_exclusive_group()
    skill_group.add_argument("--skills", action="store_true", default=True, help="携带领域技能上下文 (默认)")
    skill_group.add_argument("--no-skills", action="store_true", default=False, help="关闭技能注入")

    perm_group = parser.add_mutually_exclusive_group()
    perm_group.add_argument("--readonly", action="store_true", default=True, help="只读沙箱权限 (默认)")
    perm_group.add_argument("--writable", action="store_true", default=False, help="允许工作区写入权限")

    parser.add_argument("--resume", default="", help="恢复既有会话上下文 ID")
    parser.add_argument("--cwd", default=".", help="指定执行的工作区目录 (默认当前目录)")
    parser.add_argument(
        "--timeout",
        type=float,
        default=0.0,
        help="任务回合硬超时秒数 (默认 0：无死超时，等待回合自然结束)",
    )
    parser.add_argument("--dry-run", action="store_true", help="仅装配打印命令行参数，不实际拉起进程")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """主程序入口。"""
    parser = build_parser()
    args = parser.parse_args(argv)

    prompt = args.prompt
    if not prompt:
        if not sys.stdin.isatty():
            try:
                prompt = sys.stdin.read()
            except Exception:
                prompt = ""

    ret, _ = run_peer_agent(
        target=args.target,
        prompt=prompt,
        model=args.model,
        effort=args.effort,
        headed=args.headed,
        skills=not args.no_skills,
        readonly=not args.writable,
        resume=args.resume,
        cwd=args.cwd,
        timeout=args.timeout,
        dry_run=args.dry_run,
    )
    return ret


if __name__ == "__main__":
    sys.exit(main())

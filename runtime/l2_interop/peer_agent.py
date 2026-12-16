#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""四端跨端协作命令行入口（Python 3.14 标准库）。

核心行为：
1. --card 生成零上下文离线临时 HTML 选型卡，stdout 严格小于 200 字节；
2. 单层防递归（UGUARD_PEER_DEPTH=1），启动前预检可执行文件、工作目录与凭据就绪态；
3. 子进程原始 stream-json 写入独立日志，不向调用方 stdout 输出原始流，最终答复完整保存不截断；
4. 超时或中断时跨平台级联回收进程树；遇配额耗尽或凭据缺失立即终止子进程。
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import os
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
if (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file() and str(_SCRIPTS.parent.parent) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
    from runtime.l2_interop import catalog, select_card
except ImportError:
    import catalog  # type: ignore[no-redef]
    import core  # type: ignore[no-redef]
    import select_card  # type: ignore[no-redef]

core.ensure_utf8_stdio()

PRESETS: dict[str, tuple[bool, bool, bool]] = {
    # preset -> (headless, readonly, skills)
    "review": (True, True, True),
    "clean": (True, True, False),
    "work": (True, False, True),
    "interactive": (False, False, True),
}

_STOP_ERROR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("quota_exhausted", re.compile(r"\b(?:quota_exhausted|rate_limit_exceeded|insufficient_quota|usage limit reached)\b", re.I)),
    ("insufficient_balance", re.compile(r"\b(?:insufficient_balance|balance_insufficient|payment required)\b", re.I)),
    ("missing_credential", re.compile(r"\b(?:missing_credential|authentication_error|invalid_api_key|not logged in)\b", re.I)),
)


def apply_preset(
    preset: str,
    *,
    headless: bool | None = None,
    readonly: bool | None = None,
    skills: bool | None = None,
) -> tuple[bool, bool, bool]:
    p = (preset or "review").strip().lower()
    if p not in PRESETS:
        raise ValueError(f"无效的 preset: {preset}")
    h, r, s = PRESETS[p]
    return (h if headless is None else headless, r if readonly is None else readonly, s if skills is None else skills)


def terminate_process_tree(pid: int) -> None:
    if not isinstance(pid, int) or pid <= 0:
        return
    if sys.platform == "win32":
        with contextlib.suppress(OSError):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    else:
        with contextlib.suppress(OSError, ProcessLookupError):
            pgid = os.getpgid(pid)
            os.killpg(pgid, signal.SIGTERM) if pgid == pid else os.kill(pid, signal.SIGTERM)


def _kill_and_reap(proc: subprocess.Popen[str]) -> None:
    terminate_process_tree(proc.pid)
    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            proc.kill()
        if os.name == "posix":
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(OSError):
            proc.wait(timeout=2.0)


def build_dsh_patch_overlay(*, model: str = "", effort: str = "", dsh_auth: str = "native") -> list[dict[str, Any]]:
    """构造供 DSH `0.2.2+ / 0.3.0+` `--patch <file.json>` 使用的覆盖层数组。"""
    overlay: list[dict[str, Any]] = []
    patch_cfg: dict[str, Any] = {}
    if dsh_auth == "account":
        overlay.extend({"id": name, "disabled": False} for name in ("credentials", "authorization", "deepseek-account"))
        patch_cfg["provider"] = "deepseek-account"
    elif dsh_auth == "saved":
        overlay.extend({"id": name, "disabled": False} for name in ("credentials", "authorization"))
        patch_cfg["provider"] = "deepseek-official"
    if model:
        patch_cfg["model"] = model
    if effort:
        patch_cfg["reasoningEffort"] = effort
    if patch_cfg:
        if ("reasoningEffort" in patch_cfg or "provider" in patch_cfg) and not model:
            raise ValueError("DSH 指定推理挡位或认证覆盖时必须同时指定 --model")
        overlay.append({"id": "agent-default-model", "config": patch_cfg})
    return overlay


def build_command(
    target: str,
    prompt: str = "",
    *,
    binary: str = "",
    model: str = "",
    effort: str = "",
    headed: bool = False,
    skills: bool = True,
    readonly: bool = True,
    resume: str = "",
    cwd: str = ".",
    timeout: float = 0,
    dsh_auth: str = "native",
    dsh_patch_path: str = "",
) -> list[str]:
    canon = catalog.canonical_target(target)
    exe = binary or canon
    cmd: list[str] = [exe]

    if canon == "agy":
        if not headed:
            cmd.extend(["-p", "", "--input-format", "stream-json", "--output-format", "stream-json", "--print-timeout", f"{int(timeout)}s" if timeout > 0 else "0s"])
            if not skills:
                cmd.append("--disable-slash-commands")
        cmd.extend(["--mode", "plan", "--sandbox"] if readonly else ["--mode", "accept-edits"])
        if model:
            cmd.extend(["--model", model])
        if effort:
            cmd.extend(["--effort", effort])
        if resume:
            cmd.extend(["--resume", resume])
        if headed and prompt:
            cmd.extend(["-i=" + prompt] if prompt.startswith("-") else ["-i", prompt])

    elif canon == "codex":
        if headed:
            cmd.extend(["-C", str(cwd), "-s", "read-only" if readonly else "workspace-write"])
            if not skills:
                cmd.extend(["--enable", "skip_host_skill_discovery"])
            if model:
                cmd.extend(["-m", model])
            if effort:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            if prompt:
                cmd.append(prompt)
        else:
            cmd.extend(["exec", "--json", "-s", "read-only" if readonly else "workspace-write", "-c", 'approval_policy="never"', "--skip-git-repo-check", "-C", str(cwd)])
            if effort:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            if model:
                cmd.extend(["-m", model])
            if not skills:
                cmd.extend(["--enable", "skip_host_skill_discovery"])
            if resume:
                cmd.extend(["resume", resume])
            else:
                cmd.append("--ephemeral")

    elif canon == "claude":
        if headed:
            cmd.append("--desktop")
        else:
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
        if not skills:
            raise ValueError("DSH 当前命令行接口不支持禁用技能，无法执行无技能 clean 组合；请改用 --preset review 或显式附加 --skills。")
        if headed:
            cmd.append("web")
        else:
            cmd.extend(["--profile", "headless"])
            overlay = build_dsh_patch_overlay(model=model, effort=effort, dsh_auth=dsh_auth)
            if overlay:
                cmd.extend(["--patch", dsh_patch_path or "<temp_dsh_overlay.json>"])
            cmd.extend(["--json", "--permission-mode", "read-only" if readonly else "workspace-write", "--approval-policy", "never"])
            if resume:
                cmd.extend(["--session-id", resume])
            cmd.append("-")

    return cmd


def _prepare_stdin_payload(canon: str, prompt: str) -> str:
    if canon == "agy":
        return json.dumps({"type": "user", "message": {"role": "user", "content": prompt}}, ensure_ascii=False) + "\n"
    return prompt


def _extract_stream_info(canon: str, raw_lines: list[str]) -> dict[str, Any]:
    """解析四端 stream-json 日志，提取最终可见答复、确认型号与终态错误码。"""
    confirmed_model = ""
    answers: list[str] = []
    error_code = ""
    plain_lines: list[str] = []

    for line in raw_lines:
        s = line.strip()
        if not s:
            continue
        for code, pat in _STOP_ERROR_PATTERNS:
            if pat.search(s) and not error_code:
                error_code = code
        try:
            obj = json.loads(s)
        except ValueError:
            plain_lines.append(s)
            continue
        if not isinstance(obj, dict):
            continue

        # 提取确认型号
        for candidate in (
            obj.get("model"),
            (obj.get("init") or {}).get("model") if isinstance(obj.get("init"), dict) else None,
            (obj.get("message") or {}).get("model") if isinstance(obj.get("message"), dict) else None,
            (obj.get("response") or {}).get("model") if isinstance(obj.get("response"), dict) else None,
        ):
            if isinstance(candidate, str) and candidate.strip():
                confirmed_model = candidate.strip()

        # 提取最终文本
        ev = obj.get("event")
        kind = obj.get("type")
        if canon == "agy" and ev == "result" and isinstance(obj.get("result"), dict):
            resp = obj["result"].get("response")
            if isinstance(resp, str) and resp.strip():
                answers.append(resp.strip())
        elif canon == "codex":
            if kind == "item.completed" and isinstance(obj.get("item"), dict) and obj["item"].get("type") == "agent_message":
                txt = obj["item"].get("text")
                if isinstance(txt, str) and txt.strip():
                    answers.append(txt.strip())
            elif kind == "event_msg" and isinstance(obj.get("payload"), dict) and obj["payload"].get("type") == "agent_message":
                txt = obj["payload"].get("message")
                if isinstance(txt, str) and txt.strip():
                    answers.append(txt.strip())
        elif canon == "claude":
            if kind == "result" and isinstance(obj.get("result"), str) and obj["result"].strip():
                answers.append(obj["result"].strip())
            elif kind == "assistant" and isinstance(obj.get("message"), dict):
                content = obj["message"].get("content")
                if isinstance(content, list):
                    txt = "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text").strip()
                    if txt:
                        answers.append(txt)
        elif canon == "dsh" and kind == "final":
            txt = obj.get("text")
            if isinstance(txt, str) and txt.strip():
                answers.append(txt.strip())

    final_text = answers[-1] if answers else "\n".join(plain_lines).strip()
    return {
        "confirmed_model": confirmed_model,
        "final_text": final_text,
        "error_code": error_code,
    }


def _receipt_dir(cwd: Path) -> Path:
    primary = cwd / ".agents" / "subagent_receipts"
    try:
        if core.is_safe_local_path(primary):
            primary.mkdir(parents=True, exist_ok=True)
            return primary
    except OSError:
        pass
    fallback = cwd / "state" / "receipts"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def run_peer(
    *,
    target: str,
    cwd: Path,
    prompt: str,
    preset: str = "review",
    model: str = "",
    effort: str = "",
    headless: bool | None = None,
    readonly: bool | None = None,
    skills: bool | None = None,
    resume: str = "",
    timeout: float = 0,
    dsh_auth: str = "auto",
    dry_run: bool = False,
    binary_override: str = "",
) -> tuple[int, dict[str, Any]]:
    """执行跨端调用，将原始流与完整答复写入回执目录，返回 (exit_code, receipt_dict)。"""
    canon = catalog.canonical_target(target)
    eff_headless, eff_readonly, eff_skills = apply_preset(preset, headless=headless, readonly=readonly, skills=skills)
    work_dir = cwd.expanduser().resolve()
    if not work_dir.is_dir() or not core.is_safe_local_path(work_dir):
        raise ValueError(f"工作目录不可用或不安全: {cwd}")

    depth = max(int(os.environ.get("UGUARD_PEER_DEPTH") or 0), int(os.environ.get("CAE_HARNESS_DEPTH") or 0))
    if depth >= 1 and not dry_run:
        return 2, {"ok": False, "error": "nested_peer_blocked", "reason": "跨端调用限单层，禁止嵌套递归"}

    cli_installed = True
    if binary_override:
        exe = binary_override
        cli_ver = ""
    else:
        binfo = catalog.resolve_client_binary(canon)
        if not binfo["installed"] or not binfo["path"]:
            if not dry_run:
                return 2, {"ok": False, "error": "binary_not_found", "reason": f"未发现本机 {canon} 可执行文件"}
            cli_installed = False
            exe = canon
            cli_ver = ""
        else:
            exe = binfo["path"]
            cli_ver = binfo["version"]

    resolved_model, resolved_effort, model_source = catalog.resolve_model_and_effort(canon, model, effort)
    effective_dsh_auth = catalog.resolve_dsh_auth_mode(dsh_auth) if canon == "dsh" else dsh_auth
    dsh_overlay = build_dsh_patch_overlay(model=resolved_model, effort=resolved_effort, dsh_auth=effective_dsh_auth) if (canon == "dsh" and eff_headless) else []
    cmd = build_command(
        canon,
        prompt if not eff_headless else "",
        binary=exe,
        model=resolved_model,
        effort=resolved_effort,
        headed=not eff_headless,
        skills=eff_skills,
        readonly=eff_readonly,
        resume=resume,
        cwd=str(work_dir),
        timeout=timeout,
        dsh_auth=effective_dsh_auth,
    )
    auth_info = catalog.probe_auth_readiness(canon)

    if dry_run:
        dry_res: dict[str, Any] = {
            "ok": True,
            "dry_run": True,
            "target": canon,
            "cli_installed": cli_installed,
            "cli_version": cli_ver,
            "preset": preset,
            "headless": eff_headless,
            "readonly": eff_readonly,
            "skills": eff_skills,
            "actual_model": resolved_model,
            "effort": resolved_effort,
            "model_source": model_source,
            "auth_ready": auth_info["ready"],
            "auth_hint": auth_info["hint"],
            "cmd": cmd,
        }
        if canon == "dsh":
            dry_res["resolved_dsh_auth"] = effective_dsh_auth
            dry_res["auth_source"] = auth_info.get("auth_source", "none")
            dry_res["auth_verified"] = False
            dry_res["dsh_patch_overlay"] = dsh_overlay
        return 0, dry_res

    if not eff_headless:
        env = {**os.environ, "UGUARD_PEER_DEPTH": "1", "CAE_HARNESS_DEPTH": "1"}
        subprocess.Popen(cmd, cwd=work_dir, env=env, start_new_session=(os.name != "nt"))
        return 0, {"ok": True, "target": canon, "preset": preset, "launched_interactive": True, "cmd": cmd}

    if not prompt.strip():
        return 2, {"ok": False, "error": "empty_prompt", "reason": "后台跨端调用必须提供非空指令"}

    tmp_patch_file: Path | None = None
    if canon == "dsh" and dsh_overlay:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".dsh-patch.json", delete=False) as tf:
            json.dump(dsh_overlay, tf, ensure_ascii=False)
            tmp_patch_file = Path(tf.name)
        cmd = build_command(
            canon,
            "",
            binary=exe,
            model=resolved_model,
            effort=resolved_effort,
            headed=False,
            skills=eff_skills,
            readonly=eff_readonly,
            resume=resume,
            cwd=str(work_dir),
            timeout=timeout,
            dsh_auth=effective_dsh_auth,
            dsh_patch_path=str(tmp_patch_file),
        )

    rid = uuid.uuid4().hex[:8]
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    rdir = _receipt_dir(work_dir)
    stream_path = rdir / f"{ts}_{canon}_{rid}.stream.jsonl"
    answer_path = rdir / f"{ts}_{canon}_{rid}.md"
    json_path = rdir / f"{ts}_{canon}_{rid}.json"

    env = {**os.environ, "UGUARD_PEER_DEPTH": "1", "CAE_HARNESS_DEPTH": "1"}
    start_t = time.monotonic()
    raw_lines: list[str] = []
    stderr_lines: list[str] = []
    proc_code = 1
    timed_out = False

    proc = subprocess.Popen(
        cmd,
        cwd=work_dir,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=(os.name != "nt"),
    )

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for ln in proc.stderr:
            stderr_lines.append(ln)

    out_queue: queue.Queue[str | None] = queue.Queue()

    def _drain_stdout() -> None:
        assert proc.stdout is not None
        try:
            for ln in proc.stdout:
                out_queue.put(ln)
        finally:
            out_queue.put(None)

    err_thread = threading.Thread(target=_drain_stderr, daemon=True)
    out_thread = threading.Thread(target=_drain_stdout, daemon=True)
    err_thread.start()
    out_thread.start()

    try:
        assert proc.stdin is not None
        proc.stdin.write(_prepare_stdin_payload(canon, prompt))
        proc.stdin.close()

        deadline = (start_t + timeout) if timeout > 0 else None
        with stream_path.open("w", encoding="utf-8", newline="\n") as log_fp:
            while True:
                if deadline is not None and time.monotonic() >= deadline:
                    timed_out = True
                    _kill_and_reap(proc)
                    proc_code = 124
                    break
                wait_slice = 0.05 if deadline is None else min(0.05, max(0.005, deadline - time.monotonic()))
                try:
                    line = out_queue.get(timeout=wait_slice)
                except queue.Empty:
                    continue
                if line is None:
                    proc_code = proc.wait(timeout=5.0)
                    break
                log_fp.write(line)
                raw_lines.append(line)
                # 遇明确配额耗尽或凭据缺失立即干净终止，避免无意义等待
                if any(pat.search(line) for _, pat in _STOP_ERROR_PATTERNS):
                    _kill_and_reap(proc)
                    proc_code = proc.returncode if proc.returncode not in (None, 0) else 2
                    break
        if not timed_out and proc.poll() is None:
            proc_code = proc.wait(timeout=5.0)
    except KeyboardInterrupt:
        _kill_and_reap(proc)
        proc_code = 130
    finally:
        out_thread.join(timeout=1.0)
        err_thread.join(timeout=1.0)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()
        if tmp_patch_file is not None:
            with contextlib.suppress(OSError):
                tmp_patch_file.unlink(missing_ok=True)

    duration = round(time.monotonic() - start_t, 2)
    parsed = _extract_stream_info(canon, raw_lines + stderr_lines)
    final_text = parsed["final_text"]
    error_code = "timeout" if timed_out else parsed["error_code"]
    exit_code = 124 if timed_out else (2 if error_code in ("quota_exhausted", "insufficient_balance", "missing_credential") else proc_code)

    core.atomic_write_text(answer_path, (final_text or "（目标端未返回可见正文）") + "\n", reject_hardlink=True)
    receipt: dict[str, Any] = {
        "schema_version": 2,
        "receipt_id": rid,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "target": canon,
        "preset": preset,
        "actual_model": resolved_model,
        "confirmed_model": parsed["confirmed_model"] or None,
        "effort": resolved_effort or None,
        "duration_sec": duration,
        "exit_code": exit_code,
        "error_code": error_code or None,
        "summary": (final_text[:300] + ("..." if len(final_text) > 300 else "")) if final_text else (error_code or "no_output"),
        "answer_file": str(answer_path),
        "stream_log": str(stream_path),
        "receipt_file": str(json_path),
    }
    core.atomic_write_json(json_path, receipt, reject_hardlink=True)
    return exit_code, {**receipt, "final_text": final_text}


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="四端轻量互调与零上下文临时选型卡")
    p.add_argument("--discover", action="store_true", help="探测四端 CLI、模型目录与只读 CC Switch 状态")
    p.add_argument("--json", action="store_true", help="以 JSON 输出 --discover 结果")
    p.add_argument("--card", action="store_true", help="生成零上下文离线临时 HTML 选型卡（stdout <200 字节）")
    p.add_argument("--target", default="", help="目标端: agy | codex | claude | dsh")
    p.add_argument("--cwd", default=".", help="任务工作目录")
    p.add_argument("--preset", default="review", choices=tuple(PRESETS.keys()))
    p.add_argument("--model", default="")
    p.add_argument("--effort", default="")
    p.add_argument("--prompt", default=None)
    p.add_argument("--resume", default="")
    p.add_argument("--timeout", type=float, default=0)
    p.add_argument("--dsh-auth", default="auto", choices=("auto", "native", "saved", "account"))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--headless", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--readonly", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--skills", action=argparse.BooleanOptionalAction, default=None)
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.card:
        _path, _uri, short_line = select_card.generate_selection_card()
        print(short_line)
        return 0
    if args.discover:
        data = catalog.discover_fleet()
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            for c, info in data["clients"].items():
                ver = info["cli_version"] or ("已安装" if info["installed"] else "未发现")
                auth = "就绪" if info["auth_ready"] else "待认证"
                mnames = ", ".join(m["slug"] for m in info["models"][:5]) or "默认"
                print(f"- {c}: {ver} | 认证:{auth} | 模型:{mnames}")
        return 0
    if not args.target:
        print("请指定 --target <agy|codex|claude|dsh>，或使用 --card / --discover", file=sys.stderr)
        return 2
    eff_headless, _, _ = apply_preset(args.preset, headless=args.headless, readonly=args.readonly, skills=args.skills)
    if args.prompt is not None:
        prompt = args.prompt
    elif args.dry_run or not eff_headless:
        prompt = ""
    elif sys.stdin is not None and not sys.stdin.isatty():
        prompt = sys.stdin.read()
    else:
        prompt = ""
    try:
        code, result = run_peer(
            target=args.target,
            cwd=Path(args.cwd),
            prompt=prompt,
            preset=args.preset,
            model=args.model,
            effort=args.effort,
            headless=args.headless,
            readonly=args.readonly,
            skills=args.skills,
            resume=args.resume,
            timeout=args.timeout,
            dsh_auth=args.dsh_auth,
            dry_run=args.dry_run,
        )
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2

    if args.dry_run or result.get("launched_interactive") or code != 0 and not result.get("final_text"):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(result.get("final_text") or "")
        print(f"\n[peer_agent] target={result['target']} exit={code} model={result.get('confirmed_model') or result.get('actual_model')} receipt={result.get('receipt_file')}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""四端跨端协作命令行入口（Python 3.14 标准库）。

核心行为：
1. --card 生成零上下文离线临时 HTML 选型卡，stdout 严格小于 200 字节；
2. 单层防递归（UGUARD_PEER_DEPTH=1），启动前预检可执行文件、工作目录与凭据就绪态；
3. 子进程原始 stream-json 写入独立日志，不向调用方 stdout 输出原始流，最终答复完整保存不截断；
4. 超时或中断时跨平台级联回收进程树；遇配额耗尽或凭据缺失立即终止子进程；
5. 后台调用使用各端的临时会话机制，DSH 和 Antigravity 的清理结果单独记入回执。
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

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
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_CODEX_BENIGN_ERROR_PREFIXES: tuple[str, ...] = (
    "Codex is ignoring ",
    "`[features].codex_hooks` is deprecated",
    "Under-development features enabled:",
)


def _is_benign_codex_error(message: str) -> bool:
    """Codex 0.178 启动时以 item.completed/error 输出配置告警，不能当作失败事件。"""
    return any(message.lstrip().startswith(prefix) for prefix in _CODEX_BENIGN_ERROR_PREFIXES)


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


def build_dsh_patch_overlay(
    *,
    model: str = "",
    effort: str = "",
    dsh_auth: str = "native",
    ephemeral_root: str | Path = "",
) -> list[dict[str, Any]]:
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
    root_text = str(ephemeral_root).strip()
    if root_text:
        base_root = Path(root_text)
        overlay.append({"id": "session-persistence-jsonl", "config": {"root": str(base_root / "sessions")}})
        overlay.append({"id": "spill-local", "config": {"root": str(base_root / "spills")}})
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
    cwd: str = ".",
    timeout: float = 0,
    dsh_auth: str = "native",
    dsh_patch_path: str = "",
    dsh_ephemeral_root: str = "",
) -> list[str]:
    canon = catalog.canonical_target(target)
    exe = binary or canon
    cmd: list[str] = [exe]

    if canon == "agy":
        if not headed:
            cmd.extend(["--input-format", "stream-json", "--output-format", "stream-json", "--print-timeout", f"{int(timeout)}s" if timeout > 0 else "0s"])
            if not skills:
                cmd.append("--disable-slash-commands")
        cmd.extend(["--mode", "plan", "--sandbox"] if readonly else ["--mode", "accept-edits"])
        if model:
            cmd.extend(["--model", model])
        if effort:
            cmd.extend(["--effort", effort])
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
            cmd.append("--no-session-persistence")

    elif canon == "dsh":
        if not skills:
            raise ValueError("DSH 当前命令行接口不支持禁用技能，无法执行无技能 clean 组合；请改用 --preset review 或显式附加 --skills。")
        if headed:
            cmd.append("web")
        else:
            cmd.extend(["--profile", "headless"])
            overlay = build_dsh_patch_overlay(
                model=model,
                effort=effort,
                dsh_auth=dsh_auth,
                ephemeral_root=dsh_ephemeral_root or "<temp_dsh_ephemeral_dir>",
            )
            if overlay:
                cmd.extend(["--patch", dsh_patch_path or "<temp_dsh_overlay.json>"])
            cmd.extend(["--json", "--permission-mode", "read-only" if readonly else "workspace-write", "--approval-policy", "never"])
            cmd.append("-")

    return cmd


def _prepare_stdin_payload(canon: str, prompt: str) -> str:
    if canon == "agy":
        return json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    return prompt


def _match_stop_error_text(text: str) -> str:
    if not text:
        return ""
    for code, pat in _STOP_ERROR_PATTERNS:
        if pat.search(text):
            return code
    return ""


def _detect_stop_error(line: str, *, from_stderr: bool = False) -> str:
    """仅从标准错误诊断行或结构化协议错误事件中识别停机错误码，严禁误匹配普通 stdout、tool_result 正文或正常答复。"""
    s = (line or "").strip()
    if not s:
        return ""
    try:
        obj = json.loads(s)
    except ValueError:
        return _match_stop_error_text(s) if from_stderr else ""
    if not isinstance(obj, dict):
        return ""
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    # 工具返回、中间工具事件与普通用户消息即使携带 is_error=true 也属于工具执行结果，绝非 API 配额/凭据停机错误
    if kind in ("tool_result", "user", "item.started", "item.updated") or obj.get("tool_use_id") is not None:
        return ""
    if kind == "item.completed" and isinstance(obj.get("item"), dict):
        item_type = str(obj["item"].get("type") or "").lower()
        if item_type != "error":
            return ""
        return _match_stop_error_text(json.dumps(obj["item"], ensure_ascii=False))
    err_val = obj.get("error")
    if err_val:
        err_txt = err_val if isinstance(err_val, str) else json.dumps(err_val, ensure_ascii=False)
        code = _match_stop_error_text(err_txt)
        if code:
            return code
    is_err_event = (
        kind in ("error", "fatal", "turn.failed", "stream_error", "api_error")
        or ev in ("error", "failed")
        or (kind == "result" and (obj.get("is_error") is True or sub == "error"))
    )
    if is_err_event:
        candidates: list[str] = []
        for k in ("code", "error_code", "type", "message", "result", "detail", "reason", "text"):
            v = obj.get(k)
            if isinstance(v, str) and v:
                candidates.append(v)
            elif isinstance(v, dict):
                candidates.append(json.dumps(v, ensure_ascii=False))
        return _match_stop_error_text("\n".join(candidates))
    if ev == "result" and isinstance(obj.get("result"), dict):
        res_obj = obj["result"]
        if str(res_obj.get("status") or "").strip().upper() == "ERROR":
            return _match_stop_error_text(json.dumps(res_obj, ensure_ascii=False))
    if kind == "event_msg" and isinstance(obj.get("payload"), dict):
        pay = obj["payload"]
        if str(pay.get("type") or "").lower() in ("error", "turn_aborted", "stream_error"):
            return _match_stop_error_text(json.dumps(pay, ensure_ascii=False))
    return ""


def _extract_agy_conversation_id(line: str) -> str:
    """从 agy stream-json 行提取合法 UUID 格式的 conversation_id，用于结束后精确清理本次无头临时会话。"""
    s = (line or "").strip()
    if not s:
        return ""
    try:
        obj = json.loads(s)
    except ValueError:
        return ""
    if not isinstance(obj, dict):
        return ""
    candidates: list[Any] = [obj.get("conversation_id")]
    for subkey in ("init", "step_update", "result"):
        sub = obj.get(subkey)
        if isinstance(sub, dict):
            candidates.append(sub.get("conversation_id"))
    for cand in candidates:
        if isinstance(cand, str):
            val = cand.strip()
            if _UUID_RE.match(val):
                return val
    return ""


def _extract_stream_info(
    canon: str,
    raw_lines: list[str],
    *,
    stderr_lines: list[str] | None = None,
) -> dict[str, Any]:
    """解析四端 stream-json 日志，提取最终可见答复、确认型号与终态错误码。"""
    confirmed_model = ""
    answers: list[str] = []
    error_code = ""
    terminal_error = False

    tagged: list[tuple[bool, str]] = [(False, ln) for ln in raw_lines]
    if stderr_lines:
        tagged.extend((True, ln) for ln in stderr_lines)

    for is_stderr, line in tagged:
        s = line.strip()
        if not s:
            continue
        if not error_code:
            error_code = _detect_stop_error(s, from_stderr=is_stderr)
        if is_stderr:
            continue
        try:
            obj = json.loads(s)
        except ValueError:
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
        if kind in ("turn.failed", "fatal", "stream_error", "api_error", "error") or ev in ("error", "failed"):
            terminal_error = True
            continue
        if canon == "agy" and ev == "result" and isinstance(obj.get("result"), dict):
            status = str(obj["result"].get("status") or "").upper()
            if status and status not in ("SUCCESS", "OK", "COMPLETED"):
                terminal_error = True
                continue
            resp = obj["result"].get("response")
            if isinstance(resp, str) and resp.strip():
                answers.append(resp.strip())
        elif canon == "codex":
            if kind == "item.completed" and isinstance(obj.get("item"), dict):
                item = obj["item"]
                itype = item.get("type")
                if itype == "error":
                    if not _is_benign_codex_error(str(item.get("message") or "")):
                        terminal_error = True
                    continue
                if itype == "agent_message":
                    if item.get("phase") == "commentary":
                        continue
                    txt = item.get("text")
                    if isinstance(txt, str) and txt.strip():
                        answers.append(txt.strip())
            elif kind == "event_msg" and isinstance(obj.get("payload"), dict):
                payload = obj["payload"]
                ptype = str(payload.get("type") or "").strip().lower()
                if ptype in ("error", "turn_aborted", "stream_error", "failed"):
                    terminal_error = True
                    continue
                if ptype == "agent_message":
                    if payload.get("phase") == "commentary":
                        continue
                    txt = payload.get("message")
                    if isinstance(txt, str) and txt.strip():
                        answers.append(txt.strip())
        elif canon == "claude":
            if kind == "result":
                if obj.get("is_error") is True or str(obj.get("subtype") or "").startswith("error"):
                    terminal_error = True
                elif isinstance(obj.get("result"), str) and obj["result"].strip():
                    answers.append(obj["result"].strip())
        elif canon == "dsh" and kind == "final":
            reason = obj.get("reason")
            reason = reason.get("kind") if isinstance(reason, dict) else reason
            if reason in ("error", "failed", "cancelled", "canceled", "aborted", "interrupted"):
                terminal_error = True
                continue
            txt = obj.get("text")
            if isinstance(txt, str) and txt.strip():
                answers.append(txt.strip())

    final_text = answers[-1] if answers else ""
    if not error_code and terminal_error:
        error_code = "peer_error"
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
    if not core.is_safe_local_path(fallback):
        raise ValueError(f"不安全的回执目录路径: {fallback}")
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
    dsh_overlay = (
        build_dsh_patch_overlay(
            model=resolved_model,
            effort=resolved_effort,
            dsh_auth=effective_dsh_auth,
            ephemeral_root="<temp_dsh_ephemeral_dir>",
        )
        if (canon == "dsh" and eff_headless)
        else []
    )
    cmd = build_command(
        canon,
        prompt if not eff_headless else "",
        binary=exe,
        model=resolved_model,
        effort=resolved_effort,
        headed=not eff_headless,
        skills=eff_skills,
        readonly=eff_readonly,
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

    tmp_dsh_dir: Path | None = None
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
    stopped_early = False
    agy_conv_id = ""

    proc: subprocess.Popen[str] | None = None
    err_thread: threading.Thread | None = None
    out_thread: threading.Thread | None = None
    in_thread: threading.Thread | None = None
    cleanup_status = "not_required"
    failure = ""
    try:
        core.write_new_bytes(stream_path, b"")
        if canon == "dsh":
            tmp_dsh_dir = Path(tempfile.mkdtemp(prefix="dsh-peer-ephemeral-"))
            (tmp_dsh_dir / "sessions").mkdir(parents=True, exist_ok=True)
            (tmp_dsh_dir / "spills").mkdir(parents=True, exist_ok=True)
            dsh_overlay = build_dsh_patch_overlay(
                model=resolved_model,
                effort=resolved_effort,
                dsh_auth=effective_dsh_auth,
                ephemeral_root=tmp_dsh_dir,
            )
            tmp_patch_file = tmp_dsh_dir / "overlay.dsh-patch.json"
            core.atomic_write_json(tmp_patch_file, dsh_overlay, reject_hardlink=True)
            cmd = build_command(
                canon,
                "",
                binary=exe,
                model=resolved_model,
                effort=resolved_effort,
                headed=False,
                skills=eff_skills,
                readonly=eff_readonly,
                cwd=str(work_dir),
                timeout=timeout,
                dsh_auth=effective_dsh_auth,
                dsh_patch_path=str(tmp_patch_file),
                dsh_ephemeral_root=str(tmp_dsh_dir),
            )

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

        ev_queue: queue.Queue[tuple[str, str | None]] = queue.Queue()

        def _drain_stderr() -> None:
            assert proc is not None and proc.stderr is not None
            try:
                for ln in proc.stderr:
                    ev_queue.put(("stderr", ln))
            finally:
                ev_queue.put(("stderr", None))

        def _drain_stdout() -> None:
            assert proc is not None and proc.stdout is not None
            try:
                for ln in proc.stdout:
                    ev_queue.put(("stdout", ln))
            finally:
                ev_queue.put(("stdout", None))

        def _feed_stdin() -> None:
            assert proc is not None and proc.stdin is not None
            with contextlib.suppress(BrokenPipeError, OSError, ValueError):
                proc.stdin.write(_prepare_stdin_payload(canon, prompt))
                proc.stdin.close()

        err_thread = threading.Thread(target=_drain_stderr, daemon=True)
        out_thread = threading.Thread(target=_drain_stdout, daemon=True)
        in_thread = threading.Thread(target=_feed_stdin, daemon=True)
        err_thread.start()
        out_thread.start()
        in_thread.start()

        deadline = (start_t + timeout) if timeout > 0 else None
        stdout_done = False
        stderr_done = False
        with stream_path.open("w", encoding="utf-8", newline="\n") as log_fp:
            while not (stdout_done and stderr_done):
                if deadline is not None and time.monotonic() >= deadline:
                    timed_out = True
                    _kill_and_reap(proc)
                    proc_code = 124
                    break
                wait_slice = 0.05 if deadline is None else min(0.05, max(0.005, deadline - time.monotonic()))
                try:
                    src, line = ev_queue.get(timeout=wait_slice)
                except queue.Empty:
                    continue
                if line is None:
                    if src == "stdout":
                        stdout_done = True
                    else:
                        stderr_done = True
                    continue
                if src == "stdout":
                    log_fp.write(line)
                    raw_lines.append(line)
                    if canon == "agy" and not agy_conv_id:
                        agy_conv_id = _extract_agy_conversation_id(line)
                else:
                    stderr_lines.append(line)
                # 实时检查结构化错误事件（stdout）与诊断行（stderr），命中配额/凭据失败立即干净停机
                if _detect_stop_error(line, from_stderr=(src == "stderr")):
                    stopped_early = True
                    _kill_and_reap(proc)
                    proc_code = proc.returncode if proc.returncode not in (None, 0) else 2
                    break
        if not timed_out and not stopped_early:
            if proc.poll() is None:
                try:
                    proc_code = proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    _kill_and_reap(proc)
                    proc_code = 124
            else:
                proc_code = proc.returncode if proc.returncode is not None else 1
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        if proc is not None:
            _kill_and_reap(proc)
        failure = "launch_failed" if proc is None else "stream_failed"
        proc_code = 1
    except KeyboardInterrupt:
        if proc is not None:
            _kill_and_reap(proc)
        proc_code = 130
    finally:
        if proc is not None:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    with contextlib.suppress(OSError):
                        stream.close()
        if in_thread is not None:
            in_thread.join(timeout=0.5)
        if out_thread is not None:
            out_thread.join(timeout=1.0)
        if err_thread is not None:
            err_thread.join(timeout=1.0)
        if tmp_dsh_dir is not None:
            try:
                shutil.rmtree(tmp_dsh_dir)
                cleanup_status = "removed"
            except OSError:
                cleanup_status = "failed"
        if canon == "agy" and proc is not None:
            cleanup_status = "missing_conversation_id"
        if canon == "agy" and eff_headless and agy_conv_id:
            try:
                cleanup = subprocess.run(
                    [exe, "conversations", "clean", "--yes", agy_conv_id],
                    cwd=work_dir,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10.0,
                    check=False,
                )
                cleanup_status = "removed" if cleanup.returncode == 0 else "failed"
            except (OSError, subprocess.SubprocessError):
                cleanup_status = "failed"

    duration = round(time.monotonic() - start_t, 2)
    parsed = _extract_stream_info(canon, raw_lines, stderr_lines=stderr_lines)
    final_text = parsed["final_text"]
    error_code = "timeout" if timed_out else (failure or parsed["error_code"])
    if not error_code:
        if proc_code:
            error_code = "process_failed"
        elif not final_text:
            error_code = "no_output"
        elif cleanup_status in ("failed", "missing_conversation_id"):
            error_code = "cleanup_incomplete"
    if error_code in ("quota_exhausted", "insufficient_balance", "missing_credential"):
        exit_code = 2
    else:
        exit_code = proc_code or int(bool(error_code))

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
        "process_exit_code": proc.returncode if proc is not None else None,
        "cleanup_status": cleanup_status,
        "stderr_line_count": len(stderr_lines),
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

#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""MCP stdio adapter for approved, persistent cae-harness tasks.

The local administrator creates the configuration and approves a displayed plan
with ``approve REQUEST_ID --plan-hash HASH``. Approval is not an MCP tool.
All model-facing operations use the configured roots and a fixed session.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import threading
import time
from typing import Any


MAX_MESSAGE_BYTES = 1024 * 1024
MAX_TEXT_BYTES = 128 * 1024
MAX_READ_LINES = 400
ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
READ_KINDS = {"review", "direction", "math", "polish"}
RESERVED_PARTS = {".git", ".codex", ".claude", ".dsh", ".gemini", ".ssh", ".aws", ".azure",
                  ".pytest_cache", ".integration-evidence", ".tmp.driveupload", ".cae_ref_inputs"}
MANAGED_HOOK_PARENTS = {"user-guard", ".codex", ".claude"}
PRIVATE_FILENAMES = {"fleet_profile.local.json", "auth.json", "id_rsa", "id_ed25519",
                     ".netrc", ".npmrc", ".pypirc"}


class BridgeError(ValueError):
    """An invalid request or a failed precondition."""


class HarnessFailure(BridgeError):
    def __init__(self, payload: dict, exit_code: int):
        self.payload = payload
        self.exit_code = exit_code
        super().__init__(f"harness failed (exit {exit_code}): {json.dumps(payload, ensure_ascii=False)[-4000:]}")


def digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def required_text(value: Any, label: str, limit: int = 32768) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise BridgeError(f"{label} must be a nonempty string of at most {limit} characters")
    return value


def safe_id(value: Any) -> str:
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise BridgeError("request_id must contain 1–64 ASCII letters, digits, underscores or hyphens")
    return value


def plain_path(value: Any) -> Path:
    text = required_text(value, "path", 4096)
    path = Path(text).expanduser()
    if not path.is_absolute() or ".." in path.parts:
        raise BridgeError("an absolute path without parent traversal is required")
    if os.name == "nt" and (text.startswith(("\\\\", "//")) or ":" in text[2:]):
        raise BridgeError("network paths and alternate data streams are not allowed")
    return Path(os.path.abspath(path))


def _is_unsafe_reparse_stat(info: os.stat_result) -> bool:
    if stat.S_ISLNK(info.st_mode):
        return True
    if not (getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
        return False
    tag = getattr(info, "st_reparse_tag", None)
    if not isinstance(tag, int) or isinstance(tag, bool) or tag == 0:
        return True
    if tag in (0x80000013, 0x80000017) or (0x9000001A <= tag <= 0x9000F01A and (tag & 0xFFFF0FFF) == 0x9000001A):
        return False
    return True


def _bootstrap_has_unsafe_hardlink(path: Path, nlink: int) -> bool:
    if nlink <= 1:
        return False
    if os.name != "nt":
        return True
    try:
        target_abs = Path(os.path.abspath(str(path)))
        drive = target_abs.drive
        if not drive or len(drive) != 2 or drive[1] != ":":
            return True
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        find_first = k32.FindFirstFileNameW
        find_first.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR]
        find_first.restype = wintypes.HANDLE
        find_next = k32.FindNextFileNameW
        find_next.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR]
        find_next.restype = wintypes.BOOL
        find_close = k32.FindClose
        find_close.argtypes = [wintypes.HANDLE]
        find_close.restype = wintypes.BOOL
        invalid = wintypes.HANDLE(-1).value
        cap = max(len(str(target_abs)) + 256, 1024)
        sz = wintypes.DWORD(cap)
        buf = ctypes.create_unicode_buffer(cap)
        ctypes.set_last_error(0)
        h = find_first("\\\\?\\" + str(target_abs), 0, ctypes.byref(sz), buf)
        if h == invalid or h is None:
            return True
        links = []
        try:
            links.append(buf.value)
            while True:
                sz = wintypes.DWORD(cap)
                ctypes.set_last_error(0)
                if find_next(h, ctypes.byref(sz), buf):
                    links.append(buf.value)
                    continue
                if ctypes.get_last_error() == 38:
                    break
                return True
        finally:
            find_close(h)
        if len(links) < 2:
            return True
        self_norm = os.path.normcase(str(target_abs.resolve()))
        parents_norm = {os.path.normcase(str(par)) for par in Path(self_norm).parents}
        self_cnt, sib_cnt = 0, 0
        for rel in links:
            if not rel or not rel.startswith("\\"):
                return True
            cand = Path(drive + rel).resolve()
            if os.path.normcase(str(cand)) == self_norm:
                self_cnt += 1
                continue
            sib_cnt += 1
            if cand.parent.name.lower() not in {".tmp.driveupload", ".tmp.drivedownload"}:
                return True
            if os.path.normcase(str(cand.parent.parent)) not in parents_norm:
                return True
            if _is_unsafe_reparse_stat(cand.parent.lstat()) or _is_unsafe_reparse_stat(cand.lstat()):
                return True
        return not (self_cnt == 1 and sib_cnt >= 1)
    except Exception:
        return True


def bootstrap_path(path: Path) -> None:
    """Validate the trusted core's ancestors before importing its checker."""
    for item in (*reversed(path.parents), path):
        if not os.path.lexists(item):
            continue
        info = item.lstat()
        if _is_unsafe_reparse_stat(info):
            raise BridgeError(f"symbolic link or unsafe reparse point in trusted path: {item}")
    if not path.is_file() or _bootstrap_has_unsafe_hardlink(path, path.stat().st_nlink):
        raise BridgeError(f"trusted file must be an independent regular file: {path}")


class Bridge:
    def __init__(self, config_path: Path):
        self.config_path = plain_path(str(config_path.absolute()))
        bootstrap_path(self.config_path)
        raw = self.config_path.read_bytes()
        if len(raw) > MAX_MESSAGE_BYTES:
            raise BridgeError("configuration is too large")
        config = json.loads(raw.decode("utf-8"))
        if not isinstance(config, dict):
            raise BridgeError("configuration must be an object")
        self.config_digest = digest(config)
        core_path = plain_path(config.get("core_path"))
        bootstrap_path(core_path)
        spec = importlib.util.spec_from_file_location("cae_web_bridge_core", core_path)
        if spec is None or spec.loader is None:
            raise BridgeError("cannot load the configured safety core")
        self.core = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.core)
        self.core_path = self.checked_path(core_path, file=True)
        self.harness_path = self.checked_path(plain_path(config.get("harness_path")), file=True)
        self.state_dir = self.checked_path(plain_path(config.get("state_dir")))
        self.caller = config.get("caller")
        if self.caller not in {"codex", "antigravity", "claude", "dsh"}:
            raise BridgeError("caller must identify the local scheduling host")
        self.session_id = required_text(config.get("session_id"), "session_id", 128)
        if self.session_id == "unknown_session" or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", self.session_id):
            raise BridgeError("a concrete alphanumeric session_id is required")
        self.engine = required_text(config.get("engine", "codex:default"), "engine", 200)
        if self.engine.split(":", 1)[0] not in {"codex", "agy", "antigravity", "claude", "cc", "dsh"}:
            raise BridgeError("engine must declare an explicit backend prefix")
        self.roots = []
        entries = config.get("allowed_roots")
        if not isinstance(entries, list) or not entries:
            raise BridgeError("allowed_roots must be a nonempty array")
        for entry in entries:
            if not isinstance(entry, dict) or type(entry.get("writable", False)) is not bool:
                raise BridgeError("each allowed root requires path and a boolean writable flag")
            root = self.checked_path(plain_path(entry.get("path")), directory=True)
            if root == Path(root.anchor):
                raise BridgeError("filesystem roots cannot be exposed")
            if any(root.is_relative_to(other[0]) or other[0].is_relative_to(root) for other in self.roots):
                raise BridgeError("allowed roots must be disjoint")
            self.roots.append((root, entry.get("writable", False)))
        for root, _ in self.roots:
            if self.state_dir.is_relative_to(root) or root.is_relative_to(self.state_dir):
                raise BridgeError("state_dir must be separate from every allowed root")
            if self.config_path.is_relative_to(root):
                raise BridgeError("configuration must be outside every allowed root")
        self.verification_profiles = config.get("verification_profiles", {})
        if not isinstance(self.verification_profiles, dict):
            raise BridgeError("verification_profiles must be an object")
        for name, command in self.verification_profiles.items():
            safe_id(name)
            required_text(command, "verification command")
        self.jobs_dir = self.state_dir / "jobs"
        self.plan_dir = self.state_dir / "plans"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.plan_dir.mkdir(parents=True, exist_ok=True)
        self.checked_path(self.jobs_dir, directory=True)
        self.checked_path(self.plan_dir, directory=True)

    def _strip_win_prefix(self, raw: str) -> str:
        if os.name == "nt" and raw.startswith("\\\\?\\") and len(raw) >= 6 and raw[5] == ":":
            return raw[4:]
        return raw

    def _canonical_plain_path(self, value: Any) -> Path:
        raw = plain_path(value)
        if os.name == "nt" and hasattr(self.core, "_expand_windows_short_path"):
            return Path(self._strip_win_prefix(self.core._expand_windows_short_path(str(raw))))
        return raw

    def checked_path(self, path: Path, *, file: bool = False, directory: bool = False) -> Path:
        for item in (*reversed(path.parents), path):
            if self.core.is_reparse_or_link(item):
                raise BridgeError(f"link or unsafe reparse point in path: {item}")
        resolved_raw = path.resolve()
        for item in (*reversed(resolved_raw.parents), resolved_raw):
            if self.core.is_reparse_or_link(item):
                raise BridgeError(f"link or unsafe reparse point in path: {item}")
        resolved = Path(self._strip_win_prefix(str(resolved_raw)))
        if os.name == "nt" and hasattr(self.core, "_expand_windows_short_path"):
            expected = Path(self._strip_win_prefix(self.core._expand_windows_short_path(str(path))))
        else:
            expected = path
        if resolved != expected:
            raise BridgeError(f"path resolution changed: {path}")
        if file and (not resolved.is_file() or self.core.has_unsafe_hardlink(resolved, resolved.stat().st_nlink)):
            raise BridgeError(f"independent regular file required: {resolved}")
        if directory and not resolved.is_dir():
            raise BridgeError(f"directory required: {resolved}")
        return resolved

    def root(self, value: Any, *, writable: bool = False) -> Path:
        raw_path = plain_path(value)
        candidate = self._canonical_plain_path(value)
        for root, can_write in self.roots:
            if candidate == root:
                self.checked_path(raw_path, directory=True)
                if writable and not can_write:
                    raise BridgeError("this root is configured read-only")
                return root
        raise BridgeError("target must exactly match a configured root")

    def scoped_path(self, value: Any, *, exists: bool = True, writable_target: bool = False) -> Path:
        raw_path = plain_path(value)
        target = self._canonical_plain_path(value)
        matching = [root for root, _ in self.roots if target.is_relative_to(root)]
        if not matching:
            raise BridgeError("path is outside allowed roots")
        relative = target.relative_to(matching[0])
        if any(part.casefold() in RESERVED_PARTS for part in relative.parts):
            raise BridgeError("client configuration, private runtime paths and Git internals are protected")
        parts = tuple(part.casefold() for part in target.parts)
        if any(parts[index] in MANAGED_HOOK_PARENTS and parts[index + 1] == "hooks"
               and parts[index + 2] in {"state", "logs"} for index in range(len(parts) - 2)):
            raise BridgeError("managed hook state and log directories are protected")
        name = target.name.casefold()
        if (name in PRIVATE_FILENAMES or name == ".env" or name.startswith(".env.")
                or "credentials" in name or name.endswith((".pem", ".key", ".pfx", ".p12"))
                or name.startswith("cc-switch.db")):
            raise BridgeError("credential and private configuration files are protected")
        if target == self.harness_path or target == self.config_path or (writable_target and target == self.core_path):
            raise BridgeError("bridge control files are protected")
        return self.checked_path(raw_path, file=exists or os.path.lexists(raw_path))

    def relative_files(self, values: Any, root: Path, *, exists: bool, writable_target: bool = False) -> list[str]:
        if not isinstance(values, list) or not values or len(values) > 100:
            raise BridgeError("files and write_scope must each contain 1–100 relative file paths")
        paths = []
        for value in values:
            name = required_text(value, "relative path", 4096).replace("\\", "/")
            rel = Path(name)
            if rel.is_absolute() or any(part in {".", ".."} for part in name.split("/")):
                raise BridgeError("relative paths cannot contain traversal or a whole-root scope")
            if any(character in name for character in "*?[]:"):
                raise BridgeError("only explicit relative file paths are accepted")
            path = self.scoped_path(str(root / rel), exists=exists, writable_target=writable_target)
            if path.is_dir():
                raise BridgeError("directory-wide input and write scopes are not supported")
            paths.append(path.relative_to(root).as_posix())
        return sorted(set(paths))

    def job_path(self, request_id: str) -> Path:
        return self.checked_path(self.jobs_dir / f"{safe_id(request_id)}.json")

    def read_json(self, path: Path) -> dict:
        self.checked_path(path, file=True)
        # Reuse the core's bounded, identity-checked, no-follow reader; retry transient Windows atomic-replace contention.
        raw = None
        last_perm_err: OSError | None = None
        for attempt in range(6):
            try:
                raw = self.core._bounded_policy_bytes(path, path.lstat(), 8 * MAX_MESSAGE_BYTES)
            except PermissionError as exc:
                last_perm_err = exc
                raw = None
            if raw is not None:
                break
            time.sleep(0.015 * (attempt + 1))
        if raw is None:
            if last_perm_err is not None:
                raise last_perm_err
            raise BridgeError(f"unable to read state document: {path}")
        self.checked_path(path, file=True)
        value = json.loads(raw.decode("utf-8"))
        if not isinstance(value, dict):
            raise BridgeError("state document must be an object")
        return value

    def save_job(self, job: dict) -> None:
        self.core.atomic_write_json(self.job_path(job["request_id"]), job, reject_hardlink=True)

    def check_configuration(self) -> None:
        if digest(self.read_json(self.config_path)) != self.config_digest:
            raise BridgeError("configuration changed; restart and review the request")

    def load_job(self, request_id: str) -> dict:
        self.check_configuration()
        job = self.read_json(self.job_path(request_id))
        if job.get("session_id") != self.session_id or job.get("config_digest") != self.config_digest:
            raise BridgeError("job belongs to a different session or configuration")
        if (job.get("request_id") != request_id or not isinstance(job.get("request"), dict)
                or digest(job["request"]) != job.get("request_digest")):
            raise BridgeError("job identity or request digest is invalid")
        return job

    def lock(self, request_id: str, *, timeout_sec: float = 5):
        return self.core.advisory_file_lock(self.jobs_dir / f"{safe_id(request_id)}.lock", timeout_sec=timeout_sec)

    def harness_command(self, command: str, *arguments: str, plan_dir: Path | None = None) -> list[str]:
        self.checked_path(self.harness_path, file=True)
        return [sys.executable, "-B", "-X", "utf8", str(self.harness_path), command,
                "--caller", self.caller, "--plan-dir", str(plan_dir or self.plan_dir), *arguments]

    def harness_session_id(self, request_id: str, job: dict | None = None) -> str:
        if isinstance(job, dict) and isinstance(job.get("harness_session_id"), str) and job["harness_session_id"]:
            return job["harness_session_id"]
        rid = safe_id(request_id)
        combined = f"{self.session_id}--{rid}"
        if len(combined) <= 128:
            return combined
        suffix = hashlib.sha256(combined.encode("utf-8")).hexdigest()[:16]
        return f"{self.session_id[:108]}--{suffix}"

    def environment(self, harness_sid: str | None = None) -> dict[str, str]:
        environment = dict(os.environ)
        # The configured host and web session are always supplied explicitly.
        environment["CAE_HARNESS_CALLER"] = self.caller
        environment["CAE_SESSION_ID"] = harness_sid or self.session_id
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["GIT_PAGER"] = "cat"
        return environment

    def call_harness(self, command: str, *arguments: str, plan_dir: Path | None = None,
                     harness_sid: str | None = None) -> dict:
        result = subprocess.run(self.harness_command(command, *arguments, plan_dir=plan_dir), stdin=subprocess.DEVNULL,
                                capture_output=True, encoding="utf-8", errors="replace", timeout=120,
                                cwd=self.state_dir, env=self.environment(harness_sid))
        try:
            payload = json.loads(result.stdout)
        except ValueError as exc:
            raise BridgeError(f"harness returned invalid JSON (exit {result.returncode}): {result.stderr[-2000:]}") from exc
        if not isinstance(payload, dict):
            raise BridgeError("harness returned a non-object result")
        if result.returncode != 0:
            raise HarnessFailure(payload, result.returncode)
        return payload

    def read_file_slice(self, path: str, start_line: int, end_line: int) -> dict:
        if type(start_line) is not int or type(end_line) is not int or not 1 <= start_line <= end_line:
            raise BridgeError("line bounds must be positive integers in ascending order")
        if end_line - start_line + 1 > MAX_READ_LINES:
            raise BridgeError(f"at most {MAX_READ_LINES} lines may be read")
        source = self.scoped_path(path)
        lines = []
        size = 0
        if source.stat().st_size > 8 * MAX_MESSAGE_BYTES:
            raise BridgeError("source file exceeds the bounded reader size limit")
        anchor = source.lstat()
        raw_source = self.core._bounded_policy_bytes(source, anchor, 8 * MAX_MESSAGE_BYTES)
        self.scoped_path(path)
        with io.BytesIO(raw_source) as handle:
            number = 0
            while True:
                raw = handle.readline(MAX_TEXT_BYTES + 1)
                if not raw:
                    break
                number += 1
                if len(raw) > MAX_TEXT_BYTES:
                    raise BridgeError("source contains an oversized line")
                if number < start_line:
                    continue
                if number > end_line:
                    break
                size += len(raw)
                if size > MAX_TEXT_BYTES:
                    raise BridgeError("selected text exceeds the response byte limit")
                line = raw.decode("utf-8")
                lines.append({"line": number, "text": line.rstrip("\r\n")})
        return {"path": str(source), "lines": lines}

    def plan_task(self, request_id: str, target: str, task: str, files: list[str],
                  kind: str = "review", engine: str = "", write_scope: list[str] | None = None,
                  verification_profile: str = "", user_prompt: str = "", timeout: int | None = None) -> dict:
        safe_id(request_id)
        if timeout is not None and (type(timeout) is not int or timeout <= 0):
            raise BridgeError("timeout must be a positive integer")
        if kind not in READ_KINDS | {"gate"}:
            raise BridgeError("unsupported task kind")
        root = self.root(target, writable=kind == "gate")
        inputs = self.relative_files(files, root, exists=True)
        body = required_text(task, "task")
        original_prompt = required_text(user_prompt or body, "user_prompt")
        selected_engine = required_text(engine or self.engine, "engine", 200)
        if selected_engine.split(":", 1)[0] != self.engine.split(":", 1)[0]:
            raise BridgeError("engine must use the configured backend")
        scopes = []
        verify_command = ""
        if kind == "gate":
            scopes = self.relative_files(write_scope, root, exists=False, writable_target=True)
            if verification_profile not in self.verification_profiles:
                raise BridgeError("gate requires a configured verification_profile")
            verify_command = self.verification_profiles[verification_profile]
        elif write_scope or verification_profile:
            raise BridgeError("read-only tasks cannot declare a write scope or verification command")
        request = {"target": str(root), "task": body, "files": inputs, "kind": kind,
                   "user_prompt": original_prompt, "engine": selected_engine, "write_scope": scopes,
                   "verification_profile": verification_profile, "verify_cmd": verify_command}
        if timeout is not None:
            request["timeout"] = timeout
        with self.lock(request_id):
            path = self.job_path(request_id)
            if path.exists():
                existing = self.load_job(request_id)
                if existing["request_digest"] != digest(request):
                    raise BridgeError("request_id is already bound to different arguments")
                return self.public_job(existing)
            harness_sid = self.harness_session_id(request_id)
            job = {"request_id": request_id, "request": request, "request_digest": digest(request),
                   "session_id": self.session_id, "harness_session_id": harness_sid,
                   "config_digest": self.config_digest, "phase": "planning", "created_at": time.time()}
            self.save_job(job)
            spec_path = self.jobs_dir / f"{request_id}.spec.json"
            stream = {"stream_id": "S1", "channel": "cae_harness_headless", "kind": kind,
                      "target": str(root), "files": inputs, "subtask": body, "engine": selected_engine,
                      "agent_type": "self" if kind == "gate" else "readonly-collaborator",
                      "write_scope": scopes, "verify_cmd": verify_command, "isolation": "full"}
            if timeout is not None:
                stream["timeout"] = timeout
            try:
                self.core.atomic_write_json(spec_path, [stream], reject_hardlink=True)
                plan = self.call_harness("plan", "--spec-file", str(spec_path), "--target", str(root),
                                         "--session-id", harness_sid, "--user-prompt=" + original_prompt,
                                         "--workflow-goal=" + body, "--save-ticket", "--full-json",
                                         harness_sid=harness_sid)
                ticket_id = required_text(plan.get("ticket_id"), "ticket_id", 200)
                if not re.fullmatch(r"[A-Za-z0-9_-]+", ticket_id):
                    raise BridgeError("harness returned an unsafe ticket ID")
                if type(plan.get("is_heavy")) is not bool:
                    raise BridgeError("harness plan must explicitly declare is_heavy")
                needs_approval = kind == "gate" or plan["is_heavy"]
                job.update(phase="awaiting_approval" if needs_approval else "ready", ticket_id=ticket_id,
                           requires_approval=needs_approval, spec_digest=digest([stream]),
                           planned_ticket_digest=digest(self.read_json(self.plan_dir / f"{ticket_id}.json")),
                           plan_hash=plan["plan_hash"], chat_brief=plan.get("chat_brief"),
                           card_detail_file=plan.get("card_detail_file"))
                planned = self.ticket(job, approved=False)
                if (digest(planned) != job["planned_ticket_digest"] or plan.get("streams") != planned.get("streams")
                        or planned.get("plan_hash") != job["plan_hash"] or planned.get("is_heavy") != plan["is_heavy"]):
                    raise BridgeError("stored ticket differs from harness plan")
            except Exception as exc:
                job.update(phase="failed", error=str(exc))
                self.save_job(job)
                raise
            self.save_job(job)
            return self.public_job(job)

    def ticket(self, job: dict, *, approved: bool) -> dict:
        ticket = self.read_json(self.plan_dir / f"{job['ticket_id']}.json")
        expected_sid = job.get("harness_session_id") or self.session_id
        if ticket.get("session_id") not in {expected_sid, self.session_id} or ticket.get("ticket_id") != job["ticket_id"]:
            raise BridgeError("ticket session or identity mismatch")
        expires = ticket.get("expires_at")
        if type(expires) not in (int, float) or not math.isfinite(expires) or expires <= time.time():
            raise BridgeError("ticket has expired")
        if approved and ticket.get("status") != "APPROVED":
            raise BridgeError("ticket has not been approved by the local administrator")
        streams = ticket.get("streams")
        if not isinstance(streams, list) or not streams or not all(isinstance(s, dict) for s in streams):
            raise BridgeError("ticket has no valid streams")
        request = job["request"]
        root = self.root(request["target"], writable=request["kind"] == "gate")
        if ticket.get("user_prompt") != request["user_prompt"]:
            raise BridgeError("ticket changed the original user prompt")
        split = len(streams) > 1
        if split and (request["kind"] not in {"review", "math"} or ticket["session_id"] != expected_sid):
            raise BridgeError("only this request's read-only review or math streams can be split")

        expected = {"target": str(root), "kind": request["kind"], "write_scope": request["write_scope"],
                    "verify_cmd": request["verify_cmd"], "isolation": "full", "channel": "cae_harness_headless",
                    "agent_type": "self" if request["kind"] == "gate" else "readonly-collaborator"}
        if "timeout" in request:
            expected["timeout"] = request["timeout"]
        coverage = {name: [] for name in request["files"]}
        for index, stream in enumerate(streams, 1):
            for key, value in expected.items():
                if stream.get(key) != value:
                    raise BridgeError(f"ticket changed the requested {key}")
            if (stream.get("requested_engine", stream.get("engine")) != request["engine"]
                    or str(stream.get("engine", "")).split(":", 1)[0] != request["engine"].split(":", 1)[0]):
                raise BridgeError("ticket changed the requested engine")
            if stream.get("ref_files") or stream.get("clean_room") or stream.get("plane", "headless") != "headless":
                raise BridgeError("ticket changed isolation or references")
            files = self.relative_files(stream.get("files"), root, exists=True)
            ranges = stream.get("file_line_ranges", {})
            if not split:
                if (stream.get("stream_id") != "S1" or stream.get("subtask") != request["task"]
                        or files != request["files"] or ranges or stream.get("micro_shard_parent")):
                    raise BridgeError("ticket changed the requested files, ranges or task")
                continue
            if (stream.get("micro_shard_parent") != "S1" or type(stream.get("micro_shard_index")) is not int
                    or stream["micro_shard_index"] != index or stream.get("stream_id") != f"S1_p{index}"):
                raise BridgeError("invalid shard parent, sequence or stream ID")
            subtask = stream.get("subtask")
            if (not isinstance(subtask, str) or not subtask.startswith(f"[自动微片 {index}/{len(streams)}: ")
                    or not subtask.endswith("] " + request["task"])):
                raise BridgeError("ticket changed the requested shard task")
            if (len(files) != len(stream["files"]) or not set(files) <= coverage.keys()
                    or not isinstance(ranges, dict) or not ranges.keys() <= set(files)):
                raise BridgeError("invalid shard file coverage")
            for name in files:
                if name in ranges:
                    span = ranges[name]
                    if (not isinstance(span, list) or len(span) != 2 or any(type(n) is not int for n in span)
                            or not 1 <= span[0] <= span[1]):
                        raise BridgeError("invalid shard line range")
                    coverage[name].append(tuple(span))
                else:
                    coverage[name].append(None)

        if split:
            hashes = {}
            for name, spans in coverage.items():
                if not spans:
                    raise BridgeError(f"shards omitted a requested file: {name}")
                path = self.scoped_path(str(root / name), exists=True)
                info = path.lstat()
                raw = self.core._bounded_policy_bytes(path, info, info.st_size)
                hashes[name] = hashlib.sha256(raw).hexdigest()
                if spans == [None]:
                    continue
                if None in spans:
                    raise BridgeError("cannot repeat a whole-file shard")
                last_line = len(raw.decode("utf-8", errors="replace").splitlines())
                covered = 0
                for first, last in sorted(spans):
                    if first > covered + 1 or last > last_line:
                        raise BridgeError("shard line ranges contain a gap or exceed the input")
                    covered = max(covered, last)
                if covered != last_line:
                    raise BridgeError("shards omit the end of a file")
            if "shard_input_sha256" in job and job["shard_input_sha256"] != hashes:
                raise BridgeError("sharded inputs changed; create a new plan")
            job["shard_input_sha256"] = hashes
        if request["kind"] == "gate":
            self.relative_files(request["write_scope"], root, exists=False, writable_target=True)
        return ticket

    def approve(self, request_id: str, plan_hash: str) -> dict:
        with self.lock(request_id):
            job = self.load_job(request_id)
            if job["phase"] != "awaiting_approval":
                raise BridgeError("only a pending plan can be approved")
            ticket = self.ticket(job, approved=False)
            if digest(ticket) != job.get("planned_ticket_digest"):
                raise BridgeError("ticket changed before approval")
            if plan_hash != job["plan_hash"] or ticket.get("plan_hash") != plan_hash:
                raise BridgeError("the displayed plan hash no longer matches")
            harness_sid = job.get("harness_session_id") or self.session_id
            try:
                self.call_harness("plan", "--approve-ticket", job["ticket_id"],
                                  "--session-id", harness_sid, "--full-json", harness_sid=harness_sid)
            except HarnessFailure as exc:
                if exc.payload.get("status") != "ticket_changed":
                    raise
                refreshed = self.ticket(job, approved=False)
                if refreshed.get("status") != "PENDING" or refreshed.get("plan_hash") == plan_hash:
                    raise
                self.refresh_pending_plan(job, ticket, refreshed, "ticket_changed")
                return self.public_job(job)
            approved = self.ticket(job, approved=True)
            if approved.get("plan_hash") != plan_hash:
                if not self.equivalent_execution_streams(ticket, approved):
                    self.refresh_pending_plan(job, ticket, approved, "approval_refreshed_plan")
                    return self.public_job(job)
                job["approval_observation_refresh"] = {
                    "previous_plan_hash": plan_hash, "plan_hash": approved["plan_hash"],
                    "before": self.approval_observations(ticket),
                    "after": self.approval_observations(approved),
                }
            job.update(phase="approved", plan_hash=approved["plan_hash"],
                       approved_ticket_digest=digest(approved), approved_at=time.time(),
                       user_confirmed_plan_hash=job.get("user_confirmed_plan_hash", plan_hash))
            job.pop("approval_notice", None)
            self.save_job(job)
            return self.public_job(job)

    def equivalent_execution_streams(self, previous: dict, refreshed: dict) -> bool:
        streams = [copy.deepcopy(previous["streams"]), copy.deepcopy(refreshed["streams"])]
        for group in streams:
            for stream in group:
                profile = stream.get("execution_profile")
                catalog = profile.get("model_catalog") if isinstance(profile, dict) else None
                if isinstance(catalog, dict):
                    catalog.pop("age_seconds", None)
                    catalog.pop("fetched_at", None)
                summary = stream.get("quota_summary")
                if isinstance(summary, str):
                    stream["quota_summary"] = re.sub(r"\b\d+(?:\.\d+)?\b", "<number>", summary)
        return streams[0] == streams[1]

    def approval_observations(self, ticket: dict) -> list[dict]:
        observations = []
        for stream in ticket["streams"]:
            catalog = (stream.get("execution_profile") or {}).get("model_catalog") or {}
            observations.append({"age_seconds": catalog.get("age_seconds"),
                                 "fetched_at": catalog.get("fetched_at"),
                                 "quota_summary": stream.get("quota_summary")})
        return observations

    def refresh_pending_plan(self, job: dict, previous: dict, refreshed: dict, reason: str) -> None:
        new_hash = refreshed.get("plan_hash")
        if not isinstance(new_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", new_hash):
            raise BridgeError("refreshed ticket has an invalid plan hash")
        changed = []
        if len(previous["streams"]) != len(refreshed["streams"]):
            changed.append("streams")
        for i, (before, after) in enumerate(zip(previous["streams"], refreshed["streams"])):
            changed.extend(f"streams[{i}].{key}" for key in sorted(before.keys() | after.keys())
                           if before.get(key) != after.get(key))
        changed.extend(key for key in ("is_heavy", "expires_at") if previous.get(key) != refreshed.get(key))
        job.update(phase="awaiting_approval", requires_approval=True, plan_hash=new_hash,
                   planned_ticket_digest=digest(refreshed), chat_brief=refreshed.get("chat_brief"),
                   card_detail_file=refreshed.get("card_detail_file"),
                   approval_notice="计划已刷新，请重新审阅并明确确认新的 plan_hash。",
                   approval_refresh={"reason": reason, "previous_plan_hash": previous.get("plan_hash"),
                                     "plan_hash": new_hash, "changed_fields": changed})
        job.pop("approved_ticket_digest", None)
        job.pop("approved_at", None)
        job.pop("user_confirmed_plan_hash", None)
        self.save_job(job)

    def execute_task(self, request_id: str) -> dict:
        with self.lock(request_id):
            job = self.load_job(request_id)
            if job["phase"] in {"starting", "running", "completed", "failed"}:
                return self.public_job(job)
            if job["phase"] not in {"approved", "ready"}:
                raise BridgeError("the local administrator must approve this request first")
            self.execution_inputs(job)
            job.update(phase="starting", submitted_at=time.time())
            self.save_job(job)
            log_path = self.jobs_dir / f"{request_id}.worker.log"
            self.checked_path(log_path)
            flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            try:
                with log_path.open("xb") as log:
                    process = subprocess.Popen(
                        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                         "--config", str(self.config_path), "worker", request_id],
                        stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=self.state_dir,
                        env=self.environment(), creationflags=flags, start_new_session=os.name != "nt")
                job["worker_pid"] = process.pid

                def _reap_worker(proc=process, rid=request_id):
                    rc = proc.wait()
                    if rc != 0:
                        try:
                            with self.lock(rid, timeout_sec=10):
                                cur = self.load_job(rid)
                                if cur.get("phase") in {"starting", "running"} and cur.get("worker_pid") == proc.pid:
                                    cur.update(phase="failed", error=f"worker exited abnormally (exit={rc})",
                                               completed_at=time.time())
                                    self.save_job(cur)
                        except Exception:
                            pass

                threading.Thread(target=_reap_worker, name=f"bridge-reap-{request_id}", daemon=True).start()
            except Exception as exc:
                job.update(phase="failed", error=f"worker launch failed: {exc}")
            self.save_job(job)
            return self.public_job(job)

    def observation_dir(self, job: dict) -> Path:
        if "requires_approval" not in job:
            raise BridgeError("request has no planned observation directory")
        if job["requires_approval"]:
            return self.plan_dir
        return self.checked_path(self.plan_dir / "light" / safe_id(job["request_id"]))

    def execution_inputs(self, job: dict) -> list[str]:
        ticket = self.ticket(job, approved=job["requires_approval"])
        expected = job.get("approved_ticket_digest") if job["requires_approval"] else job.get("planned_ticket_digest")
        checked_ticket = ticket
        if not job["requires_approval"] and ticket.get("status") == "SUPERSEDED":
            checked_ticket = {k: v for k, v in ticket.items() if k != "superseded_by"}
            checked_ticket["status"] = "PENDING"
        if digest(checked_ticket) != expected:
            raise BridgeError("ticket changed after its execution prerequisites were checked")
        if len(ticket["streams"]) > 1:
            job["shard_receipt_scope"] = {
                s["stream_id"]: {"planned_files": sorted(s["files"]), "file_line_ranges": s.get("file_line_ranges", {}),
                                 "kind": s["kind"], "engine": s["engine"], "target": s["target"]}
                for s in ticket["streams"]
            }
        if job["requires_approval"]:
            return ["--ticket", job["ticket_id"]]
        if ticket.get("is_heavy") is not False or job["request"]["kind"] == "gate":
            raise BridgeError("only a light read-only plan can run without human approval")
        spec_path = self.jobs_dir / f"{job['request_id']}.spec.json"
        self.checked_path(spec_path, file=True)
        spec = json.loads(self.core._bounded_policy_bytes(spec_path, spec_path.lstat(), MAX_MESSAGE_BYTES))
        if digest(spec) != job.get("spec_digest"):
            raise BridgeError("light-task specification changed")
        if len(ticket["streams"]) > 1:
            # Light batches resolve a spec again. Submit the exact checked
            # partition rather than the original unsplit S1.
            shards = [
                {**spec[0], "stream_id": s["stream_id"], "micro_shard_index": s["micro_shard_index"],
                 "micro_shard_parent": "S1", "subtask": s["subtask"], "files": s["files"],
                 "engine": s["engine"], "file_line_ranges": s.get("file_line_ranges", {})}
                for s in ticket["streams"]
            ]
            spec_path = self.checked_path(self.jobs_dir / f"{job['request_id']}.shards.json")
            self.core.atomic_write_json(spec_path, shards, reject_hardlink=True)
        return ["--spec-file", str(spec_path), "--require-light", "--user-prompt=" + job["request"]["user_prompt"]]

    @staticmethod
    def validate_shard_receipt(job, receipt):
        expected = job.get("shard_receipt_scope")
        if not expected:
            return
        if job["requires_approval"] and (receipt.get("ticket_id") != job["ticket_id"]
                                        or receipt.get("ticket_plan_hash") != job["plan_hash"]):
            raise BridgeError("shard receipt belongs to a different ticket or confirmed plan")
        rows = receipt.get("streams")
        if not isinstance(rows, list) or len(rows) != len(expected):
            raise BridgeError("shard receipt is missing planned streams")
        seen = set()
        for row in rows:
            sid = row.get("stream_id") if isinstance(row, dict) else None
            if not isinstance(sid, str) or sid not in expected or sid in seen:
                raise BridgeError("shard receipt has an unknown or repeated stream")
            seen.add(sid)
            scope = expected[sid]
            for key in ("kind", "engine", "target"):
                if row.get(key) != scope[key]:
                    raise BridgeError(f"shard receipt differs in {key}")
            invocation = row.get("invocation")
            if (row.get("succeeded") is not True or row.get("status") != "ok"
                    or row.get("file_line_ranges", {}) != scope["file_line_ranges"]
                    or not isinstance(row.get("planned_files"), list)
                    or sorted(row["planned_files"]) != scope["planned_files"]
                    or not isinstance(invocation, dict) or invocation.get("readonly") is not True
                    or invocation.get("isolation") != "full"):
                raise BridgeError("shard receipt is incomplete or differs from execution scope")

    def worker(self, request_id: str) -> None:
        with self.lock(request_id, timeout_sec=15):
            job = self.load_job(request_id)
            if job["phase"] != "starting":
                raise BridgeError("worker may only claim a starting request once")
            try:
                execution_inputs = self.execution_inputs(job)
                obs_dir = self.observation_dir(job)
            except Exception as exc:
                job.update(phase="failed", error=str(exc), completed_at=time.time())
                self.save_job(job)
                raise
            job.update(phase="running", worker_pid=os.getpid(), heartbeat_at=time.time())
            self.save_job(job)
        receipt_path = self.jobs_dir / f"{request_id}.receipt.json"
        log_path = self.jobs_dir / f"{request_id}.harness.log"
        harness_sid = job.get("harness_session_id") or self.session_id
        process = None
        try:
            self.checked_path(receipt_path)
            self.checked_path(log_path)
            with log_path.open("xb") as log:
                process = subprocess.Popen(self.harness_command(
                    "batch", *execution_inputs, "--session-id", harness_sid,
                    "--output", str(receipt_path), "--no-redact-output", plan_dir=obs_dir),
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=self.state_dir,
                    env=self.environment(harness_sid))
                while process.poll() is None:
                    job["heartbeat_at"] = time.time()
                    self.save_job(job)
                    time.sleep(1)
                job["exit_code"] = process.returncode
            receipt = self.read_json(receipt_path) if receipt_path.exists() else None
            success = process.returncode == 0 and receipt is not None and receipt.get("status") == "ok"
            job.update(phase="completed" if success else "failed", completed_at=time.time(),
                       receipt_file=str(receipt_path) if receipt is not None else None)
            if receipt is not None:
                job["run_id"] = receipt.get("run_id")
                job["delivery_outcome"] = receipt.get("delivery_outcome")
                if success and job.get("shard_receipt_scope"):
                    try:
                        self.validate_shard_receipt(job, receipt)
                    except BridgeError as exc:
                        job.update(phase="failed", delivery_outcome="failed", error=str(exc))
            else:
                job["error"] = "harness produced no receipt; inspect the local harness log"
        except Exception as exc:
            if process is not None and process.poll() is None:
                try:
                    process.terminate()
                    process.wait(timeout=5)
                except Exception:
                    try:
                        process.kill()
                        process.wait(timeout=2)
                    except Exception:
                        pass
            job.update(phase="failed", error=str(exc), completed_at=time.time())
        self.save_job(job)

    def run_id(self, job: dict) -> str | None:
        if job.get("run_id"):
            return job["run_id"]
        if job.get("phase") == "planning" or "requires_approval" not in job:
            return None
        live_dir = self.observation_dir(job) / "live"
        if not live_dir.exists():
            return None
        self.checked_path(live_dir, directory=True)
        matches = []
        for path in live_dir.glob("*.json"):
            value = None
            for _ in range(3):
                try:
                    value = self.read_json(path)
                    break
                except BridgeError:
                    raise
                except (OSError, ValueError):
                    time.sleep(0.01)
            if not isinstance(value, dict):
                continue
            expected_ticket = job.get("ticket_id") if job["requires_approval"] else None
            expected_sids = {self.session_id, job.get("harness_session_id") or self.session_id}
            if value.get("ticket_id") == expected_ticket and value.get("session_id") in expected_sids:
                matches.append(value.get("run_id"))
        if len(matches) > 1:
            raise BridgeError("multiple harness runs match this ticket")
        return matches[0] if matches else None

    def public_job(self, job: dict) -> dict:
        keys = ("request_id", "phase", "ticket_id", "plan_hash", "chat_brief", "card_detail_file",
                "created_at", "submitted_at", "heartbeat_at", "completed_at", "exit_code",
                "receipt_file", "delivery_outcome", "error", "run_id", "requires_approval",
                "approval_notice", "approval_refresh", "user_confirmed_plan_hash",
                "approval_observation_refresh")
        result = {key: job[key] for key in keys if key in job}
        if job.get("requires_approval") is False:
            result["chat_brief"] = "本次只读任务符合现行轻任务阈值，可调用 execute_task。执行时由 harness 重新核验条件。"
        if job["phase"] in {"starting", "running"}:
            elapsed = time.time() - job.get("heartbeat_at", job.get("submitted_at", time.time()))
            result["observation"] = "heartbeat_stale" if elapsed > 15 else "in_progress"
            result["automatic_restart"] = False
        return result

    def task_status(self, request_id: str) -> dict:
        job = self.load_job(request_id)
        result = self.public_job(job)
        rid = self.run_id(job)
        if rid and "requires_approval" in job:
            result["run_id"] = rid
            result["harness"] = self.call_harness("status", "--run-id", rid, plan_dir=self.observation_dir(job))
        if job.get("receipt_file"):
            receipt = self.read_json(self.jobs_dir / f"{request_id}.receipt.json")
            encoded = json.dumps(receipt, ensure_ascii=False).encode("utf-8")
            if len(encoded) <= MAX_TEXT_BYTES:
                result["receipt"] = receipt
            else:
                result["receipt_summary"] = {key: receipt.get(key) for key in
                    ("status", "delivery_outcome", "succeeded_count", "failed_count", "reconciliation")}
                result["receipt_omitted_bytes"] = len(encoded)
        return result

    def task_trace(self, request_id: str, offset: int = 0) -> dict:
        if type(offset) is not int or offset < 0:
            raise BridgeError("offset must be a nonnegative integer")
        job = self.load_job(request_id)
        rid = self.run_id(job)
        if not rid or "requires_approval" not in job:
            return {"request_id": request_id, "status": "not_started", "events": []}
        try:
            return self.call_harness("trace", "--run-id", rid, "--offset", str(offset), "--limit", "50",
                                     plan_dir=self.observation_dir(job))
        except HarnessFailure as exc:
            if exc.payload.get("status") == "not_found":
                return {"request_id": request_id, "run_id": rid, "status": "not_found", "offset": offset, "events": [], "eof": True}
            raise

    def tools(self) -> list[dict]:
        text = {"type": "string"}
        paths = {"type": "array", "items": text, "minItems": 1, "maxItems": 100}
        entries = [
            ("list_roots", "List configured project roots and access modes", {}, []),
            ("read_file_slice", "Read a bounded UTF-8 text slice within a configured root",
             {"path": text, "start_line": {"type": "integer", "minimum": 1},
              "end_line": {"type": "integer", "minimum": 1}}, ["path", "start_line", "end_line"]),
            ("plan_task", "Create a persistent harness plan for local human approval",
             {"request_id": text, "target": text, "task": text, "files": paths,
              "kind": {"type": "string", "enum": sorted(READ_KINDS | {"gate"})}, "engine": text,
              "write_scope": paths, "verification_profile": text, "user_prompt": text,
              "timeout": {"type": "integer", "minimum": 1}},
             ["request_id", "target", "task", "files"]),
            ("execute_task", "Start a ready light task or a locally approved task once", {"request_id": text}, ["request_id"]),
            ("task_status", "Read persistent status and final receipt", {"request_id": text}, ["request_id"]),
            ("task_trace", "Read the existing harness trace by byte offset",
             {"request_id": text, "offset": {"type": "integer", "minimum": 0}}, ["request_id"]),
        ]
        return [{"name": name, "description": description,
                 "inputSchema": {"type": "object", "properties": properties,
                                 "required": required, "additionalProperties": False}}
                for name, description, properties, required in entries]

    def call_tool(self, name: str, arguments: Any) -> dict:
        self.check_configuration()
        schemas = {tool["name"]: tool["inputSchema"] for tool in self.tools()}
        if name not in schemas or not isinstance(arguments, dict):
            raise BridgeError("unknown tool or invalid arguments")
        schema = schemas[name]
        if set(arguments) - schema["properties"].keys() or set(schema["required"]) - arguments.keys():
            raise BridgeError("unexpected or missing tool arguments")
        if name == "list_roots":
            return {"roots": [{"path": str(root), "writable": writable} for root, writable in self.roots],
                    "session_id": self.session_id, "caller": self.caller}
        return getattr(self, name)(**arguments)


def serve(bridge: Bridge, source=None, destination=None) -> None:
    source = source or sys.stdin.buffer
    destination = destination or sys.stdout.buffer
    initialized = False
    while True:
        raw = source.readline(MAX_MESSAGE_BYTES + 1)
        if not raw:
            return
        request_id = None
        try:
            if len(raw) > MAX_MESSAGE_BYTES or not raw.endswith(b"\n"):
                raise BridgeError("MCP messages must be bounded, newline-delimited JSON")
            request = json.loads(raw.decode("utf-8"))
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                raise BridgeError("invalid JSON-RPC request")
            request_id = request.get("id")
            if "id" not in request:
                continue
            if type(request_id) not in (str, int):
                raise BridgeError("invalid JSON-RPC request ID")
            method = request.get("method")
            params = request.get("params", {})
            if not isinstance(params, dict):
                raise BridgeError("params must be an object")
            if method == "initialize":
                version = params.get("protocolVersion")
                if version not in PROTOCOL_VERSIONS:
                    version = PROTOCOL_VERSIONS[0]
                result = {"protocolVersion": version, "capabilities": {"tools": {}},
                          "serverInfo": {"name": "cae-web-bridge", "version": "1.0.0"}}
                initialized = True
            elif method == "ping":
                result = {}
            elif not initialized:
                raise BridgeError("initialize must precede tool requests")
            elif method == "tools/list":
                result = {"tools": bridge.tools()}
            elif method == "tools/call":
                try:
                    value = bridge.call_tool(params.get("name"), params.get("arguments", {}))
                    result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]}
                except (BridgeError, KeyError, OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
                    result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
            else:
                raise BridgeError("unsupported JSON-RPC method")
            response = {"jsonrpc": "2.0", "id": request_id, "result": result}
        except (BridgeError, ValueError, UnicodeError, RecursionError) as exc:
            response = {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32600, "message": str(exc)}}
        destination.write((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))
        destination.flush()
        if len(raw) > MAX_MESSAGE_BYTES:
            return


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--config", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="serve MCP on standard input/output")
    approval = commands.add_parser("approve", help="locally confirm the displayed plan hash")
    approval.add_argument("request_id")
    approval.add_argument("--plan-hash", required=True)
    worker = commands.add_parser("worker", help=argparse.SUPPRESS)
    worker.add_argument("request_id")
    args = parser.parse_args(argv)
    try:
        bridge = Bridge(args.config)
        if args.command == "serve":
            serve(bridge)
        elif args.command == "approve":
            print(json.dumps(bridge.approve(args.request_id, args.plan_hash), ensure_ascii=False))
        else:
            bridge.worker(args.request_id)
        return 0
    except (BridgeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

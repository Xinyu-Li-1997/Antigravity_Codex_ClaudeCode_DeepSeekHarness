# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Codex 交互会话的显式操作授权。"""

import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat

from . import uguard_core as _core


VERSION_TAG = r"[Vv][0-9]+(?:\.[0-9]+){1,3}"
REF_NAME = r"[A-Za-z0-9._/-]+"
_TTL = 4 * 60 * 60
_MAX_STATE_BYTES = 1024 * 1024
_SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_NEGATIVE = re.compile(r"不|别|禁止|勿|\b(?:don['’]t|do\s+not|not\s+yet|no)\b", re.I)
_AUTHORIZATION = re.compile(r"(?:(?:我(?:明确)?|I\s+)\s*)?(?:授权|批准|允许|同意|authorize\b|approve\b)\s*(?:你\s*)?", re.I)
_PUSH = re.compile(rf"(?:推送|push\b)\s*(?:refs/heads/({REF_NAME})|({REF_NAME})\s*分支|(main|master))", re.I)
_VERSION = re.compile(rf"(打标签|打标|创建标签|tag\b|发布|release\b)\s*({VERSION_TAG})", re.I)
_PUSH_RELEASE = re.compile(rf"推送\s*(main|master)\s*(?:分支)?\s*[、，,]\s*打标(?:并|和)发布\s*({VERSION_TAG})")
_REVOKE = re.compile(r"撤回授权|取消授权|revoke(?:\s+(?:all\s+)?(?:grants|authorization))?", re.I)
_SKIP_PREFIXES = ("<codex_internal_context", "<send_user_message_question_reply>", "# AGENTS.md")


_is_link = _core.is_reparse_or_link


def _safe_path(value: str | Path) -> Path:
    raw = os.fspath(value)
    candidate = Path(raw)
    if raw.startswith(("//", "\\\\")) or not candidate.is_absolute():
        raise ValueError("授权仅适用于本机绝对路径")
    if os.name == "nt" and any(":" in part or part.endswith((".", " ")) for part in candidate.parts[1:] if part != ".."):
        raise ValueError("授权路径包含 Windows 特殊路径成分")
    if any(_is_link(p) for p in (candidate, *candidate.parents)):
        raise ValueError("授权路径包含链接或重解析点")
    physical = candidate.resolve()
    if any(_is_link(p) for p in (physical, *physical.parents)):
        raise ValueError("授权路径包含链接或重解析点")
    return physical


def _directory_path(raw: str) -> Path:
    path = _safe_path(raw)
    if path.exists() and not path.is_dir():
        raise ValueError("授权目标必须是目录")
    return path


def parse_grants(prompt: str) -> list[dict]:
    """从明确的肯定句签发授权，保持目标大小写与撤回顺序。"""
    if (
        not isinstance(prompt, str)
        or len(prompt) > 8192
        or prompt.lstrip("\ufeff \t\r\n").startswith(_SKIP_PREFIXES)
        or chr(96) * 3 in prompt
        or "~~~" in prompt
    ):
        return []
    grants = []
    seen = set()
    parts = re.split(r"([。；;！!？?\r\n])", prompt)
    clauses = list(zip(parts[::2], [*parts[1::2], ""]))
    if any(_REVOKE.fullmatch(sentence.strip()) and end not in ("?", "？") for sentence, end in clauses):
        return [{"kind": "revoke_all"}]
    for sentence, ending in clauses:
        sentence = sentence.strip()
        if not sentence:
            continue
        if ending in ("?", "？") or _NEGATIVE.search(sentence):
            return []
        auth = _AUTHORIZATION.match(sentence)
        if not auth:
            return []
        tail = sentence[auth.end():]
        if push := _PUSH.fullmatch(tail):
            name = next(name for name in push.groups() if name is not None)
            parsed = [("push_branch", "ref", f"refs/heads/{name}")]
        elif combined := _PUSH_RELEASE.fullmatch(tail):
            parsed = [("push_branch", "ref", f"refs/heads/{combined[1]}")]
            parsed.extend((kind, "ref", f"refs/tags/{combined[2]}")
                          for kind in ("tag_create", "push_tag", "release_create"))
        elif version := _VERSION.fullmatch(tail):
            kinds = ("tag_create", "push_tag", "release_create") if version[1].lower() in ("发布", "release") else ("tag_create",)
            parsed = [(kind, "ref", f"refs/tags/{version[2]}") for kind in kinds]
        elif auth[0].strip() in ("授权", "允许", "我授权", "我允许", "我明确授权", "我明确允许") and tail.startswith("写入"):
            raw = tail[2:].strip()
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
                raw = raw[1:-1]
            try:
                parsed = [("write_dir", "path", str(_directory_path(raw)))]
            except (OSError, RuntimeError, ValueError):
                return []
        else:
            return []
        for kind, key, value in parsed:
            if (kind, value) not in seen:
                grants.append({"kind": kind, key: value})
                seen.add((kind, value))
    return grants


def _state_path(state_dir: Path, session_id: str) -> Path:
    if not isinstance(session_id, str) or not _SESSION_ID.fullmatch(session_id):
        raise ValueError("会话标识缺失或不合法")
    return state_dir / "action_grants" / f"{session_id}.json"


def _session_lock(state_dir: Path, session_id: str):
    # 与 fs_safety.session_state_lock 使用同一个核心锁及锚点。
    return _core.advisory_file_lock(state_dir / f".{session_id}.lock", link_check=_is_link)


def _read_grants(path: Path) -> list[dict]:
    _safe_path(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return []
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("授权状态须为独立普通文件")
    with path.open("rb") as source:
        opened = os.fstat(source.fileno())
        if (opened.st_dev, opened.st_ino, opened.st_nlink) != (info.st_dev, info.st_ino, 1):
            raise ValueError("授权状态在读取前发生变化")
        raw = source.read(_MAX_STATE_BYTES + 1)
    if len(raw) > _MAX_STATE_BYTES:
        raise ValueError("授权状态超出读取上限")
    entries = json.loads(raw)
    if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
        raise ValueError("授权状态格式不合法")
    return entries


def _save_grants(path: Path, entries: list[dict]) -> None:
    raw = (json.dumps(entries, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(raw) > _MAX_STATE_BYTES:
        raise ValueError("授权状态超出写入上限")
    _core.atomic_write_bytes(path, raw, dir_mode=0o700, reject_hardlink=True, link_check=_is_link)


def _prompt_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


def _command_digest(text: str) -> str:
    # Windows 输入框与 JSONL 可分别使用 CRLF 和 LF。参数内部的空格原样保留。
    return _prompt_digest(text.replace("\r\n", "\n").strip())


def record_prompt_grants(state_dir, payload, grants, trace, now, *, git_scope, local_tag_object) -> None:
    """登记当前宿主事件。工具调用时再从同一轨迹核对真人来源。"""

    turn_id = payload.get("turn_id")
    if not isinstance(turn_id, str) or not _SESSION_ID.fullmatch(turn_id) or not math.isfinite(now):
        return
    session_id = payload["session_id"]
    prompt = payload["prompt"]
    state_dir = Path(state_dir).absolute()
    path = _state_path(state_dir, session_id)
    # 宿主可能在 UserPromptSubmit 返回后才落盘本轮消息。
    offset = max(0, trace.stat().st_size - 512 * 1024) if trace else 0
    scope = git_scope(payload.get("cwd")) if any("ref" in grant for grant in grants) else None
    tag_objects = {ref: local_tag_object(scope, ref) for ref in
                   {g["ref"] for g in grants if g["kind"] in ("push_tag", "release_create")}}
    with _session_lock(state_dir, session_id):
        entries = _read_grants(path)
        if any(entry.get("turn_id") == turn_id for entry in entries):
            return
        for grant in grants:
            if "ref" in grant and not scope:
                continue
            if grant["kind"] == "revoke_all":
                for entry in entries:
                    entry["revoked"] = True
            entries.append({
                **grant,
                **({"scope": scope} if "ref" in grant else {}),
                **({"bound_tag_object": tag_objects[grant["ref"]]} if tag_objects.get(grant.get("ref")) else {}),
                "turn_id": turn_id,
                "trace": str(trace),
                "trace_offset": offset,
                "issued_at": now,
                "expires_at": now + _TTL,
                "prompt_sha256": _prompt_digest(prompt),
                "command_sha256": _command_digest(prompt),
                "uses_left": 1,
            })
        if entries:
            _save_grants(path, entries)


def _has_user_record(entry: dict, trace: Path | None) -> bool:
    """只复核已登记的事件与文字摘要，不从会话历史产生授权。"""
    if trace is None or entry.get("trace") != str(trace):
        return False
    turn_id = entry.get("turn_id")
    offset = entry.get("trace_offset")
    if not isinstance(turn_id, str) or not _SESSION_ID.fullmatch(turn_id) or type(offset) is not int or offset < 0:
        return False
    with trace.open("rb") as source:
        source.seek(offset)
        window = source.read(2 * 1024 * 1024)
    marker = turn_id.encode("ascii")
    for line in window.split(b"\n")[1 if offset else 0:]:
        if marker not in line or b'"response_item"' not in line or len(line) > 128 * 1024:
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(row, dict) or row.get("type") != "response_item":
            continue
        message = row.get("payload")
        if not isinstance(message, dict) or message.get("type") != "message" or message.get("role") != "user":
            continue
        meta = message.get("internal_chat_message_metadata_passthrough")
        if not isinstance(meta, dict) or meta.get("turn_id") != turn_id:
            continue
        blocks = message.get("content")
        origins = meta.get("content_item_metadata")
        if (not isinstance(blocks, list) or len(blocks) != 1 or not isinstance(blocks[0], dict)
                or blocks[0].get("type") not in ("input_text", "text") or not isinstance(blocks[0].get("text"), str)
                or not isinstance(origins, list) or len(origins) != 1 or not isinstance(origins[0], dict)
                or not isinstance(origins[0].get("provenance"), dict)
                or origins[0]["provenance"].get("type") != "user"):
            continue
        text = blocks[0]["text"]
        if _command_digest(text) == entry.get("command_sha256"):
            return any(all(entry.get(key) == field for key, field in grant.items()) for grant in parse_grants(text))
    return False


def _active(entry: dict, now: float) -> bool:
    issued, expires = entry.get("issued_at"), entry.get("expires_at")
    return (
        type(issued) in (int, float)
        and type(expires) in (int, float)
        and math.isfinite(issued)
        and expires == issued + _TTL
        and issued <= now < expires
    )


def _covers_directory(entry: dict, target: Path) -> bool:
    if entry.get("kind") != "write_dir" or not isinstance(entry.get("path"), str):
        return False
    try:
        directory = _directory_path(entry["path"])
    except (OSError, RuntimeError, ValueError):
        return False
    return target.is_relative_to(directory)


def check_grants(state_dir, session_id, now, *, action=None, paths=(), trace=None, consume=False, tool_id="") -> str:
    """在同一锁内核验整次调用，所有目标通过后才可扣减发布额度。"""
    try:
        state_dir = Path(state_dir).absolute()
        path = _state_path(state_dir, session_id)
        with _session_lock(state_dir, session_id):
            all_entries = _read_grants(path)
            entries = [e for e in all_entries if not e.get("revoked")]
            directory_entries = []
            for raw in paths:
                target = _safe_path(raw)
                if target.exists():
                    info = target.lstat()
                    if not stat.S_ISDIR(info.st_mode) and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                        return "unavailable"
                matches = [entry for entry in entries if _covers_directory(entry, target)]
                if not matches:
                    return "missing"
                active = [entry for entry in matches if _active(entry, now) and entry.get("uses_left", 0) == 1]
                if not active:
                    return "expired_or_used"
                verified_dirs = [entry for entry in active if _has_user_record(entry, trace)]
                if not verified_dirs:
                    return "unavailable"
                directory_entries.extend(verified_dirs)
            if consume and directory_entries and action is None:
                for entry in directory_entries:
                    entry.update(uses_left=0, consumed_at=now, tool_use_id=tool_id)
                _save_grants(path, all_entries)
            if action is not None:
                matches = [entry for entry in entries
                           if entry.get("kind") == action["kind"] and entry.get("ref") == action["ref"]
                           and action.get("scope") and entry.get("scope") == action["scope"]]
                if not matches:
                    return "missing"
                active = [e for e in matches if _active(e, now) and type(e.get("uses_left")) is int and e["uses_left"] == 1]
                if not active:
                    return "expired_or_used"
                verified = [e for e in active if (not action.get("grant_turn_id") or e["turn_id"] == action["grant_turn_id"])
                            and _has_user_record(e, trace)
                            and (not e.get("bound_tag_object") or e["bound_tag_object"] == action.get("local_tag_object"))]
                if not verified:
                    return "unavailable"
                verified = [max(verified, key=lambda entry: entry["issued_at"])]
                predecessor = {"push_tag": "tag_create", "release_create": "push_tag"}.get(action["kind"])
                if predecessor:
                    prior_turns = {other["turn_id"] for other in entries if other["kind"] == predecessor
                                   and other.get("ref") == action["ref"] and other.get("scope") == action["scope"]
                                   and other.get("uses_left") == 0}
                    ordered = [e for e in verified if e["turn_id"] in prior_turns]
                    if ordered:
                        verified = ordered
                    else:
                        bound = action.get("local_tag_object")
                        verified = [e for e in verified if bound and e.get("bound_tag_object") == bound]
                        if not verified:
                            return "out_of_order"
                        # 恢复仅使用新一轮真人授权和当时已经存在的同一对象。
                        # 后续调用在锁外复核实时 Git 状态及该授权之后的生产 CI。
                        action["resume_after"] = verified[0]["issued_at"]
                    if any(other.get("consumed_tag_object") not in (None, action.get("local_tag_object"))
                           for other in all_entries if other.get("ref") == action["ref"]
                           and other.get("scope") == action["scope"]):
                        return "out_of_order"
                action["grant_turn_id"] = verified[0]["turn_id"]
                if consume:
                    for previous in active:
                        if previous is not verified[0] and previous["issued_at"] <= verified[0]["issued_at"]:
                            previous["revoked"] = True
                    verified[0].update(uses_left=0, consumed_at=now, tool_use_id=tool_id)
                    if action.get("local_tag_object"):
                        verified[0]["consumed_tag_object"] = action["local_tag_object"]
                    _save_grants(path, all_entries)
            return "granted"
    except (OSError, RuntimeError, ValueError, OverflowError, KeyError, TypeError):
        return "unavailable"


def trusted_trace(payload):
    """仅信任同一宿主在会话目录中记录的顶层轨迹。"""
    try:
        home = _safe_path(Path(os.getenv("CODEX_HOME") or Path.home() / ".codex"))
        trace = _safe_path(payload.get("transcript_path") or "")
        if not trace.is_relative_to(home / "sessions") or trace.stat().st_nlink != 1:
            return None
        with trace.open("rb") as stream:
            row = json.loads(stream.readline(128 * 1024))
        meta = row.get("payload", {})
        if (row.get("type") == "session_meta" and meta.get("id") == payload.get("session_id")
                and meta.get("source") in ("cli", "vscode", "desktop", "app-server")
                and Path(meta["cwd"]).resolve() == Path(payload["cwd"]).resolve()):
            return trace
    except (OSError, TypeError, ValueError, KeyError, AttributeError, RecursionError):
        pass
    return None

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""user_words.py - 三端共享上下文提取、课题锚点回溯与压缩记忆底座微内核 (user-guard)。

职责：
1. 统一处理跨端 UTF-8 I/O、会话标识符校验与基础日志；
2. 加载 fleet_profile 与运行态参数（get_runtime_tunables / get_compaction_tunables）；
3. 读取课题三行锚点 (.cae/project_anchors.md) 与工兵回执 (subagent_receipts/*.json)；
4. 提取和格式化历轮用户对话原话，向三源压缩回看与交接提供干净上下文；
5. 微内核尺寸刚性约束 <= 45 KB (46,080 字节)，纯 Python 3.11+ 标准库。
"""

from __future__ import annotations

import datetime
import io
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HOOKS_DIR = Path(__file__).resolve().parent

# 正则表达式
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_\-\.]{1,128}$")
MARKDOWN_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_GOAL_CANCEL_RE = re.compile(r"<!--\s*GOAL_CANCELLED\s*-->", re.IGNORECASE)
_CHOICE_CARD_RE = re.compile(r"(?:<!--\s*choice_card:start\s*-->.*?<!--\s*choice_card:end\s*-->)", re.DOTALL)


def ensure_utf8_stdio() -> None:
    """强制标准输入输出为 UTF-8 编码且不换行缓冲崩溃。"""
    for stream_name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def deep_merge_profile_overlay(base: Dict[str, Any], overlay: Dict[str, Any]) -> Dict[str, Any]:
    """合并 profile 覆盖层。"""
    try:
        from _lib import uguard_core
        return uguard_core.merge_profile_overlay(base, overlay, clamp_safety=True)
    except Exception:
        merged = dict(base)
        merged.update(overlay)
        return merged


def read_hook_payload() -> Dict[str, Any]:
    """读取并解析标准输入的 JSON 钩子载荷。"""
    try:
        from _lib.hook_io import read_tool_hook_payload
        return read_tool_hook_payload()
    except ImportError:
        stream = getattr(sys.stdin, "buffer", sys.stdin)
        raw = stream.read() if not sys.stdin.isatty() else b""
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
        if not raw.strip():
            return {}
        val = json.loads(raw.decode("utf-8-sig", errors="replace"))
        if not isinstance(val, dict):
            raise ValueError("钩子输入必须为 JSON 对象")
        return val


def valid_session_id(session_id: Any) -> bool:
    """核验会话 ID 字符合法性，防止路径穿越。"""
    if not isinstance(session_id, str):
        return False
    sid = session_id.strip()
    if not sid or len(sid) > 128:
        return False
    if ".." in sid or "/" in sid or "\\" in sid:
        return False
    return bool(_SESSION_ID_RE.match(sid))


def current_iso_time() -> str:
    """返回当前 UTC ISO-8601 时间戳字符串。"""
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def detect_hook_client(
    explicit_or_payload: Any = None,
    script_path: Optional[Any] = None,
    state_dir: Optional[Any] = None,
    payload: Optional[Dict[str, Any]] = None,
    *,
    default: str = "antigravity",
) -> str:
    """探测当前钩子客户端名称 (antigravity / codex / claude / dsh)。"""
    if isinstance(explicit_or_payload, dict):
        p = explicit_or_payload
        for key in ("_client", "client", "client_name", "app", "source_client"):
            val = str(p.get(key) or "").strip().lower()
            if val in ("antigravity", "codex", "claude", "dsh"):
                return val
        if "tool_name" in p and "tool_input" in p:
            return "claude"
        if "tools" in p or "functions" in p:
            return "codex"
        return default

    raw = str(explicit_or_payload or "").strip().lower()
    raw = {"cc": "claude", "agy": "antigravity"}.get(raw, raw)
    if raw in ("antigravity", "codex", "claude", "dsh"):
        return raw

    for cand in (state_dir, script_path):
        if not cand:
            continue
        try:
            parts = {p.lower() for p in Path(str(cand)).expanduser().absolute().parts}
        except OSError:
            continue
        if ".codex" in parts or "codex" in parts:
            return "codex"
        if ".claude" in parts or "claude" in parts:
            return "claude"
        if ".dsh" in parts or "dsh" in parts:
            return "dsh"
        if ".gemini" in parts or "antigravity" in parts:
            return "antigravity"

    if isinstance(payload, dict):
        return detect_hook_client(payload, default=default)

    return default


def load_fleet_profile(hooks_dir: Optional[Path] = None) -> Dict[str, Any]:
    """读取 fleet_profile.json 并合并 fleet_profile.local.json。"""
    env_pf = os.environ.get("CAE_FLEET_PROFILE")
    if env_pf and Path(env_pf).is_file():
        profile_path = Path(env_pf)
    else:
        hdir = hooks_dir or HOOKS_DIR
        profile_path = hdir.parents[0] / "skills" / "cae-harness" / "fleet_profile.json"
        if not profile_path.is_file():
            candidate = hdir / "fleet_profile.json"
            if candidate.is_file():
                profile_path = candidate
    base_data: Dict[str, Any] = {}
    if profile_path.is_file():
        try:
            base_data = json.loads(profile_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    env_local = os.environ.get("CAE_FLEET_PROFILE_LOCAL")
    local_path = Path(env_local) if (env_local and Path(env_local).is_file()) else profile_path.with_name("fleet_profile.local.json")
    if local_path.is_file():
        try:
            local_data = json.loads(local_path.read_text(encoding="utf-8"))
            if isinstance(local_data, dict):
                try:
                    from _lib import uguard_core
                    base_data = uguard_core.merge_profile_overlay(base_data, local_data, clamp_safety=True)
                except Exception:
                    base_data.update(local_data)
        except Exception:
            pass
    return base_data


def get_runtime_tunables(hooks_dir: Optional[Path] = None) -> Dict[str, Any]:
    """获取 fleet 运行态参数。"""
    profile = load_fleet_profile(hooks_dir)
    tunables = profile.get("runtime_tunables")
    return dict(tunables) if isinstance(tunables, dict) else {}


def get_compaction_tunables(
    client: str,
    hooks_dir: Optional[Path] = None,
    model_name: str = "",
    effort: str = "",
) -> Dict[str, Any]:
    """获取压缩字符预算，硬性限制在 <= 8,000 字符。"""
    return {
        "inline_total_chars": 8000,
        "user_words_chars": 4000,
        "anchors_chars": 1500,
        "receipts_chars": 2000,
    }


def resolve_data_dirs(hooks_dir: Optional[Path] = None) -> Tuple[Path, Path]:
    """返回 (state_dir, log_dir)。"""
    hdir = hooks_dir or HOOKS_DIR
    plugin_data = os.environ.get("PLUGIN_DATA")
    state_dir = Path(plugin_data or os.environ.get("USER_GUARD_STATE_DIR") or hdir / "state")
    log_dir = Path(plugin_data or os.environ.get("USER_GUARD_LOG_DIR") or hdir / "logs")
    return state_dir, log_dir


def append_lifecycle_log(
    hooks_dir: Optional[Path],
    event_name: str,
    conversation_id: str,
    message: str,
    payload_summary: str = "",
) -> None:
    """追加生命周期审计日志。"""
    try:
        _, log_dir = resolve_data_dirs(hooks_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "lifecycle.log"
        ts = current_iso_time()
        entry = f"[{ts}] [{event_name}] [{conversation_id}] {message}"
        if payload_summary:
            entry += f" | {payload_summary}"
        entry += "\n"
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception:
        pass


def append_jsonl_log(path: Path, entry: Dict[str, Any]) -> None:
    """写入单行 JSON 日志。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def atomic_write_json(path: Path | str, data: Any) -> None:
    """原子写入 JSON 文件。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(f"{p.suffix}.tmp.{os.getpid()}")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)
    finally:
        if tmp.is_file():
            try:
                tmp.unlink()
            except OSError:
                pass


def clean_user_content(content: Any) -> str:
    """清洗用户输入文本，去除包装噪声。"""
    if content is None:
        return ""
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, str):
                parts.append(p)
            elif isinstance(p, dict):
                text = p.get("text") or p.get("content") or ""
                if text:
                    parts.append(str(text))
        content = "\n".join(parts)
    text = str(content).strip()
    return text


def markdown_unquoted_lines(text: str) -> List[str]:
    """提取未被引用块包裹的 markdown 行。"""
    lines = []
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith(">"):
            lines.append(line)
    return lines


def has_goal_cancel_marker(text: str) -> bool:
    """检查是否包含 /goal 取消标记。"""
    return bool(_GOAL_CANCEL_RE.search(text))


def agy_goal_command(text: str) -> Optional[bool]:
    """解析 Antigravity /goal 指令。"""
    s = text.strip()
    if s.startswith("/goal") or s.startswith("/cancel-goal"):
        return not has_goal_cancel_marker(text)
    return None


def collapse_historical_cards(text: str) -> str:
    """折叠历史交互卡片内容。"""
    return _CHOICE_CARD_RE.sub("【已折叠选择卡片】", text)


def extract_assistant_reply_outline(text: str, max_chars: int = 90) -> str:
    """提取助手回答要点单行摘要。"""
    cleaned = collapse_historical_cards(text).strip()
    first_line = ""
    for ln in cleaned.splitlines():
        s = ln.strip()
        if s and not s.startswith("#") and not s.startswith("```"):
            first_line = s
            break
    if not first_line:
        first_line = cleaned[:max_chars]
    return first_line[:max_chars].replace("\n", " ")


def summarize_subagent_return(text: str, cap: int = 1200, head_ratio: float = 0.5) -> str:
    """对子代理返回超长内容进行两端截断摘要。"""
    s = text.strip()
    if len(s) <= cap:
        return s
    head_len = int(cap * head_ratio)
    tail_len = cap - head_len - 30
    return f"{s[:head_len]}\n... [中略 {len(s) - head_len - tail_len} 字符] ...\n{s[-tail_len:]}"


MAX_PROJECT_ANCHORS_BYTES = 2048


def load_project_anchors_block(
    cwd: Optional[Path | str | list | tuple] = None,
    state_dir: Optional[Path] = None,
    conversation_id: str = "",
) -> str:
    """读取课题三行锚点文件 (.cae/project_anchors.md)。"""
    if isinstance(cwd, (list, tuple)):
        for c in cwd:
            block = load_project_anchors_block(c, state_dir, conversation_id)
            if block and "（当前工作区暂无" not in block:
                return block
        return ""
    work_dir = Path(cwd) if cwd else Path.cwd()
    # 向上逐级查找 .cae/project_anchors.md，防止符号链接穿透
    candidate: Optional[Path] = None
    cur = work_dir.resolve()
    for _ in range(6):
        target = cur / ".cae" / "project_anchors.md"
        if target.is_file() and not target.is_symlink():
            candidate = target
            break
        if cur.parent == cur:
            break
        cur = cur.parent

    if candidate and candidate.is_file():
        try:
            with candidate.open("rb") as f:
                raw = f.read(MAX_PROJECT_ANCHORS_BYTES + 1)
        except OSError:
            return ""
        truncated = len(raw) > MAX_PROJECT_ANCHORS_BYTES
        body_bytes = raw[:MAX_PROJECT_ANCHORS_BYTES]
        if truncated:
            while body_bytes and (body_bytes[-1] & 0xC0) == 0x80:
                body_bytes = body_bytes[:-1]
            if body_bytes and body_bytes[-1] >= 0xC0:
                try:
                    body_bytes[-1:].decode("utf-8")
                except UnicodeDecodeError:
                    body_bytes = body_bytes[:-1]
        try:
            text = body_bytes.decode("utf-8-sig" if not truncated else "utf-8").strip()
        except UnicodeDecodeError:
            return f"【课题顶层三行锚点告警】`{candidate}` 非合法 UTF-8 编码，已拒绝注入，请保存为 UTF-8。"
        if not text:
            return ""
        trunc_note = (
            f"\n（提示：锚点文件超出 {MAX_PROJECT_ANCHORS_BYTES} UTF-8 字节上限，尾部已截断；请保持核心数学总纲、已否决路线与现役数据批次三行精简格式。）"
            if truncated else ""
        )
        return (
            "【课题顶层三行锚点 · 置顶恢复（核心数学总纲、已否决路线与现役数据批次）】\n"
            f"来源：{candidate}\n"
            f"{text}{trunc_note}"
        )
    return "### 主会话决策与课题锚点\n（当前工作区暂无 .cae/project_anchors.md 锚点文件）"


def load_subagent_receipts_summary(
    cwd: Optional[Path | str] = None,
    max_chars: int = 2000,
) -> str:
    """读取工兵回执 (.agents/subagent_receipts/*.json 与旧 subagent_receipts/*.json)，容错解析损坏文件，格式化输出。"""
    work_dir = Path(cwd) if cwd else Path.cwd()
    candidate_files: List[Path] = []
    seen_names: set[str] = set()

    for rel in (".agents/subagent_receipts", "subagent_receipts"):
        receipts_dir = work_dir / rel
        if receipts_dir.is_dir():
            try:
                for rf in receipts_dir.glob("*.json"):
                    if rf.is_file() and rf.name not in seen_names:
                        seen_names.add(rf.name)
                        candidate_files.append(rf)
            except OSError:
                continue

    if not candidate_files:
        return "### 子代理执行摘要\n（暂无工兵执行回执）"

    summaries: List[str] = []
    try:
        receipt_files = sorted(candidate_files, key=lambda p: p.stat().st_mtime if p.is_file() else 0, reverse=True)
    except OSError:
        return "### 子代理执行摘要\n（暂无有效工兵回执）"

    for rf in receipt_files[:10]:
        try:
            raw = rf.read_text(encoding="utf-8").strip()
            if not raw:
                continue
            data = json.loads(raw)
            if not isinstance(data, dict):
                continue
            rcpt_id = data.get("receipt_id") or rf.stem
            target = data.get("target") or "agent"
            exit_code = data.get("exit_code", 0)
            summary_txt = str(data.get("summary") or "").strip()
            status_str = "成功" if exit_code == 0 else f"失败 (code {exit_code})"
            item = f"- [{target}] {rcpt_id} ({status_str}): {summary_txt}"
            summaries.append(item)
        except Exception:
            # 容错跳过损坏或非法 JSON 文件
            continue

    if not summaries:
        return "### 子代理执行摘要\n（暂无有效工兵回执）"

    body = "\n".join(summaries)
    if len(body) > max_chars:
        body = body[:max_chars - 20] + "\n... [部分回执已折叠]"
    return f"### 子代理执行摘要\n{body}"


def format_user_words_markdown(records: List[Dict[str, Any]]) -> str:
    """将历轮用户对话记录格式化为 Markdown。"""
    if not records:
        return "### 用户对话历史\n（暂无历史用户对话记录）"
    blocks = ["### 用户对话历史"]
    for i, rec in enumerate(records, start=1):
        text = str(rec.get("content") or rec.get("text") or "").strip()
        ts = str(rec.get("timestamp") or "")
        header = f"#### 轮次 {i}" + (f" ({ts})" if ts else "")
        blocks.append(f"{header}\n{text}")
    return "\n\n".join(blocks)


def save_user_words_markdown(target_path: Path, records: List[Dict[str, Any]]) -> None:
    """持久化保存历轮用户对话记录至 Markdown 文件。"""
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        content = format_user_words_markdown(records)
        target_path.write_text(content, encoding="utf-8")
    except OSError:
        pass


def extract_codex_sqlite_user_words(db_path: Path, session_id: str = "") -> List[Dict[str, Any]]:
    """从 Codex 本地 SQLite 数据库提取用户原话。"""
    try:
        from _lib import transcript_adapter
        return transcript_adapter.read_codex_sqlite_user_words(db_path, session_id)
    except Exception:
        return []


def extract_user_words(transcript_path: Path) -> List[Dict[str, Any]]:
    """从会话 transcript 文件提取用户轮次发言（支持 JSONL 与 Codex SQLite 数据库）。"""
    if not transcript_path.is_file():
        return []
    if transcript_path.suffix.lower() in (".sqlite", ".db"):
        return extract_codex_sqlite_user_words(transcript_path)
    records: List[Dict[str, Any]] = []
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                    if not isinstance(item, dict):
                        continue
                    # Antigravity format
                    if item.get("type") == "USER_INPUT":
                        c = clean_user_content(item.get("content"))
                        if c:
                            records.append({"role": "user", "content": c, "timestamp": item.get("timestamp") or ""})
                        continue
                    # Codex format
                    if item.get("type") == "response_item":
                        p = item.get("payload")
                        if isinstance(p, dict) and p.get("role") == "user":
                            c = clean_user_content(p.get("content") or p.get("text"))
                            if c:
                                records.append({"role": "user", "content": c, "timestamp": item.get("timestamp") or ""})
                        continue
                    # Claude / standard format
                    role = item.get("role") or item.get("type")
                    if role in ("user", "human"):
                        c = clean_user_content(item.get("content") or item.get("text") or item.get("message"))
                        if c:
                            records.append({
                                "role": "user",
                                "content": c,
                                "timestamp": item.get("timestamp") or "",
                            })
                except json.JSONDecodeError:
                    continue
    except OSError:
        pass
    return records


def extract_codex_session_words(rollout_path: Path) -> List[Dict[str, Any]]:
    """从 Codex rollout 文件中提取用户原话。"""
    return extract_user_words(rollout_path)


def extract_claude_user_words(transcript_path: Path) -> List[Dict[str, Any]]:
    """从 Claude transcript 文件中提取用户原话。"""
    return extract_user_words(transcript_path)


def extract_main_dialogue_highlights(transcript_path: Path, max_items: int = 5) -> List[str]:
    """从宿主会话 transcript 提取近期主对话（助手/主控）关键可见结论摘要。"""
    if not transcript_path.is_file():
        return []
    highlights: List[str] = []
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    item = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(item, dict):
                    continue
                txt = ""
                if item.get("type") in ("PLANNER_RESPONSE", "MODEL_RESPONSE") or item.get("source") == "MODEL":
                    txt = clean_user_content(item.get("content") or item.get("text"))
                elif item.get("type") == "response_item" and isinstance(item.get("payload"), dict):
                    p = item["payload"]
                    if p.get("role") == "assistant":
                        txt = clean_user_content(p.get("content") or p.get("text"))
                elif item.get("role") in ("assistant", "model") or item.get("type") in ("assistant", "model"):
                    msg = item.get("message")
                    body = msg.get("content") if isinstance(msg, dict) else (item.get("content") or item.get("text"))
                    txt = clean_user_content(body)
                if txt:
                    outline = extract_assistant_reply_outline(txt, max_chars=120)
                    if outline and (not highlights or highlights[-1] != outline):
                        highlights.append(f"- {outline}")
    except OSError:
        return []
    return highlights[-max_items:]


def extract_native_subagent_highlights(transcript_path: Path, max_items: int = 5) -> List[str]:
    """从宿主会话 transcript 提取同端原生子代理（invoke_subagent / Task / 子线程）近期返回摘要。"""
    if not transcript_path.is_file():
        return []
    items_out: List[str] = []
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    item = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(item, dict):
                    continue
                raw_text = clean_user_content(
                    item.get("content") or item.get("text") or item.get("output")
                    or (item.get("payload", {}).get("output") if isinstance(item.get("payload"), dict) else "")
                )
                if not raw_text:
                    continue
                m = re.search(r"\[Message\][^\n]*sender=([A-Za-z0-9_-]+)[^\n]*content=(.+)", raw_text, re.DOTALL)
                if m and m.group(1) != "system":
                    sender_id = m.group(1)[:12]
                    outline = extract_assistant_reply_outline(m.group(2), max_chars=140)
                    if outline:
                        items_out.append(f"- [native:{sender_id}] {outline}")
                    continue
                tname = str(item.get("tool_name") or item.get("name") or "")
                if tname in ("Task", "Agent", "spawn_agent"):
                    outline = extract_assistant_reply_outline(raw_text, max_chars=140)
                    if outline:
                        items_out.append(f"- [native:{tname}] {outline}")
    except OSError:
        return []
    return items_out[-max_items:]


def codex_hook_session(payload: Dict[str, Any], state_dir: Optional[Path] = None, log_dir: Optional[Path] = None) -> Any:
    """处理 Codex 会话钩子辅助函数。"""
    sid = str(payload.get("session_id") or "")
    tp = str(payload.get("transcript_path") or "")
    is_headless = os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0")
    return (sid, tp, False, is_headless)


def claude_hook_session(payload: Dict[str, Any], state_dir: Optional[Path] = None, log_dir: Optional[Path] = None) -> Any:
    """处理 Claude 会话钩子辅助函数。"""
    sid = str(payload.get("session_id") or "")
    tp = str(payload.get("transcript_path") or "")
    is_headless = os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0")
    return (sid, tp, False, is_headless)


# 兼容垫片函数（防止旧版本单测调用异常）
def find_session_pending_tickets(session_id: str, state_dir: Path) -> List[Dict[str, Any]]:
    return []


def find_session_pending_ticket(session_id: str, state_dir: Path) -> Optional[Dict[str, Any]]:
    return None


def find_session_approved_tickets(session_id: str, state_dir: Path) -> List[Dict[str, Any]]:
    return []


def load_unreported_heavy_completions(session_id: str, state_dir: Path) -> List[Dict[str, Any]]:
    return []


def mark_heavy_completions_reported(session_id: str, state_dir: Path, reported: Sequence[Any]) -> None:
    pass


def render_pending_workflow_block(ticket: Optional[Dict[str, Any]]) -> str:
    return ""


def _read_state_json(ptr: Path) -> Dict[str, Any]:
    if ptr.is_file():
        try:
            return json.loads(ptr.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _load_truncated_contents_map(path: Path) -> Dict[str, Any]:
    return {}


def decode_jsonl_line(raw: str) -> str:
    return raw.strip()

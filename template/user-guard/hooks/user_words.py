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


def detect_hook_client(payload: Dict[str, Any], default: str = "") -> str:
    """从 payload 中探测调用客户端名称 (antigravity / codex / claude / dsh)。"""
    for key in ("_client", "client", "client_name", "app", "source_client"):
        val = str(payload.get(key) or "").strip().lower()
        if val in ("antigravity", "codex", "claude", "dsh"):
            return val
    # 启发式判断
    if "tool_name" in payload and "tool_input" in payload:
        return "claude"
    if "tools" in payload or "functions" in payload:
        return "codex"
    return default or "antigravity"


def load_fleet_profile(hooks_dir: Optional[Path] = None) -> Dict[str, Any]:
    """读取 fleet_profile.json 并合并 fleet_profile.local.json。"""
    hdir = hooks_dir or HOOKS_DIR
    profile_path = hdir.parents[0] / "skills" / "cae-harness" / "fleet_profile.json"
    if not profile_path.is_file():
        # 尝试相对路径定位
        candidate = hdir / "fleet_profile.json"
        if candidate.is_file():
            profile_path = candidate
    base_data: Dict[str, Any] = {}
    if profile_path.is_file():
        try:
            base_data = json.loads(profile_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    local_path = profile_path.with_name("fleet_profile.local.json")
    if local_path.is_file():
        try:
            local_data = json.loads(local_path.read_text(encoding="utf-8"))
            if isinstance(local_data, dict):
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
    state_dir = Path(os.environ.get("USER_GUARD_STATE_DIR") or hdir / "state")
    log_dir = Path(os.environ.get("USER_GUARD_LOG_DIR") or hdir / "logs")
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


def load_project_anchors_block(
    cwd: Optional[Path | str] = None,
    state_dir: Optional[Path] = None,
    conversation_id: str = "",
) -> str:
    """读取课题三行锚点文件 (.cae/project_anchors.md)。"""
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
            content = candidate.read_text(encoding="utf-8").strip()
            if content:
                return f"### 主会话决策与课题锚点\n{content}"
        except OSError:
            pass
    return "### 主会话决策与课题锚点\n（当前工作区暂无 .cae/project_anchors.md 锚点文件）"


def load_subagent_receipts_summary(
    cwd: Optional[Path | str] = None,
    max_chars: int = 2000,
) -> str:
    """读取工兵回执 (subagent_receipts/*.json)，容错解析损坏文件，格式化输出。"""
    work_dir = Path(cwd) if cwd else Path.cwd()
    receipts_dir = work_dir / "subagent_receipts"
    if not receipts_dir.is_dir():
        return "### 子代理执行摘要\n（暂无工兵执行回执）"

    summaries: List[str] = []
    receipt_files = sorted(receipts_dir.glob("*.json"), key=lambda p: p.stat().st_mtime if p.is_file() else 0, reverse=True)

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


def extract_user_words(transcript_path: Path) -> List[Dict[str, Any]]:
    """从会话 transcript 文件提取用户轮次发言。"""
    if not transcript_path.is_file():
        return []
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


def codex_hook_session(payload: Dict[str, Any], state_dir: Path, log_dir: Path) -> Dict[str, Any]:
    """处理 Codex 会话钩子辅助函数。"""
    sid = str(payload.get("session_id") or "")
    return {"session_id": sid, "client": "codex"}


def claude_hook_session(payload: Dict[str, Any], state_dir: Path, log_dir: Path) -> Dict[str, Any]:
    """处理 Claude 会话钩子辅助函数。"""
    sid = str(payload.get("session_id") or "")
    return {"session_id": sid, "client": "claude"}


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

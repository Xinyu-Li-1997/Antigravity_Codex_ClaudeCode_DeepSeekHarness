# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
sync_mirror.py - L2 宿主微内核云盘动静分离提纯镜像器（仅依赖 Python 3.11+ 标准库与 L0）。

职责边界：
1. 动静分离：将四端原始高噪声日志（大量工具输出、中间调用、未压缩轨迹）提纯为去噪 Markdown 对话；
2. 正式工件聚合：提取四端顶级工件（AGY Artifacts、CC Plans、Codex Rules、DSH 脱敏 Profiles）；
3. 课题锚点与交接快照：拷贝 .cae/project_anchors.md、handoff/ 静态交接区及纯 Markdown 领域技能参考；
4. CC Switch 供应商卡片 100% 脱敏导出 JSON/MD 快照；
5. 轻量接入宿主 SessionEnd / Stop 增量调用；未配置 cloud_sync_dir 时 0 开销静默跳过；
6. 严格单向下沉：仅依赖 Python 标准库与 L0 (uguard_core)，严禁导入 L1/L3/L4。
"""

from __future__ import annotations

import contextlib
import datetime
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

# ─────────────────────────────────────────────────────────────────────────────
# L0 依赖引入（严禁导入 L1 / L3 / L4）
# ─────────────────────────────────────────────────────────────────────────────

try:
    from . import uguard_core as _core
except ImportError:
    try:
        from _lib import uguard_core as _core
    except ImportError:
        import uguard_core as _core

atomic_write_text = getattr(_core, "atomic_write_text", None)
atomic_write_json = getattr(_core, "atomic_write_json", None)


def _safe_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if atomic_write_text is not None:
        try:
            atomic_write_text(path, content, encoding="utf-8")
            return
        except Exception:
            pass
    path.write_text(content, encoding="utf-8", errors="replace")


def _safe_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if atomic_write_json is not None:
        try:
            atomic_write_json(path, data, indent=2, ensure_ascii=False)
            return
        except Exception:
            pass
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ─────────────────────────────────────────────────────────────────────────────
# 配置与路径解析
# ─────────────────────────────────────────────────────────────────────────────

def _find_fleet_profile_file(repo_root: Optional[Path] = None) -> Optional[Path]:
    env_prof = os.environ.get("CAE_FLEET_PROFILE", "").strip()
    if env_prof:
        p_env = Path(env_prof).expanduser()
        return p_env if p_env.is_file() else None
    candidates: List[Path] = []
    if repo_root:
        candidates.append(repo_root / "template" / "user-guard" / "skills" / "cae-harness" / "fleet_profile.json")
        candidates.append(repo_root / "fleet_profile.json")
    here = Path(__file__).resolve()
    # hooks/_lib/sync_mirror.py -> template/user-guard/hooks/_lib -> template/user-guard
    candidates.append(here.parents[2] / "skills" / "cae-harness" / "fleet_profile.json")
    candidates.append(Path.home() / ".gemini" / "config" / "plugins" / "user-guard" / "skills" / "cae-harness" / "fleet_profile.json")
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _load_sync_profile_doc(profile_file: Path) -> Dict[str, Any]:
    """加载 fleet_profile.json 并支持 CAE_FLEET_PROFILE_LOCAL 测试沙箱隔离覆盖。"""
    if "CAE_FLEET_PROFILE_LOCAL" in os.environ:
        base_doc: Dict[str, Any] = {}
        try:
            loaded = json.loads(profile_file.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                base_doc = loaded
        except Exception:
            base_doc = {}
        loc_raw = os.environ.get("CAE_FLEET_PROFILE_LOCAL", "").strip()
        if loc_raw and Path(loc_raw).is_file():
            try:
                loc_doc = json.loads(Path(loc_raw).read_text(encoding="utf-8-sig"))
                if isinstance(loc_doc, dict) and hasattr(_core, "_deep_merge_dict"):
                    base_doc = _core._deep_merge_dict(base_doc, loc_doc)
                elif isinstance(loc_doc, dict):
                    base_doc = {**base_doc, **loc_doc}
            except Exception:
                pass
        return base_doc
    if hasattr(_core, "load_profile_with_local"):
        return _core.load_profile_with_local(profile_file)
    try:
        return json.loads(profile_file.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def _detect_os_side() -> str:
    """探测当前运行侧：'win' | 'wsl' | 'linux'。"""
    if os.name == "nt":
        return "win"
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return "wsl"
    try:
        pv = Path("/proc/version")
        if pv.is_file() and "microsoft" in pv.read_text(encoding="utf-8", errors="ignore").lower():
            return "wsl"
    except OSError:
        pass
    return "linux"


def _adapt_cross_side_path_and_tag(raw_dir: str, raw_tag: str, side: str) -> Tuple[str, str]:
    """当双侧共享同一份工作区 fleet_profile.local.json 时，自动按当前运行侧隔离 WIN 与 WSL 目录和标签，杜绝串写。"""
    d_out = raw_dir.strip()
    t_out = raw_tag.strip()
    if side == "wsl":
        if re.search(r"[-_]win$", t_out, re.IGNORECASE):
            t_out = re.sub(r"([-_])win$", r"\1wsl", t_out, flags=re.IGNORECASE)
        m_drv = re.match(r"^([A-Za-z]):[\\/](.*)$", d_out)
        if m_drv:
            drv = m_drv.group(1).lower()
            rest = m_drv.group(2).replace("\\", "/")
            rest = re.sub(r"(^|/)WIN(/|$)", r"\1WSL\2", rest)
            d_out = f"/mnt/{drv}/{rest}"
    elif side == "win":
        if re.search(r"[-_]wsl$", t_out, re.IGNORECASE):
            t_out = re.sub(r"([-_])wsl$", r"\1win", t_out, flags=re.IGNORECASE)
        m_mnt = re.match(r"^/mnt/([a-zA-Z])/(.*)$", d_out)
        if m_mnt:
            drv = m_mnt.group(1).upper()
            rest = m_mnt.group(2).replace("/", "\\")
            rest = re.sub(r"(^|\\)WSL(\\|$)", r"\1WIN\2", rest)
            d_out = f"{drv}:\\{rest}"
    return d_out, t_out


def resolve_sync_config(
    repo_root: Optional[Path] = None,
    target_dir: Optional[Path] = None,
    machine_tag: Optional[str] = None,
) -> Tuple[Optional[Path], str]:
    """解析云盘同步根目录与机器标签（支持 WIN/WSL 双侧独立字典与跨侧防串写转换）。"""
    side = _detect_os_side()
    # 1. 优先使用显式参数
    eff_dest = target_dir
    eff_tag = machine_tag

    # 2. 检查环境变量
    if not eff_dest:
        env_dir = os.environ.get("UGUARD_CLOUD_SYNC_DIR", "").strip()
        if env_dir:
            eff_dest = Path(env_dir).expanduser()

    if not eff_tag:
        env_tag = os.environ.get("UGUARD_MACHINE_TAG", "").strip()
        if env_tag:
            eff_tag = env_tag

    # 3. 检查 fleet_profile.local.json / fleet_profile.json
    if eff_dest is None or eff_tag is None:
        profile_file = _find_fleet_profile_file(repo_root)
        if profile_file and profile_file.is_file():
            doc = _load_sync_profile_doc(profile_file)

            tunables = doc.get("runtime_tunables") if isinstance(doc.get("runtime_tunables"), dict) else {}
            by_side_dir = tunables.get("cloud_sync_dir_by_side") if isinstance(tunables.get("cloud_sync_dir_by_side"), dict) else {}
            by_side_tag = tunables.get("machine_tag_by_side") if isinstance(tunables.get("machine_tag_by_side"), dict) else {}

            raw_cfg_dir = ""
            if eff_dest is None:
                side_d = by_side_dir.get(side)
                if isinstance(side_d, str) and side_d.strip():
                    raw_cfg_dir = side_d.strip()
                else:
                    d_val = tunables.get("cloud_sync_dir") or doc.get("cloud_sync_dir")
                    if isinstance(d_val, str) and d_val.strip():
                        raw_cfg_dir = d_val.strip()

            raw_cfg_tag = ""
            if eff_tag is None:
                side_t = by_side_tag.get(side)
                if isinstance(side_t, str) and side_t.strip():
                    raw_cfg_tag = side_t.strip()
                else:
                    t_val = tunables.get("machine_tag") or doc.get("machine_tag")
                    if isinstance(t_val, str) and t_val.strip():
                        raw_cfg_tag = t_val.strip()

            if raw_cfg_dir or raw_cfg_tag:
                adj_dir, adj_tag = _adapt_cross_side_path_and_tag(raw_cfg_dir, raw_cfg_tag, side)
                if eff_dest is None and adj_dir:
                    eff_dest = Path(adj_dir).expanduser()
                if eff_tag is None and adj_tag:
                    eff_tag = adj_tag

    final_tag = (eff_tag or "desktop").strip()
    final_dest = eff_dest if eff_dest and str(eff_dest).strip() else None
    return final_dest, final_tag


# ─────────────────────────────────────────────────────────────────────────────
# 1. 对话去噪与 Markdown 提纯
# ─────────────────────────────────────────────────────────────────────────────

def _clean_text_noise(text: str) -> str:
    """清理内部控制字符、剥离系统附加元数据包裹并保证换行统一。"""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    m_req = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, re.DOTALL)
    if m_req:
        text = m_req.group(1)
    else:
        text = re.sub(r"<ADDITIONAL_METADATA>[\s\S]*?</ADDITIONAL_METADATA>", "", text)
        text = re.sub(r"<USER_SETTINGS_CHANGE>[\s\S]*?</USER_SETTINGS_CHANGE>", "", text)
    return text.strip()


def _derive_session_id_from_path(fpath: Path) -> str:
    """从四端会话日志路径提取唯一会话 ID（避免 Antigravity transcript.jsonl 与 DSH session.v4.jsonl.zstd 撞名）。"""
    sid = fpath.stem
    while sid.endswith((".jsonl", ".zstd", ".zst")):
        sid = Path(sid).stem
    if sid in ("transcript", "transcript_full") or sid.startswith("session.") or sid == "session":
        parts = fpath.parts
        for idx, part in enumerate(parts):
            if part == ".system_generated" and idx >= 1:
                return parts[idx - 1]
        if fpath.parent.name not in ("", ".", "logs", "transcripts", "sessions"):
            return fpath.parent.name
    return sid


def _truncate_middle(s: str, max_chars: int = 160) -> str:
    if len(s) <= max_chars:
        return s
    half = (max_chars - 5) // 2
    return s[:half] + " ... " + s[-half:]


def parse_and_denoise_transcript(path: Path, client: str = "auto") -> List[Dict[str, Any]]:
    """读取并去噪对话日志，返回统一轮次结构列表。"""
    if not path.is_file():
        return []

    # 自动探测客户端类型
    p_str = str(path).lower()
    if client == "auto":
        if "gemini" in p_str or "antigravity" in p_str:
            client = "antigravity"
        elif "claude" in p_str:
            client = "claude"
        elif "codex" in p_str:
            client = "codex"
        elif "dsh" in p_str or "deepseek" in p_str:
            client = "dsh"
        else:
            client = "generic"

    lines: List[str] = []
    if path.name.endswith(".zstd") or path.name.endswith(".zst"):
        # DSH .zstd 弹性解压防护
        decompressed = False
        try:
            import zstandard  # type: ignore
            with open(path, "rb") as fh:
                dctx = zstandard.ZstdDecompressor()
                raw_bytes = dctx.stream_reader(fh).read()
                lines = raw_bytes.decode("utf-8", errors="replace").splitlines()
                decompressed = True
        except (ImportError, Exception):
            pass

        if not decompressed:
            # 降级尝试 Python 3.14+ 标准库 compression.zstd、zstd CLI 或本机 Node.js 22.15+/24+ 内置 zlib.zstdDecompressSync
            try:
                from compression import zstd as _py_zstd  # type: ignore
                lines = _py_zstd.decompress(path.read_bytes()).decode("utf-8", errors="replace").splitlines()
                decompressed = True
            except (ImportError, Exception):
                pass

        if not decompressed:
            node_js = "process.stdout.write(require('zlib').zstdDecompressSync(require('fs').readFileSync(process.argv[1])))"
            for cmd in (
                ["zstd", "-dc", str(path)],
                ["node", "-e", node_js, str(path)],
            ):
                try:
                    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
                    if res.returncode == 0 and res.stdout:
                        lines = res.stdout.decode("utf-8", errors="replace").splitlines()
                        decompressed = True
                        break
                except (FileNotFoundError, OSError, subprocess.SubprocessError):
                    continue

        if not decompressed:
            # 无法解压时安全跳过，严禁崩溃
            sys.stderr.write(f"【sync_mirror】跳过无法解压的 zstd 文件（未安装 zstandard 模块或 zstd CLI）: {path.name}\n")
            return []
    else:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()
        except Exception:
            return []

    turns: List[Dict[str, Any]] = []
    current_user = ""
    current_assistant = ""
    current_tools: List[str] = []

    for line in lines:
        line_str = line.strip()
        if not line_str:
            continue
        try:
            rec = json.loads(line_str)
        except Exception:
            continue
        if not isinstance(rec, dict):
            continue

        role = ""
        content = ""

        # 1. 结构形式 A: {"role": ..., "content": ...}
        if "role" in rec:
            role = str(rec.get("role") or "").lower()
            val = rec.get("content")
            if isinstance(val, str):
                content = val
            elif isinstance(val, list):
                # 嵌套块
                texts: List[str] = []
                for b in val:
                    if isinstance(b, dict):
                        b_type = str(b.get("type") or "").lower()
                        if b_type == "text" and "text" in b:
                            texts.append(str(b["text"]))
                        elif b_type in ("tool_use", "tool_call"):
                            tname = b.get("name") or b.get("tool") or "tool"
                            current_tools.append(f"调用工具: {tname}")
                        elif b_type in ("tool_result", "function_response"):
                            current_tools.append("工具返回结果")
                    elif isinstance(b, str):
                        texts.append(b)
                content = "\n".join(texts)

        # 2. 结构形式 B: Claude Code 风格 {"type": "user"|"assistant", "message": {...}}
        elif "type" in rec and isinstance(rec.get("message"), dict):
            m = rec["message"]
            role = str(m.get("role") or rec.get("type") or "").lower()
            val = m.get("content")
            if isinstance(val, str):
                content = val
            elif isinstance(val, list):
                texts = []
                for b in val:
                    if isinstance(b, dict):
                        b_type = str(b.get("type") or "").lower()
                        if b_type == "text" and "text" in b:
                            texts.append(str(b["text"]))
                        elif b_type in ("tool_use", "tool_call"):
                            tname = b.get("name") or b.get("tool") or "tool"
                            current_tools.append(f"调用工具: {tname}")
                    elif isinstance(b, str):
                        texts.append(b)
                content = "\n".join(texts)

        # 3. 结构形式 C: Antigravity / Gemini parts 风格
        elif "parts" in rec or "author" in rec:
            author = str(rec.get("author") or rec.get("role") or "").lower()
            if "user" in author:
                role = "user"
            elif "model" in author or "agent" in author or "assistant" in author:
                role = "assistant"
            parts = rec.get("parts")
            if isinstance(parts, list):
                texts = []
                for p in parts:
                    if isinstance(p, dict):
                        if "text" in p:
                            texts.append(str(p["text"]))
                        elif "functionCall" in p:
                            fc = p["functionCall"]
                            current_tools.append(f"调用工具: {fc.get('name', 'unknown')}")
                    elif isinstance(p, str):
                        texts.append(p)
                content = "\n".join(texts)
            elif isinstance(rec.get("content"), str):
                content = str(rec.get("content"))

        # 4. 结构形式 D: Antigravity 真机 step 轨迹 (USER_INPUT / PLANNER_RESPONSE / GENERIC 提问卡回执) 与 Codex rollout (response_item / event_msg)
        if not role:
            rec_type = str(rec.get("type") or "").strip()
            rec_type_up = rec_type.upper()
            if rec_type_up in ("USER_INPUT", "CORTEX_STEP_TYPE_USER_INPUT") or isinstance(rec.get("userInput"), dict):
                raw_u = rec.get("content") or rec.get("text") or ""
                if not raw_u and isinstance(rec.get("userInput"), dict):
                    ui = rec["userInput"]
                    raw_u = ui.get("userResponse") or ui.get("query") or ui.get("text") or ""
                raw_u_str = str(raw_u or "")
                # 系统唤醒中的子代理完成回执记入当前轮工具摘要，不拆碎人类主轮次
                m_sub = re.search(r"\[Message\][^\n]*sender=([A-Za-z0-9_-]+)[^\n]*content=(.+)", raw_u_str, re.DOTALL)
                if m_sub and "<USER_REQUEST>" not in raw_u_str:
                    current_tools.append(f"子代理回执({m_sub.group(1)[:12]}): {_truncate_middle(m_sub.group(2).strip(), 180)}")
                    continue
                if "<SYSTEM_MESSAGE>" in raw_u_str and "<USER_REQUEST>" not in raw_u_str:
                    continue
                role = "user"
                content = raw_u_str
            elif rec_type_up in ("PLANNER_RESPONSE", "MODEL_RESPONSE", "CORTEX_STEP_TYPE_PLANNER_RESPONSE") or isinstance(rec.get("plannerResponse"), dict):
                role = "assistant"
                pr = rec.get("plannerResponse") if isinstance(rec.get("plannerResponse"), dict) else {}
                content = str(pr.get("response") or pr.get("text") or rec.get("content") or rec.get("text") or "")
                tcs = pr.get("toolCalls") or rec.get("toolCalls")
                if isinstance(tcs, list):
                    for tc in tcs:
                        if isinstance(tc, dict) and (tc.get("name") or tc.get("toolName")):
                            current_tools.append(f"调用工具: {tc.get('name') or tc.get('toolName')}")
            elif rec_type_up == "GENERIC" and isinstance(rec.get("content"), str) and "\nA1:" in rec["content"]:
                m_ans = re.search(r"(A1:[\s\S]+)$", rec["content"])
                if m_ans:
                    ans_clean = re.sub(r"<SYSTEM_MESSAGE>[\s\S]*", "", m_ans.group(1)).strip()
                    if ans_clean:
                        role = "user"
                        content = f"【提问卡选择】\n{ans_clean}"
            elif rec_type == "response_item" and isinstance(rec.get("payload"), dict):
                pl = rec["payload"]
                p_role = str(pl.get("role") or "").lower()
                if p_role in ("user", "assistant"):
                    p_cnt = pl.get("content")
                    if isinstance(p_cnt, str):
                        role = p_role
                        content = p_cnt
                    elif isinstance(p_cnt, list):
                        p_texts: List[str] = []
                        for blk in p_cnt:
                            if isinstance(blk, dict):
                                bt = str(blk.get("type") or "").lower()
                                if bt in ("input_text", "output_text", "text") and isinstance(blk.get("text"), str):
                                    p_texts.append(blk["text"])
                        joined_p = "\n".join(p_texts).strip()
                        # 跳过 Codex 首帧系统环境注入块 (<environment_context> / # AGENTS.md)
                        if p_role == "user" and (joined_p.startswith("<environment_context>") or joined_p.startswith("# AGENTS.md") or "<!-- user-guard:managed:start -->" in joined_p):
                            continue
                        role = p_role
                        content = joined_p
                elif str(pl.get("type") or "") in ("function_call", "custom_tool_call") and pl.get("name"):
                    current_tools.append(f"调用工具: {pl.get('name')}")
            elif rec_type in ("user/message", "assistant/message", "tool/call") and isinstance(rec.get("data"), dict):
                d_obj = rec["data"]
                if rec_type == "tool/call" and d_obj.get("name"):
                    current_tools.append(f"调用工具: {d_obj.get('name')}")
                    continue
                if rec_type == "user/message":
                    if str(d_obj.get("source") or "").lower() in ("system", "hook"):
                        continue
                    role = "user"
                    u_c = d_obj.get("content")
                else:
                    role = "assistant"
                    m_in = d_obj.get("message")
                    u_c = m_in.get("content") if isinstance(m_in, dict) else (m_in if m_in is not None else d_obj.get("content"))
                if isinstance(u_c, str):
                    content = u_c
                elif isinstance(u_c, list):
                    d_texts: List[str] = []
                    for blk in u_c:
                        if isinstance(blk, dict) and isinstance(blk.get("text"), str):
                            d_texts.append(blk["text"])
                        elif isinstance(blk, str):
                            d_texts.append(blk)
                    content = "\n".join(d_texts)
            elif rec_type == "event_msg" and isinstance(rec.get("payload"), dict):
                pl = rec["payload"]
                ev_t = str(pl.get("type") or "").lower()
                if ev_t == "TokenCount".lower():
                    continue

        # 5. 单字段快捷匹配
        if not role:
            if "user_prompt" in rec:
                role = "user"
                content = str(rec["user_prompt"])
            elif "assistant_response" in rec:
                role = "assistant"
                content = str(rec["assistant_response"])

        content = _clean_text_noise(content)
        if not content and not current_tools:
            continue

        if role in ("user", "human"):
            if current_user and (current_assistant or current_tools):
                turns.append({
                    "user": current_user,
                    "assistant": current_assistant,
                    "tools": list(current_tools),
                })
                current_assistant = ""
                current_tools.clear()
            current_user = content
        elif role in ("assistant", "model", "agent"):
            current_assistant = (current_assistant + "\n\n" + content).strip() if current_assistant else content

    if current_user or current_assistant or current_tools:
        turns.append({
            "user": current_user,
            "assistant": current_assistant,
            "tools": list(current_tools),
        })

    return turns


def format_turns_to_markdown(
    turns: List[Dict[str, Any]],
    session_id: str,
    client: str,
    timestamp_str: str = "",
) -> str:
    """将提纯轮次渲染为规范 Markdown 文档。"""
    ts = timestamp_str or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines: List[str] = [
        f"# 会话对话提纯: {session_id}",
        "",
        f"- **客户端**: `{client}`",
        f"- **提纯时间**: `{ts}`",
        f"- **对话轮次**: {len(turns)}",
        "",
        "---",
        "",
    ]

    for i, t in enumerate(turns, 1):
        u_text = t.get("user", "").strip() or "*(无文本输入)*"
        a_text = t.get("assistant", "").strip() or "*(无文本回复)*"
        tools = t.get("tools", [])

        lines.append(f"## 轮次 {i} - 用户 (User)")
        lines.append("")
        lines.append(u_text)
        lines.append("")
        lines.append(f"## 轮次 {i} - 助手 (Assistant)")
        lines.append("")
        lines.append(a_text)
        lines.append("")

        if tools:
            lines.append("### 执行摘要 (Summary)")
            # 去重保持顺序
            seen = set()
            for item in tools:
                if item not in seen:
                    seen.add(item)
                    lines.append(f"- {item}")
            lines.append("")
        lines.append("---")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def _sanitize_filename(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "_", name).strip()


def export_conversations_plate(
    source_dirs: List[Path],
    dest_dir: Path,
    dry_run: bool = False,
    *,
    force_full: bool = True,
) -> int:
    """提取四端对话日志并提纯输出至 mirrors/<machine_tag>/conversations/。"""
    if not dry_run:
        dest_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    exported_names: Set[str] = set()

    for s_dir in source_dirs:
        if not s_dir.exists():
            continue
        # 扫描 jsonl 与 jsonl.zstd 文件
        pattern_matches: List[Path] = []
        if s_dir.is_file():
            pattern_matches.append(s_dir)
        else:
            for root, _, files in os.walk(s_dir):
                for f in files:
                    if f.endswith(".jsonl") or f.endswith(".jsonl.zstd") or f.endswith(".zst"):
                        pattern_matches.append(Path(root) / f)

        for fpath in pattern_matches:
            # 若同目录已有紧凑 transcript.jsonl，跳过重复的 transcript_full.jsonl
            if fpath.name == "transcript_full.jsonl" and (fpath.parent / "transcript.jsonl").is_file():
                continue
            # 跳过纯内部钩子状态与增量小缓存文件
            if fpath.name.endswith("_user_prompts.jsonl") or "hooks" in {p.lower() for p in fpath.parts}:
                continue

            # 确定所属客户端
            fpath_str = str(fpath).lower()
            client = "generic"
            if "gemini" in fpath_str or "antigravity" in fpath_str:
                client = "antigravity"
            elif "claude" in fpath_str:
                client = "claude"
            elif "codex" in fpath_str:
                client = "codex"
            elif "dsh" in fpath_str or "deepseek" in fpath_str:
                client = "dsh"

            sid = _derive_session_id_from_path(fpath)
            sid_safe = _sanitize_filename(sid)
            out_name = f"{client}_{sid_safe}.md"
            if out_name in exported_names:
                continue

            out_file = dest_dir / out_name
            if not force_full and not dry_run and out_file.is_file():
                try:
                    if out_file.stat().st_mtime >= fpath.stat().st_mtime:
                        exported_names.add(out_name)
                        count += 1
                        continue
                except OSError:
                    pass

            turns = parse_and_denoise_transcript(fpath, client=client)
            if not turns:
                continue

            md_content = format_turns_to_markdown(turns, sid, client)
            if not dry_run:
                _safe_write_text(out_file, md_content)
            exported_names.add(out_name)
            count += 1

    return count


# ─────────────────────────────────────────────────────────────────────────────
# 2. 正式工件汇聚 (Artifacts)
# ─────────────────────────────────────────────────────────────────────────────

def _sanitize_yaml_content(content: str) -> str:
    """对 YAML 配置文件脱敏所有敏感 Token 与密钥。"""
    sanitized_lines = []
    secret_pat = re.compile(
        r'^(?P<prefix>\s*[\w\-\.]+:\s*)(?P<val>["\']?(?:sk-|Bearer |ghp_|eyJ)[\w\-\.]{6,}["\']?)',
        re.IGNORECASE,
    )
    key_name_pat = re.compile(
        r'^(?P<prefix>\s*[\w\-\.]*(?:key|token|secret|password|auth|credential|private|bearer)[\w\-\.]*:\s*)(?P<val>.*)$',
        re.IGNORECASE,
    )

    for line in content.splitlines():
        m_key = key_name_pat.match(line)
        if m_key:
            val_part = m_key.group("val").strip()
            if val_part and val_part != "[REDACTED]":
                sanitized_lines.append(f"{m_key.group('prefix')}\"[REDACTED]\"")
                continue
        m_sec = secret_pat.match(line)
        if m_sec:
            sanitized_lines.append(f"{m_sec.group('prefix')}\"[REDACTED]\"")
            continue
        sanitized_lines.append(line)
    return "\n".join(sanitized_lines) + "\n"


def export_artifacts_plate(
    repo_root: Optional[Path],
    dest_dir: Path,
    dry_run: bool = False,
    include_user_home: bool = False,
) -> int:
    """汇聚四端正式工件至 mirrors/<machine_tag>/artifacts/。"""
    if not dry_run:
        dest_dir.mkdir(parents=True, exist_ok=True)
    count = 0

    # 1. Antigravity 顶层 Artifacts（支持仓库内与 ~/.gemini/antigravity*/brain/<conv_id>/ 顶层正式工件，排除 scratch 与 .system_generated）
    agy_dest = dest_dir / "antigravity"
    agy_sources = []
    if repo_root:
        agy_sources.extend([
            repo_root / ".agents" / "teamwork",
            repo_root / ".gemini" / "antigravity" / "artifacts",
            repo_root / "artifacts",
        ])
    if include_user_home or not repo_root:
        agy_sources.append(Path.home() / ".gemini" / "antigravity" / "artifacts")
    for src in agy_sources:
        if src.is_dir():
            for f in src.iterdir():
                if f.is_file() and f.suffix in (".md", ".json", ".png", ".pdf", ".py", ".txt", ".csv", ".svg"):
                    if not dry_run:
                        agy_dest.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, agy_dest / f.name)
                    count += 1

    if include_user_home or not repo_root:
        for agy_product in ("antigravity", "antigravity-cli", "antigravity-ide"):
            brain_root = Path.home() / ".gemini" / agy_product / "brain"
            if not brain_root.is_dir():
                continue
            for conv_folder in brain_root.iterdir():
                if not conv_folder.is_dir() or conv_folder.name.startswith("."):
                    continue
                for f in conv_folder.iterdir():
                    if not f.is_file():
                        continue
                    if f.name.startswith(".") or f.name.endswith(".resolved") or ".metadata." in f.name:
                        continue
                    if f.suffix.lower() in (".md", ".png", ".pdf", ".svg", ".csv"):
                        if not dry_run:
                            agy_dest.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(f, agy_dest / f"{_sanitize_filename(conv_folder.name)}_{f.name}")
                        count += 1

    # 2. Claude Code plans/*.md
    claude_dest = dest_dir / "claude"
    cc_sources = []
    if repo_root:
        cc_sources.append(repo_root / "plans")
        cc_sources.append(repo_root / ".claude" / "plans")
    if include_user_home or not repo_root:
        cc_sources.append(Path.home() / ".claude" / "plans")
    for src in cc_sources:
        if src.is_dir():
            for f in src.glob("*.md"):
                if f.is_file():
                    if not dry_run:
                        claude_dest.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, claude_dest / f.name)
                    count += 1

    # 3. Codex rules/*.rules
    codex_dest = dest_dir / "codex"
    cx_sources = []
    if repo_root:
        cx_sources.append(repo_root / "rules")
        cx_sources.append(repo_root / ".codex" / "rules")
    if include_user_home or not repo_root:
        cx_sources.append(Path.home() / ".codex" / "rules")
    for src in cx_sources:
        if src.is_dir():
            for f in src.glob("*.rules"):
                if f.is_file():
                    if not dry_run:
                        codex_dest.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, codex_dest / f.name)
                    count += 1

    # 4. DeepSeek Harness profiles/*.patch.yml (脱敏复制)
    dsh_dest = dest_dir / "dsh"
    dsh_sources = []
    if repo_root:
        dsh_sources.append(repo_root / "profiles")
        dsh_sources.append(repo_root / ".dsh" / "profiles")
    if include_user_home or not repo_root:
        dsh_sources.append(Path.home() / ".dsh" / "profiles")
    for src in dsh_sources:
        if src.is_dir():
            for f in src.glob("*.patch.yml"):
                if f.is_file():
                    try:
                        content = f.read_text(encoding="utf-8", errors="replace")
                        sanitized = _sanitize_yaml_content(content)
                        if not dry_run:
                            dsh_dest.mkdir(parents=True, exist_ok=True)
                            _safe_write_text(dsh_dest / f.name, sanitized)
                        count += 1
                    except Exception:
                        pass

    return count


# ─────────────────────────────────────────────────────────────────────────────
# 3. 课题锚点、交接快照与领域技能复制 (Project)
# ─────────────────────────────────────────────────────────────────────────────

def export_project_plate(
    repo_root: Optional[Path],
    dest_dir: Path,
    dry_run: bool = False,
) -> int:
    """镜像课题根目录锚点、交接区与纯 Markdown 技能文档至 mirrors/<machine_tag>/project/。"""
    if not dry_run:
        dest_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    root = repo_root or Path.cwd()

    # 1. .cae/project_anchors.md
    anchor_candidates = [
        root / ".cae" / "project_anchors.md",
        root / "project_anchors.md",
    ]
    for ac in anchor_candidates:
        if ac.is_file():
            if not dry_run:
                (dest_dir / ".cae").mkdir(parents=True, exist_ok=True)
                shutil.copy2(ac, dest_dir / ".cae" / "project_anchors.md")
                shutil.copy2(ac, dest_dir / "project_anchors.md")
            count += 1
            break

    # 2. handoff/ 静态交接区
    handoff_dir = root / "handoff"
    if handoff_dir.is_dir():
        dest_handoff = dest_dir / "handoff"
        for f in handoff_dir.iterdir():
            if f.is_file() and not f.name.startswith("."):
                if not dry_run:
                    dest_handoff.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dest_handoff / f.name)
                count += 1

    # 3. 纯 Markdown 技能参考文档（仅复制 .md，严禁复制 .py / 脚本）
    skills_dest = dest_dir / "skills"
    skill_search_roots = [
        root / "template" / "user-guard" / "skills",
        Path.home() / ".gemini" / "config" / "plugins" / "user-guard" / "skills",
    ]
    for s_root in skill_search_roots:
        if s_root.is_dir():
            for sname in ("cae-axioms", "cae-writing", "cae-harness"):
                sfile = s_root / sname / "SKILL.md"
                if sfile.is_file():
                    target = skills_dest / sname / "SKILL.md"
                    if not dry_run:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(sfile, target)
                    count += 1
            break

    return count


# ─────────────────────────────────────────────────────────────────────────────
# 4. CC Switch 供应商卡片 100% 脱敏快照
# ─────────────────────────────────────────────────────────────────────────────

def _deep_sanitize_dict(obj: Any) -> Any:
    """递归深层脱敏字典或列表中的敏感字段。"""
    secret_key_pat = re.compile(r"(key|token|secret|password|auth|credential|private|bearer|pass|hash)", re.IGNORECASE)
    secret_val_pat = re.compile(r"^(?:sk-|Bearer |ghp_|eyJ)[\w\-\.]{6,}", re.IGNORECASE)

    if isinstance(obj, dict):
        sanitized = {}
        for k, v in obj.items():
            k_str = str(k)
            if secret_key_pat.search(k_str):
                sanitized[k] = "[REDACTED]"
            elif isinstance(v, (dict, list)):
                sanitized[k] = _deep_sanitize_dict(v)
            elif isinstance(v, str) and secret_val_pat.match(v.strip()):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = v
        return sanitized
    elif isinstance(obj, list):
        return [_deep_sanitize_dict(item) for item in obj]
    elif isinstance(obj, str) and secret_val_pat.match(obj.strip()):
        return "[REDACTED]"
    return obj


def export_cc_switch_plate(
    db_path_override: Optional[Path],
    dest_dir: Path,
    dry_run: bool = False,
) -> int:
    """读取 cc-switch.db 并 100% 脱敏导出 JSON/MD 快照至 mirrors/<machine_tag>/cc_switch_sanitized/。"""
    if not dry_run:
        dest_dir.mkdir(parents=True, exist_ok=True)

    db_path: Optional[Path] = db_path_override
    if not db_path:
        env_db = os.environ.get("CC_SWITCH_DB_PATH", "").strip()
        if env_db:
            db_path = Path(env_db).expanduser()
        else:
            cand = Path.home() / ".cc-switch" / "cc-switch.db"
            if cand.is_file():
                db_path = cand

    if not db_path or not db_path.is_file():
        return 0

    cards_data: List[Dict[str, Any]] = []
    try:
        uri = db_path.resolve().as_uri() + "?mode=ro"
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=10)) as con:
            cur = con.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='providers'")
            if not cur.fetchone():
                return 0

            # 查询列名
            cur.execute("PRAGMA table_info(providers)")
            cols = [row[1] for row in cur.fetchall()]
            cur.execute("SELECT * FROM providers ORDER BY app_type, sort_index, id")
            for row in cur.fetchall():
                row_dict = dict(zip(cols, row))
                # 处理 settings_config
                cfg_raw = row_dict.get("settings_config")
                cfg_parsed = {}
                if isinstance(cfg_raw, str) and cfg_raw.strip():
                    try:
                        cfg_parsed = json.loads(cfg_raw)
                    except Exception:
                        cfg_parsed = {"raw": cfg_raw}

                cfg_sanitized = _deep_sanitize_dict(cfg_parsed)
                row_sanitized = _deep_sanitize_dict(row_dict)
                row_sanitized["settings_config"] = cfg_sanitized
                cards_data.append(row_sanitized)
    except Exception as exc:
        sys.stderr.write(f"【sync_mirror】读取 cc-switch.db 失败: {exc}\n")
        return 0

    if not cards_data:
        return 0

    # 导出 JSON
    json_path = dest_dir / "cc_switch_cards.json"
    md_path = dest_dir / "cc_switch_cards.md"

    if not dry_run:
        _safe_write_json(json_path, {
            "exported_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "total_cards": len(cards_data),
            "sanitized": True,
            "providers": cards_data,
        })

        # 导出 Markdown 表格与卡片清单
        md_lines = [
            "# CC Switch 供应商卡片架构快照（100% 已脱敏）",
            "",
            f"- **导出时间**: `{datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}`",
            f"- **卡片总数**: {len(cards_data)}",
            "- **脱敏状态**: 所有 API 密钥、凭据与 Token 已 100% 抹除为 `[REDACTED]`",
            "",
            "| ID | 客户端 | 名称 | 当前激活 | 基础 URL | 主要模型 |",
            "| :--- | :--- | :--- | :---: | :--- | :--- |",
        ]
        for c in cards_data:
            cid = c.get("id") or "-"
            app = c.get("app_type") or "-"
            name = c.get("name") or "-"
            is_cur = "✅ 是" if c.get("is_current") else "否"
            cfg = c.get("settings_config") or {}
            env_map = cfg.get("env") or {}
            base_url = env_map.get("ANTHROPIC_BASE_URL") or cfg.get("apiBaseUrl") or "-"
            model = env_map.get("ANTHROPIC_MODEL") or cfg.get("primaryModel") or "-"
            md_lines.append(f"| `{cid}` | `{app}` | {name} | {is_cur} | `{base_url}` | `{model}` |")

        md_lines.append("")
        _safe_write_text(md_path, "\n".join(md_lines) + "\n")

    return len(cards_data)


# ─────────────────────────────────────────────────────────────────────────────
# 5. 全量 / 存量提纯批处理入口 (Batch)
# ─────────────────────────────────────────────────────────────────────────────

def sync_mirror_batch(
    repo_root: Optional[Path] = None,
    target_dir: Optional[Path] = None,
    machine_tag: Optional[str] = None,
    full: bool = False,
    dry_run: bool = False,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """执行存量动静分离提纯全流程。若未配置 cloud_sync_dir，静默返回退出码 0。"""
    root = repo_root or Path.cwd()
    sync_dest, tag = resolve_sync_config(root, target_dir, machine_tag)

    if not sync_dest:
        return {
            "status": "skipped",
            "reason": "cloud_sync_dir not configured (set UGUARD_CLOUD_SYNC_DIR or configure fleet_profile.json)",
            "cloud_sync_dir": "",
            "machine_tag": tag,
            "dry_run": dry_run,
            "conversations_count": 0,
            "artifacts_count": 0,
            "project_files_count": 0,
            "cc_switch_cards_count": 0,
            "total_exported": 0,
        }

    mirror_root = sync_dest / "mirrors" / tag
    conv_dir = mirror_root / "conversations"
    art_dir = mirror_root / "artifacts"
    proj_dir = mirror_root / "project"
    cc_dir = mirror_root / "cc_switch_sanitized"

    # 收集四端可能存在的会话目录
    source_dirs: List[Path] = []
    if root:
        source_dirs.extend([
            root / ".gemini",
            root / ".claude",
            root / ".codex",
            root / ".dsh",
            root / "sessions",
            root / "transcripts",
        ])
    source_dirs.extend([
        Path.home() / ".gemini" / "antigravity" / "brain",
        Path.home() / ".gemini" / "antigravity-cli" / "brain",
        Path.home() / ".gemini" / "antigravity-ide" / "brain",
        Path.home() / ".gemini" / "antigravity" / "conversations",
        Path.home() / ".gemini" / "conversations",
        Path.home() / ".claude" / "projects",
        Path.home() / ".codex" / "sessions",
        Path.home() / ".codex" / "archived_sessions",
        Path.home() / ".dsh" / "sessions",
    ])

    # 1. 对话去噪（非 --full 模式按 mtime 增量跳过未变化历史会话，毫秒级完成）
    n_conv = export_conversations_plate(source_dirs, conv_dir, dry_run=dry_run, force_full=full)

    # 2. 工件汇聚
    n_art = export_artifacts_plate(root, art_dir, dry_run=dry_run, include_user_home=full)

    # 3. 课题锚点与技能
    n_proj = export_project_plate(root, proj_dir, dry_run=dry_run)

    # 4. CC Switch 卡片脱敏
    n_cc = export_cc_switch_plate(db_path, cc_dir, dry_run=dry_run)

    total = n_conv + n_art + n_proj + n_cc

    return {
        "status": "ok",
        "cloud_sync_dir": str(sync_dest),
        "machine_tag": tag,
        "dry_run": dry_run,
        "full": full,
        "conversations_count": n_conv,
        "artifacts_count": n_art,
        "project_files_count": n_proj,
        "cc_switch_cards_count": n_cc,
        "total_exported": total,
    }


# 别名保持统一
run_sync_mirror = sync_mirror_batch


# ─────────────────────────────────────────────────────────────────────────────
# 6. 增量导出接口 (Incremental - 由 uguard_hook SessionEnd/Stop 触发)
# ─────────────────────────────────────────────────────────────────────────────

def sync_mirror_incremental(
    session_id_or_event: Any = None,
    payload_or_work_dir: Any = None,
    cwd: Optional[Path] = None,
    *,
    event_name: str = "",
    payload: Optional[Dict[str, Any]] = None,
    work_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """钩子 SessionEnd/Stop 触发的超轻量静默增量导出。未配置 cloud_sync_dir 时 0 开销瞬时返回。"""
    try:
        # 兼容多形态参数
        eff_event = event_name
        eff_payload: Dict[str, Any] = payload or {}
        eff_cwd: Path = cwd or work_dir or Path.cwd()
        eff_sid = ""

        if isinstance(session_id_or_event, str):
            if session_id_or_event in ("Stop", "SessionEnd", "session_end", "stop"):
                eff_event = session_id_or_event
            else:
                eff_sid = session_id_or_event

        if isinstance(payload_or_work_dir, dict):
            eff_payload = payload_or_work_dir
        elif isinstance(payload_or_work_dir, (str, Path)):
            eff_cwd = Path(payload_or_work_dir)

        if not eff_sid and isinstance(eff_payload, dict):
            eff_sid = str(eff_payload.get("session_id") or eff_payload.get("sessionId") or "")

        # 检查是否配置了有效 cloud_sync_dir
        sync_dest, tag = resolve_sync_config(eff_cwd)
        if not sync_dest:
            return {"status": "skipped", "reason": "cloud_sync_dir not configured", "total_exported": 0}

        # 提取当前会话日志
        transcript_path_str = eff_payload.get("transcript_path") or eff_payload.get("transcriptPath")
        exported = 0
        mirror_root = sync_dest / "mirrors" / tag

        if transcript_path_str:
            t_path = Path(transcript_path_str)
            if t_path.is_file():
                client = str(eff_payload.get("_client") or "generic")
                turns = parse_and_denoise_transcript(t_path, client=client)
                if turns:
                    sid = eff_sid or _derive_session_id_from_path(t_path)
                    sid_safe = _sanitize_filename(sid)
                    md_text = format_turns_to_markdown(turns, sid, client)
                    out_file = mirror_root / "conversations" / f"{client}_{sid_safe}.md"
                    _safe_write_text(out_file, md_text)
                    exported += 1

        # 增量快照课题锚点
        n_proj = export_project_plate(eff_cwd, mirror_root / "project", dry_run=False)
        exported += n_proj

        return {
            "status": "ok",
            "cloud_sync_dir": str(sync_dest),
            "machine_tag": tag,
            "event": eff_event,
            "total_exported": exported,
        }
    except Exception as exc:
        # 绝不阻断钩子正常退出
        return {"status": "error", "error": str(exc), "total_exported": 0}

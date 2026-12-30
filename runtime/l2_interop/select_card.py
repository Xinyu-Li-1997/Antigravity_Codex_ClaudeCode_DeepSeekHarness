# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""离线跨端临时选型卡生成器：输出单个离线 HTML 文件与小于 200 字节的本机文件链接或路径回退。"""

from __future__ import annotations

import contextlib
import datetime
import html
import json
import os
import secrets
import stat
import sys
import tempfile
import time
import re
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if not __package__ and (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file():
    if str(_SCRIPTS.parent.parent) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
    from runtime.l2_interop import catalog
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    if _exc.__traceback__.tb_next is not None:
        raise
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    import catalog  # type: ignore[no-redef]
    import core  # type: ignore[no-redef]

_CLIENT_LABELS = {
    "agy": "Antigravity (agy)",
    "codex": "Codex CLI (codex)",
    "claude": "Claude Code (claude)",
    "dsh": "DeepSeek Harness (dsh)",
    "opencode": "OpenCode (opencode)",
}

_PRESETS = [
    ("review", "只读审查（保留技能）"),
    ("clean", "无先验独立审查（只读禁技能；代码或文档深度审查附加 --audit）"),
    ("work", "工作区可写（允许改文件）"),
    ("interactive", "交互窗口（人工接管）"),
]


def _pick_default_effort(efforts: list[str], configured: str = "") -> str:
    norm_effs = [str(e).strip().lower() for e in efforts if str(e).strip().lower() in catalog.ALL_EFFORTS]
    cfg = str(configured or "").strip().lower()
    if cfg in catalog.ALL_EFFORTS and (not norm_effs or cfg in norm_effs):
        return cfg
    if not norm_effs:
        return ""
    return next((e for e in catalog.AUTO_EFFORTS if e in norm_effs), norm_effs[0])


def _sanitize_fleet_for_html(fleet: dict[str, Any]) -> dict[str, Any]:
    """仅向离线选型卡脚本序列化五端模型与挡位清单，剥离 CC Switch 明细、凭据来源与本机路径元数据。"""
    safe_clients: dict[str, Any] = {}
    raw_clients = fleet.get("clients") if isinstance(fleet.get("clients"), dict) else {}
    for cid in catalog.CLIENTS:
        info = raw_clients.get(cid)
        if not isinstance(info, dict):
            continue
        has_ready_list = cid == "opencode" and isinstance(info.get("ready_providers"), list)
        ready_provs = {str(p).strip().lower() for p in (info.get("ready_providers") or []) if str(p).strip()}
        safe_models: list[dict[str, Any]] = []
        for m in (info.get("models") or []):
            if not isinstance(m, dict):
                continue
            raw_slug = str(m.get("slug") or "")
            effs = [str(e).strip().lower() for e in (m.get("efforts") or []) if str(e).strip()]
            prov_ready = True
            if cid == "opencode":
                prov = raw_slug.split("/", 1)[0].strip().lower() if "/" in raw_slug else ""
                if has_ready_list:
                    prov_ready = bool(prov and prov in ready_provs)
                elif str(m.get("filter_reason") or "").startswith("provider_auth_unready:"):
                    prov_ready = False
            safe_models.append({
                "slug": raw_slug,
                "display": str(m.get("display") or ""),
                "source": str(m.get("source") or ""),
                "efforts": effs,
                "default_effort": _pick_default_effort(effs, str(m.get("configured_effort") or "")),
                "active": bool(m.get("active")),
                "auto_selectable": bool(m.get("auto_selectable", True)),
                "provider_ready": prov_ready,
            })
        safe_clients[cid] = {
            "installed": bool(info.get("installed")),
            "cli_version": str(info.get("cli_version") or ""),
            "auth_ready": bool(info.get("auth_ready")),
            "models": safe_models,
        }
    return {
        "timestamp": str(fleet.get("timestamp") or ""),
        "clients": safe_clients,
    }


def _render_html(fleet: dict[str, Any]) -> str:
    sanitized = _sanitize_fleet_for_html(fleet)
    payload_json = (
        json.dumps(sanitized, ensure_ascii=False).replace("</", "<\\/")
        .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    )
    cards_html: list[str] = []
    for cid in catalog.CLIENTS:
        info = sanitized["clients"].get(cid, {})
        installed = bool(info.get("installed"))
        auth_ok = bool(info.get("auth_ready"))
        badge = "就绪" if (installed and auth_ok) else ("缺凭据" if installed else "未安装")
        badge_cls = "ok" if (installed and auth_ok) else ("warn" if installed else "err")
        ver = html.escape(str(info.get("cli_version") or "未知"))
        hint = "已就绪" if auth_ok else "待认证"
        models = info.get("models") or []
        ready_models = [m for m in models if m.get("provider_ready", True)]
        pref_model = (
            next((m["slug"] for m in ready_models if m.get("active") and m.get("auto_selectable", True)), "")
            or next((m["slug"] for m in ready_models if m.get("active")), "")
            or next((m["slug"] for m in ready_models if m.get("auto_selectable", True)), "")
            or (str(ready_models[0].get("slug") or "") if ready_models else "")
        )
        opts: list[str] = []
        has_selectable_opt = False
        if cid == "opencode" and any("/" in str(m.get("slug") or "") for m in models):
            grouped: dict[str, list[dict[str, Any]]] = {}
            for m in models:
                raw_slug = str(m.get("slug") or "")
                prov = raw_slug.split("/", 1)[0] if "/" in raw_slug else "default"
                grouped.setdefault(prov, []).append(m)
            ordered_groups = sorted(grouped.items(), key=lambda kv: (not any(x.get("provider_ready", True) for x in kv[1]),))
            if not ready_models:
                opts.append('<option value="" selected>（无已就绪供应商凭据）</option>')
            for prov, items in ordered_groups:
                grp_ready = any(x.get("provider_ready", True) for x in items)
                group_opts = []
                for m in items:
                    raw_s = str(m.get("slug") or "")
                    slug = html.escape(raw_s)
                    m_ready = bool(m.get("provider_ready", True))
                    if m_ready:
                        has_selectable_opt = True
                        tag = " [当前]" if m.get("active") else ""
                        sel = " selected" if (raw_s and raw_s == pref_model) else ""
                        group_opts.append(f'<option value="{slug}"{sel}>{slug}{tag}</option>')
                    else:
                        group_opts.append(f'<option value="{slug}" disabled>{slug} [缺凭据]</option>')
                g_lbl = html.escape(prov if grp_ready else f"{prov}（缺凭据）")
                g_dis = "" if grp_ready else " disabled"
                opts.append(f'<optgroup label="{g_lbl}"{g_dis}>{"".join(group_opts)}</optgroup>')
        else:
            for m in models:
                raw_s = str(m.get("slug") or "")
                slug = html.escape(raw_s)
                m_ready = bool(m.get("provider_ready", True))
                if m_ready:
                    has_selectable_opt = True
                    tag = " [当前]" if m.get("active") else ""
                    sel = " selected" if (raw_s and raw_s == pref_model) else ""
                    opts.append(f'<option value="{slug}"{sel}>{slug}{tag}</option>')
                else:
                    opts.append(f'<option value="{slug}" disabled>{slug} [缺凭据]</option>')
        effort_disabled = " disabled" if cid in ("dsh", "opencode") and not has_selectable_opt else ""
        if not opts:
            opts.append('<option value="">（沿用客户端默认）</option>')
        preset_opts = [
            f'<option value="{k}">{k} - {html.escape(v)}</option>'
            for k, v in _PRESETS
        ]
        cards_html.append(
            f"""
            <section class="card" data-client="{cid}">
              <div class="row">
                <h2>{html.escape(_CLIENT_LABELS[cid])}</h2>
                <span class="badge {badge_cls}">{badge}</span>
              </div>
              <p class="meta">CLI 版本：{ver} ｜ 认证：{hint}</p>
              <label>模型：<select class="sel-model" onchange="syncEfforts('{cid}', this.closest('.card'))">{''.join(opts)}</select></label>
              <label>推理挡位：
                <select class="sel-effort"{effort_disabled}>
                  <option value="">默认</option>
                  <option value="none">none</option>
                  <option value="off">off</option>
                  <option value="minimal">minimal</option>
                  <option value="low">low</option>
                  <option value="medium">medium</option>
                  <option value="high">high</option>
                  <option value="xhigh">xhigh</option>
                  <option value="max">max</option>
                  <option value="ultra">ultra</option>
                  <option value="persistent">persistent</option>
                </select>
              </label>
              <label>执行模式：
                <select class="sel-preset">
                  {''.join(preset_opts)}
                </select>
              </label>
              <button type="button" onclick="pick('{cid}', this.closest('.card'))">生成简短选择码</button>
            </section>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>跨端协作离线选型卡</title>
<style>
  body {{ font-family: system-ui, -apple-system, "Microsoft YaHei", sans-serif; margin: 20px; background: #f6f8fa; color: #1f2328; }}
  h1 {{ font-size: 18px; margin: 0 0 8px; }}
  .sub {{ color: #57606a; font-size: 13px; margin: 0 0 16px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 14px; }}
  .card {{ background: #fff; border: 1px solid #d0d7de; border-radius: 8px; padding: 14px; }}
  .row {{ display: flex; justify-content: space-between; align-items: center; }}
  h2 {{ font-size: 15px; margin: 0; }}
  .badge {{ font-size: 12px; padding: 2px 8px; border-radius: 12px; font-weight: 600; }}
  .ok {{ background: #dafbe1; color: #116329; }}
  .warn {{ background: #fff8c5; color: #9a6700; }}
  .err {{ background: #ffebe9; color: #cf222e; }}
  .meta {{ font-size: 12px; color: #57606a; margin: 6px 0 10px; }}
  label {{ display: block; font-size: 13px; margin: 6px 0; }}
  select {{ width: 100%; margin-top: 3px; padding: 5px; border: 1px solid #d0d7de; border-radius: 5px; }}
  button {{ margin-top: 10px; width: 100%; padding: 7px; border: 0; border-radius: 6px; background: #0969da; color: #fff; cursor: pointer; }}
  button:hover {{ background: #0550ae; }}
  #result {{ margin-top: 16px; background: #fff; border: 1px solid #0969da; border-radius: 8px; padding: 12px; display: none; }}
  code {{ display: block; padding: 8px; background: #f6f8fa; border-radius: 5px; margin: 8px 0; word-break: break-all; }}
</style>
</head>
<body>
  <h1>五客户端实时选型卡</h1>
  <p class="sub">探测时间：{html.escape(str(sanitized.get("timestamp") or ""))} ｜ 本页完全离线，选好后复制下方一行短指令回复主会话即可。</p>
  <div class="grid">{''.join(cards_html)}</div>
  <div id="result">
    <strong>已选组合（复制后直接发回对话）：</strong>
    <code id="token"></code>
    <p id="mode-note" class="meta" style="display:none;margin:6px 0 0;"></p>
    <button type="button" onclick="copyToken()">复制选择码</button>
  </div>
  <script>
    const FLEET = {payload_json};
    function syncEfforts(client, card) {{
      const modelSel = card.querySelector('.sel-model');
      const effortSel = card.querySelector('.sel-effort');
      const models = ((FLEET.clients || {{}})[client] || {{}}).models || [];
      const cur = models.find(m => m && m.slug === modelSel.value);
      const unready = Boolean(cur && cur.provider_ready === false);
      effortSel.disabled = unready || (!modelSel.value && (client === "dsh" || client === "opencode"));
      if (effortSel.disabled) effortSel.value = '';
      const allowed = cur && Array.isArray(cur.efforts) && cur.efforts.length > 0
        ? new Set(cur.efforts.map(x => String(x).toLowerCase()))
        : null;
      for (const opt of effortSel.options) {{
        if (!opt.value) continue;
        const ok = !effortSel.disabled && (!allowed || allowed.has(opt.value.toLowerCase()));
        opt.disabled = !ok;
        opt.hidden = !ok;
      }}
      if (effortSel.value && effortSel.selectedOptions[0] && effortSel.selectedOptions[0].disabled) {{
        effortSel.value = '';
      }}
      if (!effortSel.disabled && !effortSel.value && cur && cur.default_effort) {{
        const targetEff = String(cur.default_effort).toLowerCase();
        for (const opt of effortSel.options) {{
          if (opt.value.toLowerCase() === targetEff && !opt.disabled) {{
            effortSel.value = opt.value;
            break;
          }}
        }}
      }}
    }}
    function pick(client, card) {{
      const modelSel = card.querySelector('.sel-model');
      const selOpt = modelSel.selectedOptions && modelSel.selectedOptions[0];
      const model = (selOpt && selOpt.disabled) ? '' : modelSel.value;
      const effortSel = card.querySelector('.sel-effort');
      let effort = effortSel.disabled ? '' : effortSel.value;
      const models = ((FLEET.clients || {{}})[client] || {{}}).models || [];
      const cur = models.find(m => m && m.slug === model);
      if (!effort && !effortSel.disabled && cur && cur.default_effort) {{
        effort = String(cur.default_effort).toLowerCase();
      }}
      const preset = card.querySelector('.sel-preset').value;
      const noHeadedInject = preset === 'interactive' && (client === 'claude' || client === 'dsh');
      const parts = ['--target ' + client, '--preset ' + preset];
      if (!noHeadedInject) {{
        if (model) parts.push('--model ' + model);
        if (effort && (model || (client !== "dsh" && client !== "opencode"))) parts.push('--effort ' + effort);
      }}
      document.getElementById('token').textContent = parts.join(' ');
      const noteEl = document.getElementById('mode-note');
      if (preset === 'clean') {{
        noteEl.textContent = '提示：用于代码或文档无先验深度审查时，请附加 --audit（单分片原始 UTF-8 字节上限收紧至 120 KiB）。';
        noteEl.style.display = 'block';
      }} else if (noHeadedInject) {{
        noteEl.textContent = '提示：' + client + ' 前台交互模式不注入无头 --model 与 --effort 参数，沿用客户端界面当前配置。';
        noteEl.style.display = 'block';
      }} else {{
        noteEl.textContent = '';
        noteEl.style.display = 'none';
      }}
      document.getElementById('result').style.display = 'block';
    }}
    function copyToken() {{
      const txt = document.getElementById('token').textContent;
      if (navigator.clipboard) navigator.clipboard.writeText(txt);
    }}
    for (const card of document.querySelectorAll('.card')) {{
      syncEfforts(card.dataset.client, card);
    }}
  </script>
</body>
</html>
"""


_MAX_SHORT_LINE_BYTES = 197


def _try_format_short_line(uri: str, ready: list[str], fallback_path: Path) -> str | None:
    status_tag = ",".join(ready) if ready else "none"
    clean_fallback = str(core.strip_win_extended_drive(fallback_path.resolve()))
    for candidate in (
        f"{uri} [ready:{status_tag}]",
        f"{uri} [{status_tag}]",
        f"{uri} [r:{len(ready)}]",
        uri,
        clean_fallback,
    ):
        if len(candidate.encode("utf-8")) <= _MAX_SHORT_LINE_BYTES:
            return candidate
    return None


def _format_short_line(uri: str, ready: list[str], fallback_path: Path) -> str:
    line = _try_format_short_line(uri, ready, fallback_path)
    if line is None:
        clean_fallback = str(core.strip_win_extended_drive(fallback_path.resolve()))
        raise RuntimeError(f"选型卡输出路径超过 {_MAX_SHORT_LINE_BYTES} 字节，拒绝截断文件名: {clean_fallback}")
    return line


def _check_managed_temp_dir(target_dir: Path, *, strict: bool) -> bool:
    if not core.is_safe_local_path(target_dir):
        if strict:
            raise ValueError(f"临时选型卡目录路径不安全: {target_dir}")
        return False
    if os.name == "posix" and hasattr(os, "getuid") and target_dir.exists():
        st = target_dir.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or (st.st_mode & 0o077) != 0:
            if strict:
                raise ValueError(f"临时选型卡目录权限或归属不安全: {target_dir}")
            return False
    return True


def _pick_card_path(target_dir: Path, ts: str, token: str, ready: list[str]) -> Path | None:
    status_tag = ",".join(ready) if ready else "none"
    long_path = target_dir / f"peer-card-{ts}-{token}.html"
    long_uri = long_path.resolve().as_uri()
    if len(f"{long_uri} [ready:{status_tag}]".encode("utf-8")) <= _MAX_SHORT_LINE_BYTES:
        return long_path
    short_path = target_dir / f"c-{token}.html"
    short_uri = short_path.resolve().as_uri()
    if _try_format_short_line(short_uri, ready, short_path) is not None:
        return short_path
    return None


_MANAGED_CARD_RE = re.compile(r"(?:peer-card-[0-9]{8}_[0-9]{6}-[0-9a-f]{6}|c-[0-9a-f]{6})\.html")


def _prune_selection_cards(current: Path) -> None:
    """给刚生成的卡片留一个名额，只处理受管目录中的长、短两种卡片名，删除前复核身份与修改时间。"""
    with contextlib.suppress(TimeoutError, OSError, ValueError), core.advisory_file_lock(
        current.parent / ".prune.lock", timeout_sec=0.0, dir_mode=0o700
    ):
        now = time.time()
        cutoff = now - 86400
        cards: list[tuple[float, os.stat_result, Path]] = []
        for path in current.parent.iterdir():
            if path == current or not _MANAGED_CARD_RE.fullmatch(path.name):
                continue
            with contextlib.suppress(OSError):
                st = path.lstat()
                if stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and not core.is_reparse_or_link(path):
                    cards.append((st.st_mtime, st, path))
        for index, (mtime, anchor_st, path) in enumerate(
            sorted(cards, key=lambda item: (item[0], item[2].name), reverse=True)
        ):
            if (index >= 15 and mtime < now - 60) or mtime < cutoff:
                with contextlib.suppress(OSError):
                    cur_st = path.lstat()
                    if (
                        stat.S_ISREG(cur_st.st_mode)
                        and cur_st.st_nlink == 1
                        and not core.is_reparse_or_link(path)
                        and os.path.samestat(cur_st, anchor_st)
                        and cur_st.st_mtime_ns == anchor_st.st_mtime_ns
                    ):
                        path.unlink()


def generate_selection_card(
    *,
    profile_path: Path | None = None,
    out_dir: Path | None = None,
) -> tuple[Path, str, str]:
    """生成离线临时选型卡，返回 (文件路径, file URI, <200字节的极简标准输出行)。"""
    fleet = catalog.discover_fleet(profile_path=profile_path)
    temp_root = Path(tempfile.gettempdir())
    if os.name == "posix" and hasattr(os, "getuid"):
        uid = os.getuid()
        default_temp_dir = temp_root / f"cae-peer-cards-{uid}"
        short_temp_dir = temp_root / f"c-{uid}"
    else:
        default_temp_dir = temp_root / "cae-peer-cards"
        short_temp_dir = temp_root / "c"

    candidates: list[tuple[Path, bool, bool]] = []
    if out_dir is not None:
        candidates.append((core.strip_win_extended_drive(out_dir), False, True))
        candidates.append((default_temp_dir, True, False))
        candidates.append((short_temp_dir, True, False))
    else:
        candidates.append((default_temp_dir, True, True))
        candidates.append((short_temp_dir, True, False))

    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    token = secrets.token_hex(3)
    ready = [c for c in catalog.CLIENTS if fleet["clients"][c]["installed"] and fleet["clients"][c]["auth_ready"]]

    card_path: Path | None = None
    seen_dirs: set[Path] = set()
    for cand_dir, is_managed_temp, is_primary in candidates:
        norm_dir = cand_dir.expanduser().absolute()
        if norm_dir in seen_dirs:
            continue
        seen_dirs.add(norm_dir)
        if is_managed_temp:
            if not _check_managed_temp_dir(cand_dir, strict=is_primary):
                continue
        elif not core.is_safe_local_path(cand_dir):
            raise ValueError(f"选型卡输出目录路径不安全: {cand_dir}")
        picked = _pick_card_path(cand_dir, ts, token, ready)
        if picked is not None:
            card_path = picked
            break

    if card_path is None:
        raise RuntimeError(f"选型卡输出路径与回退临时目录均超过 {_MAX_SHORT_LINE_BYTES} 字节，无法生成完整短路径")

    core.atomic_write_text(card_path, _render_html(fleet), reject_hardlink=True, dir_mode=0o700)
    if is_managed_temp:
        with contextlib.suppress(Exception):
            _prune_selection_cards(card_path)
    uri = card_path.resolve().as_uri()
    short_line = _format_short_line(uri, ready, card_path)
    return card_path, uri, short_line

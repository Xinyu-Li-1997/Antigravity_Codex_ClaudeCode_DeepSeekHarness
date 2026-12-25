#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""跨端与本端子代理双约束分片预算及父节点聚合上限计算器（Python 3.14 标准库）。"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Sequence

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
if (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file() and str(_SCRIPTS.parent.parent) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]

DEFAULT_TOKEN_BUDGET_RATIO: float = 0.40
DEFAULT_MAX_RAW_UTF8_BYTES: int = 245_760  # 240 KiB
AUDIT_MAX_RAW_UTF8_BYTES: int = 122_880  # 120 KiB
DEFAULT_MAX_FANOUT: int = 6
DEFAULT_MAX_RECEIPT_BYTES: int = 4096
_GLOB_BRACKET_RE = re.compile(r"\[[^\]]+\]")


def estimate_tokens(text: str) -> tuple[int, int, int, int]:
    """按保守确定性上界估算输入 Token 数，返回 (est_tokens, raw_utf8_bytes, ascii_bytes, non_ascii_chars)。"""
    clean = core.sanitize_surrogates(text if isinstance(text, str) else str(text or ""))
    raw_utf8_bytes = len(clean.encode("utf-8"))
    ascii_bytes = sum(1 for ch in clean if ord(ch) < 128)
    non_ascii_chars = len(clean) - ascii_bytes
    est_tokens = math.ceil((ascii_bytes / 3.2 + non_ascii_chars * 1.15) * 1.35)
    return est_tokens, raw_utf8_bytes, ascii_bytes, non_ascii_chars


def has_directory_wildcard(path_spec: str | Path, *, cwd: Path | None = None) -> bool:
    """检查分片文件白名单项是否夹带通配符或直接指向目录。"""
    raw = str(path_spec or "").strip()
    if not raw:
        return True
    if "*" in raw or "?" in raw or _GLOB_BRACKET_RE.search(raw):
        return True
    if raw.endswith(("/", "\\")):
        return True
    base = core.strip_win_extended_drive(cwd or Path.cwd())
    cand = Path(raw)
    target = cand if cand.is_absolute() else (base / cand)
    if core.is_safe_path_string(target):
        fs_target = core.win_fs_path(core.strip_win_extended_drive(target))
        if fs_target.exists() and fs_target.is_dir():
            return True
    return False


def evaluate_slice_budget(
    payload_text: str = "",
    *,
    effective_net_window_tokens: int = 200_000,
    token_budget_ratio: float = DEFAULT_TOKEN_BUDGET_RATIO,
    audit_mode: bool = False,
    max_raw_utf8_bytes: int | None = None,
    fanout: int = 1,
    max_fanout: int = DEFAULT_MAX_FANOUT,
    receipt_bytes: int = 0,
    receipt_text: str | None = None,
    max_receipt_bytes: int = DEFAULT_MAX_RECEIPT_BYTES,
    slice_files: Sequence[str | Path] | None = None,
    cwd: Path | None = None,
) -> dict[str, Any]:
    """核验单个子代理分片的 Token 比例与原始 UTF-8 字节双约束，以及父节点扇出与单份回执体积上限。"""
    if type(effective_net_window_tokens) is not int or effective_net_window_tokens <= 0:
        raise ValueError(f"effective_net_window_tokens 必须为正整数: {effective_net_window_tokens!r}")
    if not isinstance(token_budget_ratio, (int, float)) or isinstance(token_budget_ratio, bool) or not (0.0 < float(token_budget_ratio) <= 1.0):
        raise ValueError(f"token_budget_ratio 必须在 (0, 1] 区间内: {token_budget_ratio!r}")

    eff_max_bytes = (
        (AUDIT_MAX_RAW_UTF8_BYTES if audit_mode else DEFAULT_MAX_RAW_UTF8_BYTES)
        if max_raw_utf8_bytes is None
        else int(max_raw_utf8_bytes)
    )
    max_tokens_allowed = int(float(token_budget_ratio) * effective_net_window_tokens)

    wildcard_rejected = False
    oversize_file_bytes = 0
    chunks: list[str] = [payload_text] if payload_text else []
    base_cwd = core.strip_win_extended_drive(cwd or Path.cwd())

    if slice_files:
        read_cap = max(eff_max_bytes * 2, 1024 * 1024)
        for item in slice_files:
            if has_directory_wildcard(item, cwd=base_cwd):
                wildcard_rejected = True
                break
            p = Path(item)
            resolved = core.strip_win_extended_drive((p if p.is_absolute() else (base_cwd / p)).resolve())
            if not core.is_safe_local_path(resolved):
                raise ValueError(f"分片文件路径不安全: {item}")
            fs_res = core.win_fs_path(resolved)
            if not fs_res.is_file():
                raise FileNotFoundError(f"分片文件不存在: {item}")
            fsize = int(fs_res.lstat().st_size)
            if fsize > read_cap:
                oversize_file_bytes += fsize
            else:
                raw_data = core.read_bounded_bytes(resolved, read_cap)
                chunks.append(raw_data.decode("utf-8", errors="replace"))

    combined = "\n".join(chunks)
    est_tokens, raw_utf8_bytes, ascii_bytes, non_ascii_chars = estimate_tokens(combined)
    if oversize_file_bytes > 0:
        raw_utf8_bytes += oversize_file_bytes
        est_tokens += math.ceil((oversize_file_bytes / 3.2) * 1.35)

    eff_receipt_bytes = int(receipt_bytes)
    if receipt_text is not None:
        txt_bytes = len(core.sanitize_surrogates(receipt_text).encode("utf-8"))
        eff_receipt_bytes = max(eff_receipt_bytes, txt_bytes)

    wildcard_ok = not wildcard_rejected
    bytes_ok = 0 <= raw_utf8_bytes <= eff_max_bytes
    token_ok = 0 <= est_tokens <= max_tokens_allowed
    fanout_ok = type(fanout) is int and 1 <= fanout <= max_fanout
    receipt_bytes_ok = type(eff_receipt_bytes) is int and 0 <= eff_receipt_bytes <= max_receipt_bytes

    violated_constraint: str | None = None
    if not wildcard_ok:
        violated_constraint = "directory_wildcard_forbidden"
    elif not bytes_ok:
        violated_constraint = "audit_raw_utf8_bytes_cap" if audit_mode else "raw_utf8_bytes_cap"
    elif not token_ok:
        violated_constraint = "token_window_ratio_cap"
    elif not fanout_ok:
        violated_constraint = "parent_fanout_cap"
    elif not receipt_bytes_ok:
        violated_constraint = "single_receipt_bytes_cap"

    return {
        "within_budget": violated_constraint is None,
        "est_tokens": est_tokens,
        "raw_utf8_bytes": raw_utf8_bytes,
        "ascii_bytes": ascii_bytes,
        "non_ascii_chars": non_ascii_chars,
        "max_tokens_allowed": max_tokens_allowed,
        "max_raw_utf8_bytes": eff_max_bytes,
        "token_ok": token_ok,
        "bytes_ok": bytes_ok,
        "fanout": fanout,
        "max_fanout": max_fanout,
        "fanout_ok": fanout_ok,
        "receipt_bytes": eff_receipt_bytes,
        "max_receipt_bytes": max_receipt_bytes,
        "receipt_bytes_ok": receipt_bytes_ok,
        "audit_mode": bool(audit_mode),
        "violated_constraint": violated_constraint,
    }


def _default_fixture_path() -> Path:
    return Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "l2" / "stream_and_r6_attacks.json"


def run_self_test(fixture_path: Path | None = None) -> dict[str, Any]:
    """加载固定测试向量校验双约束预算与父节点扇出及回执字节上限。"""
    fpath = fixture_path or _default_fixture_path()
    data = json.loads(core.read_bounded_bytes(fpath, 4 * 1024 * 1024).decode("utf-8-sig"))
    vectors = data.get("slice_budget_vectors")
    if not isinstance(vectors, list) or not vectors:
        raise ValueError(f"未在 {fpath} 中找到非空 slice_budget_vectors")

    results: list[dict[str, Any]] = []
    passed = 0
    for vec in vectors:
        vid = str(vec["id"])
        gen = vec["payload_generator"]
        payload = str(gen["repeat_unit"]) * int(gen["repeat_count"])

        r_gen = vec.get("receipt_generator")
        r_text = (str(r_gen["repeat_unit"]) * int(r_gen["repeat_count"])) if isinstance(r_gen, dict) else None

        res = evaluate_slice_budget(
            payload,
            effective_net_window_tokens=int(vec["model_context_window_tokens"]),
            token_budget_ratio=float(vec.get("token_budget_ratio", DEFAULT_TOKEN_BUDGET_RATIO)),
            audit_mode=bool(vec.get("audit_mode", False)),
            max_raw_utf8_bytes=int(vec["max_raw_utf8_bytes"]) if "max_raw_utf8_bytes" in vec else None,
            fanout=int(vec.get("fanout", 1)),
            max_fanout=int(vec.get("max_fanout", DEFAULT_MAX_FANOUT)),
            receipt_bytes=int(vec.get("receipt_bytes", 0)),
            receipt_text=r_text,
            max_receipt_bytes=int(vec.get("max_receipt_bytes", DEFAULT_MAX_RECEIPT_BYTES)),
        )
        exp = vec["expected"]
        ok = (
            res["within_budget"] is bool(exp["within_budget"])
            and res["violated_constraint"] == exp["violated_constraint"]
        )
        if ok:
            passed += 1
        results.append({
            "id": vid,
            "ok": ok,
            "within_budget": res["within_budget"],
            "est_tokens": res["est_tokens"],
            "raw_utf8_bytes": res["raw_utf8_bytes"],
            "violated_constraint": res["violated_constraint"],
            "expected": exp,
        })

    return {
        "ok": passed == len(vectors),
        "cases_passed": passed,
        "cases_total": len(vectors),
        "results": results,
    }


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="子任务分片窗口比例、字节数与主会话并发及回执体积上限核验器")
    p.add_argument("--self-test", action="store_true", help="运行内置测试向量自检")
    p.add_argument("--audit", action="store_true", help="启用独立审查模式（原始 UTF-8 字节上限收紧至 120 KiB）")
    p.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    p.add_argument("--window-tokens", type=int, default=200_000, help="目标模型有效净上下文窗口 Token 数")
    p.add_argument("--ratio", type=float, default=DEFAULT_TOKEN_BUDGET_RATIO, help="分片占净窗口比例上限（默认 0.40）")
    p.add_argument("--text", default="", help="直接传入待估算的提示词或分片文本")
    p.add_argument("--file", dest="files", action="append", default=[], help="待纳入预算的分片文件路径（可重复指定）")
    p.add_argument("--fanout", type=int, default=1, help="主会话单轮并发子任务数（上限 6）")
    p.add_argument("--receipt-bytes", type=int, default=0, help="单份子代理回执 UTF-8 字节数（上限 4096）")
    return p


def main(argv: list[str] | None = None) -> int:
    core.ensure_utf8_stdio()
    args = _build_parser().parse_args(argv)
    if args.self_test:
        report = run_self_test()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    try:
        res = evaluate_slice_budget(
            args.text,
            effective_net_window_tokens=args.window_tokens,
            token_budget_ratio=args.ratio,
            audit_mode=args.audit,
            fanout=args.fanout,
            receipt_bytes=args.receipt_bytes,
            slice_files=args.files or None,
        )
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["within_budget"] else 4


if __name__ == "__main__":
    raise SystemExit(main())

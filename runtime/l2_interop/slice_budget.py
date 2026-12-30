#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""跨端与本端子代理上下文窗口比例与 UTF-8 字节上限分片预检及父节点聚合上限计算器（Python 3.14 标准库）。"""

from __future__ import annotations

import argparse
import codecs
import json
import math
import os
import re
import stat
import sys
from fractions import Fraction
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
_DEFAULT_TOKEN_BUDGET_RATIO_FRAC: Fraction = Fraction(str(DEFAULT_TOKEN_BUDGET_RATIO))
DEFAULT_MAX_RAW_UTF8_BYTES: int = 245_760  # 240 KiB
AUDIT_MAX_RAW_UTF8_BYTES: int = 122_880  # 120 KiB
DEFAULT_MAX_FANOUT: int = 6
DEFAULT_MAX_RECEIPT_BYTES: int = 4096
_MAX_FULL_STATS_BYTES: int = 16 * 1024 * 1024  # 16 MiB
_GLOB_BRACKET_RE = re.compile(r"\[[^\]]+\]")
_LINE_RANGE_RE = re.compile(r"(.+)#L([1-9][0-9]*)-L([1-9][0-9]*)")
_BLOCK_BYTES = 64 * 1024


class _Counts:
    def __init__(self, text: str) -> None:
        clean = core.sanitize_surrogates(text if isinstance(text, str) else str(text or ""))
        self.raw = self.ascii = self.bmp = self.astral = 0
        self.add(clean, len(clean.encode("utf-8")))

    def add(self, text: str, size: int) -> None:
        self.raw += size
        if text.isascii():
            self.ascii += len(text)
            return
        for ch in text:
            if ch.isascii():
                self.ascii += 1
            elif ord(ch) <= 0xFFFF:
                self.bmp += 1
            else:
                self.astral += 1

    def weight(self) -> Fraction:
        return (Fraction(self.ascii, 16) * 5 + Fraction(self.bmp * 23, 20) + self.astral * 3) * Fraction(27, 20)

    def result(self) -> tuple[int, int, int, int]:
        return math.ceil(self.weight()), self.raw, self.ascii, self.bmp + self.astral


def estimate_tokens(text: str) -> tuple[int, int, int, int]:
    """按保守确定性上界估算输入 Token 数，返回 (est_tokens, raw_utf8_bytes, ascii_bytes, non_ascii_chars)。"""
    return _Counts(text).result()


def _parse_file(item: str | Path) -> tuple[str, int, int | None]:
    raw = str(item)
    if not raw.partition("#")[0].strip():
        raise ValueError("分片文件名不能为空")
    if "#" not in raw:
        return raw, 1, None
    match = _LINE_RANGE_RE.fullmatch(raw)
    if not match or "#" in match[1]:
        raise ValueError(f"分片行段格式非法: {item}")
    start, end = int(match[2]), int(match[3])
    if start > end:
        raise ValueError(f"分片行段起点超过终点: {item}")
    return match[1], start, end


def _count_file(path: Path, start: int, end: int | None, counts: _Counts,
                stats_byte_cap: int = _MAX_FULL_STATS_BYTES) -> bool:
    if not core.is_safe_local_path(path):
        raise ValueError(f"分片文件路径不安全: {path}")
    target = core.win_fs_path(path)
    anchor = target.lstat()
    if not stat.S_ISREG(anchor.st_mode) or anchor.st_nlink != 1:
        raise ValueError(f"目标须为无硬链接的普通文件: {path}")
    if end is not None and end > anchor.st_size:
        raise ValueError(f"分片行段超出文件: {path}")

    def check_identity(current: os.stat_result) -> None:
        if (not os.path.samestat(current, anchor) or current.st_nlink != 1
                or not stat.S_ISREG(current.st_mode) or current.st_size != anchor.st_size
                or current.st_mtime_ns != anchor.st_mtime_ns):
            raise ValueError(f"分片文件读取期间发生变化: {path}")

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    decoder = codecs.getincrementaldecoder("utf-8")()
    pre_exceeded = counts.raw > stats_byte_cap
    stop_decode = pre_exceeded
    skipped_decode = False
    with os.fdopen(os.open(target, flags), "rb") as fp:
        check_identity(os.fstat(fp.fileno()))
        # 限长 readline 可能只返回行的一部分，只有读到 LF 才推进实际行号。
        read = fp.read if end is None else fp.readline
        line, last_seen = 1, 0
        while block := read(_BLOCK_BYTES):
            last_seen = line
            if line >= start:
                if not stop_decode:
                    counts.add(decoder.decode(block), len(block))
                    if counts.raw > stats_byte_cap:
                        stop_decode = True
                else:
                    counts.raw += len(block)
                    skipped_decode = True
            # 整文件扫描越过 16 MiB 读取块阈值后停止读取后续块并补齐真实字节数；指定行段扫描越过 16 MiB 后停止词元解码并继续扫描换行符直至目标行尾。
            if stop_decode and end is None:
                pos = fp.tell()
                if pos > anchor.st_size:
                    raise ValueError(f"分片文件读取长度发生变化: {path}")
                if pos < anchor.st_size:
                    counts.raw += anchor.st_size - pos
                    skipped_decode = True
                break
            if end is not None and block.endswith(b"\n"):
                if line == end:
                    break
                line += 1
        else:
            if fp.tell() != anchor.st_size:
                raise ValueError(f"分片文件读取长度发生变化: {path}")
            if end is not None and last_seen < end:
                raise ValueError(f"分片行段超出文件: {path}")
        if not pre_exceeded and not skipped_decode:
            counts.add(decoder.decode(b"", final=True), 0)
        check_identity(os.fstat(fp.fileno()))
    check_identity(target.lstat())
    return pre_exceeded or skipped_decode


def _has_wildcard(raw: str) -> bool:
    return (not raw or "*" in raw or "?" in raw or _GLOB_BRACKET_RE.search(raw) is not None
            or raw.endswith(("/", "\\")))


def _is_directory(target: Path) -> bool:
    if not core.is_safe_path_string(target):
        return False
    fs_target = core.win_fs_path(core.strip_win_extended_drive(target))
    return fs_target.exists() and fs_target.is_dir()


def has_directory_wildcard(path_spec: str | Path, *, cwd: Path | None = None) -> bool:
    """检查分片文件白名单项是否夹带通配符或直接指向目录。"""
    raw = str(path_spec or "").partition("#")[0].strip()
    return _has_wildcard(raw) or _is_directory(core.strip_win_extended_drive(cwd or Path.cwd()) / raw)


def preflight_slice_files(
    slice_files: Sequence[str | Path] | None, *, cwd: Path | None = None,
) -> list[tuple[Path, int, int | None]] | None:
    """读取前全量校验全部参数的路径语法、词法行段顺序与目录或通配符；遇目录或通配符仍核验其余项语法，最后返回 None。"""
    base_cwd = core.strip_win_extended_drive(cwd or Path.cwd())
    wildcard_rejected = False
    files = []
    for item in slice_files or ():
        raw_str = str(item or "")
        if not raw_str.strip() or "\x00" in raw_str:
            raise ValueError("分片文件名不能为空，且不得含 NUL 字符")
        name, start, end = _parse_file(item)
        name = name.strip()
        if _has_wildcard(name):
            wildcard_rejected = True
            continue
        path = core.strip_win_extended_drive(base_cwd / name)
        if _is_directory(path):
            wildcard_rejected = True
            continue
        files.append((path, start, end))
    return None if wildcard_rejected else files


def _json_float_to_fraction(raw_num: str) -> Fraction:
    s = raw_num.strip()
    if len(s) > 256 or "_" in s or ((m := re.search(r"[eE][+-]?(\d+)", s)) and int(m[1]) > 400):
        raise ValueError(f"JSON 浮点字面量超出有理数转换安全范围: {raw_num!r}")
    return Fraction(s)


def _parse_token_budget_ratio(raw: int | float | Fraction | str) -> Fraction:
    max_ratio = _DEFAULT_TOKEN_BUDGET_RATIO_FRAC
    if isinstance(raw, Fraction):
        ratio = raw
    elif type(raw) is int:
        ratio = Fraction(raw)
    elif type(raw) is float:
        if not math.isfinite(raw):
            raise ValueError(f"token_budget_ratio 必须为有限数值: {raw!r}")
        ratio = Fraction(str(raw))
    elif isinstance(raw, str):
        s = raw.strip()
        if not s or len(s) > 256 or "_" in s or ((m := re.search(r"[eE][+-]?(\d+)", s)) and int(m[1]) > 400):
            raise ValueError(f"token_budget_ratio 格式非法: {raw!r}")
        try:
            ratio = Fraction(s)
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError(f"token_budget_ratio 格式非法: {raw!r}") from exc
    else:
        raise ValueError(f"token_budget_ratio 类型非法: {raw!r}")
    if not 0 < ratio <= max_ratio:
        raise ValueError(f"token_budget_ratio 必须在 (0, {DEFAULT_TOKEN_BUDGET_RATIO}] 区间内: {raw!r}")
    return ratio


def evaluate_slice_budget(
    payload_text: str = "",
    *,
    effective_net_window_tokens: int = 200_000,
    token_budget_ratio: float | Fraction | str = DEFAULT_TOKEN_BUDGET_RATIO,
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
    """核验单个子代理分片的窗口比例与原始 UTF-8 字节上限，以及主会话并发子任务数与单份回执体积上限。

    读取前全量校验全部参数的词法行段顺序与通配符。当初始文本超过 16 MiB 统计上限、单文件扫描因超过
    16 MiB 读取块阈值提前停止词元解码，或当前累计字节或估算 Token 已超出业务预算而存在尚未读取的后续
    --file 被跳过时，返回结果附加 stats_truncated=True；若全部传入文件均已完成完整统计且仅总和超限，
    则不设 stats_truncated，命令行返回退出码 4。
    """
    if type(effective_net_window_tokens) is not int or effective_net_window_tokens <= 0:
        raise ValueError(f"effective_net_window_tokens 必须为正整数: {effective_net_window_tokens!r}")
    budget_ratio = _parse_token_budget_ratio(token_budget_ratio)
    cap = AUDIT_MAX_RAW_UTF8_BYTES if audit_mode else DEFAULT_MAX_RAW_UTF8_BYTES
    eff_max_bytes = cap if max_raw_utf8_bytes is None else max_raw_utf8_bytes
    if type(eff_max_bytes) is not int or not 0 < eff_max_bytes <= cap:
        raise ValueError(f"max_raw_utf8_bytes 必须为 1 到 {cap} 的整数")
    if type(max_fanout) is not int or not 0 < max_fanout <= DEFAULT_MAX_FANOUT:
        raise ValueError(f"max_fanout 必须为 1 到 {DEFAULT_MAX_FANOUT} 的整数")
    if type(max_receipt_bytes) is not int or not 0 <= max_receipt_bytes <= DEFAULT_MAX_RECEIPT_BYTES:
        raise ValueError(f"max_receipt_bytes 必须为 0 到 {DEFAULT_MAX_RECEIPT_BYTES} 的整数")
    max_tokens_allowed = int(budget_ratio * effective_net_window_tokens)

    files = preflight_slice_files(slice_files, cwd=cwd)
    counts = _Counts(payload_text)
    stats_truncated = counts.raw > _MAX_FULL_STATS_BYTES
    if files is not None:
        for path, start, end in files:
            # 单文件扫描因超过 16 MiB 读取块阈值提前停止，或当前累计字节或估算 Token 已超出业务预算而存在尚未读取的后续 --file 被跳过时，附加 stats_truncated=True；若全部文件均已完整统计且仅总和超限，则不设该标志并在命令行返回退出码 4。
            if stats_truncated or counts.raw > eff_max_bytes or counts.weight() > max_tokens_allowed:
                stats_truncated = True
                break
            if _count_file(path.absolute(), start, end, counts, _MAX_FULL_STATS_BYTES):
                stats_truncated = True
    est_tokens, raw_utf8_bytes, ascii_bytes, non_ascii_chars = counts.result()

    eff_receipt_bytes = int(receipt_bytes)
    if receipt_text is not None:
        txt_bytes = len(core.sanitize_surrogates(receipt_text).encode("utf-8"))
        eff_receipt_bytes = max(eff_receipt_bytes, txt_bytes)

    wildcard_ok = files is not None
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

    report: dict[str, Any] = {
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
    if stats_truncated:
        report["stats_truncated"] = True
    return report


def _default_fixture_path() -> Path:
    here = Path(__file__).resolve()
    if len(here.parents) > 2:
        repo_cand = here.parents[2] / "tests" / "fixtures" / "l2" / "stream_and_r6_attacks.json"
        if core.win_fs_path(repo_cand).is_file():
            return repo_cand
    if len(here.parents) > 1:
        pkg_cand = here.parents[1] / "fixtures" / "stream_and_r6_attacks.json"
        if core.win_fs_path(pkg_cand).is_file():
            return pkg_cand
    base = here.parents[2] if len(here.parents) > 2 else here.parent
    return base / "tests" / "fixtures" / "l2" / "stream_and_r6_attacks.json"


def run_self_test(fixture_path: Path | None = None) -> dict[str, Any]:
    """加载固定测试向量校验窗口比例与字节上限预算及父节点扇出与回执体积上限。"""
    fpath = fixture_path or _default_fixture_path()
    data = json.loads(
        core.read_bounded_bytes(fpath, 4 * 1024 * 1024).decode("utf-8-sig"),
        parse_float=_json_float_to_fraction,
    )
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
        raw_ratio = vec.get("token_budget_ratio", _DEFAULT_TOKEN_BUDGET_RATIO_FRAC)

        res = evaluate_slice_budget(
            payload,
            effective_net_window_tokens=int(vec["model_context_window_tokens"]),
            token_budget_ratio=raw_ratio,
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
    p.add_argument("--ratio", type=str, default=str(DEFAULT_TOKEN_BUDGET_RATIO), help="分片占净窗口比例上限（默认 0.40）")
    p.add_argument("--text", default="", help="直接传入待估算的提示词或分片文本")
    p.add_argument("--file", dest="files", action="append", default=[], help="文件路径或 path#L起始行-L结束行（含首尾，可重复指定）")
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

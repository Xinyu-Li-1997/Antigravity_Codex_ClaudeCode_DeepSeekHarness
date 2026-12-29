#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""R6 回源行号区间核验与零先验净室提示词卫生检查器（Python 3.14 标准库）。"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import urllib.parse
from pathlib import Path, PureWindowsPath
from typing import Any

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if not __package__ and (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file():
    if str(_SCRIPTS.parent.parent) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    if _exc.__traceback__.tb_next is not None:
        raise
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    import core  # type: ignore[no-redef]

# 先跳过完整外链，避免裸路径分支把括号或查询参数后的尾段识别为本地文件。
_EXTERNAL_CITATION_RE = re.compile(
    r"""(?:\[[^\]\n]*\]\()?(?:https?://|mailto:)(?:[^\s#()<>"\x60、，。；：！？]|\([^()\s#]*\))*#L\d+(?:-L?\d+)?""",
    re.I,
)
_CITATION_TOKEN_RE = re.compile(
    r"""\[[^\]]*\]\((?P<md_path>[^)\s#]+)#L(?P<md_s>\d+)(?:-L?(?P<md_e>\d+))?\)"""
    r"""|(?<![^\s(\[{"'‘“,;:、，。；：！？<>|`])(?:详见(?=[A-Za-z0-9_.]))?(?P<uni_path>(?:file:///[^\s#)\]"'<>`,;]+|[^\s#)\]"'<>`,;:、，。；：！？]+?\.[A-Za-z0-9_]+))#L(?P<uni_s>\d+)(?:-L?(?P<uni_e>\d+))?(?P<incomplete>-[Ll]?)?"""
)

_HOST_USER_PATH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("windows_user_path", re.compile(r"[A-Za-z]:(?:\\+|/+)Users(?:\\+|/+)[^\s\"'`<>|]+", re.I)),
    ("posix_user_path", re.compile(r"(?<![A-Za-z0-9_])(?:/mnt/[A-Za-z]/Users|/(?:Users|home))/[^\s\"'`<>|]+", re.I)),
    ("wsl_unc_user_path", re.compile(r"(?:\\\\|//)wsl(?:\.localhost|\$)[\\/]+[^\\/\s]+[\\/]+home[\\/]+[^\s\"'`<>|]+", re.I)),
)

_PRIOR_BIAS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "prior_round_conclusion",
        re.compile(r"根据(?:上[一]?轮|前[一]?轮|前序|既有|已有|先前|上次|主会话|作者)(?:的)?(?:审查|复核|分析|验证|测试|推导)?结论"),
    ),
    (
        "prior_verified_assertion",
        re.compile(
            r"(?:已知|假定|默认)(?:该|此|本|上述)?(?:算子|模块|实现|代码|函数|格式|方案|算法|定理)?[^。；\n]{0,24}?"
            r"(?:一定|必定|必然|肯定|已经)?(?:收敛|无缺陷|无误|正确|守恒|保正|稳定|没有问题|无问题)"
        ),
    ),
    (
        "previous_pass_endorsement",
        re.compile(r"(?:上[一]?轮|前[一]?轮|前序|先前)(?:审查|盲审|测试|验证)?已(?:确认|证明|验证|通过|核实)"),
    ),
    (
        "counterexample_suppression",
        re.compile(r"(?:无需|不必|不用|无须|切勿|不要)(?:再|重新)?(?:构造反例|寻找反例|排查缺陷|核对逻辑|复核推导)"),
    ),
    (
        "superficial_scope_restriction",
        re.compile(r"仅(?:需|限于)?核对(?:变量命名|排版|注释格式|代码风格)(?:即可|就行)"),
    ),
)


def extract_line_citations(text: str) -> list[dict[str, Any]]:
    """仅提取本地 Markdown 链接和裸路径的行号引用。"""
    if not isinstance(text, str) or not text:
        return []
    citations: list[dict[str, Any]] = []
    for match in _CITATION_TOKEN_RE.finditer(_EXTERNAL_CITATION_RE.sub(" ", text)):
        if match.group("md_path") is not None:
            raw_path = match.group("md_path")
            s_str = match.group("md_s")
            raw_e = match.group("md_e")
        else:
            raw_path = match.group("uni_path")
            s_str = match.group("uni_s")
            raw_e = match.group("uni_e")
        e_str = raw_e or s_str
        start_line = int(s_str, 10)
        end_line = int(e_str, 10)
        suffix = f"#L{s_str}-L{raw_e}" if raw_e else f"#L{s_str}"
        incomplete = match.group("incomplete")
        if incomplete:
            suffix += incomplete
        citations.append({
            "path": raw_path.strip(),
            "start_line": start_line,
            "end_line": None if incomplete else end_line,
            "raw": f"{raw_path.strip()}{suffix}",
        })
    return citations


def verify_cleanroom_prompt(prompt_text: str) -> dict[str, Any]:
    """扫描净室盲审提示词是否夹带先验定性诱导句式或本机用户名绝对路径。"""
    text = str(prompt_text or "")
    violations: list[dict[str, str]] = []
    for kind, pat in _PRIOR_BIAS_PATTERNS:
        m = pat.search(text)
        if m:
            snippet = m.group(0)
            for _, host_path in _HOST_USER_PATH_PATTERNS:
                snippet = host_path.sub("<HOST_USER_PATH>", snippet)
            violations.append({"kind": kind, "snippet": snippet[:80]})
    for kind, pat in _HOST_USER_PATH_PATTERNS:
        m = pat.search(text)
        if m:
            violations.append({"kind": kind, "snippet": "<HOST_USER_PATH>"})
    if violations:
        return {
            "ok": False,
            "reason": "cleanroom_prompt_polluted",
            "violations": violations,
        }
    return {"ok": True, "reason": None, "violations": []}


def _resolve_citation_file(repo_root: Path, raw_target: str) -> Path | None:
    """将引用目标路径安全映射至 repo_root 下的真实本地普通文件；越界或不存在时返回 None。"""
    cleaned = (raw_target or "").strip()
    if not cleaned or "\x00" in cleaned:
        return None
    root_clean = core.strip_win_extended_drive(repo_root).expanduser().resolve()
    if cleaned.lower().startswith("file://"):
        parsed = urllib.parse.urlsplit(cleaned)
        if parsed.netloc.lower() not in ("", "localhost"):
            return None
        url_path = urllib.parse.unquote(parsed.path or "")
        if re.match(r"^/[A-Za-z]:/", url_path):
            url_path = url_path[1:]
        cand = Path(url_path)
    else:
        unquoted = urllib.parse.unquote(cleaned).replace("\\", "/")
        while unquoted.startswith("./"):
            unquoted = unquoted[2:]
        if not unquoted or unquoted.startswith("/") or re.match(r"^[A-Za-z]:", unquoted):
            return None
        if ".." in unquoted.split("/"):
            return None
        cand = root_clean / unquoted

    if not core.is_safe_path_string(cand) or not core.is_safe_local_path(cand):
        return None
    try:
        resolved = core.strip_win_extended_drive(cand.resolve())
    except (OSError, RuntimeError, ValueError):
        return None
    if not resolved.is_relative_to(root_clean):
        return None
    if not core.is_safe_local_path(resolved) or not core.win_fs_path(resolved).is_file():
        return None
    return resolved


def _load_receipt_content(receipt_file: Path) -> str:
    target = core.strip_win_extended_drive(receipt_file.expanduser().resolve())
    raw_text = core.read_bounded_bytes(target, 8 * 1024 * 1024).decode("utf-8-sig", errors="replace")
    if target.suffix.lower() == ".json":
        try:
            obj = json.loads(raw_text)
            if isinstance(obj, dict):
                full_parts = [
                    str(obj.get(k) or "")
                    for k in ("final_text", "receipt_text", "answer")
                    if isinstance(obj.get(k), str) and obj.get(k).strip()
                ]
                ans_file = obj.get("answer_file")
                if not full_parts and isinstance(ans_file, str) and ans_file.strip():
                    ap_cand = Path(ans_file).expanduser()
                    if core.is_safe_path_string(ap_cand) and core.is_safe_local_path(ap_cand):
                        ap = core.strip_win_extended_drive(ap_cand.resolve())
                        if core.is_safe_local_path(ap) and core.win_fs_path(ap).is_file():
                            full_parts.append(core.read_bounded_bytes(ap, 8 * 1024 * 1024).decode("utf-8-sig", errors="replace"))
                if full_parts:
                    return "\n".join(full_parts)
                summary_str = obj.get("summary")
                if isinstance(summary_str, str) and summary_str.strip():
                    return summary_str
        except ValueError:
            pass
    return raw_text


def verify_r6(
    repo_root: Path | str,
    *,
    receipt_text: str = "",
    receipt_file: Path | str | None = None,
    cleanroom_prompt: str | None = None,
    require_citations: bool = False,
) -> dict[str, Any]:
    """执行 R6 回源行号存在性与边界核验，以及可选的净室提示词零先验卫生核验。"""
    root_path = core.strip_win_extended_drive(Path(repo_root).expanduser().resolve())
    if not core.is_safe_local_path(root_path) or not core.win_fs_path(root_path).is_dir():
        return {"ok": False, "reason": "invalid_repo_root", "citations": []}

    if cleanroom_prompt is not None:
        prompt_res = verify_cleanroom_prompt(cleanroom_prompt)
        if not prompt_res["ok"]:
            return {
                "ok": False,
                "reason": "cleanroom_prompt_polluted",
                "prompt_violations": prompt_res["violations"],
                "citations": [],
            }

    texts: list[str] = []
    if receipt_file is not None:
        texts.append(_load_receipt_content(Path(receipt_file)))
    if receipt_text:
        texts.append(receipt_text)
    combined = "\n".join(texts)

    citations = extract_line_citations(combined)
    if require_citations and not citations:
        return {"ok": False, "reason": "missing_line_citations", "citations": []}

    line_count_cache: dict[Path, int] = {}
    checked: list[dict[str, Any]] = []

    for cite in citations:
        if cite["end_line"] is None:
            return {"ok": False, "reason": "invalid_line_range", "failed_citation": cite, "citations": checked}
        start_ln = int(cite["start_line"])
        end_ln = int(cite["end_line"])
        if end_ln < start_ln:
            return {
                "ok": False,
                "reason": "inverted_line_range",
                "failed_citation": cite,
                "citations": checked,
            }
        resolved = _resolve_citation_file(root_path, str(cite["path"]))
        if resolved is None:
            return {
                "ok": False,
                "reason": "citation_file_not_found",
                "failed_citation": cite,
                "citations": checked,
            }
        total_lines = line_count_cache.get(resolved)
        if total_lines is None:
            content = core.read_bounded_bytes(resolved, 16 * 1024 * 1024).decode("utf-8-sig", errors="replace")
            total_lines = len(content.splitlines())
            line_count_cache[resolved] = total_lines
        if start_ln < 1 or end_ln > total_lines:
            return {
                "ok": False,
                "reason": "line_range_out_of_bounds",
                "failed_citation": {**cite, "file_line_count": total_lines},
                "citations": checked,
            }
        checked.append({**cite, "file_line_count": total_lines, "verified": True})

    return {
        "ok": True,
        "reason": None,
        "checked_count": len(checked),
        "citations": checked,
    }


def _default_fixture_path() -> Path:
    return Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "l2" / "stream_and_r6_attacks.json"


def run_self_test(fixture_path: Path | None = None) -> dict[str, Any]:
    """在临时目录中物化测试向量文件，逐条核验 R6 行号边界与净室提示词污染拦截。"""
    fpath = fixture_path or _default_fixture_path()
    data = json.loads(core.read_bounded_bytes(fpath, 4 * 1024 * 1024).decode("utf-8-sig"))
    vectors = data.get("r6_verify_vectors")
    if not isinstance(vectors, list) or not vectors:
        raise ValueError(f"未在 {fpath} 中找到非空 r6_verify_vectors")

    results: list[dict[str, Any]] = []
    passed = 0
    for vec in vectors:
        vid = str(vec["id"])
        with tempfile.TemporaryDirectory(prefix="r6-selftest-") as tmp:
            troot = Path(tmp).resolve()
            for rel_path, fspec in (vec.get("mock_files") or {}).items():
                lines = list(fspec.get("lines") or [])
                if "line_count" in fspec and len(lines) != int(fspec["line_count"]):
                    raise AssertionError(f"{vid}: mock_files[{rel_path}] 行数不匹配")
                rel = PureWindowsPath(rel_path)
                if not rel.parts or rel.anchor or ".." in rel.parts or ":" in rel_path:
                    raise ValueError(f"{vid}: mock_files 路径越界")
                dest = troot / rel_path
                if not dest.resolve().is_relative_to(troot) or not core.is_safe_local_path(dest):
                    raise ValueError(f"{vid}: mock_files 路径不安全")
                dest.parent.mkdir(parents=True, exist_ok=True)
                core.atomic_write_text(dest, "".join(line + "\n" for line in lines))

            res = verify_r6(
                troot,
                receipt_text=str(vec.get("receipt_text") or ""),
                cleanroom_prompt=vec.get("cleanroom_prompt"),
                require_citations=True,
            )
            exp = vec["expected"]
            sub_ok = (res["ok"] is exp["ok"]) and (res["reason"] == exp["reason"])

            for p_prompt in vec.get("polluted_prompts") or []:
                p_chk = verify_cleanroom_prompt(str(p_prompt))
                if p_chk["ok"] or p_chk["reason"] != "cleanroom_prompt_polluted":
                    sub_ok = False

        if sub_ok:
            passed += 1
        results.append({
            "id": vid,
            "ok": sub_ok,
            "actual_ok": res["ok"],
            "actual_reason": res["reason"],
            "expected": exp,
        })

    return {
        "ok": passed == len(vectors),
        "cases_passed": passed,
        "cases_total": len(vectors),
        "results": results,
    }


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="回执源码精确行号核验与无先验审查提示词检查器")
    p.add_argument("--self-test", action="store_true", help="运行内置攻击测试向量自检")
    p.add_argument("--repo-root", default=".", help="待核验源码所在的工作树根目录")
    p.add_argument("--receipt-file", default="", help="待核验的子代理回执 JSON 或 Markdown 文件路径")
    p.add_argument("--receipt-text", default="", help="直接传入待核验的回执或汇报文本")
    p.add_argument("--cleanroom-prompt", default=None, help="可选传入派发给无先验独立审查角色的提示词文本，检查是否夹带诱导结论或本机路径")
    p.add_argument("--require-citations", action="store_true", help="要求回执中至少包含一处有效行号引用")
    return p


def main(argv: list[str] | None = None) -> int:
    core.ensure_utf8_stdio()
    args = _build_parser().parse_args(argv)
    if args.self_test:
        report = run_self_test()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    try:
        res = verify_r6(
            args.repo_root,
            receipt_text=args.receipt_text,
            receipt_file=Path(args.receipt_file) if args.receipt_file else None,
            cleanroom_prompt=args.cleanroom_prompt,
            require_citations=args.require_citations,
        )
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "reason": "io_or_parse_error", "error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

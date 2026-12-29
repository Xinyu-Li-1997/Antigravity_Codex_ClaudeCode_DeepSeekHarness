# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""独立变异杀伤、跳过白名单、测试目录行数上限与宿主机五端只读快照校验。"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import re
import subprocess
import sys
import time
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from tests.check_test_equivalence import _environment, _temp_tree, _unittest_result

MUTATION_SPECS_REL = Path("tests/fixtures/mutation/mutation_specs.json")
MAX_BUSINESS_TEST_PY_LINES = 7500
MAX_TEST_TOOL_PY_LINES = 2400
TEST_TOOLS = ("run_mutation_gate.py", "check_test_equivalence.py")
MIN_EXPECTED_MUTANTS = 14
_SUBPROCESS_TIMEOUT_SEC = 240
_COPY_IGNORE_NAMES = frozenset({
    ".git", "__pycache__", ".agents", "state", "tmp_handoff", ".integration-evidence", "codex临时计划", ".pytest_cache",
})

HOST_TELEMETRY_EXCLUDE_DIRS: dict[str, frozenset[str]] = {
    "antigravity": frozenset({"extensions", "node_modules", "projects", "sidecars", "cache", "logs", "tmp"}),
    "codex": frozenset({
        "log", "logs", "sessions", "archived_sessions", "sqlite", "tmp", ".tmp", "memories", "cache", ".sandbox",
        ".sandbox-bin", ".sandbox-secrets", "app-server-control", "app-server-daemon", "ambient-suggestions",
        "attachments", "browser", "computer-use", "db-backups", "dictation-history", "node_repl", "packages", "pets",
        "plans", "project-metadata-locks", "rollout-migrations", "skydive", "thread-writer-locks",
        "tui-thread-reference-capabilities", "turn-diff-snapshots", "vendor_imports", "visualizations",
    }),
    "claude": frozenset({
        "projects", "todos", "statsig", "telemetry", "debug", "shell-snapshots",
        "session-env", "file-history", "ide", "sessions", "cache",
    }),
    "dsh": frozenset({"dsh-runtimes", "sessions", "headless-sessions", "cache", "storages", "attachments", "logs", "tmp"}),
    "opencode": frozenset({"cache", "log", "logs", "sessions", "storage", "tmp"}),
    "cae_harness": frozenset({".json-staging", "history", "backups", "updates", "receipts"}),
}
_ROOT_VOLATILE_FILES: dict[str, frozenset[str]] = {
    "antigravity": frozenset({"remote_plugin_sync_state.json", ".remote_plugin_sync_state.lock"}),
    "codex": frozenset({
        "models_cache.json", "history.jsonl", "session_index.jsonl", "transcription-history.jsonl", "slash_command_usage.json", "cap_sid",
    }),
    "claude": frozenset({".last-cleanup"}),
}
_SKIP_ATTRS = frozenset({"skipTest", "_platform_skip"})
_SKIP_DECOS = frozenset({"skip", "skipIf", "skipUnless"})


def _resolve_host_roots() -> dict[str, Path]:
    home = Path.home()
    cae_dir = (
        Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local")) / "cae-harness"
        if os.name == "nt" else home / ".local" / "state" / "cae-harness"
    )
    return {
        "antigravity": home / ".gemini" / "config",
        "codex": Path(os.environ.get("CODEX_HOME") or (home / ".codex")),
        "claude": Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude")),
        "dsh": Path(os.environ.get("DSH_HOME") or (home / ".dsh")),
        "opencode": Path(os.environ.get("OPENCODE_CONFIG_DIR") or (home / ".config" / "opencode")),
        "cae_harness": cae_dir,
    }


def _is_volatile_root_file(label: str, rel_posix: str, fname: str) -> bool:
    fname = os.path.normcase(fname)
    if "/" in rel_posix:
        return False
    if fname in _ROOT_VOLATILE_FILES.get(label, frozenset()):
        return True
    return label == "codex" and fname.endswith((".sqlite", ".sqlite-wal", ".sqlite-shm", ".lock", ".guard"))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(1048576):
            h.update(chunk)
    return h.hexdigest()


def _raise_scan_error(error: OSError) -> None:
    raise error


def _collect_host_snapshot() -> dict[str, Any]:
    files: dict[str, dict[str, Any]] = {}
    roots_present: dict[str, bool] = {}
    for label, root in _resolve_host_roots().items():
        try:
            present = stat.S_ISDIR(root.stat().st_mode)
        except FileNotFoundError:
            present = False
        roots_present[label] = present
        if not present:
            continue
        excl = HOST_TELEMETRY_EXCLUDE_DIRS.get(label, frozenset())
        for dirpath, dirnames, filenames in os.walk(root, onerror=_raise_scan_error):
            dirnames[:] = sorted(d for d in dirnames if os.path.normcase(d) not in excl and not (Path(dirpath) / d).is_symlink())
            for fname in sorted(filenames):
                fpath = Path(dirpath) / fname
                st = fpath.lstat()
                if not stat.S_ISREG(st.st_mode):
                    continue
                rel_posix = fpath.relative_to(root).as_posix()
                if not _is_volatile_root_file(label, rel_posix, fname):
                    files[f"{label}:{rel_posix}"] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": _sha256_file(fpath)}
    return {"schema": "uguard_host_snapshot_v1", "roots_present": roots_present, "files": files}


def _cmd_snapshot_host_before(out_path: Path) -> int:
    snap = _collect_host_snapshot()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(snap, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"ok": True, "action": "snapshot_host_before", "roots_present": snap["roots_present"], "monitored_file_count": len(snap["files"])}, ensure_ascii=False, indent=2))
    return 0


def _cmd_verify_host_unchanged(snap_path: Path) -> int:
    before_snap = json.loads(snap_path.read_text(encoding="utf-8"))
    after_snap = _collect_host_snapshot()
    before_roots, after_roots = before_snap["roots_present"], after_snap["roots_present"]
    before_files: dict[str, dict[str, Any]] = before_snap["files"]
    after_files: dict[str, dict[str, Any]] = after_snap["files"]
    mutations: list[dict[str, Any]] = []
    if (before_snap.get("schema") != after_snap["schema"] or not isinstance(before_files, dict)
            or not isinstance(before_roots, dict) or any(type(v) is not bool for v in before_roots.values())):
        print(json.dumps(dict(ok=False, reason="invalid_snapshot")))
        return 1
    for key in sorted(before_roots.keys() | after_roots.keys()):
        if before_roots.get(key) != after_roots.get(key):
            mutations.append(dict(key=f"root:{key}", change="root_presence_changed",
                                  before_present=before_roots.get(key), after_present=after_roots.get(key)))
    for key in sorted(set(before_files) | set(after_files)):
        b_meta, a_meta = before_files.get(key), after_files.get(key)
        if key in before_files and (not isinstance(b_meta, dict) or type(b_meta.get("size")) is not int
                                    or not re.fullmatch("[a-f0-9]{64}", b_meta.get("sha256", ""))):
            mutations.append(dict(key=key, change="invalid_baseline"))
        elif b_meta is None and a_meta is not None:
            mutations.append({"key": key, "change": "added", "size": a_meta["size"], "sha256": a_meta["sha256"]})
        elif a_meta is None and b_meta is not None:
            mutations.append({"key": key, "change": "missing", "size": b_meta["size"], "sha256": b_meta["sha256"]})
        elif b_meta is not None and a_meta is not None and (b_meta["size"] != a_meta["size"] or b_meta["sha256"] != a_meta["sha256"]):
            mutations.append({"key": key, "change": "modified", "before_size": b_meta["size"], "after_size": a_meta["size"], "before_sha256": b_meta["sha256"], "after_sha256": a_meta["sha256"]})
    roots_match = before_roots == after_roots
    ok = roots_match and len(mutations) == 0
    print(json.dumps({"ok": ok, "roots_present_match": roots_match, "baseline_roots_present": before_roots, "current_roots_present": after_roots, "baseline_file_count": len(before_files), "current_file_count": len(after_files), "unexpected_host_mutations": mutations}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def _skip_decorated(node) -> bool:
    for decorator in node.decorator_list:
        func = decorator.func if isinstance(decorator, ast.Call) else decorator
        if ((isinstance(func, ast.Name) and func.id in _SKIP_DECOS)
                or (isinstance(func, ast.Attribute) and func.attr in _SKIP_DECOS)):
            return True
    return False


def _scan_unexpected_skips(tests_dir: Path, allowed: set[str] | None = None) -> list[str]:
    unexpected: list[str] = []
    for tf in sorted(tests_dir.glob("test_*.py")):
        tree = ast.parse(tf.read_text(encoding="utf-8"), filename=str(tf))
        allowlist: set[str] = set()
        for stmt in tree.body:
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and stmt.value is not None:
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                if any(isinstance(t, ast.Name) and t.id == "PLATFORM_SKIP_ALLOWLIST" for t in targets):
                    allowlist = {c.value for c in ast.walk(stmt.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
        if allowed is not None:
            allowed.update(f"{tf.stem}.{name}" for name in allowlist)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                if _skip_decorated(node) and node.name not in allowlist:
                    unexpected.append(f"{tf.name}:{node.name}")
                continue
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            has_skip = any(
                isinstance(s, ast.Call) and (
                    (isinstance(s.func, ast.Attribute) and (s.func.attr in _SKIP_ATTRS or s.func.attr == "SkipTest"))
                    or (isinstance(s.func, ast.Name) and s.func.id == "SkipTest")
                )
                for s in ast.walk(node)
            ) or _skip_decorated(node)
            if has_skip and ((node.name.startswith("test_") and node.name not in allowlist) or (not node.name.startswith("test_") and node.name != "_platform_skip")):
                unexpected.append(f"{tf.name}:{node.name}")
    return unexpected


def _count_tests_dir_lines(tests_dir: Path) -> tuple[int, int, int]:
    business = tools = fixtures = 0
    for p in tests_dir.rglob("*"):
        if "__pycache__" in p.parts or not p.is_file():
            continue
        lines = len(p.read_bytes().splitlines())
        if p.parent == tests_dir and p.name in TEST_TOOLS:
            tools += lines
        elif p.parent == tests_dir and p.match("test_*.py"):
            business += lines
        else:
            fixtures += lines
    return business, tools, fixtures


_LEAN_CMD = ["runtime/axioms/cae_axioms.py", "audit-lean", "--run-lean"]
_DISCOVER = ["-m", "unittest", "discover", "-s", "tests", "-t", "."]


def _targeted_command(domain: str, verification_cmd: list[str], mid: str = "") -> list[str]:
    if verification_cmd != _DISCOVER:
        return verification_cmd
    if mid.startswith(("AXIOMS-05-", "AXIOMS-06-")):
        return ["-m", "unittest", "tests.test_axioms.TestZeroDomainAxiomEngine."
                "test_kernel_alarm_all_five_contradiction_combinations_and_lattice_edges"]
    if domain in {"l0_core", "l1_continuity", "l2_interop", "history", "axioms", "l3_meta"}:
        name = "l3_meta_install" if domain == "l3_meta" else domain
        return ["-m", "unittest", f"tests/test_{name}.py"]
    return verification_cmd


def _lean_result(rc: int, stdout: str, repo: Path) -> tuple[str, int]:
    """AXIOMS-04 只接受完整重放中 Subtype 反例的语义变化。"""
    if rc in (2, 5):
        return "INVALID_VERIFICATION", 0
    try:
        report = json.loads(stdout)
    except ValueError:
        return "INFRA_FAILURE", 0
    if not isinstance(report, dict):
        return "INFRA_FAILURE", 0
    total = report.get("total_cases")
    if total == 0:
        return "INVALID_VERIFICATION", 0
    rows = report.get("cases")
    manifest = json.loads((repo / "tests/fixtures/axioms/manifest.json").read_bytes())
    expected = {row["case_id"] for row in manifest["cases"]}
    if (type(total) is not int or total != len(expected) or not isinstance(rows, list) or len(rows) != total
            or not all(isinstance(r, dict) and isinstance(r.get("case_id"), str) and type(r.get("ok")) is bool for r in rows)
            or {r["case_id"] for r in rows} != expected or report.get("forged_olean_blocked") is not True
            or report.get("anonymize_roundtrip_ok") is not True):
        return "INFRA_FAILURE", 0
    failed = [r for r in rows if not r["ok"]]
    if report.get("failures") != failed or report.get("passed_cases") != total - len(failed):
        return "INFRA_FAILURE", total
    if rc == 0 and report.get("ok") is True and not failed:
        return "SURVIVED", total
    if (rc == 1 and report.get("ok") is False and len(failed) == 1
            and failed[0]["case_id"] == "atk_01_subtype" and failed[0].get("rejected") is False
            and failed[0].get("claim_status") == "PROVED" and failed[0].get("rejection_code") is None):
        return "KILLED", total
    return "INFRA_FAILURE", total


def _run_probe(work_repo: Path, cmd: list[str], env: dict[str, str], allowed=()) -> dict[str, Any]:
    args = cmd
    if cmd[:2] == ["-m", "unittest"]:
        if cmd == _DISCOVER and not (work_repo / "tests/__init__.py").exists():
            args = cmd[:-2]
        args = [*args, "-v"]
    try:
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", *args], cwd=work_repo,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env, timeout=_SUBPROCESS_TIMEOUT_SEC, check=False)
    except subprocess.TimeoutExpired:
        return dict(status="UNDECIDED", exit_code=None, tests_run=0, reason="timeout")
    rc, unexpected = proc.returncode, []
    if cmd == _LEAN_CMD:
        status, ran = _lean_result(rc, proc.stdout, work_repo)
    else:
        log = proc.stderr or proc.stdout
        status, ran, skipped = _unittest_result(rc, log)
        names = re.findall(r"(?m)^(\w+) \((?:tests\.)?(\w+)\.(\w+)\.\1\) \.\.\. skipped\b", log)
        unexpected = [f"{mod}.{name}" for name, mod, cls in names
                      if f"{mod}.{name}" not in allowed and f"{mod}.{cls}" not in allowed]
        if len(names) != skipped:
            unexpected.append("unidentified_skip")
        if unexpected:
            status = "INVALID_VERIFICATION"
    return dict(status=status, exit_code=rc, tests_run=ran, unexpected_skip_tests=unexpected)


def _run_pair(cmd, rel, original, changed, allowed):
    # 同构基线和变异侧分别从原树复制，进程间没有可继承的缓存或夹具写入。
    result = {"command": cmd}
    for phase, data in (("baseline", original), ("mutant", changed)):
        with _temp_tree(prefix="uguard_mut_") as root:
            def ignore(parent, names):
                return [n for n in names if n in _COPY_IGNORE_NAMES or Path(parent, n) == root
                        or Path(parent, n).is_symlink() or Path(parent, n).is_junction()]

            repo = shutil.copytree(REPO_ROOT, root / "repo", ignore=ignore)
            target = (repo / rel).resolve()
            if not target.is_relative_to(repo.resolve()) or target.read_bytes() != original:
                return dict(result, status="INVALID_MUTANT", reason="source_changed")
            if phase == "mutant":
                target.write_bytes(data)
            probe = _run_probe(repo, cmd, _environment(root), allowed)
        if phase == "baseline":
            result.update(baseline_rc=probe["exit_code"], baseline_tests_run=probe["tests_run"])
            if probe["status"] != "SURVIVED" or probe["exit_code"] != 0 or probe["tests_run"] <= 0:
                result.update(probe, reason="baseline_" + probe["status"].lower(), status="BASELINE_FAILED")
                return result
        else:
            result.update(probe)
    return result


def _evaluate(mut, seen_ids, seen_triples, allowed):
    if not isinstance(mut, dict):
        return dict(status="INVALID_MUTANT", reason="malformed_spec")
    mid, domain, rel = (mut.get(k) for k in ("mutant_id", "domain", "target_file"))
    old, new = mut.get("original_snippet"), mut.get("mutated_snippet")
    if not all(isinstance(s, str) and s for s in (mid, domain, rel, old)) or not isinstance(new, str):
        return dict(status="INVALID_MUTANT", reason="malformed_spec")
    rel = Path(rel)
    if rel.anchor or ".." in rel.parts:
        return dict(status="INVALID_MUTANT", reason="invalid_target")
    path = (REPO_ROOT / rel).resolve()
    if not path.is_relative_to(REPO_ROOT) or not path.is_file():
        return dict(status="INVALID_MUTANT", reason="invalid_target")
    triple = path, old, new
    if mid in seen_ids or triple in seen_triples:
        return dict(status="INVALID_MUTANT", reason="duplicate_mutant")
    seen_ids.add(mid)
    seen_triples.add(triple)
    original = path.read_bytes()
    occ = original.count(old.encode())
    if occ != 1 or old == new:
        return dict(status="INVALID_MUTANT", reason=f"invalid_occurrences:{occ}")
    cmd = mut.get("verification_command")
    if not isinstance(cmd, list) or not cmd or not all(isinstance(s, str) and s for s in cmd):
        return dict(status="INVALID_VERIFICATION", reason="invalid_command")
    changed = original.replace(old.encode(), new.encode(), 1)
    target = _targeted_command(domain, cmd, mid)
    result = _run_pair(target, rel, original, changed, allowed)
    if result["status"] == "SURVIVED" and target != cmd:
        return _run_pair(cmd, rel, original, changed, allowed)
    return result


def _cmd_assert_zero_survivors(only: str | None = None) -> int:
    specs = json.loads((REPO_ROOT / MUTATION_SPECS_REL).read_bytes())
    mutants = specs.get("mutants") if isinstance(specs, dict) else None
    mutants = [m if isinstance(m, dict) else {} for m in mutants] if isinstance(mutants, list) and mutants else [{}]
    if only is not None:
        mutants = [m for m in mutants if not m or m.get("mutant_id") == only or str(m.get("mutant_id")).startswith(only + "-")]
    allowed, seen_ids, seen_triples = set(), set(), set()
    unexpected = _scan_unexpected_skips(REPO_ROOT / "tests", allowed)
    business, tools, fixtures = _count_tests_dir_lines(REPO_ROOT / "tests")
    results = []
    for mut in mutants:
        start = time.monotonic()
        try:
            result = _evaluate(mut, seen_ids, seen_triples, allowed)
        except (OSError, shutil.Error, ValueError, subprocess.SubprocessError) as exc:
            result = dict(status="INFRA_FAILURE", reason=type(exc).__name__)
        unexpected.extend(result.get("unexpected_skip_tests", []))
        result.update({k: mut.get(k) for k in ("mutant_id", "domain", "target_file")})
        results.append(dict(result, elapsed_sec=round(time.monotonic() - start, 3)))
    total = len(results)
    counts = {status: sum(r["status"] == status for r in results) for status in (
        "INVALID_MUTANT", "UNDECIDED", "INFRA_FAILURE", "INVALID_VERIFICATION", "BASELINE_FAILED", "SURVIVED", "KILLED")}
    killed, survived = counts["KILLED"], counts["SURVIVED"]
    ok = ((total == 1 if only is not None else total >= MIN_EXPECTED_MUTANTS)
          and killed == total and not unexpected
          and business <= MAX_BUSINESS_TEST_PY_LINES and tools <= MAX_TEST_TOOL_PY_LINES)
    print(json.dumps({
        "ok": ok, "replay": only, "total_mutants": total, "killed_count": killed, "survived_count": survived,
        "invalid_mutants": counts["INVALID_MUTANT"], "status_counts": counts,
        "mutation_survival_rate": survived / (killed + survived) if killed + survived else 1.0,
        "unexpected_skips": len(unexpected), "unexpected_skip_tests": unexpected,
        "total_test_py_lines": business, "max_test_py_lines": MAX_BUSINESS_TEST_PY_LINES,
        "business_test_py_lines": business, "max_business_test_py_lines": MAX_BUSINESS_TEST_PY_LINES,
        "test_tool_py_lines": tools, "max_test_tool_py_lines": MAX_TEST_TOOL_PY_LINES,
        "static_fixture_lines": fixtures, "total_tests_dir_lines": business + tools + fixtures,
        "mutants": results,
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="独立变异杀伤与宿主机只读快照校验")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--snapshot-host-before", type=Path, metavar="OUTPUT_JSON")
    group.add_argument("--verify-host-unchanged", type=Path, metavar="SNAPSHOT_JSON")
    group.add_argument("--assert-zero-survivors", action="store_true")
    group.add_argument("--replay", "--mutant-id", metavar="ID", help="仅重放指定变异体，可用唯一前缀 AXIOMS-04")
    args = parser.parse_args(argv)
    try:
        if args.snapshot_host_before is not None:
            return _cmd_snapshot_host_before(args.snapshot_host_before)
        if args.verify_host_unchanged is not None:
            return _cmd_verify_host_unchanged(args.verify_host_unchanged)
        return _cmd_assert_zero_survivors(args.replay)
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        print(json.dumps(dict(ok=False, status="INFRA_FAILURE", reason=type(exc).__name__)))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

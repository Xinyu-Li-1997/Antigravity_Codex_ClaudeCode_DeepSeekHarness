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
import subprocess
import sys
import tempfile
import time
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parent.parent
MUTATION_SPECS_REL = Path("tests/fixtures/mutation/mutation_specs.json")
MAX_TEST_PY_LINES = 7500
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
    "cae_harness": frozenset({".json-staging", "history", "backups", "updates"}),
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


def _collect_host_snapshot() -> dict[str, Any]:
    files: dict[str, dict[str, Any]] = {}
    roots_present: dict[str, bool] = {}
    for label, root in _resolve_host_roots().items():
        present = root.is_dir()
        roots_present[label] = present
        if not present:
            continue
        excl = HOST_TELEMETRY_EXCLUDE_DIRS.get(label, frozenset())
        for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if d not in excl and not os.path.islink(os.path.join(dirpath, d)))
            for fname in sorted(filenames):
                fpath = Path(dirpath) / fname
                if fpath.is_symlink() or not fpath.is_file():
                    continue
                rel_posix = fpath.relative_to(root).as_posix()
                if not _is_volatile_root_file(label, rel_posix, fname):
                    st = fpath.stat()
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
    before_roots: dict[str, Any] = dict(before_snap.get("roots_present") or {})
    after_roots: dict[str, Any] = dict(after_snap.get("roots_present") or {})
    before_files: dict[str, dict[str, Any]] = before_snap["files"]
    after_files: dict[str, dict[str, Any]] = after_snap["files"]
    mutations: list[dict[str, Any]] = []
    for r_key in sorted(set(before_roots) | set(after_roots)):
        if before_roots.get(r_key) != after_roots.get(r_key):
            mutations.append({
                "key": f"root:{r_key}",
                "change": "root_presence_changed",
                "before_present": before_roots.get(r_key),
                "after_present": after_roots.get(r_key),
            })
    for key in sorted(set(before_files) | set(after_files)):
        b_meta, a_meta = before_files.get(key), after_files.get(key)
        if b_meta is None and a_meta is not None:
            mutations.append({"key": key, "change": "added", "size": a_meta["size"], "sha256": a_meta["sha256"]})
        elif a_meta is None and b_meta is not None:
            mutations.append({"key": key, "change": "missing", "size": b_meta["size"], "sha256": b_meta["sha256"]})
        elif b_meta is not None and a_meta is not None and (b_meta["size"] != a_meta["size"] or b_meta["sha256"] != a_meta["sha256"]):
            mutations.append({"key": key, "change": "modified", "before_size": b_meta["size"], "after_size": a_meta["size"], "before_sha256": b_meta["sha256"], "after_sha256": a_meta["sha256"]})
    roots_match = before_roots == after_roots
    ok = roots_match and len(mutations) == 0
    print(json.dumps({"ok": ok, "roots_present_match": roots_match, "baseline_roots_present": before_roots, "current_roots_present": after_roots, "baseline_file_count": len(before_files), "current_file_count": len(after_files), "unexpected_host_mutations": mutations}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def _scan_unexpected_skips(tests_dir: Path) -> list[str]:
    unexpected: list[str] = []
    for tf in sorted(tests_dir.glob("test_*.py")):
        tree = ast.parse(tf.read_text(encoding="utf-8"), filename=str(tf))
        allowlist: set[str] = set()
        for stmt in tree.body:
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and stmt.value is not None:
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                if any(isinstance(t, ast.Name) and t.id == "PLATFORM_SKIP_ALLOWLIST" for t in targets):
                    allowlist = {c.value for c in ast.walk(stmt.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                has_cls_skip = any(
                    (isinstance(d, ast.Name) and d.id in _SKIP_DECOS)
                    or (isinstance(d, ast.Attribute) and d.attr in _SKIP_DECOS)
                    or (isinstance(d, ast.Call) and ((isinstance(d.func, ast.Name) and d.func.id in _SKIP_DECOS) or (isinstance(d.func, ast.Attribute) and d.func.attr in _SKIP_DECOS)))
                    for d in node.decorator_list
                )
                if has_cls_skip and node.name not in allowlist:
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
            ) or any(
                (isinstance(d, ast.Name) and d.id in _SKIP_DECOS)
                or (isinstance(d, ast.Attribute) and d.attr in _SKIP_DECOS)
                or (isinstance(d, ast.Call) and ((isinstance(d.func, ast.Name) and d.func.id in _SKIP_DECOS) or (isinstance(d.func, ast.Attribute) and d.func.attr in _SKIP_DECOS)))
                for d in node.decorator_list
            )
            if has_skip and ((node.name.startswith("test_") and node.name not in allowlist) or (not node.name.startswith("test_") and node.name != "_platform_skip")):
                unexpected.append(f"{tf.name}:{node.name}")
    return unexpected


def _count_tests_dir_lines(tests_dir: Path) -> tuple[int, int]:
    total_test_py_lines = static_fixture_lines = 0
    for p in tests_dir.rglob("*"):
        if "__pycache__" in p.parts or not p.is_file():
            continue
        line_count = len(p.read_bytes().splitlines())
        if p.match("*.py"):
            total_test_py_lines += line_count
        else:
            static_fixture_lines += line_count
    return total_test_py_lines, static_fixture_lines


def _targeted_command(domain: str, verification_cmd: list[str]) -> list[str]:
    if domain == "axioms":
        return list(verification_cmd) if any("cae_axioms.py" in a for a in verification_cmd) else ["-m", "unittest", "tests/test_axioms.py"]
    return {
        "l0_core": ["-m", "unittest", "tests/test_l0_core.py"],
        "l1_continuity": ["-m", "unittest", "tests/test_l1_continuity.py"],
        "l2_interop": ["-m", "unittest", "tests/test_l2_interop.py"],
        "l3_meta": ["-m", "unittest", "tests/test_l3_meta_install.py"],
        "history": ["-m", "unittest", "tests/test_history.py"],
    }.get(domain, list(verification_cmd))


def _run_probe(work_repo: Path, cmd: list[str], env: dict[str, str]) -> tuple[bool, int | None, bool]:
    eff_cmd = ["-m", "unittest", "discover", "-s", "tests"] if (cmd == ["-m", "unittest", "discover", "-s", "tests", "-t", "."] and not (work_repo / "tests" / "__init__.py").exists()) else cmd
    try:
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", *eff_cmd], cwd=work_repo, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=_SUBPROCESS_TIMEOUT_SEC, check=False)
        bad_err = any(
            tok in proc.stderr
            for tok in ("Start directory is not importable", "SyntaxError:", "IndentationError:", "ImportError:", "ModuleNotFoundError:")
        )
        if bad_err:
            return False, proc.returncode, True
        return proc.returncode != 0, proc.returncode, False
    except subprocess.TimeoutExpired:
        return False, None, False


def _cleanup_temp_dir_with_win_retry(root: Path) -> None:
    def _clear_ro(fn: Any, path: str, _exc: BaseException) -> None:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        fn(path)

    for attempt in range(12):
        if not root.exists():
            return
        try:
            shutil.rmtree(root, onexc=_clear_ro)
            return
        except PermissionError:
            if os.name != "nt":
                raise
            if attempt == 11:
                return
            time.sleep(0.35)


def _cmd_assert_zero_survivors() -> int:
    specs = json.loads((REPO_ROOT / MUTATION_SPECS_REL).read_text(encoding="utf-8"))
    mutants: list[dict[str, Any]] = list(specs.get("mutants") or [])
    unexpected_skip_list = _scan_unexpected_skips(REPO_ROOT / "tests")
    total_test_py_lines, static_fixture_lines = _count_tests_dir_lines(REPO_ROOT / "tests")
    results: list[dict[str, Any]] = []
    invalid_count = 0
    tmp_dir_obj = tempfile.TemporaryDirectory(prefix="uguard_mut_", ignore_cleanup_errors=(os.name == "nt"))
    try:
        tmp_str = tmp_dir_obj.name
        work_repo, state_root = Path(tmp_str) / "repo", Path(tmp_str) / "state"
        for sub in ("axiom", "receipt", "history"):
            (state_root / sub).mkdir(parents=True, exist_ok=True)
        shutil.copytree(REPO_ROOT, work_repo, ignore=lambda _d, names: [n for n in names if n in _COPY_IGNORE_NAMES])
        iso_env = {
            **os.environ, "UGUARD_AXIOM_STATE_DIR": str(state_root / "axiom"),
            "UGUARD_RECEIPT_STATE_DIR": str(state_root / "receipt"),
            "CAE_HISTORY_HOME": str(state_root / "history"),
            "UGUARD_HISTORY_STATE_DIR": str(state_root / "history"), "PYTHONDONTWRITEBYTECODE": "1",
        }
        baseline_cache: dict[tuple[str, ...], tuple[bool, int | None]] = {}
        unique_targeted_cmds: list[list[str]] = []
        for mut in mutants:
            t_cmd = _targeted_command(str(mut["domain"]), [str(x) for x in mut["verification_command"]])
            key_cmd = tuple(t_cmd)
            if key_cmd not in baseline_cache:
                baseline_cache[key_cmd] = (True, 0)
                unique_targeted_cmds.append(t_cmd)
        for u_cmd in unique_targeted_cmds:
            base_failed, base_rc, base_syntax = _run_probe(work_repo, u_cmd, iso_env)
            baseline_cache[tuple(u_cmd)] = (not base_failed and not base_syntax and base_rc == 0, base_rc)

        seen_ids: set[str] = set()
        seen_triples: set[tuple[str, str, str]] = set()
        for mut in mutants:
            mid, domain, rel_target = str(mut["mutant_id"]), str(mut["domain"]), str(mut["target_file"])
            triple = (rel_target, str(mut["original_snippet"]), str(mut["mutated_snippet"]))
            if mid in seen_ids or triple in seen_triples:
                invalid_count += 1
                results.append({"mutant_id": mid, "domain": domain, "target_file": rel_target, "status": "INVALID", "reason": "duplicate_mutant", "elapsed_sec": 0.0})
                continue
            seen_ids.add(mid)
            seen_triples.add(triple)
            v_cmd = [str(x) for x in mut["verification_command"]]
            target_path = work_repo / rel_target
            orig_bytes = target_path.read_bytes()
            orig_snip, mut_snip = str(mut["original_snippet"]).encode("utf-8"), str(mut["mutated_snippet"]).encode("utf-8")
            t0 = time.monotonic()
            occ = orig_bytes.count(orig_snip)
            if occ != 1 or orig_snip == mut_snip:
                invalid_count += 1
                results.append({"mutant_id": mid, "domain": domain, "target_file": rel_target, "status": "INVALID", "reason": f"invalid_occurrences:{occ}", "elapsed_sec": round(time.monotonic() - t0, 3)})
                continue
            used_cmd = _targeted_command(domain, v_cmd)
            base_ok, base_rc = baseline_cache[tuple(used_cmd)]
            if not base_ok:
                invalid_count += 1
                results.append({"mutant_id": mid, "domain": domain, "target_file": rel_target, "status": "INVALID", "reason": f"baseline_failed:{base_rc}", "command": used_cmd, "elapsed_sec": round(time.monotonic() - t0, 3)})
                continue
            try:
                target_path.write_bytes(orig_bytes.replace(orig_snip, mut_snip, 1))
                killed, rc, bad_err = _run_probe(work_repo, used_cmd, iso_env)
                if bad_err:
                    invalid_count += 1
                    results.append({"mutant_id": mid, "domain": domain, "target_file": rel_target, "status": "INVALID", "reason": f"syntax_or_import_error:{rc}", "command": used_cmd, "elapsed_sec": round(time.monotonic() - t0, 3)})
                    continue
                if not killed and used_cmd != v_cmd:
                    v_key = tuple(v_cmd)
                    if v_key not in baseline_cache:
                        target_path.write_bytes(orig_bytes)
                        fb_failed, fb_rc, fb_syn = _run_probe(work_repo, v_cmd, iso_env)
                        baseline_cache[v_key] = (not fb_failed and not fb_syn and fb_rc == 0, fb_rc)
                        target_path.write_bytes(orig_bytes.replace(orig_snip, mut_snip, 1))
                    fb_ok, fb_base_rc = baseline_cache[v_key]
                    if not fb_ok:
                        invalid_count += 1
                        results.append({"mutant_id": mid, "domain": domain, "target_file": rel_target, "status": "INVALID", "reason": f"fallback_baseline_failed:{fb_base_rc}", "command": v_cmd, "elapsed_sec": round(time.monotonic() - t0, 3)})
                        continue
                    used_cmd = v_cmd
                    killed, rc, bad_err = _run_probe(work_repo, used_cmd, iso_env)
                    if bad_err:
                        invalid_count += 1
                        results.append({"mutant_id": mid, "domain": domain, "target_file": rel_target, "status": "INVALID", "reason": f"syntax_or_import_error:{rc}", "command": used_cmd, "elapsed_sec": round(time.monotonic() - t0, 3)})
                        continue
                results.append({"mutant_id": mid, "domain": domain, "target_file": rel_target, "status": "KILLED" if killed else "SURVIVED", "exit_code": rc, "command": used_cmd, "elapsed_sec": round(time.monotonic() - t0, 3)})
            finally:
                target_path.write_bytes(orig_bytes)
    finally:
        _cleanup_temp_dir_with_win_retry(Path(tmp_dir_obj.name))
        tmp_dir_obj.cleanup()
    total_mutants = len(mutants)
    survived_count = sum(1 for r in results if r["status"] != "KILLED")
    survival_rate = (survived_count / total_mutants) if total_mutants > 0 else 1.0
    unexpected_skips = len(unexpected_skip_list)
    ok = total_mutants >= MIN_EXPECTED_MUTANTS and invalid_count == 0 and survived_count == 0 and survival_rate == 0.0 and unexpected_skips == 0 and total_test_py_lines <= MAX_TEST_PY_LINES
    print(json.dumps({
        "ok": ok, "total_mutants": total_mutants, "killed_count": total_mutants - survived_count,
        "survived_count": survived_count, "invalid_mutants": invalid_count, "mutation_survival_rate": survival_rate,
        "unexpected_skips": unexpected_skips, "unexpected_skip_tests": unexpected_skip_list,
        "total_test_py_lines": total_test_py_lines, "max_test_py_lines": MAX_TEST_PY_LINES,
        "static_fixture_lines": static_fixture_lines, "total_tests_dir_lines": total_test_py_lines + static_fixture_lines,
        "mutants": results,
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="独立变异杀伤与宿主机只读快照校验")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--snapshot-host-before", type=Path, metavar="OUTPUT_JSON")
    group.add_argument("--verify-host-unchanged", type=Path, metavar="SNAPSHOT_JSON")
    group.add_argument("--assert-zero-survivors", action="store_true")
    args = parser.parse_args(argv)
    if args.snapshot_host_before is not None:
        return _cmd_snapshot_host_before(args.snapshot_host_before)
    if args.verify_host_unchanged is not None:
        return _cmd_verify_host_unchanged(args.verify_host_unchanged)
    return _cmd_assert_zero_survivors()


if __name__ == "__main__":
    raise SystemExit(main())

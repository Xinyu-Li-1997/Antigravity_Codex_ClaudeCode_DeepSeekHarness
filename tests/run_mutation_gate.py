# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""独立变异杀伤、跳过白名单、测试目录行数上限与宿主机五端只读快照校验。"""

from __future__ import annotations
import argparse, ast, contextlib, hashlib, json, os, re, shutil, signal, stat, subprocess, sys, time
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from tests.check_test_equivalence import _environment, _temp_tree, _unittest_result, _verification_runner

MUTATION_SPECS_REL = Path("tests/fixtures/mutation/mutation_specs.json")
MAX_BUSINESS_TEST_PY_LINES = 11000
MAX_TEST_TOOL_PY_LINES = 2800
TEST_TOOLS = ("run_mutation_gate.py", "check_test_equivalence.py")
MIN_EXPECTED_MUTANTS = 14
REQUIRED_MUTANT_TARGETS: dict[str, str] = {
    "L0-CORE-01-TRAILING-DOT-SPACE": "runtime/l0_core/core.py", "L0-CORE-02-TRUNCATED-OUTER-JSON": "runtime/l0_core/core.py",
    "L0-CORE-03-SQLITE-SKIP-QUICK-CHECK": "runtime/l0_core/core.py", "AXIOMS-04-LEAN-ALLOW-CTX-SUBTYPE": "template/skills/cae-axioms/lean/KernelMetaAudit.lean",
    "AXIOMS-05-SHORTCIRCUIT-KERNEL-ALARM": "runtime/axioms/meta_audit.py", "AXIOMS-06-DELTA-STRICT-WITHOUT-T3": "runtime/axioms/meta_audit.py",
    "L1-07-PROMPT-SKIP-SECRET-MASK": "runtime/l1_continuity/recovery.py", "L2-08-R6-IGNORE-OUT-OF-BOUNDS-LINES": "runtime/l2_interop/r6_verify.py",
    "L3-09-DEPLOY-OVERWRITE-FOREIGN-PLUGIN": "runtime/l3_meta/deploy.py", "L2-10-CURLY-QUOTE-FOLD-BYPASS": "runtime/l2_interop/peer_stream.py",
    "L2-11-CLAUDE-COMPACT-USER-SHORTCIRCUIT": "runtime/l2_interop/peer_stream.py", "L2-12-SLICE-IGNORE-RAW-UTF8-CAP": "runtime/l2_interop/slice_budget.py",
    "HIST-13-WATERMARK-IGNORE-DIRTY-DOCS": "runtime/history/history_store.py", "HIST-14-REDACT-UNICODE-BOUNDARY-ESCAPE": "runtime/history/history_sanitize.py",
}
_SUBPROCESS_TIMEOUT_SEC = 240
_COPY_IGNORE_NAMES = frozenset({".git", "__pycache__", ".agents", "state", "tmp_handoff", ".integration-evidence", "codex临时计划", ".pytest_cache"})

HOST_TELEMETRY_EXCLUDE_DIRS: dict[str, frozenset[str]] = {
    "antigravity": frozenset({"extensions", "node_modules", "projects", "sidecars", "cache", "logs", "tmp"}),
    "codex": frozenset({"log", "logs", "sessions", "archived_sessions", "sqlite", "tmp", ".tmp", "memories", "cache", ".sandbox",
                        ".sandbox-bin", ".sandbox-secrets", "app-server-control", "app-server-daemon", "ambient-suggestions",
                        "attachments", "browser", "computer-use", "db-backups", "dictation-history", "node_repl", "packages", "pets",
                        "plans", "project-metadata-locks", "rollout-migrations", "skydive", "thread-writer-locks",
                        "tui-thread-reference-capabilities", "turn-diff-snapshots", "vendor_imports", "visualizations"}),
    "claude": frozenset({"projects", "todos", "statsig", "telemetry", "debug", "shell-snapshots", "session-env", "file-history", "ide", "sessions", "cache"}),
    "dsh": frozenset({"dsh-runtimes", "sessions", "headless-sessions", "cache", "storages", "attachments", "logs", "tmp"}),
    "opencode": frozenset({"cache", "log", "logs", "sessions", "storage", "tmp"}),
    "cae_harness": frozenset({".json-staging", "history", "backups", "updates", "receipts"}),
}
_ROOT_VOLATILE_FILES: dict[str, frozenset[str]] = {
    "antigravity": frozenset({"remote_plugin_sync_state.json", ".remote_plugin_sync_state.lock"}),
    "codex": frozenset({"models_cache.json", "history.jsonl", "session_index.jsonl", "transcription-history.jsonl", "slash_command_usage.json", "cap_sid"}),
    "claude": frozenset({".last-cleanup"}),
}
_SKIP_ATTRS = frozenset({"skipTest", "_platform_skip", "SkipTest"})
_SKIP_DECOS = frozenset({"skip", "skipIf", "skipUnless"})


def _resolve_host_roots() -> dict[str, Path]:
    home = Path.home().expanduser()
    def _ep(var: str, fb: Path) -> Path:
        raw = str(os.environ.get(var) or "").strip()
        return Path(raw).expanduser() if raw else fb
    if os.name == "nt":
        cae_base, oc_def = _ep("LOCALAPPDATA", home / "AppData" / "Local"), home / ".config" / "opencode"
    else:
        cae_base = _ep("XDG_STATE_HOME", home / ".local" / "state")
        xdg_cfg = str(os.environ.get("XDG_CONFIG_HOME") or "").strip()
        oc_def = (Path(xdg_cfg).expanduser() / "opencode") if xdg_cfg else (home / ".config" / "opencode")
    return {"antigravity": (home / ".gemini" / "config").expanduser(), "codex": _ep("CODEX_HOME", home / ".codex"),
            "claude": _ep("CLAUDE_CONFIG_DIR", home / ".claude"), "dsh": _ep("DSH_HOME", home / ".dsh"),
            "opencode": _ep("OPENCODE_CONFIG_DIR", oc_def), "cae_harness": (cae_base / "cae-harness").expanduser()}


def _is_volatile_root_file(label: str, rel_posix: str, fname: str) -> bool:
    fn = os.path.normcase(fname)
    return "/" not in rel_posix and (fn in _ROOT_VOLATILE_FILES.get(label, frozenset())
        or (label == "codex" and fn.endswith((".sqlite", ".sqlite-wal", ".sqlite-shm", ".lock", ".guard"))))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(1048576): h.update(chunk)
    return h.hexdigest()


def _raise_scan_error(error: OSError) -> None: raise error


def _collect_host_snapshot() -> dict[str, Any]:
    files: dict[str, dict[str, Any]] = {}
    roots_present: dict[str, bool] = {}
    for label, root in _resolve_host_roots().items():
        try: present = stat.S_ISDIR(root.stat().st_mode)
        except FileNotFoundError: present = False
        roots_present[label] = present
        if not present: continue
        excl = HOST_TELEMETRY_EXCLUDE_DIRS.get(label, frozenset())
        for dirpath, dirnames, filenames in os.walk(root, onerror=_raise_scan_error):
            dirnames[:] = sorted(d for d in dirnames if os.path.normcase(d) not in excl and not (Path(dirpath) / d).is_symlink())
            for fname in sorted(filenames):
                fpath = Path(dirpath) / fname
                st = fpath.lstat()
                if not stat.S_ISREG(st.st_mode): continue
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
            mutations.append(dict(key=f"root:{key}", change="root_presence_changed", before_present=before_roots.get(key), after_present=after_roots.get(key)))
    for key in sorted(set(before_files) | set(after_files)):
        b_meta, a_meta = before_files.get(key), after_files.get(key)
        if key in before_files and (not isinstance(b_meta, dict) or type(b_meta.get("size")) is not int or not re.fullmatch("[a-f0-9]{64}", b_meta.get("sha256", ""))):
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
    return any((isinstance(f := (d.func if isinstance(d, ast.Call) else d), ast.Name) and f.id in _SKIP_DECOS)
               or (isinstance(f, ast.Attribute) and f.attr in _SKIP_DECOS) for d in node.decorator_list)


def _is_allowlist_entry(val: Any) -> bool:
    if type(val) is not str: return False
    cls_p, dot, meth_p = val.partition(".")
    return val.isidentifier() if not dot else (cls_p.isidentifier() and meth_p.isidentifier() and meth_p.startswith("test_"))


def _parse_static_str_allowlist(expr: ast.AST) -> set[str] | None:
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id in ("frozenset", "set"):
        if expr.keywords or len(expr.args) > 1: return None
        if not expr.args: return set()
        expr = expr.args[0]
    if not isinstance(expr, (ast.Set, ast.Tuple, ast.List)): return None
    vals = [e.value for e in expr.elts if isinstance(e, ast.Constant) and _is_allowlist_entry(e.value)]
    return set(vals) if len(vals) == len(expr.elts) else None


def _is_business_test_py(tests_dir: Path, p: Path) -> bool:
    rel = p.relative_to(tests_dir)
    return "__pycache__" not in rel.parts and rel.parts[0] != "fixtures" and p.suffix == ".py" and not (p.parent == tests_dir and p.name in TEST_TOOLS)


def _is_skip_node(s: ast.AST) -> bool:
    if isinstance(s, ast.Call):
        f = s.func
        return (isinstance(f, ast.Attribute) and f.attr in _SKIP_ATTRS) or (isinstance(f, ast.Name) and f.id in _SKIP_ATTRS)
    return isinstance(s, ast.Raise) and s.exc is not None and any(
        (isinstance(x, ast.Name) and x.id == "SkipTest") or (isinstance(x, ast.Attribute) and x.attr == "SkipTest") for x in ast.walk(s.exc))


_DEF_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _scope_non_defs(body: list[ast.stmt]):
    for s in body:
        if not isinstance(s, _DEF_NODES):
            yield s; yield from _scope_non_defs(list(ast.iter_child_nodes(s)))


def _child_defs(body: list[ast.stmt]) -> list[ast.stmt]:
    return [n for n in body if isinstance(n, _DEF_NODES)] + [c for s in _scope_non_defs(body) for c in ast.iter_child_nodes(s) if isinstance(c, _DEF_NODES)]


def _iter_tests_files(root: Path) -> list[Path]:
    with os.scandir(root) as it: entries = [(e, e.stat(follow_symlinks=False).st_mode) for e in it if e.name != "__pycache__"]
    return sorted([Path(e.path) for e, m in entries if stat.S_ISREG(m)]
                  + [p for e, m in entries if stat.S_ISDIR(m) and not e.is_junction() for p in _iter_tests_files(Path(e.path))])


def _scan_unexpected_skips(tests_dir: Path, allowed: set[str] | None = None) -> list[str]:
    unexpected: list[str] = []
    for tf in (p for p in _iter_tests_files(tests_dir) if _is_business_test_py(tests_dir, p)):
        rel = tf.relative_to(tests_dir)
        rel_label, mod_qual, is_test_mod = rel.as_posix(), ".".join(rel.with_suffix("").parts), tf.name.startswith("test_")
        tree = ast.parse(tf.read_bytes(), filename=str(tf))
        allowlist, allow_defs = set(), 0
        for stmt in tree.body:
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and stmt.value is not None:
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                if any(isinstance(t, ast.Name) and t.id == "PLATFORM_SKIP_ALLOWLIST" for t in targets):
                    allow_defs += 1
                    parsed_al = _parse_static_str_allowlist(stmt.value) if (is_test_mod and allow_defs == 1) else None
                    if parsed_al is None: allowlist = set(); unexpected.append(f"{rel_label}:PLATFORM_SKIP_ALLOWLIST")
                    else: allowlist = parsed_al
        if allowed is not None and allowlist: allowed.update(f"{mod_qual}.{name}" for name in allowlist)
        if any(map(_is_skip_node, _scope_non_defs(tree.body))): unexpected.append(f"{rel_label}:<module>")

        def _walk_defs(body: list[ast.stmt], cls_name: str | None = None, top: bool = False) -> None:
            for node in _child_defs(body):
                if isinstance(node, ast.ClassDef):
                    t_ms = [m.name for m in _child_defs(node.body) if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test_")]
                    cls_ok = is_test_mod and top and (node.name in allowlist or (bool(t_ms) and all({m, node.name, f"{node.name}.{m}"} & allowlist for m in t_ms)))
                    if any(map(_is_skip_node, _scope_non_defs(node.body))) or (_skip_decorated(node) and not cls_ok): unexpected.append(f"{rel_label}:{node.name}")
                    _walk_defs(node.body, node.name if top else None)
                else:
                    if _skip_decorated(node) or any(map(_is_skip_node, _scope_non_defs(node.body))):
                        ok = is_test_mod and (bool(cls_name and ({node.name, cls_name, f"{cls_name}.{node.name}"} & allowlist))
                                              if node.name.startswith("test_") else (cls_name is not None and node.name == "_platform_skip" and not _skip_decorated(node)))
                        if not ok: unexpected.append(f"{rel_label}:{f'{cls_name}.{node.name}' if cls_name else node.name}")
                    _walk_defs(node.body)
        _walk_defs(tree.body, top=True)
    return unexpected


def _count_tests_dir_lines(tests_dir: Path) -> tuple[int, int, int]:
    business = tools = fixtures = 0
    for p in _iter_tests_files(tests_dir):
        rel, n = p.relative_to(tests_dir), len(p.read_bytes().splitlines())
        if rel.parts[0] == "fixtures" or p.suffix != ".py": fixtures += n
        elif p.parent == tests_dir and p.name in TEST_TOOLS: tools += n
        else: business += n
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
    total, rows = report.get("total_cases"), report.get("cases")
    if total == 0:
        return "INVALID_VERIFICATION", 0
    expected = {row["case_id"] for row in json.loads((repo / "tests/fixtures/axioms/manifest.json").read_bytes())["cases"]}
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
    if (rc == 1 and report.get("ok") is False and len(failed) == 1 and failed[0]["case_id"] == "atk_01_subtype"
            and failed[0].get("rejected") is False and failed[0].get("claim_status") == "PROVED" and failed[0].get("rejection_code") is None):
        return "KILLED", total
    return "INFRA_FAILURE", total


_VERBOSE_SKIP_RE = re.compile(
    r"(?m)^(  )?(\w+) \((?:tests\.)?([\w.]+)\.(\w+)\.\2\)(?(1) [^\n]+?)(?:\n(?!(?:  )?\w+ \([\w.]+\.\w+\))[^\n]+?)? \.\.\. skipped\b")


def _terminate_process_tree(proc: subprocess.Popen[str]) -> None:
    if os.name == "nt":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL, capture_output=True, timeout=10, check=False)
    else:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    with contextlib.suppress(OSError): proc.kill()
    with contextlib.suppress(subprocess.TimeoutExpired, OSError): proc.communicate(timeout=5)
    for stream in (proc.stdout, proc.stderr):
        with contextlib.suppress(OSError):
            if stream is not None: stream.close()
    with contextlib.suppress(subprocess.TimeoutExpired, OSError): proc.wait(timeout=2)


def _run_probe(work_repo: Path, cmd: list[str], env: dict[str, str], allowed=()) -> dict[str, Any]:
    ut_tail = cmd[2:-2] if (cmd == _DISCOVER and not (work_repo / "tests/__init__.py").exists()) else cmd[2:]
    args = ["-c", _verification_runner(2), *ut_tail] if cmd[:2] == ["-m", "unittest"] else cmd
    popen_kw: dict[str, Any] = {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)} if os.name == "nt" else {"start_new_session": True}
    proc = subprocess.Popen([sys.executable, "-B", "-X", "utf8", *args], cwd=work_repo, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env, **popen_kw)
    try:
        out_txt, err_txt = proc.communicate(timeout=_SUBPROCESS_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        _terminate_process_tree(proc)
        return dict(status="UNDECIDED", exit_code=None, tests_run=0, reason="timeout")
    rc, unexpected = proc.returncode, []
    if cmd == _LEAN_CMD:
        status, ran = _lean_result(rc, out_txt, work_repo)
    else:
        log = err_txt or out_txt
        status, ran, skipped = _unittest_result(rc, log)
        names = _VERBOSE_SKIP_RE.findall(log)
        unexpected = [f"{mod}.{cls}.{name}" for _, name, mod, cls in names
                      if not any(k in allowed for k in (f"{mod}.{name}", f"{mod}.{cls}", f"{mod}.{cls}.{name}"))]
        if len(names) != skipped:
            unexpected.append("unidentified_skip")
        if unexpected:
            status = "INVALID_VERIFICATION"
    return dict(status=status, exit_code=rc, tests_run=ran, unexpected_skip_tests=unexpected)


def _snapshot_immutable_repo(src_repo: Path, dst_repo: Path) -> Path:
    return shutil.copytree(src_repo, dst_repo, ignore=lambda parent, names: [
        n for n in names if n in _COPY_IGNORE_NAMES or Path(parent, n) == dst_repo.parent or Path(parent, n).is_symlink() or Path(parent, n).is_junction()])


def _run_pair(immutable_repo: Path, cmd, rel, original, changed, allowed):
    result = {"command": cmd}
    for phase, data in (("baseline", original), ("mutant", changed)):
        with _temp_tree(prefix="uguard_mut_") as root:
            repo = shutil.copytree(immutable_repo, root / "repo")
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


def _is_valid_runtime_target(mid: str, rel_posix: str) -> bool:
    return (rel_posix == REQUIRED_MUTANT_TARGETS[mid]) if mid in REQUIRED_MUTANT_TARGETS else (
        rel_posix.startswith(("runtime/", "template/")) or rel_posix in ("install.py", "install.sh", "install.ps1"))


def _evaluate(immutable_repo: Path, mut, seen_ids, seen_triples, allowed):
    if not isinstance(mut, dict): return dict(status="INVALID_MUTANT", reason="malformed_spec")
    mid, domain, rel_raw = (mut.get(k) for k in ("mutant_id", "domain", "target_file"))
    old, new = mut.get("original_snippet"), mut.get("mutated_snippet")
    if not all(isinstance(s, str) and s for s in (mid, domain, rel_raw, old)) or not isinstance(new, str):
        return dict(status="INVALID_MUTANT", reason="malformed_spec")
    rel = Path(rel_raw)
    if rel.anchor or ".." in rel.parts or not _is_valid_runtime_target(mid, rel_raw.replace("\\", "/")):
        return dict(status="INVALID_MUTANT", reason="tampered_target_file" if mid in REQUIRED_MUTANT_TARGETS else "invalid_target")
    snap_root = immutable_repo.resolve()
    path = (snap_root / rel).resolve()
    if not path.is_relative_to(snap_root) or not path.is_file(): return dict(status="INVALID_MUTANT", reason="invalid_target")
    triple = path, old, new
    if mid in seen_ids or triple in seen_triples: return dict(status="INVALID_MUTANT", reason="duplicate_mutant")
    seen_ids.add(mid); seen_triples.add(triple)
    original = path.read_bytes()
    occ = original.count(old.encode())
    if occ != 1 or old == new: return dict(status="INVALID_MUTANT", reason=f"invalid_occurrences:{occ}")
    cmd = mut.get("verification_command")
    if not isinstance(cmd, list) or not cmd or not all(isinstance(s, str) and s for s in cmd):
        return dict(status="INVALID_VERIFICATION", reason="invalid_command")
    target, changed = _targeted_command(domain, cmd, mid), original.replace(old.encode(), new.encode(), 1)
    result = _run_pair(immutable_repo, target, rel, original, changed, allowed)
    return _run_pair(immutable_repo, cmd, rel, original, changed, allowed) if (result["status"] == "SURVIVED" and target != cmd) else result


def _validate_required_specs(all_mutants: list[dict[str, Any]]) -> list[str]:
    by_id: dict[str, list[dict[str, Any]]] = {}
    for m in all_mutants:
        if isinstance(m, dict) and isinstance(m.get("mutant_id"), str) and m["mutant_id"]:
            by_id.setdefault(m["mutant_id"], []).append(m)
    return [f"{rid}:missing_or_duplicate" if len(by_id.get(rid, ())) != 1 else f"{rid}:tampered_target_file"
            for rid, rtarget in REQUIRED_MUTANT_TARGETS.items() if len(by_id.get(rid, ())) != 1 or by_id[rid][0].get("target_file") != rtarget]


def _cmd_assert_zero_survivors(only: str | None = None) -> int:
    with _temp_tree(prefix="uguard_base_snap_") as snap_holder:
        immutable_repo = _snapshot_immutable_repo(REPO_ROOT, snap_holder / "repo")
        specs = json.loads((immutable_repo / MUTATION_SPECS_REL).read_bytes())
        raw_muts = specs.get("mutants") if isinstance(specs, dict) else None
        all_mutants = [m if isinstance(m, dict) else {} for m in raw_muts] if isinstance(raw_muts, list) and raw_muts else [{}]
        spec_tamper_errors = _validate_required_specs(all_mutants)
        mutants = all_mutants
        if only is not None:
            mutants = [m for m in all_mutants if not m or m.get("mutant_id") == only or str(m.get("mutant_id")).startswith(only + "-")]
        allowed, seen_ids, seen_triples = set(), set(), set()
        unexpected = _scan_unexpected_skips(immutable_repo / "tests", allowed)
        business, tools, fixtures = _count_tests_dir_lines(immutable_repo / "tests")
        results = []
        for mut in mutants:
            start = time.monotonic()
            try:
                result = _evaluate(immutable_repo, mut, seen_ids, seen_triples, allowed)
            except (OSError, shutil.Error, ValueError, subprocess.SubprocessError) as exc:
                result = dict(status="INFRA_FAILURE", reason=type(exc).__name__)
            unexpected.extend(result.get("unexpected_skip_tests", []))
            result.update({k: mut.get(k) for k in ("mutant_id", "domain", "target_file")})
            results.append(dict(result, elapsed_sec=round(time.monotonic() - start, 3)))
    for err in spec_tamper_errors:
        req_mid, _, reason = err.partition(":")
        if not any(r.get("mutant_id") == req_mid and r.get("status") == "INVALID_MUTANT" for r in results):
            results.append({"mutant_id": req_mid, "domain": None, "target_file": REQUIRED_MUTANT_TARGETS.get(req_mid),
                            "status": "INVALID_MUTANT", "reason": reason, "elapsed_sec": 0.0})
    total, counts = len(results), {status: sum(r["status"] == status for r in results) for status in (
        "INVALID_MUTANT", "UNDECIDED", "INFRA_FAILURE", "INVALID_VERIFICATION", "BASELINE_FAILED", "SURVIVED", "KILLED")}
    killed, survived = counts["KILLED"], counts["SURVIVED"]
    ok = (not spec_tamper_errors and (total == 1 if only is not None else total >= MIN_EXPECTED_MUTANTS)
          and killed == total and not unexpected and business <= MAX_BUSINESS_TEST_PY_LINES and tools <= MAX_TEST_TOOL_PY_LINES)
    print(json.dumps({
        "ok": ok, "replay": only, "total_mutants": total, "killed_count": killed, "survived_count": survived,
        "invalid_mutants": counts["INVALID_MUTANT"], "status_counts": counts, "unexpected_skips": len(unexpected),
        "mutation_survival_rate": survived / (killed + survived) if killed + survived else 1.0,
        "unexpected_skip_tests": unexpected, "total_test_py_lines": business, "max_test_py_lines": MAX_BUSINESS_TEST_PY_LINES,
        "business_test_py_lines": business, "max_business_test_py_lines": MAX_BUSINESS_TEST_PY_LINES,
        "test_tool_py_lines": tools, "max_test_tool_py_lines": MAX_TEST_TOOL_PY_LINES,
        "static_fixture_lines": fixtures, "total_tests_dir_lines": business + tools + fixtures, "mutants": results,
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
        if args.snapshot_host_before is not None: return _cmd_snapshot_host_before(args.snapshot_host_before)
        if args.verify_host_unchanged is not None: return _cmd_verify_host_unchanged(args.verify_host_unchanged)
        return _cmd_assert_zero_survivors(args.replay)
    except (OSError, SyntaxError, ValueError, TypeError, KeyError, RecursionError) as exc:
        print(json.dumps(dict(ok=False, status="INFRA_FAILURE", reason=type(exc).__name__)))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

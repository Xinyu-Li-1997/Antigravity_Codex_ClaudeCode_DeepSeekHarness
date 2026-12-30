# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""在临时副本中核对 unittest 表驱动改写前后的执行记录和原变异点。

候选模块可声明 EQUIVALENCE_CONSOLIDATED_MAP = {"T.test_table": ["T.test_a", "T.test_b"]}。
也可逐项写成 {"T.test_a": "T.test_table"}。名称限同一模块，类内声明可省略类名。
"""
import argparse, ast, base64, builtins, cmath, hashlib, importlib, importlib.machinery
import inspect, io, json, math, operator, os, re, shutil, stat, subprocess, sys, tarfile, tempfile, time, unittest
from collections import ChainMap, Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from contextlib import ExitStack, chdir, contextmanager
from functools import partial, wraps
from itertools import combinations, count, pairwise
from pathlib import Path
from textwrap import indent
from unittest import mock

SPECS = "tests/fixtures/mutation/mutation_specs.json"
SCRIPT = Path(__file__).resolve()
_HOST_PATH = type(SCRIPT)
DOMAINS = {k: f"tests/test_{k}.py" for k in ("l0_core", "l1_continuity", "l2_interop", "history", "axioms")}
DOMAINS["l3_meta"] = "tests/test_l3_meta_install.py"
IGNORE = shutil.ignore_patterns(".git", ".agents", "__pycache__", ".pytest_cache", "*.pyc", ".integration-evidence")
INDEX_KEYS = {"i", "idx", "index", "case_index"}
_prefixes = ()


def _snapshot(source: str, dest: Path) -> None:
    if Path(source).is_dir():
        def ignore(parent, names):
            excluded = set(IGNORE(parent, names))
            for name in sorted(set(names) - excluded):
                path = Path(parent, name)
                if path == dest.parent or path.is_symlink() or path.is_junction():
                    excluded.add(name)
            return excluded
        shutil.copytree(Path(source).resolve(), dest, ignore=ignore)
    else:
        archive = dest.with_suffix(".tar")
        subprocess.run(["git", "archive", "--format=tar", f"--output={archive}", source], check=True, capture_output=True, timeout=60)
        with tarfile.open(archive) as files:
            if any(m.issym() or m.islnk() for m in files): raise ValueError("archive_link")
            files.extractall(dest, filter="data")


def _environment(root: Path) -> dict[str, str]:
    keep = "SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC PATHEXT LANG LC_ALL TZ".split()
    env = {k: os.environ[k] for k in keep if k in os.environ}
    paths = [p for p in os.get_exec_path() if os.path.isabs(p)]
    elan = Path(os.environ.get("ELAN_HOME", Path.home() / ".elan"))
    if elan.is_absolute() and elan.is_dir():
        env["ELAN_HOME"] = str(elan)
        # 隔离 HOME 后优先命中固定版本的编译器，避免选中 elan 的硬链接代理。
        pinned = elan / "toolchains" / "leanprover--lean4---v4.36.0" / "bin"
        if pinned.is_dir(): paths.insert(0, str(pinned))
    env["PATH"] = os.pathsep.join(paths)
    dirs = dict(HOME="home", USERPROFILE="home", APPDATA="app", LOCALAPPDATA="local", TMP="tmp", TEMP="tmp", TMPDIR="tmp",
                CAE_HISTORY_HOME="history", UGUARD_HISTORY_STATE_DIR="history", UGUARD_AXIOM_STATE_DIR="axiom", UGUARD_RECEIPT_STATE_DIR="receipt")
    for key in ("CONFIG_HOME", "CACHE_HOME", "DATA_HOME", "STATE_HOME", "RUNTIME_DIR", "CONFIG_DIRS", "DATA_DIRS"): dirs["XDG_" + key] = key.lower()
    for k in os.environ:
        if re.fullmatch(r"UGUARD_\w+_STATE_DIR", k): dirs.setdefault(k, k)
    for k, name in dirs.items(): (root / name).mkdir(mode=0o700, exist_ok=True); env[k] = str(root / name)
    return dict(env, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PYTHONHASHSEED="0")


def _candidate_files(tests: Path):
    excluded = {tests / "run_mutation_gate.py", tests / SCRIPT.name}
    return (p for p in sorted(tests.rglob("*.py")) if p not in excluded and p.is_file())


_TOL_KW = {"msg", "places", "delta", "rtol", "atol", "rel_tol", "abs_tol"}
_CMP_OPS = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
            ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Is: operator.is_, ast.IsNot: operator.is_not,
            ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}


def _is_const_ast(node) -> bool:
    if isinstance(node, ast.Constant): return True
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)): return all(map(_is_const_ast, node.elts))
    if isinstance(node, ast.Dict): return all((k is None or _is_const_ast(k)) and _is_const_ast(v) for k, v in zip(node.keys, node.values))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub, ast.Invert, ast.Not)): return _is_const_ast(node.operand)
    if isinstance(node, ast.BinOp): return _is_const_ast(node.left) and _is_const_ast(node.right)
    return (all(map(_is_const_ast, node.values)) if isinstance(node, ast.BoolOp) else
            (isinstance(node, ast.Compare) and _is_const_ast(node.left) and all(map(_is_const_ast, node.comparators))))


_FRAME_REFS = {"locals", "vars", "dir", "eval", "exec", "super", "_getframe", "currentframe"}
_FRAME_NAMES = _FRAME_REFS | {"inspect", "sys", "f_locals", "f_globals", "f_back", "f_code"}
_SAFE_ZERO_CALLS = {"len", "list", "dict", "set", "tuple", "frozenset", "int", "str", "float", "complex", "bool", "bytes", "bytearray", "object"}
_SAFE_ATTR_CALLS = frozenset({
    "encode", "decode", "strip", "lstrip", "rstrip", "split", "rsplit", "splitlines",
    "join", "replace", "lower", "upper", "casefold", "startswith", "endswith", "find",
    "rfind", "count", "partition", "rpartition", "removeprefix", "removesuffix", "get",
    "isclose", "match", "fullmatch", "search", "findall", "sub",
    "is_relative_to", "with_name", "with_suffix", "read_text", "read_bytes",
})


def _scope_refs_frame(node: ast.AST) -> bool:
    def local_walk(cur):
        for child in ast.iter_child_nodes(cur):
            yield child
            if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                yield from local_walk(child)
    return any((isinstance(n, ast.Name) and n.id in _FRAME_REFS)
        or (isinstance(n, ast.Attribute) and n.attr in _FRAME_REFS)
        or (isinstance(n, ast.alias) and n.name in _FRAME_REFS)
        or (isinstance(n, ast.Call) and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant)
            and n.args[1].value in _FRAME_REFS)
        for n in local_walk(node))


def _unsafe_thunk_call(n: ast.Call, params: frozenset[str] = frozenset()) -> bool:
    if not isinstance(n.func, (ast.Name, ast.Attribute)):
        return True
    if (not n.args and not n.keywords) or any(isinstance(a, ast.Starred) for a in n.args) or any(k.arg is None for k in n.keywords):
        if not (isinstance(n.func, ast.Name) and n.func.id in _SAFE_ZERO_CALLS):
            return True
    if isinstance(n.func, ast.Attribute) and n.func.attr not in _SAFE_ATTR_CALLS:
        return True
    blocked = params | {"self", "cls"}
    return any(isinstance(sub, ast.Name) and sub.id in blocked for sub in ast.walk(n.func))


def _can_thunk(node: ast.AST, in_func: bool = True, *, tainted: bool = False, params: frozenset[str] = frozenset()) -> bool:
    return in_func and not tainted and not any(
        isinstance(n, (ast.Await, ast.Yield, ast.YieldFrom, ast.NamedExpr))
        or (isinstance(n, ast.Name) and n.id in _FRAME_NAMES)
        or (isinstance(n, ast.Attribute) and n.attr in _FRAME_NAMES)
        or (isinstance(n, ast.Call) and _unsafe_thunk_call(n, params))
        for n in ast.walk(node))


class _AssertInstrumentor(ast.NodeTransformer):
    changed = in_func = tainted = False
    params: frozenset[str] = frozenset()

    def _scope(self, node, in_func: bool):
        prev = self.in_func, self.tainted, self.params
        fn_params = (
            frozenset(
                a.arg
                for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs,
                          *([node.args.vararg] if node.args.vararg else []),
                          *([node.args.kwarg] if node.args.kwarg else []))
            )
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            else (frozenset({node.name}) if isinstance(node, ast.ClassDef) else frozenset())
        )
        self.in_func, self.tainted, self.params = in_func, (self.tainted or _scope_refs_frame(node)), (self.params | fn_params)
        try: return self.generic_visit(node)
        finally: self.in_func, self.tainted, self.params = prev

    visit_Module = visit_ClassDef = lambda self, n: self._scope(n, False)
    visit_FunctionDef = visit_AsyncFunctionDef = lambda self, n: self._scope(n, True)

    def visit_Assert(self, node: ast.Assert) -> ast.Assert:
        self.changed, is_const, t = True, _is_const_ast(node.test), node.test
        if isinstance(t, ast.Compare) and all(type(op) in _CMP_OPS for op in t.ops) and _can_thunk(t, self.in_func, tainted=self.tainted, params=self.params):
            ops = ast.List([ast.Constant(type(op).__name__) for op in t.ops], ast.Load())
            empty_args = ast.arguments([], [], None, [], [], None, [])
            thunks = ast.List([ast.Lambda(empty_args, e) for e in (t.left, *t.comparators)], ast.Load())
            expr = ast.Call(ast.Name("__uguard_assert_chain__", ast.Load()), [ops, thunks, ast.Constant(is_const)], [])
        else:
            call = lambda b: ast.Call(ast.Name("__uguard_assert_bool__", ast.Load()), [ast.Constant(b), ast.Constant(is_const)], [])
            expr = ast.IfExp(test=t, body=call(True), orelse=call(False))
        node.test = ast.copy_location(expr, t)
        return node


def _test_sites(tests: Path, candidate: bool):
    sites, constants = set(), defaultdict(set)

    def visit(node, owner=None):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for stmt in node.body: visit(stmt, node)
            return
        if isinstance(node, ast.Call):
            attr = node.func.attr if isinstance(node.func, ast.Attribute) else (node.func.id if isinstance(node.func, ast.Name) else "")
            if attr.startswith("assert") or attr == "isclose":
                unbound = isinstance(node.func, ast.Attribute) and bool(node.args) and isinstance(node.args[0], ast.Name) and node.args[0].id == "self"
                pos_args = node.args[1:] if unbound else node.args
                biz = [*pos_args, *(k.value for k in node.keywords if k.arg and k.arg not in _TOL_KW)]
                if biz and all(_is_const_ast(e) for e in biz):
                    constants[path].add((node.lineno, node.col_offset, node.end_lineno, node.end_col_offset))
        if candidate and owner is not None and isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "subTest":
            sites.add((path, owner.lineno))
            # 装饰过的函数以首个装饰器所在行作为 co_firstlineno。
            if owner.decorator_list: sites.add((path, owner.decorator_list[0].lineno))
        for child in ast.iter_child_nodes(node): visit(child, owner)

    for file in _candidate_files(tests):
        source, path = file.read_text(encoding="utf-8"), file.resolve()
        visit(ast.parse(source, filename=str(path)))
    return sites, constants


_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_LOOPS = (ast.For, ast.AsyncFor, ast.While)
_CONTAINERS = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)
_FACTORIES = {"list", "dict", "set", "bytearray", "defaultdict", "deque", "Counter", "copy", "loads"}
_WRITES = {"append", "extend", "insert", "pop", "remove", "clear", "update", "setdefault", "add", "discard",
           "__setitem__", "__delitem__", "appendleft", "extendleft", "popitem", "difference_update",
           "intersection_update", "symmetric_difference_update", "sort", "reverse"}


def _local_nodes(body):
    """保留语句顺序，内嵌函数和类的绑定另行处理。"""
    for node in body:
        yield node
        if not isinstance(node, (*_FUNCTIONS, ast.ClassDef, ast.Lambda)):
            yield from _local_nodes(ast.iter_child_nodes(node))


def _mutable(value, names, fresh=True):
    if isinstance(value, (ast.Name, ast.Attribute)):
        return names.get(ast.unparse(value), False)
    return fresh and (isinstance(value, _CONTAINERS) or (isinstance(value, ast.Call) and ast.unparse(value.func).split(".")[-1] in _FACTORIES))


def _bind(target, value, names, fresh):
    if isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
        if len(target.elts) == len(value.elts):
            for item, expr in zip(target.elts, value.elts, strict=True):
                _bind(item, expr, names, fresh)
    elif isinstance(target, (ast.Name, ast.Attribute)):
        names[ast.unparse(target)] = _mutable(value, names, fresh)


def _assignment(node, names, fresh=True):
    if isinstance(node, ast.Assign):
        for target in node.targets:
            _bind(target, node.value, names, fresh)
    elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
        _bind(node.target, node.value, names, fresh)


def _parameters(fn, names):
    args = fn.args
    positional = args.posonlyargs + args.args
    defaults = [None] * (len(positional) - len(args.defaults)) + args.defaults
    return {arg.arg: _mutable(value, names) for arg, value in
            zip(positional + args.kwonlyargs, defaults + args.kw_defaults, strict=True)}


def _class_state(cls, local, inherited):
    fields = {key for key, mutable in local.items() if mutable and key.isidentifier()}
    for fn in cls.body:
        if not isinstance(fn, _FUNCTIONS) or fn.name not in {"setUpClass", "setUp", "asyncSetUp"}:
            continue
        bindings = ChainMap({}, inherited)
        for node in _local_nodes(fn.body):
            _assignment(node, bindings)
        for key, mutable in bindings.maps[0].items():
            owner, _, attr = key.partition(".")
            if mutable and attr and owner in {"self", "cls", cls.name, "type(self)"}:
                fields.add(attr)
    receivers = ("self", "cls", cls.name, "type(self)", "self.__class__", "__class__")
    return {f"{obj}.{attr}": True for obj in receivers for attr in fields}


def _write_target(node):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _WRITES:
        obj = node.func.value
    elif isinstance(node, ast.AugAssign):
        obj = node.target
    elif isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)):
        obj = node.value
    else:
        return None
    while isinstance(obj, ast.Subscript):
        obj = obj.value
    return ast.unparse(obj)


def _shared_writes(scope, inherited):
    nodes = list(_local_nodes(scope.body))
    names = ChainMap({}, inherited)
    for node in nodes:
        _assignment(node, names)
        if not isinstance(node, _LOOPS):
            continue
        body = list(_local_nodes(node.body))
        if not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                   and n.func.attr == "subTest" for n in body):
            continue
        # 循环内新建容器仅属于本轮，别名仍指向原对象。clear 本身也是写入。
        shared = dict(names)
        for stmt in body:
            target = _write_target(stmt)
            if target == "os.environ" or (isinstance(stmt, ast.Call)
                                          and ast.unparse(stmt.func) in {"os.putenv", "os.unsetenv"}):
                yield stmt.lineno, "env_leak"
            elif shared.get(target):
                yield stmt.lineno, "shared_container"
            _assignment(stmt, shared, fresh=False)

    # 方法默认值在类体求值，方法体则通过实例或类名访问类属性。
    outer = names
    if isinstance(scope, ast.ClassDef):
        outer = ChainMap(_class_state(scope, names.maps[0], inherited), inherited)
    for node in nodes:
        if isinstance(node, _FUNCTIONS):
            yield from _shared_writes(node, ChainMap(_parameters(node, names), outer))
        elif isinstance(node, ast.ClassDef):
            yield from _shared_writes(node, outer)


def _scan(path: Path, issues: dict, prefix=None) -> None:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    prefix = prefix or f"tests/{path.name}"
    if "zip" in source:
        aliases = {"zip", "builtins.zip"}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "builtins":
                aliases.update(a.asname for a in node.names if a.name == "zip" and a.asname)
            elif isinstance(node, ast.Import):
                aliases.update(a.asname + ".zip" for a in node.names if a.name == "builtins" and a.asname)
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and ast.unparse(n.func) in aliases:
                if not any(k.arg == "strict" and isinstance(k.value, ast.Constant) and k.value.value is True
                           for k in n.keywords):
                    issues["zip"].append(f"{prefix}#L{n.lineno} zip_strict")
    if "subTest" in source:
        for line, reason in sorted(set(_shared_writes(tree, {}))):
            issues["isolation"].append(f"{prefix}#L{line} {reason}")


def _scan_candidate(tests, issues):
    for path in _candidate_files(tests):
        _scan(path, issues, path.relative_to(tests.parent).as_posix())


_EPOCH_KEYS = {"expires_at", "updated_at", "captured_at", "synced_at"}
_CURSOR_FP_KEYS = {"s", "f", "fp", "snap_fp", "snapshot_fp", "filter_fp"}
_TIME_FIELD = re.compile(r"""((\b(?:mtime_ns|ctime_ns|expires_at|updated_at|captured_at|synced_at))["']?\s*[:=]\s*["']?)(\d{10,19}(?:\.\d+)?)(?!\d)""")


def _cursor_payload(text):
    # JSON 对象的首字节为 {，其 URL 安全 Base64 编码以 e 开头。
    if not re.fullmatch(r"e[A-Za-z0-9_-]+={0,2}", text):
        return None
    try:
        raw = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return None  # 非游标仍按原字符串核对。


def _fingerprint(value, trace=None) -> str:
    def timestamp(number, field):
        if trace is None:
            return None
        if field in _EPOCH_KEYS:
            # 历史记录的排除缓存有效期为七天。普通字段仅匹配本用例的时间窗口。
            ttl = 7 * 86400 if field == "expires_at" else 0
            if trace.started_ns // 1_000_000_000 - 5 <= number <= time.time() + ttl:
                return "<EPOCH_SEC>"
        if type(number) is int and number in trace.mtime_values:
            return "<MTIME_NS>"
        return None

    def number_text(raw, field):
        number = float(raw) if "." in raw else int(raw)
        return timestamp(number, field) or raw

    def stable(x, field=None):
        if isinstance(x, Mapping):
            return ("dict", sorted((stable(k), stable(v, k)) for k, v in x.items()))
        if type(x) in (int, float):
            return (type(x).__name__, timestamp(x, field) or repr(x))
        if isinstance(x, (set, frozenset)):
            return (type(x).__name__, sorted(map(stable, x)))
        if isinstance(x, (list, tuple)):
            return (type(x).__name__, list(map(stable, x)))
        if isinstance(x, BaseException):
            return (type(x).__qualname__, stable(x.args, field))
        if isinstance(x, (os.PathLike, str, bytes)):
            raw = os.fspath(x)
            text = raw.decode("utf-8", "surrogateescape") if isinstance(raw, bytes) else raw
            if field == "file_id" and re.fullmatch(r"[0-9a-f]{16,64}|[0-9a-f]+:[0-9a-f]+", text):
                return (type(x).__name__, repr("<FILE_ID>"))
            cursor = _cursor_payload(text)
            if isinstance(cursor, dict):
                cursor = {k: ("<CURSOR_FP>" if k in _CURSOR_FP_KEYS and isinstance(v, str) and re.fullmatch(r"[0-9a-f]{16,64}", v) else v) for k, v in cursor.items()}
                data = json.dumps(stable(cursor), separators=(",", ":")).encode("utf-8")
                return (type(x).__name__, base64.urlsafe_b64encode(data).decode("ascii"))
            if trace is not None and trace.history_ids:
                text = re.sub(r"\b[0-9a-f]{16,32}\b", lambda m: trace.history_ids.get(m[0], m[0]), text)
            # 在 repr 转义反斜杠之前处理路径，保留临时目录的语义前缀。
            for prefix in _prefixes:
                text = text.replace(prefix, "<TMP>")
                if "\\" in prefix:
                    text = text.replace(prefix.replace("\\", "/"), "<TMP>")
            text = re.sub(r"\d{8}T\d{6}Z", "<UTC>", text)
            text = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", "<ISO_UTC>", text)
            if re.fullmatch(r"\d{10,19}(?:\.\d+)?", text):
                text = number_text(text, field)
            text = _TIME_FIELD.sub(lambda m: m[1] + number_text(m[3], m[2]), text)
            text = re.sub(r"\d{8}_\d{6}_[a-z0-9_-]+_[0-9a-f]{8}", "<RECEIPT>", text)
            text = re.sub(r"(/历史修订/[^\s/\"']+?-)[0-9a-f]{16}(?=\.md)", r"\1<REV>", text)
            text = re.sub(r"(<TMP>[/\\]+tmp[/\\]+[\w.-]*?)[a-z0-9_]{8}(?![\w-])", r"\1<RND>", text)
            return (type(x).__name__, repr(text))
        return (type(x).__name__, repr(x))
    text = repr(stable(value))
    return hashlib.sha256(re.sub(r" at 0x[\da-fA-F]+>", ">", text).encode()).hexdigest()


def _event(kind, bound, trace):
    bound.apply_defaults()
    args = dict(bound.arguments)
    if kind.startswith("assert"):
        del args[next(iter(args))]
    if kind in _MOCK_ASSERTIONS:
        # Mock 的 msg、delta 等关键字属于被模拟调用本身。
        return kind, _fingerprint(args, trace), [], {}
    forwarded = kind.startswith(("assertRaises", "assertWarns")) and args.get("args")
    if not forwarded and "kwargs" in args and isinstance(args["kwargs"], dict):
        args.update(args.pop("kwargs"))
    args.pop("msg", None)
    types = []
    if kind.startswith("assertRaises"):
        exc = args.pop("expected_exception")
        for t in exc if isinstance(exc, tuple) else (exc,):
            types.append([f"{c.__module__}.{c.__qualname__}" for c in t.__mro__])
    limits = {}
    if kind in ("assertLess", "assertLessEqual"):
        # Python 3.14 的这两个断言使用 a、b 作为形参名。
        left, right = ("a", "b") if "a" in args else ("first", "second")
        first = args.get(left)
        if (type(first) is float and type(args.get(right)) in (int, float)
                and any(abs(first - (t2 - t1)) <= 1e-9 for t1, t2 in combinations(trace.samples, 2))):
            args[left] = "<ELAPSED_SEC>"
            limits["upper_bound"] = float(args.pop(right))
        elif type(first) is int and type(args.get(right)) is int:
            limits["upper_bound"] = args.pop(right)
    if kind == "assertCountEqual":
        for seq_k in ("first", "second"):
            seq_v = args.get(seq_k)
            if not _can_iter(seq_v):
                break
            if not (isinstance(seq_v, _ATOMIC_ITERS) and not isinstance(seq_v, mock.NonCallableMock)):
                args[seq_k] = tuple(sorted(_fingerprint(it, trace) for it in seq_v))
    if "places" in args and args.get("delta") is None and args["places"] is None:
        args["places"] = 7
    for k in ("places", "delta", "rtol", "atol", "rel_tol", "abs_tol"):
        v = args.pop(k, None)
        if v is not None:
            limits[k] = v
    return kind, _fingerprint(args, trace), types, limits


@contextmanager
def _entered(cm, trace, event, pending):
    with cm as result:
        pending.remove(event[0])
        trace.append(event)
        yield result


_ATOMIC_ITERS = (str, bytes)


def _can_iter(v) -> bool:
    t = type(v)
    if (it := getattr(t, "__iter__", None)) is not None:
        return callable(it)
    return (not any("__iter__" in vars(c) and vars(c)["__iter__"] is None for c in t.__mro__)
            and callable(getattr(t, "__getitem__", None)))
_MOCK_ASSERTIONS = {k: (owner, fn) for owner in (mock.NonCallableMock, mock.AsyncMockMixin)
                    for k, fn in vars(owner).items() if k.startswith("assert_") and callable(fn)}
_NATIVE_TESTCASE = {k: v for k, v in vars(unittest.TestCase).items() if k.startswith(("assert", "fail")) or k in {
    "failureException", "subTest", "skipTest", "addCleanup", "enterContext", "run", "__call__"}}


class _Trace(unittest.TestResult):
    def __init__(self, restore, sites=(), constants=None, *, tests_root: Path | None = None):
        super().__init__()
        self.restore = restore
        self.cases, self.mapping, self.patched = {}, {}, set()
        self.case = None
        self.own_patches = {}
        self.sites = set(sites)
        self.site_lines = {line for _, line in self.sites}
        self.paths = {}
        self.constants = constants or {}
        self.fixture_skips = []
        self.unentered = []
        self.stack, self.params = [], []

        if tests_root is not None:
            resolved_tests = tests_root.resolve()
            cmp_by_name = {op.__name__: fn for op, fn in _CMP_OPS.items()}

            def _obs_chain(op_names, thunks, is_const):
                lim, left_v = ({"literal_bool": True} if is_const else {}), thunks[0]()
                for op_name, fn in zip(op_names, thunks[1:], strict=True):
                    right_v = fn()
                    if self.case is not None:
                        self.case["trace"].append((f"native_assert:{op_name}", _fingerprint({"left": left_v, "right": right_v}, self), [], dict(lim)))
                    if not cmp_by_name[op_name](left_v, right_v):
                        return False
                    left_v = right_v
                return True

            def _obs_bool(val, is_const):
                res = bool(val)
                if self.case is not None:
                    self.case["trace"].append(("native_assert", _fingerprint({"expr": res, "val": res}, self), [], {"literal_bool": True} if is_const else {}))
                return res

            for hook_name, hook_fn in (("__uguard_assert_chain__", _obs_chain), ("__uguard_assert_bool__", _obs_bool)):
                setattr(builtins, hook_name, hook_fn)
                restore.callback(delattr, builtins, hook_name)
            orig_s2c = importlib.machinery.SourceFileLoader.source_to_code

            def _instrumented_s2c(loader, data, path, *, _optimize=-1):
                try:
                    p_res = _HOST_PATH(path).resolve()
                    in_tests = p_res.is_relative_to(resolved_tests) and p_res not in {
                        resolved_tests / "run_mutation_gate.py", resolved_tests / SCRIPT.name}
                except OSError:
                    in_tests = False
                raw_b = (data.encode("utf-8") if isinstance(data, str) else bytes(data)) if in_tests else b""
                if b"assert" in raw_b:
                    inst, tree = _AssertInstrumentor(), ast.parse(data, filename=path)
                    tree = inst.visit(tree)
                    if inst.changed:
                        return compile(ast.fix_missing_locations(tree), path, "exec", dont_inherit=True, optimize=_optimize)
                return orig_s2c(loader, data, path, _optimize=_optimize)

            self._patch(importlib.machinery.SourceFileLoader, "source_to_code", _instrumented_s2c)

        if self.sites:
            def on_py_start(code, offset):
                self._record(code)
                return sys.monitoring.DISABLE

            monitor = sys.monitoring
            self.tool_id = next((tid for tid in range(6) if monitor.get_tool(tid) is None), None)
            if self.tool_id is None:
                raise RuntimeError("no_free_monitoring_tool_id")
            monitor.use_tool_id(self.tool_id, "test_equivalence")
            restore.callback(monitor.free_tool_id, self.tool_id)
            monitor.register_callback(self.tool_id, monitor.events.PY_START, on_py_start)
            restore.callback(monitor.set_events, self.tool_id, 0)

        def record_stat(result, _):
            if isinstance(result, os.stat_result):
                for stamp in (result.st_mtime_ns, result.st_ctime_ns):
                    if type(stamp) is int and stamp >= self.started_ns - 5_000_000_000:
                        self.mtime_values.update((stamp, stamp // 1_000, stamp // 1_000_000_000))

        def record_patch(_, args):
            patch = args[0]
            if patch.in_dict is os.environ:
                before, applied = patch._original, dict(os.environ)
                changed = sorted(k for k in before.keys() | applied.keys() if before.get(k) != applied.get(k))
                self.env_patches[patch] = {k: (before.get(k), applied.get(k)) for k in changed}

        def undo_patch(_, args):
            self.env_patches.pop(args[0], None)

        for owner in (Path, os):
            for name in ("stat", "lstat", *(["fstat"] if owner is os else [])):
                self._watch(owner, name, record_stat)
        for name in ("monotonic", "perf_counter"):
            self._watch(time, name, lambda value, _: self.samples.append(value))
        self._watch(mock._patch_dict, "_patch_dict", record_patch)
        self._watch(mock._patch_dict, "_unpatch_dict", undo_patch)
        for module in (math, cmath):
            self._patch(module, "isclose", self._wrap(f"{module.__name__}.isclose", module.isclose))
        # 先包装原生断言，导入时绑定的别名与测试执行时使用同一个对象。
        for key, fn in _NATIVE_TESTCASE.items():
            if key.startswith("assert") and vars(unittest.TestCase).get(key) is fn:
                self._patch(unittest.TestCase, key, self._wrap(key, fn))
        for key, (owner, fn) in _MOCK_ASSERTIONS.items():
            self._patch(owner, key, self._wrap(key, fn))
        original = unittest.TestCase.subTest

        @contextmanager
        def subtest(test, *a, **kw):
            if self.case is None:
                with original(test, *a, **kw) as context:
                    yield context
                return
            entry_env = dict(os.environ)
            # 越过 contextlib.__enter__，按同一嵌套层的 with 指令比较相邻轮次。
            caller = sys._getframe(2)
            site = caller.f_code, caller.f_lasti, len(self.stack)
            # 只还原当轮仍在作用域内的补丁，不抹掉前轮的环境快照。
            outside = entry_env.copy()
            for changes in reversed(self.env_patches.values()):
                for key, (before, applied) in changes.items():
                    if outside.get(key) != applied:
                        continue
                    if before is None:
                        outside.pop(key, None)
                    else:
                        outside[key] = before
            self.case["leak"] |= self.entry_envs.get(site, outside) != outside
            self.entry_envs[site] = outside
            named = {k: v if k in INDEX_KEYS and type(v) is int else _fingerprint(v, self)
                     for k, v in kw.items() if k != "msg"}
            self.stack.append(_fingerprint((a, kw), self))
            self.params.append(named)
            params = _fingerprint(self.stack)
            start = len(self.case["trace"])
            try:
                with original(test, *a, **kw) as context:
                    yield context
            finally:
                self.case["leak"] |= dict(os.environ) != entry_env
                self.case["rows"].append((params, self.case["trace"][start:], self.params.copy()))
                self.params.pop()
                self.stack.pop()
        self._patch(unittest.TestCase, "subTest", subtest)

    def _patch(self, owner, name, value):
        self.own_patches[owner, name] = value
        self.restore.callback(setattr, owner, name, getattr(owner, name))
        setattr(owner, name, value)

    def _watch(self, owner, name, record):
        fn = getattr(owner, name)

        @wraps(fn)
        def observe(*a, **kw):
            value = fn(*a, **kw)
            if self.case is not None:
                record(value, a)
            return value

        self._patch(owner, name, observe)

    def watch_history(self, history):
        # 只记录本次初始化生成的设备后缀和库标识，原函数与断言始终使用真实值。
        sources = {history._enable.__code__, history.store.enroll.__code__}
        if sched := sys.modules.get("runtime.history.history_schedule"):
            sources.add(sched._windows.__code__)

        def record_id(value, _):
            if sys._getframe(2).f_code in sources:
                self.history_ids[value] = f"<ID:{len(value)}:{len(self.history_ids)}>"

        def record_project(value, parts):
            # 未登记项目的编号取决于设备、环境和路径，三项均保留在指纹中。
            if (len(parts) == 3 and isinstance(parts[0], str)
                    and parts[0].rpartition("-")[2] in self.history_ids):
                self.history_ids[value] = f"<CASE:{_fingerprint(parts, self)}>"

        self._watch(history.secrets, "token_hex", record_id)
        for owner in dict.fromkeys((history.store, getattr(history, "sanitize", history.store))):
            if hasattr(owner, "digest"):
                self._watch(owner, "digest", record_project)
        if sched := sys.modules.get("runtime.history.history_schedule"):
            self._watch(sched, "_identity", lambda val, _: self.history_ids.setdefault(
                val[0].removeprefix("cae-history-"), "<SCHED_HOME>"))

    def _record(self, code):
        if code.co_firstlineno in self.site_lines and not code.co_filename.startswith("<"):
            filename = code.co_filename
            if filename not in self.paths:
                self.paths[filename] = _HOST_PATH(filename).resolve()
            self.called.add((self.paths[filename], code.co_firstlineno))

    def _wrap(self, kind, original):
        sig = inspect.signature(original)
        context = kind.startswith("assertRaises") or kind in (
            "assertWarns", "assertWarnsRegex", "assertLogs", "assertNoLogs")

        @wraps(original)
        def observe(*a, **kw):
            caller = sys._getframe(1)
            if self.case is None or (kind.startswith("assert") and
                                     caller.f_globals.get("__name__") in {"unittest.case", "unittest.mock"}):
                return original(*a, **kw)
            def _mark_const(ev):
                if self.constants:
                    sites = self.constants.get(_HOST_PATH(caller.f_code.co_filename).resolve())
                    if sites:
                        pos = inspect.getframeinfo(caller, context=0).positions
                        if (pos.lineno, pos.col_offset, pos.end_lineno, pos.end_col_offset) in sites:
                            ev[3]["literal_bool"] = True
                return ev

            if kind in ("math.isclose", "cmath.isclose"):
                res = bool(original(*a, **kw))
                self.case["trace"].append(_mark_const(_event(f"{kind}:{res}", sig.bind(*a, **kw), self)))
                return res
            bound = sig.bind(*a, **kw)
            if kind == "assertCountEqual":
                cb = sig.bind(*a, **kw)
                for k in ("first", "second"):
                    v = bound.arguments.get(k)
                    if not _can_iter(v):
                        break
                    if not (isinstance(v, _ATOMIC_ITERS) and not isinstance(v, mock.NonCallableMock)):
                        bound.arguments[k] = cb.arguments[k] = [x for x in v]
                a, kw = cb.args, cb.kwargs
            event = _mark_const(_event(kind, bound, self))
            if not context:
                self.case["trace"].append(event)
                return original(*a, **kw)
            result = original(*a, **kw)
            if result is not None:
                self.pending.append(kind)
                return _entered(result, self.case["trace"], event, self.pending)
            self.case["trace"].append(event)
        return observe

    def declarations(self, owner, prefix=""):
        def name(x):
            if isinstance(x, tuple):
                x = ".".join(s.__name__ if isinstance(s, type) else s for s in x)
            return ".".join(x.split(".")[-2:]) if "." in x else prefix + x

        for key, val in vars(owner).get("EQUIVALENCE_CONSOLIDATED_MAP", {}).items():
            pair = isinstance(val, tuple) and len(val) == 2 and isinstance(key, tuple)
            pairs = [(v, key) for v in val] if isinstance(val, (list, tuple)) and not pair else [(key, val)]
            for old, new in pairs:
                if name(old) in self.mapping:
                    raise ValueError("duplicate_mapping")
                self.mapping[name(old)] = name(new)

    def check_dispatch(self, suite):
        # 这两个入口被替换后，套件可能完全不会调用 startTest。
        for test in suite:
            if isinstance(test, unittest.TestSuite):
                self.check_dispatch(test)
            elif isinstance(test, unittest.TestCase):
                self._check_testcase(test, dispatch_only=True)

    def _check_testcase(self, test, *, dispatch_only=False):
        tc = unittest.TestCase
        for cls in type(test).__mro__:
            attrs = vars(cls)
            keys = _NATIVE_TESTCASE if cls is tc else attrs
            for k in (("run", "__call__") if dispatch_only else keys):
                if dispatch_only and k not in keys:
                    continue
                if k not in _NATIVE_TESTCASE and not (k.startswith(("assert", "fail")) and hasattr(tc, k)):
                    continue
                expected = self.own_patches.get((tc, k), _NATIVE_TESTCASE.get(k))
                if expected is None or attrs.get(k) is not expected:
                    self.unentered.append(f"{test.id()} tampered_testcase {cls.__name__}.{k}")

    def startTest(self, test):
        super().startTest(test)
        self.started_ns = time.time_ns()
        self.mtime_values: set[int] = set()
        self.samples: list[float] = []
        self.history_ids = {}
        self.base_env = dict(os.environ)
        self.entry_envs, self.env_patches = {}, {}
        self.current_test = test
        name = f"{type(test).__name__}.{test._testMethodName}"
        self.case = self.cases.setdefault(name, dict(runs=0, skips=[], rows=[], trace=[], leak=False, empty=False))
        self.case["runs"] += 1
        self.pending = []
        self._check_testcase(test)
        for cls in type(test).__mro__:
            if cls not in self.patched:
                self.patched.add(cls)
                self.declarations(cls, cls.__name__ + ".")
                for key, fn in vars(cls).items():
                    if (key.startswith("assert") and key not in _NATIVE_TESTCASE and inspect.isfunction(fn)
                            and fn not in self.own_patches.values()):
                        self._patch(cls, key, self._wrap(key, fn))
        if self.sites:
            self.called = set()
            self.row_start = len(self.case["rows"])
            method = inspect.unwrap(getattr(test, test._testMethodName, None))
            if hasattr(method, "__code__"):
                self._record(method.__code__)
            sys.monitoring.restart_events()
            sys.monitoring.set_events(self.tool_id, sys.monitoring.events.PY_START)

    def stopTest(self, test):
        self._check_testcase(test)
        if self.sites:
            sys.monitoring.set_events(self.tool_id, 0)
            if ("" not in self.case["skips"] and len(self.case["rows"]) == self.row_start
                    and not self.called.isdisjoint(self.sites)):
                self.case["empty"] = True
        self.case["leak"] |= dict(os.environ) != self.base_env
        if self.pending:
            self.unentered.append(f"{test.id()} unentered_context {self.pending}")
        self.case = self.current_test = None
        super().stopTest(test)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        if self.case is None:
            self.fixture_skips.append(f"{test.id()} fixture_skip")
        elif self.stack or test is not self.current_test:
            self.case["skips"].append(_fingerprint(self.stack or test.id()))
        else:
            self.case["skips"].append("")


def _collect(root, module, candidate):
    global _prefixes
    base_p = str(root.parent)
    posix_p = root.parent.as_posix()
    raw_p = {base_p, posix_p, repr(base_p)[1:-1], repr(repr(base_p))[2:-2]}
    if len(posix_p) >= 2 and posix_p[1] == ":":
        raw_p.add(f"/mnt/{posix_p[0].lower()}{posix_p[2:]}")
    raw_p.update(p.lower() for p in list(raw_p))
    _prefixes = tuple(sorted(raw_p, key=len, reverse=True))
    package = "tests." if (root / "tests" / "__init__.py").is_file() else ""
    # 导入测试模块前包装，确保 from math import isclose 等别名也能记录。
    with ExitStack() as restore:
        result = _Trace(restore, *_test_sites(root / "tests", candidate), tests_root=root / "tests")
        target = importlib.import_module(package + Path(module).stem)
        if history := sys.modules.get("runtime.history.history_core"):
            result.watch_history(history)
        suite = unittest.defaultTestLoader.loadTestsFromModule(target)
        result.declarations(target)
        result.check_dispatch(suite)
        if not result.unentered:
            suite.run(result)
    # 夹具错误已由 TestResult.addError 收录，保留其完整模块名或类名。
    failed = [t.id().split(" ", 1)[0] if isinstance(t, unittest.TestCase) else f"{t.id()} fixture_error"
              for t, _ in result.failures + result.errors + result.expectedFailures]
    failed.extend(result.fixture_skips)
    failed.extend(dict.fromkeys(result.unentered))
    return dict(cases=result.cases, mapping=result.mapping, failed=failed, tests=result.testsRun,
                skips=len(result.skipped), assertions=sum(len(c["trace"]) for c in result.cases.values()),
                subtests=sum(len(c["rows"]) for c in result.cases.values()),
                rc=int(not result.wasSuccessful() or bool(failed)))


def _module_line_budgets(mod_path: Path) -> tuple[int, dict[str, tuple[str, int]]]:
    source = mod_path.read_text(encoding="utf-8")
    real_lines, tree = len(source.splitlines()), ast.parse(source)
    paths = set()
    for node in tree.body:
        if isinstance(node, ast.Import) and any(a.name == "pathlib" and not a.asname for a in node.names):
            paths.add("pathlib.Path")
        if (isinstance(node, ast.ImportFrom) and not node.level and node.module == "pathlib"
                and any(a.name == "Path" and not a.asname for a in node.names)):
            paths.add("Path")

    def bindings(body):
        names, todo = Counter(), list(body)
        while todo:
            node = todo.pop()
            match node:
                case ast.ClassDef() | ast.FunctionDef() | ast.AsyncFunctionDef():
                    names[node.name] += 1
                case ast.alias():
                    names[node.asname or node.name.partition(".")[0]] += 1
                case ast.Name(ctx=ast.Store()):
                    names[node.id] += 1
                case ast.comprehension():
                    todo.extend([node.iter, *node.ifs])
                case ast.Lambda():
                    continue
                case _:
                    if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
                        names[node.name] += 1
                    if isinstance(node, ast.MatchMapping) and node.rest:
                        names[node.rest] += 1
                    todo.extend(ast.iter_child_nodes(node))
        return names

    def line_count(src):
        return ast.Call(ast.Name("len"), [ast.Call(ast.Attribute(src, "splitlines"))])

    reads = [ast.parse(f"{p}(__file__).read_text({arg})", mode="eval").body
             for p in sorted(paths) for arg in ("", "'utf-8'", "encoding='utf-8'")]
    inline = [line_count(r) for r in reads]

    def budget(body):
        if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                and type(body[0].value.value) is str):
            body = body[1:]
        # 每一步只接受紧邻的赋值或断言，不跳过任何语句。
        expected, src = inline, None
        for i, stmt in enumerate(body[:3]):
            match stmt:
                case ast.Assign(targets=[ast.Name(id=s)], value=v) if i == 0 and any(ast.compare(v, r) for r in reads):
                    src, expected = s, [line_count(ast.Name(s))]
                case ast.Assign(targets=[ast.Name(id=n)], value=v) if i == 1 and n != src and ast.compare(v, expected[0]):
                    expected = [ast.Name(n)]
                case ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id="self"), attr=kind),
                                             args=[v, ast.Constant(value=cap), *_])) if (
                        kind in ("assertLess", "assertLessEqual") and type(cap) is int
                        and any(ast.compare(v, arg) for arg in expected)):
                    return kind, cap
                case _:
                    return None

    budgets = {}
    if paths:
        names = bindings(tree.body)
        for cls in tree.body:
            if not isinstance(cls, ast.ClassDef) or cls.decorator_list or names[cls.name] != 1:
                continue
            members = bindings(cls.body)
            for fn in cls.body:
                if (isinstance(fn, ast.FunctionDef) and fn.name.startswith("test_") and not fn.decorator_list
                        and members[fn.name] == 1 and (pair := budget(fn.body))):
                    budgets[f"{cls.name}.{fn.name}"] = pair
    return real_lines, budgets


def _worker(module: str, candidate: bool) -> int:
    root = Path.cwd()
    # 仅在独立子进程中复用同槽位的临时名序列，内层临时路径也会参与清单哈希。
    names = (f"{i:08x}" for i in count())
    sys.path[:0] = [str(root), str(root / "tests")]
    with mock.patch.object(tempfile, "_get_candidate_names", lambda: names):
        data = _collect(root, module, candidate)
    rc = data.pop("rc")
    (root.parent / "trace.json").write_text(json.dumps(data), encoding="utf-8")
    return rc


def _plain_abs(p: Path) -> Path:
    s = str(p)
    return Path("\\\\" + s[8:] if s.startswith("\\\\?\\UNC\\") else (s[4:] if s.startswith("\\\\?\\") else s)).absolute()


def _cleanup_dir(path: Path) -> None:
    """只清理调用方创建的临时树。遇到只读文件或无权限目录时仅在临时根目录内恢复访问权限，不跟随链接。"""
    root_clean = _plain_abs(path)
    if os.name == "nt" and not str(path).startswith("\\\\?\\"):
        raw = str(root_clean)
        path = Path("\\\\?\\UNC\\" + raw[2:] if raw.startswith("\\\\") else "\\\\?\\" + raw)

    def _fix_mode(node: Path, *, recursive: bool = True) -> None:
        if not _plain_abs(node).is_relative_to(root_clean):
            return
        try:
            st = os.lstat(node)
        except OSError:
            return
        if stat.S_ISLNK(st.st_mode) or (hasattr(node, "is_junction") and node.is_junction()):
            return
        is_dir = stat.S_ISDIR(st.st_mode)
        try:
            os.chmod(node, st.st_mode | stat.S_IRUSR | stat.S_IWUSR | (stat.S_IXUSR if is_dir else 0))
            children = list(node.iterdir()) if (is_dir and recursive) else ()
        except OSError:
            return
        for child in children:
            _fix_mode(child)

    def _onexc(func, failed_path, _exc):
        target_p = Path(failed_path)
        if _plain_abs(target_p) != root_clean:
            _fix_mode(target_p.parent, recursive=False)
        _fix_mode(target_p, recursive=False)
        func(failed_path)

    for attempt in range(12):
        try:
            if not os.path.lexists(path):
                return
            if attempt:
                _fix_mode(path)
            shutil.rmtree(path, onexc=_onexc)
            return
        except OSError:
            if attempt == 11:
                raise
            _fix_mode(path)
            time.sleep(0.05 if attempt < 3 else 0.25)


@contextmanager
def _temp_tree(*, prefix="eq_", **kwargs):
    root = Path(tempfile.mkdtemp(prefix=prefix, **kwargs))
    try:
        yield root
    finally:
        _cleanup_dir(root)


def _run(snapshot, module, *, candidate=False):
    # 两份快照共享临时父目录。逐次重建同一路径，使写入配置的绝对路径及其哈希一致。
    work_root = snapshot.parent
    slot = work_root / "run_slot"
    slot.mkdir(mode=0o700)
    try:
        repo = shutil.copytree(snapshot, slot / "repo")
        command = [sys.executable, "-s", "-P", "-B", "-X", "utf8", SCRIPT, "--worker", module]
        if candidate:
            command.append("--candidate")
        proc = subprocess.run(command, cwd=repo, env=_environment(slot), capture_output=True, timeout=480)
        record = slot / "trace.json"
        if not record.exists():
            raise ValueError(f"{snapshot.name} {module} worker_failed rc={proc.returncode}")
        return dict(json.loads(record.read_bytes()), rc=proc.returncode)
    finally:
        _cleanup_dir(slot)


def _covers(old, new, compatible):
    """按出现次数一一配对。若一条强断言同时满足多条弱断言，允许改配。"""
    if len(old) > len(new):
        return False
    if old == new[:len(old)]:
        return True
    matched = {}

    def take(i, seen):
        for j, item in enumerate(new):
            if j in seen or not compatible(old[i], item):
                continue
            seen.add(j)
            if j not in matched or take(matched[j], seen):
                matched[j] = i
                return True
        return False

    return all(take(i, set()) for i in range(len(old)))


def _stronger(a, b):
    if a[:2] != b[:2] or a[3].keys() != b[3].keys():
        return False
    allowed = {chain[0] for chain in a[2]}
    larger_is_stricter = ({"delta"} if a[0] in ("assertNotAlmostEqual", "assertNotAlmostEquals")
                          else ({"rel_tol", "abs_tol"} if a[0].endswith(":False") else {"places"}))
    return all(allowed.intersection(chain) for chain in b[2]) and all(
        b[3][k] >= value if k in larger_is_stricter else b[3][k] <= value for k, value in a[3].items())


def _row_covers(a, b):
    return a[0] == b[0] and _covers(a[1], b[1], _stronger)


def _duplicate_vector(rows):
    # 按嵌套层分别判断序号，只统计本层进入的次数，避免重复计算继承的参数。
    series = defaultdict(list)
    for _, _, layers in rows:
        for key, value in layers[-1].items():
            if key in INDEX_KEYS:
                series[_fingerprint(layers[:-1]), key].append(value)
    indices = set()
    for key, values in series.items():
        if len(values) < 2 or not all(type(v) is int for v in values):
            continue
        if any(a == b for a, b in pairwise(values)):
            return True
        if (any(b == a + 1 for a, b in pairwise(values))
                and all(b == a + 1 or (b in (0, 1) and a >= 1) for a, b in pairwise(values))):
            indices.add(key)
    seen = set()
    for _, trace, layers in rows:
        named = tuple((depth, key, value) for depth, layer in enumerate(layers)
                      for key, value in sorted(layer.items()))
        filtered = tuple(item for item in named if (_fingerprint(layers[:item[0]]), item[1]) not in indices)
        if not filtered and not trace:
            continue
        signature = json.dumps(trace, sort_keys=True)
        if (filtered, signature) in seen:
            return True
        seen.add((filtered, signature))
    return False


def _pass_cap(kind, cap):
    return cap if kind == "assertLessEqual" else cap - 1


def _compare(module, left, right, issues, added, base, cand, snapshot):
    base_lines, base_budgets = base
    cand_lines, cand_budgets = cand
    old, new = left["cases"], right["cases"]
    for label, data in (("base", left), ("candidate", right)):
        if data["rc"] or data["failed"]:
            issues["cases"].append(f"{module} {label} test_failure {data['failed']}")
        if (data["tests"] <= sum(c["skips"].count("") for c in data["cases"].values())
                or (data["tests"] > 0 and data["skips"] >= data["tests"] and data["assertions"] == 0)):
            issues["cases"].append(f"{module} {label} zero_execution")
    groups = defaultdict(list)
    for name in old:
        dest = name if name in new else right["mapping"].get(name)
        if dest not in new:
            issues["cases"].append(f"{module}::{name} missing_test")
        else:
            groups[dest].append(name)
    for name, case in new.items():
        key = f"{module}::{name}"
        if name not in old:
            added.append(key)
        group = [old[src] for src in groups[name]]
        budgets = [base_budgets[src] for src in groups[name] if src in base_budgets]
        bad_budget = False
        if len(budgets) == 1:
            kind, old_cap = budgets[0]
            cand_kind, cap = cand_budgets.get(name, (None, old_cap))
            _, a, *_ = inspect.signature(getattr(unittest.TestCase, kind)).parameters

            def event(lines, bound):
                return kind, _fingerprint({a: lines}), [], {"upper_bound": bound}

            # JSON 将事件元组转成列表。只从归并组中移除一次匹配，保留其余断言及子测试。
            expected = event(base_lines, old_cap)
            match = next(((i, j) for i, c in enumerate(group) for j, ev in enumerate(c["trace"])
                          if tuple(ev) == expected), None)
            after = case["trace"]
            if (cand_kind == kind and cand_lines <= _pass_cap(kind, cap) <= _pass_cap(kind, old_cap)
                    and match and after and tuple(after[0]) == event(cand_lines, cap)
                    and _probe_line_budget(snapshot, module, name, kind, cap, cand_lines)):
                i, j = match
                before = group[i]["trace"]
                group[i] = dict(group[i], trace=before[:j] + before[j + 1:])
                case = dict(case, trace=after[1:])
            else:
                bad_budget = True
        rows = case["rows"]
        # 多合一时每个旧场景须有独立执行位置，内层 subTest 不能充当额外的外层场景。
        def executions(c):
            outer = sum(len(layers) == 1 for _, _, layers in c["rows"]) if len(group) > 1 else 0
            return max(c["runs"], outer)

        missing_run = executions(case) < sum(map(executions, group))
        if len(group) > 1 and case["runs"] < sum(c["runs"] for c in group):
            # 归并为表格时，原来独立执行的断言也必须在各自的行内一起出现。
            required = [(p, t) for c in group for p, t, layers in c["rows"] if len(layers) == 1]
            required.extend((None, c["trace"]) for c in group if not c["rows"] and c["runs"] == 1)
            outer = [(p, t) for p, t, layers in rows if len(layers) == 1]
            missing_run |= not _covers(required, outer, lambda a, b: (
                (a[0] is None or a[0] == b[0]) and _covers(a[1], b[1], _stronger)
            ))
        if missing_run: issues["cases"].append(f"{key} missing_execution")
        if Counter(case["skips"]) - Counter(s for c in group for s in c["skips"]): issues["cases"].append(f"{key} added_skip")
        if case["empty"]: issues["cases"].append(f"{key} empty_subtest_table")
        if _duplicate_vector(rows): issues["cases"].append(f"{key} duplicate_vector")
        if case["leak"]: issues["isolation"].append(f"{key} env_leak")
        if not _covers([r for c in group for r in c["rows"]], rows, _row_covers): issues["cases"].append(f"{key} subtest_mismatch")
        before, after = [a for c in group for a in c["trace"]], case["trace"]
        missing = Counter(a[0] for a in before) - Counter(a[0] for a in after)
        if missing: issues["assertions"].append(f"{key} assertion_count {dict(missing)}")
        if bad_budget or (not missing and not _covers(before, after, _stronger)): issues["assertions"].append(f"{key} assertion_changed")


def _target(spec, modules=None):
    command = spec.get("verification_command", ())
    for arg in command:
        m = re.fullmatch(r"(?:tests[/\\.])?(test_\w+)(?:\.py)?((?:\.\w+)*)", arg)
        if m:
            module = f"tests/{m[1]}.py"
            if modules is None or module in modules:
                return module, f"tests.{m[1]}{m[2]}"
    domain = spec.get("domain")
    module = DOMAINS.get(domain)
    if module is None and domain and "discover" in command:
        module = f"tests/test_{domain}.py"
    return module, module


# 标准汇总把跳过的子测试与方法混计。另记实际执行过的子测试。
class _VerificationResult(unittest.TextTestResult):
    executed = False

    def addSuccess(self, test):
        super().addSuccess(test)
        self.executed = True

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is None:
            self.executed = True

    def stopTestRun(self):
        if not self.executed:
            self.stream.writeln("ZERO_EXECUTED")
        elif len(self.skipped) >= self.testsRun:
            self.stream.writeln("EXECUTED_WITH_SKIPS")
        super().stopTestRun()


def _verification_runner(verbosity=0):
    return ("import os, sys, unittest\nif not sys.flags.isolated: sys.path[0] = os.getcwd()\n" + inspect.getsource(_VerificationResult)
            + f"\nunittest.main(module=None, testRunner=unittest.TextTestRunner(resultclass=_VerificationResult, verbosity={verbosity}))")


def _run_unittest(repo, selector):
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", _verification_runner(), selector], cwd=repo, env=_environment(repo.parent), capture_output=True, timeout=480)
    return proc.returncode, proc.stderr


def _run_budget_unittest(repo, selector):
    import venv
    # -I 不搜索工作目录。仅向临时解释器的搜索路径加入这份副本。
    builder = venv.EnvBuilder(symlinks=(os.name != "nt"))
    ctx = builder.ensure_directories(str(repo.parent / "venv"))
    builder.create_configuration(ctx); builder.setup_python(ctx)
    Path(ctx.lib_path, "snapshot.pth").write_text(f"{repo}\n{repo / 'tests'}\n", encoding="utf-8")
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", "-c", _verification_runner(), selector]
    if os.name != "nt": cmd[0] = ctx.env_exec_cmd  # POSIX 通过 argv[0] 定位 pyvenv.cfg。
    proc = subprocess.run(cmd, executable=ctx.env_exec_cmd, cwd=repo, env=_environment(repo.parent), capture_output=True, timeout=480)
    return proc.returncode, proc.stderr


def _unittest_result(rc, log):
    """只认 unittest 末尾汇总。进程退出、加载异常、全跳过都不能证明断言失败。"""
    text = log.decode("utf-8", "replace") if isinstance(log, bytes) else log
    runs = re.findall(r"(?m)^Ran (\d+) tests?\b", text)
    ran = int(runs[-1]) if runs else 0
    summary = re.search(r"(?m)^(OK|FAILED)(?: \(([^()\n]*)\))?\s*\Z", text)
    counts = dict(re.findall(r"([\w ]+?)=(\d+)", summary[2] or "")) if summary else {}
    counts = {k.strip(): int(v) for k, v in counts.items()}
    skipped = counts.get("skipped", 0)
    if rc in (2, 5) or (runs and ran == 0):
        status = "INVALID_VERIFICATION"
    elif not summary or not runs or counts.get("errors") or re.search(
            r"(?m)^(?:SyntaxError|IndentationError|TabError|ImportError|ModuleNotFoundError):", text):
        status = "INFRA_FAILURE"
    elif (not counts.get("failures") and ("ZERO_EXECUTED" in text.splitlines()
          or (skipped >= ran and "EXECUTED_WITH_SKIPS" not in text.splitlines()))):
        status = "INVALID_VERIFICATION"
    elif rc == 0 and summary[1] == "OK" and not counts.get("failures"):
        status = "SURVIVED"
    elif rc == 1 and summary[1] == "FAILED" and counts.get("failures") and not counts.get("unexpected successes"):
        status = "KILLED"
    else:
        status = "INFRA_FAILURE"
    return status, ran, skipped


def _probe_line_budget(snapshot: Path, rel: str, method_key: str, kind: str, cap: int, cand_lines: int,
                       *, subprocess_runner=True) -> bool:
    limit = _pass_cap(kind, cap)
    if kind not in ("assertLess", "assertLessEqual") or cand_lines > limit:
        return False
    package = "tests." if (snapshot / "tests" / "__init__.py").is_file() else ""
    selector = f"{package}{Path(rel).stem}.{method_key}"
    runner = _run_budget_unittest if subprocess_runner else _fixture_unittest
    for lines in (limit, limit + 1):
        with _temp_tree(dir=snapshot.parent) as root:
            repo = shutil.copytree(snapshot, root / "repo")
            path = repo / rel
            if not path.resolve().is_relative_to(repo.resolve()) or not path.is_file():
                return False
            data = path.read_bytes()
            if len(data.decode("utf-8").splitlines()) != cand_lines:
                return False
            with path.open("ab") as stream:
                if data and not data.endswith(b"\n"):
                    stream.write(b"\n")
                stream.write(b"# budget-pad\n" * (lines - cand_lines))
            rc, log = runner(repo, selector)
            status, ran, skipped = _unittest_result(rc, log)
            expected = "SURVIVED" if lines == limit else "KILLED"
            if status != expected or ran != 1 or skipped or (lines > limit and b"FAILED (failures=1)" not in log):
                return False
    return True


def _probe(snapshot, selector, mutation=None, *, runner=_run_unittest):
    with _temp_tree(dir=snapshot.parent) as root:
        repo = shutil.copytree(snapshot, root / "repo")
        if mutation:
            target = repo / mutation["target_file"]
            if not target.resolve().is_relative_to(repo.resolve()) or not target.is_file():
                return None, False
            code = target.read_bytes()
            old, new = (mutation[k].encode() for k in ("original_snippet", "mutated_snippet"))
            if not old or old == new or code.count(old) != 1:
                return None, False
            target.write_bytes(code.replace(old, new, 1))
        rc, log = runner(repo, selector)
        status, _, _ = _unittest_result(rc, log)
        return rc, status in {"SURVIVED", "KILLED"}


def _same_snippets(base, spec, cand, *, candidate):
    base_file = (base / spec["target_file"]).resolve()
    if not base_file.is_relative_to(base.resolve()) or not base_file.is_file():
        return False
    base_orig, base_mut = spec.get("original_snippet"), spec.get("mutated_snippet")
    cand_orig, cand_mut = cand.get("original_snippet"), cand.get("mutated_snippet")
    if not isinstance(base_orig, str) or not base_orig or not isinstance(base_mut, str):
        return False
    original = base_file.read_bytes()
    occurrences = original.count(base_orig.encode())
    if occurrences == 1:
        return (base_orig, base_mut) == (cand_orig, cand_mut)
    if occurrences >= 2:
        return False

    # 漂移只允许更换上下文，变异行的位置、内容和末尾 LF 必须相同。
    parts = base_orig, base_mut, cand_orig, cand_mut
    non_lf = frozenset("\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")
    if (any(not isinstance(s, str) or not s or not non_lf.isdisjoint(s) for s in parts)
            or len({s.endswith("\n") for s in parts}) != 1):
        return False
    bo, bm, co, cm = (s.removesuffix("\n").split("\n") for s in parts)
    if not len(bo) == len(bm) == len(co) == len(cm) >= 2:
        return False

    def changes(a, b):
        return [(i, x, y) for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]

    edits = changes(bo, bm)
    if not edits or edits != changes(co, cm):
        return False
    lo, hi = edits[0][0], edits[-1][0] + 1
    while lo and bo[lo - 1] == co[lo - 1]:
        lo -= 1
    while hi < len(bo) and bo[hi] == co[hi]:
        hi += 1
    if hi - lo < 2 or bo[lo:hi] != co[lo:hi]:
        return False

    cand_file = (candidate / cand["target_file"]).resolve()
    if not cand_file.is_relative_to(candidate.resolve()) or not cand_file.is_file():
        return False
    code, before, after = cand_file.read_bytes(), cand_orig.encode(), cand_mut.encode()
    if original != code:
        return False
    pos = code.find(before)
    end = pos + len(before)
    if (code.count(before) != 1 or pos > 0 and code[pos - 1:pos] != b"\n"
            or end < len(code) and not before.endswith(b"\n") and code[end:end + 1] != b"\n"):
        return False
    replaced = code.replace(before, after, 1)
    if replaced.count(b"\n") != code.count(b"\n"):
        return False

    anchor = b"\n" + "\n".join(bo[lo:hi]).encode("utf-8") + b"\n"

    def anchor_line(data):
        # 补齐 LF 行界，用首末位置排除重叠匹配。
        framed = b"\n" + data.removesuffix(b"\n") + b"\n"
        start = framed.find(anchor)
        if start >= 0 and start == framed.rfind(anchor):
            return data.count(b"\n", 0, start) + 1

    # 字节完全相等，两端共用唯一的定位行号和同一棵语法树。
    first = code.count(b"\n", 0, pos) + 1
    if anchor_line(original) != first + lo:
        return False
    if not spec["target_file"].endswith(".py"):
        return True

    def scopes(data):
        return sorted((n for n in ast.walk(ast.parse(data))
                       if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))),
                      key=lambda n: (n.lineno, n.col_offset))

    def scope_chain(nodes, line):
        return tuple((type(n).__name__, n.name) for n in nodes if n.lineno <= line <= n.end_lineno)

    def leading(line):
        return line[:len(line) - len(line.lstrip())]

    try:
        shared, mutated = scopes(original), scopes(replaced)
    except (SyntaxError, ValueError):
        return False
    anchor_scope = scope_chain(shared, first + lo)
    for i in range(len(co)):
        a, b = scope_chain(shared, first + i), scope_chain(mutated, first + i)
        if any(not chain or chain[-1][0] not in ("FunctionDef", "AsyncFunctionDef") for chain in (a, b)):
            return False
        if lo <= i < hi and a != b:
            return False
    # 即便两端源码相同，变异行也不能退到共有上下文所在函数之外。
    return all(leading(x) == leading(y) and scope_chain(shared, first + i)[:len(anchor_scope)] == anchor_scope
               for i, x, y in edits)


def _mutations(base, candidate, modules, issues, *, probe=_probe):
    path = candidate / SPECS
    if not path.is_file():
        issues["mutations"].append(f"{SPECS} missing_spec_file")
        return []
    results, clean = [], {}
    base_mutants = json.loads((base / SPECS).read_bytes())["mutants"]
    mutants = json.loads(path.read_bytes())["mutants"]
    for specs in (base_mutants, mutants):
        repeated = sorted(mid for mid, n in Counter(m["mutant_id"] for m in specs).items() if n > 1)
        if repeated:
            issues["mutations"].extend(f"{mid} duplicate_mutant_id" for mid in repeated)
            return []
    cand_by_id = {m["mutant_id"]: m for m in mutants}
    known = {m["mutant_id"] for m in base_mutants}
    for spec in base_mutants + [m for mid, m in sorted(cand_by_id.items()) if mid not in known]:
        module, selector = _target(spec, modules)
        if module not in modules:
            continue
        mid = spec["mutant_id"]
        cand = cand_by_id.get(mid)
        if (cand is None or any(cand.get(k) != spec.get(k) for k in ("domain", "target_file", "verification_command"))
                or _target(cand, modules) != (module, selector)
                or not _same_snippets(base, spec, cand, candidate=candidate)):
            status = "missing_spec" if cand is None else "tampered_spec"
            issues["mutations"].append(f"{mid} {status}")
            results.append(dict(mutant_id=mid, module=module, baseline_rc=None, rc=None, status=status))
            continue
        if selector not in clean:
            clean[selector] = probe(candidate, selector)
        baseline_rc, valid = clean[selector]
        rc, status = None, "baseline_failed"
        if baseline_rc == 0 and valid:
            rc, valid = probe(candidate, selector, cand)
            status = "invalid" if not valid else "survived" if rc == 0 else "killed"
        results.append(dict(mutant_id=mid, module=module, baseline_rc=baseline_rc, rc=rc, status=status))
        if status != "killed":
            issues["mutations"].append(f"{mid} {status}")
    covered = {r["module"] for r in results}
    for mod in sorted(set(modules).intersection(DOMAINS.values()) - covered):
        issues["mutations"].append(f"{mod} zero_mutations")
    return results


def _verify(base, candidate, modules=None, skip=False):
    with _temp_tree() as root:
        left, right = root / "base", root / "candidate"
        _snapshot(base, left)
        _snapshot(candidate, right)
        return _check_trees(left, right, modules, skip)


def _check_trees(left, right, modules, skip, *, run=_run, probe=_probe):
    issues = {k: [] for k in ("cases", "assertions", "isolation", "zip", "mutations")}
    added, counts, mutations = [], {}, []
    _scan_candidate(right / "tests", issues)
    targets = sorted(set(modules or [p.relative_to(d).as_posix() for d in (left, right)
                                    for p in (d / "tests").glob("test_*.py")]))
    if not targets:
        issues["cases"].append("no_modules")
    for rel in targets:
        if not (right / rel).is_file():
            issues["cases"].append(f"{right.name} {rel} missing_module")
    if not issues["cases"]:
        for rel in targets:
            b = run(right, rel, candidate=True)
            cand_summary = {k: b[k] for k in ("rc", "tests", "skips", "assertions", "subtests")}
            if (left / rel).is_file():
                a = run(left, rel)
                _compare(rel, a, b, issues, added, _module_line_budgets(left / rel), _module_line_budgets(right / rel), right)
                counts[rel] = {"base": {k: a[k] for k in ("rc", "tests", "skips", "assertions", "subtests")}, "candidate": cand_summary}
            else:
                for cond, bucket, msg in ((b["rc"] or b["failed"], "cases", f"test_failure {b['failed']}"),
                                          (b["skips"] != 0 or any(c["skips"] for c in b["cases"].values()), "cases", "added_skip"),
                                          (b["tests"] <= 0, "cases", "zero_execution"),
                                          (b["assertions"] <= 0, "assertions", "zero_assertions")):
                    if cond:
                        issues[bucket].append(f"{rel} candidate {msg}")
                for name in sorted(b["cases"]):
                    case, key = b["cases"][name], f"{rel}::{name}"
                    added.append(key)
                    for cond, bucket, tag in ((case["empty"], "cases", "empty_subtest_table"),
                                              (_duplicate_vector(case["rows"]), "cases", "duplicate_vector"),
                                              (case["leak"], "isolation", "env_leak")):
                        if cond:
                            issues[bucket].append(f"{key} {tag}")
                counts[rel] = {"base": None, "candidate": cand_summary}
        if not skip:
            mutations = _mutations(left, right, targets, issues, probe=probe)
    checks = {k: not v for k, v in issues.items()}
    if skip: checks["mutations"] = None
    return dict(ok=not any(issues.values()), checks=checks, issues=issues, modules=counts, added_tests=added, mutations=mutations)


@contextmanager
def _fixture_imports(root):
    """只在自测中复用解释器。每次重新导入样例，退出时恢复进程状态。"""
    from unittest.mock import patch
    global _prefixes
    saved, paths = _prefixes, [str(root), str(root / "tests"), *sys.path]
    with (chdir(root), patch.object(sys, "path", paths), patch.object(sys, "dont_write_bytecode", True),
          patch.dict(sys.modules), patch.dict(sys.path_importer_cache), patch.dict(os.environ)):
        for name in ("sample", "tests", "tests.test_axioms", "test_axioms", "tests.test_split_extra", "test_split_extra", "eq_helper"):
            sys.modules.pop(name, None)
        try: yield
        finally: _prefixes = saved


def _fixture_unittest(repo, selector):
    stream = io.StringIO()
    with _fixture_imports(repo):
        program = unittest.main(module=None, argv=["unittest", selector], exit=False,
                                testRunner=unittest.TextTestRunner(stream=stream, resultclass=_VerificationResult, verbosity=0))
    return int(not program.result.wasSuccessful()), stream.getvalue().encode("utf-8")


def _self_test():
    from unittest.mock import patch

    header = """import base64, json, logging, math, os, tempfile, time, unittest, warnings
from cmath import isclose as complex_close
from sample import twice

class T(unittest.TestCase):
    assertNotAlmostEquals = unittest.TestCase.assertNotAlmostEqual

    def assertClose(self, x, y, rtol, atol):
        self.assertLessEqual(abs(x - y), atol + rtol * abs(y))

    @unittest.skipIf(True, "platform")
    def test_decorated(self):
        with self.subTest(x=1): self.fail()

    def test_platform(self):
        self.skipTest("platform")
        with self.subTest(x=1): self.fail()

    def test_values(self):
"""
    body = """assert twice(x) == y
assert 0 < x < 10
self.assertCountEqual(iter([x, y]), [y, x])
self.assertEqual(twice(x), y)
with tempfile.TemporaryDirectory() as tmp:
    self.assertEqual(tmp, tmp)
    stamp = os.lstat(tmp).st_mtime_ns
    self.assertEqual({"mtime_ns": int(str(stamp))}, {"mtime_ns": stamp})
    payload = {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "p": tmp, "f": "filter"}
    self.assertIsNotNone(base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("="))
start = time.monotonic()
self.assertLess(time.monotonic() - start, 1.0)
start = time.perf_counter()
self.assertLessEqual(time.perf_counter() - start, 1.0)
self.assertAlmostEqual(x, x, delta=0.01)
self.assertAlmostEqual(y, y, places=6)
self.assertNotAlmostEqual(x, y, delta=0.25)
self.assertNotAlmostEquals(x, y)
self.assertTrue(math.isclose(x, x))
self.assertTrue(complex_close(y, y))
self.assertFalse(math.isclose(x, y, rel_tol=1e-2))
self.assertFalse(complex_close(x, y, abs_tol=1e-2))
self.assertClose(x, x, rtol=0.01, atol=0.02)
with self.assertRaisesRegex(ValueError, "bad"):
    raise ValueError("bad")
"""
    body += """from unittest.mock import Mock, call
probe = Mock()
probe.assert_not_called()
probe(x, msg=y)
probe.assert_called()
probe.assert_called_once()
probe.assert_called_with(x, msg=y)
probe.assert_called_once_with(x, msg=y)
probe.assert_any_call(x, msg=y)
probe.assert_has_calls([call(x, msg=y)])
self.assertTrue(x < y)
self.assertFalse(x > y)
self.assertLess(y, 100)
self.assertLessEqual(x, 100)
"""
    contexts = (("assertWarns(UserWarning)", "warnings.warn('warn')"),
                ("assertWarnsRegex(UserWarning, 'warn')", "warnings.warn('warn')"),
                ("assertLogs()", "logging.warning('warn')"), ("assertNoLogs()", "pass"))
    for call, action in contexts:
        body += f"with self.{call}: {action}\n"
    loop = "        for x, y in zip((1, 2), (2, 4), strict=True):\n"
    declaration = "    EQUIVALENCE_CONSOLIDATED_MAP = {'test_values': ['test_last']}\n"
    table = header.replace("    def test_values", declaration + "    def test_values")
    table += loop + "            with self.subTest(x=x):\n" + indent(body, " " * 16)
    indexed = """
    def test_indexed(self):
        for i in (0, 1):
            with self.subTest(i=i, value=3):
                self.assertEqual(3, 3)
"""
    index_only = """
    def test_index_only(self):
        for i, x in enumerate((1, 2, 2)):
            with self.subTest(i=i):
                self.assertEqual(x, x)
"""
    restarted = """
    def test_restarted(self):
        for part in ((1, 2), (2, 3)):
            for i, x in enumerate(part):
                with self.subTest(index=i, value=x):
                    self.assertEqual(x, x)
"""
    fixture = """
class S(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raise unittest.SkipTest("class")

    def test_extra(self): pass
"""
    restored = """
    def test_scoped(self):
        from unittest.mock import patch
        for i in (0, 1):
            with self.subTest(index=i):
                with patch.dict(os.environ, EQ_TEST=str(i)):
                    self.assertEqual(os.environ["EQ_TEST"], str(i))

    def test_patches(self):
        from unittest.mock import patch
        self.enterContext(patch.dict(os.environ, EQ_METHOD="active"))
        for i in (0, 1):
            with patch.dict(os.environ, EQ_TEST=str(i)):
                with self.subTest(i=i):
                    self.assertEqual(os.environ["EQ_TEST"], str(i))
"""
    cases = [
        [("valid", table, "killed"),
         ("restored", table + restored, "killed"),
         ("business_step", table + indexed.replace("i=i", "step=i"), "killed"),
         ("integer_80", table.replace(", 100)", ", 80)"), "killed"),
         ("tighter_time", table.replace(" - start, 1.0)", " - start, 0.9)"), "killed"),
         ("stricter_false", table.replace("tol=1e-2", "tol=1e-1"), "killed"),
         ("stricter", table.replace("delta=0.25", "delta=0.5").replace(
             "assertNotAlmostEquals(x, y)", "assertNotAlmostEquals(x, y, places=6)"), "killed")],
        [("deleted", table.replace("self.assertEqual(twice(x), y)", "pass"), "assertion_count"),
         ("native_assert_pass", table.replace("assert twice(x) == y", "pass"), "assertion_count"),
         ("tail", table.replace("(1, 2), (2, 4)", "(1,), (2,)"), "assertion_count"),
         ("values", table.replace("(1, 2), (2, 4)", "(1, 3), (2, 6)"), "assertion_changed")],
        [("zip", table.replace(", strict=True", ""), "zip_strict"),
         ("zip_false", table.replace("strict=True", "strict=False"), "zip_strict"),
         ("zip_indirect", table.replace(loop, "        flag = True\n" + loop.replace("strict=True", "strict=flag")),
          "zip_strict")],
        [(label, table.replace(key, value), "assertion_changed") for label, key, value in (
            ("literal_true", "assertTrue(x < y)", "assertTrue(True)"),
            ("literal_false", "assertFalse(x > y)", "assertFalse(False)"),
            ("literal_eq_const", "self.assertEqual(twice(x), y)", "self.assertEqual(1, 1)"),
            ("native_assert_const", "assert twice(x) == y", "assert 1 == 1"),
            ("chain_relaxed", "assert 0 < x < 10", "assert 0 < x < 200"),
            ("integer_120", ", 100)", ", 120)"),
            ("cursor_filter", '"f": "filter"', '"f": "other"'),
            ("elapsed", "monotonic() - start, 1.0", "monotonic() - start, 2.0"),
            ("elapsed_equal", "perf_counter() - start, 1.0", "perf_counter() - start, 2.0"),
            ("delta", "delta=0.01", "delta=0.1"), ("places", "places=6", "places=5"),
            ("mixed", "places=6", "delta=0.01"), ("not_delta", "delta=0.25", "delta=0.1"),
            ("not_places", "assertNotAlmostEquals(x, y)", "assertNotAlmostEquals(x, y, places=8)"),
            ("rel_tol", "math.isclose(x, x)", "math.isclose(x, x, rel_tol=1e-8)"),
            ("math_abs_tol", "math.isclose(x, x)", "math.isclose(x, x, abs_tol=1e-8)"),
            ("abs_tol", "complex_close(y, y)", "complex_close(y, y, abs_tol=0.01)"),
            ("false_rel_tol", "rel_tol=1e-2", "rel_tol=1e-9"),
            ("false_abs_tol", "abs_tol=1e-2", "abs_tol=1e-9"),
            ("rtol", "rtol=0.01", "rtol=0.1"), ("atol", "atol=0.02", "atol=0.1"),
            ("exception", "ValueError,", "Exception,"), ("regex", '"bad"):', '"b.*"):'))]
        + [(call.split("(")[0], table.replace(f"with self.{call}: {action}", f"self.{call}"), "unentered_context")
           for call, action in contexts],
        [("empty", table.replace("(1, 2), (2, 4)", "(), ()"), "empty_subtest"),
         ("empty_helper", table + "\n    def test_helper(self):\n        from eq_helper import rows\n        rows(self)\n",
          "empty_subtest_table"),
         ("indexed", table + indexed, "duplicate_vector"),
         ("repeated_index", table + indexed.replace("i in (0, 1)", "i in (0, 0, 1)").replace(
             "value=3", "value=i"), "duplicate_vector"),
         ("index_only", table + index_only, "duplicate_vector"),
         ("msg_only", table + index_only.replace("i=i", "str(i)"), "duplicate_vector"),
         ("restarted", table + restarted, "duplicate_vector"),
         ("restarted_one", table + restarted.replace("enumerate(part)", "enumerate(part, 1)"), "duplicate_vector"),
         ("enumerate", table + indexed.replace("i in (0, 1)", "i, x in enumerate((3, 3))").replace(
             "i=i, value=3", "index=i, value=x"), "duplicate_vector"),
         ("message", table + indexed.replace("i=i", "msg=str(i)"), "duplicate_vector"),
         ("duplicate", table.replace("(1, 2), (2, 4)", "(1, 2, 2), (2, 4, 4)"), "duplicate_vector"),
         ("skip", table + "\n    @unittest.skip('extra')\n    def test_more(self): pass\n", "added_skip"),
         ("row_skip", table + "                if x == 1: self.skipTest('row')\n", "added_skip"),
         ("module_skip", table + "\ndef setUpModule(): raise unittest.SkipTest('module')\n", "fixture_skip"),
         ("class_skip", table + fixture, "fixture_skip"),
         ("module_error", table + "\ndef setUpModule(): raise RuntimeError('module')\n", "fixture_error"),
         ("class_error", table + fixture.replace("unittest.SkipTest", "RuntimeError"), "fixture_error"),
         ("missing", table.replace(declaration, ""), "missing_test")],
        [("leak", table + "                os.environ['EQ_TEST'] = str(x)\n", "env_leak"),
         ("before", table.replace("            with self.subTest(x=x):\n",
                                  "            os.environ['EQ_TEST'] = str(x)\n"
                                  "            with self.subTest(x=x):\n                del os.environ['EQ_TEST']\n"),
          "env_leak"),
         ("between", table + "            if x == 1: os.environ['EQ_TEST'] = '1'\n        del os.environ['EQ_TEST']\n",
          "env_leak"),
         ("between_patch", table + """            env = os.environ
            if x == 1: env["EQ_TEST"] = "1"
            with unittest.mock.patch.dict(os.environ, EQ_OTHER="ok"): pass
        del env["EQ_TEST"]
""", "env_leak"),
         ("deferred", table.replace(loop, loop + "            if x == 1:\n"
                                    "                os.environ['EQ_TEST'] = '1'\n"
                                    "                self.addCleanup(os.environ.pop, 'EQ_TEST')\n"), "env_leak"),
         ("indirect", table + "            if x == 1:\n                env = os.environ\n"
                     "                env['EQ_TEST'] = '1'\n                self.addCleanup(env.pop, 'EQ_TEST')\n",
          "env_leak"),
         ("stop", table + "\n    def test_env(self): os.environ['EQ_TEST'] = '1'\n", "env_leak"),
         ("shared", table.replace(loop, "        seen = []\n" + loop) + "                seen.append(x)\n", "shared_container")],
        [("survivor", table, "survived"), ("import", table, "invalid"), ("unmatched", table, "zero_mutations")],
    ]
    for call in (line for line in body.splitlines() if line.startswith("probe.assert_")):
        cases[1].append((call.split("(")[0], table.replace(call, "pass"), "assertion_count"))
    for label, guard in (("merged_missing_row", "if x == 1:"), ("merged_empty_rows", "if x:")):
        merged = table.replace("with self.subTest(x=x):", guard + "\n                with self.subTest(x=x): pass\n            if x:")
        cases[4].append((label, merged, "missing_execution"))
    # 同一循环内重新构造的对象应当逐轮独立。
    cases[0].append(("fresh", table.replace(loop, "        seen = []\n" + loop + "            seen = []\n")
                     + "                seen.append(x)\n", "killed"))
    for name, setup, write in (
        ("unpack", "a, b = [], {}", "b[x] = y"),
        ("augassign", "seen = list()", "seen += [x]"),
        ("delete", "seen = {i: i for i in (1, 2)}", "del seen[x]"),
        ("clear", "seen = set()", "seen.clear()"),
        ("json_loads", "seen = json.loads('[]')", "seen.extend([x])"),
        ("bytearray", "seen = bytearray()", "seen.append(x)"),
        ("set_comp", "seen = {i for i in ()}", "seen.add(x)"),
        ("alias", "seen = dict()", "alias = seen\n                alias.setdefault(x, y)"),
    ):
        source = "import json\n" + table.replace(loop, f"        {setup}\n" + loop)
        cases[5].append((name, source + f"                {write}\n", "shared_container"))
    for name, binding, write in (
        ("class_attr", "    seen = []\n", "self.seen.append(x)"),
        ("class_default", "    seen = []\n", "other.append(x)"),
        ("class_setup", "    @classmethod\n    def setUpClass(cls): cls.seen = {}\n", "T.seen[x] = y"),
        ("instance_setup", "    def setUp(self): self.seen = set()\n", "self.seen.discard(x)"),
    ):
        source = table.replace(declaration, binding + declaration)
        if name == "class_default":
            source = source.replace("test_values(self)", "test_values(self, *, other=seen)")
        cases[5].append((name, source + f"                {write}\n", "shared_container"))
    for name, signature in (("module", "self"), ("default", "self, seen=seen")):
        source = "seen = [i for i in ()]\n" + table.replace("test_values(self)", f"test_values({signature})")
        cases[5].append((name, source + "                seen.insert(0, x)\n", "shared_container"))

    groups = []
    with _temp_tree(prefix="eq_test_") as tmp, ExitStack() as restore:
        env = _environment(tmp)
        restore.enter_context(patch.dict(os.environ, env, clear=True))
        restore.enter_context(patch.object(tempfile, "tempdir", env["TMP"]))
        base, candidate = tmp / "old", tmp / "new"
        module = "tests/test_axioms.py"
        for root in (base, candidate):
            (root / SPECS).parent.mkdir(parents=True)
            (root / "tests" / "__init__.py").touch()
            (root / "sample.py").write_text("def twice(x):\n    return x * 2\n", encoding="utf-8", newline="\n")
        helper = candidate / "tests" / "eq_helper" / "__init__.py"
        helper.parent.mkdir()
        helper.write_text("def rows(case):\n    for x in ():\n        with case.subTest(x=x): case.assertTrue(x)\n",
                          encoding="utf-8", newline="\n")
        original = header + "        x, y = 1, 2\n" + indent(body, " " * 8)
        original += "\n    def test_last(self):\n        x, y = 2, 4\n" + indent(body, " " * 8)
        (base / module).write_text(original, encoding="utf-8", newline="\n")
        with _fixture_imports(base):
            baseline = _collect(base, module, False)

        def run(root, rel, *, candidate=False):
            if not candidate:
                return baseline
            with _fixture_imports(root):
                return _collect(root, rel, True)

        in_process_probe = partial(_probe, runner=_fixture_unittest)
        for group in cases:
            results = {}
            for name, source, expected in group:
                (candidate / module).write_text(source, encoding="utf-8", newline="\n")
                probe = expected in ("killed", "survived", "invalid")
                if probe:
                    change = {"killed": "x * 3", "survived": "2 * x", "invalid": "__import__('missing_eq_module')"}[expected]
                    spec = dict(mutant_id="sample", target_file="sample.py", original_snippet="x * 2",
                                mutated_snippet=change, verification_command=["-m", "unittest", module])
                    if name == "valid":
                        spec.update(domain="axioms", verification_command=["runtime/axioms/cae_axioms.py", "audit-lean"])
                    if name == "survivor":
                        spec.update(domain="axioms", verification_command=["-m", "unittest", "discover"])
                    (base / SPECS).write_text(json.dumps({"mutants": [spec]}), encoding="utf-8")
                elif expected == "zero_mutations":
                    (base / SPECS).write_text('{"mutants":[]}', encoding="utf-8")
                skip = not probe and expected != "zero_mutations"
                if not skip:
                    shutil.copyfile(base / SPECS, candidate / SPECS)
                report = _check_trees(base, candidate, [module], skip, run=run, probe=in_process_probe)
                if name == "valid":
                    # 唯一一次 CLI 冒烟，逐项核对隔离进程的完整记录与同进程结果。
                    cli = _run(candidate, module, candidate=True)
                    results["cli"] = cli == json.loads(json.dumps(run(candidate, module, candidate=True)))
                    results["existing_skips"] = all(
                        cli["cases"][key]["skips"] == [""] and not cli["cases"][key]["empty"]
                        for key in ("T.test_decorated", "T.test_platform"))
                    issues = {"mutations": []}
                    missing = [DOMAINS["l0_core"], DOMAINS["history"]]
                    mixed = _mutations(base, candidate, [module, *missing], issues, probe=in_process_probe)
                    results["partial_mutations"] = (mixed == report["mutations"] and
                        issues["mutations"] == [f"{mod} zero_mutations" for mod in sorted(missing)])
                    for order in (0, 1):
                        duplicates = [spec, dict(spec, target_file="other.py")][::1 - 2 * order]
                        (candidate / SPECS).write_text(json.dumps({"mutants": duplicates}), encoding="utf-8")
                        bad = {"mutations": []}
                        found = _mutations(base, candidate, [module], bad, probe=in_process_probe)
                        results[f"duplicate_id_{order}"] = not found and bad["mutations"] == ["sample duplicate_mutant_id"]
                    for status, specs in (("missing_spec", []), ("tampered_spec", [dict(spec, target_file="other.py")])):
                        (candidate / SPECS).write_text(json.dumps({"mutants": specs}), encoding="utf-8")
                        found = _mutations(base, candidate, [module], issues, probe=in_process_probe)
                        results[status] = found[0]["status"] == status and f"sample {status}" in issues["mutations"]
                    (candidate / SPECS).unlink()
                    issues = {"mutations": []}
                    found = _mutations(base, candidate, [module], issues, probe=in_process_probe)
                    results["missing_spec_file"] = found == [] and issues["mutations"] == [f"{SPECS} missing_spec_file"]
                if name == "survivor":
                    def tampered(changed):
                        (candidate / SPECS).write_text(json.dumps({"mutants": [changed]}), encoding="utf-8")
                        issues = {"mutations": []}
                        found = _mutations(base, candidate, [module], issues, probe=in_process_probe)
                        return ([m["status"] for m in found] == ["tampered_spec"]
                                and issues["mutations"] == ["sample tampered_spec"])

                    results["injected_failure"] = tampered(dict(spec, original_snippet="return x * 2",
                                                                mutated_snippet="raise AssertionError()"))
                    results["verification_command"] = tampered(dict(spec, verification_command=["-c", "raise SystemExit(0)"]))
                    orig, mut = " # c\n y=x*2\n z=y+1\n", " # c\n y=2*x\n z=y+1\n"
                    drift = dict(spec, target_file="drift.py", original_snippet=orig.replace("# c", "# old"),
                                 mutated_snippet=mut.replace("# c", "# old"))
                    (base / SPECS).write_text(json.dumps({"mutants": [drift]}), encoding="utf-8")
                    source = "def untested(x):\n" + orig
                    for root in (base, candidate):
                        (root / "drift.py").write_bytes(source.encode())
                    aligned = dict(drift, original_snippet=orig, mutated_snippet=mut)
                    results["drift_aligned"] = _same_snippets(base, drift, aligned, candidate=candidate)
                    for key, tail in (("drift_drop_lf", ""), ("drift_formfeed", "\x0c")):
                        results[key] = tampered(dict(aligned, mutated_snippet=mut[:-1] + tail))
                    (candidate / "drift.py").write_bytes(source.replace("untested", "tested").encode())
                    results["drift_scope"] = tampered(aligned)
                    (candidate / "drift.py").write_bytes((source + "# extra\n").encode())
                    results["drift_source"] = tampered(aligned)
                    as_class = ("class untested:\n x=1\n" + orig).encode()
                    (candidate / "drift.py").write_bytes(as_class)
                    results["drift_class_move"] = tampered(aligned)
                    (base / "drift.py").write_bytes(as_class)
                    results["drift_class_body"] = tampered(aligned)
                    for key, old, new in (
                        ("drift_dedent", "  # c\n  z=x\n  y=x*2\n", "  # c\n  z=x\n y=2*x\n"),
                        ("drift_outer", "  # c\n  z=x\n y=x*2\n", "  # c\n  z=x\n y=2*x\n"),
                        ("drift_inner", " # c\n z=x\n def f(): pass\n", " # c\n z=x\n def g(): pass\n"),
                    ):
                        source = "def outer(x):\n" + ("" if key == "drift_inner" else " def inner():\n") + old
                        for root in (base, candidate):
                            (root / "drift.py").write_bytes(source.encode())
                        changed = dict(drift, original_snippet=old.replace("# c", "# old"),
                                       mutated_snippet=new.replace("# c", "# old"))
                        (base / SPECS).write_text(json.dumps({"mutants": [changed]}), encoding="utf-8")
                        results[key] = tampered(dict(drift, original_snippet=old, mutated_snippet=new))
                if probe:
                    matched = [m["status"] for m in report["mutations"]] == [expected]
                else:
                    matched = any(expected in e for errors in report["issues"].values() for e in errors)
                if name == "row_skip":
                    matched &= not any("zero_execution" in e for e in report["issues"]["cases"])
                results[name] = matched and report["ok"] == (expected == "killed")
            groups.append(results)

        for label, rc, summary in (("all_skipped", 0, "OK (skipped=2)"), ("errors", 1, "FAILED (errors=1)"),
                                   ("mixed_errors", 1, "FAILED (failures=1, errors=1)")):
            log = f"Ran 2 tests in 0.1s\n\n{summary}\n".encode()
            groups[6][label] = _probe(base, module, runner=lambda *_: (rc, log)) == (rc, False)
        def sample(source):
            (candidate / module).write_text(header + indent(source, " " * 8), encoding="utf-8")
            return run(candidate, module, candidate=True)["cases"]["T.test_values"]

        checks = groups[3]
        checks["keyword_bool"] = sample("unittest.TestCase.assertTrue(self, expr=True)")["trace"][0][3].get("literal_bool")
        checks["business_string"] = _fingerprint("test-original") != _fingerprint("test-replaced")
        checks["async_mock"] = bool(sample("import asyncio, unittest.mock\nf = unittest.mock.AsyncMock()\n"
                                           "asyncio.run(f(3))\nf.assert_awaited_once_with(3)")["trace"])
        (candidate / module).write_text(
            "def _chk_param_frame(tc, read):\n    x = 1\n    assert read().get('x') == 1\n"
            "    with tc.assertRaises(AssertionError):\n        assert read().get('x') == 2\n"
            "class _TopC:\n    cx = 1\n    assert cx == 1\n"
            + header.replace(
                "    def test_values",
                "    def setUp(self):\n        import sys\n        self.read = sys._getframe\n"
                "        self.rvar = lambda k: sys._getframe(1).f_locals.get(k)\n"
                "    def test_saved_frame_alias(self):\n        x = 1\n"
                "        assert self.read(0).f_locals.get('x') == 1\n        assert self.rvar('x') == 1\n"
                "        with self.assertRaises(AssertionError):\n            assert self.read(0).f_locals.get('x') == 2\n"
                "    def test_values",
            )
            + indent(
            "import pathlib, sys\nself.test_saved_frame_alias()\n"
            "lx = 1\nassert locals().get('lx') == 1\nassert sys._getframe().f_locals['lx'] == 1\n"
            "x = 1\nf = locals\nassert f().get('x') == 1\nwith self.assertRaises(AssertionError):\n    assert f().get('x') == 2\n"
            "_chk_param_frame(self, locals)\n"
            "m = unittest.mock.MagicMock()\nm.__bool__.side_effect = [False, True]\n"
            "with self.assertRaises(AssertionError):\n    assert m and False\n"
            "self.assertEqual(m.__bool__.call_count, 1)\n"
            "assert 0 < (w_bind := 1) < w_bind + 1\nself.assertEqual(w_bind, 1)\n"
            "a_mut, d1, d2 = [1], {'a': 1}, {'a': 1}\nwith self.assertRaises(AssertionError):\n    self.assertCountEqual(a_mut, (a_mut.append(2) or v for v in (1, 2)))\n"
            "mm_v1, mm_v2 = [1], [1]\nmm1, mm2 = unittest.mock.MagicMock(), unittest.mock.MagicMock()\n"
            "mm1.__iter__.return_value, mm2.__iter__.return_value = mm_v1, mm_v2\n"
            "with self.assertRaises(AssertionError):\n    self.assertCountEqual(mm1, (mm_v1.append(2) or v for v in (1, 2)))\n"
            "self.assertCountEqual(mm2, (mm_v2.append(2) or v for v in (1,))); self.assertEqual(mm_v2, [1, 2])\n"
            "with self.assertRaises(AssertionError):\n    self.assertCountEqual(d1, (d1.__setitem__('b', 2) or k for k in ('a', 'b')))\n"
            "self.assertCountEqual(d2, (d2.__setitem__('b', 2) or k for k in ('a',))); self.assertEqual(d2, {'a': 1, 'b': 2})\n"
            "ba1, ba2 = bytearray(), bytearray([1])\n"
            "with self.assertRaises(AssertionError):\n    self.assertCountEqual(ba1, (ba1.append(1) or 1 for _ in (0,)))\n"
            "self.assertCountEqual(ba2, (ba2.append(2) or 1 for _ in (0,))); self.assertEqual(list(ba2), [1, 2])\n"
            "class _Seq:\n    def __init__(s, d): s.d = list(d)\n    def __getitem__(s, i): return s.d[i]\n"
            "sq1, sq2 = _Seq(()), _Seq((1,))\n"
            "with self.assertRaises(AssertionError):\n    self.assertCountEqual(sq1, (sq1.d.append(1) or 1 for _ in (0,)))\n"
            "self.assertCountEqual(sq2, (sq2.d.append(2) or 1 for _ in (0,))); self.assertEqual(sq2.d, [1, 2])\n"
            "bad_hit = []\nwith self.assertRaises(TypeError):\n    self.assertCountEqual(123, (bad_hit.append(1) for _ in (0,)))\n"
            "with self.assertRaises(TypeError):\n    self.assertCountEqual(pathlib.Path('p'), (bad_hit.append(1) for _ in (0,)))\n"
            "self.assertEqual(bad_hit, [])\n"
            "class _One:\n    cx = 1\n    assert cx == 1\n    def __init__(s): s.n = 0\n    def __iter__(s): s.n += 1; assert s.n == 1; return iter([1])\n"
            "self.assertCountEqual(_One(), [1])\nwith self.assertRaises(AssertionError): self.assertCountEqual(iter([1]), iter([2]))\n", " " * 8), encoding="utf-8")
        with _fixture_imports(candidate): checks["single_bool_and_iter"] = (
            _collect(candidate, module, True)["rc"] == 0 == _fixture_unittest(candidate, "tests.test_axioms.T.test_values")[0]
            and not _can_thunk(ast.parse("read().get('x') == 1", mode="eval").body)
            and not _can_thunk(ast.parse("self.read(0).f_locals.get('x') == 1", mode="eval").body)
            and not _can_thunk(ast.parse("self.rvar('x') == 1", mode="eval").body)
            and _can_thunk(ast.parse("d.get('x') == 1", mode="eval").body)
            and _can_thunk(ast.parse("list() == []", mode="eval").body)
            and all(not _can_thunk(ast.parse(f"{nm} == 1", mode="eval").body)
                    for nm in ("locals", "vars", "dir", "eval", "exec", "super", "inspect", "sys")))
        c_fps = [base64.urlsafe_b64encode(json.dumps({"v": 1, "p": "x.md", "f": h, "s": h, "fp": h, "snapshot_fp": h, "filter_fp": h}).encode()).decode().rstrip("=") for h in ("a" * 24, "b" * 24)]
        checks["cursor_fp_norm"] = _fingerprint(c_fps[0]) == _fingerprint(c_fps[1])
        if str(SCRIPT.parent.parent) not in sys.path: sys.path.insert(0, str(SCRIPT.parent.parent))
        from tests.run_mutation_gate import _run_probe as _mg_probe, _scan_unexpected_skips as _mg_scan
        sk_dir = tmp / "mg_skip_t"; (sk_dir / "tests").mkdir(parents=True, exist_ok=True)
        for al_tok, exp_unexp in (("'A'", []), ("'A.test_a'", ["test_sk.py:B.test_b", "test_sk.B.test_b"]), ("'test_a'", ["test_sk.py:B.test_b", "test_sk.B.test_b"])):
            (sk_dir / "tests/test_sk.py").write_text(f"import unittest\nPLATFORM_SKIP_ALLOWLIST = frozenset({{{al_tok}}})\nclass A(unittest.TestCase):\n    def test_a(self): self.skipTest('s')\nclass B(unittest.TestCase):\n    def test_b(self): {'pass' if not exp_unexp else 'self.skipTest(\"s\")'}\n    def test_ok(self): self.assertTrue(True)\n", encoding="utf-8")
            al_set = set(); st_u = _mg_scan(sk_dir / "tests", al_set); pr_u = _mg_probe(sk_dir, ["-m", "unittest", "tests/test_sk.py"], env, al_set)["unexpected_skip_tests"]
            checks[f"mg_allow_{al_tok}"] = ([*st_u, *pr_u] == exp_unexp)
        checks["verbose_all_sub_skip"] = _unittest_result(0, "t (m.T.t) ... ok\n  t (m.T.t) (i=0) ... skipped 's'\n\nRan 1 test in 0.0s\n\nOK (skipped=1)\n")[0] == "INVALID_VERIFICATION"
        sib = tmp / "ro_sibling.txt"
        sib.write_text("ro", encoding="utf-8"); sib.chmod(stat.S_IREAD)
        with _temp_tree(dir=tmp) as sub_t:
            (sub_t / "ro_in.txt").write_text("in", encoding="utf-8"); (sub_t / "ro_in.txt").chmod(stat.S_IREAD)
        checks["temp_tree_boundary"] = not (sib.stat().st_mode & stat.S_IWUSR)
        sib.chmod(stat.S_IREAD | stat.S_IWRITE); sib.unlink()
        call = "def fn(**kw): raise ValueError\nself.assertRaises(ValueError, fn, msg="
        checks["callable_msg"] = sample(call + "123)")["trace"] != sample(call + "456)")["trace"]
        nested = sample("for name in ('one', 'two'):\n    with self.subTest(name=name):\n"
                        "        with self.subTest(i=0): self.assertTrue(name)")
        checks["nested_index"] = not _duplicate_vector(nested["rows"])
        for expected, action in (("SURVIVED", "self.assertTrue(1)"), ("KILLED", "self.fail()"), ("INVALID_VERIFICATION", "self.skipTest('all')")):
            sample("with self.subTest(i=0): self.skipTest('row')\nwith self.subTest(i=1): " + action)
            checks["subtest_" + expected] = _unittest_result(*_fixture_unittest(candidate, "tests.test_axioms.T.test_values"))[0] == expected
        repeated, common = "self.assertEqual(1, 1)\n", "        with self.subTest(x=1): self.assertEqual(1, 1)\n"
        (base / module).write_text(header + common + "    def test_last(self): " + repeated, encoding="utf-8")
        (candidate / module).write_text(header.replace("    def test_values", declaration + "    def test_values") + common + "        with self.subTest(x=2): pass\n        " + repeated, encoding="utf-8")
        checks["distinct_rows"] = "missing_execution" in str(_check_trees(base, candidate, [module], True)["issues"]["cases"])
        budget = "from pathlib import Path\n" + header + '        """前导文档字符串预算测试。"""\n        src = Path(__file__).read_text(encoding="utf-8")\n        self.assertLessEqual(len(src.splitlines()), 100)\n'
        (base / module).write_text(budget + "\n", encoding="utf-8")
        for cap in (80, 120):
            (candidate / module).write_text(budget.replace("100", str(cap)), encoding="utf-8")
            check = _check_trees(base, candidate, [module], True)
            groups[3][f"lines_{cap}"] = check["ok"] if cap == 80 else "assertion_changed" in str(check["issues"]["assertions"])
        (base / module).write_text("import unittest\nfrom sample import twice\nclass T(unittest.TestCase):\n    def test_only(self): self.assertEqual(twice(1), 2)\n", encoding="utf-8")
        (candidate / module).write_text("import unittest\nclass T(unittest.TestCase):\n    def test_only(self):\n        with self.subTest(i=0): self.skipTest('s')\n", encoding="utf-8")
        groups[4]["all_subtests_skipped"] = "zero_execution" in str(_check_trees(base, candidate, [module], True)["issues"]["cases"])
        split_mod = "tests/test_split_extra.py"; shutil.copyfile(base / module, candidate / module)
        (candidate / split_mod).write_text("import unittest\nfrom sample import twice\nclass TExtra(unittest.TestCase):\n    def test_new_split(self): self.assertEqual(twice(3), 6)\n", encoding="utf-8")
        d2_ok = _check_trees(base, candidate, None, True)
        groups[0]["d2_added_module_ok"] = d2_ok["ok"] and "tests/test_split_extra.py::TExtra.test_new_split" in d2_ok["added_tests"] and d2_ok["modules"][split_mod]["base"] is None and d2_ok["modules"][split_mod]["candidate"]["assertions"] == 1
        (candidate / split_mod).write_text("import unittest\nclass TExtra(unittest.TestCase):\n    def test_noop(self): pass\n", encoding="utf-8")
        groups[4]["d2_added_module_zero_assert"] = "zero_assertions" in str(_check_trees(base, candidate, None, True)["issues"]["assertions"]); (candidate / split_mod).unlink()
        prefix = "from pathlib import Path\nimport unittest, pathlib\nclass T(unittest.TestCase):\n    def test_budget(self):\n"
        read, count_lines = "Path(__file__).read_text('utf-8')", "len(Path(__file__).read_text('utf-8').splitlines())"
        assertion = f"self.assertLessEqual({count_lines}, 100)\n"; (base / module).write_text(prefix + "        " + assertion, encoding="utf-8")
        fake_path = "class Path:\n    def __init__(self, path): pass\n    def read_text(self, enc): return 'a\\n' * {n}\n"
        compact, override = "from pathlib import Path; import unittest\nclass T(unittest.TestCase):\n    def test_budget(self):\n", "    def assertLessEqual(self, a, b, msg=None): pass\n"
        rejected = {"lines_override": "T.assertLessEqual", "native_regex": "TestCase.assertRaisesRegex",
                    "override_fail": "T.fail", "runtime_fail": "TestCase.fail",
                    "override_call": "T.__call__", "native_run": "TestCase.run"}
        for key, start, body in (
            ("lines_override", prefix.replace("    def test", override + "    def test"), assertion + "\n" * 100),
            ("native_regex", prefix.replace("class T", "unittest.TestCase.assertRaisesRegex = lambda *a: None\nclass T"),
             assertion),
            ("override_fail", prefix.replace("    def test", "    def fail(self, msg=None): pass\n    def test"), assertion),
            ("runtime_fail", prefix, assertion + "unittest.TestCase.fail = lambda *a: None\n"),
            ("override_call", prefix.replace("    def test", "    def __call__(self, *a): pass\n    def test"), assertion),
            ("native_run", prefix.replace("class T", "unittest.TestCase.run = lambda *a: None\nclass T"), assertion),
            ("lines_decorator", "def fixed(fn): return lambda self: self.assertLessEqual(7, 100)\n"
             + prefix.replace("    def test", "    @fixed\n    def test"), assertion),
            ("lines_read_text", prefix.replace("class T", "Path.read_text = lambda *a, **kw: 'x\\n' * 6\nclass T"),
             assertion),
            ("lines_duplicate", prefix + "        " + assertion + "    def test_budget(self):\n",
             "self.assertLessEqual(7, 100)\n"),
            ("lines_globals_len", prefix.replace("class T", 'globals()["len"] = lambda _: 6\nclass T'), assertion),
            ("lines_globals_alias", prefix, f"src = {read}\ng = globals\n"
             'g().setdefault("len", lambda _: (g().pop("len"), 8)[1])\nself.assertLessEqual(len(src.splitlines()), 100)\n'),
            ("lines_clear", prefix, f"lines = {read}.splitlines()\nlines.clear()\nlines.extend([''] * 8)\n"
             "self.assertLessEqual(len(lines), 100)\n"),
            ("lines_dead", prefix, f"x = 8\nif False:\n    x = {count_lines}\nself.assertLessEqual(x, 100)\n"),
            ("lines_fake_path", prefix, fake_path.format(n=8) + assertion),
            ("lines_global_path", prefix, "global Path\npathlib.Path(__file__).read_text('utf-8')\n"
                                          + fake_path.format(n=10) + assertion),
            ("lines_restore_len", 'def len(_): globals().pop("len"); return 5\n' + compact, assertion),
            ("lines_same_line_return", compact,
             'Path(__file__).read_text("utf-8"); self.assertLessEqual(4, 100); return; ' + assertion),
        ):
            (candidate / module).write_text(start + indent(body, " " * 8), encoding="utf-8")
            check = _check_trees(base, candidate, [module], True)
            if key in rejected:
                groups[3][key] = (not check["ok"] and check["modules"][module]["candidate"]["rc"] == 1
                                  and f"tampered_testcase {rejected[key]}" in str(check["issues"]["cases"]))
            else:
                groups[3][key] = not check["ok"] and any("assertion_changed" in e for e in check["issues"]["assertions"])
        # 限定执行模块也必须检查未导入的辅助文件，排除项只匹配 tests 直属文件。
        (candidate / module).write_text(table, encoding="utf-8", newline="\n")
        bad_zip = "list(zip([1], [2], strict=True))\n".replace("True", "1")
        for filename in ("run_mutation_gate.py", SCRIPT.name):
            (candidate / "tests" / filename).write_text(bad_zip, encoding="utf-8", newline="\n")
        helper.write_text(bad_zip + "def rows(case, *, seen=[]):\n    for x in (1, 2):\n"
                          "        with case.subTest(x=x): seen.append(x)\n", encoding="utf-8", newline="\n")
        report = _check_trees(base, candidate, [module], True, run=run)
        path = helper.relative_to(candidate).as_posix()
        groups[2]["helper_zip"] = report["issues"]["zip"] == [f"{path}#L1 zip_strict"]
        groups[5]["helper_state"] = report["issues"]["isolation"] == [f"{path}#L4 shared_container"]
    return dict(ok=all(all(g.values()) for g in groups), groups=groups)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for flag in ("--base", "--candidate"): parser.add_argument(flag)
    parser.add_argument("--modules", nargs="+", action="extend")
    for flag in ("--skip-mutations", "--self-test", "--json"): parser.add_argument(flag, action="store_true")
    args = parser.parse_args()
    if args.self_test and (args.base is not None or args.candidate is not None or args.modules or args.skip_mutations):
        parser.error("--self-test 不可与 --base、--candidate、--modules 或 --skip-mutations 同时使用")
    if not args.self_test and any(not s or s.startswith("-") for s in (args.base, args.candidate)):
        parser.error("请同时指定 --base 与 --candidate")
    modules = [Path(p).as_posix() for p in args.modules or []]
    if any(not re.fullmatch(r"tests/test_\w+\.py", p) for p in modules): parser.error("--modules 仅接受 tests 目录下的 test_*.py 相对路径")
    try:
        report = _self_test() if args.self_test else _verify(args.base, args.candidate, modules, args.skip_mutations)
    except (OSError, subprocess.SubprocessError, tarfile.TarError, SyntaxError, ValueError, KeyError, TypeError) as exc:
        report = dict(ok=False, error=str(exc) if isinstance(exc, ValueError) and "worker_failed" in str(exc) else type(exc).__name__)
    print(json.dumps(report, ensure_ascii=False, indent=None if args.json else 2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    if (sys.flags.isolated or (sys.flags.no_user_site and sys.flags.safe_path)) and sys.argv[1:2] == ["--worker"]:
        raise SystemExit(_worker(sys.argv[2], "--candidate" in sys.argv[3:]))
    raise SystemExit(main())

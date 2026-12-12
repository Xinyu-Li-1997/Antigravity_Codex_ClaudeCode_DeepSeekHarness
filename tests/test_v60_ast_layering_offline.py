# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
test_v60_ast_layering_offline.py - Python AST 单向无环依赖分层门禁 (L0~L4)。

按仓库规则划分生产模块：
  L0: 纯标准库安全原语底座 (hooks/_lib/{uguard_core,fs_safety,process_guard,hook_io,__init__})
  L1: 科研领域技能与确定性防伪门禁层 (cae-axioms, coverage_gate, release_gate, grounding, upstream_audit, config)
  L2: 宿主生命周期微内核层 (hooks/{uguard_hook,status_guard,reply_repeat_guard,handoff_gate,session_context_loader,user_words}, _lib/{transcript_adapter,adaptive_policy,sync_mirror})
  L3: 跨端编排与子代理层 (peer_agent.py, ccswitch_admin.py)
  L4: 顶层元更新统领层 (install.py, cae_harness.py, fleet_state.py)

单向无环依赖约束：
  1. L0 仅依赖 Python 3.11+ 标准库，禁止导入 L1/L2/L3/L4。
  2. L1 仅依赖 L0 与标准库，与 L2/L3/L4 零耦合。
  3. L2 仅依赖 L0 与标准库，严禁导入 L1/L3/L4。
  4. L3 仅依赖 L2/L1/L0 与标准库，严禁导入 L4。
  5. L4 允许调度下层 (L3/L2/L1/L0)，但全仓禁止任何反向循环导入。
"""

from __future__ import annotations

import ast
import os
import sys
import unittest
from pathlib import Path
from typing import Dict, List, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent

# 依赖忽略的标准库与合规第三方可选包
STDLIB_MODULES: Set[str] = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else {
    "argparse", "ast", "atexit", "base64", "bisect", "collections", "contextlib", "copy", "csv",
    "ctypes", "dataclasses", "datetime", "decimal", "enum", "errno", "fnmatch", "fractions", "gc",
    "hashlib", "importlib", "inspect", "io", "ipaddress", "itertools", "json", "logging", "math",
    "mimetypes", "ntpath", "os", "pathlib", "posixpath", "queue", "re", "secrets", "select",
    "shutil", "signal", "socket", "sqlite3", "stat", "string", "struct", "subprocess", "sys",
    "tempfile", "threading", "time", "token", "tokenize", "tomllib", "traceback", "types", "typing",
    "unittest", "urllib", "uuid", "warnings", "weakref", "xml", "zipfile", "zlib",
}
STDLIB_MODULES.update({"__future__", "typing_extensions"})
OPTIONAL_VENDOR_PACKAGES = {"PIL", "pypdfium2", "zstandard"}


def classify_layer(rel_path: str) -> int:
    """按 AGENTS.md 将仓库 Python 源码文件严格映射至 L0 ~ L4。"""
    normalized = rel_path.replace("\\", "/")

    # L0: 纯标准库安全原语底座
    if normalized in (
        "template/user-guard/hooks/_lib/uguard_core.py",
        "template/user-guard/hooks/_lib/fs_safety.py",
        "template/user-guard/hooks/_lib/grant_git.py",
        "template/user-guard/hooks/_lib/action_grants.py",
        "template/user-guard/hooks/_lib/process_guard.py",
        "template/user-guard/hooks/_lib/hook_io.py",
        "template/user-guard/hooks/_lib/__init__.py",
        "template/user-guard/skills/cae-axioms/scripts/_axiom_lib/uguard_core.py",
        "template/user-guard/skills/cae-harness/scripts/_harness/_uguard.py",
    ):
        return 0

    # L1: 科研领域技能与确定性防伪门禁
    if "template/user-guard/skills/cae-axioms/" in normalized:
        return 1
    if normalized in (
        "template/user-guard/skills/cae-harness/scripts/coverage_gate.py",
        "template/user-guard/skills/cae-harness/scripts/release_gate.py",
        "template/user-guard/skills/cae-harness/scripts/release_privacy.py",
        "template/user-guard/skills/cae-harness/scripts/_harness/grounding.py",
        "template/user-guard/skills/cae-harness/scripts/_harness/upstream_audit.py",
        "template/user-guard/skills/cae-harness/scripts/_harness/config.py",
        "template/user-guard/skills/cae-harness/scripts/_harness/client_binary.py",
        "template/user-guard/skills/cae-harness/scripts/_harness/__init__.py",
    ):
        return 1

    # L2: 宿主生命周期微内核
    if normalized.startswith("template/user-guard/hooks/"):
        return 2

    # L3: 跨端编排与子代理
    if normalized in (
        "template/user-guard/skills/cae-harness/scripts/peer_agent.py",
        "template/claude/ccswitch_admin.py",
        "template/user-guard/skills/cae-harness/scripts/packet_review.py",
    ):
        return 3

    # L4: 顶层元更新与统领
    if normalized in (
        "install.py",
        "template/user-guard/skills/cae-harness/scripts/cae_harness.py",
        "template/user-guard/skills/fleet-evolve/scripts/fleet_state.py",
        "template/user-guard/skills/fleet-evolve/scripts/release_audit.py",
        "template/user-guard/skills/fleet-evolve/scripts/release_evidence.py",
        "template/user-guard/skills/fleet-evolve/scripts/software_heritage.py",
        "template/user-guard/skills/fleet-evolve/scripts/archive_tsa.py",
        "template/user-guard/skills/fleet-evolve/scripts/history_privacy.py",
        "template/user-guard/skills/fleet-evolve/scripts/fleet_scan.py",
        "template/user-guard/skills/fleet-evolve/scripts/surface_inventory.py",
        "template/user-guard/skills/fleet-evolve/scripts/surface_releases.py",
    ):
        return 4

    raise ValueError(f"未受管的 Python 文件: {rel_path}")


def collect_python_source_files() -> List[Path]:
    """收集仓库主体受管 Python 源码文件，排除 tests、git 与临时运行环境。"""
    ignore_parts = {"tests", ".git", ".agents", "brain", "__pycache__", "venv", ".venv"}
    files = []
    for p in REPO_ROOT.rglob("*.py"):
        if not any(part in p.parts for part in ignore_parts):
            files.append(p)
    return sorted(files)


class AstLayeringOfflineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = collect_python_source_files()
        cls.file_layers: Dict[str, int] = {}
        for f in cls.files:
            rel = f.relative_to(REPO_ROOT).as_posix()
            cls.file_layers[rel] = classify_layer(rel)

    def test_all_repo_python_files_classified(self):
        """断言全仓所有生产 Python 文件均已归入 L0 ~ L4。"""
        self.assertGreaterEqual(len(self.files), 35, "全仓生产 Python 文件数异常偏少")
        layer_counts = {i: 0 for i in range(5)}
        for rel, lvl in self.file_layers.items():
            self.assertIn(lvl, (0, 1, 2, 3, 4), f"未合法分层的文件: {rel}")
            layer_counts[lvl] += 1
        for i in range(5):
            self.assertGreater(layer_counts[i], 0, f"Layer {i} 未映射任何文件")

    def _resolve_target_layer(self, current_file: str, mod_name: str, level: int) -> Tuple[int, str]:
        """解析导入语句对应的目标层级。返回 (-1, 'stdlib') 表示外部/标准库。"""

        top = mod_name.split(".")[0]
        if not level and (top in STDLIB_MODULES or top in OPTIONAL_VENDOR_PACKAGES):
            return -1, "stdlib"

        curr_dir = Path(current_file).parent

        # 1. 显式相对导入 (level > 0)
        if level > 0:
            target_dir = curr_dir
            for _ in range(level - 1):
                target_dir = target_dir.parent
            target_py = (target_dir / (mod_name.replace(".", "/") + ".py")).as_posix()
            if target_py in self.file_layers:
                return self.file_layers[target_py], target_py
            target_init = (target_dir / mod_name.replace(".", "/") / "__init__.py").as_posix()
            if target_init in self.file_layers:
                return self.file_layers[target_init], target_init

            raise AssertionError(f"{current_file}: 无法解析相对导入 {mod_name}")

        # 2. hooks 下的 _lib 导入 (e.g. from _lib.process_guard import ...)
        if top == "_lib":
            sub = mod_name.split(".")[1] if "." in mod_name else "__init__"
            p = f"template/user-guard/hooks/_lib/{sub}.py"
            if p in self.file_layers:
                return self.file_layers[p], p
            raise AssertionError(f"{current_file}: 缺少 {mod_name}")

        # 3. hooks 同级模块名 (e.g. import user_words, import status_guard)
        p_hook = f"template/user-guard/hooks/{top}.py"
        if p_hook in self.file_layers:
            return self.file_layers[p_hook], p_hook

        # 4. _harness 子包导入 (e.g. from _harness.config import ...)
        if top == "_harness":
            sub = mod_name.split(".")[1] if "." in mod_name else "__init__"
            p = f"template/user-guard/skills/cae-harness/scripts/_harness/{sub}.py"
            if p in self.file_layers:
                return self.file_layers[p], p

        # 5. _axiom_lib 子包导入
        if top == "_axiom_lib":
            sub = mod_name.split(".")[1] if "." in mod_name else "__init__"
            p = f"template/user-guard/skills/cae-axioms/scripts/_axiom_lib/{sub}.py"
            if p in self.file_layers:
                return self.file_layers[p], p

        if top in ("_harness","_axiom_lib"):
            raise AssertionError(f"{current_file}: 缺少 {mod_name}")

        # 6. 同目录兄弟模块 (e.g. import axiom_gate from axiom_kernel)
        p_samedir = (curr_dir / f"{top}.py").as_posix()
        if p_samedir in self.file_layers:
            return self.file_layers[p_samedir], p_samedir

        return -1, "external"

    def test_missing_local_imports_are_not_external(self):
        source = "template/user-guard/skills/cae-harness/scripts/_harness/config.py"
        for name, level in (("_facade",1), ("engines",1), ("_harness.dispatch",0), ("_lib.unknown",0)):
            with self.subTest(name=name), self.assertRaises(AssertionError):
                self._resolve_target_layer(source, name, level)

    def test_single_direction_ast_layering_and_no_cycles(self):
        """严格核验五层公理同构架构 AST 单向依赖 (L4 -> L3 -> (L2 | L1) -> L0) 与 0 违规。"""
        violations: List[str] = []
        dep_graph: Dict[str, Set[str]] = {f: set() for f in self.file_layers}

        for p in self.files:
            rel = p.relative_to(REPO_ROOT).as_posix()
            src_layer = self.file_layers[rel]
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))

            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        tgt_layer, tgt_id = self._resolve_target_layer(rel, alias.name, 0)
                        if tgt_layer == -1:
                            continue
                        dep_graph[rel].add(tgt_id)
                        self._check_violation(rel, src_layer, tgt_layer, alias.name, violations)
                elif isinstance(node, ast.ImportFrom):
                    names = ([a.name for a in node.names] if not node.module else
                             [node.module + "." + a.name for a in node.names]
                             if node.module in {"_lib", "_axiom_lib", "_harness"} else [node.module])
                    for mod in names:
                        if mod == "_harness.sync_mirror":
                            # 安装期附送同一份 L2 实现。
                            mod = "_lib.sync_mirror"
                        tgt_layer, tgt_id = self._resolve_target_layer(rel, mod, node.level)
                        if tgt_layer != -1:
                            dep_graph[rel].add(tgt_id)
                            self._check_violation(rel, src_layer, tgt_layer, mod, violations)
                elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
                    if ast.unparse(node.func) in ("__import__", "import_module", "importlib.import_module"):
                        name = node.args[0].value
                        if isinstance(name, str):
                            mod = name.lstrip(".")
                            level, target = self._resolve_target_layer(rel, mod, len(name) - len(mod))
                            if level != -1:
                                dep_graph[rel].add(target)
                                self._check_violation(rel, src_layer, level, mod, violations)

        self.assertEqual(violations, [], f"发现 AST 架构层级导入违背项:\n" + "\n".join(violations))

        # 拓扑无环检查
        visited: Dict[str, int] = {}  # 0: visiting, 1: visited
        cycles: List[str] = []

        def dfs(node: str, path: List[str]):
            visited[node] = 0
            for neighbor in dep_graph.get(node, ()):
                if neighbor not in self.file_layers:
                    continue
                if visited.get(neighbor) == 0:
                    cycles.append(" -> ".join(path + [neighbor]))
                elif neighbor not in visited:
                    dfs(neighbor, path + [neighbor])
            visited[node] = 1

        for f in self.file_layers:
            if f not in visited:
                dfs(f, [f])

        self.assertEqual(cycles, [], f"依赖图中发现循环导入:\n" + "\n".join(cycles))

    def _check_violation(self, rel: str, src_layer: int, tgt_layer: int, mod_name: str, violations: List[str]):
        """严格判定层级导入规则。"""
        # 1. L0 仅依赖标准库
        if src_layer == 0:
            if tgt_layer != 0:
                violations.append(f"L0 违规导入: {rel} (L0) 导入了 L{tgt_layer} 模块 {mod_name}")
        # 2. L1 仅依赖 L0 与同层 L1，严禁导入 L2/L3/L4
        elif src_layer == 1:
            if tgt_layer > 1:
                violations.append(f"L1 违规导入: {rel} (L1) 导入了 L{tgt_layer} 模块 {mod_name} (禁止导入 L2/L3/L4)")
        # 3. L2 仅依赖 L0 与同层 L2，与 L1 零耦合，严禁导入 L3/L4
        elif src_layer == 2:
            if tgt_layer == 1:
                violations.append(f"L2-L1 耦合违背: {rel} (L2) 导入了 L1 模块 {mod_name} (L2 与 L1 必须零耦合)")
            elif tgt_layer > 2:
                violations.append(f"L2 违规导入: {rel} (L2) 导入了 L{tgt_layer} 模块 {mod_name} (严禁导入 L3/L4)")
        # 4. L3 仅依赖 L2/L1/L0 与同层 L3，严禁导入 L4
        elif src_layer == 3:
            if tgt_layer == 4:
                violations.append(f"L3 逆向依赖: {rel} (L3) 导入了顶层 L4 模块 {mod_name}")


if __name__ == "__main__":
    unittest.main()

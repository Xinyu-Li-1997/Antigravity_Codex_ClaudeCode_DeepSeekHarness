# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""V6.0.4 离线回归测试：cae-axioms 经 WSL 调用 Lean 的传输层机制。

纯离线执行（以模拟子进程替代真实 WSL 与 Lean），核验：
1. `wsl --list --verbose` 的 UTF-16 与 UTF-8 输出解析及默认发行版识别；
2. 发行版三级选择规则：环境变量严格指定、非容器默认发行版、首个非容器发行版；
3. lean 定位与元数据探测合并为单次 WSL 调用，且显式携带 `-d <发行版>`；
4. 探测失败按超时、WSL 不可用、缺少 python3、lean 执行失败分类，报告不再把超时误报为工具链缺失；
5. 任何探测失败均判定不通过（失败关闭），核验结论语义保持不变。
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "template" / "user-guard" / "skills" / "cae-axioms" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from _axiom_lib import lean_gate  # noqa: E402


def _completed(stdout: object = "", stderr: object = "", returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=["mock"], returncode=returncode, stdout=stdout, stderr=stderr)


def _list_verbose_bytes(text: str, *, utf16: bool = True) -> bytes:
    return ("\ufeff" + text).encode("utf-16-le") if utf16 else text.encode("utf-8")


_LIST_DOCKER_DEFAULT = (
    "  NAME                   STATE           VERSION\n"
    "* docker-desktop         Running         2\n"
    "  docker-desktop-data    Stopped         2\n"
    "  Ubuntu-24.04           Stopped         2\n"
    "  Debian                 Stopped         2\n"
)
_LIST_UBUNTU_DEFAULT = (
    "  NAME            STATE           VERSION\n"
    "* Ubuntu-24.04    Running         2\n"
    "  podman-machine-default    Stopped   2\n"
)


class TestWslDistroSelection(unittest.TestCase):
    def setUp(self) -> None:
        self.which = mock.patch.object(lean_gate.shutil, "which", return_value="wsl.exe")
        self.which.start()
        self.addCleanup(self.which.stop)

    def _select(self, listing: bytes, env: dict) -> tuple:
        with mock.patch.dict(lean_gate.os.environ, env, clear=False), \
             mock.patch.object(lean_gate.subprocess, "run", return_value=_completed(stdout=listing)) as run_mock:
            if "CAE_AXIOMS_WSL_DISTRO" not in env:
                lean_gate.os.environ.pop("CAE_AXIOMS_WSL_DISTRO", None)
            distro, info = lean_gate._select_wsl_distro()
        return distro, info, run_mock

    def test_parse_utf16_and_utf8_listing(self) -> None:
        for utf16 in (True, False):
            text = lean_gate._decode_wsl_list_output(_list_verbose_bytes(_LIST_UBUNTU_DEFAULT, utf16=utf16))
            default, names = lean_gate._parse_wsl_list_verbose(text)
            self.assertEqual(default, "Ubuntu-24.04")
            self.assertEqual(names, ["Ubuntu-24.04", "podman-machine-default"])

    def test_default_distro_used_when_not_container(self) -> None:
        distro, info, run_mock = self._select(_list_verbose_bytes(_LIST_UBUNTU_DEFAULT), {})
        self.assertEqual(distro, "Ubuntu-24.04")
        self.assertEqual(info["selection"], "default")
        self.assertEqual(run_mock.call_args.args[0][1:], ["--list", "--verbose"])

    def test_container_default_skipped_for_first_non_container(self) -> None:
        distro, info, _ = self._select(_list_verbose_bytes(_LIST_DOCKER_DEFAULT), {})
        self.assertEqual(distro, "Ubuntu-24.04")
        self.assertEqual(info["selection"], "first_non_container")
        self.assertEqual(info["default"], "docker-desktop")

    def test_env_override_is_strict(self) -> None:
        distro, info, _ = self._select(_list_verbose_bytes(_LIST_DOCKER_DEFAULT), {"CAE_AXIOMS_WSL_DISTRO": "Debian"})
        self.assertEqual(distro, "Debian")
        self.assertEqual(info["selection"], "env")
        missing, info_missing, _ = self._select(_list_verbose_bytes(_LIST_DOCKER_DEFAULT), {"CAE_AXIOMS_WSL_DISTRO": "Fedora"})
        self.assertIsNone(missing)
        self.assertEqual(info_missing["failure"], "wsl_distro_not_found")

    def test_only_container_distros_yields_no_usable_distro(self) -> None:
        listing = "  NAME              STATE      VERSION\n* docker-desktop    Running    2\n  rancher-desktop   Stopped    2\n"
        distro, info, _ = self._select(_list_verbose_bytes(listing), {})
        self.assertIsNone(distro)
        self.assertEqual(info["failure"], "wsl_no_usable_distro")

    def test_list_timeout_classified(self) -> None:
        with mock.patch.object(lean_gate.subprocess, "run", side_effect=subprocess.TimeoutExpired(cmd="wsl", timeout=30)):
            distro, info = lean_gate._select_wsl_distro()
        self.assertIsNone(distro)
        self.assertEqual(info["failure"], "probe_timeout")


class TestWslLeanProbe(unittest.TestCase):
    def test_single_call_with_explicit_distro(self) -> None:
        payload = {"lean_exe": "/opt/elan/bin/lean", "version": "Lean (version 4.36.0)", "libdir": "/opt/lean/lib/lean"}
        with mock.patch.object(lean_gate.subprocess, "run", return_value=_completed(stdout=json.dumps(payload) + "\n")) as run_mock:
            probe = lean_gate._probe_wsl_lean_toolchain("Ubuntu-24.04")
        self.assertEqual(run_mock.call_count, 1, "lean 定位与元数据探测必须合并为单次 WSL 调用")
        cmd = run_mock.call_args.args[0]
        self.assertEqual(cmd[:4], ["wsl", "-d", "Ubuntu-24.04", "--exec"])
        self.assertEqual(run_mock.call_args.kwargs["timeout"], lean_gate._WSL_METADATA_PROBE_TIMEOUT_SEC)
        self.assertGreaterEqual(lean_gate._WSL_METADATA_PROBE_TIMEOUT_SEC, 60)
        self.assertIsNone(probe["failure"])
        self.assertEqual(probe["libdir"], "/opt/lean/lib/lean")
        self.assertEqual(probe["lean_exe"], "/opt/elan/bin/lean")

    def test_failure_classification(self) -> None:
        cases = [
            (subprocess.TimeoutExpired(cmd="wsl", timeout=60), "probe_timeout"),
            (OSError("wsl missing"), "wsl_unavailable"),
            (_completed(stdout="", stderr="/bin/sh: python3: not found", returncode=127), "wsl_python3_missing"),
            (_completed(stdout="garbage", stderr="", returncode=1), "wsl_transport_failed"),
            (_completed(stdout=json.dumps({"lean_exe": None, "failure": "lean_not_found"}) + "\n"), "lean_not_found"),
            (_completed(stdout=json.dumps({"lean_exe": "/x/lean", "libdir": None, "failure": "lean_exec_failed"}) + "\n"), "lean_exec_failed"),
            (_completed(stdout=json.dumps({"lean_exe": "/x/lean", "failure": "probe_timeout"}) + "\n"), "probe_timeout"),
        ]
        for outcome, expected in cases:
            with self.subTest(expected=expected):
                kwargs = {"side_effect": outcome} if isinstance(outcome, BaseException) else {"return_value": outcome}
                with mock.patch.object(lean_gate.subprocess, "run", **kwargs):
                    probe = lean_gate._probe_wsl_lean_toolchain("Ubuntu-24.04")
                self.assertEqual(probe["failure"], expected)
                self.assertIsNone(probe["libdir"])
                self.assertIn("elapsed_sec", probe)

    def test_native_probe_timeout_not_reported_as_missing_toolchain(self) -> None:
        with mock.patch.object(lean_gate.subprocess, "run", side_effect=subprocess.TimeoutExpired(cmd="lean", timeout=30)):
            diag: dict = {}
            ver, libdir = lean_gate._probe_lean_version_and_libdir(lean_exe="lean", use_wsl=False, diagnostics=diag)
        self.assertIsNone(ver)
        self.assertIsNone(libdir)
        self.assertEqual(diag["failure"], "probe_timeout")


class TestAuditReportsClassifiedFailure(unittest.TestCase):
    def _audit_wsl(self, distro_result: tuple, probe_result: dict) -> dict:
        with tempfile.TemporaryDirectory(prefix="v604-wsl-") as tmp:
            d = Path(tmp)
            (d / "Clean.lean").write_text("theorem ok_c : 1 = 1 := rfl\n", encoding="utf-8")
            with mock.patch.object(lean_gate, "_select_wsl_distro", return_value=distro_result), \
                 mock.patch.object(lean_gate, "_probe_wsl_lean_toolchain", return_value=probe_result), \
                 mock.patch.object(lean_gate, "_run_kernel_audit_wsl") as audit_mock:
                rep = lean_gate.audit_lean_suite(d, run_lean=True, wsl_lean=True)
                self.assertFalse(audit_mock.called, "探测失败时不得启动内核审计")
        return rep

    def test_timeout_reported_as_probe_timeout(self) -> None:
        probe = {"transport": "wsl", "lean_exe": "/x/lean", "version": None, "libdir": None,
                 "failure": "probe_timeout", "detail": "超时", "stderr_tail": "", "elapsed_sec": 61.0}
        rep = self._audit_wsl(("Ubuntu-24.04", {"selected": "Ubuntu-24.04", "selection": "default"}), probe)
        self.assertFalse(rep["ok"])
        codes = {v["code"] for v in rep["violations"]}
        self.assertIn("LEAN_PROBE_TIMEOUT", codes)
        self.assertNotIn("LEAN_LIBDIR_UNAVAILABLE", codes)
        self.assertEqual(rep["lean_compiler"]["status"], "failed")
        self.assertEqual(rep["lean_compiler"]["wsl_distro"], "Ubuntu-24.04")
        self.assertEqual(rep["lean_compiler"]["probe"]["elapsed_sec"], 61.0)

    def test_no_distro_reported_without_launching_wsl_probe(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v604-wsl-") as tmp:
            d = Path(tmp)
            (d / "Clean.lean").write_text("theorem ok_c : 1 = 1 := rfl\n", encoding="utf-8")
            info = {"selected": None, "failure": "wsl_distro_not_found", "detail": "CAE_AXIOMS_WSL_DISTRO=Fedora 未安装"}
            with mock.patch.object(lean_gate, "_select_wsl_distro", return_value=(None, info)), \
                 mock.patch.object(lean_gate, "_probe_wsl_lean_toolchain") as probe_mock:
                rep = lean_gate.audit_lean_suite(d, run_lean=True, wsl_lean=True)
            self.assertFalse(probe_mock.called)
        self.assertFalse(rep["ok"])
        self.assertIn("WSL_DISTRO_NOT_FOUND", {v["code"] for v in rep["violations"]})

    def test_lean_not_found_keeps_not_installed_status(self) -> None:
        probe = {"transport": "wsl", "lean_exe": None, "version": None, "libdir": None,
                 "failure": "lean_not_found", "detail": None, "stderr_tail": "", "elapsed_sec": 3.0}
        rep = self._audit_wsl(("Ubuntu-24.04", {"selected": "Ubuntu-24.04", "selection": "default"}), probe)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["lean_compiler"]["status"], "not_installed")

    def test_success_passes_distro_to_kernel_audit(self) -> None:
        probe = {"transport": "wsl", "lean_exe": "/x/lean", "version": "Lean (version 4.36.0)", "libdir": "/x/lib",
                 "failure": None, "detail": None, "stderr_tail": "", "elapsed_sec": 4.2}
        with tempfile.TemporaryDirectory(prefix="v604-wsl-") as tmp:
            d = Path(tmp)
            (d / "Clean.lean").write_text("theorem ok_c : 1 = 1 := rfl\n", encoding="utf-8")
            with mock.patch.object(lean_gate, "_select_wsl_distro", return_value=("Ubuntu-24.04", {"selected": "Ubuntu-24.04"})), \
                 mock.patch.object(lean_gate, "_probe_wsl_lean_toolchain", return_value=probe), \
                 mock.patch.object(lean_gate, "_run_kernel_audit_wsl", return_value={"ok": False, "stage": "wsl_transport", "modules": []}) as audit_mock:
                lean_gate.audit_lean_suite(d, run_lean=True, wsl_lean=True)
        self.assertTrue(audit_mock.called)
        self.assertEqual(audit_mock.call_args.kwargs["wsl_distro"], "Ubuntu-24.04")
        self.assertEqual(audit_mock.call_args.kwargs["libdir"], "/x/lib")


if __name__ == "__main__":
    unittest.main()

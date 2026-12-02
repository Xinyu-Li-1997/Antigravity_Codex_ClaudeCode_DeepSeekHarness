# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""CLI hook resource limits and noninteractive subprocess defaults (zero dependency on user_words)."""

import math
import os
import signal
import sys
import threading
from contextlib import suppress
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

try:
    from . import uguard_core as _core
except ImportError:
    import uguard_core as _core  # type: ignore[no-redef]

_DEFAULT_WALL_TIMEOUT_SEC = 12.0
_DEFAULT_MAX_RSS_MIB = 1024

# 按生命周期事件感知默认墙钟预算（均严格低于三端 hooks.json 宿主上限：SessionStart/PreInvocation 30-45s，PreToolUse/Stop 15s，PostCompact/UserPromptSubmit 10s）
_EVENT_DEFAULT_WALL_TIMEOUT_SEC: Dict[str, float] = {
    k: float(v) for k, v in _core.DEFAULT_EVENT_WALL_TIMEOUTS.items()
}


class _LegacyUserWordsShim:
    """零导入兼容垫片：仅承接历史单测对 process_guard.user_words.get_runtime_tunables 的直接覆写，绝不反向导入 user_words。"""

    get_runtime_tunables = None


user_words = _LegacyUserWordsShim()


def _parse_pos_finite_float(raw: Any) -> Optional[float]:
    if isinstance(raw, bool):
        return None
    with suppress(TypeError, ValueError, OverflowError):
        val = float(raw)
        if math.isfinite(val) and val > 0:
            return val
    return None


def _global_profile_candidates() -> List[Path]:
    home = Path.home()
    codex_home = Path(os.environ.get("CODEX_HOME") or (home / ".codex")).expanduser()
    claude_home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude")).expanduser()
    dsh_home = Path(os.environ.get("DSH_HOME") or (home / ".dsh")).expanduser()
    return [
        home / ".gemini" / "config" / "plugins" / "user-guard" / "skills" / "cae-harness" / "fleet_profile.json",
        home / ".gemini" / "antigravity" / "plugins" / "user-guard" / "skills" / "cae-harness" / "fleet_profile.json",
        codex_home / "skills" / "cae-harness" / "fleet_profile.json",
        claude_home / "skills" / "cae-harness" / "fleet_profile.json",
        dsh_home / "skills" / "cae-harness" / "fleet_profile.json",
    ]


def _load_hook_safety_config(hooks_dir: Path) -> Dict[str, Any]:
    # 1) 兼容单测显式覆写 process_guard.user_words.get_runtime_tunables
    shim_fn = getattr(user_words, "get_runtime_tunables", None)
    if callable(shim_fn):
        raw = shim_fn("loop_guards", hooks_dir)
        hs = raw.get("hook_safety") if isinstance(raw, dict) else None
        return hs if isinstance(hs, dict) else {}

    # 2) 若调用方测试进程已导入 user_words 且对 get_runtime_tunables 打了补丁/mock，按其返回为准（绝不主动 import user_words）
    loaded_uw = sys.modules.get("user_words")
    if loaded_uw is not None:
        uw_fn = getattr(loaded_uw, "get_runtime_tunables", None)
        if callable(uw_fn) and getattr(uw_fn, "__module__", None) != getattr(loaded_uw, "__name__", "user_words"):
            raw = uw_fn("loop_guards", hooks_dir)
            hs = raw.get("hook_safety") if isinstance(raw, dict) else None
            return hs if isinstance(hs, dict) else {}

    # 3) 正常路径：直接经 uguard_core 读取 fleet_profile.json + fleet_profile.local.json（hook_safety 只紧不松）
    doc: Optional[Dict[str, Any]] = None
    env_override = os.environ.get("CAE_FLEET_PROFILE", "").strip()
    if env_override:
        allow_sibling = bool(os.environ.get("CAE_FLEET_PROFILE_LOCAL", "").strip())
        doc = _core.try_load_profile_with_local(
            Path(env_override).expanduser(),
            require_base_schema_version=False,
            clamp_safety=True,
            allow_sibling_local=allow_sibling,
        )
    else:
        anchor = Path(hooks_dir).resolve() if hooks_dir is not None else Path(__file__).resolve().parent.parent
        candidates = [
            anchor.parent / "skills" / "cae-harness" / "fleet_profile.json",
            anchor / "fleet_profile.json",
            *_global_profile_candidates(),
        ]
        for cand in candidates:
            doc = _core.try_load_profile_with_local(
                cand,
                require_base_schema_version=True,
                clamp_safety=True,
            )
            if doc is not None:
                break
    if not isinstance(doc, dict):
        return {}
    rt = doc.get("runtime_tunables")
    if not isinstance(rt, dict):
        return {}
    lg = rt.get("loop_guards")
    hs = lg.get("hook_safety") if isinstance(lg, dict) else None
    if not isinstance(hs, dict):
        hs = rt.get("hook_safety")
    return hs if isinstance(hs, dict) else {}


def _resolve_wall_timeout_sec(
    config: Dict[str, Any],
    *,
    explicit_wall_timeout_sec: Optional[float],
    event_name: str,
) -> float:
    explicit = _parse_pos_finite_float(explicit_wall_timeout_sec)
    if explicit is not None:
        return explicit
    ev = str(event_name or "").strip()
    ev_default = _EVENT_DEFAULT_WALL_TIMEOUT_SEC.get(ev, _DEFAULT_WALL_TIMEOUT_SEC) if ev else _DEFAULT_WALL_TIMEOUT_SEC
    if ev:
        ev_map = config.get("event_wall_timeout_sec")
        if isinstance(ev_map, dict) and ev in ev_map:
            ev_val = _parse_pos_finite_float(ev_map.get(ev))
            if ev_val is not None:
                if ev in _EVENT_DEFAULT_WALL_TIMEOUT_SEC:
                    return min(ev_val, ev_default)
                return ev_val
    cfg_wall = _parse_pos_finite_float(config.get("wall_timeout_sec"))
    if cfg_wall is not None:
        if not ev:
            return cfg_wall
        if ev in _EVENT_DEFAULT_WALL_TIMEOUT_SEC:
            # 本机显式收紧（< 全局默认 12s）时遵循只紧不松原则且不突破该事件宿主上限；
            # 其余情况按事件感知默认值执行，避免 PostCompact/UserPromptSubmit 超过 10s 宿主上限。
            if cfg_wall < _DEFAULT_WALL_TIMEOUT_SEC:
                return min(cfg_wall, ev_default)
            return ev_default
        return cfg_wall
    return ev_default


def _limit_address_space(cap: int):
    with suppress(ImportError, AttributeError, OSError, ValueError, OverflowError, IndexError):
        import resource

        # RLIMIT_AS limits virtual address space, including mappings outside RSS.
        with open("/proc/self/statm", encoding="ascii") as stats:
            used = int(stats.readline(128).split()[0]) * os.sysconf("SC_PAGE_SIZE")
        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        if (0 < used < cap and (soft == resource.RLIM_INFINITY or cap < soft)
                and (hard == resource.RLIM_INFINITY or cap <= hard)):
            resource.setrlimit(resource.RLIMIT_AS, (cap, hard))
            return resource, (soft, hard)
    return None, None


class _SelfGuardCleanup:
    def __init__(self, close, disarm=None, set_timeout_stdout=None):
        self.close = close
        self._disarm = disarm
        self._set_timeout_stdout = set_timeout_stdout

    def set_timeout_stdout(
        self,
        data: Optional[Union[bytes, str]],
        exit_code: Optional[int] = None,
    ) -> None:
        """动态更新超时兜底 stdout 字节（与退出码）；支持省略 --event 时在载荷识别出 PreToolUse 后即时武装。"""
        if callable(self._set_timeout_stdout):
            self._set_timeout_stdout(data, exit_code)

    def disarm(self) -> bool:
        """在向 stdout 写出正常 JSON 前原子撤防超时看门狗；返回 True 表示尚未触发超时兜底输出。"""
        if callable(self._disarm):
            return bool(self._disarm())
        self.close()
        return True

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def _normalize_timeout_fallback(
    timeout_stdout_bytes: Optional[Union[bytes, str]],
    timeout_exit_code: Optional[int] = None,
) -> Tuple[Optional[bytes], int]:
    out_bytes: Optional[bytes] = None
    if timeout_stdout_bytes:
        out_bytes = (
            timeout_stdout_bytes.encode("utf-8")
            if isinstance(timeout_stdout_bytes, str)
            else bytes(timeout_stdout_bytes)
        )
    if isinstance(timeout_exit_code, int) and not isinstance(timeout_exit_code, bool):
        exit_code = timeout_exit_code
    else:
        exit_code = 0 if out_bytes else 1
    return out_bytes, exit_code


def install_hook_self_guard(
    hooks_dir: Path,
    *,
    wall_timeout_sec: Optional[float] = None,
    max_rss_mib: Optional[int] = None,
    event_name: str = "",
    timeout_stdout_bytes: Optional[Union[bytes, str]] = None,
    timeout_exit_code: Optional[int] = None,
) -> _SelfGuardCleanup:
    config = _load_hook_safety_config(hooks_dir) if (wall_timeout_sec is None or max_rss_mib is None) else {}
    seconds = _resolve_wall_timeout_sec(
        config,
        explicit_wall_timeout_sec=wall_timeout_sec,
        event_name=event_name,
    )
    rss_raw = max_rss_mib if max_rss_mib is not None else config.get("max_rss_mib")
    rss_mib = _core.coerce_pos_int(rss_raw, _DEFAULT_MAX_RSS_MIB)

    guard_lock = threading.Lock()
    state: Dict[str, Any] = {
        "disarmed": False,
        "timed_out": False,
        "fallback": _normalize_timeout_fallback(timeout_stdout_bytes, timeout_exit_code),
    }

    def timeout(*_signal_args):
        if os.name == "nt":
            with guard_lock:
                if state["disarmed"] or state["timed_out"]:
                    return
                state["timed_out"] = True
                fb_bytes, fb_exit = state["fallback"]
                try:
                    if fb_bytes:
                        with suppress(OSError):
                            os.write(1, fb_bytes)
                    with suppress(OSError):
                        os.write(2, b"user-guard: hook wall-clock timeout\n")
                finally:
                    os._exit(fb_exit)
        else:
            # POSIX SIGALRM 在主线程同步触发，绝不在回调内争抢非重入锁；直接写底层 fd 后 os._exit，
            # 防止 Python atexit / stdout 缓冲区二次刷出导致双 JSON 拼接。
            if state["disarmed"] or state["timed_out"]:
                return
            state["timed_out"] = True
            fb_bytes, fb_exit = state["fallback"]
            try:
                if fb_bytes:
                    with suppress(OSError):
                        os.write(1, fb_bytes)
                with suppress(OSError):
                    os.write(2, b"user-guard: hook wall-clock timeout\n")
            finally:
                os._exit(fb_exit)

    if os.name == "nt":
        timer = threading.Timer(seconds, timeout)
        timer.daemon = True
        timer.start()

        def _set_timeout_stdout_nt(
            data: Optional[Union[bytes, str]],
            new_exit_code: Optional[int] = None,
        ) -> None:
            fb = _normalize_timeout_fallback(data, new_exit_code)
            with guard_lock:
                if not state["disarmed"] and not state["timed_out"]:
                    state["fallback"] = fb

        def _disarm_nt() -> bool:
            with guard_lock:
                if state["timed_out"]:
                    return False
                state["disarmed"] = True
                timer.cancel()
                return True

        def _close_nt() -> None:
            _disarm_nt()

        return _SelfGuardCleanup(_close_nt, disarm=_disarm_nt, set_timeout_stdout=_set_timeout_stdout_nt)
    if os.name == "posix":
        res_mod, prev_rlimit = None, None
        with suppress(OverflowError):
            lim_res = _limit_address_space(rss_mib * 1024**2)
            if isinstance(lim_res, tuple) and len(lim_res) == 2:
                res_mod, prev_rlimit = lim_res
        if threading.current_thread() is threading.main_thread():
            with suppress(AttributeError, OSError, ValueError, OverflowError):
                prev = signal.signal(signal.SIGALRM, timeout)
                old_timer = signal.setitimer(signal.ITIMER_REAL, seconds)
                old_delay, old_interval = (
                    old_timer
                    if isinstance(old_timer, tuple) and len(old_timer) == 2
                    else (0.0, 0.0)
                )

                def _set_timeout_stdout_posix(
                    data: Optional[Union[bytes, str]],
                    new_exit_code: Optional[int] = None,
                ) -> None:
                    fb = _normalize_timeout_fallback(data, new_exit_code)
                    if not state["disarmed"] and not state["timed_out"]:
                        state["fallback"] = fb

                def _disarm_posix() -> bool:
                    if not state["disarmed"]:
                        with suppress(AttributeError, OSError, ValueError):
                            signal.setitimer(signal.ITIMER_REAL, 0)
                        state["disarmed"] = True
                        with suppress(AttributeError, OSError, ValueError):
                            signal.signal(signal.SIGALRM, prev)
                            if old_delay or old_interval:
                                signal.setitimer(signal.ITIMER_REAL, old_delay, old_interval)
                    return not state["timed_out"]

                def _reset_posix() -> None:
                    _disarm_posix()
                    if res_mod is not None and prev_rlimit is not None:
                        with suppress(OSError, ValueError):
                            res_mod.setrlimit(res_mod.RLIMIT_AS, prev_rlimit)

                return _SelfGuardCleanup(
                    _reset_posix,
                    disarm=_disarm_posix,
                    set_timeout_stdout=_set_timeout_stdout_posix,
                )
        if res_mod is not None and prev_rlimit is not None:
            return _SelfGuardCleanup(lambda: res_mod.setrlimit(res_mod.RLIMIT_AS, prev_rlimit))
    return _SelfGuardCleanup(lambda: None)


def apply_noninteractive_env(env: dict) -> dict:
    return {"GIT_PAGER": "cat", "PAGER": "cat", "LESS": "-FRX",
            "GCM_INTERACTIVE": "never", "HWLOC_COMPONENTS": "-gl", **env}

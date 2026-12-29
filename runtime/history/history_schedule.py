# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""按用户环境登记与平滑迁移私人历史补扫定时任务（Windows 计划任务与 Linux systemd-user）。"""

from __future__ import annotations

import csv
import errno
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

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


def _invoke(args: list[str]) -> str:
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    if result.returncode:
        status = len(args) > 2 and args[:2] == ["systemctl", "--user"] and args[2] in ("is-enabled", "is-active")
        raise subprocess.CalledProcessError(result.returncode, args, output=result.stdout if status else None)
    data = result.stdout
    if os.name == "nt" and "/XML" not in args:
        return data.decode("oem", errors="replace")
    if b"\x00" in data[:50]:
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        if os.name != "nt":
            raise
        return data.decode("oem")


def _identity(script: Path) -> tuple[str, list[str]]:
    name = "cae-history-" + hashlib.sha256(os.fsencode(str(Path.home().resolve()))).hexdigest()[:16]
    return name, [sys.executable, "-B", "-X", "utf8", str(Path(script).resolve()), "sync"]


def _timing(interval_minutes: int | None = None, daily: str | None = None) -> dict[str, int | str | None]:
    if daily is not None:
        if interval_minutes is not None or not isinstance(daily, str) or not re.fullmatch(
            r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", daily
        ):
            raise ValueError("每日时间须为 HH:MM，不可同时设置间隔")
    elif type(interval_minutes) is not int or not 1 <= interval_minutes <= 1439:
        raise ValueError("间隔须为 1 至 1439 分钟的整数")
    return {"interval_minutes": interval_minutes, "daily": daily}


_EMPTY: dict[str, int | str | None] = {"interval_minutes": None, "daily": None}


_SERVICE_UNIT_PREFIX = (
    "[Unit]\nDescription=Private project history update\n[Service]\nType=oneshot\n"
    "UMask=0077\nStandardOutput=null\nExecStart="
)


def _interpreters_equivalent(task_bin: str, cur_bin: str, *, windows: bool) -> bool:
    """纯只读判定已登记解释器与当前解释器是否解析至同一可执行程序或 Windows 同目录 python/pythonw。"""
    if not task_bin or not cur_bin:
        return False
    try:
        p_task = core.strip_win_extended_drive(Path(task_bin))
        if not p_task.is_absolute():
            return False
        p_cur = core.strip_win_extended_drive(Path(cur_bin))
        if not p_cur.is_absolute():
            found_cur = shutil.which(cur_bin)
            if not found_cur:
                return False
            p_cur = core.strip_win_extended_drive(Path(found_cur))
            if not p_cur.is_absolute():
                return False
        if not (core.win_fs_path(p_task).is_file() and core.win_fs_path(p_cur).is_file()):
            return False
        r_task = p_task.resolve()
        r_cur = p_cur.resolve()
    except OSError:
        return False
    if r_task == r_cur:
        return True
    if windows:
        win_py = {"python.exe", "pythonw.exe"}
        if r_task.parent == r_cur.parent and r_task.name.casefold() in win_py and r_cur.name.casefold() in win_py:
            return True
    return False


def _split_windows_cmdline(cmdline: str) -> list[str] | None:
    """按 Windows list2cmdline 规则解析参数串；含控制字符或未闭合引号时返回 None。"""
    if any(ord(c) < 32 and c != "\t" for c in cmdline):
        return None
    tokens: list[str] = []
    i = 0
    n = len(cmdline)
    while i < n:
        while i < n and cmdline[i] in (" ", "\t"):
            i += 1
        if i >= n:
            break
        buf: list[str] = []
        in_quotes = False
        while i < n:
            ch = cmdline[i]
            if ch == "\\":
                bs = 0
                while i < n and cmdline[i] == "\\":
                    bs += 1
                    i += 1
                if i < n and cmdline[i] == '"':
                    buf.append("\\" * (bs // 2))
                    if bs % 2 == 1:
                        buf.append('"')
                        i += 1
                    else:
                        if in_quotes and i + 1 < n and cmdline[i + 1] == '"':
                            buf.append('"')
                            i += 2
                        else:
                            in_quotes = not in_quotes
                            i += 1
                else:
                    buf.append("\\" * bs)
            elif ch == '"':
                if in_quotes and i + 1 < n and cmdline[i + 1] == '"':
                    buf.append('"')
                    i += 2
                else:
                    in_quotes = not in_quotes
                    i += 1
            elif not in_quotes and ch in (" ", "\t"):
                break
            else:
                buf.append(ch)
                i += 1
        if in_quotes:
            return None
        tokens.append("".join(buf))
    return tokens


def _split_systemd_exec(exec_line: str) -> list[str] | None:
    """解析经 _unit_arg 转义的 systemd ExecStart 命令行，拒绝控制字符与未转义占位符。"""
    if not exec_line or exec_line[0] in ("-", "@", "+", "!", ":") or any(ord(c) < 32 and c != "\t" for c in exec_line):
        return None
    tokens: list[str] = []
    i = 0
    n = len(exec_line)
    while i < n:
        while i < n and exec_line[i] in (" ", "\t"):
            i += 1
        if i >= n:
            break
        if exec_line[i] == '"':
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                ch = exec_line[i]
                if ch == '"':
                    i += 1
                    closed = True
                    break
                if ch == "\\":
                    if i + 1 >= n or exec_line[i + 1] not in ("\\", '"'):
                        return None
                    buf.append(exec_line[i + 1])
                    i += 2
                elif ch in ("%", "$"):
                    if i + 1 >= n or exec_line[i + 1] != ch:
                        return None
                    buf.append(ch)
                    i += 2
                else:
                    buf.append(ch)
                    i += 1
            if not closed or (i < n and exec_line[i] not in (" ", "\t")):
                return None
            tokens.append("".join(buf))
        else:
            buf = []
            while i < n and exec_line[i] not in (" ", "\t"):
                ch = exec_line[i]
                if ch in ('"', "'", "\\"):
                    return None
                if ch in ("%", "$"):
                    if i + 1 >= n or exec_line[i + 1] != ch:
                        return None
                    buf.append(ch)
                    i += 2
                else:
                    buf.append(ch)
                    i += 1
            tokens.append("".join(buf))
    return tokens


def _opencode_config_root(home: Path) -> Path:
    override = os.environ.get("OPENCODE_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if os.name != "nt":
        xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
        if xdg:
            return Path(xdg).expanduser() / "opencode"
    return home / ".config" / "opencode"


def _managed_history_script_paths() -> set[Path]:
    home = Path.home()
    roots = (
        home / ".gemini" / "config" / "plugins" / "user-guard",
        Path(os.environ.get("CODEX_HOME") or (home / ".codex")).expanduser(),
        Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude")).expanduser(),
        Path(os.environ.get("DSH_HOME") or (home / ".dsh")).expanduser(),
        _opencode_config_root(home),
    )
    paths: set[Path] = set()
    for root in roots:
        cand = root / "skills" / "cae-history" / "scripts" / "cae_history.py"
        if core.is_safe_local_path(cand):
            try:
                paths.add(cand.resolve())
            except OSError:
                pass
    return paths


_HISTORY_SCRIPT_BUNDLE = (
    "cae_history.py",
    "history_core.py",
    "history_sanitize.py",
    "history_sources.py",
    "history_collect.py",
    "history_store.py",
    "history_query.py",
    "history_schedule.py",
    "transcript_events.py",
    "core.py",
)


def _resolve_history_bundle_file(script_dir: Path, mod_name: str) -> Path | None:
    direct = core.strip_win_extended_drive(script_dir / mod_name).expanduser().absolute()
    if core.is_safe_local_path(direct) and core.win_fs_path(direct).is_file():
        return direct
    if mod_name == "core.py":
        repo_l0 = core.strip_win_extended_drive(script_dir.parent / "l0_core" / "core.py").expanduser().absolute()
        if core.is_safe_local_path(repo_l0) and core.win_fs_path(repo_l0).is_file():
            return repo_l0
    return None


def _file_sha256(path: Path) -> bytes:
    return hashlib.sha256(core.read_bounded_bytes(path)).digest()


def _scripts_equivalent(raw_script: str, cur_script: Path) -> bool:
    """纯只读判定任务脚本及其平铺运行期模块均属于同源或五端受管目录且字节内容一致。"""
    if not raw_script:
        return False
    cand = core.strip_win_extended_drive(Path(raw_script))
    if not cand.is_absolute() or cand.name != "cae_history.py":
        return False
    cur_clean = core.strip_win_extended_drive(cur_script).expanduser().absolute()
    if not (core.is_safe_local_path(cand) and core.win_fs_path(cand).is_file()):
        return False
    if not (core.is_safe_local_path(cur_clean) and core.win_fs_path(cur_clean).is_file()):
        return False
    try:
        cand_res = cand.resolve()
        cur_res = Path(cur_script).resolve()
        if cand_res.name != "cae_history.py" or cur_res.name != "cae_history.py":
            return False
        if cand_res == cur_res:
            return True
        if cand_res not in _managed_history_script_paths():
            return False
        if _file_sha256(cand_res) != _file_sha256(cur_res):
            return False
        cur_siblings = {m: _resolve_history_bundle_file(cur_res.parent, m) for m in _HISTORY_SCRIPT_BUNDLE[1:]}
        cand_siblings = {m: _resolve_history_bundle_file(cand_res.parent, m) for m in _HISTORY_SCRIPT_BUNDLE[1:]}
        for mod_name in _HISTORY_SCRIPT_BUNDLE[1:]:
            p_cur = cur_siblings[mod_name]
            p_cand = cand_siblings[mod_name]
            if p_cur is None or p_cand is None:
                return False
            if _file_sha256(p_cand) != _file_sha256(p_cur):
                return False
        return True
    except (OSError, ValueError):
        return False


def _scheduled_sync_args(timing: dict[str, int | str | None]) -> list[str]:
    if timing.get("daily"):
        return ["sync", "--scheduled", "--daily", str(timing["daily"])]
    return ["sync", "--scheduled", "--interval-minutes", str(timing["interval_minutes"])]


def _is_valid_sync_tail(tail: list[str]) -> bool:
    if tail == ["sync"]:
        return True
    if len(tail) == 4 and tail[:2] == ["sync", "--scheduled"]:
        if tail[2] == "--interval-minutes" and re.fullmatch(r"[0-9]{1,4}", tail[3]):
            return 1 <= int(tail[3]) <= 1439
        if tail[2] == "--daily" and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", tail[3]):
            return True
    return False


def _is_equivalent_windows_command(
    binary: str,
    arguments: str,
    working_dir: str,
    *,
    cur_bins: tuple[str, ...],
    script: Path,
) -> bool:
    """判定 Windows 计划任务动作是否与当前解释器及受管历史脚本等价。"""
    if working_dir:
        return False
    tokens = _split_windows_cmdline(arguments)
    if tokens is None or len(tokens) < 5:
        return False
    if tokens[:3] != ["-B", "-X", "utf8"] or not _is_valid_sync_tail(tokens[4:]):
        return False
    if not any(_interpreters_equivalent(binary, cur_bin, windows=True) for cur_bin in cur_bins):
        return False
    return _scripts_equivalent(tokens[3], script)


def _is_equivalent_systemd_service(data: bytes, *, cur_bin: str, script: Path) -> bool:
    """判定 systemd 服务单元是否在模板与执行命令上与当前环境等价。"""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if not text.startswith(_SERVICE_UNIT_PREFIX) or not text.endswith("\n"):
        return False
    exec_line = text[len(_SERVICE_UNIT_PREFIX) : -1]
    if "\n" in exec_line or "\r" in exec_line:
        return False
    tokens = _split_systemd_exec(exec_line)
    if tokens is None or len(tokens) < 6:
        return False
    if tokens[1:4] != ["-B", "-X", "utf8"] or not _is_valid_sync_tail(tokens[5:]):
        return False
    if not _interpreters_equivalent(tokens[0], cur_bin, windows=False):
        return False
    return _scripts_equivalent(tokens[4], script)


def _managed_sync_tokens(binary: str, tokens: list[str] | None, script: Path | None) -> bool:
    """迁址时只接受受管脚本路径、Python 解释器和完整的同步参数。"""
    exe = Path(binary)
    if not exe.is_absolute() or not re.fullmatch(r"(?:pythonw?(?:\d+(?:\.\d+)*)?|py)(?:\.exe)?", exe.name, re.I):
        return False
    if not tokens:
        return False
    args = tokens[3:] if tokens[:3] == ["-B", "-X", "utf8"] else tokens
    if len(args) < 2:
        return False
    candidate = core.strip_win_extended_drive(Path(args[0]))
    if not candidate.is_absolute() or not core.is_safe_local_path(candidate):
        return False
    managed = _managed_history_script_paths()
    if script is not None:
        managed.add(script.resolve())
    if candidate.name == "cae_history.py":
        return candidate in managed and _is_valid_sync_tail(args[1:])
    if candidate.name != "cae_harness.py" or args[1:2] != ["history"] or not _is_valid_sync_tail(args[2:]):
        return False
    legacy = {p.with_name("cae_harness.py") for p in managed}
    legacy.update(p.parents[2] / "cae-harness" / "scripts" / "cae_harness.py" for p in managed if len(p.parents) > 2)
    return candidate in legacy


def _is_managed_history_command(binary: str, arguments: str, script: Path | None = None) -> bool:
    return _managed_sync_tokens(binary, _split_windows_cmdline(arguments), script)


def _windows_timing_with_state(root: ET.Element) -> tuple[dict[str, int | str | None], bool]:
    triggers = root.findall("./{*}Triggers/*")
    if not triggers and root.findtext("./{*}Repetition/{*}Interval") == "PT5M":
        return _timing(5), True
    if len(triggers) != 1:
        raise ValueError("任务触发器个数不符")
    trigger = triggers[0]
    if trigger.find("{*}EndBoundary") is not None:
        raise ValueError("触发器存在截止时间")
    trig_enabled = trigger.findtext("{*}Enabled", "true").strip().lower() == "true"
    kind = trigger.tag.split("}")[-1]
    if kind == "TimeTrigger" and trigger.find("{*}Repetition/{*}Duration") is None:
        repeat = trigger.findtext("{*}Repetition/{*}Interval", "")
        match = re.fullmatch(r"PT(?:([0-9]+)H)?(?:([0-9]+)M)?(?:0S)?", repeat)
        if match:
            hours, minutes = match.groups("0")
            return _timing(int(hours) * 60 + int(minutes)), trig_enabled
    if (
        kind == "CalendarTrigger"
        and trigger.find("{*}Repetition") is None
        and trigger.findtext("{*}ScheduleByDay/{*}DaysInterval", "1") == "1"
        and trigger.find("{*}ScheduleByDay") is not None
    ):
        start = trigger.findtext("{*}StartBoundary", "")
        match = re.fullmatch(r"\d{4}-\d\d-\d\dT(\d\d:\d\d):00(?:\.0+)?", start)
        if match:
            return _timing(daily=match[1]), trig_enabled
    raise ValueError("现有任务的触发条件不属于受管范围")


def _windows_account(root: ET.Element, directory: Path) -> None:
    principals = root.findall("./{*}Principals/*")
    if len(principals) != 1 or not root.findall("./{*}Triggers/*"):
        raise ValueError("任务的账户或触发器不完整")
    principal = principals[0]
    if (
        principal.findtext("{*}RunLevel", "LeastPrivilege") != "LeastPrivilege"
        or principal.findtext("{*}LogonType") != "InteractiveToken"
    ):
        raise ValueError("现有任务的登录方式或权限不符")
    row = _invoke([str(directory / "whoami.exe"), "/USER", "/FO", "CSV", "/NH"])
    identity = next(csv.reader(row.strip().splitlines()), [])
    user = principal.findtext("{*}UserId", "")
    if len(identity) != 2 or not user or user.casefold() not in {s.casefold() for s in identity}:
        raise ValueError("此任务不属于当前用户")


def _query_windows_user_sid(directory: Path) -> str:
    row = _invoke([str(directory / "whoami.exe"), "/USER", "/FO", "CSV", "/NH"])
    identity = next(csv.reader(row.strip().splitlines()), [])
    if len(identity) != 2 or not identity[1].strip():
        raise ValueError("无法识别当前 Windows 用户安全标识")
    return identity[1].strip()


def _format_iso_minutes(total_minutes: int) -> str:
    if type(total_minutes) is not int or not (1 <= total_minutes <= 1439):
        raise ValueError("间隔须为 1 至 1439 分钟的整数")
    hours, minutes = divmod(total_minutes, 60)
    parts = ["PT"]
    if hours:
        parts.append(f"{hours}H")
    if minutes or not hours:
        parts.append(f"{minutes}M")
    return "".join(parts)


def build_windows_task_xml(
    executable: str,
    arguments: str,
    timing: dict[str, int | str | None],
    *,
    user_id: str = "",
) -> str:
    """生成标准 Windows Task Scheduler 1.2 XML 定义文本，将可执行程序与参数彻底分离以消除命令行引号转义错误。"""
    from xml.sax.saxutils import escape as _xml_escape

    validated = _timing(
        timing.get("interval_minutes") if isinstance(timing.get("interval_minutes"), int) else None,
        str(timing["daily"]) if timing.get("daily") is not None else None,
    )
    if not executable or any(ord(c) < 32 for c in executable):
        raise ValueError("计划任务可执行程序路径非法")
    if any(ord(c) < 32 and c != "\t" for c in arguments):
        raise ValueError("计划任务参数包含非法控制字符")
    if user_id and any(ord(c) < 32 for c in user_id):
        raise ValueError("计划任务用户标识包含非法控制字符")

    if validated["daily"]:
        trigger_xml = (
            "    <CalendarTrigger>\n"
            f"      <StartBoundary>2026-01-01T{_xml_escape(str(validated['daily']))}:00</StartBoundary>\n"
            "      <Enabled>true</Enabled>\n"
            "      <ScheduleByDay>\n"
            "        <DaysInterval>1</DaysInterval>\n"
            "      </ScheduleByDay>\n"
            "    </CalendarTrigger>"
        )
    else:
        iso_interval = _format_iso_minutes(int(validated["interval_minutes"]))  # type: ignore[arg-type]
        trigger_xml = (
            "    <TimeTrigger>\n"
            "      <StartBoundary>2026-01-01T00:00:00</StartBoundary>\n"
            "      <Enabled>true</Enabled>\n"
            "      <Repetition>\n"
            f"        <Interval>{iso_interval}</Interval>\n"
            "        <StopAtDurationEnd>false</StopAtDurationEnd>\n"
            "      </Repetition>\n"
            "    </TimeTrigger>"
        )

    principal_user_line = f"      <UserId>{_xml_escape(user_id)}</UserId>\n" if user_id else ""
    principals_xml = (
        "  <Principals>\n"
        '    <Principal id="Author">\n'
        f"{principal_user_line}"
        "      <LogonType>InteractiveToken</LogonType>\n"
        "      <RunLevel>LeastPrivilege</RunLevel>\n"
        "    </Principal>\n"
        "  </Principals>\n"
    )
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
        "  <Triggers>\n"
        f"{trigger_xml}\n"
        "  </Triggers>\n"
        f"{principals_xml}"
        "  <Settings>\n"
        "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n"
        "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n"
        "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n"
        "    <StartWhenAvailable>true</StartWhenAvailable>\n"
        "    <Enabled>true</Enabled>\n"
        "    <Hidden>false</Hidden>\n"
        "  </Settings>\n"
        '  <Actions Context="Author">\n'
        "    <Exec>\n"
        f"      <Command>{_xml_escape(executable)}</Command>\n"
        f"      <Arguments>{_xml_escape(arguments)}</Arguments>\n"
        "    </Exec>\n"
        "  </Actions>\n"
        "</Task>\n"
    )


def build_windows_create_command(schtasks_tool: str, task_name: str, xml_path: Path, *, replace=True) -> list[str]:
    """首次注册不强制覆盖同名任务。"""
    cmd = [schtasks_tool, "/Create", "/XML", str(xml_path), "/TN", task_name]
    return [*cmd, "/F"] if replace else cmd


def _task_xml(query: list[str]) -> str | None:
    try:
        return _invoke(query)
    except subprocess.CalledProcessError as exc:
        if exc.returncode & 0xFFFFFFFF != 0x80070002:
            raise
        return None


def _require_task(query: list[str], expected: str | None) -> None:
    if _task_xml(query) != expected:
        raise ValueError("计划任务已被其他进程更改")


def _windows(
    operation: str,
    script: Path,
    dry_run: bool,
    requested: dict[str, int | str | None] | None = None,
    *,
    require_owner: bool = False,
    resume: bool = False,
) -> dict:
    name, argv = _identity(script)
    result: dict = {"provider": "windows", "task": name}
    if dry_run and operation == "install":
        return {**result, **(requested or _timing(300)), "state": "preview", "keep_existing": requested is None}
    directory = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    tool = str(directory / "schtasks.exe")
    query = [tool, "/Query", "/TN", name, "/XML", "/HRESULT"]
    windowless = Path(argv[0]).with_name("pythonw.exe")
    executable = str(windowless) if os.name == "nt" and windowless.is_file() else argv[0]
    expected_args = subprocess.list2cmdline(argv[1:])

    old_xml = _task_xml(query)
    if old_xml is None and operation != "install":
        return {**result, **_EMPTY, "state": "not_registered"}

    needs_command_upgrade = False
    scheduled_entry = False
    if old_xml is not None:
        root = ET.fromstring(old_xml)
        actions = root.findall("./{*}Actions/*")
        if len(actions) != 1 or actions[0].tag.split("}")[-1] != "Exec":
            raise ValueError("任务不是受管历史命令")
        action = actions[0]
        binary = action.findtext("{*}Command", "").strip('"')
        arguments = action.findtext("{*}Arguments") or ""
        working_dir = action.findtext("{*}WorkingDirectory") or ""
        exact_match = (
            os.path.normcase(binary) in {os.path.normcase(executable), os.path.normcase(argv[0])}
            and arguments == expected_args
            and not working_dir
        )
        equivalent_match = exact_match or _is_equivalent_windows_command(
            binary,
            arguments,
            working_dir,
            cur_bins=(executable, argv[0]),
            script=script,
        )
        current, trig_enabled = _windows_timing_with_state(root)
        if not equivalent_match:
            if working_dir or not _is_managed_history_command(binary, arguments, script):
                raise ValueError("现有任务的命令不属于受管历史补扫任务")
            needs_command_upgrade = True
        else:
            tail = (_split_windows_cmdline(arguments) or [])[4:]
            scheduled_entry = tail == _scheduled_sync_args(current)
            needs_command_upgrade = not scheduled_entry and tail != ["sync"]
        if require_owner or operation != "status" or root.find("{*}Principals") is not None:
            _windows_account(root, directory)
        if operation == "remove":
            if dry_run:
                return {**result, **current, "state": "preview"}
            _require_task(query, old_xml)
            _invoke([tool, "/Delete", "/TN", name, "/F"])
            removed = _windows("status", script, False)
            if removed["state"] != "not_registered":
                raise ValueError("任务尚未移除")
            return {**removed, "state": "removed"}
        settings_enabled = root.findtext("{*}Settings/{*}Enabled", "true").strip().lower() == "true"
        enabled = settings_enabled and trig_enabled
        existing = {
            **result, **current, "state": "registered" if enabled else "disabled",
            "needs_upgrade": needs_command_upgrade, "scheduled_entry": scheduled_entry,
        }
        if operation == "status" or (not enabled and not resume):
            return existing
        if enabled and not needs_command_upgrade and (requested is None or (requested == current and scheduled_entry)):
            return existing
        requested = requested or current

    desired = requested or _timing(300)
    gen_arg_tokens = [*argv[1:5], *_scheduled_sync_args(desired)]
    gen_args_str = subprocess.list2cmdline(gen_arg_tokens)
    if (_split_windows_cmdline(gen_args_str) != gen_arg_tokens
            or not _is_equivalent_windows_command(executable, gen_args_str, "", cur_bins=(executable, argv[0]), script=script)):
        raise ValueError("生成的计划任务命令校验未通过")
    user_sid = _query_windows_user_sid(directory)
    task_xml_text = build_windows_task_xml(executable, gen_args_str, desired, user_id=user_sid)
    marker = "cae-history-" + secrets.token_hex(16)
    registration = f"<RegistrationInfo><Description>{marker}</Description></RegistrationInfo>"
    task_xml_text = task_xml_text.replace("<Triggers>", registration + "<Triggers>", 1)
    ET.fromstring(task_xml_text)
    with tempfile.TemporaryDirectory(prefix="history-task-") as temp:
        temp_dir = Path(temp)
        backup = temp_dir / "previous.xml"
        if old_xml is not None:
            core.write_new_bytes(backup, old_xml.encode("utf-16"), dir_mode=0o700)
        task_xml_path = temp_dir / "task.xml"
        core.write_new_bytes(task_xml_path, task_xml_text.encode("utf-16"), dir_mode=0o700)
        create = build_windows_create_command(tool, name, task_xml_path, replace=old_xml is not None)
        _require_task(query, old_xml)
        try:
            _invoke(create)
            actual = _windows("status", script, False, require_owner=True)
            if (actual["state"] != "registered" or not actual.get("scheduled_entry") or actual.get("needs_upgrade")
                    or any(actual[k] != v for k, v in desired.items())):
                raise ValueError("计划任务回读的命令或触发时间与请求不一致")
            return actual
        except BaseException:
            try:
                current_xml = _task_xml(query)
                if current_xml != old_xml:
                    if current_xml is not None:
                        root = ET.fromstring(current_xml)
                        if root.findtext("./{*}RegistrationInfo/{*}Description") != marker:
                            raise ValueError("无法确认失败任务的归属")
                        _windows_account(root, directory)
                    _require_task(query, current_xml)
                    if old_xml is None:
                        _invoke([tool, "/Delete", "/TN", name, "/F"])
                        _require_task(query, None)
                    else:
                        _invoke(build_windows_create_command(tool, name, backup, replace=current_xml is not None))
                        if _windows("status", script, False, require_owner=True) != existing:
                            raise ValueError("原计划任务回读不符")
            except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError) as restore_error:
                raise RuntimeError("计划任务注册失败，且无法确认恢复结果") from restore_error
            raise


def _unit_arg(arg: str) -> str:
    if any(ord(c) < 32 for c in arg):
        raise ValueError("命令参数包含控制字符")
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def _legacy_interval_timer(interval_minutes: int) -> bytes:
    return (
        "[Unit]\nDescription=Refresh private project history\n[Timer]\n"
        f"OnStartupSec=1min\nOnUnitActiveSec={interval_minutes}min\n"
        "AccuracySec=10s\n[Install]\nWantedBy=timers.target\n"
    ).encode("utf-8")


def _timer(timing: dict[str, int | str | None]) -> bytes:
    if timing["daily"]:
        options = f"OnCalendar=*-*-* {timing['daily']}:00\nPersistent=true\n"
    else:
        options = f"OnActiveSec={timing['interval_minutes']}min\nOnUnitInactiveSec={timing['interval_minutes']}min\n"
    return (
        "[Unit]\nDescription=Refresh private project history\n[Timer]\n"
        + options
        + "AccuracySec=10s\n[Install]\nWantedBy=timers.target\n"
    ).encode("utf-8")


def _timer_timing(data: bytes) -> dict[str, int | str | None]:
    inactive_interval = re.search(rb"\nOnUnitInactiveSec=([0-9]{1,4})min\n", data)
    legacy_interval = re.search(rb"\nOnUnitActiveSec=([0-9]{1,4})min\n", data)
    daily = re.search(rb"\nOnCalendar=\*-\*-\* ([0-9]{2}:[0-9]{2}):00\n", data)
    if inactive_interval:
        timing = _timing(int(inactive_interval[1]))
    elif legacy_interval:
        timing = _timing(int(legacy_interval[1]))
    elif daily:
        timing = _timing(daily=daily[1].decode("ascii"))
    else:
        raise ValueError("计划任务时刻无法识别")
    if data != _timer(timing) and not (
        timing["interval_minutes"] is not None and data == _legacy_interval_timer(int(timing["interval_minutes"]))
    ):
        raise ValueError("计划任务内容不符")
    return timing


_MAX_UNIT_BYTES = 64 * 1024


def _unit_snapshot(path: Path) -> tuple[bytes | None, tuple[int, ...] | None]:
    if not core.is_safe_local_path(path):
        raise ValueError("计划任务目录或文件不安全")
    if os.path.lexists(path.with_name(path.name + ".d")):
        raise ValueError("计划任务另有覆盖设置")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None, None
    if (
        stat.S_ISLNK(info.st_mode)
        or not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or (hasattr(os, "getuid") and info.st_uid != os.getuid())
    ):
        raise ValueError("现有计划任务归属不符")
    if info.st_size > _MAX_UNIT_BYTES:
        raise ValueError("计划任务文件体积超限")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno == getattr(errno, "ELOOP", -1):
            raise ValueError("现有计划任务归属不符") from exc
        raise
    try:
        opened = os.fstat(fd)
        if (
            not os.path.samestat(info, opened)
            or not stat.S_ISREG(opened.st_mode)
            or opened.st_nlink != 1
            or (hasattr(os, "getuid") and opened.st_uid != os.getuid())
        ):
            raise ValueError("现有计划任务归属不符")
        with os.fdopen(fd, "rb", closefd=False) as fp:
            data = fp.read(_MAX_UNIT_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > _MAX_UNIT_BYTES:
        raise ValueError("计划任务文件体积超限")
    after = path.lstat()
    if (not os.path.samestat(opened, after) or after.st_nlink != 1 or len(data) != after.st_size
            or opened.st_mtime_ns != after.st_mtime_ns):
        raise ValueError("读取期间计划任务发生改变")
    return data, (after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns)


def _unit_bytes(path: Path) -> bytes | None:
    return _unit_snapshot(path)[0]


def _is_managed_service_bytes(data: bytes, script: Path | None = None) -> bool:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if not text.startswith(_SERVICE_UNIT_PREFIX) or not text.endswith("\n"):
        return False
    command = text[len(_SERVICE_UNIT_PREFIX):-1]
    if "\n" in command or "\r" in command:
        return False
    tokens = _split_systemd_exec(command)
    return bool(tokens and _managed_sync_tokens(tokens[0], tokens[1:], script))


def _systemd_flags(ctl, timer_name):
    flags = []
    for probe, code, state in (("is-enabled", 1, "disabled"), ("is-active", 3, "inactive")):
        try:
            _invoke([*ctl, probe, timer_name])
            flags.append(True)
        except subprocess.CalledProcessError as exc:
            out_token = (exc.stdout or b"").strip().decode("ascii", errors="replace")
            if exc.returncode == code and out_token == state:
                flags.append(False)
            elif probe == "is-enabled" and out_token == "masked":
                raise ValueError("定时器已被系统屏蔽（masked），拒绝自动修改") from exc
            else:
                raise
    return tuple(flags)


def _query_systemd_timer_state(ctl: list[str], timer_name: str) -> str:
    enabled, active = _systemd_flags(ctl, timer_name)
    return "disabled" if not enabled else ("active" if active else "inactive")


def _check_units(expected):
    for path, snapshot in expected.items():
        if _unit_snapshot(path) != snapshot:
            raise ValueError("计划任务单元已被其他进程更改")


def _change_unit(path, before, data):
    _check_units({path: before})
    if data is None:
        if os.name == "posix":
            fd = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
            try:
                if (not core.is_safe_local_path(path) or not os.path.samestat(path.parent.lstat(), os.fstat(fd))
                        or _unit_snapshot(path) != before):
                    raise ValueError("计划任务单元已被其他进程更改")
                os.unlink(path.name, dir_fd=fd)
            finally:
                os.close(fd)
        else:
            path.unlink()
    elif before[0] is None:
        core.write_new_bytes(path, data)
    else:
        core.atomic_write_bytes(path, data, reject_hardlink=True)
    after = _unit_snapshot(path)
    if after[0] != data:
        raise ValueError("计划任务单元回读不符")
    return after


def _systemd(
    operation: str,
    script: Path,
    dry_run: bool,
    requested: dict[str, int | str | None] | None = None,
    *,
    resume: bool = False,
) -> dict:
    name, argv = _identity(script)
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "systemd" / "user"
    if not base.is_absolute():
        raise ValueError("用户配置目录须为绝对路径")
    service, timer = (base / (name + suffix) for suffix in (".service", ".timer"))
    result: dict = {"provider": "systemd-user", "task": name}

    original = {path: _unit_snapshot(path) for path in (service, timer)}
    existing, old_timer = original[service][0], original[timer][0]
    current = _timer_timing(old_timer) if old_timer is not None else None
    desired = requested or current or _timing(300)
    command = " ".join(
        [
            _unit_arg(argv[0]),
            "-B -X utf8",
            _unit_arg(argv[4]),
            *_scheduled_sync_args(desired),
        ]
    )
    content = (_SERVICE_UNIT_PREFIX + command + "\n").encode("utf-8")

    needs_upgrade = False
    scheduled_entry = False
    if existing is not None:
        if not _is_equivalent_systemd_service(existing, cur_bin=argv[0], script=script):
            if not _is_managed_service_bytes(existing, script):
                raise ValueError("现有任务的命令不属于受管历史补扫任务")
            needs_upgrade = True
        else:
            tokens = _split_systemd_exec(existing.decode("utf-8")[len(_SERVICE_UNIT_PREFIX):-1])
            tail = (tokens or [])[5:]
            scheduled_entry = current is not None and tail == _scheduled_sync_args(current)
            needs_upgrade = not scheduled_entry and tail != ["sync"]
    if old_timer is not None and current is not None and old_timer != _timer(current):
        needs_upgrade = True
    if operation != "status" and existing is None and current is not None:
        raise ValueError("定时器缺少对应服务，无法核对任务归属")
    if dry_run and operation != "status":
        if operation == "remove":
            state = "not_registered" if existing is None and current is None else "preview"
            return {**result, **(current or _EMPTY), "state": state, "keep_existing": False}
        return {**result, **desired, "state": "preview", "keep_existing": requested is None}

    ctl = ["systemctl", "--user"]
    if operation in ("install", "remove"):
        if operation == "remove" and existing is None:
            return {**result, **_EMPTY, "state": "not_registered"}
        old_flags = _systemd_flags(ctl, timer.name) if old_timer is not None else (False, False)
        data = _timer(desired)
        if operation == "install" and old_timer is not None:
            if (not all(old_flags) and not resume) or (
                all(old_flags) and not needs_upgrade and old_timer == data and (requested is None or scheduled_entry)
            ):
                return {
                    **result, **current, "state": "active" if all(old_flags) else ("inactive" if old_flags[0] else "disabled"),
                    "needs_upgrade": needs_upgrade, "scheduled_entry": scheduled_entry,
                }
        if operation == "install":
            base.mkdir(parents=True, exist_ok=True)
        changes = ((service, content), (timer, data)) if operation == "install" else ((timer, None), (service, None))
        expected = original.copy()
        changed = []
        control_attempted = False
        try:
            _check_units(expected)
            if operation == "remove" and old_timer is not None:
                control_attempted = True
                _invoke([*ctl, "disable", "--now", timer.name])
            for path, new_data in changes:
                _check_units(expected)
                if expected[path][0] != new_data:
                    expected[path] = _change_unit(path, expected[path], new_data)
                    changed.append(path)
            _check_units(expected)
            _invoke([*ctl, "daemon-reload"])
            _check_units(expected)
            if operation == "remove":
                return {**result, **_EMPTY, "state": "removed"}
            control_attempted = True
            _invoke([*ctl, "enable", "--now", timer.name])
            _check_units(expected)
            actual = _systemd("status", script, False)
            if actual["state"] != "active" or not actual.get("scheduled_entry") or any(actual[k] != v for k, v in desired.items()):
                raise ValueError("任务启用状态或时间回读不符")
            return actual
        except BaseException:
            errors = []
            if control_attempted and old_timer is None:
                try:
                    _check_units(expected)
                    _invoke([*ctl, "disable", "--now", timer.name])
                except (OSError, ValueError, subprocess.SubprocessError) as err:
                    errors.append(err)
            for path in reversed(changed):
                try:
                    expected[path] = _change_unit(path, expected[path], original[path][0])
                except (OSError, ValueError, subprocess.SubprocessError) as err:
                    errors.append(err)
            if changed:
                try:
                    _invoke([*ctl, "daemon-reload"])
                except (OSError, subprocess.SubprocessError) as err:
                    errors.append(err)
            if control_attempted and old_timer is not None:
                try:
                    _check_units(expected)
                    _invoke([*ctl, "enable" if old_flags[0] else "disable", timer.name])
                    _check_units(expected)
                    _invoke([*ctl, "start" if old_flags[1] else "stop", timer.name])
                    if _systemd_flags(ctl, timer.name) != old_flags:
                        raise ValueError("定时器恢复状态不符")
                except (OSError, ValueError, subprocess.SubprocessError) as err:
                    errors.append(err)
            if errors:
                raise RuntimeError("计划任务修改失败，且无法确认恢复结果") from errors[0]
            raise

    if existing is None or current is None:
        absent = existing is None and current is None
        return {**result, **_EMPTY, "state": "not_registered" if absent else "incomplete"}
    state = _query_systemd_timer_state(ctl, timer.name)
    return {**result, **current, "state": state, "needs_upgrade": needs_upgrade, "scheduled_entry": scheduled_entry}


def get_schedule(
    operation: str,
    script: Path,
    *,
    dry_run: bool = False,
    interval_minutes: int | None = None,
    daily: str | None = None,
    resume: bool = False,
) -> dict:
    if operation not in {"install", "remove", "status"}:
        raise ValueError("未知操作")
    if resume and operation != "install":
        raise ValueError("仅安装或更新时可指定恢复已暂停任务")
    requested = None
    if interval_minutes is not None or daily is not None:
        if operation != "install":
            raise ValueError("仅安装或更新时可指定补扫时间")
        requested = _timing(interval_minutes, daily)
    if not (os.name == "nt" or sys.platform.startswith("linux")):
        raise ValueError("当前平台没有受支持的定时任务提供程序")
    provider = _windows if os.name == "nt" else _systemd
    if provider is _windows and operation == "install" and dry_run and requested is None:
        current = provider("status", script, False, require_owner=True)
        if current["state"] in ("registered", "disabled"):
            requested = _timing(current["interval_minutes"], current["daily"])
    outcome = (
        provider(operation, script, dry_run, requested, resume=resume)
        if operation == "install"
        else provider(operation, script, dry_run, requested)
    )
    if operation == "install" and dry_run:
        outcome["keep_existing"] = interval_minutes is None and daily is None
    return {"ok": True, "operation": operation, "dry_run": dry_run, **outcome}


def schedule_history(operation: str, script: Path, **options) -> int:
    try:
        print(json.dumps(get_schedule(operation, script, **options), ensure_ascii=False))
        return 0
    except (OSError, ValueError, RuntimeError, ET.ParseError, subprocess.SubprocessError) as exc:
        print(
            json.dumps(
                {"ok": False, "error": type(exc).__name__, "reason": str(exc)},
                ensure_ascii=False,
            )
        )
        return 2

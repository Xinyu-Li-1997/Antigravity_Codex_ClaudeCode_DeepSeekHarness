# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness.drivers - 四端无头 CLI 驱动适配层（Codex / Antigravity / Claude Code / DSH）。"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import _facade
from .config import (
    HarnessError,
    _catalog_rules,
    _is_link,
    _read_json,
    _wsl_path,
)
from .catalog import (
    _agy_slug_tier,
    _exact_model_record,
    _is_quota_exhausted,
    _quota_user_choices,
    _record_quota_exhausted,
    _redact_runtime_secret,
    _usable_credential,
)

SOFT_TIMEOUT_WRAPUP_PROMPT = (
    '立即停止工具调用。仅根据已读上下文和已完成工作，按原 JSON Schema 紧凑收口：'
    '将总输出控制在约 1500 tokens 以内，只保留核心结论、关键阻断项或改动项的精确文件路径与行号及未完事项，严禁长段复述或全文重写。'
)

THINKING_ONLY_WRAPUP_PROMPT = (
    '立即停止工具调用与额外内部推演。上一回合仅输出了内部思考，用户未收到可见正文或 JSON 回执。'
    '请仅根据已有上下文，严格按原 JSON Schema 直接输出完整结论与合法 JSON 回执（总输出控制在约 1500 tokens 以内），'
    '严禁空输出或再次仅输出思考。'
)


def _copy_tree_no_links(src_dir, dst_dir):
    src_dir = Path(src_dir)
    dst_dir = Path(dst_dir)
    if not src_dir.is_dir() or _is_link(src_dir):
        return
    dst_dir.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(src_dir):
        root_path = Path(root)
        rel_root = root_path.relative_to(src_dir)
        kept = []
        for dirname in sorted(dirs):
            if dirname == '__pycache__':
                continue
            cand = root_path / dirname
            if not _is_link(cand):
                kept.append(dirname)
                (dst_dir / rel_root / dirname).mkdir(parents=True, exist_ok=True)
        dirs[:] = kept
        for fname in sorted(files):
            fsrc = root_path / fname
            if not _is_link(fsrc) and fsrc.is_file():
                shutil.copy2(fsrc, dst_dir / rel_root / fname)


def _is_appcontainer_or_interop_codex(info):
    if not isinstance(info, dict):
        return False
    if info.get('windows_interop'):
        return True
    binary_norm = str(info.get('binary') or '').replace('\\', '/').lower()
    return '/windowsapps/' in binary_norm or '/openai/codex/bin/' in binary_norm


def _is_windows_sandbox_codex(info):
    if _is_appcontainer_or_interop_codex(info):
        return True
    if not isinstance(info, dict):
        return False
    binary_norm = str(info.get('binary') or '').replace('\\', '/').lower()
    return '/codex-package/' in binary_norm


class BackendDriver:
    """四端 CLI 无头驱动基类：收敛隔离配置、环境变量、命令行参数、诊断与模型元数据提取。"""

    prefix: str = ''
    supports_streaming_stall_watchdog: bool = False

    def prepare_isolation(
        self,
        *,
        info: Dict[str, Any],
        temp_path: Path,
        iso_mode: str,
        clean_room: bool,
        persist: bool,
        interop: bool,
        readonly: bool,
        env: Dict[str, str],
    ) -> Dict[str, Any]:
        env.pop('CAE_HARNESS_OS_SANDBOX', None)
        return {
            'effective_home': info.get('config_home'),
            'clean_claude_settings': None,
        }

    def interop_extra_env(self, env: Dict[str, str], effective_home: Optional[str]) -> Dict[str, str]:
        extra: Dict[str, str] = {}
        if env.get('CAE_HARNESS_OS_SANDBOX'):
            extra['CAE_HARNESS_OS_SANDBOX'] = env['CAE_HARNESS_OS_SANDBOX']
        return extra

    def interop_codex_home(self, effective_home: Optional[str]) -> Optional[str]:
        return None

    def wrapup_effort(self, info: Dict[str, Any], model: str) -> str:
        return 'low'

    def decorate_prompt(self, prompt: str, *, info: Dict[str, Any], readonly: bool, clean_room: bool, resume: Any) -> str:
        return prompt

    def build_turn_command(
        self,
        *,
        binary: str,
        info: Dict[str, Any],
        model: str,
        profile: Dict[str, Any],
        schema: Dict[str, Any],
        schema_file: Path,
        turn_output_file: Path,
        temp_path: Path,
        exec_dir: Path,
        home: Optional[Path],
        translate: Any,
        readonly: bool,
        exec_prompt: str,
        session_id: Optional[str],
        claude_id: Optional[str],
        persist: bool,
        iso_mode: str,
        clean_room: bool,
        clean_claude_settings: Optional[Path],
        agent: Optional[str],
        stage_dir: Optional[Path],
        turn_effort: Optional[str],
        wrapup: bool,
        interop: bool,
        env: Dict[str, str],
        wall_start: float,
        timeout_sec: int,
        hd: Dict[str, Any],
        ref_add_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        raise NotImplementedError

    def check_zero_exit_diagnostics(
        self,
        result: Any,
        *,
        info: Dict[str, Any],
        batch: Any,
        agy_print_sec: Optional[int],
    ) -> None:
        return None

    def extract_actual_model(self, events: List[Dict[str, Any]], receipt: Dict[str, Any]) -> None:
        return None

    def is_background_turn_active(self, failure: Any, partial_stderr: str) -> bool:
        return False


_CODEX_HOOK_STATE_HEADER_RE = re.compile(
    r"^(\s*\[hooks\.state\.)('([^']*)'|\"((?:[^\"\\]|\\.)*)\")(\]\s*(?:#.*)?)$"
)
_CODEX_HOOK_STATE_KEY_RE = re.compile(r"^(.*hooks\.json)(:[^:]+:\d+:\d+)$", re.IGNORECASE)


def _norm_codex_hooks_path(path_str: str, windows_mode: bool) -> str:
    raw = str(path_str or '').strip()
    if raw.startswith('\\\\?\\'):
        raw = raw[4:]
    if windows_mode:
        return os.path.normcase(raw.replace('/', '\\')).rstrip('\\')
    return os.path.normpath(raw)


def _remap_codex_isolated_hooks_state(src_home: Path, iso_codex: Path, *, interop: bool) -> None:
    """在临时 CODEX_HOME 的 config.toml 副本中仅重映射源 hooks.json 路径键，保留用户已确认的 trusted_hash。"""
    cfg_path = iso_codex / 'config.toml'
    iso_hooks = iso_codex / 'hooks.json'
    src_hooks = src_home / 'hooks.json'
    if not (cfg_path.is_file() and iso_hooks.is_file() and src_hooks.is_file()):
        return
    if _is_link(cfg_path) or _is_link(iso_hooks) or _is_link(src_hooks):
        return
    try:
        text = cfg_path.read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        return

    windows_mode = bool(os.name == 'nt' or interop)
    target_hooks_str = _wsl_path(iso_hooks) if interop else str(iso_hooks)
    src_candidates = {
        _norm_codex_hooks_path(str(src_hooks), windows_mode),
    }
    try:
        src_candidates.add(_norm_codex_hooks_path(str(src_hooks.resolve()), windows_mode))
    except OSError:
        pass
    if interop:
        src_candidates.add(_norm_codex_hooks_path(_wsl_path(src_hooks), True))

    changed = False
    out_lines: List[str] = []
    for line in text.splitlines(keepends=True):
        eol = ''
        if line.endswith('\r\n'):
            body, eol = line[:-2], '\r\n'
        elif line.endswith('\n'):
            body, eol = line[:-1], '\n'
        else:
            body = line
        m = _CODEX_HOOK_STATE_HEADER_RE.match(body)
        if not m:
            out_lines.append(line)
            continue
        prefix, quoted, sq_val, dq_val, tail = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        if sq_val is not None:
            decoded_key = sq_val
            was_single = True
        else:
            try:
                decoded_key = json.loads(quoted)
            except ValueError:
                decoded_key = dq_val or ''
            was_single = False
        km = _CODEX_HOOK_STATE_KEY_RE.match(decoded_key)
        if not km:
            out_lines.append(line)
            continue
        key_path, key_suffix = km.group(1), km.group(2)
        key_win = windows_mode or ('\\' in key_path) or (len(key_path) >= 2 and key_path[1] == ':')
        if _norm_codex_hooks_path(key_path, key_win) not in src_candidates:
            out_lines.append(line)
            continue
        new_key = target_hooks_str + key_suffix
        if was_single and "'" not in new_key:
            new_quoted = f"'{new_key}'"
        else:
            new_quoted = json.dumps(new_key, ensure_ascii=False)
        out_lines.append(f'{prefix}{new_quoted}{tail}{eol}')
        changed = True
    if changed:
        cfg_path.write_text(''.join(out_lines), encoding='utf-8')


class CodexDriver(BackendDriver):
    prefix = 'codex'
    supports_streaming_stall_watchdog: bool = True

    def prepare_isolation(self, *, info, temp_path, iso_mode, clean_room, persist, interop, readonly, env):
        env['CAE_HARNESS_OS_SANDBOX'] = 'read-only' if readonly else 'workspace-write'
        effective_home = info.get('config_home')
        if clean_room or iso_mode in ('no_skills', 'hooks_only', 'clean_room'):
            is_clean = bool(clean_room or iso_mode == 'clean_room')
            src_home = Path(info['config_home']) if info.get('config_home') else None
            iso_codex = temp_path / ('clean-codex-home' if is_clean else f'iso-{iso_mode}-codex-home')
            iso_codex.mkdir(parents=True, exist_ok=True)
            if src_home and src_home.is_dir():
                copy_files = ('auth.json', 'models_cache.json')
                if not is_clean and iso_mode == 'hooks_only':
                    copy_files = ('auth.json', 'models_cache.json', 'config.toml', 'hooks.json')
                elif not is_clean and iso_mode == 'no_skills':
                    copy_files = ('auth.json', 'models_cache.json', 'config.toml', 'AGENTS.md', 'hooks.json')
                for fname in copy_files:
                    fsrc = src_home / fname
                    if fsrc.is_file() and not _is_link(fsrc):
                        shutil.copy2(fsrc, iso_codex / fname)
                if not is_clean and iso_mode in ('hooks_only', 'no_skills'):
                    _copy_tree_no_links(src_home / 'hooks', iso_codex / 'hooks')
                    _remap_codex_isolated_hooks_state(src_home, iso_codex, interop=interop)
                if not is_clean and iso_mode == 'no_skills':
                    _copy_tree_no_links(src_home / 'agents', iso_codex / 'agents')
            effective_home = str(iso_codex)
        if effective_home and not interop:
            env['CODEX_HOME'] = effective_home
        return {'effective_home': effective_home, 'clean_claude_settings': None}

    def interop_codex_home(self, effective_home: Optional[str]) -> Optional[str]:
        return effective_home

    def wrapup_effort(self, info, model):
        rec = _exact_model_record(info.get('models', []), model) if model else {}
        supported = [str(lv).lower() for lv in (rec.get('supported_efforts') or ()) if lv]
        delegating = {str(lv).lower() for lv in (rec.get('delegating_efforts') or ()) if lv}
        non_del = [lv for lv in supported if lv not in delegating]
        for cand in ('low', 'minimal', 'medium'):
            if not non_del or cand in non_del:
                return cand
        return non_del[0]

    def decorate_prompt(self, prompt, *, info, readonly, clean_room, resume):
        if clean_room and '所需目标文件原文已附带精确行号内联在下方' in prompt:
            return prompt
        if not (_is_windows_sandbox_codex(info) and not resume):
            return prompt
        if readonly:
            return prompt + (
                '\n[Windows Codex 只读沙箱边界] 本沙箱禁止调用 wsl.exe（将返回 Wsl/E_ACCESSDENIED），'
                '且 PowerShell 处于受限语言模式（禁止 .NET 构造器与非常规静态方法，且可能无 rg）；'
                '请优先直接基于已内联原文或简单 Get-Content/Select-String 读取。'
            )
        return prompt + (
            '\n[Windows Codex 沙箱边界] 本沙箱禁止调用 wsl.exe（将返回 Wsl/E_ACCESSDENIED）；'
            '若项目门禁涉及 WSL，请在回执 unverified 中如实披露并按授权范围处理，严禁反复重试 wsl.exe；'
            '验证或编译产生的临时目录请置于系统临时区或退出前彻底清理，严禁在工作区根目录遗留未授权临时目录。'
        )

    def build_turn_command(
        self, *, binary, info, model, profile, schema, schema_file, turn_output_file,
        temp_path, exec_dir, home, translate, readonly, exec_prompt, session_id, claude_id,
        persist, iso_mode, clean_room, clean_claude_settings, agent, stage_dir, turn_effort,
        wrapup, interop, env, wall_start, timeout_sec, hd, ref_add_dir=None,
    ):
        win_target = translate(exec_dir)
        command = [
            binary, 'exec', '--json', '-s', 'read-only' if readonly else 'workspace-write',
            '-c', 'approval_policy="never"',
            '--skip-git-repo-check', '-C', win_target,
            '--output-schema', translate(schema_file), '-o', translate(turn_output_file),
        ]
        if iso_mode in ('no_skills', 'hooks_only', 'clean_room') and (
            os.name == 'nt' or interop or str(binary or '').lower().endswith('.exe')
        ):
            # 临时隔离 CODEX_HOME 不含宿主机 elevated .sandbox/setup_marker.json，强制 unelevated 避免无头沙箱初始化死锁
            command.extend(['-c', 'windows.sandbox="unelevated"'])
        if ref_add_dir is not None and not session_id:
            command.extend(['--add-dir', translate(ref_add_dir)])
        if model:
            command.extend(['-m', model])
        if turn_effort:
            command.extend(['-c', f'model_reasoning_effort="{turn_effort}"'])
        context_window = profile['capacity']['cli_context_window_tokens']
        if context_window:
            command.extend(['-c', f'model_context_window={context_window}'])
        if session_id:
            command.extend(['resume', session_id])
        elif not persist:
            command.append('--ephemeral')
        command.append('-')
        return {'command': command, 'input_text': exec_prompt, 'agy_print_sec': None, 'agy_grace_used': 0}


class AgyDriver(BackendDriver):
    prefix = 'agy'

    def build_turn_command(
        self, *, binary, info, model, profile, schema, schema_file, turn_output_file,
        temp_path, exec_dir, home, translate, readonly, exec_prompt, session_id, claude_id,
        persist, iso_mode, clean_room, clean_claude_settings, agent, stage_dir, turn_effort,
        wrapup, interop, env, wall_start, timeout_sec, hd, ref_add_dir=None,
    ):
        from . import engines as _engines

        elapsed_pre = time.monotonic() - wall_start
        agy_print_sec = max(1, int(timeout_sec - int(elapsed_pre)))
        agy_grace_used = max(1, int(hd.get('agy_timeout_grace_sec', 15)))
        command = [
            binary, '--input-format', 'stream-json', '--output-format', 'stream-json',
            '--print-timeout', f'{agy_print_sec}s', '--json-schema', translate(schema_file),
        ]
        if session_id:
            command.extend(['--conversation', session_id])
        if iso_mode != 'full':
            command.append('--disable-slash-commands')
        command.append('--sandbox')
        if model:
            command.extend(['--model', model])
        if turn_effort and profile.get('effort_option_supported') is not False and not _agy_slug_tier(model)[1]:
            command.extend(['--effort', turn_effort])
        if readonly:
            if agent:
                command.extend(['--agent', agent])
            command.extend(['--mode', 'plan'])
            if not clean_room and stage_dir is None:
                repo_anchor = _engines._enclosing_git_root(exec_dir)
                if repo_anchor is not None:
                    command.extend(['--add-dir', translate(repo_anchor)])
        else:
            command.extend(['--mode', 'accept-edits', '--dangerously-skip-permissions'])
        if ref_add_dir is not None:
            command.extend(['--add-dir', translate(ref_add_dir)])
        input_text = json.dumps({'event': 'user', 'message': {'content': exec_prompt}}, ensure_ascii=False) + '\n'
        return {
            'command': command,
            'input_text': input_text,
            'agy_print_sec': agy_print_sec,
            'agy_grace_used': agy_grace_used,
        }

    def check_zero_exit_diagnostics(self, result, *, info, batch, agy_print_sec):
        from . import engines as _engines

        diagnostics = [
            line.strip() for line in (result.stderr or '').splitlines()
            if _engines._parse_agy_error_line(line) is not None or re.match(
                r'^(?:\[agy\]\s+print timeout after\b|error:\s+print timeout after\b)', line.strip(), re.I
            )
        ]
        if not diagnostics:
            return
        detail = '\n'.join(diagnostics)
        redacted_detail = _redact_runtime_secret(detail)
        if _engines._is_agy_print_timeout_text(detail):
            raise HarnessError(
                'agy 执行触发 --print-timeout 超时', 'timeout',
                timeout_sec=agy_print_sec, returncode=0,
                finished_reason='print_timeout', stderr=redacted_detail[-2000:],
            )
        if _is_quota_exhausted(detail):
            cooldown = _record_quota_exhausted('agy', info, detail, batch=batch)
            raise HarnessError(
                'agy 额度不足或已达用量上限，已停止并记录冷却状态',
                'quota_exhausted', preflight_blocked=False, returncode=0,
                stderr=redacted_detail[-2000:], **_quota_user_choices('agy', cooldown),
            )
        raise HarnessError('agy 返回终止错误诊断', 'failed', returncode=0, stderr=redacted_detail[-2000:])

    def extract_actual_model(self, events, receipt):
        for event in events:
            init = event.get('init') if event.get('event') == 'init' else None
            if isinstance(init, dict) and isinstance(init.get('model'), str):
                receipt['actual_model'] = init['model']
                receipt['actual_model_source'] = 'agy_init_event'
                break

    def is_background_turn_active(self, failure, partial_stderr):
        from . import engines as _engines

        details = getattr(failure, 'details', {}) if failure is not None else {}
        combined = ((details.get('stderr') or '') + '\n' + (partial_stderr or '')).lower()
        return bool(
            (details.get('finished_reason') == 'print_timeout' or _engines._is_agy_print_timeout_text(partial_stderr))
            and 'with turn in progress' in combined
        )


class ClaudeDriver(BackendDriver):
    prefix = 'claude'
    supports_streaming_stall_watchdog: bool = True

    def prepare_isolation(self, *, info, temp_path, iso_mode, clean_room, persist, interop, readonly, env):
        env.pop('CAE_HARNESS_OS_SANDBOX', None)
        effective_home = info.get('config_home')
        clean_claude_settings = None
        if clean_room or iso_mode in ('no_skills', 'hooks_only', 'clean_room'):
            is_clean = bool(clean_room or iso_mode == 'clean_room')
            src_home = Path(info['config_home']) if info.get('config_home') else None
            iso_claude = temp_path / ('clean-claude-home' if is_clean else f'iso-{iso_mode}-claude-home')
            iso_claude.mkdir(parents=True, exist_ok=True)
            effective_home = str(iso_claude)
            creds_src = src_home / '.credentials.json' if src_home else None
            if creds_src and creds_src.is_file() and not _is_link(creds_src):
                shutil.copy2(creds_src, iso_claude / '.credentials.json')
            settings_path = src_home / 'settings.json' if src_home else None
            settings = _read_json(settings_path) if settings_path and settings_path.is_file() and not _is_link(settings_path) else {}
            settings = settings if isinstance(settings, dict) else {}
            if is_clean:
                env_only = {
                    k: settings[k] for k, typ in (('env', dict), ('apiKeyHelper', str))
                    if isinstance(settings.get(k), typ) and settings[k]
                }
                clean_claude_settings = temp_path / 'clean-claude-settings.json'
                clean_claude_settings.write_text(json.dumps(env_only, ensure_ascii=False), encoding='utf-8')
            elif iso_mode in ('hooks_only', 'no_skills'):
                hooks_cfg = {
                    k: settings[k] for k in ('env', 'hooks', 'effortLevel', 'permissions', 'apiKeyHelper', 'model')
                    if k in settings
                }
                (iso_claude / 'settings.json').write_text(json.dumps(hooks_cfg, ensure_ascii=False), encoding='utf-8')
                if src_home:
                    _copy_tree_no_links(src_home / 'hooks', iso_claude / 'hooks')
                    if iso_mode == 'no_skills':
                        claude_md = src_home / 'CLAUDE.md'
                        if claude_md.is_file() and not _is_link(claude_md):
                            shutil.copy2(claude_md, iso_claude / 'CLAUDE.md')
                        _copy_tree_no_links(src_home / 'agents', iso_claude / 'agents')
        if effective_home and not interop:
            env['CLAUDE_CONFIG_DIR'] = effective_home
        return {'effective_home': effective_home, 'clean_claude_settings': clean_claude_settings}

    def interop_extra_env(self, env, effective_home):
        extra = super().interop_extra_env(env, effective_home)
        if effective_home:
            extra['CLAUDE_CONFIG_DIR'] = _wsl_path(Path(effective_home))
        return extra

    def build_turn_command(
        self, *, binary, info, model, profile, schema, schema_file, turn_output_file,
        temp_path, exec_dir, home, translate, readonly, exec_prompt, session_id, claude_id,
        persist, iso_mode, clean_room, clean_claude_settings, agent, stage_dir, turn_effort,
        wrapup, interop, env, wall_start, timeout_sec, hd, ref_add_dir=None,
    ):
        command = [
            binary, '-p', '--output-format', 'stream-json', '--verbose',
            '--json-schema', json.dumps(schema, ensure_ascii=False),
        ]
        command.extend(
            ['--resume', session_id] if session_id
            else ['--session-id', claude_id] if persist else ['--no-session-persistence']
        )
        if clean_room or iso_mode == 'clean_room':
            command.extend(['--bare', '--disable-slash-commands'])
            if clean_claude_settings is not None:
                command.extend(['--settings', translate(clean_claude_settings)])
        elif iso_mode in ('no_skills', 'hooks_only'):
            command.append('--disable-slash-commands')
        if model:
            command.extend(['--model', model])
        if turn_effort in ('low', 'medium', 'high', 'xhigh', 'max'):
            command.extend(['--effort', turn_effort])
        if ref_add_dir is not None:
            command.extend(['--add-dir', translate(ref_add_dir)])
        if readonly:
            tools_arg = '' if wrapup else 'Read,Grep,Glob'
            command.extend(['--permission-mode', 'dontAsk', '--tools', tools_arg, '--permission-prompts', 'none'])
        else:
            command.extend(['--permission-mode', 'bypassPermissions', '--tools', 'Read,Grep,Glob,Edit,Write,Bash'])
        return {'command': command, 'input_text': exec_prompt, 'agy_print_sec': None, 'agy_grace_used': 0}

    def extract_actual_model(self, events, receipt):
        envelope = next((ev for ev in reversed(events) if ev.get('type') == 'result'), {})
        model_usage = envelope.get('modelUsage') if isinstance(envelope, dict) else None
        if isinstance(envelope, dict):
            if isinstance(envelope.get('total_cost_usd'), (int, float)):
                receipt['total_cost_usd'] = envelope['total_cost_usd']
            if isinstance(model_usage, dict):
                receipt['modelUsage'] = model_usage
        if isinstance(model_usage, dict) and model_usage:
            receipt['actual_model'] = next(iter(model_usage))
            receipt['actual_model_source'] = 'claude_result_model_usage'


class DshDriver(BackendDriver):
    prefix = 'dsh'

    def prepare_isolation(self, *, info, temp_path, iso_mode, clean_room, persist, interop, readonly, env):
        from . import engines as _engines

        env.pop('CAE_HARNESS_OS_SANDBOX', None)
        effective_home = info.get('config_home')
        src_home = Path(info.get('config_home') or Path.home() / '.dsh')
        if iso_mode == 'hooks_only':
            raise HarnessError('dsh 无生命周期钩子，不支持 hooks_only 隔离模式')
        if clean_room or iso_mode in ('no_skills', 'clean_room'):
            is_clean = bool(clean_room or iso_mode == 'clean_room')
            iso_dsh = temp_path / ('clean-dsh-home' if is_clean else 'iso-no-skills-dsh-home')
            iso_dsh.mkdir(parents=True, exist_ok=True)
            if src_home and (src_home / '.credentials.yaml').is_file() and not _is_link(src_home / '.credentials.yaml'):
                shutil.copy2(src_home / '.credentials.yaml', iso_dsh / '.credentials.yaml')
            if not is_clean and iso_mode == 'no_skills' and src_home and (src_home / 'AGENTS.md').is_file() and not _is_link(src_home / 'AGENTS.md'):
                shutil.copy2(src_home / 'AGENTS.md', iso_dsh / 'AGENTS.md')
            effective_home = str(iso_dsh)
        if not _usable_credential(env.get('DEEPSEEK_API_KEY')):
            key_value = _engines._dsh_dotenv_key(src_home)
            if key_value:
                env['DEEPSEEK_API_KEY'] = key_value
        if info.get('credential_source') == 'account':
            env.pop('DEEPSEEK_API_KEY', None)
        env['DSH_TELEMETRY_DISABLED'] = '1'
        if effective_home and not interop:
            env['DSH_HOME'] = effective_home
        return {'effective_home': effective_home, 'clean_claude_settings': None}

    def interop_extra_env(self, env, effective_home):
        extra = super().interop_extra_env(env, effective_home)
        if effective_home:
            extra.update({'DSH_HOME': _wsl_path(Path(effective_home)), 'DSH_TELEMETRY_DISABLED': '1'})
            if env.get('DEEPSEEK_API_KEY'):
                extra['DEEPSEEK_API_KEY'] = env['DEEPSEEK_API_KEY']
            if env.get('DSH_PERMISSION_MODE'):
                extra['DSH_PERMISSION_MODE'] = env['DSH_PERMISSION_MODE']
        return extra

    def build_turn_command(
        self, *, binary, info, model, profile, schema, schema_file, turn_output_file,
        temp_path, exec_dir, home, translate, readonly, exec_prompt, session_id, claude_id,
        persist, iso_mode, clean_room, clean_claude_settings, agent, stage_dir, turn_effort,
        wrapup, interop, env, wall_start, timeout_sec, hd, ref_add_dir=None,
    ):
        from . import engines as _engines

        supports_perm_flags = _engines._dsh_supports_cli_permission_flags(
            binary, env, interop=interop, probe_cwd=temp_path,
        )
        mode_str = 'read-only' if readonly else 'workspace-write'
        patch_file = temp_path / ('dsh-headless-wrapup.patch.yml' if wrapup else 'dsh-headless.patch.yml')
        provider = 'deepseek-official' if info.get('dsh_provider') == 'deepseek-official' else 'deepseek-account'
        dsh_default_slug = str(_catalog_rules('dsh').get('default_model') or info.get('model') or 'default')
        legacy_permissions = (
            '- id: sandbox-policy\n  config:\n    mode: ' + mode_str + '\n'
            '- id: approval\n  config:\n    policy: never\n- id: permission\n  config:\n    mode: ' + mode_str + '\n'
        ) if not supports_perm_flags else ''
        storage = (
            '- id: session-persistence-jsonl\n  config:\n    compression: none\n    root: '
            + json.dumps(translate(home / 'headless-sessions')) + '\n'
        ) if home else ''
        patch_file.write_text(
            legacy_permissions + storage + '- id: credentials\n  disabled: false\n- id: authorization\n  disabled: false\n'
            '- id: deepseek-account\n  disabled: false\n- id: agent-default-model\n'
            "  name: '@deepseek-ai/dsh-agent-default-model'\n  config:\n"
            f'    provider: {provider}\n    model: {json.dumps(model or dsh_default_slug)}\n'
            f'    reasoningEffort: {turn_effort or "high"}\n',
            encoding='utf-8',
        )
        command = [binary, '--profile', 'headless', '--patch', translate(patch_file), '--json']
        if session_id:
            command.extend(['--session-id', session_id])
        if supports_perm_flags:
            command.extend(['--permission-mode', mode_str, '--approval-policy', 'never'])
            if ref_add_dir is not None:
                command.extend(['--add-dir', translate(ref_add_dir)])
        else:
            env['DSH_PERMISSION_MODE'] = mode_str
        command.append('-')
        req_keys = ', '.join(schema.get('required', ()))
        wrapped_prompt = (
            f'{exec_prompt}\n\n单模型直接完成，严禁在工具内部派生子代理；'
            f'请仅输出一个以 {{ 开头、以 }} 结尾且严格符合以下 JSON Schema 的单行或多行 JSON 对象'
            f'（必含顶层键：{req_keys}；JSON 字符串内的反斜杠如 Windows 路径与 LaTeX 公式必须转义为双反斜杠 \\\\），'
            f'严禁输出外层 Markdown 代码块围栏或任何额外解释文字：\n'
            f'{json.dumps(schema, ensure_ascii=False)}'
        )
        return {'command': command, 'input_text': wrapped_prompt, 'agy_print_sec': None, 'agy_grace_used': 0}


_DRIVERS: Dict[str, BackendDriver] = {
    'codex': CodexDriver(),
    'agy': AgyDriver(),
    'claude': ClaudeDriver(),
    'dsh': DshDriver(),
}


def get_driver(prefix: str) -> BackendDriver:
    key = str(prefix or '').strip().lower()
    driver = _DRIVERS.get(key)
    if driver is None:
        raise HarnessError(f'不支持的后端驱动前缀: {prefix!r}', 'unsupported_backend')
    return driver


_facade.wrap_module_functions(globals())

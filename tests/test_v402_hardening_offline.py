# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""V4.0.2 核心加固离线回归：重负载部分成功账单、通用科学计算仓核验、核心调度补丁抢救与 Windows 沙箱临时目录权限。"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import importlib
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock


if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ


REPO_ROOT = Path(__file__).resolve().parents[1]
HOOKS_DIR = REPO_ROOT / 'template' / 'user-guard' / 'hooks'
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))
import reply_repeat_guard  # noqa: E402
import user_words  # noqa: E402

HARNESS_SCRIPT = REPO_ROOT / 'template' / 'user-guard' / 'skills' / 'cae-harness' / 'scripts' / 'cae_harness.py'
SPEC = importlib.util.spec_from_file_location('cae_harness_v402_test', HARNESS_SCRIPT)
HARNESS = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = HARNESS
SPEC.loader.exec_module(HARNESS)
HAS_HARNESS_PKG = hasattr(HARNESS, '_HARNESS_PKG_NAME')
if HAS_HARNESS_PKG:
    config_mod = importlib.import_module(f'{HARNESS._HARNESS_PKG_NAME}.config')
    dispatch = importlib.import_module(f'{HARNESS._HARNESS_PKG_NAME}.dispatch')
    engines = importlib.import_module(f'{HARNESS._HARNESS_PKG_NAME}.engines')
    obs = importlib.import_module(f'{HARNESS._HARNESS_PKG_NAME}.observability')
    observability = obs
    read_plan = importlib.import_module(f'{HARNESS._HARNESS_PKG_NAME}.read_plan')
    reconcile = importlib.import_module(f'{HARNESS._HARNESS_PKG_NAME}.reconcile')
    worktree = importlib.import_module(f'{HARNESS._HARNESS_PKG_NAME}.worktree')
else:
    config_mod = dispatch = engines = obs = observability = read_plan = reconcile = worktree = None
KIB = 1024
TASK_RECEIPT = {'status': 'ok', 'invocation': {}, 'token_usage': {'total_tokens': 10}}
TASK_BYTES = json.dumps(TASK_RECEIPT).encode('utf-8')

MODEL = 'gpt-6.2-sol'
ENGINE = f'codex:{MODEL}'
VERIFY = 'check-fixture'
OK = {'summary': 'done', 'content': 'done', 'evidence': [], 'unverified': []}

DISCONNECTED_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">\n'
    '  <path d="M 20 30 L 80 30"/>\n'
    '</svg>\n'
)
LEGACY_SVG = 'doc/legacy.svg'
TRACKED_SVG = 'doc/求解器 layout.SVG'
METADATA_TEXT = 'NONINFRINGEMENT, HOLDERS, DAMAGES.\n\n![附图](not-distributed.png)\n'


@unittest.skipIf(not HAS_HARNESS_PKG, "_harness retired in V6.0.0")
class TestPartialHeavyBillOffline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='hook-bill-')
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.state = root / 'state'
        self.ledgers = self.state / 'heavy_completions'
        self.ledgers.mkdir(parents=True)
        self.enterContext(patch_environ({
            'CAE_HARNESS_DEPTH': '0',
            'CAE_PLAN_STATE_DIR': str(self.state / 'dispatch_plans'),
            'USER_GUARD_DISABLE_TICKET_GATE': '0',
            'USER_GUARD_STATE_DIR': str(self.state),
            'LOCALAPPDATA': str(root / 'local-appdata'),
        }))

        self.run_id = 'v402-partial-batch'
        receipt = root / 'batch_receipt.json'
        reconcile = root / 'batch_reconcile.md'
        streams = [
            {
                'stream_id': 'S1', 'status': 'verification_failed', 'succeeded': False,
                'token_usage': {'input_tokens': 10000, 'output_tokens': 1000, 'total_tokens': 11000},
            },
            {
                'stream_id': 'S2', 'status': 'ok', 'succeeded': True,
                'token_usage': {'input_tokens': 20300, 'output_tokens': 2042, 'total_tokens': 22342},
            },
            {
                'stream_id': 'S3', 'status': 'upstream_wave_failed', 'succeeded': False,
                'token_usage': {
                    'input_tokens': None, 'output_tokens': None, 'total_tokens': None,
                    'usage_source': 'unreported_by_cli',
                },
            },
        ]
        self.entry = {
            'run_id': self.run_id, 'subcommand': 'batch', 'delivery_outcome': 'partial',
            'all_succeeded': False, 'reported_to_user': False,
            'streams': streams,
            'token_usage_summary': {'input_tokens': 30300, 'output_tokens': 3042, 'total_tokens': 33342},
            'receipt_file': str(receipt), 'reconcile_file': str(reconcile),
        }
        self.report = (
            '批次部分完成，`delivery_outcome = partial`，成功 1 路、失败 2 路，未达成整批成功。\n'
            '| 流 | 结果 | 输入 Token | 输出 Token | 总 Token |\n'
            '| --- | --- | --- | --- | --- |\n'
            '| S1 | 失败 / verification_failed | 10,000 | 1,000 | 11,000 |\n'
            '| S2 | 成功 / ok | 20,300 | 2,042 | 22,342 |\n'
            '| S3 | 失败 / upstream_wave_failed | 未暴露 | 未暴露 | 未暴露 |\n'
            '| 汇总 | | 30,300 | 3,042 | 33,342 |\n'
            f'回执 {receipt.name}。对账表 [{reconcile.name}]({reconcile.as_uri()})。\n'
        )
        self.local_result = '四个组件共 42 套测试、1,443 条断言全部通过，但外层验收缺 tutorials 致 S1 失败。'

    def check_stop_bill(self, sid, reply):
        ledger = self.ledgers / f'{sid}.json'
        ledger.write_text(json.dumps([self.entry]), encoding='utf-8')
        with user_words.session_state_lock(self.state, sid):
            decision = reply_repeat_guard._check_heavy_report_locked(
                {}, self.state, sid, 'turn-1', reply, 'block',
            )
        saved = json.loads(ledger.read_text(encoding='utf-8'))[0]
        self.assertEqual(saved['run_id'], self.run_id)
        return decision, saved['reported_to_user']

    def test_local_success_allowed_for_disclosed_partial_batch(self):
        for index, result in enumerate((
            self.local_result,
            '组件测试全部通过；单测全数通过。编译全部完成，语法与静态检查全部通过。',
            '本次派工的组件测试全部通过。',
            '本批成功 1 路。组件测试全部通过。',
            '### 任务与回执\n组件测试全部通过。',
            '[组件测试](tests.md)全部通过。',
            'Unit tests all passed.',
            'Not all streams succeeded. Unit tests all passed.',
        )):
            with self.subTest(result=result):
                decision, reported = self.check_stop_bill(f'local-{index}', self.report + result)
                self.assertIsNone(decision)
                self.assertTrue(reported)

    def test_batch_success_claims_blocked_even_after_failure_disclosure(self):
        for index, claim in enumerate((
            '本轮三路流全部通过',
            '任务全部成功',
            '本次派工全部通过',
            '全部流已完成',
            '所有子代理任务均成功',
            'all streams succeeded',
            'All three streams\nsucceeded',
            '所有任务和组件测试全部通过',
            '所有任务，以及组件测试全部通过',
            '[所有任务](run.md)和组件测试全部通过',
            '本次派工（3 路）均已成功',
            'Every stream succeeded',
            '组件测试全部通过且本次派工全部通过',
            '任务全部成功：0 路失败',
        )):
            with self.subTest(claim=claim):
                decision, reported = self.check_stop_bill(
                    f'batch-{index}', f'{self.report}{self.local_result}\n结论：{claim}。',
                )
                self.assertIsNotNone(decision)
                self.assertEqual(decision['decision'], 'block')
                self.assertIn('磁盘账单含未成功的任务', decision['reason'])
                self.assertFalse(reported)

    def test_local_success_does_not_replace_failure_disclosure(self):
        report = (
            self.report.split('\n', 1)[1]
            .replace('失败 / verification_failed', '已返回')
            .replace('失败 / upstream_wave_failed', '已返回')
        )
        decision, reported = self.check_stop_bill(
            'missing-failure',
            report + '失败数为 0；组件测试全部通过。[背景](https://example.invalid/partial)\n> S1 失败',
        )
        self.assertIsNotNone(decision)
        self.assertEqual(decision['decision'], 'block')
        self.assertIn('磁盘账单含未成功的任务', decision['reason'])
        self.assertFalse(reported)


class TestGroundingCaeOffline(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory(prefix='grounding-cae-'))
        self.repo = Path(temp).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GIT_')}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        self._git('init', '--template=')
        self._write(LEGACY_SVG, DISCONNECTED_SVG)
        self._write(TRACKED_SVG, '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"/>\n')
        self._write('.gitignore', 'doc/ignored.svg\n')
        self._git('add', '.')
        self._commit('Fixture baseline')

    def _write(self, rel, content):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    def _git(self, *args):
        result = subprocess.run(
            ['git', *args], cwd=self.repo, env=self.env,
            capture_output=True, text=True, encoding='utf-8', timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def _commit(self, message):
        self._git(
            '-c', 'user.name=Grounding Test', '-c', 'user.email=grounding@example.invalid',
            'commit', '-m', message,
        )

    def _check(self, target='.', *options, expected_code=0):
        result = subprocess.run(
            [sys.executable, '-B', '-X', 'utf8', str(HARNESS_SCRIPT), 'check-grounding',
             '--target', target, '--strict', '--doc-hygiene', *options],
            cwd=self.repo, env=self.env, capture_output=True, text=True, encoding='utf-8', timeout=30,
        )
        self.assertEqual(result.returncode, expected_code, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['ok'], expected_code == 0, report)
        return report

    def _assert_svg_findings(self, report, *paths):
        self.assertEqual(report['counts_by_category'], {'svg_disconnected_path': len(paths)}, report)
        self.assertCountEqual([item['file'] for item in report['findings']], paths)

    def test_whole_general_project_passes(self):
        for rel in (
            'CHANGELOG.md', 'LICENSE', 'NOTICE', 'LICENSE.md', 'CONTRIBUTORS.md',
            'backends/gpu/LICENSE.md', 'backends/gpu/nOtIcE.md', 'backends/cpu/CoPyInG.rst',
            'backends/cpu/CONTRIBUTORS.rst', 'backends/cpu/CONTRIBUTORS',
            'vendor/COPYING', 'vendor/NOTICE', 'vendor/NeWs.Md', 'vendor/ChangeLog.rst',
            'utils/bp/lean/.lake/packages/mathlib/README.md',
            '.mkl/share/doc/README.md',
        ):
            self._write(rel, METADATA_TEXT)

        agent_docs = (
            'backends/gpu/AGENTS.md', 'CLAUDE.md', 'GEMINI.md', '.github/copilot-instructions.md',
        )
        for rel in agent_docs:
            self._write(rel, '工具链约定使用 AGY、CODEX、DSH、CC、CLAUDE、GEMINI、WSL2 与 WORKTREE。\n')
        for rel, content in {
            'src/flux.f90': 'logical :: WENO\n',
            'src/time_scheme.inc': 'logical :: IMEX\n',
            'cases/channel.control': 'turbulence = LES\n',
            'Makefile': 'AMG = yes\n',
            'backends/cpu/makefile': 'RANS = yes\n',
            'backends/gpu/GNUmakefile': 'HIP = yes\n',
            'config/solver.mk': 'FFTW = yes\n',
            'src/solver.def': '#define PETSC\n',
            'config/configure': 'MUMPS=yes\n',
        }.items():
            self._write(rel, content)
        self._write(
            'README.md',
            '# 流体求解器\n\n'
            '求解器采用 WENO 和 IMEX。湍流模型可选 LES 与 RANS。\n'
            '构建配置包含 AMG、HIP、FFTW、PETSC 与 MUMPS。\n\n'
            '![既有架构图](doc/legacy.svg)\n',
        )

        report = self._check()
        self.assertEqual(report['workspace_mode']['mode'], 'general_project')
        self.assertEqual(report['finding_count'], 0, report)
        self.assertCountEqual(report['checked_files'], ['README.md', *agent_docs])

    def test_metadata_exemption_matches_only_standard_names(self):
        metadata = 'backends/gpu/LiCeNsE.Md'
        self._write(metadata, METADATA_TEXT)
        self.assertEqual(self._check(metadata)['checked_files'], [])
        self._write('backends/gpu/LICENSING.md', METADATA_TEXT)
        self._write('docs/notice.method.tex', 'METHODCLAIM\n')
        self._write('vendor/NEWS.rst', 'NONINFRINGEMENT\n')

        report = self._check(expected_code=2)
        self.assertCountEqual(
            report['checked_files'],
            ['backends/gpu/LICENSING.md', 'docs/notice.method.tex', 'vendor/NEWS.rst'],
        )
        findings = {(item['file'], item['category'], item['token']) for item in report['findings']}
        self.assertIn(('backends/gpu/LICENSING.md', 'broken_local_media_ref', 'not-distributed.png'), findings)
        self.assertIn(('docs/notice.method.tex', 'ungrounded_acronym', 'METHODCLAIM'), findings)
        self.assertIn(('vendor/NEWS.rst', 'ungrounded_acronym', 'NONINFRINGEMENT'), findings)

    def test_toolchain_anchors_are_limited_to_agent_instructions(self):
        self._write('CLAUDE.md', 'DSH 和 CODEX 使用 UNKNOWNTOOL。\n')
        self._write('doc/copilot-instructions.md', 'DSH 和 CODEX。\n')

        report = self._check(expected_code=2)
        self.assertCountEqual(
            [(item['file'], item['category'], item['token']) for item in report['findings']],
            [
                ('CLAUDE.md', 'ungrounded_acronym', 'UNKNOWNTOOL'),
                ('doc/copilot-instructions.md', 'ungrounded_acronym', 'DSH'),
                ('doc/copilot-instructions.md', 'ungrounded_acronym', 'CODEX'),
            ],
        )

    def test_explicit_legacy_svg_is_audited(self):
        report = self._check(LEGACY_SVG, expected_code=2)
        self.assertEqual(report['checked_files'], [LEGACY_SVG])
        self._assert_svg_findings(report, LEGACY_SVG)

    def test_base_ref_audits_added_and_modified_svgs(self):
        base = self._git('rev-parse', 'HEAD')
        self.assertEqual(self._check('.', '--base-ref', base)['checked_files'], [])
        new_svg = 'doc/new_bad.svg'
        untracked_svg = 'doc/untracked.svg'
        for rel in (new_svg, TRACKED_SVG, untracked_svg, 'doc/ignored.svg'):
            self._write(rel, DISCONNECTED_SVG)
        self._git('add', '--', new_svg)

        for state in ('staged', 'committed'):
            with self.subTest(state=state):
                if state == 'committed':
                    self._commit('Add diagram')
                report = self._check('.', '--base-ref', base, expected_code=2)
                self.assertCountEqual(report['checked_files'], [new_svg, TRACKED_SVG, untracked_svg])
                self._assert_svg_findings(report, new_svg, TRACKED_SVG, untracked_svg)

    def test_upstream_keeps_metadata_and_svg_checks(self):
        self._write('install.py', '# Upstream marker\n')
        self._write('template/user-guard/plugin.json', '{"version": "1.0.0"}\n')
        self._write('CHANGELOG.md', '## [1.0.0]\n\nRELEASECLAIM\n\n## [0.9.0]\n\nHISTORICALCLAIM\n')
        self._write('LEGAL.md', 'LEGALCLAIM\n')
        self._write('backends/gpu/LICENSE.md', METADATA_TEXT)
        self._write('CLAUDE.md', 'DSH\n')

        report = self._check(expected_code=2)
        self.assertEqual(report['workspace_mode']['mode'], 'upstream_config_repo')
        findings = {(item['file'], item['category'], item['token']) for item in report['findings']}
        self.assertIn(('CHANGELOG.md', 'ungrounded_acronym', 'RELEASECLAIM'), findings)
        self.assertNotIn(('CHANGELOG.md', 'ungrounded_acronym', 'HISTORICALCLAIM'), findings)
        self.assertIn(('LEGAL.md', 'ungrounded_acronym', 'LEGALCLAIM'), findings)
        self.assertIn(('CLAUDE.md', 'ungrounded_acronym', 'DSH'), findings)
        self.assertIn(('backends/gpu/LICENSE.md', 'ungrounded_acronym', 'NONINFRINGEMENT'), findings)
        self.assertIn(('backends/gpu/LICENSE.md', 'broken_local_media_ref', 'not-distributed.png'), findings)
        self.assertEqual(report['counts_by_category'].get('svg_disconnected_path'), 1, report)
        self.assertTrue(any(
            item['file'] == LEGACY_SVG and item['category'] == 'svg_disconnected_path'
            for item in report['findings']
        ))


@unittest.skipIf(not HAS_HARNESS_PKG, "_harness retired in V6.0.0")
class HarnessCoreOfflineTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='v402-'))).resolve()
        self.workspace = self.root / 'project'
        self.workspace.mkdir()
        self.plan_dir = self.root / 'state' / 'plans'
        self.receipt = self.root / 'receipt.json'
        self.enterContext(patch_environ({
            'CAE_HARNESS_DEPTH': '', 'CAE_DISABLE_HEAVY_COMPLETIONS': '1', 'CAE_DISABLE_OBSERVABILITY': '1',
            'LOCALAPPDATA': str(self.root / 'local-appdata'),
        }))
        self.enterContext(mock.patch.object(dispatch, '_enforce_human_locks', return_value=None))
        self.enterContext(mock.patch.object(dispatch, '_notify_controller_locks'))
        self.enterContext(mock.patch.object(dispatch, '_prepare_execution'))
        self.enterContext(mock.patch.object(dispatch, '_args_backends', return_value={
            'codex': {'available': True, 'safe_input_budget_tokens': 150000,
                      'models': [{'slug': MODEL, 'supported_efforts': ['high', 'xhigh', 'max']}]},
            'agy': {'available': True},
        }))
        self.quota = self.enterContext(mock.patch.object(dispatch, 'inspect_backend_quota_and_availability',
            return_value={'currently_available': True, 'quota_exceeded': False, 'unavailable_reason': None,
                          'quota_scheme': 'offline', 'quota_summary': 'fixture'}))
        self.enterContext(mock.patch.object(
            dispatch.worktree, '_default_worktree_lock_dir', return_value=self.root / 'locks',
        ))

    def args(self, command, *extra):
        return HARNESS.build_arg_parser().parse_args([
            command, '--caller', 'antigravity', '--plan-dir', str(self.plan_dir), *extra,
        ])

    def capture(self, command, args):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
            command(args)
        return json.loads(stdout.getvalue())

    def stream(self, stream_id='S1', **fields):
        return {'stream_id': stream_id, 'target': str(self.workspace), 'kind': 'review',
                'engine': ENGINE, 'tier': 'max', 'timeout': 30, 'subtask': 'Check fixture.', **fields}

    def spec(self, streams):
        path = self.root / 'spec.json'
        path.write_text(json.dumps(streams), encoding='utf-8')
        return str(path)

    def gate(self, entrypoint, scopes, worker, verifier, *, rounds=1, sid='S1'):
        output = ['--output', str(self.receipt), '--no-redact-output']
        with mock.patch.object(dispatch.worktree, 'should_use_isolated_worktree',
                               return_value=(True, 'temp_copy')), \
             mock.patch.object(dispatch, 'invoke_edit_worker', side_effect=worker), \
             mock.patch.object(dispatch, 'invoke_engine', side_effect=worker), \
             mock.patch.object(dispatch, '_run_observed_verification', side_effect=verifier):
            if entrypoint == 'gate':
                args = self.args('gate', '--worker', ENGINE, '--target', str(self.workspace),
                                 '--tier', 'max', '--task', 'Edit fixture.', '--verify-cmd', VERIFY,
                                 '--max-rounds', str(rounds), *output,
                                 *(arg for scope in scopes for arg in ('--write-scope', scope)))
                payload = self.capture(dispatch.cmd_gate, args)
                return payload, payload
            stream = self.stream(sid, kind='gate', verify_cmd=VERIFY, write_scope=scopes, max_rounds=rounds)
            args = self.args('batch', '--spec-file', self.spec([stream]), *output)
            payload = self.capture(dispatch.cmd_batch, args)
            return payload, payload['streams'][0]

    def gate_loop(self, worker, verifier, *, rounds=4):
        with contextlib.redirect_stderr(io.StringIO()):
            return dispatch.run_physics_gate_loop(
                self.workspace, 'Edit fixture.', VERIFY, worker, verifier,
                write_scope=['solver.py'], max_rounds=rounds,
            )

    def apply_patch(self, patch, target):
        env = {
            **os.environ,
            'GIT_CEILING_DIRECTORIES': str(target.parent),
            'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_CONFIG_NOSYSTEM': '1',
        }
        proc = subprocess.run(
            ['git', '-c', 'core.autocrlf=false', 'apply', str(patch)],
            cwd=target, env=env, capture_output=True, timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_plan_preflights_protected_test_files_for_cli_and_spec(self):
        test_dir = self.workspace / 'tests'
        test_dir.mkdir()
        test = test_dir / 'test_harness_offline.py'
        test.write_text('assert True\n', encoding='utf-8')
        verify = 'python -m unittest discover -s tests -p test_harness_offline.py'
        for options in (
            ['--kind', 'gate', '--engine', ENGINE, '--target', str(self.workspace),
             '--write-scope', 'tests/*.py', '--verify-cmd', verify],
            ['--spec-file', self.spec([self.stream(kind='gate', target=str(test), write_scope=['test_harness_offline.py'],
                                                 verify_cmd='python -m pytest test_harness_offline.py')])],
        ):
            with self.subTest(options=options):
                with self.assertRaises(HARNESS.HarnessError) as caught:
                    dispatch.cmd_plan(self.args('plan', *options))
                expected = 'tests/test_harness_offline.py' if '--kind' in options else 'test_harness_offline.py'
                self.assertEqual(caught.exception.status, 'scope_violation')
                self.assertEqual(caught.exception.details['verification_protected_paths'], [expected])
                self.assertIs(caught.exception.details['preflight_blocked'], True)
        self.assertFalse(self.plan_dir.exists())
        allowed = self.stream(kind='gate', write_scope=['solver.py'], verify_cmd=verify)
        report = self.capture(dispatch.cmd_plan, self.args('plan', '--spec-file', self.spec([allowed])))
        self.assertEqual(report['status'], 'PENDING')

    def test_batch_skips_keep_models_in_receipt_reconciliation_and_stop_record(self):
        other = self.root / 'other'
        other.mkdir()
        streams = [
            self.stream(kind='code', write_scope=['solver.py'], model='planned-model'),
            self.stream('S2', wave=2, engine='codex:default', model='model-field'),
            self.stream('S3', wave=2, engine='codex:@review', execution_profile={'model': 'profile-field'}),
            self.stream('S4', wave=2),
            self.stream('S5', wave=2, engine='codex:review'),
            self.stream('S6', wave=2, engine='agy:quota-model', target=str(other)),
            self.stream('S7', wave=3, engine='agy:queued-model', target=str(other)),
        ]
        args = self.args('batch', '--spec-file', self.spec(streams), '--session-id', 'v402-session',
                         '--allow-nested-headless-agy', '--output', str(self.receipt), '--no-redact-output')
        self.quota.side_effect = [
            {'currently_available': True, 'quota_exceeded': False},
            {'currently_available': False, 'quota_exceeded': True, 'unavailable_reason': 'quota_exhausted'},
        ]
        with patch_environ({'CAE_DISABLE_HEAVY_COMPLETIONS': '0'}), \
             mock.patch.object(dispatch, '_resolve_plan_streams', return_value=(streams, False)), \
             mock.patch.object(dispatch.worktree, 'should_use_isolated_worktree', return_value=(False, 'test')), \
             mock.patch.object(dispatch, 'invoke_engine', side_effect=HARNESS.HarnessError('worker failed')) as worker:
            report = self.capture(dispatch.cmd_batch, args)
        worker.assert_called_once()
        expected = [
            ('failed', MODEL), ('upstream_wave_failed', 'model-field'), ('upstream_wave_failed', 'profile-field'),
            ('upstream_wave_failed', MODEL), ('upstream_wave_failed', None),
            ('quota_exhausted', 'quota-model'), ('quota_exhausted', 'queued-model'),
        ]
        self.assertEqual([(row['status'], row.get('model')) for row in report['streams']], expected)
        receipt = json.loads(self.receipt.read_text(encoding='utf-8'))
        self.assertEqual([(row['status'], row.get('model')) for row in receipt['streams']], expected)
        stop_path = self.plan_dir.parent / 'heavy_completions' / 'v402-session.json'
        stop = json.loads(stop_path.read_text(encoding='utf-8'))[-1]
        self.assertEqual([(row['status'], row.get('model')) for row in stop['streams']], expected)
        reconciliation = Path(report['reconciliation']['report_file']).read_text(encoding='utf-8')
        for _, model in expected:
            if model is not None:
                self.assertIn(f'/ `{model}`', reconciliation)

    def test_trace_merges_bad_parsed_cmd_with_shell_reads_and_keeps_real_files(self):
        docs = self.workspace / 'docs'
        docs.mkdir()
        for name in ('a.md', 'b.md', 'c.md', 'plain.md', 'head.md', 'tail file.md',
                     'rg.md', 'rg file.md', 'grep.md', 'pattern.md', 'not-read.md'):
            (docs / name).write_text('fixture\n', encoding='utf-8')
        (docs / 'folder').mkdir()
        (self.workspace / 'structured.md').touch()
        events = [
            {'type': 'item.completed', 'item': {'type': 'command_execution', 'exit_code': 0,
             'command': 'nl -ba docs/a.md | sed -n "1,80p"',
             'parsed_cmd': [{'type': 'read', 'path': p} for p in ('nl', 'docs/folder', 'structured.md')]}},
            {'type': 'event_msg', 'payload': {'type': 'exec_command_end', 'exit_code': 0,
             'command': 'sed -n "1,80p" <docs/b.md; nl --number-width 2 docs/c.md'}},
            {'type': 'command_execution', 'exit_code': 0,
             'command': 'head -n 1 docs/head.md; tail -n 5 "docs/tail file.md"; nl docs/plain.md'},
            {'type': 'command_execution', 'exit_code': 0,
             'command': 'rg -n "docs/pattern.md" docs/rg.md "docs/rg file.md" | head -n 2'},
            {'type': 'command_execution', 'exit_code': 0,
             'command': 'grep -r -n -e "docs/pattern.md" -- docs/grep.md'},
            {'type': 'exec_command_end', 'exit_code': 0, 'command': 'rg "docs/not-read.md"'},
            {'type': 'exec_command_end', 'exit_code': 1, 'command': 'cat docs/not-read.md'},
        ]
        reads, *_ = engines._session_trace(events, self.workspace, None)
        self.assertEqual(reads, ['docs/a.md', 'docs/b.md', 'docs/c.md', 'docs/grep.md', 'docs/head.md',
                                 'docs/plain.md', 'docs/rg file.md', 'docs/rg.md', 'docs/tail file.md', 'structured.md'])

    def test_citation_does_not_treat_dash_suffixes_as_filenames(self):
        (self.workspace / 'paper–1.yml').write_text('paper: one\n', encoding='utf-8')
        report = engines._citation_audit(
            {'content': 'paper–1.yml:10 和 draft—2.yaml:3。`paper–1.yml`:1–2；见—docs/missing.yml:5。'},
            self.workspace, ['paper–1.yml'], [],
        )
        self.assertEqual(report['missing_files'], ['docs/missing.yml'])
        self.assertEqual(report['unopened_cited_files'], ['docs/missing.yml'])
        self.assertEqual(report['out_of_range_lines'],
                         [{'file': 'paper–1.yml', 'line_start': 1, 'line_end': 2, 'line_count': 1}])

    def test_temporary_artifacts_are_skipped_but_external_refs_and_wsl_remain(self):
        win_users = 'C:' + r'\Users'
        posix_home = '/ho' + 'me'
        prompt = (
            r'/tmp/verify.XXXXXX /tmp/cae_mesh_verify.2x/fixture.py /var/tmp/cae-harness-01/brain/a.md '
            + win_users + r'\demo\AppData\Local\Temp\cae-harness-wt-01\worktree\src.py '
            r'D:\ScratchTemp\cae-harness-state\notes.md <TEMP>/tmp/placeholder.md '
            + posix_home + '/demo/cfd/brain/plan.md '
            + posix_home + '/other/declared.md '
            + r'/tmp/real-draft.md D:\papers\solver.md '
            + posix_home + '/demo/declared.md'
        )
        with patch_environ({'TEMP': r'D:\ScratchTemp'}):
            found, hints = engines._detect_undeclared_cross_workspace_paths(
                prompt, self.workspace, [posix_home + '/demo/declared.md'], interop=True,
            )
        self.assertEqual(
            found,
            [posix_home + '/demo/cfd/brain/plan.md', posix_home + '/other/declared.md', '/tmp/real-draft.md', r'D:\papers\solver.md'],
        )
        self.assertIn('windows_interop', hints[0])
        self.assertEqual(engines._detect_undeclared_cross_workspace_paths(
            '/var/tmp/cae_mesh_verify/fixture.py <TEMP>/tmp/placeholder.md', self.workspace, interop=True,
        ), ([], []))

    def test_single_gate_stops_after_two_identical_executed_failures(self):
        worker = mock.Mock()
        tail = 'same failure\n' + 'x' * 994
        verifier = mock.Mock(side_effect=[(2, 'a' * 1300 + tail.replace('\n', '\r\n')),
                                          (2, 'b' * 1300 + tail)])
        result = self.gate_loop(worker, verifier)
        self.assertEqual(result['status'], 'verification_failed')
        self.assertEqual(result['rounds_used'], 2)
        self.assertIs(result['history'][1]['verify_stalled_identical_failure'], True)
        self.assertIs(result['verify_stalled_identical_failure'], True)
        self.assertEqual(verifier.call_count, 2)
        self.assertEqual(worker.call_count, 2)

    def test_gate_continues_when_worker_or_failure_changes(self):
        for change in ('worker', 'exit-code', 'tail', 'verifier-file'):
            (self.workspace / 'solver.py').write_bytes(b'baseline\n')

            def worker(_prompt, number):
                if change == 'worker' and number == 2:
                    (self.workspace / 'solver.py').write_bytes(b'updated\n')

            def verifier(_command, directory):
                calls.append(1)
                if change == 'verifier-file' and len(calls) == 1:
                    (directory / 'solver.py').write_bytes(b'verifier change\n')
                return verifications[len(calls) - 1]

            calls = []
            verifications = [(2, 'failure'), (3 if change == 'exit-code' else 2,
                             'different failure' if change == 'tail' else 'failure'), (0, 'ok')]
            with self.subTest(change=change):
                result = self.gate_loop(worker, verifier)
                self.assertEqual(result['status'], 'ok')
                self.assertEqual(result['rounds_used'], 3)
                self.assertNotIn('verify_stalled_identical_failure', result)

    @unittest.skipUnless(shutil.which('git'), 'Git is needed to produce and apply the patch')
    def test_single_failed_gate_rescues_applicable_utf8_diff_against_dirty_baseline(self):
        (self.workspace / 'solver.py').write_bytes('原有未提交内容\r\n'.encode())
        (self.workspace / 'remove.txt').write_bytes(b'delete this\n')
        (self.workspace / 'untouched.txt').write_bytes(b'preexisting edit\n')
        apply_root = self.root / 'apply'
        shutil.copytree(self.workspace, apply_root)
        worktrees = []

        def worker(_engine, directory, *_args, receipt, **_kw):
            worktrees.append(directory)
            receipt['invocation_started'] = True
            (directory / 'solver.py').write_bytes('修正后的内容'.encode())
            (directory / 'remove.txt').unlink()
            (directory / 'new file.txt').touch()
            return OK

        def verifier(_command, directory, **_kw):
            (directory / 'build').mkdir()
            (directory / 'build' / 'verify.log').write_bytes(b'temporary\n')
            return subprocess.CompletedProcess([], 1, '', 'failure')

        payload, result = self.gate('gate', ['*.py', '*.txt'], worker, verifier)
        self.assertEqual(result['status'], 'verification_failed')
        self.assertIs(result['scope_verified'], True)
        self.assertIs(result['isolated_worktree_committed'], False)
        self.assertEqual(result['changed_files'], [])
        self.assertFalse(worktrees[0].exists())
        self.assertEqual((self.workspace / 'solver.py').read_bytes(), '原有未提交内容\r\n'.encode())
        patch = self.plan_dir / 'salvage' / f'{payload["run_id"]}_S1.patch'
        self.assertEqual(Path(result['salvaged_patch_file']), patch)
        self.assertEqual(json.loads(self.receipt.read_text(encoding='utf-8'))['salvaged_patch_file'], str(patch))
        raw = patch.read_bytes()
        self.assertFalse(raw.startswith(b'\xef\xbb\xbf'))
        text = raw.decode('utf-8')
        self.assertIn('-原有未提交内容', text)
        self.assertIn('+修正后的内容', text)
        self.assertNotIn('untouched.txt', text)
        self.assertNotIn('verify.log', text)
        self.apply_patch(patch, apply_root)
        self.assertEqual((apply_root / 'solver.py').read_bytes(), '修正后的内容'.encode())
        self.assertFalse((apply_root / 'remove.txt').exists())
        self.assertEqual((apply_root / 'new file.txt').read_bytes(), b'')

    @unittest.skipUnless(shutil.which('git'), 'Git is needed to generate the patch')
    def test_salvage_keeps_legacy_source_bytes_from_verified_scope(self):
        name = 'legacy.txt'
        before = b'initial: \xe9\n'
        after = b'edited: \xff\n'
        (self.workspace / name).write_bytes(before)

        def verify(_command, directory, **_kw):
            (directory / name).write_bytes(after)
            return subprocess.CompletedProcess([], 1, '', 'failed')

        for entrypoint in ('gate', 'batch'):
            with self.subTest(entrypoint=entrypoint):
                apply_root = self.root / ('apply-' + entrypoint)
                shutil.copytree(self.workspace, apply_root)
                _, result = self.gate(entrypoint, [name], mock.Mock(return_value=OK), verify)
                self.assertEqual(result['status'], 'verification_failed')
                self.assertIs(result['scope_verified'], True)
                patch = Path(result['salvaged_patch_file'])
                self.assertIn('GIT binary patch', patch.read_text(encoding='utf-8'))
                self.apply_patch(patch, apply_root)
                self.assertEqual((apply_root / name).read_bytes(), after)
                self.assertEqual((self.workspace / name).read_bytes(), before)

    @unittest.skipUnless(shutil.which('git'), 'Git is needed to generate the patch')
    def test_salvage_falls_back_to_host_snapshot_when_scope_exceeds_precapture_cap(self):
        for idx in range(3):
            (self.workspace / f'mod_{idx}.py').write_bytes(f'v{idx}\n'.encode())
        apply_root = self.root / 'apply-cap'
        shutil.copytree(self.workspace, apply_root)

        def worker(_engine, directory, *_args, receipt, **_kw):
            receipt['invocation_started'] = True
            (directory / 'mod_2.py').write_bytes(b'updated_v2\n')
            return OK

        verifier = mock.Mock(return_value=subprocess.CompletedProcess([], 1, '', 'failed'))
        with mock.patch.object(dispatch, '_GATE_SALVAGE_PRECAPTURE_MAX_FILES', 1):
            _, result = self.gate('gate', ['*.py'], worker, verifier)
        self.assertEqual(result['status'], 'verification_failed')
        patch = Path(result['salvaged_patch_file'])
        self.apply_patch(patch, apply_root)
        self.assertEqual((apply_root / 'mod_2.py').read_bytes(), b'updated_v2\n')

    @unittest.skipUnless(shutil.which('git'), 'Git is needed to generate the patch')
    def test_batch_gate_saves_edits_on_worker_and_verifier_timeout(self):
        for timed_out in ('worker', 'verifier'):
            isolated = []

            def worker(_engine, directory, *_args, receipt, **_kw):
                isolated.append(directory)
                receipt['invocation_started'] = True
                (directory / 'created.py').write_bytes(b'work in progress\n')
                if timed_out == 'worker':
                    raise HARNESS.HarnessError('worker timed out', 'timeout')
                return OK

            verifier = mock.Mock(side_effect=HARNESS.HarnessError('verify timed out', 'timeout', process_started=True))
            with self.subTest(timed_out=timed_out):
                payload, stream = self.gate('batch', ['created.py'], worker, verifier, sid='gate-B')
                self.assertEqual(stream['status'], 'timeout')
                self.assertIs(stream['scope_verified'], True)
                self.assertIs(stream['isolated_worktree_committed'], False)
                self.assertEqual(stream['changed_files'], [])
                patch = self.plan_dir / 'salvage' / f'{payload["run_id"]}_gate-B.patch'
                self.assertEqual(Path(stream['salvaged_patch_file']), patch)
                self.assertIn('+work in progress', patch.read_text(encoding='utf-8'))
                self.assertFalse(isolated[0].exists())
                self.assertFalse((self.workspace / 'created.py').exists())
                self.assertEqual(verifier.call_count, int(timed_out == 'verifier'))

    @unittest.skipUnless(shutil.which('git'), 'Git is needed to generate the patch')
    def test_batch_gate_stops_on_same_failure_and_retains_patch(self):
        calls = []

        def worker(_engine, directory, *_args, receipt, **_kw):
            calls.append(directory)
            receipt['invocation_started'] = True
            if len(calls) == 1:
                (directory / 'solver.py').write_bytes(b'candidate\n')
            return OK

        verifier = mock.Mock(return_value=subprocess.CompletedProcess([], 1, 'failed', ''))
        payload, stream = self.gate('batch', ['solver.py'], worker, verifier, rounds=4)
        self.assertEqual(stream['status'], 'verification_failed')
        self.assertEqual(stream['rounds_used'], 2)
        self.assertEqual(len(calls), 2)
        self.assertIs(stream['round_history'][-1]['verify_stalled_identical_failure'], True)
        self.assertIs(stream['verify_stalled_identical_failure'], True)
        self.assertIs(payload['verify_stalled_identical_failure'], True)
        self.assertIn('+candidate', Path(stream['salvaged_patch_file']).read_text(encoding='utf-8'))

    def test_gate_skips_patch_for_committed_unchanged_or_out_of_scope_runs(self):
        for entrypoint in ('gate', 'batch'):
            for mode, expected in (
                ('committed', 'ok'), ('unchanged', 'verification_failed'), ('outside', 'scope_violation'),
            ):
                live_file = self.workspace / 'solver.py'
                live_file.write_bytes(b'baseline\n')

                def worker(_engine, directory, *_args, receipt, **_kw):
                    receipt['invocation_started'] = True
                    if mode != 'unchanged':
                        (directory / 'solver.py').write_bytes(b'edited\n')
                    if mode == 'outside':
                        (directory / 'leak.py').touch()
                    return OK

                verifier = mock.Mock(return_value=subprocess.CompletedProcess([], int(mode != 'committed'), '', ''))
                with self.subTest(entrypoint=entrypoint, mode=mode):
                    _, result = self.gate(entrypoint, ['solver.py'], worker, verifier)
                    self.assertEqual(result['status'], expected)
                    self.assertNotIn('salvage_error', result)
                    self.assertEqual(live_file.read_bytes(), b'edited\n' if mode == 'committed' else b'baseline\n')
                    if mode == 'outside':
                        self.assertEqual(result['scope_violations'], ['leak.py'])
                        verifier.assert_not_called()
                        # V5 无条件授权子集补丁抢救：剔除越界 leak.py，单独保全已授权 solver.py 草稿
                        self.assertEqual(result.get('salvage_trust'), 'unverified_draft')
                        patch_body = Path(result['salvaged_patch_file']).read_text(encoding='utf-8')
                        self.assertIn('+edited', patch_body)
                        self.assertNotIn('leak.py', patch_body)
                    else:
                        self.assertNotIn('salvaged_patch_file', result)
        self.assertTrue((self.plan_dir / 'salvage').is_dir())

    def test_salvage_rejects_linked_directory_without_replacing_gate_failure(self):
        outside = self.root / 'outside'
        outside.mkdir()
        salvage_dir = self.plan_dir / 'salvage'
        self.plan_dir.mkdir(parents=True)
        real_is_link = dispatch._is_link

        def is_link(path, **kw):
            return path == salvage_dir or real_is_link(path, **kw)

        def worker(_engine, directory, *_args, receipt, **_kw):
            receipt['invocation_started'] = True
            (directory / 'solver.py').write_bytes(b'candidate\n')
            return OK

        try:
            salvage_dir.symlink_to(outside, target_is_directory=True)
            link_detector = contextlib.nullcontext()
        except OSError:
            salvage_dir.mkdir()
            link_detector = mock.patch.object(obs, '_is_link', side_effect=is_link)
        with link_detector:
            _, result = self.gate('gate', ['solver.py'], worker,
                                  mock.Mock(return_value=subprocess.CompletedProcess([], 1, '', 'failed')))
        self.assertEqual(result['status'], 'verification_failed')
        self.assertNotIn('salvaged_patch_file', result)
        self.assertIn('符号链接', result['salvage_error'])
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(list(salvage_dir.iterdir()), [])

    def test_writer_groups_large_burst_by_stream_and_preserves_event_order(self):
        self.assertGreaterEqual(obs.TRACE_QUEUE_MAXSIZE, 2048)
        ready = threading.Event()
        original_loop = obs.RunObserver._writer_loop

        def delayed_writer(observer):
            if ready.wait(10):
                original_loop(observer)

        with mock.patch.object(obs.RunObserver, '_writer_loop', delayed_writer), \
             mock.patch.object(obs, '_redact_obs_value', side_effect=lambda value: value), \
             mock.patch.object(obs, '_open_append_no_link', wraps=obs._open_append_no_link) as opened:
            observer = obs.RunObserver('burst', self.plan_dir, heartbeat_interval_sec=60)
            try:
                for sid in ('S1', 'S2'):
                    observer.mark_stream_started(sid, engine=ENGINE)
                with observer._events_ready:
                    for i in range(800):
                        for sid in ('S1', 'S2'):
                            observer._queue_trace_locked(sid, {'event_type': 'verify_output', 'summary': str(i)})
                    observer._queue_trace_locked('S1', {'event_type': 'verify_output',
                                                       'summary': 'x' * obs.TRACE_LINE_MAX_BYTES})
                for sid in ('S1', 'S2'):
                    observer.mark_stream_finished(sid, 'ok')
                observer.finish('ok')
            finally:
                ready.set()
                observer.close()
        self.assertEqual(opened.call_count, 2)
        live = json.loads(observer.live_file.read_text(encoding='utf-8'))
        self.assertEqual(live['status'], 'ok')
        for sid in ('S1', 'S2'):
            self.assertEqual(live['streams'][sid]['dropped_events'], 0)
            lines = observer._trace_path_for(sid).read_bytes().splitlines()
            self.assertTrue(all(len(line) + 1 <= obs.TRACE_LINE_MAX_BYTES for line in lines))
            events = [json.loads(line) for line in lines]
            self.assertEqual(events[0]['event_type'], 'stream_started')
            self.assertEqual(events[-1]['event_type'], 'stream_finished')
            self.assertEqual([event['summary'] for event in events[1:801]], [str(i) for i in range(800)])
            self.assertEqual(len(events), 803 if sid == 'S1' else 802)
            if sid == 'S1':
                self.assertIs(events[-2]['truncated'], True)

    def test_writer_rolls_back_short_batch_write_and_counts_all_dropped_events(self):
        observer = obs.RunObserver('short', self.plan_dir, streams_meta=[{'stream_id': 'S1'}],
                                  heartbeat_interval_sec=60)
        trace = observer._trace_path_for('S1')
        original = b'{"event_type":"existing"}\n'
        trace.write_bytes(original)
        write = os.write
        try:
            with mock.patch.object(obs.os, 'write', side_effect=lambda fd, data: write(fd, data[:-2])):
                observer._append_trace_events('S1', [{'summary': 'first'}, {'summary': 'second'}])
            observer.finish('ok')
        finally:
            observer.close()
        self.assertEqual(trace.read_bytes(), original)
        live = json.loads(observer.live_file.read_text(encoding='utf-8'))
        self.assertEqual(live['streams']['S1']['dropped_events'], 2)
        self.assertIn('dropped_trace_events', live['warnings'])

    def test_open_failure_in_batched_drain_drops_only_failed_event_and_retries_rest(self):
        observer = obs.RunObserver('open-retry', self.plan_dir, streams_meta=[{'stream_id': 'S1'}],
                                  heartbeat_interval_sec=60)
        try:
            with mock.patch.object(
                obs, '_open_append_no_link', wraps=obs._open_append_no_link,
                side_effect=[OSError('模拟首次打开失败'), mock.DEFAULT],
            ):
                observer._append_trace_events('S1', [{'summary': 'failed append'}, {'summary': 'later event'}])
            observer.finish('ok')
        finally:
            observer.close()
        live = json.loads(observer.live_file.read_text(encoding='utf-8'))
        self.assertEqual(live['streams']['S1']['dropped_events'], 1)
        page = obs.read_trace_page(self.plan_dir, observer.run_id, stream_id='S1')
        self.assertEqual([ev['summary'] for ev in page['events']], ['later event'])


@unittest.skipIf(not HAS_HARNESS_PKG, "_harness retired in V6.0.0")
class TestWindowsManagedTempDirAclOffline(unittest.TestCase):
    def test_user_profile_parent_uses_inheritable_mkdir_on_windows_and_0o700_outside(self):
        sandbox = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='win-acl-'))).resolve()
        user_home = sandbox / 'user-home'
        user_temp = user_home / 'AppData' / 'Local' / 'Temp'
        shared_temp = sandbox / 'shared-temp'
        user_temp.mkdir(parents=True)
        shared_temp.mkdir(parents=True)

        with patch_environ({
            'USERPROFILE': str(user_home),
            'LOCALAPPDATA': str(user_home / 'AppData' / 'Local'),
        }):
            if os.name == 'nt':
                self.assertTrue(config_mod._windows_inheritable_user_temp_parent(user_temp))
                self.assertFalse(config_mod._windows_inheritable_user_temp_parent(shared_temp))
                self.assertFalse(config_mod._windows_inheritable_user_temp_parent(Path(user_home.anchor)))
                if shutil.which('icacls'):
                    for p in (user_temp, shared_temp):
                        grant_proc = subprocess.run(
                            ['icacls', str(p), '/grant', '*S-1-5-11:(OI)(CI)(RX)'],
                            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10,
                        )
                        self.assertEqual(grant_proc.returncode, 0, grant_proc.stderr)
                with mock.patch.object(config_mod.tempfile, 'mkdtemp') as mkdtemp_mock:
                    with config_mod._managed_temp_dir(prefix='cae-harness-wt-', dir=str(user_temp)) as wt_dir:
                        self.assertTrue(wt_dir.is_dir())
                        self.assertEqual(wt_dir.parent.resolve(), user_temp.resolve())
                        mkdtemp_mock.assert_not_called()
                        if shutil.which('icacls'):
                            wt_acl = sandbox / 'wt.acl'
                            acl_proc = subprocess.run(
                                ['icacls', str(wt_dir), '/save', str(wt_acl)], capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=10,
                            )
                            self.assertEqual(acl_proc.returncode, 0, acl_proc.stderr)
                            wt_sddl = wt_acl.read_bytes().decode('utf-16-le', errors='ignore')
                            self.assertIn(';AU)', wt_sddl)
                            self.assertNotIn('D:P', wt_sddl)
                    self.assertFalse(wt_dir.exists())
                with mock.patch.object(config_mod.tempfile, 'mkdtemp', wraps=config_mod.tempfile.mkdtemp) as mkdtemp_spy:
                    with config_mod._managed_temp_dir(prefix='cae-harness-wt-', dir=str(shared_temp)) as ext_dir:
                        self.assertTrue(ext_dir.is_dir())
                        mkdtemp_spy.assert_called_once()
                        if shutil.which('icacls'):
                            ext_acl = sandbox / 'ext.acl'
                            ext_proc = subprocess.run(
                                ['icacls', str(ext_dir), '/save', str(ext_acl)], capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=10,
                            )
                            self.assertEqual(ext_proc.returncode, 0, ext_proc.stderr)
                            ext_sddl = ext_acl.read_bytes().decode('utf-16-le', errors='ignore')
                            self.assertTrue(ext_sddl.strip())
                            if 'D:P' in ext_sddl:
                                self.assertNotIn(';AU)', ext_sddl)
                    self.assertFalse(ext_dir.exists())
            else:
                self.assertFalse(config_mod._windows_inheritable_user_temp_parent(user_temp))
                with config_mod._managed_temp_dir(prefix='cae-harness-wt-', dir=str(user_temp)) as pos_dir:
                    self.assertTrue(pos_dir.is_dir())
                    self.assertEqual(pos_dir.stat().st_mode & 0o777, 0o700)
                self.assertFalse(pos_dir.exists())


@unittest.skipIf(not HAS_HARNESS_PKG, "_harness retired in V6.0.0")
class TestWaveAndBudgetOffline(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory(prefix='wave-budget-'))
        self.scratch = Path(temp).resolve()
        self.target = self.scratch / 'project'
        self.target.mkdir()
        self.enterContext(patch_environ({
            'CAE_HARNESS_DEPTH': '',
            'CAE_DISABLE_HEAVY_COMPLETIONS': '1',
            'CAE_DISABLE_OBSERVABILITY': '1',
            'USER_GUARD_STATE_DIR': str(self.scratch / 'state'),
            'LOCALAPPDATA': str(self.scratch / 'local'),
        }))
        self.enterContext(mock.patch.object(Path, 'home', return_value=self.scratch))
        self.enterContext(mock.patch.object(dispatch, '_notify_controller_locks'))
        self.enterContext(mock.patch.object(dispatch, '_enforce_human_locks', return_value=None))
        self.enterContext(mock.patch.object(dispatch, '_prepare_execution'))
        self.enterContext(mock.patch.object(dispatch, '_git_head', return_value=None))
        self.enterContext(mock.patch.object(engines, '_snapshot_git', return_value=(None, set())))
        self.enterContext(mock.patch.object(reconcile, '_reconcile_git_porcelain', return_value={}))
        self.enterContext(mock.patch.object(dispatch.worktree, 'should_use_isolated_worktree',
                                            return_value=(False, 'disabled_by_env')))
        self.enterContext(mock.patch.object(dispatch.worktree, 'worktree_commit_lock',
                                            side_effect=lambda *a, **kw: contextlib.nullcontext()))
        self.enterContext(mock.patch.object(dispatch, '_args_backends', return_value={
            'codex': {'available': True, 'safe_input_budget_tokens': 300_000,
                      'models': [{'slug': MODEL, 'supported_efforts': ['high', 'max']}]},
        }))
        self.enterContext(mock.patch.object(dispatch, 'inspect_backend_quota_and_availability', return_value={
            'currently_available': True, 'quota_exceeded': False, 'unavailable_reason': None,
            'quota_scheme': 'offline', 'quota_summary': 'fixture',
        }))

    def args(self, command, *options):
        return dispatch.build_arg_parser().parse_args([
            command, '--caller', 'antigravity', '--target', str(self.target),
            '--plan-dir', str(self.scratch / 'plans'), *options,
        ])

    def receipt(self, handler, args):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
            code = handler(args)
        return code, json.loads(stdout.getvalue())

    def stream(self, stream_id, **fields):
        return {'stream_id': stream_id, 'kind': 'review', 'target': str(self.target), 'engine': ENGINE,
                'tier': 'max', 'subtask': f'fixture {stream_id}', **fields}

    def spec(self, streams):
        path = self.scratch / 'spec.json'
        path.write_text(json.dumps(streams), encoding='utf-8', newline='\n')
        return str(path)

    def make_file(self, rel, data=b'fixture\n'):
        path = self.target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def run_batch(self, streams, *, failures=()):
        started = []

        def worker(_engine, _root, prompt, *_a, **kw):
            sid = next(stream['stream_id'] for stream in streams if f"fixture {stream['stream_id']}\n" in prompt + '\n')
            started.append(sid)
            kw['receipt']['invocation_started'] = True
            if sid in failures:
                raise dispatch.HarnessError('离线流失败')
            return OK

        with mock.patch.object(dispatch, 'invoke_engine', side_effect=worker):
            _, payload = self.receipt(dispatch.cmd_batch, self.args('batch', '--spec-file', self.spec(streams)))
        return {row['stream_id']: row for row in payload['streams']}, started

    def test_plan_and_batch_reject_invalid_wave_dependencies(self):
        for fields in (
            {'depends_on': 'earlier'}, {'depends_on': None}, {'depends_on': [1]},
            {'depends_on': ['missing']}, {'depends_on': ['current']},
            {'depends_on': ['same-wave']}, {'depends_on': ['later']},
            {'strict_upstream_root': 1}, {'strict_upstream_root': 'false'},
        ):
            streams = [
                self.stream('current', wave=2, **fields), self.stream('earlier'),
                self.stream('same-wave', wave=2), self.stream('later', wave=3),
            ]
            for command in ('plan', 'batch'):
                with self.subTest(command=command, fields=fields):
                    with (
                        mock.patch.object(dispatch, 'choose_engine') as engine,
                        self.assertRaises(dispatch.HarnessError) as caught,
                    ):
                        getattr(dispatch, f'cmd_{command}')(self.args(command, '--spec-file', self.spec(streams)))
                    self.assertEqual(caught.exception.status, 'spec_invalid')
                    self.assertEqual(caught.exception.details['stream_id'], 'current')
                    engine.assert_not_called()

    def test_plan_preserves_explicit_dependencies_and_batch_checks_approved_spec(self):
        earlier = self.stream('earlier')
        earlier.pop('stream_id')
        raw = [self.stream('later', wave=2, depends_on=['S2'], strict_upstream_root=True), earlier]
        code, plan = self.receipt(dispatch.cmd_plan, self.args('plan', '--spec-file', self.spec(raw)))
        self.assertEqual(code, 0)
        self.assertEqual(plan['streams'][0]['depends_on'], ['S2'])
        self.assertIs(plan['streams'][0]['strict_upstream_root'], True)
        self.assertEqual(plan['streams'][1]['stream_id'], 'S2')
        args = self.args('batch')
        args._approved_ticket = {'streams': [self.stream('broken', depends_on=['absent'])]}
        with self.assertRaises(dispatch.HarnessError) as caught:
            dispatch.cmd_batch(args)
        self.assertEqual(caught.exception.status, 'spec_invalid')

    def test_explicit_dependencies_use_prior_outcomes_across_roots(self):
        other = self.scratch / 'other'
        other.mkdir()
        streams = [
            self.stream('dependent', wave=2, target=str(other), depends_on=['failed-read', 'failed-write'],
                        run_on_upstream_failure=True),
            self.stream('depends-on-ready', wave=2, depends_on=['ready'], kind='code', write_scope=['solver.py']),
            self.stream('explicitly-independent', wave=2, depends_on=[]),
            self.stream('transitive', wave=3, depends_on=['dependent']),
            self.stream('failed-write', kind='code', write_scope=['solver.py']),
            self.stream('failed-read', target=str(other)),
            self.stream('ready'),
        ]
        rows, started = self.run_batch(streams, failures=('failed-read', 'failed-write'))
        self.assertEqual(rows['dependent']['failed_upstream_stream_ids'], ['failed-read', 'failed-write'])
        self.assertIn('failed-read, failed-write', rows['dependent']['error'])
        self.assertEqual(rows['dependent']['status'], 'upstream_wave_failed')
        self.assertEqual(rows['transitive']['failed_upstream_stream_ids'], ['dependent'])
        self.assertEqual(rows['transitive']['status'], 'upstream_wave_failed')
        self.assertEqual(rows['depends-on-ready']['status'], 'ok')
        self.assertEqual(rows['explicitly-independent']['status'], 'ok')
        self.assertCountEqual(started[:3], ['failed-read', 'failed-write', 'ready'])
        self.assertCountEqual(started[3:], ['depends-on-ready', 'explicitly-independent'])

    def test_implicit_wave_barrier_checks_paths_and_globs(self):
        self.make_file('src/flux1a.py')
        self.make_file('src/flux3.py')
        self.make_file('src/flux[12].py')
        ok = ['other-character-class', 'other-extension', 'read-orthogonal', 'read-literal', 'read-opt-in', 'read-implicit']
        blocked = ['write-overlap', 'nested-overlap', 'read-overlap', 'read-implicit-overlap', 'read-dir-implicit', 'strict', 'strict-read']
        streams = [
            self.stream('failed', kind='code', write_scope=['src/**/flux[12]*.py']),
            self.stream('other-character-class', kind='code', wave=2, write_scope=['src/flux[34]?.py']),
            self.stream('other-extension', kind='code', wave=2, write_scope=['src/*.md']),
            self.stream('read-orthogonal', wave=2, files=['src/flux3.py']),
            self.stream('read-literal', wave=2, files=['src/flux[12].py']),
            self.stream('read-opt-in', wave=2, files=['src/flux1a.py'], run_on_upstream_failure=True),
            self.stream('write-overlap', kind='code', wave=2, write_scope=['src/*1?.py']),
            self.stream('nested-overlap', kind='code', wave=2, target=str(self.target / 'src'), write_scope=['flux1*.py']),
            self.stream('read-overlap', wave=2, files=['src/flux1a.py']),
            self.stream('read-implicit', wave=2, target=str(self.target / 'src' / 'flux3.py')),
            self.stream('read-implicit-overlap', wave=2, target=str(self.target / 'src' / 'flux1a.py')),
            self.stream('read-dir-implicit', wave=2, target=str(self.target / 'src')),
            self.stream('strict', kind='code', wave=2, write_scope=['docs'], strict_upstream_root=True),
            self.stream('strict-read', wave=2, files=['src/flux3.py'], strict_upstream_root=True),
        ]
        rows, started = self.run_batch(streams, failures=['failed'])
        self.assertEqual(rows['failed']['status'], 'failed')
        self.assertEqual({rows[sid]['status'] for sid in ok}, {'ok'})
        self.assertEqual({rows[sid]['status'] for sid in blocked}, {'upstream_wave_failed'})
        for sid in blocked:
            self.assertEqual(rows[sid]['failed_upstream_stream_ids'], ['failed'])
        self.assertCountEqual(started, ['failed', *ok])

    def test_implicit_wave_barrier_treats_dot_and_empty_write_scope_as_whole_root(self):
        self.make_file('input.txt')
        for scope in (['.'], []):
            with self.subTest(scope=scope):
                rows, started = self.run_batch([
                    self.stream('failed', kind='code', write_scope=scope),
                    self.stream('review-file', wave=2, files=['input.txt']),
                    self.stream('write-file', kind='code', wave=2, write_scope=['other.py']),
                ], failures=['failed'])
                self.assertEqual(rows['failed']['status'], 'failed')
                self.assertEqual(rows['review-file']['status'], 'upstream_wave_failed')
                self.assertEqual(rows['write-file']['status'], 'upstream_wave_failed')
                self.assertEqual(started, ['failed'] if scope else [])

    def test_gate_and_batch_stop_on_identical_failure_despite_verify_build_artifacts(self):
        solver = self.make_file('solver.py')
        for command in ('gate', 'batch'):
            with self.subTest(command=command):
                prompts = []

                def worker(_engine, root, prompt, *_a, **kwargs):
                    prompts.append(prompt)
                    kwargs['receipt']['invocation_started'] = True
                    if len(prompts) == 1:
                        (root / solver.name).write_bytes(b'candidate 1\n')
                    return OK

                args = (
                    self.args('gate', '--worker', ENGINE, '--task', 'Edit fixture.', '--tier', 'max',
                              '--verify-cmd', VERIFY, '--write-scope', solver.name, '--max-rounds', '4')
                    if command == 'gate' else
                    self.args('batch', '--spec-file', self.spec([
                        self.stream('gate-flow', kind='gate', verify_cmd=VERIFY, write_scope=[solver.name], max_rounds=4),
                    ]))
                )
                round_idx = [0]

                def verify_side_effect(_cmd, cwd, **_kw):
                    round_idx[0] += 1
                    bdir = Path(cwd) / 'build'
                    bdir.mkdir(exist_ok=True)
                    (bdir / f'verify_r{round_idx[0]}.log').write_bytes(f'r{round_idx[0]}\n'.encode())
                    tail = 'baseline.py:12\r\nidentical' if round_idx[0] == 1 else 'baseline.py:12\nidentical'
                    return subprocess.CompletedProcess([], 2, tail, '')

                with (
                    mock.patch.object(dispatch, 'invoke_edit_worker', side_effect=worker),
                    mock.patch.object(dispatch, 'invoke_engine', side_effect=worker),
                    mock.patch.object(dispatch, '_run_observed_verification', side_effect=verify_side_effect) as verify,
                ):
                    _, payload = self.receipt(getattr(dispatch, f'cmd_{command}'), args)
                row = payload if command == 'gate' else payload['streams'][0]
                history = row['history'] if command == 'gate' else row['round_history']
                self.assertEqual(row['status'], 'verification_failed')
                self.assertEqual(row['rounds_used'], 2)
                self.assertEqual(len(prompts), 2)
                self.assertEqual(verify.call_count, 2)
                self.assertIs(payload['verify_stalled_identical_failure'], True)
                self.assertIs(row['verify_stalled_identical_failure'], True)
                self.assertIs(history[-1]['verify_stalled_identical_failure'], True)
                self.assertEqual(history[0]['worker_changed_files'], [solver.name])
                self.assertEqual(history[1]['worker_changed_files'], [])
                self.assertIn("status='blocked'", prompts[-1])
                self.assertIn("block_reason='insufficient_write_scope'", prompts[-1])
                self.assertIn('result.reason', prompts[-1])
                self.assertIn('baseline.py:12', prompts[-1])
                self.assertIn('勿在授权文件内做无效试探修改', prompts[-1])
                solver.write_bytes(b'baseline\n')

    def test_gate_and_batch_round2_verifier_backed_out_of_scope_blockage(self):
        solver = self.make_file('solver.py', b'orig\n')
        outside_doc = self.make_file('docs/records/preexisting_record.md', b'clean_room\n')
        for command in ('gate', 'batch'):
            with self.subTest(command=command):
                solver.write_bytes(b'orig\n')
                seen_contracts = []

                def worker(_engine, root, _prompt, *_a, **kwargs):
                    kwargs['receipt']['invocation_started'] = True
                    contract = kwargs.get('block_contract') or {}
                    seen_contracts.append(dict(contract))
                    if len(seen_contracts) == 1:
                        (root / solver.name).write_bytes(b'fixed solver\n')
                        return OK if command == 'batch' else json.dumps(OK, ensure_ascii=False)
                    claim = {
                        'status': 'blocked',
                        'reason': 'insufficient_write_scope',
                        'items': ['docs/records/preexisting_record.md'],
                        'evidence': 'docs/records/preexisting_record.md:22 outside write_scope',
                    }
                    blockage = engines._verify_blocked_claim(
                        claim, contract, (self.target, root), os.environ, False,
                    )
                    raise dispatch.HarnessError('任务必需条件已核实，当前流已阻断', 'blocked', blockage=blockage)

                args = (
                    self.args('gate', '--worker', ENGINE, '--task', 'Edit solver.', '--tier', 'max',
                              '--verify-cmd', VERIFY, '--write-scope', solver.name, '--max-rounds', '3')
                    if command == 'gate' else
                    self.args('batch', '--spec-file', self.spec([
                        self.stream('gate-flow', kind='gate', verify_cmd=VERIFY, write_scope=[solver.name], max_rounds=3),
                    ]))
                )
                verify_fail = subprocess.CompletedProcess(
                    [], 1, 'FAIL: docs/records/preexisting_record.md:22: unrelated identifier', '',
                )
                with (
                    mock.patch.object(dispatch, 'invoke_edit_worker', side_effect=worker),
                    mock.patch.object(dispatch, 'invoke_engine', side_effect=worker),
                    mock.patch.object(dispatch, '_run_observed_verification', return_value=verify_fail) as verify,
                ):
                    _, payload = self.receipt(getattr(dispatch, f'cmd_{command}'), args)
                row = payload if command == 'gate' else payload['streams'][0]
                self.assertEqual(row['status'], 'blocked')
                self.assertEqual(verify.call_count, 1)
                self.assertEqual(len(seen_contracts), 2)
                self.assertEqual(
                    seen_contracts[1].get(('insufficient_write_scope', 'docs/records/preexisting_record.md')),
                    'verifier_cited_outside_write_scope',
                )
                self.assertEqual(row['blockage']['reason'], 'insufficient_write_scope')
                self.assertTrue(outside_doc.is_file())

    def test_gate_does_not_stop_when_exit_code_or_tail_changes(self):
        for second in ((3, 'original'), (2, 'different')):
            with self.subTest(second=second):
                worker = mock.Mock()
                verify = mock.Mock(side_effect=[(2, 'original'), second, (0, 'pass')])
                with contextlib.redirect_stderr(io.StringIO()):
                    result = dispatch.run_physics_gate_loop(self.target, 'fixture', VERIFY, worker, verify, max_rounds=3)
                self.assertEqual(result['status'], 'ok')
                self.assertEqual(result['rounds_used'], 3)
                self.assertNotIn('verify_stalled_identical_failure', result)

    def capacity(self, files, *, inline=False, channel='cae_harness_headless', readonly=True):
        return dispatch._plan_capacity_assessment(self.target, files, readonly, channel, inline, {}, 0, prefix='codex')

    def test_tool_read_budget_counts_empty_files_and_handles_exact_chunk_boundary(self):
        files = [self.make_file(f'piece{i}.txt', data).name for i, data in enumerate(
            [b'a' * (45 * KIB), b'b' * (45 * KIB + 1), b''] + [b'c'] * 5
        )]
        below = self.capacity(files[:-1])
        self.assertEqual(below['estimated_tool_read_chunks'], 8)
        self.assertIs(below['exceeds_tool_read_budget'], False)
        above = self.capacity(files)
        self.assertEqual(above['estimated_tool_read_chunks'], 9)
        self.assertEqual(above['non_inline_bytes'], 90 * KIB + 6)
        self.assertIs(above['exceeds_tool_read_budget'], True)
        self.assertIn('工具分页读取', above['capacity_warnings'][0])
        self.assertEqual([f for shard in above['suggested_shards'] for f in shard['files']], files)
        self.assertEqual([shard['file_count'] for shard in above['suggested_shards']], [7, 1])
        for params in ({'inline': True}, {'channel': 'native_subagent'}, {'readonly': False}):
            with self.subTest(params=params):
                normal = self.capacity(files, **params)
                self.assertEqual(normal['estimated_tool_read_chunks'], 0)
                self.assertEqual(normal['non_inline_bytes'], 0)
                self.assertIs(normal['exceeds_tool_read_budget'], False)

    def test_tool_read_budget_measures_only_spill_and_caps_shard_size(self):
        first = self.make_file('first.md', b'a' * (96 * KIB)).name
        second = self.make_file('second.md', b'b' * (128 * KIB)).name
        third = self.make_file('third.md', b'c' * (128 * KIB)).name
        files = [first, second, third]
        with mock.patch.object(dispatch, '_inline_readonly_cap_bytes', return_value=128 * KIB):
            at_limit = self.capacity(files, inline=True)
            self.assertEqual(at_limit['non_inline_bytes'], 256 * KIB)
            self.assertEqual(at_limit['estimated_tool_read_chunks'], 6)
            self.assertIs(at_limit['exceeds_tool_read_budget'], False)
            self.make_file(third, b'c' * (128 * KIB + 1))
            over_limit = self.capacity(files, inline=True)
        self.assertEqual(over_limit['non_inline_bytes'], 256 * KIB + 1)
        self.assertEqual(over_limit['estimated_tool_read_chunks'], 6)
        self.assertIs(over_limit['exceeds_tool_read_budget'], True)
        self.assertTrue(all(shard['estimated_bytes'] <= 256 * KIB for shard in over_limit['suggested_shards']))
        self.make_file(third, b'c' * (600 * KIB))
        bulk = self.capacity(files)
        self.assertEqual([shard['estimated_bytes'] for shard in bulk['suggested_shards']], [224 * KIB, 256 * KIB])
        self.assertEqual(bulk['suggested_shards'][-1]['file_total_bytes'], 600 * KIB)
        self.assertEqual(bulk['suggested_shards'][-1]['required_file_segments'], 3)
        self.assertEqual(self.capacity([])['estimated_tool_read_chunks'], bulk['estimated_tool_read_chunks'])
        self.assertEqual(self.capacity([third])['suggested_shards'], [])

    def test_plan_and_read_plan_surface_paging_budget_and_tunables(self):
        files = [self.make_file(f'page{i}.md', b'x' * (96 * KIB)).name for i in range(4)]
        tunables = {'readonly_warn_tool_read_chunks': 2, 'readonly_warn_non_inline_kib': 1024}
        specs = [self.stream('paging', files=files)]
        with (
            mock.patch.object(dispatch, '_headless_tunables', return_value=tunables),
            mock.patch.object(dispatch, '_inline_readonly_cap_bytes', return_value=128 * KIB),
        ):
            with self.assertRaises(HARNESS.HarnessError) as over_ctx:
                dispatch.cmd_plan(self.args('plan', '--spec-file', self.spec(specs)))
            self.assertEqual(over_ctx.exception.status, 'over_input_budget_requires_sharding')
            _, plan = self.receipt(
                dispatch.cmd_plan,
                self.args('plan', '--spec-file', self.spec(specs), '--allow-over-budget'),
            )
        stream = plan['streams'][0]
        self.assertIs(stream['exceeds_tool_read_budget'], True)
        self.assertEqual(stream['non_inline_bytes'], 288 * KIB)
        self.assertEqual(stream['estimated_tool_read_chunks'], 9)
        self.assertIn('工具分页读取超预算', plan['chat_brief'])
        engine_profile = {
            'engine': ENGINE, 'prefix': 'codex', 'model': MODEL, 'ready': True, 'max_workers': 2,
            'input_budget_tokens': 400_000, 'context_window_tokens': 500_000, 'inline_cap_bytes': 128 * KIB,
        }
        with (
            mock.patch.object(read_plan, '_headless_tunables', return_value=tunables),
            mock.patch.object(read_plan, '_resolve_read_plan_engines', return_value=[engine_profile]),
        ):
            _, report = self.receipt(read_plan.cmd_read_plan, self.args('read-plan', '--cross-client-mode', 'single'))
        self.assertIs(report['exceeds_tool_read_budget'], True)
        self.assertEqual(report['non_inline_bytes'], 288 * KIB)
        self.assertEqual(report['estimated_tool_read_chunks'], 9)
        self.assertIn('2 块', report['capacity_warnings'][0])
        self.assertTrue(all(shard['estimated_bytes'] <= 256 * KIB for shard in report['suggested_shards']))
        self.assertEqual(json.loads(Path(report['plan_json_file']).read_text(encoding='utf-8'))['suggested_shards'],
                         report['suggested_shards'])

    def test_dispatch_commands_exempt_only_output_and_its_atomic_temp(self):
        self.make_file('solver.py')
        self.make_file('.agentignore', b'ignored.txt\n')
        output = self.target / 'reports' / 'receipt[r].json'
        output.parent.mkdir()
        temp = output.with_name(f'.{output.name}.tmp.{os.getpid()}.' + 'a' * 32)
        neighbor = output.with_name('receiptr.json')

        for command in ('task', 'audit', 'gate', 'batch'):
            for neighbor_changed in (False, True):
                with self.subTest(command=command, neighbor_changed=neighbor_changed):
                    output.unlink(missing_ok=True)
                    temp.unlink(missing_ok=True)
                    neighbor.unlink(missing_ok=True)

                    def worker(*_a, **kw):
                        output.write_bytes(b'pending receipt')
                        temp.write_bytes(b'atomic temp file')
                        if neighbor_changed:
                            neighbor.write_bytes(b'unrelated change')
                        kw['receipt']['invocation_started'] = True
                        return OK

                    def auditor(_engine, _root, _prompt, _backends, _timeout, files, *_a, **kw):
                        worker(**kw)
                        return {'summary': '完成', 'read_files': files, 'unread_files': [], 'findings': []}

                    options = {
                        'task': ['--kind', 'review', '--engine', ENGINE, '--task', 'Check fixture.', '--tier', 'max'],
                        'audit': ['--left', ENGINE, '--single'],
                        'gate': ['--worker', ENGINE, '--task', 'Edit fixture.', '--tier', 'max',
                                 '--verify-cmd', VERIFY, '--write-scope', 'solver.py'],
                        'batch': ['--spec-file', self.spec([self.stream('readonly')])],
                    }
                    args = self.args(command, *options[command], '--output', str(output))
                    with (
                        mock.patch.object(dispatch, 'invoke_engine', side_effect=worker),
                        mock.patch.object(dispatch, 'invoke_edit_worker', side_effect=worker),
                        mock.patch.object(dispatch, 'invoke_readonly_engine', side_effect=auditor),
                        mock.patch.object(dispatch, '_run_observed_verification',
                                          return_value=subprocess.CompletedProcess([], 0, 'ok', '')),
                    ):
                        _, payload = self.receipt(getattr(dispatch, f'cmd_{command}'), args)
                    row = payload if command != 'batch' else payload['streams'][0]
                    self.assertEqual(row['status'], 'scope_violation' if neighbor_changed else 'ok')
                    self.assertEqual(row['changed_files'], ['reports/receiptr.json'] if neighbor_changed else [])
                    self.assertIn('建议将 --output 置于目标仓外', payload['preflight_diagnostics'][0])
                    self.assertEqual(json.loads(output.read_text(encoding='utf-8'))['preflight_diagnostics'],
                                     payload['preflight_diagnostics'])

    def test_output_outside_target_does_not_exempt_same_named_target_file(self):
        outside = self.scratch / 'project-other' / 'receipt.json'
        args = self.args('task', '--kind', 'review', '--engine', ENGINE, '--task', 'Check fixture.',
                         '--output', str(outside))

        def worker(*_a, **_kw):
            self.make_file('receipt.json')
            return OK

        with mock.patch.object(dispatch, 'invoke_engine', side_effect=worker):
            _, row = self.receipt(dispatch.cmd_task, args)
        self.assertEqual(row['status'], 'scope_violation')
        self.assertEqual(row['changed_files'], ['receipt.json'])
        self.assertNotIn('preflight_diagnostics', row)
        self.assertTrue(outside.is_file())


@unittest.skipIf(not HAS_HARNESS_PKG, "_harness retired in V6.0.0")
class SnapshotOutputOfflineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='v402-snapshot-')
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.enterContext(patch_environ({'LOCALAPPDATA': str(self.temp / 'local-appdata')}))
        self.root = self.temp / 'target'
        self.root.mkdir()

    def deny_binary_read(self, *paths, error=errno.EACCES):
        real_open = Path.open

        def open_file(path, mode='r', *args, **kwargs):
            if path in paths and mode == 'rb':
                raise OSError(error, '模拟文件读取失败', str(path))
            return real_open(path, mode, *args, **kwargs)

        return mock.patch.object(Path, 'open', autospec=True, side_effect=open_file)

    def isolated_fixture(self, *, fast_stat=False):
        iso_root = self.temp / 'isolated'
        iso_root.mkdir()
        for root in (self.root, iso_root):
            (root / 'a.py').write_bytes(b'a = 1\n')
        return worktree.IsolatedWorktree(
            src_root=self.root,
            iso_root=iso_root,
            scratch_root=self.temp / 'scratch',
            mode='temp_copy',
            git_info=None,
            wt_top=iso_root,
            src_before_snap=engines.snapshot_files(self.root, fast_stat=fast_stat),
            iso_before_snap=engines.snapshot_files(iso_root, fast_stat=fast_stat),
            tool_env={},
            ignore_dirs=None,
            ignore_patterns=[],
        )

    def test_regular_file_denial_uses_same_fingerprint_in_both_snapshot_paths(self):
        blocked = self.root / 'blocked.dat'
        blocked.write_bytes(b'blocked')
        readable = self.root / 'readable.txt'
        data = b'readable\n'
        readable.write_bytes(data)
        attrs = blocked.lstat()
        expected_readable = f'{hashlib.sha256(data).hexdigest()}:{stat.S_IMODE(readable.stat().st_mode)}'

        for error in (errno.EACCES, errno.EPERM):
            with self.subTest(error=error), self.deny_binary_read(blocked, error=error):
                with self.assertRaises(engines.HarnessError) as strict_err:
                    engines.snapshot_files(self.root, fast_stat=False)
                self.assertIs(strict_err.exception.details.get('unreadable_file'), True)
                expected = f'unreadable:{error}:{attrs.st_size}:{attrs.st_mtime_ns}'
                full = engines.snapshot_files(self.root, fast_stat=False, allow_unreadable=True)
                self.assertEqual(full['blocked.dat'], expected)
                self.assertEqual(full['readable.txt'], expected_readable)
                self.assertEqual(engines.snapshot_files(self.root, fast_stat=False, allow_unreadable=True), full)
                self.assertEqual(worktree._snapshot_single_entry(self.root, 'blocked.dat', allow_unreadable=True), expected)
                with mock.patch.object(engines, '_snapshot_git', return_value=(None, {'blocked.dat'})):
                    fast = engines.snapshot_files(self.root, fast_stat=True, allow_unreadable=True)
                self.assertEqual(fast['blocked.dat'], expected)
                self.assertTrue(fast['readable.txt'].startswith('stat:'))
                self.assertEqual(
                    worktree._snapshot_single_entry(
                        self.root, 'blocked.dat', fast_stat=True, include_fast_digest=True, allow_unreadable=True,
                    ),
                    expected,
                )

    def test_metadata_and_non_permission_read_failures_remain_unverified(self):
        path = self.root / 'sample.txt'
        path.write_bytes(b'sample')
        before = engines.snapshot_files(self.root)
        with self.deny_binary_read(path, error=errno.EIO):
            report = engines._safe_changes_report(before, self.root, [], readonly=True)
            self.assertIs(report['scope_verified'], False)
            self.assertEqual(report['scope_error_path'], path.name)
            with self.assertRaises(OSError) as raised:
                worktree._snapshot_single_entry(self.root, path.name)
            self.assertEqual(raised.exception.errno, errno.EIO)

        real_lstat = Path.lstat

        def lstat(candidate, *args, **kwargs):
            if candidate == path:
                raise PermissionError(errno.EACCES, '模拟元数据访问被拒绝', str(candidate))
            return real_lstat(candidate, *args, **kwargs)

        with mock.patch.object(Path, 'lstat', autospec=True, side_effect=lstat):
            report = engines._safe_changes_report(before, self.root, [], readonly=True)
        self.assertIs(report['scope_verified'], False)
        self.assertEqual(report['scope_error_path'], path.name)

    def test_unreadable_changes_keep_scope_results_and_readable_changes(self):
        blocked = self.root / 'allowed.dat'
        blocked.write_bytes(b'old')
        with self.deny_binary_read(blocked):
            before = engines.snapshot_files(self.root, allow_unreadable=True)
            unchanged = engines._safe_changes_report(before, self.root, [], readonly=True, allow_unreadable=True)
            self.assertTrue(unchanged['scope_verified'])
            self.assertEqual(unchanged['changed_files'], [])
            self.assertEqual(unchanged['scope_violations'], [])

        blocked.write_bytes(b'different size')
        outside = self.root / 'outside.json'
        outside.write_bytes(TASK_BYTES)
        (self.root / 'readable.txt').write_bytes(b'change')
        changes = ['allowed.dat', 'outside.json', 'readable.txt']
        with self.deny_binary_read(blocked, outside):
            strict = engines._safe_changes_report(before, self.root, ['allowed.dat', 'readable.txt'], readonly=False)
            self.assertFalse(strict['scope_verified'])
            self.assertIs(strict.get('scope_error_unreadable'), True)
            writable = engines._safe_changes_report(
                before, self.root, ['allowed.dat', 'readable.txt'], readonly=False, allow_unreadable=True,
            )
            readonly = engines._safe_changes_report(before, self.root, [], readonly=True, allow_unreadable=True)
        self.assertTrue(writable['scope_verified'])
        self.assertEqual(writable['changed_files'], changes)
        self.assertEqual(writable['scope_violations'], ['outside.json'])
        self.assertEqual(writable['unreadable_changed_files'], ['allowed.dat', 'outside.json'])
        self.assertTrue(readonly['scope_verified'])
        self.assertEqual(readonly['scope_violations'], changes)
        self.assertFalse(readonly.get('external_harness_receipts'))

    def test_commit_refuses_unreadable_changes_even_when_allowed_paths_omit_them(self):
        wt = self.isolated_fixture()
        (wt.iso_root / 'a.py').write_bytes(b'a = 2\n')
        denied = wt.iso_root / 'denied.dat'
        denied.write_bytes(b'denied')
        for scopes, violations in (
            (['a.py', 'denied.dat'], []),
            (['a.py'], ['denied.dat']),
            ([], ['denied.dat']),
        ):
            for allowed in (None, ['a.py']):
                with self.subTest(scopes=scopes, allowed=allowed), self.deny_binary_read(denied), \
                     mock.patch.object(worktree, 'worktree_commit_lock') as host_lock:
                    result = worktree.commit_isolated_changes(wt, scopes, allowed_paths=allowed)
                    host_lock.assert_not_called()
                    self.assertIs(result['committed'], False)
                    self.assertEqual(result['committed_files'], [])
                    scope = result['scope_report']
                    self.assertIs(scope['scope_verified'], True)
                    self.assertEqual(scope['scope_violations'], violations)
                    self.assertEqual(scope['unreadable_changed_files'], ['denied.dat'])
                    self.assertEqual(scope['changed_files'], ['a.py', 'denied.dat'])
        self.assertEqual((self.root / 'a.py').read_bytes(), b'a = 1\n')
        self.assertFalse((self.root / 'denied.dat').exists())

    def test_commit_reports_denial_found_after_a_metadata_only_snapshot(self):
        with mock.patch.object(engines, '_snapshot_git', return_value=(None, set())):
            wt = self.isolated_fixture(fast_stat=True)
            self.assertEqual(wt.iso_before_snap['a.py'].count(':'), 4)
            changed = wt.iso_root / 'a.py'
            changed.write_bytes(b'a = 20\n')
            with self.deny_binary_read(changed):
                result = worktree.commit_isolated_changes(wt, ['a.py'], lock_dir=self.temp / 'locks')
        self.assertIs(result['committed'], False)
        self.assertIs(result['scope_report']['scope_verified'], True)
        self.assertEqual(result['scope_report']['scope_violations'], [])
        self.assertEqual(result['scope_report']['unreadable_changed_files'], ['a.py'])
        self.assertEqual((self.root / 'a.py').read_bytes(), b'a = 1\n')

    def test_unreadable_host_fingerprint_after_apply_preserves_rollback(self):
        wt = self.isolated_fixture()
        (wt.iso_root / 'a.py').write_bytes(b'a = 20\n')
        host = self.root / 'a.py'
        real_open = Path.open
        real_write = worktree._uguard.atomic_write_bytes
        host_written = False

        def write(path, data, **kwargs):
            nonlocal host_written
            real_write(path, data, **kwargs)
            if path == host:
                host_written = True

        def open_file(path, mode='r', *args, **kwargs):
            if host_written and path == host and mode == 'rb':
                raise PermissionError(errno.EACCES, '模拟宿主回写后无法读取', str(path))
            return real_open(path, mode, *args, **kwargs)

        with mock.patch.object(Path, 'open', autospec=True, side_effect=open_file), \
             mock.patch.object(worktree._uguard, 'atomic_write_bytes', side_effect=write), \
             mock.patch.object(worktree, '_enforce_human_locks'):
            with self.assertRaises(engines.HarnessError) as raised:
                worktree.commit_isolated_changes(wt, ['a.py'], lock_dir=self.temp / 'locks')
        self.assertEqual(raised.exception.details['unreadable_changed_files'], ['a.py'])
        self.assertIs(raised.exception.details['rollback_ok'], True)
        self.assertEqual(host.read_bytes(), b'a = 1\n')

    def test_only_new_matching_receipts_are_exempt_in_readonly_scope(self):
        (self.root / 'edited.json').write_bytes(TASK_BYTES)
        (self.root / 'removed.json').write_bytes(TASK_BYTES)
        (self.root / 'converted.json').mkdir()
        before = engines.snapshot_files(self.root)
        (self.root / 'edited.json').write_bytes(TASK_BYTES + b'\n')
        (self.root / 'removed.json').unlink()
        (self.root / 'converted.json').rmdir()
        (self.root / 'converted.json').write_bytes(TASK_BYTES)
        (self.root / 'out').mkdir()
        for name, document in (
            ('out/task.json', TASK_RECEIPT),
            ('batch.json', {'status': 'ok', 'streams': [], 'delivery_outcome': 'ok'}),
            ('versioned.json', {'status': 'failed', 'invocation': {}, 'schema_version': 1}),
            ('plain.json', {'status': 'ok', 'invocation': {}}),
            ('no-status.json', {'streams': [], 'schema_version': 1}),
            ('no-invocation.json', {'status': 'ok', 'schema_version': 1}),
            ('array.json', [TASK_RECEIPT]),
            ('task.jsonl', TASK_RECEIPT),
        ):
            (self.root / name).write_bytes(json.dumps(document).encode('utf-8'))
        (self.root / 'malformed.json').write_bytes(TASK_BYTES + b' invalid')

        readonly = engines._safe_changes_report(before, self.root, [], readonly=True)
        receipts = ['batch.json', 'out/task.json', 'versioned.json']
        self.assertTrue(readonly['scope_verified'])
        self.assertEqual(readonly['external_harness_receipts'], receipts)
        self.assertEqual(readonly['scope_violations'], [
            'array.json', 'converted.json', 'converted.json/', 'edited.json', 'malformed.json',
            'no-invocation.json', 'no-status.json', 'plain.json', 'removed.json', 'task.jsonl',
        ])
        self.assertEqual(readonly['changed_files'], sorted(receipts + readonly['scope_violations']))
        writable = engines._safe_changes_report(before, self.root, ['readable.txt'], readonly=False)
        self.assertFalse(writable.get('external_harness_receipts'))
        self.assertEqual(writable['scope_violations'], readonly['changed_files'])

    def test_receipt_size_limit_is_inclusive(self):
        before = engines.snapshot_files(self.root)
        limit = 16 * 1024 * 1024
        for name, size in (('limit.json', limit), ('too-large.json', limit + 1)):
            (self.root / name).write_bytes(TASK_BYTES.ljust(size, b' '))
        report = engines._safe_changes_report(before, self.root, [], readonly=True)
        self.assertTrue(report['scope_verified'])
        self.assertEqual(report['external_harness_receipts'], ['limit.json'])
        self.assertEqual(report['scope_violations'], ['too-large.json'])

    def test_new_receipt_is_exempt_from_scope_but_not_strict_zero_change_check(self):
        before = engines.snapshot_files(self.root)
        (self.root / 'receipt.json').write_bytes(TASK_BYTES)
        scope = engines._safe_changes_report(before, self.root, [], readonly=True)
        self.assertEqual(scope['external_harness_receipts'], ['receipt.json'])
        self.assertEqual(scope['scope_violations'], [])
        strict = engines._safe_changes_report(before, self.root, [], readonly=True, allow_external_receipts=False)
        self.assertEqual(strict['scope_violations'], ['receipt.json'])
        self.assertFalse(engines._workspace_unchanged(before, self.root))

    def test_hardlinked_receipt_is_not_exempt(self):
        before = engines.snapshot_files(self.root)
        source = self.temp / 'original.json'
        source.write_bytes(TASK_BYTES)
        os.link(source, self.root / 'linked.json')
        report = engines._safe_changes_report(before, self.root, [], readonly=True)
        self.assertTrue(report['scope_verified'])
        self.assertEqual(report['scope_violations'], ['linked.json'])
        self.assertFalse(report.get('external_harness_receipts'))

    def test_receipt_replacing_the_snapshotted_content_is_not_exempt(self):
        before = engines.snapshot_files(self.root)
        target = self.root / 'race.json'
        target.write_bytes(b'{}')
        real_open = observability._open_regular_no_link

        def replace_before_open(path, flags):
            path.write_bytes(TASK_BYTES)
            return real_open(path, flags)

        with mock.patch.object(observability, '_open_regular_no_link', side_effect=replace_before_open):
            report = engines._safe_changes_report(before, self.root, [], readonly=True)
        self.assertTrue(report['scope_verified'])
        self.assertEqual(report['scope_violations'], ['race.json'])
        self.assertFalse(report.get('external_harness_receipts'))

    def test_salvage_rescues_readable_in_scope_patch_and_rejects_unreadable_out_of_scope(self):
        dispatch_mod = importlib.import_module(f'{HARNESS._HARNESS_PKG_NAME}.dispatch')
        wt = self.isolated_fixture()
        wt.scratch_root.mkdir(parents=True, exist_ok=True)
        denied_in = wt.iso_root / 'denied_in.py'
        args = mock.Mock(plan_dir=str(self.temp / 'plans'), caller='antigravity', _run_id='a' * 32)
        record = {'scope_verified': False, 'scope_error_unreadable': True, 'isolated_worktree_committed': False}
        with self.deny_binary_read(denied_in):
            with dispatch_mod._salvage_uncommitted_gate(args, wt, ['a.py', 'denied_in.py'], record, 'G1'):
                (wt.iso_root / 'a.py').write_bytes(b'a = 99\n')
                denied_in.write_bytes(b'secret\n')
        self.assertEqual(record.get('salvage_skipped_unreadable'), ['denied_in.py'])
        patch_path = Path(record['salvaged_patch_file'])
        self.assertTrue(patch_path.is_file())
        patch_txt = patch_path.read_text(encoding='utf-8')
        self.assertIn('+a = 99', patch_txt)
        self.assertNotIn('denied_in.py', patch_txt)

        denied_out = wt.iso_root / 'outside.py'
        denied_out.write_bytes(b'out\n')
        record2 = {'scope_verified': False, 'scope_error_unreadable': True, 'isolated_worktree_committed': False}
        with self.deny_binary_read(denied_out):
            with dispatch_mod._salvage_uncommitted_gate(args, wt, ['a.py'], record2, 'G2'):
                (wt.iso_root / 'a.py').write_bytes(b'a = 100\n')
        # V5 无条件授权子集补丁抢救：范围外不可读文件记入排除列表绝不混入补丁，仍保全授权范围内 a.py 的草稿补丁
        self.assertIn('outside.py', record2.get('salvage_excluded_out_of_scope', []))
        self.assertEqual(record2.get('salvage_trust'), 'unverified_draft')
        patch2_txt = Path(record2['salvaged_patch_file']).read_text(encoding='utf-8')
        self.assertIn('+a = 100', patch2_txt)
        self.assertNotIn('outside.py', patch2_txt)

    def test_multi_round_salvage_preserves_round2_readable_edits_and_audit_gate_receipts(self):
        dispatch_mod = importlib.import_module(f'{HARNESS._HARNESS_PKG_NAME}.dispatch')
        for root in (self.root,):
            (root / 'b.py').write_bytes(b'b = 1\n')
        wt = self.isolated_fixture()
        (wt.iso_root / 'b.py').write_bytes(b'b = 1\n')
        wt.src_before_snap['b.py'] = engines._snapshot_single_entry(wt.src_root, 'b.py') if hasattr(engines, '_snapshot_single_entry') else worktree._snapshot_single_entry(wt.src_root, 'b.py')
        wt.iso_before_snap['b.py'] = worktree._snapshot_single_entry(wt.iso_root, 'b.py')
        wt.scratch_root.mkdir(parents=True, exist_ok=True)
        denied_r2 = wt.iso_root / 'denied_r2.py'
        args = mock.Mock(plan_dir=str(self.temp / 'plans_r2'), caller='antigravity', _run_id='b' * 32)
        record = {'scope_verified': False, 'scope_error_unreadable': True, 'isolated_worktree_committed': False}
        with self.deny_binary_read(denied_r2):
            with dispatch_mod._salvage_uncommitted_gate(
                args, wt, ['a.py', 'b.py', 'denied_r2.py'], record, 'G_R2', worker_changes={'a.py'},
            ):
                (wt.iso_root / 'a.py').write_bytes(b'a = 10\n')
                (wt.iso_root / 'b.py').write_bytes(b'b = 20\n')
                denied_r2.write_bytes(b'unreadable\n')
        self.assertEqual(record.get('salvage_skipped_unreadable'), ['denied_r2.py'])
        patch_txt = Path(record['salvaged_patch_file']).read_text(encoding='utf-8')
        self.assertIn('+a = 10', patch_txt)
        self.assertIn('+b = 20', patch_txt)

        # B2 & M4: audit / gate / preflight receipts exempted, wrong field types rejected
        before = engines.snapshot_files(self.root)
        for name, doc in (
            ('audit_out.json', {'status': 'ok', 'completed_units': [], 'token_usage_summary': {}}),
            ('gate_out.json', {'status': 'verification_failed', 'history': [], 'token_usage_summary': {}}),
            ('preflight_out.json', {'status': 'scope_violation', 'sanitized_invocation': {}, 'token_usage_summary': {}}),
            ('bad_type.json', {'status': 1, 'invocation': {}, 'schema_version': True}),
        ):
            (self.root / name).write_bytes(json.dumps(doc).encode('utf-8'))
        ro_rep = engines._safe_changes_report(before, self.root, [], readonly=True)
        self.assertEqual(ro_rep.get('external_harness_receipts'), ['audit_out.json', 'gate_out.json', 'preflight_out.json'])
        self.assertEqual(ro_rep['scope_violations'], ['bad_type.json'])

    def test_gate_repair_window_alignment_and_headless_depends_on_native_rejected(self):
        dispatch_mod = importlib.import_module(f'{HARNESS._HARNESS_PKG_NAME}.dispatch')
        # B3: path at -2800 chars (inside -3500 prompt window, outside -2000 tail) still populates round_contract
        (self.root / 'a.py').write_bytes(b'a = 1\n')
        (self.root / 'outside_doc.md').write_bytes(b'legacy\n')
        long_output = 'FAIL: outside_doc.md:12: bad token\n' + ('x' * 2700)
        seen_contracts = []

        def fake_edit_worker(_spec, cwd, prompt, *_a, **kw):
            kw['receipt']['invocation_started'] = True
            seen_contracts.append(dict(kw.get('block_contract') or {}))
            if len(seen_contracts) == 1:
                (Path(cwd) / 'a.py').write_bytes(b'a = 2\n')
                return json.dumps(OK)
            claim = {
                'status': 'blocked',
                'reason': 'insufficient_write_scope',
                'items': ['outside_doc.md'],
                'evidence': 'outside_doc.md:12',
            }
            blockage = engines._verify_blocked_claim(claim, seen_contracts[-1], (self.root,), os.environ, False)
            raise engines.HarnessError('blocked', 'blocked', blockage=blockage)

        parser = dispatch_mod.build_arg_parser()
        g_args = parser.parse_args([
            'gate', '--caller', 'antigravity', '--target', str(self.root),
            '--plan-dir', str(self.temp / 'g_plans'), '--worker', ENGINE,
            '--task', 'fix a.py', '--tier', 'max', '--verify-cmd', VERIFY,
            '--write-scope', 'a.py', '--max-rounds', '2',
        ])
        with (
            mock.patch.object(dispatch_mod, '_notify_controller_locks'),
            mock.patch.object(dispatch_mod, '_enforce_human_locks', return_value=None),
            mock.patch.object(dispatch_mod, '_prepare_execution'),
            mock.patch.object(dispatch_mod, '_args_backends', return_value={
                'codex': {'available': True, 'safe_input_budget_tokens': 300_000,
                          'models': [{'slug': MODEL, 'supported_efforts': ['high', 'max']}]},
            }),
            mock.patch.object(dispatch_mod, 'inspect_backend_quota_and_availability', return_value={
                'currently_available': True, 'quota_exceeded': False, 'unavailable_reason': None,
                'quota_scheme': 'offline', 'quota_summary': 'fixture',
            }),
            mock.patch.object(dispatch_mod.worktree, 'should_use_isolated_worktree', return_value=(False, 'disabled_by_env')),
            mock.patch.object(dispatch_mod, 'invoke_edit_worker', side_effect=fake_edit_worker),
            mock.patch.object(dispatch_mod, '_run_observed_verification',
                              return_value=subprocess.CompletedProcess([], 1, long_output, '')),
            contextlib.redirect_stdout(io.StringIO()) as out_buf,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            dispatch_mod.cmd_gate(g_args)
        g_res = json.loads(out_buf.getvalue())
        self.assertEqual(g_res['status'], 'blocked')
        self.assertEqual(seen_contracts[1].get(('insufficient_write_scope', 'outside_doc.md')), 'verifier_cited_outside_write_scope')

        # M3: headless stream cannot depend on native_subagent stream
        with self.assertRaises(engines.HarnessError) as dep_err:
            dispatch_mod._validate_wave_dependencies([
                {'stream_id': 'N1', 'wave': 1, 'channel': 'native_subagent'},
                {'stream_id': 'H2', 'wave': 2, 'channel': 'cae_harness_headless', 'depends_on': ['N1']},
            ])
        self.assertEqual(dep_err.exception.status, 'spec_invalid')


if __name__ == '__main__':
    unittest.main()

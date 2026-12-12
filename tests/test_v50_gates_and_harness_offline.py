# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""V5.0.0 第一阶段离线回归：coverage_gate、release_gate、check-grounding paper 模式及 V19 门禁缺陷根治。"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'template' / 'user-guard' / 'skills' / 'cae-harness' / 'scripts'


def _load_script_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


COVERAGE_GATE = _load_script_module('coverage_gate_v50_test', SCRIPTS_DIR / 'coverage_gate.py')
RELEASE_GATE = _load_script_module('release_gate_v50_test', SCRIPTS_DIR / 'release_gate.py')
CAE_HARNESS = _load_script_module('cae_harness_v50_test', SCRIPTS_DIR / 'cae_harness.py')
try:
    from _harness import dispatch as DISPATCH  # noqa: E402
except ImportError:
    DISPATCH = None


def _make_png_bytes(width: int = 8, height: int = 8, *, blank: bool = False) -> bytes:
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack('>I4s', len(payload), ctype) + payload + struct.pack('>I', crc)

    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            if blank:
                row.extend((255, 255, 255))
            else:
                row.extend(((x * 31 + y * 17) % 251, (x * 13 + 7) % 251, (y * 29 + 3) % 251))
        rows.append(bytes(row))
    idat = zlib.compress(b''.join(rows))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', idat) + chunk(b'IEND', b'')


class CoverageGateOfflineTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='cov-v50-'))).resolve()

    def test_lineage_manifest_root_must_be_an_object(self):
        spec = {
            'active_batch_id': 'current',
            'cases': ['sod'], 'methods': ['dgsem'],
            'cell_artifacts': ['{case}_{method}.csv'],
        }
        (self.root / 'sod_dgsem.csv').write_text('x,rho\n0,1\n', encoding='utf-8')
        spec_file = self.root / 'spec.json'
        spec_file.write_text(json.dumps(spec), encoding='utf-8')
        for invalid_manifest in ([], None, 'current', 0, False):
            with self.subTest(invalid_manifest=invalid_manifest):
                (self.root / 'batch_lineage.json').write_text(json.dumps(invalid_manifest), encoding='utf-8')
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    rc = COVERAGE_GATE.main(['check', '--target', str(self.root), '--spec', str(spec_file)])
                self.assertEqual(rc, 1)
                report = json.loads(output.getvalue())
                self.assertFalse(report['ok'])
                self.assertIn('invalid_lineage_manifest', {v['category'] for v in report['violations']})

    def test_spec_lock_anti_blank_svg_png_nan_dedup_and_lineage(self):
        # 构造原始上游数据与 2x2 单元格产物 + 按算例聚合对比图
        raw_dir = self.root / 'data' / 'batch_v5'
        raw_dir.mkdir(parents=True)
        up_file = raw_dir / 'sod_raw.csv'
        up_file.write_text('x,rho\n0.1,1.0\n0.9,0.125\n', encoding='utf-8')
        up_sha = hashlib.sha256(up_file.read_bytes()).hexdigest()

        cases = ['sod', 'shu_osher']
        methods = ['dgsem', 'weno5']
        art_manifest = {}
        for idx_c, c in enumerate(cases):
            # 多方法同图对比（放在 case_artifacts，不应误报跨方法重复哈希）
            cmp_svg = self.root / 'figs' / f'{c}_compare.svg'
            cmp_svg.parent.mkdir(parents=True, exist_ok=True)
            cmp_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="200">'
                '<rect width="100%" height="100%" fill="white"/>'
                f'<polyline points="0,10 50,{20 + idx_c * 15} 100,40" stroke="black" fill="none"/>'
                '</svg>',
                encoding='utf-8',
            )
            rel_cmp = f'figs/{c}_compare.svg'
            art_manifest[rel_cmp] = {
                'batch_id': 'B2026_ACTIVE',
                'sha256': hashlib.sha256(cmp_svg.read_bytes()).hexdigest(),
                'upstream_inputs': [{'path': 'data/batch_v5/sod_raw.csv', 'sha256': up_sha}],
            }
            for idx_m, m in enumerate(methods):
                csv_p = self.root / 'tables' / f'{c}_{m}.csv'
                csv_p.parent.mkdir(parents=True, exist_ok=True)
                csv_p.write_text(f'dof,l2_err\n64,{1e-2 / (idx_c * 3 + idx_m + 1):.6e}\n', encoding='utf-8')
                rel_csv = f'tables/{c}_{m}.csv'
                art_manifest[rel_csv] = {
                    'batch_id': 'B2026_ACTIVE',
                    'sha256': hashlib.sha256(csv_p.read_bytes()).hexdigest(),
                    'upstream_inputs': [{'path': 'data/batch_v5/sod_raw.csv', 'sha256': up_sha}],
                }
                png_p = self.root / 'figs' / f'{c}_{m}.png'
                png_bytes = _make_png_bytes(8 + idx_c, 8 + idx_m, blank=False)
                png_p.write_bytes(png_bytes)
                rel_png = f'figs/{c}_{m}.png'
                art_manifest[rel_png] = {
                    'batch_id': 'B2026_ACTIVE',
                    'sha256': hashlib.sha256(png_bytes).hexdigest(),
                    'upstream_inputs': [{'path': 'data/batch_v5/sod_raw.csv', 'sha256': up_sha}],
                }

        (self.root / 'batch_lineage.json').write_text(
            json.dumps({'batch_id': 'B2026_ACTIVE', 'artifacts': art_manifest}, indent=2),
            encoding='utf-8',
        )
        spec_doc = {
            'schema_version': 1,
            'active_batch_id': 'B2026_ACTIVE',
            'cases': cases,
            'methods': methods,
            'cell_artifacts': ['tables/{case}_{method}.csv', 'figs/{case}_{method}.png'],
            'case_artifacts': ['figs/{case}_compare.svg'],
            'archived_path_globs': ['archive_v1/*'],
            'archived_blacklist_hashes': ['deadbeef' * 8],
        }
        spec_path = self.root / 'coverage_spec.json'
        spec_path.write_text(json.dumps(spec_doc), encoding='utf-8')
        lock_sha = COVERAGE_GATE.canonical_spec_sha256(spec_doc)

        rep_ok = COVERAGE_GATE.evaluate_coverage(
            self.root, spec_doc, expected_spec_sha256=lock_sha, require_lock=True,
        )
        self.assertTrue(rep_ok['ok'], rep_ok)
        self.assertTrue(rep_ok['spec_locked'])

        # 1) 私自删减 methods 分母触发 spec_denominator_tampered
        tampered_spec = {**spec_doc, 'methods': ['dgsem']}
        rep_tamper = COVERAGE_GATE.evaluate_coverage(
            self.root, tampered_spec, expected_spec_sha256=lock_sha, require_lock=True,
        )
        self.assertFalse(rep_tamper['ok'])
        self.assertIn('spec_denominator_tampered', {v['category'] for v in rep_tamper['violations']})

        # 2) 满画布背景 <rect width="100%" height="100%"/> 空 SVG、纯白单色 PNG 与 NaN CSV 均被精准拦截
        (self.root / 'figs' / 'sod_compare.svg').write_text(
            '<svg xmlns="http://www.w3.org/2000/svg"><rect width="100%" height="100%" fill="#fff"/></svg>',
            encoding='utf-8',
        )
        (self.root / 'figs' / 'sod_dgsem.png').write_bytes(_make_png_bytes(8, 8, blank=True))
        (self.root / 'tables' / 'sod_weno5.csv').write_text('dof,l2_err\n64,NaN\n', encoding='utf-8')
        # 3) 复制另一格文件充数触发 duplicate_artifact_hash
        dup_bytes = (self.root / 'tables' / 'shu_osher_dgsem.csv').read_bytes()
        (self.root / 'tables' / 'shu_osher_weno5.csv').write_bytes(dup_bytes)

        rep_bad = COVERAGE_GATE.evaluate_coverage(self.root, {**spec_doc, 'active_batch_id': '', 'require_upstream_lineage': False})
        self.assertFalse(rep_bad['ok'])
        cats = [v['category'] for v in rep_bad['violations']]
        self.assertEqual(cats.count('corrupt_or_empty_artifact'), 3, rep_bad['violations'])
        self.assertIn('duplicate_artifact_hash', cats)


class ScientificNumberConservationTests(unittest.TestCase):
    def test_physical_sizes_and_extended_precision_survive_normalization(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='paper-values-')))
        before = folder / 'before.tex'
        paper = folder / 'paper.tex'
        cases = [
            ('12 mm', '13 mm', False),
            ('12mm', '13mm', False),
            ('1.2 cm', '1.3 cm', False),
            ('12 mm', '12 cm', False),
            ('12 mm', '12', False),
            ('12mm', '1.2cm', True),
            ('12 mm', '0.012 m', True),
            ('12~mm', r'$1.2\,\mathrm{cm}$', True),
            ('$v=12$ mm', '$v=1.2$ cm', True),
            (r'\(v=12\) mm', r'\(v=1.2\) cm', True),
            (r'12~$\mathrm{mm}$', '1.2 cm', True),
            (r'$1.2\,\mathrm{cm}$', r'$1.2\,\mathrm{mm}$', False),
            ('12 mm/s', '12 cm/s', False),
            ('12 mm/s', '12 mm', False),
            (r'$12\,\mathrm{mm/s}$', r'$12\,\mathrm{cm/s}$', False),
            ('12 mm/s', r'$12\,\mathrm{mm}/\mathrm{s}$', True),
            ('12 mm²', '12 cm²', False),
            ('12 m s^{-1}', '12 cm s^{-1}', False),
            ('$12 m$', '$12 q$', True),
            ('12 $m$', '12 $q$', True),
            ('First 12 mm, second 2 cm.', 'First 12 cm, second 2 mm.', False),
            ('1 in.', '2.54 cm.', True),
            ('There were 12 in the sample.', 'The sample had 12.', True),
            ('0.00123456789012345678901234567890123 m', '1.23456789012345678901234567890123 mm', True),
            ('0.00123456789012345678901234567890123 m', '1.23456789012345678901234567890124 mm', False),
            ('1.23456789012345678901234567890123', '1.23456789012345678901234567890124', False),
            ('1.2345678901234567890123456789012300', '1.23456789012345678901234567890123', True),
            (r'\vspace{12mm} 2.5', r'\vspace{4mm} 2.50', True),
            (r'\vspace*{12mm} 2.5', r'\vspace*{4mm} 2.50', True),
            (r'\begin{tabular}{c} 2 \\[12mm] 3 \end{tabular}',
             r'\begin{tabular}{c} 2 \\[3mm] 3 \end{tabular}', True),
            (r'\begin{tabular}{p{2cm}c} 1 & 2 \\ \end{tabular}',
             r'\begin{tabular}{p{3cm}c} 1 & 2 \\ \end{tabular}', True),
            (r'\resizebox{2cm}{3cm}{width 10mm}', r'\resizebox{3cm}{4cm}{width 10mm}', True),
            (r'\resizebox{2cm}{3cm}{width 10mm}', r'\resizebox{2cm}{3cm}{width 11mm}', False),
            ('\\vspace\n{12mm} width 2', '\\vspace\n{14mm} width 2', True),
            ('\\resizebox% layout\n% comment\n{12cm}\n{4mm}{width 10mm}',
             '\\resizebox% layout\n% comment\n{14cm}\n{7mm}{width 10mm}', True),
            ('\\vspace\n\n{12mm}', '\\vspace\n\n{13mm}', False),
            ('\\vspace{2mm}\n{width 12mm}', '\\vspace{3mm}\n{width 13mm}', False),
        ]
        for old, new, conserved in cases:
            with self.subTest(old=old, new=new):
                before.write_text(old, encoding='utf-8')
                paper.write_text(new, encoding='utf-8')
                proc = subprocess.run(
                    [sys.executable, '-B', '-X', 'utf8', str(SCRIPTS_DIR / 'cae_harness.py'),
                     'check-grounding', '--target', str(paper), '--root', str(folder),
                     '--before', str(before), '--strict'], capture_output=True, text=True, encoding='utf-8',
                )
                report = json.loads(proc.stdout)
                self.assertEqual(report['conservation_diff'][0]['numbers_conserved'], conserved, report)
                self.assertEqual(proc.returncode, 0 if conserved else 2, report)


class ReleaseGateOfflineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='rel-v50-'))).resolve()
        self.remote = self.tmp / 'origin.git'
        self.repo = self.tmp / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '--bare', str(self.remote)], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.repo), 'init', '-b', 'main'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.repo), 'config', 'user.email', 'test@example.com'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.repo), 'config', 'user.name', 'Test'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.repo), 'remote', 'add', 'origin', str(self.remote)], check=True, capture_output=True)

        (self.repo / 'install.py').write_text('# upstream marker\n', encoding='utf-8')
        p_json = self.repo / 'template' / 'user-guard' / 'plugin.json'
        p_json.parent.mkdir(parents=True)
        p_json.write_text('{"name": "user-guard", "version": "5.0.0"}\n', encoding='utf-8')
        (self.repo / 'CHANGELOG.md').write_text('# Changelog\n\n## [5.0.0] - 2026-12-07\n- Init\n', encoding='utf-8')
        (self.repo / 'CITATION.cff').write_text('cff-version: 1.2.0\nversion: "5.0.0"\n', encoding='utf-8')
        r_sh = self.repo / 'template' / 'claude' / 'router' / 'update-cc-switch-wsl.sh'
        r_sh.parent.mkdir(parents=True)
        r_sh.write_text('#!/usr/bin/env bash\n# Router Sync V5.0.0\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(self.repo), 'add', '.'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-m', 'release 5.0.0'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.repo), 'push', '-u', 'origin', 'main'], check=True, capture_output=True)
        self.head_sha = subprocess.run(
            ['git', '-C', str(self.repo), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True,
        ).stdout.strip()

    def test_four_version_anchors_attempt_aggregation_tag_collision_and_fixture_lock(self):
        fixture = self.tmp / 'checks.json'
        runs = []
        # 模拟 attempt 1 失败、重跑 attempt 2 全绿
        for idx, job_name in enumerate(RELEASE_GATE.DEFAULT_REQUIRED_MATRIX_JOBS, 1):
            if idx == 1:
                runs.append({
                    'id': 100 + idx,
                    'name': job_name,
                    'head_sha': self.head_sha,
                    'status': 'completed',
                    'conclusion': 'failure',
                    'run_attempt': 1,
                    'started_at': '2026-12-07T01:00:00Z',
                })
            runs.append({
                'id': 200 + idx,
                'name': job_name,
                'head_sha': self.head_sha,
                'status': 'completed',
                'conclusion': 'success',
                'run_attempt': 2,
                'started_at': '2026-12-07T02:00:00Z',
            })
        fixture.write_text(json.dumps({'check_runs': runs}), encoding='utf-8')

        # 未设置 RELEASE_GATE_ALLOW_FIXTURE=1 时严禁离线夹具绕过
        with patch_environ({'RELEASE_GATE_ALLOW_FIXTURE': ''}):
            rep_denied = RELEASE_GATE.evaluate_release_gate(self.repo, tag='V5.0.0', api_json_file=str(fixture))
        self.assertFalse(rep_denied['ok'])
        self.assertIn('fixture_forbidden_in_production', {v['category'] for v in rep_denied['violations']})

        # 开启测试夹具环境变量后 6 格矩阵重跑全绿通过，且显式标记 production_release_ready=False
        with patch_environ({'RELEASE_GATE_ALLOW_FIXTURE': '1'}):
            rep_ok = RELEASE_GATE.evaluate_release_gate(self.repo, tag='V5.0.0', api_json_file=str(fixture))
        self.assertTrue(rep_ok['ok'], rep_ok)
        self.assertFalse(rep_ok['production_release_ready'])

        # 缺少任一跨平台矩阵作业（如缺少 windows Python 3.13）即 fail-closed
        fixture_missing = self.tmp / 'checks_missing.json'
        fixture_missing.write_text(json.dumps({'check_runs': runs[:-1]}), encoding='utf-8')
        with patch_environ({'RELEASE_GATE_ALLOW_FIXTURE': '1'}):
            rep_miss = RELEASE_GATE.evaluate_release_gate(self.repo, tag='V5.0.0', api_json_file=str(fixture_missing))
        self.assertFalse(rep_miss['ok'])
        self.assertIn('missing_required_ci_job', {v['category'] for v in rep_miss['violations']})

        # 远端已存在小写 v5.0.0 标签时，大小写不敏感拦截重打 V5.0.0
        subprocess.run(['git', '-C', str(self.repo), 'tag', 'v5.0.0'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.repo), 'push', 'origin', 'v5.0.0'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.repo), 'tag', '-d', 'v5.0.0'], check=True, capture_output=True)
        with patch_environ({'RELEASE_GATE_ALLOW_FIXTURE': '1'}):
            rep_dup = RELEASE_GATE.evaluate_release_gate(self.repo, tag='V5.0.0', api_json_file=str(fixture))
        self.assertFalse(rep_dup['ok'])
        self.assertIn('remote_tag_exists', {v['category'] for v in rep_dup['violations']})


class GroundingPaperAndHarnessV50Tests(unittest.TestCase):
    def setUp(self):
        if DISPATCH is None:
            self.skipTest("_harness.dispatch retired in V6.0.0")
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='v50-h-'))).resolve()
        self.proj = self.root / 'project'
        self.proj.mkdir()
        self.plan_dir = self.root / 'state' / 'dispatch_plans'
        self.enterContext(patch_environ({
            'CAE_HARNESS_DEPTH': '',
            'CAE_DISABLE_HEAVY_COMPLETIONS': '0',
            'CAE_DISABLE_OBSERVABILITY': '1',
            'USER_GUARD_STATE_DIR': str(self.root / 'state'),
            'LOCALAPPDATA': str(self.root / 'local-appdata'),
        }))
        self.enterContext(mock.patch.object(DISPATCH, '_enforce_human_locks', return_value=None))
        self.enterContext(mock.patch.object(DISPATCH, '_notify_controller_locks'))
        self.enterContext(mock.patch.object(DISPATCH, '_prepare_execution'))
        self.enterContext(mock.patch.object(
            DISPATCH.worktree, '_default_worktree_lock_dir', return_value=self.root / 'wt-locks',
        ))
        self.backends = {
            'codex': {
                'available': True,
                'safe_input_budget_tokens': 160000,
                'models': [{'slug': 'gpt-6.2-sol', 'supported_efforts': ['low', 'medium', 'high', 'max'],
                            'context_window': 400000, 'max_context_window': 400000}],
            },
            'agy': {
                'available': True,
                'safe_input_budget_tokens': 160000,
                'models': [{'slug': 'gemini-4-neon-xhigh', 'display_name': 'Gemini 4 Neon (xhigh)',
                            'supported_efforts': ['high', 'xhigh'], 'context_window': 500000}],
            },
        }
        self.enterContext(mock.patch.object(DISPATCH, '_args_backends', return_value=self.backends))
        self.enterContext(mock.patch.object(
            DISPATCH,
            'inspect_backend_quota_and_availability',
            return_value={'currently_available': True, 'quota_exceeded': False, 'unavailable_reason': None,
                          'quota_scheme': 'offline', 'quota_summary': 'ok'},
        ))

    def _init_git_project(self):
        subprocess.run(['git', '-C', str(self.proj), 'init', '-b', 'main'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.proj), 'config', 'user.email', 't@example.com'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.proj), 'config', 'user.name', 'T'], check=True, capture_output=True)
        (self.proj / 'solver.py').write_text('x = 1\n', encoding='utf-8')
        (self.proj / 'build').mkdir()
        (self.proj / 'build' / 'tracked.mk').write_text('CFLAGS = -O2\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(self.proj), 'add', '.'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.proj), 'commit', '-m', 'base'], check=True, capture_output=True)

    def _capture(self, fn, args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = fn(args)
        return rc, json.loads(buf.getvalue())

    def test_grounding_auto_per_file_paper_mode_binary_dat_and_svg_curve(self):
        # 二进制 .dat 网格文件在锚点扫描中安全跳过；CSV 数值纳入锚点；SVG 科学数据曲线不误报断连
        (self.proj / 'mesh.dat').write_bytes(b'\x00\xff\xfe\x80BINARY_MESH_PAYLOAD')
        (self.proj / 'results.csv').write_text('N,rate\n64,4.98\n', encoding='utf-8')
        figs = self.proj / 'figs'
        figs.mkdir()
        (figs / 'conv.svg').write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 120">'
            '<path d="M 10 100 L 80 55 L 180 12" stroke="#1f77b4" fill="none"/>'
            '<path d="M 10 110 L 80 70 L 180 30" stroke="#d62728" fill="none"/>'
            '</svg>',
            encoding='utf-8',
        )
        clean_tex = self.proj / 'paper.tex'
        clean_tex.write_text(
            '\\documentclass{article}\n'
            '\\graphicspath{{figs/}}\n'
            '\\begin{document}\n'
            '本文耦合 DGSEM、WENO、HLLC 与 GMRES 求解可压缩 Navier-Stokes PDE，CFL 取 0.45，收敛阶达 4.98%。\n'
            '兼顾守恒性、熵稳定性、激波捕捉精度与并行可扩展性。\n'
            '\\includegraphics{conv}\n'
            '\\begin{theorem}\\label{thm:entropy}\n'
            '半离散熵不等式在精确求积下严格成立。\n'
            '\\end{theorem}\n'
            '\\end{document}\n',
            encoding='utf-8',
        )
        rep_clean = CAE_HARNESS.audit_doc_grounding(self.proj, self.proj, doc_hygiene=True, mode='auto')
        self.assertTrue(rep_clean['ok'], rep_clean)

        # 单个空定理（仅含 \label）+ 脚手架状态泄漏 + 非 UTF-8 Markdown 文档均被检出
        bad_tex = self.proj / 'draft_bad.tex'
        bad_tex.write_text(
            '\\begin{theorem}\\label{thm:empty}\n'
            '% 仅注释与标签，无实质命题\n'
            '\\end{theorem}\n'
            '本轮回执 verify_exit_code = 0，详见 test_flux_cases.py、deadbeef1234_bill.md、Gate 2 与 VERIFIED_NO_T。\n',
            encoding='utf-8',
        )
        (self.proj / 'broken.md').write_bytes(b'# Title\n\xff\xfeinvalid utf8\n')
        rep_bad = CAE_HARNESS.audit_doc_grounding(self.proj, self.proj, doc_hygiene=True, mode='auto')
        self.assertFalse(rep_bad['ok'])
        bad_cats = {f['category'] for f in rep_bad['findings']}
        self.assertIn('empty_formal_environment', bad_cats)
        self.assertIn('paper_process_telemetry_leak', bad_cats)
        leaked_tokens = {f['token'] for f in rep_bad['findings'] if f['category'] == 'paper_process_telemetry_leak'}
        for expected_tok in ('verify_exit_code', 'test_flux_cases.py', 'deadbeef1234_bill.md', 'Gate 2', 'VERIFIED_NO_T'):
            self.assertIn(expected_tok, leaked_tokens)
        self.assertIn('invalid_doc_encoding', bad_cats)

    def test_gate2_cba_classification_round2_cleanup_dirty_block_and_unconditional_salvage(self):
        self._init_git_project()

        def _batch_spec(stream_dict):
            sp = self.root / f"spec_{stream_dict['stream_id']}.json"
            sp.write_text(json.dumps([stream_dict]), encoding='utf-8')
            return CAE_HARNESS.build_arg_parser().parse_args([
                'batch', '--caller', 'antigravity', '--plan-dir', str(self.plan_dir),
                '--session-id', 'sess_v50', '--spec-file', str(sp), '--max-rounds', '2',
            ])

        base_stream = {
            'stream_id': 'S1',
            'kind': 'gate',
            'engine': 'codex:gpt-6.2-sol',
            'tier': 'high',
            'target': str(self.proj),
            'write_scope': ['solver.py'],
            'verify_cmd': 'run-check',
            'timeout': 900,
            'max_rounds': 2,
            'subtask': 'update solver',
        }

        # Case 1 (V19 S2 根治): 第 1 轮 verify 失败且在子目录生成 proofs/.lake/build 缓存 (A) + 根部 Manifest.toml (B)；
        # B 类锁文件在进入第 2 轮前自动清理，第 2 轮修复通过后正常原子合入主仓！
        round_calls = {'n': 0}

        def worker_s2(spec, exec_root, *a, **kw):
            round_calls['n'] += 1
            (Path(exec_root) / 'solver.py').write_text(f'x = {10 + round_calls["n"]}\n', encoding='utf-8')
            return {'summary': 'updated', 'content': 'ok', 'evidence': [], 'unverified': []}

        def verify_s2(cmd, exec_root, *, timeout=None, **kw):
            # 确认默认 verify_timeout 被压到 min(300, 900) == 300s
            self.assertEqual(timeout, 300)
            lake_out = Path(exec_root) / 'proofs' / '.lake' / 'build' / 'ir'
            lake_out.mkdir(parents=True, exist_ok=True)
            (lake_out / 'Layer1.c').write_text('// generated\n', encoding='utf-8')
            if round_calls['n'] == 1:
                (Path(exec_root) / 'Manifest.toml').write_text('julia_version = "1.10"\n', encoding='utf-8')
                return subprocess.CompletedProcess(cmd, 1, '', 'UndefVarError: helper not defined')
            self.assertFalse((Path(exec_root) / 'Manifest.toml').exists(), 'Round 1 Tier B lockfile must be cleaned before Round 2')
            return subprocess.CompletedProcess(cmd, 0, 'ALL PASS', '')

        with mock.patch.object(DISPATCH, 'invoke_engine', side_effect=worker_s2), \
             mock.patch.object(DISPATCH, '_run_observed_verification', side_effect=verify_s2):
            rc1, rep1 = self._capture(DISPATCH.cmd_batch, _batch_spec(base_stream))
        self.assertEqual(rc1, 0, rep1)
        s1 = rep1['streams'][0]
        self.assertEqual(s1['status'], 'ok')
        self.assertEqual(s1['rounds_used'], 2)
        self.assertTrue(s1['isolated_worktree_committed'])
        self.assertEqual(s1['delivery_outcome'], 'committed')
        self.assertEqual((self.proj / 'solver.py').read_text(encoding='utf-8'), 'x = 12\n')
        self.assertFalse((self.proj / 'Manifest.toml').exists())
        self.assertTrue(Path(rep1['bill_file']).is_file())
        # 冻结 cae-axioms verify-replay 契约检查：干净对账表不含字面子串 scope_violation
        rec_text = Path(rep1['reconciliation']['report_file']).read_text(encoding='utf-8')
        self.assertNotIn('scope_violation', rec_text)

        # Case 2 (V19 S3 根治): verify_cmd 超时且生成 Manifest.toml 时，保留真实 timeout + verify_timed_out，且无条件抢救草稿补丁
        def worker_s3(spec, exec_root, *a, **kw):
            (Path(exec_root) / 'solver.py').write_text('x = 99\n', encoding='utf-8')
            return {'summary': 'draft', 'content': 'ok', 'evidence': [], 'unverified': []}

        def verify_s3_timeout(cmd, exec_root, **kw):
            (Path(exec_root) / 'Manifest.toml').write_text('julia_version = "1.10"\n', encoding='utf-8')
            raise CAE_HARNESS.HarnessError('verify timed out after 300s', 'timeout', process_started=True, timeout_sec=300)

        with mock.patch.object(DISPATCH, 'invoke_engine', side_effect=worker_s3), \
             mock.patch.object(DISPATCH, '_run_observed_verification', side_effect=verify_s3_timeout):
            _, rep2 = self._capture(DISPATCH.cmd_batch, _batch_spec({**base_stream, 'stream_id': 'S3'}))
        s3 = rep2['streams'][0]
        self.assertEqual(s3['status'], 'timeout')
        self.assertTrue(s3['verify_timed_out'])
        self.assertEqual(s3['verify_status'], 'timeout')
        self.assertEqual(s3['delivery_outcome'], 'salvaged_draft')
        self.assertEqual(s3['salvage_trust'], 'unverified_draft')
        self.assertTrue(Path(s3['salvaged_patch_file']).is_file())
        self.assertEqual((self.proj / 'solver.py').read_text(encoding='utf-8'), 'x = 12\n')

        # Case 3 (决策 1 方案 A): verify_cmd 退出码 0 但遗留未授权 Manifest.toml -> verify_dirty_worktree 阻断自动合并并保存补丁
        def verify_dirty_pass(cmd, exec_root, **kw):
            (Path(exec_root) / 'Manifest.toml').write_text('julia_version = "1.10"\n', encoding='utf-8')
            return subprocess.CompletedProcess(cmd, 0, 'PASS WITH DIRTY MANIFEST', '')

        with mock.patch.object(DISPATCH, 'invoke_engine', side_effect=worker_s3), \
             mock.patch.object(DISPATCH, '_run_observed_verification', side_effect=verify_dirty_pass):
            _, rep3 = self._capture(DISPATCH.cmd_batch, _batch_spec({**base_stream, 'stream_id': 'S_DIRTY'}))
        sd = rep3['streams'][0]
        self.assertEqual(sd['status'], 'verify_dirty_worktree')
        self.assertEqual(sd['verify_status'], 'passed')
        self.assertEqual(sd['scope_status'], 'dirty_lockfile')
        self.assertEqual(sd['delivery_outcome'], 'dirty_worktree_blocked')
        self.assertFalse(sd.get('isolated_worktree_committed'))
        self.assertTrue(Path(sd['salvaged_patch_file']).is_file())
        self.assertEqual((self.proj / 'solver.py').read_text(encoding='utf-8'), 'x = 12\n')
        dirty_rec_text = Path(rep3['reconciliation']['report_file']).read_text(encoding='utf-8')
        self.assertIn('失败流 1 路', dirty_rec_text)

        # Case 4 (B7 已跟踪构建脚本防篡改 + 越界时仍抢救白名单内草稿补丁):
        # verify_cmd 篡改已跟踪 build/tracked.mk -> C 类 scope_violation；同时白名单内 solver.py 改动仍被单独抢救且不含越界文件！
        def worker_with_leak(spec, exec_root, *a, **kw):
            (Path(exec_root) / 'solver.py').write_text('x = 777\n', encoding='utf-8')
            (Path(exec_root) / 'unapproved.py').write_text('bad = 1\n', encoding='utf-8')
            return {'summary': 'mixed', 'content': 'ok', 'evidence': [], 'unverified': []}

        with mock.patch.object(DISPATCH, 'invoke_engine', side_effect=worker_with_leak):
            _, rep4 = self._capture(DISPATCH.cmd_batch, _batch_spec({**base_stream, 'stream_id': 'S_LEAK'}))
        sl = rep4['streams'][0]
        self.assertEqual(sl['status'], 'scope_violation')
        self.assertEqual((self.proj / 'solver.py').read_text(encoding='utf-8'), 'x = 12\n')
        patch_txt = Path(sl['salvaged_patch_file']).read_text(encoding='utf-8')
        self.assertIn('x = 777', patch_txt)
        self.assertNotIn('unapproved.py', patch_txt)

        def verify_tamper_tracked_build(cmd, exec_root, **kw):
            (Path(exec_root) / 'build' / 'tracked.mk').write_text('CFLAGS = -O0\n', encoding='utf-8')
            return subprocess.CompletedProcess(cmd, 0, 'ok', '')

        with mock.patch.object(DISPATCH, 'invoke_engine', side_effect=worker_s3), \
             mock.patch.object(DISPATCH, '_run_observed_verification', side_effect=verify_tamper_tracked_build):
            _, rep5 = self._capture(DISPATCH.cmd_batch, _batch_spec({**base_stream, 'stream_id': 'S_TRACKED_BUILD'}))
        self.assertEqual(rep5['streams'][0]['status'], 'scope_violation')

        # Case 5: ack-bill 按前缀确定性核销
        run_prefix = rep1['run_id'][:10]
        ack_args = CAE_HARNESS.build_arg_parser().parse_args([
            'ack-bill', '--run-id', run_prefix, '--session-id', 'sess_v50', '--plan-dir', str(self.plan_dir),
        ])
        rc_ack, ack_out = self._capture(DISPATCH.cmd_ack_bill, ack_args)
        self.assertEqual(rc_ack, 0)
        self.assertIn(rep1['run_id'], ack_out['acked_run_ids'])

    def test_planner_counts_new_files_toolchains_pkg_test_and_agy_non_resumable_risk(self):
        (self.proj / 'existing.jl').write_text('f(x) = x\n', encoding='utf-8')
        spec_p = self.root / 'plan_v19_s4.json'
        spec_p.write_text(json.dumps([{
            'stream_id': 'S4',
            'kind': 'gate',
            'engine': 'agy:gemini-4-neon-xhigh',
            'target': str(self.proj),
            'write_scope': ['existing.jl', 'new_bench.jl', 'proofs/NewLayer.lean'],
            'verify_cmd': 'julia --project=. -e "using Pkg; Pkg.instantiate(); Pkg.test()"',
            'timeout': 1200,
            'subtask': '跨工具链新建基准与证明',
        }]), encoding='utf-8')
        plan_args = CAE_HARNESS.build_arg_parser().parse_args([
            'plan', '--caller', 'antigravity', '--plan-dir', str(self.plan_dir),
            '--spec-file', str(spec_p), '--full-json', '--allow-nested-headless-agy',
            '--workflow-bg', 'bg', '--workflow-goal', 'goal', '--workflow-impact', 'impact',
        ])
        rc, ticket = self._capture(DISPATCH.cmd_plan, plan_args)
        self.assertEqual(rc, 0)
        st = ticket['streams'][0]
        self.assertEqual(st['writable_existing_files'], 1)
        self.assertEqual(st['writable_new_files'], 2)
        self.assertTrue(st['writable_granularity_warning'])
        self.assertTrue(st['non_resumable_timeout_risk'])
        joined_warn = '\n'.join(st['capacity_warnings'])
        self.assertIn('待新建 2', joined_warn)
        self.assertIn('跨多个语言工具链', joined_warn)
        self.assertIn('Pkg.test()', joined_warn)
        self.assertIn('resumable: false', joined_warn)


class InstallerAndRulesV50Tests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='inst-v50-'))).resolve()
        self.installer = _load_script_module('install_v50_test', ROOT / 'install.py')

    def test_dual_mode_fenced_rules_merge_uninstall_bom_preamble_and_local_profile_preserve(self):
        tpl_path = ROOT / 'template' / 'user-guard' / 'rules' / 'AGENTS.md'
        raw_tpl = tpl_path.read_text(encoding='utf-8')
        for client in ('antigravity', 'codex', 'claude', 'dsh'):
            rendered = self.installer.render_rules_for_client(raw_tpl, client)
            size_b = len(rendered.encode('utf-8'))
            self.assertLess(size_b, 5600, f'{client} rendered rules too thick: {size_b} bytes')
            self.assertIn('<!-- user-guard:managed:start -->', rendered)
            self.assertIn('<!-- user-guard:managed:end -->', rendered)

        rendered_cx = self.installer.render_rules_for_client(raw_tpl, 'codex')
        # 1) 含 UTF-8 BOM + CRLF + 前置自定义区 + 代码块内假围栏标记 + 后置自定义区（含冲突 R10.）的合并与卸载
        fenced_file = self.root / 'AGENTS.md'
        preamble = '# 课题专属顶层声明\r\n\r\n```md\r\n<!-- user-guard:managed:start -->\r\n假标记不应被识别\r\n```\r\n'
        tail = '## 本机扩展\r\n- **R10. 自定义本地编译器**：使用预装工具链。\r\n'
        initial = (
            '\ufeff'
            + preamble
            + '\r\n<!-- user-guard:managed:start -->\r\n# 旧受管内容\r\n<!-- user-guard:managed:end -->\r\n\r\n'
            + tail
        )
        fenced_file.write_bytes(initial.encode('utf-8'))
        with contextlib.redirect_stdout(io.StringIO()):
            self.installer._sync_global_rules(tpl_path, fenced_file, 'Codex', dry_run=False, client='codex')
        synced_raw = fenced_file.read_bytes()
        self.assertTrue(synced_raw.startswith(b'\xef\xbb\xbf'))
        self.assertTrue(self.installer._rules_equal(synced_raw, tpl_path.read_bytes(), client='codex'))
        synced_txt = synced_raw.decode('utf-8-sig')
        self.assertIn('课题专属顶层声明', synced_txt)
        self.assertTrue(synced_raw.endswith(tail.encode("utf-8")))
        drifted = synced_raw.replace(b"**R0.", b"**Z0.", 1)
        self.assertNotEqual(drifted, synced_raw)
        self.assertFalse(self.installer._rules_equal(drifted, tpl_path.read_bytes(), client='codex'))

        # 半边损坏围栏在卸载时必须 fail-closed 抛错，绝不误删用户文字
        corrupt_file = self.root / 'CORRUPT_AGENTS.md'
        corrupt_file.write_text('# 用户前置内容\n<!-- user-guard:managed:start -->\n缺尾围栏\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.installer._uninstall_global_rules(corrupt_file, 'Codex', dry_run=False)

        # 正常成对围栏卸载后完整还原前置与后置自定义内容并保持 BOM
        with contextlib.redirect_stdout(io.StringIO()):
            removed = self.installer._uninstall_global_rules(fenced_file, 'Codex', dry_run=False)
        self.assertTrue(removed)
        restored_raw = fenced_file.read_bytes()
        self.assertTrue(restored_raw.startswith(b'\xef\xbb\xbf'))
        restored_txt = restored_raw.decode('utf-8-sig')
        self.assertIn('课题专属顶层声明', restored_txt)
        self.assertTrue(restored_raw.endswith(tail.encode("utf-8")))
        self.assertNotIn('<!-- user-guard:managed:end -->', restored_txt)

        # 2) --uninstall 对存在 fleet_profile.local.json 的目录保留私有文件，不存在时整目录删除
        cx_with_local = self.root / 'codex_with_local' / 'skills' / 'cae-harness'
        (cx_with_local / 'scripts').mkdir(parents=True)
        (cx_with_local / 'fleet_profile.json').write_text('{}\n', encoding='utf-8')
        (cx_with_local / 'fleet_profile.local.json').write_text('{"private": true}\n', encoding='utf-8')
        (cx_with_local / 'scripts' / 'cae_harness.py').write_text('# managed\n', encoding='utf-8')
        import hashlib
        files = {f.relative_to(cx_with_local).as_posix():hashlib.sha256(f.read_bytes()).hexdigest()
                 for f in cx_with_local.rglob("*") if f.is_file() and f.name != "fleet_profile.local.json"}
        (cx_with_local / ".user-guard-owned.json").write_text(
            json.dumps({"schema":1,"kind":"cae-harness","files":files}),encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.installer._remove_dir_preserving_local_profile(cx_with_local, 'Codex cae-harness', dry_run=False)
        self.assertTrue((cx_with_local / 'fleet_profile.local.json').is_file())
        self.assertFalse((cx_with_local / 'fleet_profile.json').exists())
        self.assertFalse((cx_with_local / 'scripts').exists())

        cx_no_local = self.root / 'codex_no_local' / 'skills' / 'cae-harness'
        cx_no_local.mkdir(parents=True)
        (cx_no_local / 'fleet_profile.json').write_text('{}\n', encoding='utf-8')
        import hashlib
        files = {f.relative_to(cx_no_local).as_posix():hashlib.sha256(f.read_bytes()).hexdigest()
                 for f in cx_no_local.rglob("*") if f.is_file() and f.name != "fleet_profile.local.json"}
        (cx_no_local / ".user-guard-owned.json").write_text(
            json.dumps({"schema":1,"kind":"cae-harness","files":files}),encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.installer._remove_dir_preserving_local_profile(cx_no_local, 'Codex cae-harness', dry_run=False)
        self.assertFalse(cx_no_local.exists())

        # 3) --export-cloud-skills (retired in V6.0.0)
        if hasattr(self.installer, 'export_cloud_skills'):
            cloud_out = self.root / 'cloud_export'
            rep_cloud = self.installer.export_cloud_skills(ROOT, cloud_out, dry_run=False)
            self.assertTrue(rep_cloud['ok'])
            self.assertTrue((cloud_out / 'cae-harness' / 'scripts' / 'coverage_gate.py').is_file())
            self.assertTrue((cloud_out / 'cae-harness' / 'scripts' / 'release_gate.py').is_file())


class HooksV50SlimmingTests(unittest.TestCase):
    """V5.0.0 第三阶段钩子瘦身专项回归：纯内存 UNC 闸门、读写分离禁区 fail-closed、AGY 原生多代理解绑与 R4 边界、ack-bill 防自签及课题三行锚点置顶注入。"""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='hooks-v50-'))).resolve()
        self.project = self.root / 'project'
        self.outside = self.root / 'outside_forbidden'
        self.state = self.root / 'state'
        self.logs = self.root / 'logs'
        for d in (self.project, self.outside, self.state, self.logs):
            d.mkdir(parents=True)
        (self.project / 'inside.py').write_text('x = 1\n', encoding='utf-8')
        (self.outside / 'secret.txt').write_text('no-touch\n', encoding='utf-8')
        self.hooks_dir = ROOT / 'template' / 'user-guard' / 'hooks'
        import sys as _sys
        if str(self.hooks_dir) not in _sys.path:
            _sys.path.insert(0, str(self.hooks_dir))
        import status_guard as _sg
        import session_context_loader as _scl
        import user_words as _uw
        self.status_guard = _sg
        self.loader = _scl
        self.user_words = _uw
        self.enterContext(patch_environ({
            'USER_GUARD_STATE_DIR': str(self.state),
            'USER_GUARD_LOGS_DIR': str(self.logs),
            'CAE_HARNESS_DEPTH': '0',
        }, clear=False))

    def _pre_agy(self, name: str, args: dict, sid: str = 'v50-agy-sid') -> dict:
        return self.status_guard.handle_pre_tool_use({
            'conversationId': sid,
            'cwd': str(self.project),
            'workspacePaths': [str(self.project)],
            'toolCall': {'name': name, 'args': args},
        })

    def test_pure_memory_unc_interception_and_local_wsl_exemptions(self):
        import time as _time
        # deny_read_paths 为空时，跨机 UNC 在读写与检索工具上仍必须由纯内存前置闸门拦截（零 Win32 SMB 阻塞，耗时 < 1.0s）
        t0 = _time.monotonic()
        for tool_name, args in (
            ('read_file', {'Path': r'\\198.51.100.20\share\data.csv'}),
            ('list_dir', {'DirectoryPath': '//peer-host/share/dir'}),
            ('run_command', {'CommandLine': r'Get-Content \\203.0.113.5\models\mesh.msh'}),
            ('read_file', {'Path': 'file://198.51.100.20/share/doc.md'}),
        ):
            res = self._pre_agy(tool_name, args)
            self.assertEqual(res['decision'], 'force_ask', (tool_name, args, res))
            self.assertIn('UNC', res.get('reason', ''))
        self.assertLess(_time.monotonic() - t0, 1.0, '跨机 UNC 拦截不得触发 Win32 SMB 网络探测阻塞')

        cx_unc = self.status_guard.handle_claude_pre_tool_use({
            '_client': 'codex',
            'session_id': 'v50-cx-unc',
            'cwd': str(self.project),
            'tool_name': 'exec_command',
            'tool_input': {'cmd': 'cat //198.51.100.20/share/a.txt'},
        }, self.state, self.logs)
        self.assertEqual(cx_unc.get('hookSpecificOutput', {}).get('permissionDecision'), 'deny')

        # 本机设备前缀与 localhost / wsl.localhost 不误判为跨机 UNC
        for local_ok in (
            r'\\?\C:\Temp\ok.txt',
            r'\\localhost\c$\Temp\ok.txt',
            r'\\wsl.localhost\Ubuntu-24.04\tmp\ok.txt',
            'https://example.com/api/v1',
        ):
            self.assertIsNone(self.status_guard._extract_remote_unc_from_str(local_ok), local_ok)

    def test_unc_regex_ignores_escaped_string_literals(self):
        # 转义字符串里的 \\r\\n / \\n 不是 UNC：真实共享名不得以路径分隔符开头
        for false_positive in (
            r"python -c \"print(b'\\r\\n')\"",
            r"...replace(b\'\\r\\n\',b\'\\n\')...",
        ):
            self.assertIsNone(self.status_guard._extract_remote_unc_from_str(false_positive), false_positive)
        for remote in (
            r'\\server01\share\file.txt',
            '//server01/share/file.txt',
            r'\\?\UNC\server01\share\x.txt',
            r'copy \\a\share\x C:\tmp',
        ):
            self.assertIsNotNone(self.status_guard._extract_remote_unc_from_str(remote), remote)

    def test_deny_read_and_write_paths_separation_ancestor_search_and_self_lock_guard(self):
        sid = 'v50-deny-zone'
        deny_cfg = self.state / f'{sid}_deny_paths.json'
        ro_ref = self.root / 'readonly_archive'
        ro_ref.mkdir()
        (ro_ref / 'ref.md').write_text('# Frozen Ref\n', encoding='utf-8')
        deny_cfg.write_text(json.dumps({
            'deny_read_paths': [str(self.outside)],
            'deny_write_paths': [str(ro_ref)],
        }), encoding='utf-8')

        # 1) deny_read_paths：连读带写与父目录递归检索一律硬 deny
        self.assertEqual(self._pre_agy('read_file', {'Path': str(self.outside / 'secret.txt')}, sid=sid)['decision'], 'deny')
        self.assertEqual(self._pre_agy('write_file', {'Path': str(self.outside / 'new.txt'), 'Content': 'x'}, sid=sid)['decision'], 'deny')
        self.assertEqual(self._pre_agy('grep_search', {'SearchPath': str(self.root), 'Query': 'x'}, sid=sid)['decision'], 'deny')

        # 2) deny_write_paths：允许只读查阅，硬阻断写删
        self.assertEqual(self._pre_agy('read_file', {'Path': str(ro_ref / 'ref.md')}, sid=sid)['decision'], 'allow')
        self.assertEqual(self._pre_agy('write_file', {'Path': str(ro_ref / 'ref.md'), 'Content': 'bad'}, sid=sid)['decision'], 'deny')

        # 3) 自锁防护与损坏配置 fail-closed：deny_read_paths 误覆盖当前工作区或状态目录，或 JSON 非法时硬 deny
        deny_cfg.write_text(json.dumps({'deny_read_paths': [str(self.project)]}), encoding='utf-8')
        self_lock_res = self._pre_agy('read_file', {'Path': str(self.project / 'inside.py')}, sid=sid)
        self.assertEqual(self_lock_res['decision'], 'deny')
        self.assertIn('自锁', self_lock_res.get('reason', ''))

        deny_cfg.write_text('{corrupt-json', encoding='utf-8')
        corrupt_res = self._pre_agy('read_file', {'Path': str(self.project / 'inside.py')}, sid=sid)
        self.assertEqual(corrupt_res['decision'], 'deny')

    def test_agy_native_multi_agent_unshackled_r4_preserved_and_ack_bill_blocked(self):
        # 1) AGY 工作区内原生子代理、swarm、run_workflow 免票直通
        self.assertEqual(self._pre_agy('invoke_subagent', {'TypeName': 'self', 'Role': 'Worker', 'Prompt': 'edit inside.py'})['decision'], 'allow')
        self.assertEqual(self._pre_agy('swarm', {'action': 'add', 'name': 'solver-1', 'brief': 'implement flux'})['decision'], 'allow')
        wf_script = self.project / 'wf_ok.py'
        wf_script.write_text('call_tool("write_file", Path="inside.py", Content="x = 2\\n", Overwrite=True)\n', encoding='utf-8')
        self.assertEqual(self._pre_agy('run_workflow', {'ScriptPath': str(wf_script)})['decision'], 'allow')

        # 2) 原生子代理显式越界 cwd 或 run_workflow 指向项目外写路径仍受 R4 守卫拦截
        self.assertEqual(
            self._pre_agy('invoke_subagent', {'TypeName': 'self', 'Role': 'Escaper', 'Prompt': 'x', 'cwd': str(self.outside)})['decision'],
            'force_ask',
        )
        wf_bad = self.project / 'wf_bad.py'
        wf_bad.write_text(f'call_tool("write_file", Path={str(self.outside / "pwn.txt")!r}, Content="x", Overwrite=True)\n', encoding='utf-8')
        self.assertEqual(self._pre_agy('run_workflow', {'ScriptPath': str(wf_bad)})['decision'], 'force_ask')

        # 3) 带钩子会话硬拦截模型自调 cae_harness.py ack-bill，且 git push / git tag 触发确认
        ack_res = self._pre_agy('run_command', {'CommandLine': 'python cae_harness.py ack-bill --run-id deadbeef --session-id s1'})
        self.assertEqual(ack_res['decision'], 'deny')
        self.assertIn('ack-bill', ack_res.get('reason', ''))
        for git_rel_cmd in ('git push origin main', 'git tag V5.0.0', 'gh release create V5.0.0'):
            self.assertEqual(self._pre_agy('run_command', {'CommandLine': git_rel_cmd})['decision'], 'force_ask', git_rel_cmd)

    def test_project_three_line_anchors_top_injection_and_symlink_cap_guards(self):
        cae_dir = self.project / '.cae'
        cae_dir.mkdir()
        anchor_fp = cae_dir / 'project_anchors.md'
        anchor_text = (
            '- 核心数学总纲：一维可压缩欧拉守恒型 DGSEM 半离散熵稳定格式\n'
            '- 已否决路线：放弃人工黏性局部特征修补与混合阶回退拼凑\n'
            '- 现役数据批次：batch_20261207_clean_v1\n'
        )
        anchor_fp.write_text(anchor_text, encoding='utf-8')

        # 1) 正常 <= 2 KB 非链接锚点文件加载成功并置顶进入三端压缩恢复消息首段
        loaded = self.user_words.load_project_anchors_block([str(self.project)], self.state, 'anchor-sid')
        self.assertIn('batch_20261207_clean_v1', loaded)
        msg = self.loader.build_compaction_system_message(
            [{'turn': 1, 'step_index': 0, 'timestamp': '2026-12-07T00:00:00Z', 'content': '继续推进论文改稿'}],
            self.state / 'anchor-sid_user_words.md',
            'CHECKPOINT #10',
            client='antigravity',
            project_anchors_block=loaded,
        )
        self.assertLess(msg.index('【课题顶层三行锚点'), msg.index('【第 1 轮指令】'))

        # 2) 超过 2048 B UTF-8 上限时按合法字符边界截断并提示；非法 UTF-8 字节拒绝注入
        anchor_fp.write_text('超限内容\n' * 400, encoding='utf-8')
        oversized = self.user_words.load_project_anchors_block([str(self.project)], self.state, 'anchor-oversize')
        self.assertIn('超出 2048 UTF-8 字节上限', oversized)
        anchor_fp.write_bytes(b'\xff\xfe\xfd')
        bad_utf8 = self.user_words.load_project_anchors_block([str(self.project)], self.state, 'anchor-badutf8')
        self.assertIn('非合法 UTF-8 编码，已拒绝注入', bad_utf8)


if __name__ == '__main__':
    unittest.main()

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / 'template/user-guard/skills/cae-harness/scripts'
sys.path.insert(0, str(SCRIPTS))
from _harness import grounding


class PaperQuantities(unittest.TestCase):
    def compare(self, before, after):
        return grounding._compare_tex_conservation('paper.tex', before, after)

    def test_quantities_and_unit_macros(self):
        for old, new, ok in (
            (r'\qty{12}{\milli\metre}', r'\SI{1.2}{\centi\meter}', True),
            (r'\qty{12}{\milli\metre}', r'\qty{12}{\centi\metre}', False),
            (r'\num{12}\,\unit{\milli\metre}', '1.2 cm', True),
            (r'\SI{12}{\metre\per\second}', r'\SI{12}{\metre}', False),
            (r'\qty{1}{\metre\metre}', r'\qty{1}{\milli\metre}', False),
            (r'\qty{1}{\metre\per\second\squared}', r'\qty{1}{m/s^2}', True),
            (r'\qty{12}{\customLength}', r'\qty{12}{\customLength}', False),
        ):
            with self.subTest(old=old, new=new):
                diff, findings = self.compare(old, new)
                self.assertEqual(not findings, ok)
                self.assertEqual(diff['numbers_conserved'], ok)

    def test_named_prose_labels_and_table_columns(self):
        for old, new in (
            ('The inlet diameter is 12 mm. The outlet diameter is 18 mm.',
             'The inlet diameter is 18 mm. The outlet diameter is 12 mm.'),
            (r'$d_i=12\,\mathrm{mm}$, $d_o=18\,\mathrm{mm}$',
             r'$d_i=18\,\mathrm{mm}$, $d_o=12\,\mathrm{mm}$'),
            (r'$d_{\mathrm{in}}=12\,\mathrm{mm}$, $d_{\mathrm{out}}=18\,\mathrm{mm}$',
             r'$d_{\mathrm{in}}=18\,\mathrm{mm}$, $d_{\mathrm{out}}=12\,\mathrm{mm}$'),
            ('\\label{obs:in} 12 mm\n\n\\label{obs:out} 18 mm',
             '\\label{obs:in} 18 mm\n\n\\label{obs:out} 12 mm'),
            (r'\begin{tabular}{cc}Inlet & Outlet \\ 12 mm & 18 mm \\ \end{tabular}',
             r'\begin{tabular}{cc}Inlet & Outlet \\ 18 mm & 12 mm \\ \end{tabular}'),
        ):
            with self.subTest(old=old):
                report, findings = self.compare(old, new)
                self.assertFalse(report['numbers_conserved'])
                self.assertTrue(findings)
        self.assertFalse(self.compare('The inlet diameter is 12 mm. The outlet diameter is 18 mm.',
                                      'The outlet diameter is 18 mm. The inlet diameter is 1.2 cm.')[1])
        self.assertFalse(self.compare(r'$d_i=12\,\mathrm{mm}$', r'$d_{i}=1.2\,\mathrm{cm}$')[1])
        report, findings = self.compare('Measurements: 12 mm and 18 mm.', 'Measurements: 18 mm and 12 mm.')
        self.assertFalse(findings)
        self.assertIn('multiset', report['quantity_binding_scope'])

    def test_directory_add_delete_rename_and_missing_blob(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, new = root / 'appendix.tex', root / 'appendix-new.tex'
            old.write_text('The diameter is 12 mm.', encoding='utf-8')
            (root / 'main.tex').write_text('Main text.', encoding='utf-8')
            def git(*args):
                subprocess.run(['git', '-C', str(root), '-c', 'user.name=Test', '-c',
                                'user.email=test@example.invalid', '-c', 'commit.gpgsign=false',
                                *args], check=True, capture_output=True)
            git('init', '-q')
            git('add', '.')
            git('commit', '-qm', 'baseline')
            def check():
                return grounding.audit_doc_grounding(root, root, diff_ref='HEAD')
            old.rename(new)
            self.assertTrue(check()['ok'])
            new.write_text('The diameter is 13 mm.', encoding='utf-8')
            self.assertFalse(check()['ok'])
            new.unlink()
            result = check()
            self.assertFalse(result['ok'])
            self.assertIn('appendix.tex', [row['file'] for row in result['conservation_diff']])
            real_run = subprocess.run
            def fail_read(args, **kwargs):
                if 'cat-file' in args or 'show' in args:
                    return subprocess.CompletedProcess(args, 1, b'', b'fixture: missing blob')
                return real_run(args, **kwargs)
            with mock.patch.object(grounding.subprocess, 'run', side_effect=fail_read):
                with self.assertRaisesRegex(grounding.HarnessError, '基准'):
                    check()

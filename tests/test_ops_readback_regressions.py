# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import test_claude_and_router_offline as fixtures


class OperationsReadbackTests(unittest.TestCase):
    def test_prepare_cards_uses_installed_endpoint_and_explicit_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'router').mkdir()
            (root / 'router/router.json').write_text('{"listen":"::1","port":8421}', encoding='utf-8')
            args = ['prepare-cards', '--settings', str(root / 'settings.json'), '--dry-run']
            with mock.patch.object(fixtures.admin, 'prepare_cards', return_value={}) as prepare, \
                    contextlib.redirect_stdout(io.StringIO()):
                fixtures.admin.main(args)
                self.assertEqual((prepare.call_args.kwargs['router_host'], prepare.call_args.kwargs['port']),
                                 ('::1', 8421))
                fixtures.admin.main([*args, '--port', '8440', '--router-host', 'localhost'])
                self.assertEqual((prepare.call_args.kwargs['router_host'], prepare.call_args.kwargs['port']),
                                 ('localhost', 8440))
                with mock.patch.object(fixtures.admin.os, 'environ',
                                       {**fixtures.admin.os.environ, 'CLAUDE_CONFIG_DIR': str(root)}):
                    fixtures.admin.main(['prepare-cards', '--dry-run'])
                self.assertEqual((prepare.call_args.kwargs['router_host'], prepare.call_args.kwargs['port']),
                                 ('::1', 8421))

    def test_verified_readback_requires_both_axiom_assets(self):
        fixture = fixtures.TestFleetStateWP3A()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        with mock.patch.object(fixtures.fleet_state, '_run_repo_grounding_gate', return_value={'ok': True}):
            code, result = fixture.run_state('clear', '--verified', '--readback-done')
        self.assertEqual(code, 2)
        self.assertFalse(result['readback_verified'])
        self.assertEqual(result['reason'], 'axioms_static_check_failed')

    def test_empty_success_output_is_missing_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / 'template/user-guard/skills/cae-axioms/scripts'
            folder.mkdir(parents=True)
            for name in ('axiom_kernel.py', 'axiom_gate.py'):
                (folder / name).write_text('pass\n', encoding='utf-8')
            result = fixtures.fleet_state._run_repo_axioms_static_gate(root)
            self.assertFalse(result['ok'])

    def test_grounding_without_hygiene_receipt_is_not_full_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / 'template/user-guard/skills/cae-harness/scripts/cae_harness.py'
            script.parent.mkdir(parents=True)
            script.write_text("def audit_doc_grounding(*args): return {'ok': True}\n", encoding='utf-8')
            self.assertFalse(fixtures.fleet_state._run_repo_grounding_gate(root)['ok'])

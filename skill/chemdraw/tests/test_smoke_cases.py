from __future__ import annotations

import re
from pathlib import Path
import unittest

import smoke_all_tools

SIGNATURES = Path(__file__).resolve().parents[1] / 'references' / 'mcp-signatures.md'


class SmokeCaseTests(unittest.TestCase):
    def test_every_documented_tool_has_a_smoke_case(self):
        documented = set(re.findall(r'^### `(\w+)\(', SIGNATURES.read_text(encoding='utf-8'), re.M))
        covered = {case['tool'] for case in smoke_all_tools.CASES}
        self.assertEqual(sorted(documented - covered), [], 'tools without a smoke case')
        self.assertEqual(sorted(covered - documented), [], 'smoke cases for tools that are not documented')

    def test_needs_are_ones_the_context_understands(self):
        known = {'chemdraw', 'chemscript', 'office', 'network', 'lcms', 'lcms2', 'ocsr'}
        for case in smoke_all_tools.CASES:
            for need in case.get('needs', []):
                self.assertTrue(need in known or need.startswith('engine:'), (case['tool'], need))

    def test_a_missing_need_skips_the_case_with_its_reason(self):
        ctx = smoke_all_tools.Context(Path('.'), False, [], {'chemdraw': False}, {})
        rows = smoke_all_tools.run(ctx, [{'tool': 'render_to_png', 'needs': ['chemdraw'], 'args': {}}])
        self.assertEqual(rows, [{'case': 1, 'tool': 'render_to_png', 'status': 'skipped', 'reason': 'needs chemdraw'}])

    def test_office_cases_need_office_as_well_as_chemdraw(self):
        # a Mac whose Word cannot export (no licence) hung for minutes on these with only ChemDraw checked
        office = [case for case in smoke_all_tools.CASES if 'office' in case['tool']]
        self.assertTrue(office)
        for case in office:
            self.assertIn('office', case.get('needs', []), case['tool'])

    def test_without_turns_a_machine_need_off(self):
        from unittest import mock
        import tempfile
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(smoke_all_tools, 'machine', return_value={'chemdraw': True, 'chemscript': True,
                                                                          'office': True}), \
                mock.patch.object(smoke_all_tools, 'run', return_value=[]) as run:
            smoke_all_tools.main(['--output-dir', str(Path(folder) / 'out'), '--without', 'office,chemdraw'])
        self.assertEqual(run.call_args.args[0].machine, {'chemdraw': False, 'chemscript': True, 'office': False})
        with self.assertRaises(SystemExit):
            smoke_all_tools.main(['--output-dir', 'unused', '--without', 'gpu'])

    def test_image_tools_run_on_the_assisted_route(self):
        # On the native route (the default) every image tool refuses before its own checks run.
        from unittest import mock
        import os
        import tempfile
        seen = {}

        def run(*_args):
            seen['vision'] = os.environ.get('CHEMDRAW_VISION')
            return []

        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ), \
                mock.patch.object(smoke_all_tools, 'machine', return_value={}), \
                mock.patch.object(smoke_all_tools, 'run', side_effect=run):
            os.environ.pop('CHEMDRAW_VISION', None)
            smoke_all_tools.main(['--output-dir', str(Path(folder) / 'out')])
        self.assertEqual(seen['vision'], 'assisted')

    def test_the_upload_preflight_refuses_with_the_expected_message(self):
        # The full smoke run is only part of merges and releases; this case also runs for pull requests.
        from unittest import mock
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ), \
                mock.patch.object(smoke_all_tools, 'machine', return_value={}):
            os.environ.pop('CHEMDRAW_VISION', None)
            self.assertEqual(smoke_all_tools.main(['--output-dir', str(Path(folder) / 'out'), '--only',
                                                   'extract_structures_via_decimer_api']), 0)


if __name__ == '__main__':
    unittest.main()

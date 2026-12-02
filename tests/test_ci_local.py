"""The local CI script: which commands each stage runs, and how a failure is reported."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location('ci_local', ROOT / 'scripts' / 'ci_local.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CiLocalTests(unittest.TestCase):
    def test_every_command_names_a_file_that_exists(self):
        module = load()
        for stage in module.STAGES:
            for command, folder in module.checks(stage, 'HOST', 'RUNTIME', Path('scratch')) + module.setup(stage, 'HOST'):
                self.assertTrue((ROOT / folder).is_dir(), folder)
                for word in command:
                    if word.endswith(('.py', '.ps1', '.json')) or word.startswith(('skill/', 'tests/')):
                        self.assertTrue((ROOT / folder / word).exists(), f'{stage}: {word}')

    def test_the_toolkit_runs_in_the_runtime_and_the_scripts_on_the_host(self):
        module = load()
        skill = module.checks('skill', 'HOST', 'RUNTIME', Path('scratch'))
        self.assertEqual([command[0] for command, _ in skill if 'pytest' in command], ['RUNTIME', 'RUNTIME'])
        self.assertEqual({command[0] for command, _ in skill if module.CDX in command}, {'HOST'})
        self.assertEqual({folder for _, folder in module.checks('toolkit', 'HOST', 'RUNTIME', Path('scratch'))},
                         {'toolkit'})

    def test_the_portable_stage_needs_no_runtime(self):
        module = load()
        with patch.object(module, 'selected_runtime', return_value=None), patch.object(module, 'run', return_value=True):
            self.assertEqual(module.main(['portable']), 0)

    def test_a_missing_runtime_stops_before_any_check(self):
        module = load()
        with patch.object(module, 'selected_runtime', return_value=None), patch.object(module, 'run') as run:
            self.assertEqual(module.main(['skill']), 1)
        run.assert_not_called()

    def test_setup_installs_into_this_interpreter_and_points_cdx_at_it(self):
        module = load()
        seen = []
        with patch.object(module, 'run', side_effect=lambda command, folder, env: seen.append((command, env)) or True):
            self.assertEqual(module.main(['toolkit', '--setup']), 0)
        self.assertEqual(seen[0][0][:4], [sys.executable, '-m', 'pip', 'install'])
        self.assertTrue(all(env['CHEMDRAW_MCP_PYTHON'] == sys.executable for _, env in seen))

    def test_a_failed_check_fails_the_run_after_the_other_checks(self):
        module = load()
        calls = []

        def fake(command, folder, env):
            calls.append(command)
            return 'validate_distribution.py' not in command[-1]

        with patch.object(module, 'selected_runtime', return_value=None), patch.object(module, 'run', side_effect=fake):
            self.assertEqual(module.main(['portable']), 1)
        self.assertGreater(len(calls), 1)


if __name__ == '__main__':
    unittest.main()

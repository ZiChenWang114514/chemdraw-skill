"""The local CI script: which commands each stage runs, and how a failure is reported."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name='ci_local'):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {name: module}):  # dataclasses look their module up there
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

    def test_every_unit_names_a_file_that_exists_and_every_test_file_has_a_unit(self):
        module = load()
        commands = []
        for stage in module.STAGES:
            for unit in module.units(stage, 'HOST', 'RUNTIME'):
                self.assertTrue((ROOT / unit.cwd).is_dir(), unit.cwd)
                commands.append([str(Path(unit.cwd) / word) for word in unit.command])
                for word in unit.command:
                    if word.endswith(('.py', '.ps1')) or word.startswith(('skill/', 'tests/')):
                        self.assertTrue((ROOT / unit.cwd / word).exists(), f'{unit.name}: {word}')
        named = {Path(word).as_posix() for command in commands for word in command}
        for folder in ('tests', 'skill/chemdraw/tests', 'toolkit/tests'):
            for path in (ROOT / folder).rglob('test_*.py'):
                rel = path.relative_to(ROOT).as_posix()
                self.assertIn(rel, named, 'a test file that no check runs')

    def test_without_a_runtime_the_portable_tests_run_as_github_runs_them(self):
        module = load()
        tests = [u.command for u in module.units('portable', 'HOST', None) if u.name.startswith('portable: tests/')]
        self.assertTrue(tests)
        self.assertTrue(all(command[:3] == ['HOST', '-m', 'unittest'] for command in tests))

    def test_the_portable_stage_needs_no_runtime(self):
        module = load()
        with patch.object(module, 'selected_runtime', return_value=None), \
                patch.object(module.ci_cache, 'run', return_value=[]) as run:
            self.assertEqual(module.main(['portable']), 0)
        self.assertTrue(run.call_args.args[0])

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

        with patch.object(module, 'run', side_effect=fake):
            self.assertEqual(module.main(['portable', '--setup']), 1)
        self.assertGreater(len(calls), 1)


@unittest.skipIf(sys.version_info < (3, 12), 'tracing needs sys.monitoring')
class CiCacheTests(unittest.TestCase):
    """A check is skipped while the files it ran or read, in any of its processes, are unchanged."""

    def setUp(self):
        self.cache = load('ci_cache')
        self.repo = Path(tempfile.mkdtemp(prefix='ci-cache-test-')).resolve()  # the temp folder of macOS is a link
        self.addCleanup(lambda: __import__('shutil').rmtree(self.repo, ignore_errors=True))
        (self.repo / 'data.txt').write_text('one', encoding='utf-8')
        (self.repo / 'child.txt').write_text('one', encoding='utf-8')
        (self.repo / 'unrelated.txt').write_text('one', encoding='utf-8')
        (self.repo / 'check.py').write_text(
            "import subprocess, sys\n"
            "open('data.txt').read()\n"
            "subprocess.run([sys.executable, '-c', \"open('child.txt').read()\"], check=True)\n",
            encoding='utf-8')
        for name, value in (('ROOT', self.repo), ('ROOT_NORM', self.cache._norm(self.repo)),
                            ('STATE', self.repo / '.local' / 'state.json'), ('IMPORT_ROOTS', [self.repo])):
            patcher = patch.object(self.cache, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.unit = self.cache.Unit('stage: check', [sys.executable, 'check.py'])

    def ran(self) -> bool:
        env = {k: v for k, v in os.environ.items() if k != 'CI_TRACE_DIR'}
        [outcome] = self.cache.run([self.unit], env, [sys.executable], report=lambda line: None)
        self.assertTrue(outcome.ok, outcome.output)
        return not outcome.skipped

    def touch(self, name):
        time.sleep(0.01)
        with open(self.repo / name, 'a', encoding='utf-8') as handle:
            handle.write('\n# changed\n')

    def test_a_check_reruns_only_when_something_it_used_changed(self):
        self.assertTrue(self.ran())
        self.assertFalse(self.ran())
        self.touch('unrelated.txt')
        self.assertFalse(self.ran())
        for name in ('data.txt', 'child.txt', 'check.py'):  # read, read by a child process, run
            self.touch(name)
            self.assertTrue(self.ran(), name)
            self.assertFalse(self.ran(), name)

    @unittest.skipUnless(importlib.util.find_spec('pytest'), 'needs pytest')
    def test_test_files_that_share_a_process_keep_their_own_inputs(self):
        (self.repo / 'table.txt').write_text('one', encoding='utf-8')
        helper = self.repo / 'helper.py'
        helper.write_text(
            "import functools\n\n\n@functools.lru_cache\ndef table():\n    return open('table.txt').read()\n\n\n"
            "def unused():\n    return 1\n", encoding='utf-8')
        units = []
        for name in ('a', 'b'):
            (self.repo / f'{name}.txt').write_text('one', encoding='utf-8')
            (self.repo / f'test_{name}.py').write_text(
                f"import helper\n\n\ndef test_{name}():\n    open('{name}.txt').read()\n    assert helper.table()\n",
                encoding='utf-8')
            batch = [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider']
            units.append(self.cache.Unit(f'stage: test_{name}.py', [*batch, f'test_{name}.py'],
                                         batch=batch, target=f'test_{name}.py'))
        env = {k: v for k, v in os.environ.items() if k != 'CI_TRACE_DIR'}

        def ran():
            outcomes = self.cache.run(units, env, [sys.executable], jobs=1, report=lambda line: None)
            self.assertTrue(all(o.ok for o in outcomes), outcomes[0].output)
            return {o.unit.name[len('stage: test_'):-3] for o in outcomes if not o.skipped}

        self.assertEqual(ran(), {'a', 'b'})
        self.assertEqual(ran(), set())
        self.touch('test_b.py')
        self.assertEqual(ran(), {'b'})
        self.touch('b.txt')
        self.assertIn('b', ran())
        # Only one of the files reads the table; the other gets it from the cache. Both depend on it.
        self.touch('table.txt')
        self.assertEqual(ran(), {'a', 'b'})
        time.sleep(0.01)
        helper.write_text(helper.read_text(encoding='utf-8').replace("read()", "read().strip()"), encoding='utf-8')
        self.assertEqual(ran(), {'a', 'b'})
        # A comment, or a function no test ran, changes no result.
        self.touch('helper.py')
        self.assertEqual(ran(), set())
        time.sleep(0.01)
        helper.write_text(helper.read_text(encoding='utf-8').replace("return 1", "return 2"), encoding='utf-8')
        self.assertEqual(ran(), set())
        self.touch('unrelated.txt')
        self.assertEqual(ran(), set())

    def test_a_file_keeps_its_parts_while_its_length_stays_near(self):
        unit = self.cache.Unit('stage: t.py', ['py', 't.py'], batch=['py'], target='t.py')
        split = self.cache.SPLIT

        def parts(seconds, before=0):
            return len(self.cache.split(unit, seconds, 4, before))

        self.assertEqual([parts(0), parts(split * 0.9), parts(split * 2.2)], [1, 1, 3])
        self.assertEqual([parts(split * 2.2, 2), parts(split * 0.6, 2)], [2, 2])
        self.assertEqual([parts(split * 5, 2), parts(split * 0.3, 2)], [4, 1])

    @unittest.skipUnless(importlib.util.find_spec('pytest'), 'needs pytest')
    def test_a_long_test_file_runs_in_parts_that_hold_every_test_once(self):
        log = Path(tempfile.mkdtemp(prefix='ci-cache-log-'))  # outside the repository: not an input
        self.addCleanup(lambda: __import__('shutil').rmtree(log, ignore_errors=True))
        # Each test creates its own file; mode 'x' fails a test that runs twice.
        tests = ''.join(f"\n\ndef test_{i}():\n    open({str(log / str(i))!r}, 'x').close()\n" for i in range(5))
        (self.repo / 'test_long.py').write_text(tests, encoding='utf-8')
        batch = [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider']
        unit = self.cache.Unit('stage: test_long.py', [*batch, 'test_long.py'], batch=batch, target='test_long.py')
        env = {k: v for k, v in os.environ.items() if k != 'CI_TRACE_DIR'}

        def ran(everything=False):
            for old in log.iterdir():
                old.unlink()
            outcomes = self.cache.run([unit], env, [sys.executable], everything=everything, jobs=2,
                                      report=lambda line: None)
            self.assertTrue(all(o.ok for o in outcomes), outcomes[0].output)
            done = [path.name for path in log.iterdir()]
            return sorted(o.unit.name for o in outcomes if not o.skipped), sorted(done)

        self.assertEqual(ran(), (['stage: test_long.py'], list('01234')))
        state = json.loads(self.cache.STATE.read_text(encoding='utf-8'))
        state['seconds']['stage: test_long.py'] = 2 * self.cache.SPLIT  # as if it were long
        self.cache.STATE.write_text(json.dumps(state), encoding='utf-8')
        self.assertEqual(ran(everything=True),
                         (['stage: test_long.py [1/2]', 'stage: test_long.py [2/2]'], list('01234')))
        self.assertEqual(ran(), ([], []))


if __name__ == '__main__':
    unittest.main()

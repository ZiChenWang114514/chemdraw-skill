import importlib.util
import json
from pathlib import Path
import re
import subprocess
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skill/chemdraw/scripts/install_runtime.py'
TOOLKIT = ROOT / 'toolkit'


class RuntimeBaselineTests(unittest.TestCase):
    def installer(self):
        spec = importlib.util.spec_from_file_location('install_runtime', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def baseline(self):
        return json.loads((SCRIPT.parents[1] / 'runtime.json').read_text(encoding='utf-8'))

    def test_toolkit_source_is_part_of_this_repository(self):
        self.assertTrue((TOOLKIT / 'pyproject.toml').is_file())
        self.assertTrue((TOOLKIT / 'cdxml_toolkit' / 'mcp_runtime').is_dir())
        self.assertTrue((TOOLKIT / 'LICENSE').is_file(), 'the original MIT notice must stay with the code')

    def test_runtime_json_points_at_this_repository_and_matches_the_toolkit_version(self):
        baseline = self.baseline()
        self.assertEqual(baseline['repository'], 'https://github.com/ZiChenWang114514/chemdraw-skill.git')
        self.assertEqual(baseline['subdirectory'], 'toolkit')
        self.assertRegex(baseline['commit'], r'^[0-9a-f]{40}$')
        pyproject = (TOOLKIT / 'pyproject.toml').read_text(encoding='utf-8')
        version = re.search(r'^version = "([^"]+)"', pyproject, re.M).group(1)
        self.assertEqual(baseline['toolkit_version'], version)
        init = (TOOLKIT / 'cdxml_toolkit' / '__init__.py').read_text(encoding='utf-8')
        self.assertIn(f'"{version}"', init)

    def test_runtime_json_records_the_bundled_toolkit_fingerprint(self):
        # The version string does not change with every toolkit commit; the fingerprint does,
        # so `cdx.py doctor` can tell a runtime built from another revision.
        spec = importlib.util.spec_from_file_location('check_installation', SCRIPT.parent / 'check_installation.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(self.baseline()['toolkit_fingerprint'],
                         module.toolkit_fingerprint(TOOLKIT / 'cdxml_toolkit'),
                         'update toolkit_fingerprint in runtime.json (see toolkit/docs/maintenance.md)')

    def test_pinned_commit_holds_the_bundled_toolkit(self):
        # An installed copy outside a checkout builds from this commit: it must contain the
        # toolkit the Skill documents, not an older one with the same version string.
        commit = self.baseline()['commit']
        try:
            known = subprocess.run(['git', 'cat-file', '-e', f'{commit}^{{commit}}'], cwd=ROOT,
                                   capture_output=True, timeout=60).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            known = False
        if not known:
            self.skipTest('pinned commit not available in this clone (shallow or no git)')
        diff = subprocess.run(['git', 'diff', '--stat', commit, '--', 'toolkit/cdxml_toolkit',
                               'toolkit/pyproject.toml'], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(diff.stdout.strip(), '',
                         f'runtime.json pins {commit[:7]}, whose toolkit differs from toolkit/; '
                         'commit the toolkit change, then pin that commit (toolkit/docs/maintenance.md)')

    def test_a_checkout_installs_its_own_toolkit_folder(self):
        module = self.installer()
        requirement = module.requirement(['office', 'publication'])
        self.assertEqual(requirement, str(TOOLKIT.resolve()) + '[office,publication]')
        with patch.object(module.subprocess, 'run') as run, patch.object(module, 'drop_stale_build') as drop:
            run.return_value.returncode = 0
            module.installed_fingerprint = lambda: module.expected_fingerprint(TOOLKIT)
            self.assertEqual(module.main(['--extras', 'office', 'publication']), 0)
        self.assertEqual(run.call_args.args[0][-1], requirement)
        drop.assert_called_once_with(TOOLKIT.resolve())

    def test_a_local_install_drops_the_stale_setuptools_build_folder_first(self):
        # pip builds a local folder in place and setuptools reuses build/lib, so a module deleted
        # from the source would otherwise come back into the runtime from that cache.
        import tempfile
        module = self.installer()
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)
            (source / 'pyproject.toml').write_text('[project]\nname = "x"\n', encoding='utf-8')
            (source / 'cdxml_toolkit').mkdir()
            stale = source / 'build' / 'lib' / 'cdxml_toolkit'
            stale.mkdir(parents=True)
            (stale / 'removed.py').write_text('', encoding='utf-8')
            with patch.object(module.subprocess, 'run') as run:
                run.return_value.returncode = 0
                self.assertEqual(module.main(['--toolkit-path', str(source)]), 0)
            self.assertFalse((source / 'build').exists())
            self.assertTrue((source / 'cdxml_toolkit').is_dir())

    def test_an_installed_copy_uses_the_pinned_repository_subdirectory(self):
        module = self.installer()
        baseline = self.baseline()
        with patch.object(module, 'local_toolkit', return_value=None):
            requirement = module.requirement(['office'])
        self.assertEqual(requirement, 'cdxml-toolkit-community[office] @ git+' + baseline['repository'] + '@'
                         + baseline['commit'] + '#subdirectory=toolkit')

    def test_explicit_toolkit_path_wins(self):
        module = self.installer()
        self.assertEqual(module.requirement([], str(TOOLKIT)), str(TOOLKIT.resolve()))

    def run_pinned(self, found, codes=(0, 0)):
        """Exit code and pip commands of an install outside a checkout; `found` = fingerprints seen after each run."""
        module = self.installer()
        with patch.object(module, 'local_toolkit', return_value=None), \
                patch.object(module, 'installed_fingerprint', side_effect=list(found)), \
                patch.object(module.subprocess, 'run') as run:
            run.side_effect = [subprocess.CompletedProcess([], code) for code in codes]
            code = module.main([])
        return code, [call.args[0][4:-1] for call in run.call_args_list]

    def test_a_runtime_of_another_commit_with_the_same_version_is_replaced(self):
        # pip leaves an installed package alone when the pinned commit has the same version number.
        wanted = self.baseline()['toolkit_fingerprint']
        self.assertEqual(self.run_pinned([wanted]), (0, [[]]))
        self.assertEqual(self.run_pinned(['0' * 64, wanted]), (0, [[], ['--force-reinstall', '--no-deps']]))
        self.assertEqual(self.run_pinned(['0' * 64, '0' * 64])[0], 1)
        self.assertEqual(self.run_pinned([], codes=(3,)), (3, [[]]))

    def test_a_path_outside_the_output_encoding_is_printed(self):
        import os
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / '\uae40\ucca0' / 'toolkit'
            (source / 'cdxml_toolkit').mkdir(parents=True)
            (source / 'pyproject.toml').write_text('', encoding='utf-8')
            env = {**os.environ, 'PYTHONIOENCODING': 'cp1252', 'PYTHONUTF8': '0'}
            done = subprocess.run([sys.executable, str(SCRIPT), '--print-requirement', '--toolkit-path', str(source)],
                                  capture_output=True, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(b'\\uae40', done.stdout)

    def test_docs_and_ci_use_the_same_install_entrypoint(self):
        for name in ['docs/guide.md', 'docs/guide.zh-cn.md', 'scripts/ci_local.py']:
            text = (ROOT / name).read_text(encoding='utf-8')
            self.assertIn('skill/chemdraw/scripts/install_runtime.py', text, name)
            self.assertNotRegex(text, r'\.git@[a-f0-9]{40}', name)

    def test_nothing_points_at_the_retired_toolkit_repository(self):
        retired = 'cdxml-toolkit-community.git'
        for name in ['README.md', 'README.zh-cn.md', 'docs/guide.md', 'docs/guide.zh-cn.md',
                     'skill/chemdraw/runtime.json', '.github/workflows/validate.yml']:
            self.assertNotIn(retired, (ROOT / name).read_text(encoding='utf-8'), name)
        for name in ['README.md', 'README.zh-cn.md']:
            self.assertNotIn('ZiChenWang114514/cdxml-toolkit-community/', (ROOT / name).read_text(encoding='utf-8'), name)

    def test_printing_requirement_does_not_install(self):
        module = self.installer()
        with patch.object(module.subprocess, 'run') as run:
            self.assertEqual(module.main(['--print-requirement']), 0)
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()

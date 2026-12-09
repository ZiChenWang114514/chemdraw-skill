"""What cdx.py tells a first-time user: help text, wrong command lines and missing runtimes."""
import subprocess
import sys
from unittest import mock

import pytest

import cdx
from test_cdx import _isolated_copy, _message


def _help(capsys, *argv):
    with pytest.raises(SystemExit) as helped:
        cdx.main([*argv, '--help'])
    assert helped.value.code == 0
    return ' '.join(capsys.readouterr().out.split())


def test_top_level_help_names_a_starting_point(capsys):
    text = _help(capsys)
    assert 'cdx.py doctor --text' in text and 'cdx.py draw --name aspirin' in text


def test_draw_refuses_comma_separated_smiles_before_drawing(tmp_path, capsys):
    with mock.patch.object(cdx, '_worker') as worker:
        message = _message(capsys, 'draw', '--smiles', 'c1ccccc1,CC(=O)O', str(tmp_path / 'o.cdxml'))
    assert '--smiles' in message and 'repeat' in message and not worker.called


def test_draw_names_an_unexpected_argument_instead_of_a_brief_file(tmp_path, capsys):
    out = str(tmp_path / 'o.cdxml')
    with mock.patch.object(cdx, '_worker') as worker:
        message = _message(capsys, 'draw', '--smiles', 'CCO', '--properties', 'mw,formula', out)
    assert 'unexpected argument' in message and 'mw,formula' in message and 'brief' not in message
    assert not worker.called


@pytest.mark.parametrize('flag, keyword', [('--full', 'full'), ('--summary', 'summary_only')])
@pytest.mark.parametrize('argv', [['ocsr', 'x.png'], ['decimer', 'x.png'], ['predict', 'nmr', 'CCO']])
def test_recognition_and_prediction_take_the_output_mode_flags(tmp_path, argv, flag, keyword):
    with mock.patch.object(cdx, '_worker', return_value={'ok': True}), \
            mock.patch.object(cdx, '_emit', return_value=0) as emit:
        assert cdx.main([*argv, flag]) == 0
    assert emit.call_args.kwargs[keyword] is True


def test_help_names_the_real_flags_and_the_timeout_defaults(capsys):
    assert '--evidence NEW.json' in _help(capsys, 'predict') and '--out FILE' not in _help(capsys, 'predict')
    assert 'goes to --evidence' in _help(capsys, 'report')
    assert '(default 120)' in _help(capsys, 'decimer')
    assert '(default 600)' in _help(capsys, 'ocsr')


def test_help_strings_avoid_internal_names(capsys):
    assert 'isolated worker' not in _help(capsys)
    assert 'diagnose_runtime' not in _help(capsys, 'doctor')


def test_scientific_without_its_files_shows_a_whole_command(capsys):
    message = _message(capsys, 'scientific', 'nmr')
    assert 'cdx.py scientific nmr' in message


def test_without_runtime_the_message_states_the_python_rule(tmp_path):
    script, env = _isolated_copy(tmp_path)
    proc = subprocess.run([sys.executable, '-I', '-S', str(script), 'tools'],
                          capture_output=True, text=True, env=env)
    assert proc.returncode == cdx.EXIT_NO_RUNTIME
    assert '3.10 to 3.13' in proc.stderr and sys.version.split()[0] in proc.stderr


def test_py_help_describes_the_command_without_a_runtime(tmp_path):
    script, env = _isolated_copy(tmp_path)
    proc = subprocess.run([sys.executable, '-I', '-S', str(script), 'py', '--help'],
                          capture_output=True, text=True, env=env)
    assert proc.returncode == 0 and 'cdx.py py' in proc.stdout


def test_doctor_text_lists_only_what_is_not_available():
    report = {'capabilities': {'chemdraw': 'available', 'opsin': 'available',
                               'chemscript': 'unverified', 'office': 'unverified'},
              'installation': 'ok'}
    text = cdx._format_doctor_text(report, True)
    line = next(l for l in text.splitlines() if l.startswith('Capabilities'))
    assert '2 available' in line and 'chemscript=unverified' in line and 'office=unverified' in line
    assert 'chemdraw=available' not in line
    assert 'cdx.py doctor --chemscript' in line and '--office' in line
    assert "installation='ok'" not in text and 'installation=ok' in text

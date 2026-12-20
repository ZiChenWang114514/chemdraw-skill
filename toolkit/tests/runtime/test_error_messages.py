"""Rejections tell the caller what would have been accepted."""
import pytest

from cdxml_toolkit import chemistry_semantics
from cdxml_toolkit.option_errors import unknown_keys_error
from cdxml_toolkit.mcp_runtime import tool_worker


def test_unknown_keys_lists_the_accepted_ones():
    assert str(unknown_keys_error({'b', 'x'}, {'a', 'b'})) == "Unknown options: ['x']; accepted: ['a', 'b']"
    assert str(unknown_keys_error({'x'}, (), 'fields')) == "Unknown fields: ['x']; accepted: none"


def test_unreadable_fragment_says_what_to_fix(monkeypatch):
    monkeypatch.setattr(chemistry_semantics, 'read_fragment_element', lambda fragment: [])
    with pytest.raises(ValueError, match="fragment id 7 has no atoms .* outside <fragment>"):
        chemistry_semantics.read_molecules('<CDXML><page><fragment id="7"/></page></CDXML>')


def test_unexpected_failure_names_the_exception_and_its_log(tmp_path, monkeypatch):
    monkeypatch.setattr(tool_worker, 'worker_log_dir', lambda: tmp_path)
    payload, code = tool_worker._error_envelope(KeyError('x'))
    message = payload['error']['message']
    assert code == 1 and payload['error']['code'] == 'tool_execution_failed'
    assert 'KeyError' in message and str(tmp_path / f"worker-{payload['error']['id']}.log") in message

from __future__ import annotations

import json
import shutil

import pytest

from cdxml_toolkit.markush import text_defs, workflow

from .markush_synthetic import benzene_with_groups

CLAIMS = """1. A compound of formula (I), wherein
Ring A is phenyl or pyridyl;
R is methyl or ethyl;
each X is independently fluoro or chloro; n is 0, 1 or 2.
"""


def _fake_renderer(source, png):
    """Stands in for native ChemDraw: copies the source figure as the 'rendering'."""
    shutil.copyfile(_fake_renderer.image, png)
    return True


@pytest.fixture
def run(tmp_path):
    image = tmp_path / 'figure.png'
    benzene_with_groups(image)
    claims = tmp_path / 'claims.txt'
    claims.write_text(CLAIMS, encoding='utf-8')
    _fake_renderer.image = image
    work = tmp_path / 'work'
    workflow.init(work, image, text=claims)
    return work


def _texts(work):
    graph = json.loads((work / 'graph.json').read_text(encoding='utf-8'))
    out = {}
    for lab in graph['labels']:
        wide = lab['box'][2] - lab['box'][0] > 2 * graph['char_px']
        out[lab['id']] = 'A' if lab['in_circle'] is not None else ('(X)_{n}' if wide else 'R')
    return out


def test_full_run_with_scripted_answers(run):
    answers = {'labels': _texts(run), 'labels_check': {'wrong': {}, 'unboxed': []},
               'review:1': {'missing_bonds': [], 'extra_bonds': [], 'bond_orders': [], 'text': {}},
               'definitions:A': {'text': 'phenyl or pyridyl', 'values': ['[*:1]c1ccccc1']},
               'definitions:R': {'text': 'methyl or ethyl', 'values': ['[*:1]C', '[*:1]CC']},
               'definitions:X': {'text': 'F or Cl', 'values': ['[*:1]F', '[*:1]Cl'], 'count_range': [0, 2]}}
    seen = []
    for _ in range(20):
        task = workflow.next_task(run, renderer=_fake_renderer)
        if task['task'] is None:
            break
        seen.append(task['task'])
        assert task['question'] and 'answer_shape' in task
        assert workflow.submit(run, task['task'], answers[task['task']])['accepted']
    assert seen == list(answers)
    final = run / 'final'
    for name in ('markush.json', 'markush.cxsmiles', 'markush.mol', 'markush.cdxml', 'report.json'):
        assert (final / name).is_file()
    report = json.loads((final / 'report.json').read_text(encoding='utf-8'))
    assert report['needs_review'] == [] and report['undefined'] == []
    assert report['fidelity']['match'] > 0.5


def test_invalid_answers_explain_and_then_go_to_review(run):
    task = workflow.next_task(run)
    assert task['task'] == 'labels'
    first = workflow.submit(run, 'labels', {'T1': 'R'})
    assert not first['accepted'] and any('missing' in e for e in first['errors'])
    again = workflow.next_task(run)
    assert again['attempt'] == 2 and again['fix_these']
    workflow.submit(run, 'labels', {'T1': 'R'})
    workflow.submit(run, 'labels', {'T1': 'R'})
    assert workflow.status(run)['needs_review'] == ['labels']


def test_review_edits_must_use_marks(run):
    workflow.next_task(run)
    workflow.submit(run, 'labels', _texts(run))
    workflow.next_task(run)
    workflow.submit(run, 'labels_check', {'wrong': {}, 'unboxed': []})
    task = workflow.next_task(run, renderer=_fake_renderer)
    assert task['task'] == 'review:1'
    bad = workflow.submit(run, 'review:1', {'missing_bonds': [['T1', 'Q7']]})
    assert not bad['accepted'] and 'Q7 is not a mark' in bad['errors'][0]
    ok = workflow.submit(run, 'review:1', {'missing_bonds': [['T1', 'T3']]})
    assert ok['accepted']
    assert workflow.next_task(run, renderer=_fake_renderer)['task'] == 'review:2'


def test_definition_values_need_the_right_attachment_points(run):
    for answer in (_texts(run), {'wrong': {}, 'unboxed': []}, {}):
        task = workflow.next_task(run, renderer=_fake_renderer)['task']
        workflow.submit(run, task, answer)
    task = workflow.next_task(run, renderer=_fake_renderer)
    assert task['task'] == 'definitions:A' and 'phenyl' in task['text']
    bad = workflow.submit(run, 'definitions:A', {'text': 'phenyl', 'values': ['c1ccccc1']})
    assert not bad['accepted'] and '[*:1]' in bad['errors'][0]
    # an empty count_range means "no repeat count", not an error
    assert workflow.submit(run, 'definitions:A', {'text': 'phenyl', 'values': [], 'count_range': []})['accepted']


def test_answers_are_reused_when_the_input_is_unchanged(run, tmp_path):
    workflow.next_task(run)
    workflow.submit(run, 'labels', _texts(run))
    second = tmp_path / 'again'
    workflow.init(second, _fake_renderer.image, reuse=run)
    assert workflow.next_task(second)['task'] == 'labels_check'


def test_parse_answer_accepts_fenced_json():
    assert workflow.parse_answer('Here:\n```json\n{"T1": "R"}\n```') == {'T1': 'R'}
    assert workflow.parse_answer('answer {"a": [1]} done') == {'a': [1]}


def test_locate_definition_clauses():
    found = text_defs.locate(CLAIMS, ['A', 'R', 'X'], counts={'X': 'n'}, rings={'A'})
    assert found['A'].startswith('Ring A is phenyl')
    assert 'fluoro' in found['X'] and 'n is 0, 1 or 2' in found['X']
    assert found['R'] == 'R is methyl or ethyl;'


def test_markush_failed_init_leaves_no_half_made_workspace(tmp_path):
    bad = tmp_path / "figure.png"
    bad.write_text("not an image", encoding="utf-8")
    work = tmp_path / "work"
    out = workflow.init(work, bad)
    assert out["ok"] is False and out["error"]["code"] and out["error"]["hint"]
    assert not work.exists() or not any(work.iterdir())


def test_markush_failed_draft_can_be_retried(tmp_path, monkeypatch):
    image = tmp_path / "figure.png"
    benzene_with_groups(image)
    work = tmp_path / "work"
    assert workflow.init(work, image)["ok"] is True
    graph = json.loads((work / "graph.json").read_text(encoding="utf-8"))
    texts = {lab["id"]: "A" if lab["in_circle"] is not None else
             ("(X)_{n}" if lab["box"][2] - lab["box"][0] > 2 * graph["char_px"] else "R") for lab in graph["labels"]}
    workflow.next_task(work)
    workflow.submit(work, "labels", texts)
    workflow.next_task(work)
    workflow.submit(work, "labels_check", {"wrong": {}, "unboxed": []})

    def broken(*_a, **_k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(workflow, "write_cdxml", broken)
    failed = workflow.next_task(work)
    assert failed["ok"] is False and "disk full" in failed["error"]["message"]
    monkeypatch.undo()
    retried = workflow.next_task(work)
    assert retried.get("ok", True) is not False
    assert workflow.status(work)["round"] == 1


@pytest.mark.parametrize('answer,field', [
    ({'values': 'CC'}, 'values'), ({'values': ['C']}, '[*:1]'),
    ({'values': ['[*:1]']}, '[*:1]'), ({'count_range': [True, 2]}, 'count_range'),
    ({'value': ['[*:1]F']}, 'values'), ({}, 'text'),
])
def test_answer_contract_matches_attachment_contract(answer, field):
    state = {'attachments': {'L1': 2}, 'definitions': {}}
    errors = workflow._apply_definition(state, 'L1', answer)
    assert errors and field in ' '.join(errors)
    assert not state['definitions']


def test_bad_json_and_malformed_checklists_are_repairable(run):
    workflow.next_task(run)
    rejected = workflow.submit(run, 'labels', '{oops}')
    assert rejected['fix_these'] and 'JSON' in rejected['fix_these'][0]
    assert workflow.submit(run, 'labels', _texts(run))['accepted']
    workflow.next_task(run)
    for bad in [{'unboxed': 'missed label'}, {'wrong': {}, 'unboxd': []}]:
        assert not workflow.submit(run, 'labels_check', bad)['accepted']
    assert workflow.submit(run, 'labels_check', {'wrong': {}, 'unboxed': []})['accepted']
    task = workflow.next_task(run, renderer=_fake_renderer)['task']
    for bad in [{'text': ['R']}, {'missing_bonds': [['T1', 'T1']]}]:
        result = workflow.submit(run, task, bad)
        assert not result['accepted'] and result['fix_these']


def test_bad_cached_answer_is_only_tried_once(run, tmp_path):
    workflow.next_task(run)
    workflow.submit(run, 'labels', _texts(run))
    answer = run / 'answers' / 'labels.json'
    saved = json.loads(answer.read_text())
    saved['answer'] = {}
    answer.write_text(json.dumps(saved))
    second = tmp_path / 'again'
    workflow.init(second, _fake_renderer.image, reuse=run)
    packet = workflow.next_task(second)
    assert packet['task'] == 'labels' and packet['fix_these']
    assert workflow.next_task(second)['attempt'] == packet['attempt']


def test_review_and_definition_reuse_depend_on_the_drawing_and_attachment_count(run, tmp_path):
    workflow.next_task(run)
    workflow.submit(run, 'labels', _texts(run))
    workflow.next_task(run)
    workflow.submit(run, 'labels_check', {'wrong': {}, 'unboxed': []})
    task = workflow.next_task(run, renderer=_fake_renderer)['task']
    workflow.submit(run, task, {})
    state = json.loads((run / 'state.json').read_text())
    state['definition_chunks'] = {'A': 'Ring A is phenyl.'}
    before = workflow._task_input(state, run, 'definitions:A')
    state['attachments']['A'] += 1
    assert before != workflow._task_input(state, run, 'definitions:A')
    second = tmp_path / 'again'
    workflow.init(second, _fake_renderer.image, reuse=run)
    (run / 'answers' / 'labels_check.json').unlink()
    assert workflow.next_task(second)['task'] == 'labels_check'
    tid = next(t for t, text in _texts(run).items() if text == 'R')
    workflow.submit(second, 'labels_check', {'wrong': {tid: 'Z'}, 'unboxed': []})
    assert workflow.next_task(second, renderer=_fake_renderer)['task'] == 'review:1'


def test_final_review_changes_reach_all_files_and_replay(run, tmp_path):
    tid = next(t for t, text in _texts(run).items() if text == 'R')
    answers = [_texts(run), {'wrong': {}, 'unboxed': []}] + [{'text': {tid: x}} for x in 'ZYR']
    answers += [{'text': 'Ring A', 'values': ['[*:1]c1ccccc1']}, {'text': 'alkyl', 'values': []},
                {'text': 'F', 'values': ['[*:1]F']}]
    for answer in answers:
        task = workflow.next_task(run, renderer=_fake_renderer)['task']
        assert workflow.submit(run, task, answer)['accepted']
    assert workflow.next_task(run, renderer=_fake_renderer)['done']
    second = tmp_path / 'again'
    workflow.init(second, _fake_renderer.image, text=tmp_path / 'claims.txt', reuse=run)
    assert workflow.next_task(second, renderer=_fake_renderer)['done']
    for work in (run, second):
        final = work / 'final'
        assert {p.name for p in final.iterdir()} == {
            'markush.json', 'layout.json', 'markush.cxsmiles', 'markush.mol',
            'markush.cdxml', 'markush.png', 'report.json'}
        assert 'GenericNickname="R"' in (final / 'markush.cdxml').read_text()
        report = json.loads((final / 'report.json').read_text())
        assert report['fidelity']['match'] == 1 and report['undefined'] == []


def test_no_claims_reports_missing_definitions_and_no_failed_png(tmp_path):
    image = tmp_path / 'figure.png'
    benzene_with_groups(image)
    work = tmp_path / 'draft'
    workflow.init(work, image)
    for answer in (_texts(work), {'wrong': {}, 'unboxed': []}):
        workflow.submit(work, workflow.next_task(work)['task'], answer)

    def failed(src, png):
        png.write_bytes(b'partial')
        return False

    result = workflow.next_task(work, renderer=failed)
    assert result['done'] and not (work / 'final' / 'markush.png').exists()
    assert json.loads((work / 'final' / 'report.json').read_text())['undefined'] == ['A', 'R', 'X']


def test_exhausted_labels_finish_with_actionable_report(run):
    task = workflow.next_task(run)['task']
    for _ in range(workflow.MAX_ATTEMPTS):
        workflow.submit(run, task, {})
    task = workflow.next_task(run)
    if task.get('task') == 'labels_check':
        workflow.submit(run, task['task'], {'wrong': {}, 'unboxed': []})
        task = workflow.next_task(run)
    assert task.get('done') and task['needs_review'] == ['labels']
    assert json.loads((run / 'final' / 'report.json').read_text())['error']


def test_second_reading_corrections_survive_successive_reuse(run, tmp_path):
    labels = _texts(run)
    tid = next(t for t, text in labels.items() if text == 'R')
    workflow.next_task(run)
    workflow.submit(run, 'labels', labels)
    workflow.next_task(run)
    workflow.submit(run, 'labels_check', {'wrong': {tid: 'Z'}, 'unboxed': []})
    previous = run
    for i in range(2):
        work = tmp_path / f'reuse{i}'
        workflow.init(work, _fake_renderer.image, reuse=previous)
        assert workflow.next_task(work, renderer=_fake_renderer)['task'] == 'review:1'
        assert json.loads((work / 'state.json').read_text())['texts'][tid] == 'Z'
        previous = work

from __future__ import annotations

import pytest

from cdxml_toolkit.render.route_graph import (
    arrange_route, classify_route, convergent_sections, drawn_steps, route_trees, separate_routes)
from cdxml_toolkit.render.schema import StepDescriptor


def _steps(*pairs):
    """('A+B', 'C') -> a step; ids are single letters."""
    return [StepDescriptor(substrates=list(s.split("+")), products=list(p.split("+")), id=f"s{i}")
            for i, (s, p) in enumerate(pairs, 1)]


def _ids(sections):
    return [[step.id for step in section] for section in sections]


def test_a_single_step_is_linear():
    assert classify_route(_steps(("A+B", "C"))) == ("linear", [0])


def test_a_chain_is_linear_whatever_order_it_is_given_in():
    steps = _steps(("C", "D"), ("A", "B"), ("B", "C"))

    kind, order = classify_route(steps)

    assert kind == "linear"
    assert [steps[i].id for i in order] == ["s2", "s3", "s1"]


def test_two_arms_meeting_in_one_step_are_convergent():
    steps = _steps(("A", "B"), ("C", "D"), ("B+D", "E"))

    assert classify_route(steps)[0] == "convergent"
    assert _ids(convergent_sections(steps)) == [["s1"], ["s2"], ["s3"]]


def test_a_chain_after_the_merge_stays_in_the_merge_row():
    steps = _steps(("A", "B"), ("C", "D"), ("B+D", "E"), ("E", "F"))

    assert _ids(convergent_sections(steps)) == [["s1"], ["s2"], ["s3", "s4"]]


def test_a_chain_before_the_merge_stays_in_its_arm():
    steps = _steps(("A", "B"), ("B", "C"), ("X", "D"), ("C+D", "E"))

    assert _ids(convergent_sections(steps)) == [["s1", "s2"], ["s3"], ["s4"]]


def test_a_merge_inside_an_arm_is_laid_out_before_the_final_merge():
    steps = _steps(("A", "B"), ("B+C", "D"), ("E", "F"), ("D+F", "G"))

    assert _ids(convergent_sections(steps)) == [["s1", "s2"], ["s3"], ["s4"]]


def test_one_starting_material_giving_several_products_is_divergent():
    steps = _steps(("A", "B"), ("A", "C"), ("A", "D"))

    assert classify_route(steps)[0] == "divergent"


def test_a_species_that_two_steps_make_is_carried_on_from_one_that_does_not_need_it():
    steps = _steps(("C", "B"), ("A", "B"), ("B", "C"))
    assert classify_route(steps) == ("linear", [1, 2, 0])
    trees = route_trees(steps)
    assert [[node.step.products for node in tree.walk()] for tree in trees] == [[["B"], ["C"], ["B"]]]


@pytest.mark.parametrize(
    "pairs, fragment",
    [
        ((("A", "B"), ("B", "A")), "cycle"),
    ],
)
def test_routes_that_are_none_of_these_are_refused(pairs, fragment):
    with pytest.raises(ValueError, match=fragment):
        classify_route(_steps(*pairs))


@pytest.mark.parametrize("pairs, kind", [
    ((("A+R", "B"), ("B+R", "C")), "linear"),            # one reagent used twice
    ((("A", "B+W"), ("B", "C+W")), "linear"),            # the same by-product twice
    ((("A", "B"), ("A", "C"), ("B+C", "D")), "convergent"),  # both arms start from one compound
    ((("A+R", "B"), ("A+R", "C")), "divergent"),
    ((("A", "B"), ("C", "B")), "branched"),              # two ways to one product
])
def test_repeated_reagents_and_by_products_do_not_change_the_shape(pairs, kind):
    assert classify_route(_steps(*pairs))[0] == kind


@pytest.mark.parametrize("pairs", [
    (("A", "B"), ("B", "C"), ("B", "D")),                          # fork after a common part
    (("A", "B"), ("A", "C"), ("B", "D")),                          # one branch carried on
    (("A", "B+C"), ("B", "D"), ("C", "E")),                        # both products carried on
    (("A", "B"), ("C", "D"), ("B+D", "E"), ("E", "F"), ("E", "G")),  # merge, then fork
    (("A", "B"), ("C", "D")),                                      # two separate reactions
])
def test_a_route_that_forks_and_goes_on_is_branched(pairs):
    assert classify_route(_steps(*pairs))[0] == "branched"


def test_a_retrosynthesis_whose_precursor_is_cut_further_is_branched():
    steps = _steps(("T", "A+B"), ("A", "C+D"))
    for step in steps:
        step.arrow_style = "retrosynthetic"

    assert classify_route(steps)[0] == "branched"


def test_every_step_of_a_branched_route_is_drawn_once_with_its_intermediate_shared():
    steps = _steps(("B", "D"), ("A", "B"), ("B", "C"), ("C", "E"))
    kind, ordered, _ = arrange_route(steps, [])

    drawn = drawn_steps(ordered, kind, "serpentine")

    assert sorted(step.id for step, _ in drawn) == ["s1", "s2", "s3", "s4"]
    assert {step.id: shared for step, shared in drawn} == {"s2": None, "s1": "B", "s3": "B", "s4": "C"}
    assert len(route_trees(ordered)) == 1


def test_separate_routes_are_counted():
    assert separate_routes(_steps(("A", "B"), ("C", "D"), ("B", "E"))) == 2


def test_convergent_sections_refuse_a_route_that_is_not_convergent():
    with pytest.raises(ValueError):
        convergent_sections(_steps(("A", "B"), ("A", "C")))

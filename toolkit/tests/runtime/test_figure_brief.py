"""The checks every draw_figure brief shares say the same thing for every kind."""

import pytest

from cdxml_toolkit.mcp_runtime import figure_draw, figure_mechanism, figure_molecule, figure_scope

SPECIES = [{"id": "a", "smiles": "CCO", "smile": "CC"}, {"id": "a", "name": ""}, {"smiles": "C"}]
VALIDATORS = {
    "scheme": figure_draw._validate,
    "molecule": figure_molecule._validate,
    "scope": figure_scope._validate,
    "mechanism": figure_mechanism._validate,
}


@pytest.mark.parametrize("kind", sorted(VALIDATORS))
def test_every_kind_reports_the_same_species_problems(kind):
    errors = VALIDATORS[kind]({"kind": kind, "species": SPECIES, "max_width": True, "style": "no-such-style"})
    # A typo is reported with the key it stands for, not ignored.
    assert any(error.startswith("Species a: unknown keys ['smile'] (write 'smile' as 'smiles'); accepted keys:")
               for error in errors)
    assert "Species a: duplicate id." in errors
    assert "Species a needs a smiles or a name." in errors
    assert "Every species needs an id." in errors
    assert any(error.startswith("style: ") for error in errors)
    if kind != "scope":  # a scope panel is sized in millimetres
        assert "max_width must be a positive number of points." in errors


def test_a_scheme_species_may_use_every_key_the_drawer_reads():
    species = [{"id": "1", "smiles": "c1ccccc1", "label": "1", "caption": "benzene", "orientation": "as_drawn",
                "color": "#D55E00", "template": True}, {"id": "2", "name": "toluene"}]
    errors = figure_draw._validate({"species": species, "steps": [{"substrates": ["1"], "products": ["2"]}]})
    assert not [error for error in errors if "unknown keys" in error]


@pytest.mark.parametrize("cleanup", [True, False, "false", 1, 0, None])
def test_scheme_cleanup_accepts_only_json_booleans(cleanup):
    brief = {"species": [{"id": "a", "smiles": "CCO"}, {"id": "b", "smiles": "CC=O"}],
             "steps": [{"substrates": ["a"], "products": ["b"]}], "cleanup_reaction": cleanup}
    errors = figure_draw._validate(brief)
    assert errors == ([] if isinstance(cleanup, bool) else ["cleanup_reaction must be true or false."])

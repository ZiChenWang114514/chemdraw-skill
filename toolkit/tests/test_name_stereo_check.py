"""A name converter's stereochemistry is compared with a second source or reported as unchecked."""

import json

import pytest

Chem = pytest.importorskip("rdkit.Chem")

from cdxml_toolkit.mcp_runtime import figure_draw  # noqa: E402
from cdxml_toolkit.naming import mol_builder  # noqa: E402

# PubChem 3034034, and the C8 epimer that ChemDraw's own dictionary returns for the name.
QUININE = "COC1=CC2=C(C=CN=C2C=C1)[C@H]([C@@H]3C[C@@H]4CCN3C[C@@H]4C=C)O"
QUININE_CHEMDRAW = "O[C@@H]([C@H]1C[C@H]2[C@H](C[N@@]1CC2)C=C)C3=CC=NC4=CC=C(OC)C=C34"
BINOL = "Oc1ccc2ccccc2c1-c1c(O)ccc2ccccc12"
MENTHOL = "C[C@@H]1CC[C@H]([C@@H](C1)O)C(C)C"  # PubChem 16666
FLAT_MENTHOL = "CC1CCC(C(C)C)C(O)C1"


@pytest.fixture
def sources(monkeypatch):
    """Set what ChemDraw and PubChem answer; the curated tables are skipped."""
    monkeypatch.delenv("CHEMDRAW_OFFLINE", raising=False)
    monkeypatch.setattr(mol_builder, "_get_cs", lambda: None)
    monkeypatch.setattr(mol_builder, "_resolve_opsin", lambda name: None)
    monkeypatch.setattr(mol_builder, "_resolve_table", lambda db, name, tier: None)
    asked = []

    def use(chemdraw, pubchem):
        monkeypatch.setattr(mol_builder, "_resolve_chemscript", lambda name, notes=None: chemdraw)
        monkeypatch.setattr(mol_builder, "_resolve_pubchem", lambda name: asked.append(name) or pubchem)
        return asked

    return use


def _same(a, b):
    return Chem.CanonSmiles(a) == Chem.CanonSmiles(b)


def test_a_conflicting_dictionary_structure_gives_way_to_pubchem(sources):
    sources(QUININE_CHEMDRAW, QUININE)
    res = mol_builder._resolve_query("quinine")
    assert _same(res["smiles"], QUININE)
    assert res["source_tier"] == "pubchem"
    assert res["stereo_check"]["status"] == "conflict"


def test_missing_stereo_is_completed_from_pubchem(sources):
    sources(FLAT_MENTHOL, MENTHOL)
    res = mol_builder._resolve_query("(-)-menthol")
    assert _same(res["smiles"], MENTHOL)
    assert res["unspecified_stereocentres"] == 0
    assert res["stereo_check"]["status"] == "completed"


def test_agreement_ignores_the_inverting_amine_and_protonation(sources):
    flipped_n = QUININE.replace("CCN3C", "CC[N@]3C")
    sources(flipped_n, QUININE)
    assert mol_builder._resolve_query("quinine")["stereo_check"]["status"] == "confirmed"


def test_offline_the_same_names_are_reported_as_unchecked(sources):
    asked = sources(QUININE_CHEMDRAW, QUININE)
    assert mol_builder._resolve_query("quinine", use_network=False)["stereo_check"]["status"] == "unverified"
    sources(FLAT_MENTHOL, MENTHOL)
    assert mol_builder._resolve_query("(-)-menthol", use_network=False)["stereo_check"]["status"] == "missing"
    assert asked == []


def test_an_unrequested_salt_gives_way_to_the_parent(sources):
    sources("C[C@H](O)C(=O)[O-].C[C@H](O)C(=O)[O-].[Ca+2]", "C[C@H](O)C(=O)O")
    res = mol_builder._resolve_query("somestatin")
    assert "Ca" not in res["smiles"]
    assert res["stereo_check"]["status"] == "conflict"


def test_a_bridgehead_amine_is_not_an_open_stereocentre(sources):
    sources(QUININE_CHEMDRAW, QUININE)
    res = mol_builder._resolve_query("(-)-quinine")
    assert res["unspecified_stereocentres"] == 0
    assert res["stereo_check"]["status"] == "conflict"


def test_the_check_writes_nothing_to_stderr(sources, capfd):
    sources(QUININE_CHEMDRAW, QUININE)
    mol_builder._resolve_query("quinine")
    assert capfd.readouterr().err == ""


@pytest.mark.parametrize("name,smiles", [
    ("(R)-carvone", "C=C(C)[C@@H]1CC=C(C)C(=O)C1"),   # descriptors in the name are read by rule
    ("1-phenylethanol", "CC(O)c1ccccc1"),             # a systematic name that sets no stereo
    ("biphenyl", "c1ccc(-c2ccccc2)cc1"),              # nothing to compare
])
def test_names_that_need_no_second_source_are_not_looked_up(sources, name, smiles):
    asked = sources(smiles, None)
    res = mol_builder._resolve_query(name)
    assert _same(res["smiles"], smiles)
    assert (res["stereo_check"] or {}).get("status") in (None, "confirmed")
    assert asked == []


def test_axial_chirality_the_structure_cannot_hold_is_reported(sources):
    binap = "c1ccc(P(c2ccccc2)c2ccc3ccccc3c2-c2c(P(c3ccccc3)c3ccccc3)ccc3ccccc23)cc1"
    sources(None, binap)
    assert mol_builder._resolve_query("(R)-BINAP")["stereo_check"]["status"] == "missing"


def _draw(tmp_path, species):
    return figure_draw.draw_figure(brief=json.dumps({"kind": "molecule", "species": [species]}),
                                   output_path=str(tmp_path / "out.cdxml"))


def test_a_drawing_with_missing_stereo_does_not_pass(sources, tmp_path):
    sources(FLAT_MENTHOL, None)
    report = _draw(tmp_path, {"id": "m", "name": "(-)-menthol"})
    assert report["checks_passed"] is False
    assert "stereochemistry" in report["review_required"]
    assert any("(-)-menthol" in w for w in report["warnings"])


def test_a_correct_smiles_is_not_refused_over_an_unchecked_name(sources, tmp_path):
    sources(QUININE_CHEMDRAW, QUININE)
    report = _draw(tmp_path, {"id": "q", "name": "quinine", "smiles": QUININE})
    assert report["ok"] is True
    assert any("quinine" in w for w in report["warnings"])


def test_a_smiles_that_contradicts_the_descriptor_is_still_refused(sources, tmp_path):
    sources("C=C(C)[C@@H]1CC=C(C)C(=O)C1", None)
    report = _draw(tmp_path, {"id": "c", "name": "(R)-carvone", "smiles": "C=C(C)[C@H]1CC=C(C)C(=O)C1"})
    assert report["ok"] is False


def test_a_flat_biaryl_name_says_how_to_write_the_axis():
    from cdxml_toolkit.resolve.stereo_check import missing_stereo

    assert "|wD:10.10|" in missing_stereo("(R)-BINOL", BINOL)["message"]
    assert "|wD" not in missing_stereo("(-)-menthol", FLAT_MENTHOL)["message"]

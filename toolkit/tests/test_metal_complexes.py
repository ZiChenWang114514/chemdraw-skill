"""Metal complexes in draw_figure: donor bonds, sandwich rings, loose ligands, isomers and readable bonds."""
import xml.etree.ElementTree as ET

import pytest
from rdkit import Chem

from cdxml_toolkit import acs_builder, postconditions
from cdxml_toolkit.cdxml_utils import crossing_issues, eta_attachment, label_issues
from cdxml_toolkit.chemistry_semantics import semantic_key
from cdxml_toolkit.mcp_runtime import metal_templates
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure
from cdxml_toolkit.render import metal_stereo

PPH3 = "P(c1ccccc1)(c1ccccc1)c1ccccc1"
PH2 = "P(c5ccccc5)(c5ccccc5)"  # a donor with two phenyl groups
CP = "[cH-]1cccc1"
CISPLATIN = "[NH3]->[Pt](Cl)(Cl)<-[NH3]"
IR_PPY = "c1ccc2-c3ccccn3->[Ir]34(-c2c1)(-c1ccccc1-c1ccccn->31)-c1ccccc1-c1ccccn->41"


def draw(tmp_path, smiles=None, **species):
    entry = {"id": "a", **({"smiles": smiles} if smiles else {}), **species}
    return draw_figure({"kind": "molecule", "species": [entry]}, str(tmp_path / "a.cdxml"), render=False)


# Donor bonds ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("typed, meant", [
    ("C[C@H](N)c1ccccn1[Pd](Cl)Cl", "C[C@H](N)c1ccccn1->[Pd](Cl)Cl"),
    ("C/C(c1ccccc1)=N(/C)[Pd](Cl)Cl", "C/C(c1ccccc1)=N(/C)->[Pd](Cl)Cl"),
    ("O=C=[Ni](=C=O)(=C=O)=C=O", "[Ni](<-[C-]#[O+])(<-[C-]#[O+])(<-[C-]#[O+])<-[C-]#[O+]"),
])
def test_reading_a_donor_bond_keeps_the_stereochemistry(typed, meant):
    assert semantic_key(Chem.MolFromSmiles(metal_templates.donor_bonds(typed))) == semantic_key(Chem.MolFromSmiles(meant))


# Sandwich complexes and loose ligands ----------------------------------------------------------------

@pytest.mark.parametrize("smiles, rings", [
    (f"[Fe+3].{CP}.{CP}.F[P-](F)(F)(F)(F)F", 2),
    (f"[Ti+4].{CP}.{CP}.[Cl-].[Cl-]", 2),
    ("[Cr].c1ccccc1.[C-]#[O+].[C-]#[O+].[C-]#[O+]", 1),
])
def test_a_sandwich_complex_binds_its_rings_and_ligands(tmp_path, smiles, rings):
    report = draw(tmp_path, smiles)
    assert report["checks_passed"] is True, report["warnings"]
    nodes = [n for n in ET.parse(str(tmp_path / "a.cdxml")).iter("n") if n.get("NodeType") == "MultiAttachment"]
    assert len(nodes) == rings


@pytest.mark.parametrize("smiles", [
    f"Cl[Pt]Cl.{PPH3}", "Cl[Fe](Cl)Cl.c1ccccc1", r"[Ir].C1=C\CC/C=C\CC/1.c1ccncc1", "[Ru+2].c1ccnc(c1)-c1ccccn1",
])
def test_a_metal_beside_unbound_ligands_fails_in_every_kind_of_figure(tmp_path, smiles):
    assert not postconditions.check_connected_metal(smiles).ok
    report = draw(tmp_path, smiles)
    assert report["checks_passed"] is False
    assert any(w.startswith("Metal complex:") for w in report["warnings"])


def test_the_loose_atoms_of_a_known_catalyst_are_drawn_bonded(tmp_path):
    report = draw(tmp_path, f"Cl[Pd]Cl.{PPH3}.{PPH3}")
    assert report["checks_passed"] is True
    assert report["species"][0]["smiles"].count("<-") == 2


@pytest.mark.parametrize("smiles", ["[Na+].[Cl-]", "Cl[Pd]Cl", "[Cu]I", "CC(=O)[O-].CC(=O)[O-].[Pd+2]"])
def test_simple_salts_are_not_loose_complexes(smiles):
    assert postconditions.check_connected_metal(smiles).ok


@pytest.mark.parametrize("name", ["NiCl2(dppp)", "NiCl2(dppe)", "PEPPSI-IPr", "Hoveyda-Grubbs II", "PdCl2(PPh3)2",
                                  "Vaska's complex", "Ir(ppy)3", "Ru(bpy)3Cl2", "cisplatin", "carboplatin",
                                  "oxaliplatin"])
def test_a_named_catalyst_is_drawn_bonded_and_clear(tmp_path, name):
    report = draw(tmp_path, name=name)
    assert report["checks_passed"] is True, report["warnings"]


def test_a_ligand_in_a_formula_is_not_read_as_a_carbon_group():
    from cdxml_toolkit.resolve.condensed_formula import resolve_condensed_formula
    assert resolve_condensed_formula("NiBr2(dppe)") is None
    assert resolve_condensed_formula("Pd(OAc)2")


# Layout ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("smiles", [
    f"[Cu+](<-{PPH3})(<-{PPH3})(<-{PPH3})<-{PPH3}.F[B-](F)(F)F",
    "CC(C)c1cccc(C(C)C)c1N1C=CN(c2c(C(C)C)cccc2C(C)C)C1=[Au]Cl",
    "Cl[Pd]1(Cl)<-P(c2ccccc2)(c2ccccc2)CCP->1(c1ccccc1)c1ccccc1",
])
def test_crowded_complexes_have_a_clear_drawing(tmp_path, smiles):
    report = draw(tmp_path, smiles)
    assert report["checks_passed"] is True, report["warnings"]


BINAP = f"Cl[Pd]1(Cl)<-{PH2}c2ccc3ccccc3c2-c2c(ccc3ccccc23){PH2.replace('P', 'P->1', 1)}"


@pytest.mark.parametrize("smiles", [
    BINAP,
    f"CC1(C)O[C@@H]2C{PH2}->[Rh+](<-[C-]#[O+])(<-[C-]#[O+])<-{PH2}C[C@H]2O1",
    f"CC1(C)c2cccc3{PH2}->[Pd](Cl)(Cl)<-{PH2}c4cccc1c4Oc23",
    f"Cl[Pd]1(Cl)<-{PH2}c2ccccc2Oc2ccccc2{PH2.replace('P', 'P->1', 1)}",
], ids=["BINAP", "DIOP", "Xantphos", "DPEphos"])
def test_a_wide_chelate_keeps_its_phenyl_rings_off_its_backbone(tmp_path, smiles):
    report = draw(tmp_path, smiles)
    assert report["checks_passed"] is True, report["warnings"]
    assert report["lint"]["relayout"] is None  # no group had to become a label


PD_MECN = "CC#N->[Pd](Cl)(Cl)<-N#CC"


@pytest.mark.parametrize("partner, complex_", [
    ("CC#N", PD_MECN), ("CC", PD_MECN), ("CSC", "CS(C)->[Pt](Cl)(Cl)<-S(C)C"),
    ("c1ccncc1", "c1ccn(cc1)->[Pd](Cl)(Cl)<-n1ccccc1"), ("Ic1ccccc1", "CP(C)(C)->[Pd](I)(c1ccccc1)<-P(C)(C)C"),
    ("CC#N", "CC#N->[Cu+](<-N#CC)(<-N#CC)<-N#CC"),
    (f"{PH2}CC{PH2}", f"Cl[Pd]1(Cl)<-{PH2}CC{PH2.replace('P', 'P->1', 1)}"),
    (PD_MECN, f"Cl[Pd]1(Cl)<-{PH2}CC{PH2.replace('P', 'P->1', 1)}"),
])
def test_a_complex_is_as_clear_in_a_scheme_as_alone(tmp_path, partner, complex_):
    for name, ends in (("forward", (partner, complex_)), ("back", (complex_, partner))):
        report = draw_figure({"cleanup_reaction": False,
                              "species": [{"id": i, "smiles": s} for i, s in zip("ab", ends)],
                              "steps": [{"substrates": ["a"], "products": ["b"]}]},
                             str(tmp_path / f"{name}.cdxml"), render=False)
        assert report["checks_passed"] is True, report["warnings"]


def test_a_phosphine_is_a_label_on_a_metal_and_a_structure_on_its_own(tmp_path):
    brief = {"kind": "molecule", "species": [
        {"id": "a", "smiles": f"[Pd](<-{PPH3})(<-{PPH3})(<-{PPH3})<-{PPH3}"}, {"id": "b", "smiles": PPH3}]}
    report = draw_figure(brief, str(tmp_path / "a.cdxml"), render=False)
    assert report["checks_passed"] is True, report["warnings"]
    complex_, free = ET.parse(tmp_path / "a.cdxml").getroot().find("page").findall("fragment")
    labels = [sum(n.get("NodeType") == "Fragment" for n in f.findall("n")) for f in (complex_, free)]
    assert labels == [4, 0]


def test_tri_tert_butylphosphine_is_never_written_like_platinum(tmp_path):
    phosphine = "CC(C)(C)P(C(C)(C)C)(C(C)(C)C)->"
    out = tmp_path / "steps.cdxml"
    smiles = {"a": phosphine + "[Pd]", "b": phosphine + "[Pd](Br)c1ccccc1", "c": phosphine + "[Pd](c1ccccc1)c1ccc(C)cc1"}
    report = draw_figure({
        "layout": "catalytic-cycle", "species": [{"id": ident, "smiles": value} for ident, value in smiles.items()],
        "steps": [{"substrates": [a], "products": [b], "above": ["step"]} for a, b in ("ab", "bc", "ca")],
    }, str(out), render=False)
    labels = ["".join(t.itertext()) for t in ET.parse(out).iter("t")]
    assert report["checks_passed"] is True, report["warnings"]
    # One spelling in the whole scheme, although not every species is crowded.
    assert sum(label in ("P(t-Bu)3", "(t-Bu)3P") for label in labels) == 3
    assert not any("Pt" in label for label in labels)


def test_carbon_monoxide_is_a_label(tmp_path):
    report = draw(tmp_path, "[Ni](<-[C-]#[O+])(<-[C-]#[O+])(<-[C-]#[O+])<-[C-]#[O+]")
    assert report["checks_passed"] is True, report["warnings"]
    labels = ["".join(t.itertext()) for t in ET.parse(str(tmp_path / "a.cdxml")).iter("t")]
    assert sum(label in ("CO", "OC") for label in labels) == 4


def fragment(atoms, bonds):
    nodes = "".join(f'<n id="{i}" p="{x} {y}"' + (f' Element="{e}"><t p="{x} {y}"><s>{s}</s></t></n>' if e else "/>")
                    for i, x, y, e, s in atoms)
    return ET.fromstring(f'<fragment id="9">{nodes}' + "".join(
        f'<b id="{10 + k}" B="{a}" E="{b}"{extra}/>' for k, (a, b, extra) in enumerate(bonds)) + "</fragment>")


def test_a_carbon_that_ends_at_a_metal_label_reads_as_bonded_to_it():
    atoms = [(1, 0, 0, 79, "Au"), (2, 0, 14.4, 17, "Cl"), (3, 12, 0, None, ""), (4, 25, 0, None, "")]
    assert [i["atoms"] for i in label_issues(fragment(atoms, [(1, 2, ""), (3, 4, "")]))] == [["1"]]
    far = [(i, x + 12 if i > 2 else x, *rest) for i, x, *rest in atoms]
    assert not label_issues(fragment(far, [(1, 2, ""), (3, 4, "")]))


def test_a_donor_arrow_under_the_labels_is_reported():
    def kinds(x):
        atoms = [(1, 0, 0, 15, "P"), (2, x, 0, 46, "Pd"), (3, x, 40, None, ""), (4, x, -40, None, "")]
        return [i["kind"] for i in label_issues(fragment(atoms, [(1, 2, ' Order="dative"'), (2, 3, ""), (2, 4, "")]))]
    assert "hidden_bond" in kinds(14.4)
    assert "hidden_bond" not in kinds(26)


def test_two_bonds_along_one_line_are_an_overlap():
    atoms = [(1, 0, 0, None, ""), (2, 14, 0, None, ""), (3, 28, 0.2, None, "")]
    issues = crossing_issues(fragment(atoms, [(1, 2, ""), (1, 3, "")]))
    assert [i["same_line"] for i in issues if i["kind"] == "bond_overlap"] == [1]


# Eta-n attachments -------------------------------------------------------------------------------------

def test_an_eta_bond_runs_from_the_ligand_to_the_metal():
    node, bond = eta_attachment(7, 8, [(1, 0, 0), (2, 4, 2)], 3, "dative")
    assert (node.get("p"), node.get("Attachments")) == ("2.00 1.00", "1 2")
    assert (bond.get("B"), bond.get("E"), bond.get("Order"), bond.get("Display")) == ("7", "3", "dative", None)
    _, plain = eta_attachment(7, 8, [(1, 0, 0)], 3, display="Dash")
    assert (plain.get("Order"), plain.get("Display")) == (None, "Dash")


def test_acs_figure_points_the_eta_arrow_at_the_metal():
    doc = acs_builder.Doc()
    doc.add_smiles("[Cr].c1ccccc1", at=(100, 100), multi_attachments=[{"metal_atom": 0, "ligand_atoms": [1, 2, 3, 4, 5, 6],
                                                                "bond_order": "dative"}])
    root = ET.fromstring(doc.to_cdxml())
    centre = root.find('.//n[@NodeType="MultiAttachment"]').get("id")
    metal = next(n.get("id") for n in root.iter("n") if n.get("Element") == "24")
    assert [(b.get("B"), b.get("E")) for b in root.iter("b") if b.get("Order") == "dative"] == [(centre, metal)]


# Isomers -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("smiles, geometry", [
    (CISPLATIN, "cis"), (CISPLATIN, "trans"), (IR_PPY, "fac"), (IR_PPY, "mer"),
    ("[NH3]->[Co+](Cl)(Cl)(<-[NH3])(<-[NH3])<-[NH3]", "trans"),
    ("Cl[Ru]12(Cl)(<-n3ccccc3-c3ccccn->13)<-n1ccccc1-c1ccccn->21", "cis"),
])
def test_the_isomer_asked_for_is_drawn(tmp_path, smiles, geometry):
    report = draw(tmp_path, smiles, geometry=geometry + " rac")
    assert report["checks_passed"] is True and not report["warnings"], report["warnings"]


def test_an_isomer_nobody_stated_is_named_in_a_warning(tmp_path):
    assert any("isomer, which its SMILES does not state" in w for w in draw(tmp_path, CISPLATIN)["warnings"])
    assert not draw(tmp_path, "Cl[Pt]1(Cl)<-NCCN->1")["warnings"]  # a chelate can only be cis


def test_two_isomers_in_a_mechanism_are_told_apart_too(tmp_path):
    species = [{"id": "T", "smiles": "Cl[Pt@SP2](Cl)(<-N)<-N"}, {"id": "C", "smiles": "Cl[Pt@SP1](Cl)(<-N)<-N"},
               {"id": "I", "smiles": "Cl[Pt+](<-N)<-N"}, {"id": "X", "smiles": "[Cl-]"}]
    steps = [{"substrates": ["C"], "products": ["I", "X"],
              "moves": [{"from": {"species": "C", "bond": [0, 1]}, "to": {"species": "C", "atom": 0}}]},
             {"substrates": ["I", "X"], "products": ["T"],
              "moves": [{"from": {"species": "X", "atom": 0}, "to": {"species": "I", "atom": 1}}]}]
    report = draw_figure({"kind": "mechanism", "species": species, "steps": steps}, str(tmp_path / "a.cdxml"),
                         render=False)
    assert report["checks_passed"] is True, report["warnings"]


RU_DIPHOSPHINE_DIAMINE = "Cl[Ru]12(Cl)(<-P(C)(C)CCP->1(C)C)<-NCCN->2"


@pytest.mark.parametrize("geometry", ["cis", "trans"])
def test_the_pair_that_no_chelate_holds_is_cis_or_trans(tmp_path, geometry):
    report = draw(tmp_path, RU_DIPHOSPHINE_DIAMINE, geometry=geometry + " rac")
    assert report["checks_passed"] is True and not report["warnings"], report["warnings"]


def test_the_open_isomer_of_three_pairs_is_reported(tmp_path):
    assert any("drawn as the trans isomer" in w for w in draw(tmp_path, RU_DIPHOSPHINE_DIAMINE)["warnings"])


@pytest.mark.parametrize("smiles, trans", [
    ("Cl[Pt](Br)(<-N)<-P(C)(C)C", "N trans to P"),
    ("Cl[Co](Br)(I)(<-N)(<-P(C)(C)C)<-[C-]#[O+]", "trans to"),
])
def test_an_isomer_without_a_name_is_described_by_its_trans_donors(tmp_path, smiles, trans):
    warnings = [w for w in draw(tmp_path, smiles)["warnings"] if w.startswith("Metal complex")]
    assert trans in warnings[-1] and "allows other isomers" in warnings[-1]


def test_two_isomers_in_one_scheme_are_told_apart_whatever_their_order_in_the_brief(tmp_path):
    square = "Cl[Pt](Cl)(<-N)<-N"
    species = [{"id": "T", "smiles": square, "geometry": "trans", "label": "T"},
               {"id": "C", "smiles": square, "geometry": "cis", "label": "C"}]
    report = draw_figure({"species": species, "steps": [{"substrates": ["C"], "products": ["T"]}],
                          "cleanup_reaction": False}, str(tmp_path / "a.cdxml"), render=False)
    assert report["checks_passed"] is True
    assert not any("is not drawn as" in w for w in report["warnings"])


def test_a_drawing_of_the_other_isomer_fails(tmp_path, monkeypatch):
    from cdxml_toolkit.render import renderer
    draw_as = renderer._smiles_to_fragment_data
    monkeypatch.setattr(renderer, "_smiles_to_fragment_data", lambda *a: draw_as(*a[:7], "trans", *a[8:]))
    report = draw(tmp_path, CISPLATIN, geometry="cis")
    assert report["checks_passed"] is False
    assert any("not drawn as the cis isomer" in w for w in report["warnings"])


@pytest.mark.parametrize("smiles, geometry", [
    ("Cl[Pt@SP1](Cl)(<-[NH3])<-[NH3]", "cis"), ("Cl[Pt@SP2](Cl)(<-[NH3])<-[NH3]", "trans"),
    ("Cl[Pt@SP3](Cl)(<-[NH3])<-[NH3]", "cis"), ("Cl[Pt@SP1](<-[NH3])(Cl)<-[NH3]", "trans"),
])
def test_square_planar_tags_are_read(smiles, geometry):
    metal = Chem.MolFromSmiles(smiles).GetAtomWithIdx(1)
    sphere = metal_stereo.Sphere(metal.GetOwningMol(), 1)
    assert sphere.name(metal_stereo.tagged_order(metal)) == geometry


@pytest.mark.parametrize("smiles, extra, message", [
    (CISPLATIN, {"geometry": "fac"}, "does not fit"),
    ("Cl[Pt]1(Cl)<-NCCN->1", {"geometry": "trans"}, "does not fit"),
    ("Cl[Ru](Cl)(<-N)(<-N)(<-P(C)(C)C)<-P(C)(C)C", {"geometry": "trans"}, "does not say which isomer"),
    ("CCO", {"geometry": "cis"}, "exactly one metal"),
    (CISPLATIN, {"geometry": "square"}, "must be one or more of"),
    ("Cl[Co@OH1](Cl)(<-[NH3])<-[NH3]", {}, "needs a metal with 6 ligand atoms"),
    ("Cl[Pt@SP1](Cl)(<-[NH3])<-[NH3]", {"geometry": "trans"}, "stereo tag"),
])
def test_an_isomer_that_cannot_be_drawn_is_refused_with_what_fits(tmp_path, smiles, extra, message):
    report = draw(tmp_path, smiles, **extra)
    assert report["ok"] is False and message in " ".join(report["errors"])

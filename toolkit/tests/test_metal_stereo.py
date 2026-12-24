"""The isomer at a metal: which one is drawn, proved from the places and wedges of the saved file alone."""
import itertools
import math
import random
import re
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from rdkit import Chem

from cdxml_toolkit import acs_builder
from cdxml_toolkit.chemistry_semantics import read_molecules, semantic_key, validate_fragment
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure
from cdxml_toolkit.render import metal_stereo
from cdxml_toolkit.render.coordination_layout import settled_smiles

RU_BPY3 = "[Ru+2]123(<-n4ccccc4-c4ccccn->14)(<-n1ccccc1-c1ccccn->21)<-n1ccccc1-c1ccccn->31"
CO_EN3 = "[Co+3]123(<-NCCN->1)(<-NCCN->2)<-NCCN->3"
CR_ACAC3 = "CC1=CC(C)=O->[Cr]23(O1)(OC(C)=CC(C)=O->2)OC(C)=CC(C)=O->3"
IR_PPY3 = "c1ccc2-c3ccccn3->[Ir]34(-c2c1)(-c1ccccc1-c1ccccn->31)-c1ccccc1-c1ccccn->41"
IR_PPY2_BPY = "c1ccc2-c3ccccn3->[Ir+]34(-c2c1)(-c1ccccc1-c1ccccn->31)<-n1ccccc1-c1ccccn->41"
RU_CL2_BPY2 = "Cl[Ru]12(Cl)(<-n3ccccc3-c3ccccn->13)<-n1ccccc1-c1ccccn->21"
RU_TERPY = "Cl[Ru]12(Cl)(<-[C-]#[O+])<-n3ccccc3-c3cccc(n->13)-c1ccccn->21"
SIX = "F[Co@OH{}](Cl)(Br)(I)(<-N)<-P(C)(C)C"
SIGNS = {"WedgeBegin": 1, "WedgedHashBegin": -1}


def draw(tmp_path, smiles, geometry=None):
    entry = {"id": "a", "smiles": smiles, **({"geometry": geometry} if geometry else {})}
    report = draw_figure({"kind": "molecule", "species": [entry]}, str(tmp_path / "a.cdxml"), render=False)
    return report, [w for w in report.get("warnings") or [] if w.startswith("Metal complex")]


def donors(path):
    """[(element, rough unit vector)] of the donors of the metal, and the pairs that a chelate joins."""
    page = ET.parse(path).getroot()
    nodes = {n.get("id"): n for n in page.iter("n")}
    links = {}
    for b in page.iter("b"):
        links.setdefault(b.get("B"), []).append((b.get("E"), b.get("Display"), True))
        links.setdefault(b.get("E"), []).append((b.get("B"), b.get("Display"), False))
    number = {i: int(n.get("Element") or 6) for i, n in nodes.items()}
    metal = next(i for i, z in number.items() if 20 < z < 31 or 38 < z < 49 or 70 < z < 81)
    place = {i: [float(v) for v in n.get("p").split()] for i, n in nodes.items()}
    out = []
    signs = [SIGNS.get(display, 0) if from_metal else 0 for _, display, from_metal in links[metal]]
    filled = sorted(signs) == [-1, 0, 0, 0, 0, 1]  # four donors in the plane: the other two are upright on it
    for i, display, from_metal in links[metal]:
        x, y = place[i][0] - place[metal][0], place[metal][1] - place[i][1]
        up = SIGNS.get(display, 0) if from_metal else 0
        flat = math.sqrt(0.5 if up else 1) / math.hypot(x, y)
        out.append((Chem.GetPeriodicTable().GetElementSymbol(number[i]),
                    np.array([0, 0, up]) if filled and up else np.array([x * flat, y * flat, up * math.sqrt(0.5)])))
    ids = [i for i, _, _ in links[metal]]
    joined = set()
    for a in ids:
        reached, edge = {metal, a}, [a]
        for _ in range(5):
            edge = [j for i in edge for j, _, _ in links[i] if j not in reached and not reached.add(j)]
        joined |= {tuple(sorted((ids.index(a), ids.index(b)))) for b in ids if b in reached and b != a}
    return out, joined


def trans_pairs(vectors):
    """The three pairs of positions that lie most nearly opposite each other."""
    def matchings(rest):
        if not rest:
            yield []
        for k in rest[1:]:
            yield from ([(rest[0], k), *more] for more in matchings([r for r in rest[1:] if r != k]))
    return min(matchings(list(range(6))), key=lambda m: sum(vectors[a] @ vectors[b] for a, b in m))


def octahedron(vectors):
    """The vectors moved to the corners of the octahedron with the same trans pairs and the same hand."""
    pairs = trans_pairs(vectors)
    axes = [vectors[a] - vectors[b] for a, b in pairs]
    hand = np.linalg.det(axes)
    assert abs(hand) > 1, "the drawing is flat"
    corners = {}
    for (a, b), corner in zip(pairs, np.diag([1.0, 1.0, math.copysign(1, hand)])):
        corners[a], corners[b] = corner, -corner
    return pairs, corners


def propeller(corners, chelates):
    """Delta when three chelates turn clockwise on their way back, seen along the threefold axis."""
    for face in itertools.product(*chelates):
        near = [corners[i] for i in face]
        if any(abs(p @ q) > 1e-6 for p, q in itertools.combinations(near, 2)):
            continue
        axis = sum(near)
        far = [corners[a + b - i] for (a, b), i in zip(chelates, face)]
        if any(abs(p @ q) > 1e-6 for p, q in itertools.combinations(far, 2)):
            continue
        turns = {np.sign(np.cross(p, q) @ axis) for p, q in zip(near, far)}
        assert len(turns) == 1
        return "delta" if turns == {-1.0} else "lambda"
    return None


def isomer(path):
    """(elements of the trans pairs, delta or lambda for three chelates) of the saved drawing."""
    atoms, chelates = donors(path)
    pairs, corners = octahedron([v for _, v in atoms])
    names = sorted("-".join(sorted((atoms[a][0], atoms[b][0]))) for a, b in pairs)
    return names, propeller(corners, sorted(chelates)) if len(chelates) == 3 else None


@pytest.mark.parametrize("smiles, geometry, trans, screw", [
    (RU_BPY3, "delta", ["N-N"] * 3, "delta"),
    (RU_BPY3, "\u039b", ["N-N"] * 3, "lambda"),
    (CO_EN3, "\u0394", ["N-N"] * 3, "delta"),
    (CO_EN3, "lambda", ["N-N"] * 3, "lambda"),
    (CR_ACAC3, "delta", ["O-O"] * 3, "delta"),
    (IR_PPY3, "fac-lambda", ["C-N"] * 3, "lambda"),
    (IR_PPY3, "mer delta", ["C-C", "C-N", "N-N"], "delta"),
    (IR_PPY2_BPY, "trans-N,N delta", ["C-N", "C-N", "N-N"], "delta"),
    (IR_PPY2_BPY, "N,N-trans lambda", ["C-N", "C-N", "N-N"], "lambda"),
    (RU_CL2_BPY2, "cis delta", ["Cl-N", "Cl-N", "N-N"], None),
    (RU_CL2_BPY2, "trans", ["Cl-Cl", "N-N", "N-N"], None),
    ("N->[Co](Cl)(Cl)(Cl)(<-N)<-N", "fac", ["Cl-N"] * 3, None),
    ("N->[Co](Cl)(Cl)(Cl)(<-N)<-N", "mer", ["Cl-Cl", "Cl-N", "N-N"], None),
    ("[Co+3]123(<-NCCN->1)(<-NCCN->2)<-N[C@@H](C)CN->3", "delta", ["N-N"] * 3, "delta"),
    ("Cl[Ru]12(Cl)(<-P(c3ccccc3)(c3ccccc3)CCP->1(c1ccccc1)c1ccccc1)<-N[C@@H](c1ccccc1)[C@H](c1ccccc1)N->2",
     "trans", ["Cl-Cl", "N-P", "N-P"], None),
])
def test_the_places_and_wedges_show_the_isomer_asked_for(tmp_path, smiles, geometry, trans, screw):
    report, warnings = draw(tmp_path, smiles, geometry)
    assert report["checks_passed"] is True and not warnings, report["warnings"]
    assert isomer(tmp_path / "a.cdxml") == (trans, screw)
    page = ET.parse(tmp_path / "a.cdxml")
    metal = next(n.get("id") for n in page.iter("n") if int(n.get("Element") or 6) > 20 and n.get("Element") != "35")
    styles = [b.get("Display") for b in page.iter("b") if b.get("Display") in SIGNS and b.get("B") == metal]
    assert sorted(styles) == ["WedgeBegin"] * 2 + ["WedgedHashBegin"] * 2


def test_delta_and_lambda_of_two_chelates_are_mirror_images(tmp_path):
    hands = {}
    for screw in ("delta", "lambda"):
        (tmp_path / "a.cdxml").unlink(missing_ok=True)
        draw(tmp_path, RU_CL2_BPY2, f"cis {screw}")
        atoms, chelates = donors(tmp_path / "a.cdxml")
        _, corners = octahedron([v for _, v in atoms])
        (a, b), (c, d) = sorted(chelates)
        first, second = corners[b] - corners[a], corners[d] - corners[c]
        between = (corners[c] + corners[d] - corners[a] - corners[b]) / 2
        # The far edge, turned by less than a right angle from the near one, lies clockwise of it in delta.
        hands[screw] = np.sign(np.cross(first, second) @ between * (first @ second))
    assert hands == {"delta": -1, "lambda": 1}


@pytest.mark.parametrize("shape, tags", [("SP", 3), ("TB", 20), ("OH", 30)])
def test_every_stereo_tag_means_what_rdkit_reads_from_its_shape(shape, tags):
    assert sorted(metal_stereo.TAGS[shape]) == list(range(1, tags + 1))
    for number, sites in metal_stereo.TAGS[shape].items():
        mol = Chem.RWMol()
        mol.AddAtom(Chem.Atom(27))
        mol.GetAtomWithIdx(0).SetNoImplicit(True)
        for z in (9, 17, 35, 53, 8, 7)[:len(sites)]:
            mol.AddBond(0, mol.AddAtom(Chem.Atom(z)), Chem.BondType.SINGLE)
        Chem.SanitizeMol(mol)
        conformer = Chem.Conformer(mol.GetNumAtoms())
        conformer.Set3D(True)
        for k, site in enumerate(sites, 1):
            conformer.SetAtomPosition(k, [2.0 * x for x in metal_stereo.SITES[shape][site]])
        mol.AddConformer(conformer)
        Chem.AssignStereochemistryFrom3D(mol)
        assert mol.GetAtomWithIdx(0).GetPropsAsDict()["_chiralPermutation"] == number


@pytest.mark.parametrize("smiles", [SIX.format(n) for n in (1, 2, 9, 17, 30)]
                         + [f"F[Fe@TB{n}](Cl)(Br)(I)<-N" for n in (1, 7, 20)]
                         + [f"F[Pt@SP{n}](Cl)(Br)<-N" for n in (1, 2, 3)])
def test_a_stereo_tag_is_drawn_and_read_back_by_rdkit(tmp_path, smiles):
    report, warnings = draw(tmp_path, smiles)
    assert report["checks_passed"] is True and not warnings, report["warnings"]
    atoms, _ = donors(tmp_path / "a.cdxml")
    places = dict(atoms)
    mol = Chem.RWMol()
    mol.AddAtom(Chem.Atom(27))
    mol.GetAtomWithIdx(0).SetNoImplicit(True)
    written = [e for e in ("F", "Cl", "Br", "I", "N", "P") if e in places]
    for element in written:
        mol.AddBond(0, mol.AddAtom(Chem.Atom(element)), Chem.BondType.SINGLE)
        mol.GetAtomWithIdx(mol.GetNumAtoms() - 1).SetNoImplicit(True)
    conformer = Chem.Conformer(mol.GetNumAtoms())
    conformer.Set3D(True)
    for k, element in enumerate(written, 1):
        conformer.SetAtomPosition(k, [2 * float(x) for x in places[element]])
    mol.AddConformer(conformer)
    Chem.AssignStereochemistryFrom3D(mol)
    assert mol.GetAtomWithIdx(0).GetPropsAsDict()["_chiralPermutation"] == int(re.search(r"@..(\d+)", smiles)[1])


def test_the_isomer_does_not_depend_on_the_order_of_the_smiles():
    smiles = settled_smiles(IR_PPY2_BPY, "trans-N,N delta")
    mol = Chem.MolFromSmiles(smiles)
    keys = set()
    shuffle = random.Random(7)
    for _ in range(8):
        order = list(range(mol.GetNumAtoms()))
        shuffle.shuffle(order)
        again = Chem.MolFromSmiles(Chem.MolToSmiles(Chem.RenumberAtoms(mol, order), canonical=False))
        metal = next(a for a in again.GetAtoms() if a.GetSymbol() == "Ir")
        keys.add(metal_stereo.Sphere(again, metal.GetIdx()).key(metal_stereo.tagged_order(metal)))
    assert len(keys) == 1


@pytest.mark.parametrize("smiles, geometry, told", [
    (RU_BPY3, None, r"'(delta|lambda)'"),
    (IR_PPY3, "fac", r"'fac (delta|lambda)'"),
    (IR_PPY2_BPY, None, r"'trans-N,N (delta|lambda)'"),
    (RU_CL2_BPY2, "cis", r"'cis (delta|lambda)'"),
])
def test_an_isomer_nobody_stated_is_named(tmp_path, smiles, geometry, told):
    report, warnings = draw(tmp_path, smiles, geometry)
    assert report["checks_passed"] is True and len(warnings) == 1
    assert re.search(told, warnings[0]), warnings


@pytest.mark.parametrize("change", ["swap", "plain"])
def test_a_drawing_with_other_wedges_is_not_the_isomer(tmp_path, change):
    draw(tmp_path, RU_BPY3, "delta")
    fragment = next(ET.parse(tmp_path / "a.cdxml").iter("fragment"))
    readings = metal_stereo.read_drawing(fragment)
    source = metal_stereo.with_hydrides(Chem.MolFromSmiles(RU_BPY3))
    assert metal_stereo.findings(source, "delta", readings) == (True, [])
    assert metal_stereo.findings(source, "lambda", readings)[0] is False
    for bond in fragment.iter("b"):
        if bond.get("Display") in SIGNS:
            if change == "plain":
                del bond.attrib["Display"]
            else:
                bond.set("Display", next(d for d in SIGNS if d != bond.get("Display")))
    assert metal_stereo.findings(source, "delta", metal_stereo.read_drawing(fragment))[0] is False
    with pytest.raises(ValueError, match="isomer of the metal"):
        validate_fragment(Chem.MolFromSmiles(settled_smiles(RU_BPY3, "delta")), ET.tostring(fragment, encoding="unicode"))


def test_wedged_donor_bonds_are_plain_bonds_and_read_as_donor_bonds(tmp_path):
    draw(tmp_path, CO_EN3, "delta")
    text = (tmp_path / "a.cdxml").read_text(encoding="utf-8")
    assert not [b for b in ET.fromstring(text).iter("b") if b.get("Order") == "dative"]
    [read] = read_molecules(text)
    assert Chem.MolToSmiles(read, isomericSmiles=False) == Chem.CanonSmiles(CO_EN3, useChiral=False)


def test_hydrides_are_drawn_as_donors(tmp_path):
    report, warnings = draw(tmp_path, "Cl[Ir@OH5H](Br)(<-N)(<-[C-]#[O+])<-P(C)(C)C")
    assert report["checks_passed"] is True and not warnings, report["warnings"]
    assert sorted(e for e, _ in donors(tmp_path / "a.cdxml")[0]) == ["Br", "C", "Cl", "H", "N", "P"]


@pytest.mark.parametrize("smiles, geometry, message", [
    ("N->[Co+3](<-N)(<-N)(<-N)(<-N)<-N", "delta", "delta"),
    (RU_BPY3, "cis", "does not fit"),
])
def test_an_isomer_the_ligands_cannot_have_is_refused(tmp_path, smiles, geometry, message):
    report, _ = draw(tmp_path, smiles, geometry)
    assert report["ok"] is False and message in report["errors"][0]


def test_a_scheme_can_turn_one_isomer_into_another(tmp_path):
    brief = {"species": [{"id": "a", "smiles": RU_CL2_BPY2, "geometry": "cis rac"},
                         {"id": "b", "smiles": RU_CL2_BPY2, "geometry": "trans"}],
             "steps": [{"substrates": ["a"], "products": ["b"], "above": ["heat"]}]}
    report = draw_figure(brief, str(tmp_path / "s.cdxml"), render=False)
    assert report["checks_passed"] is True and not report["warnings"], report["warnings"]
    brief["species"][1]["geometry"] = "cis rac"
    report = draw_figure(brief, str(tmp_path / "again.cdxml"), render=False)
    assert any("same structure" in w for w in report["warnings"])


def test_the_page_builder_draws_a_stereo_tag():
    page = acs_builder.Doc()
    page.add_smiles(SIX.format(5), at=(100, 100))
    fragment = next(ET.fromstring(page.to_cdxml().encode()).iter("fragment"))
    assert metal_stereo.shows_tags(Chem.MolFromSmiles(SIX.format(5)), metal_stereo.read_drawing(fragment))


EDTA = "C1(=O)O[Co-]2345<-N(C1)(CC(=O)O2)CCN->3(CC(=O)O4)CC(=O)O5"
TRIEN = "Cl[Co+]123(Cl)<-NCCN->1CCN->2CCN->3"
SALEN = "Cl[Ti]123(Cl)Oc4ccccc4C=N->1CCN->2=Cc1ccccc1O3"


def hand_of_the_rings(path):
    """Delta or lambda by the pairs of chelate rings without a common donor: a right-handed screw is delta."""
    atoms, joined = donors(path)
    _, corners = octahedron([v for _, v in atoms])
    balance = 0
    for (a, b), (c, d) in itertools.combinations(sorted(joined), 2):
        if len({a, b, c, d}) == 4:
            first, second = corners[b] - corners[a], corners[d] - corners[c]
            second = second if first @ second > 0 else -second
            balance += int(np.sign(round((corners[c] + corners[d] - corners[a] - corners[b]) @ np.cross(first, second), 6)))
    return {-1: "delta", 0: None, 1: "lambda"}[int(np.sign(balance))]


@pytest.mark.parametrize("smiles, geometry, trans, screw", [
    (EDTA, "delta", ["N-O", "N-O", "O-O"], "delta"),
    (EDTA, "lambda", ["N-O", "N-O", "O-O"], "lambda"),
    (TRIEN, "trans", ["Cl-Cl", "N-N", "N-N"], None),
    (SALEN, "trans", ["Cl-Cl", "N-O", "N-O"], None),
    ("Cl[Co]12(Cl)(Cl)<-NCCN->1CCN->2", "fac", ["Cl-N"] * 3, None),
    ("Cl[Co]12(Cl)(Cl)<-NCCN->1CCN->2", "mer", ["Cl-Cl", "Cl-N", "N-N"], None),
    ("[Co+3]1234(<-NCCN->1CCN->2)<-NCCN->3CCN->4", "mer", ["N-N"] * 3, None),
    ("Cl[Co+]123(Cl)<-N4CCCN->1CCN->2CCCN->3CC4", "trans", ["Cl-Cl", "N-N", "N-N"], None),
    (RU_TERPY, "trans-Cl,Cl", ["C-N", "Cl-Cl", "N-N"], None),
])
def test_ligands_with_three_or_more_donors(tmp_path, smiles, geometry, trans, screw):
    report, warnings = draw(tmp_path, smiles, geometry)
    assert report["checks_passed"] is True and not warnings, report["warnings"]
    assert isomer(tmp_path / "a.cdxml")[0] == trans
    if screw or geometry == "trans":
        assert hand_of_the_rings(tmp_path / "a.cdxml") == screw


def test_two_terpyridines_are_drawn_without_being_asked_for_an_isomer(tmp_path):
    report, warnings = draw(tmp_path, "[Ru+2]1234(<-n5ccccc5-c5cccc(n->15)-c1ccccn->21)<-n1ccccc1-c1cccc(n->31)-c1ccccn->41")
    assert report["checks_passed"] is True and not warnings, report["warnings"]
    assert isomer(tmp_path / "a.cdxml")[0] == ["N-N"] * 3


@pytest.mark.parametrize("name, geometry, trans, screw", [
    ("mer-Ir(ppy)3", "rac", ["C-C", "C-N", "N-N"], None),
    ("fac-Ir(ppy)3", "lambda", ["C-N"] * 3, "lambda"),
    ("\u0394-[Ru(bpy)3]Cl2", None, ["N-N"] * 3, "delta"),
])
def test_the_name_of_a_complex_states_its_isomer(tmp_path, name, geometry, trans, screw):
    entry = {"id": "a", "name": name, **({"geometry": geometry} if geometry else {})}
    report = draw_figure({"kind": "molecule", "species": [entry]}, str(tmp_path / "a.cdxml"), render=False)
    assert report["checks_passed"] is True and not report["warnings"], report
    found = isomer(tmp_path / "a.cdxml")
    assert found[0] == trans and screw in (None, found[1])


def test_a_name_and_a_geometry_that_disagree_are_refused(tmp_path):
    entry = {"id": "a", "name": "fac-Ir(ppy)3", "geometry": "mer"}
    report = draw_figure({"kind": "molecule", "species": [entry]}, str(tmp_path / "a.cdxml"), render=False)
    assert report["ok"] is False and "different isomers" in report["errors"][0]


def test_a_dimer_has_one_key_however_it_is_written():
    dimer = Chem.MolFromSmiles("c1ccc2-c3ccccn3->[Ir]34(-c2c1)(-c1ccccc1-c1ccccn->31)Cl->[Ir]13(-c5ccccc5-c5ccccn->15)"
                               "(-c1ccccc1-c1ccccn->31)Cl->4")
    keys, shuffle = set(), random.Random(3)
    for _ in range(12):
        order = list(range(dimer.GetNumAtoms()))
        shuffle.shuffle(order)
        keys.add(semantic_key(Chem.RenumberAtoms(dimer, order)))
    assert len(keys) == 1


def test_bulky_ligands_make_way_without_bending_their_rings(tmp_path):
    phosphine = "P(c%11ccccc%11)(c%12ccccc%12)"
    smiles = f"N#N->[Mo]12(<-N#N)(<-{phosphine}CCP->1(c3ccccc3)c3ccccc3)<-{phosphine}CCP->2(c1ccccc1)c1ccccc1"
    report, warnings = draw(tmp_path, smiles, "trans")
    assert report["checks_passed"] is True and not warnings, report["warnings"]
    [mol] = read_molecules((tmp_path / "a.cdxml").read_text(encoding="utf-8"))
    places = mol.GetConformer().GetPositions()
    rings = [list(ring) for ring in mol.GetRingInfo().AtomRings() if len(ring) == 6]
    assert len(rings) == 8
    for ring in rings:
        radii = np.linalg.norm(places[ring] - places[ring].mean(axis=0), axis=1)
        assert radii.max() / radii.min() < 1.05

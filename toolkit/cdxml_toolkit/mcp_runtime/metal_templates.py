"""Drawn templates for common metal complexes.

A reagent table stores a complex such as Pd(PPh3)4 as a lone metal atom beside its
ligands, because SMILES has no bond for a phosphine donor or an eta-5 ring. Drawn
that way the metal floats next to loose ligands. Each template here keeps the same
atoms and adds what the drawing needs:

* donor bonds (``P->[Pd]``) written in the template SMILES, so the complex is one
  connected structure, and
* eta-n attachments (``hapto``): a ChemDraw multi-attachment node at the centre of
  the ring, bonded to the metal, for sandwich ligands such as cyclopentadienyl.

A species is matched to a template by name or by structure (with or without its donor
bonds). Any other complex of one d-block metal and one or two cyclopentadienyl or arene
rings gets the same eta-n drawing without a template of its own, and a donor written with a plain
bond (``[Pd]P(...)...``) is read as the donor bond it is. The template structures were assembled from the toolkit's
reagent table entries by adding those bonds; no atom was invented.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import lru_cache

from rdkit import Chem

from ..cdxml_utils import eta_attachment
from ..chemistry_semantics import has_metal_stereo, overfull_donor, read_fragment_element, semantic_key
from ..postconditions import free_ligand, is_carbon_monoxide, is_transition_metal
from ..render.sandwich_layout import sandwich_coordinates

_PPH3 = "P(c1ccccc1)(c1ccccc1)c1ccccc1"
_PCY3 = "P(C4CCCCC4)(C4CCCCC4)C4CCCCC4"  # ring digit 4: it is spliced inside open rings 1-3
_PPH2 = "P(c2ccccc2)(c2ccccc2)"  # opens a chelate on ring bond 1
_PPH2_LAST = "P->1(c1ccccc1)c1ccccc1"


@dataclass(frozen=True)
class MetalTemplate:
    id: str
    names: tuple[str, ...]
    smiles: str  # donor bonds written as dative bonds; eta-n rings left unbonded
    hapto: tuple[tuple[int, tuple[int, ...]], ...] = field(default=())  # (metal atom, ring atoms)
    geometry: str | None = None  # the isomer the name stands for


TEMPLATES: tuple[MetalTemplate, ...] = (
    MetalTemplate(
        "pd_pph3_4", ("Pd(PPh3)4", "tetrakis(triphenylphosphine)palladium",
                      "tetrakis(triphenylphosphine)palladium(0)"),
        f"[Pd](<-{_PPH3})(<-{_PPH3})(<-{_PPH3})<-{_PPH3}",
    ),
    MetalTemplate(
        "wilkinson", ("Wilkinson's catalyst", "RhCl(PPh3)3", "Rh(PPh3)3Cl",
                      "chlorotris(triphenylphosphine)rhodium", "chlorotris(triphenylphosphine)rhodium(I)"),
        f"Cl[Rh](<-{_PPH3})(<-{_PPH3})<-{_PPH3}",
    ),
    MetalTemplate(
        "grubbs_ii", ("Grubbs II", "Grubbs 2nd generation catalyst", "Grubbs second generation catalyst",
                      "Grubbs catalyst 2nd generation"),
        "Cc1cc(C)c(N2CCN(c3c(C)cc(C)cc3C)[C]2=[Ru](Cl)(Cl)(=[CH]c2ccccc2)<-" + _PCY3 + ")c(C)c1",
    ),
    MetalTemplate(
        "ferrocene", ("ferrocene", "Cp2Fe", "FeCp2", "bis(cyclopentadienyl)iron"),
        "[cH-]1cccc1.[Fe+2].[cH-]1cccc1",
        hapto=((5, (0, 1, 2, 3, 4)), (5, (6, 7, 8, 9, 10))),
    ),
    MetalTemplate(
        "pd_dppf_cl2", ("Pd(dppf)Cl2", "PdCl2(dppf)",
                        "[1,1'-bis(diphenylphosphino)ferrocene]dichloropalladium(II)"),
        "[cH-]1cccc1P(c1ccccc1)(c1ccccc1)->[Pd](Cl)(Cl)<-P(c1ccccc1)(c1ccccc1)c1ccc[cH-]1.[Fe+2]",
        hapto=((39, (0, 1, 2, 3, 4)), (39, (34, 35, 36, 37, 38))),
    ),
    MetalTemplate(
        "pd_pph3_2_cl2", ("PdCl2(PPh3)2", "Pd(PPh3)2Cl2", "bis(triphenylphosphine)palladium(II) dichloride",
                          "dichlorobis(triphenylphosphine)palladium(II)"),
        f"Cl[Pd](Cl)(<-{_PPH3})<-{_PPH3}", geometry="trans",
    ),
    MetalTemplate(
        "vaska", ("Vaska's complex", "IrCl(CO)(PPh3)2"),
        f"Cl[Ir](<-[C-]#[O+])(<-{_PPH3})<-{_PPH3}", geometry="trans",
    ),
    MetalTemplate("pd_dppe_cl2", ("PdCl2(dppe)", "Pd(dppe)Cl2"), f"Cl[Pd]1(Cl)<-{_PPH2}CC{_PPH2_LAST}"),
    MetalTemplate("pd_dppp_cl2", ("PdCl2(dppp)", "Pd(dppp)Cl2"), f"Cl[Pd]1(Cl)<-{_PPH2}CCC{_PPH2_LAST}"),
    MetalTemplate("ni_dppe_cl2", ("NiCl2(dppe)", "Ni(dppe)Cl2"), f"Cl[Ni]1(Cl)<-{_PPH2}CC{_PPH2_LAST}"),
    MetalTemplate("ni_dppp_cl2", ("NiCl2(dppp)", "Ni(dppp)Cl2"), f"Cl[Ni]1(Cl)<-{_PPH2}CCC{_PPH2_LAST}"),
    MetalTemplate(
        "peppsi_ipr", ("PEPPSI-IPr", "Pd-PEPPSI-IPr"),
        "CC(C)c1cccc(C(C)C)c1-n1ccn(-c2c(C(C)C)cccc2C(C)C)[c]1=[Pd](Cl)(Cl)<-n1cccc(Cl)c1", geometry="trans",
    ),
    MetalTemplate(
        "hoveyda_grubbs_ii", ("Hoveyda-Grubbs II", "Hoveyda-Grubbs 2nd generation catalyst",
                              "Hoveyda-Grubbs second generation catalyst", "Hoveyda-Grubbs catalyst 2nd generation"),
        "Cc1cc(C)c(N2CCN(c3c(C)cc(C)cc3C)[C]2=[Ru]2(Cl)(Cl)=[CH]c3ccccc3O->2C(C)C)c(C)c1",
    ),
    MetalTemplate(
        "cisplatin", ("cisplatin", "cis-diamminedichloroplatinum(II)", "cis-Pt(NH3)2Cl2"),
        "Cl[Pt](Cl)(<-N)<-N", geometry="cis",
    ),
    MetalTemplate("carboplatin", ("carboplatin",), "O=C1O[Pt](<-N)(<-N)OC(=O)C12CCC2"),
    MetalTemplate("oxaliplatin", ("oxaliplatin",), "O=C1O[Pt]2(OC1=O)<-N[C@@H]1CCCC[C@H]1N->2"),
    MetalTemplate(
        "ir_ppy_3", ("Ir(ppy)3", "fac-Ir(ppy)3", "tris(2-phenylpyridine)iridium", "tris[2-phenylpyridinato-C2,N]iridium(III)"),
        "c1ccc2-c3ccccn3->[Ir]34(-c2c1)(-c1ccccc1-c1ccccn->31)-c1ccccc1-c1ccccn->41", geometry="fac",
    ),
    MetalTemplate(
        "ru_bpy_3_cl2", ("Ru(bpy)3Cl2", "[Ru(bpy)3]Cl2", "tris(bipyridine)ruthenium(II) chloride",
                         "tris(2,2'-bipyridyl)ruthenium(II) chloride"),
        "[Ru+2]123(<-n4ccccc4-c4ccccn->14)(<-n1ccccc1-c1ccccn->21)<-n1ccccc1-c1ccccn->31.[Cl-].[Cl-]",
    ),
)


def _without_dative(mol: Chem.Mol) -> Chem.Mol:
    rw = Chem.RWMol(mol)
    for bond in reversed(list(rw.GetBonds())):
        if bond.GetBondType() == Chem.BondType.DATIVE:
            rw.RemoveBond(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())
    out = rw.GetMol()
    Chem.SanitizeMol(out)
    return out


@lru_cache(maxsize=None)
def _keys() -> dict[str, MetalTemplate]:
    """Structure keys (connected and loose form) of every template."""
    keys: dict[str, MetalTemplate] = {}
    for template in TEMPLATES:
        mol = Chem.MolFromSmiles(template.smiles)
        keys[semantic_key(mol)] = template
        keys[semantic_key(_without_dative(mol))] = template
    return keys


def _with_bonds(mol: Chem.Mol, changed: dict[int, tuple[int, int, Chem.BondType]]) -> Chem.RWMol:
    """A copy of ``mol`` with some bonds retyped or turned round (bond index -> begin, end, type).

    Every bond keeps its place in the order: a chiral tag refers to that order, so a bond taken
    out and added again at the end can invert a stereocentre.
    """
    out = Chem.RWMol()
    for atom in mol.GetAtoms():
        out.AddAtom(atom)
    for bond in mol.GetBonds():
        begin, end, kind = changed.get(bond.GetIdx(), (bond.GetBeginAtomIdx(), bond.GetEndAtomIdx(), bond.GetBondType()))
        new = out.GetBondWithIdx(out.AddBond(begin, end, kind) - 1)
        new.SetIsAromatic(bond.GetIsAromatic())
    for bond in mol.GetBonds():
        if bond.GetStereo() not in (Chem.BondStereo.STEREONONE, Chem.BondStereo.STEREOANY):
            new = out.GetBondWithIdx(bond.GetIdx())
            new.SetStereoAtoms(*bond.GetStereoAtoms())
            new.SetStereo(bond.GetStereo())
    return out


def donor_bonds(smiles: str) -> str:
    """``smiles`` with plain metal-ligand bonds that overfill a neutral donor written as donor bonds.

    ``[Pd]P(Ph)(Ph)Ph`` is how such a complex is often typed, but SMILES rules read it as a
    five-valent phosphorus carrying a hydrogen. A terminal carbonyl typed ``M=C=O`` becomes
    ``M<-[C-]#[O+]`` for the same reason. Returned unchanged when nothing applies.
    """
    mol = Chem.MolFromSmiles(smiles, sanitize=False)
    if mol is None:
        return smiles
    mol.UpdatePropertyCache(strict=False)
    Chem.FastFindRings(mol)
    # E/Z as atoms, not as "/" marks: a mark may sit on the very bond that is rewritten.
    Chem.SetBondStereoFromDirections(mol)
    changed: dict[int, tuple[int, int, Chem.BondType]] = {}
    charges: dict[int, int] = {}
    for atom in mol.GetAtoms():
        metals = [b for b in atom.GetBonds() if is_transition_metal(b.GetOtherAtom(atom))]
        if len(metals) != 1:
            continue
        bond, metal = metals[0], metals[0].GetOtherAtomIdx(atom.GetIdx())
        oxygen = _carbonyl_oxygen(atom, bond)
        if oxygen is not None:
            changed[bond.GetIdx()] = (atom.GetIdx(), metal, Chem.BondType.DATIVE)
            changed[mol.GetBondBetweenAtoms(atom.GetIdx(), oxygen).GetIdx()] = (atom.GetIdx(), oxygen, Chem.BondType.TRIPLE)
            charges.update({atom.GetIdx(): -1, oxygen: 1})
            continue
        # A pyridine nitrogen has no valence left for a plain bond; pyrrole's (five-ring) may have one.
        pyridine = atom.GetAtomicNum() == 7 and atom.GetIsAromatic() and atom.IsInRingSize(6) and atom.GetDegree() == 3
        overfull = overfull_donor(atom.GetAtomicNum(), 0, atom.GetValence(Chem.ValenceType.EXPLICIT))
        if not atom.GetFormalCharge() and (pyridine or overfull) and bond.GetBondType() == Chem.BondType.SINGLE:
            changed[bond.GetIdx()] = (atom.GetIdx(), metal, Chem.BondType.DATIVE)
    if not changed:
        return smiles
    try:
        out = _with_bonds(mol, changed).GetMol()
        for index, charge in charges.items():
            atom = out.GetAtomWithIdx(index)
            atom.SetFormalCharge(charge)
            atom.SetNoImplicit(True)
        Chem.SanitizeMol(out)
        Chem.SetDoubleBondNeighborDirections(out)
        return Chem.MolToSmiles(out, canonical=False)  # atom numbers in a brief follow the written order
    except Exception:
        return smiles


def _carbonyl_oxygen(carbon: Chem.Atom, to_metal: Chem.Bond) -> int | None:
    """The oxygen of a terminal carbonyl whose metal bond is typed ``M=C=O`` or ``M[C-]#[O+]``."""
    if carbon.GetAtomicNum() != 6 or carbon.GetDegree() != 2:
        return None
    other = next(b for b in carbon.GetBonds() if b.GetIdx() != to_metal.GetIdx())
    oxygen = other.GetOtherAtom(carbon)
    typed = (to_metal.GetBondType(), other.GetBondType(), carbon.GetFormalCharge(), oxygen.GetFormalCharge())
    kinds = Chem.BondType
    if (oxygen.GetAtomicNum() == 8 and oxygen.GetDegree() == 1
            and typed in ((kinds.DOUBLE, kinds.DOUBLE, 0, 0), (kinds.SINGLE, kinds.TRIPLE, -1, 1))):
        return oxygen.GetIdx()
    return None


def _cp_rings(mol: Chem.Mol) -> list[tuple[int, ...]]:
    """Cyclopentadienyl rings: five carbons sharing one negative charge, not bonded to a metal."""
    rings = []
    for ring in mol.GetRingInfo().AtomRings():
        atoms = [mol.GetAtomWithIdx(i) for i in ring]
        if (len(ring) == 5 and all(a.GetAtomicNum() == 6 and a.GetIsAromatic() for a in atoms)
                and sum(a.GetFormalCharge() for a in atoms) == -1
                and not any(is_transition_metal(n) for a in atoms for n in a.GetNeighbors())):
            rings.append(tuple(ring))
    return rings


def _arene_rings(mol: Chem.Mol) -> list[tuple[int, ...]]:
    """The benzene ring of every separate arene hydrocarbon that has exactly one."""
    rings = []
    for piece in Chem.GetMolFrags(mol):
        own = [ring for ring in mol.GetRingInfo().AtomRings() if ring[0] in piece]
        if (len(own) == 1 and len(own[0]) == 6
                and all(a.GetAtomicNum() == 6 and not a.GetFormalCharge() for a in map(mol.GetAtomWithIdx, piece))
                and all(mol.GetAtomWithIdx(i).GetIsAromatic() for i in own[0])):
            rings.append(tuple(own[0]))
    return rings


def _valence_electrons(metal: Chem.Atom, rings: int) -> float:
    """The metal's electron count with ``rings`` eta-5 or eta-6 rings (6 electrons each) on it."""
    first = next(first for first in (71, 57, 39, 21) if metal.GetAtomicNum() >= first)
    group = metal.GetAtomicNum() - first + 3
    shared = sum(2 if b.GetBondType() == Chem.BondType.DATIVE else b.GetBondTypeAsDouble() for b in metal.GetBonds())
    return group - metal.GetFormalCharge() + shared + metal.GetTotalNumHs() + 6 * rings


def _bound_ligands(mol: Chem.Mol, metal: Chem.Atom, anionic_rings: int, rings: int) -> Chem.Mol | None:
    """``mol`` with the loose halides, hydrides, alkyls and CO of the complex bonded to its metal, or None.

    A loose anion is a ligand when the metal has the charge and the room for it in its
    18-electron shell (Ti4+ of Cp2TiCl2), and a counter-ion otherwise (Co3+ of cobaltocenium chloride).
    """
    anions, carbonyls = [], []
    for piece in Chem.GetMolFrags(mol):
        atoms = [mol.GetAtomWithIdx(i) for i in piece]
        charged = [a for a in atoms if a.GetFormalCharge()]
        if len(piece) == 2 and any(is_carbon_monoxide(a) for a in atoms):
            carbonyls.append(next(a.GetIdx() for a in atoms if is_carbon_monoxide(a)))
        elif (len(charged) == 1 and charged[0].GetFormalCharge() == -1 and not charged[0].GetIsAromatic()
              and (len(piece) == 1 or charged[0].GetAtomicNum() == 6)):
            anions.append(charged[0].GetIdx())
    room = 18 - _valence_electrons(metal, rings)
    if len(anions) > metal.GetFormalCharge() - anionic_rings or 2 * (len(anions) + len(carbonyls)) > room:
        anions = []
    if not anions and (not carbonyls or 2 * len(carbonyls) > room):
        return None
    out = Chem.RWMol(mol)
    centre = out.GetAtomWithIdx(metal.GetIdx())
    centre.SetNoImplicit(True)
    hydrides = []
    for i in anions:
        atom = out.GetAtomWithIdx(i)
        centre.SetFormalCharge(centre.GetFormalCharge() - 1)
        if atom.GetAtomicNum() == 1:
            centre.SetNumExplicitHs(centre.GetNumExplicitHs() + 1)
            hydrides.append(i)
        else:
            atom.SetFormalCharge(0)
            out.AddBond(metal.GetIdx(), i, Chem.BondType.SINGLE)
    for i in carbonyls:
        out.GetAtomWithIdx(i).SetFormalCharge(-1)
        out.GetAtomWithIdx(i).GetNeighbors()[0].SetFormalCharge(1)
        out.GetAtomWithIdx(i).GetBonds()[0].SetBondType(Chem.BondType.TRIPLE)
        out.AddBond(i, metal.GetIdx(), Chem.BondType.DATIVE)
    for i in sorted(hydrides, reverse=True):
        out.RemoveAtom(i)
    Chem.SanitizeMol(out)
    return out.GetMol()


@lru_cache(maxsize=256)
def _sandwich(smiles: str) -> MetalTemplate | None:
    """An eta-n drawing of one d-block metal with one or two Cp or arene rings, else None."""
    mol = Chem.MolFromSmiles(smiles)
    cp = _cp_rings(mol)
    rings = cp + _arene_rings(mol)
    metals = [a for a in mol.GetAtoms() if is_transition_metal(a)]
    ions = [a for a in metals if a.GetFormalCharge() >= len(cp)]
    if len(rings) not in (1, 2) or len(ions) != 1 or (len(rings) > len(cp) and len(metals) > 1):
        return None
    try:
        bound = _bound_ligands(mol, ions[0], len(cp), len(rings))
        if bound is not None:
            return _sandwich(Chem.MolToSmiles(bound, canonical=False))
        if len(rings) > len(cp) and _valence_electrons(ions[0], len(rings)) not in (16, 18):
            return None  # an arene beside a metal it would not bind to
        held = {i for ring in rings for i in ring}
        if any(not held & set(piece) and free_ligand(part) for piece, part in
               zip(Chem.GetMolFrags(mol), Chem.GetMolFrags(mol, asMols=True, sanitizeFrags=False))):
            return None  # other ligands of the metal are still loose
        template = MetalTemplate("sandwich", (), smiles, hapto=tuple((ions[0].GetIdx(), ring) for ring in rings))
        template_molecule(template)
    except (ValueError, Chem.AtomValenceException):
        return None  # bridged some other way: drawn from its SMILES as before
    return template


def _norm(name: str) -> str:
    return "".join(str(name).lower().replace("’", "'").split())


_ISOMER = re.compile(r"\s*\(?(cis|trans|fac|mer|delta|lambda|rac|\u0394|\u039b)\)?[-\s]+(?=\S)", re.IGNORECASE)


def isomer_in_name(name: str | None) -> tuple[str, str]:
    """The isomer that a complex's name starts with, as a ``geometry``, and the rest (fac-Ir(ppy)3: fac, Ir(ppy)3)."""
    terms, rest = [], str(name or "")
    while found := _ISOMER.match(rest):
        terms.append(found[1])
        rest = rest[found.end():]
    return " ".join(terms), rest


def find_template(name: str | None = None, smiles: str | None = None) -> MetalTemplate | None:
    """The template a species name or SMILES describes, else None."""
    for wanted in dict.fromkeys((_norm(name), _norm(isomer_in_name(name)[1]))) if name else ():
        for template in TEMPLATES:
            if wanted in {_norm(n) for n in template.names}:
                return template
    if smiles:
        mol = Chem.MolFromSmiles(smiles)
        if mol is not None:
            return _keys().get(semantic_key(mol)) or _sandwich(smiles)
    return None


def template_to_draw(smiles: str) -> MetalTemplate | None:
    """The template to draw instead of ``smiles``; None when it states an isomer that a template would lose."""
    template = find_template(smiles=smiles)
    tagged = template is not None and not template.hapto and has_metal_stereo(Chem.MolFromSmiles(smiles))
    return None if tagged else template


_BOND_ORDERS = {"2": Chem.BondType.DOUBLE, "3": Chem.BondType.TRIPLE, "dative": Chem.BondType.DATIVE}


def fragment_graph(fragment: ET.Element) -> Chem.Mol:
    """The drawn connectivity of a fragment, eta-n attachments counted as bonds to every ring atom.

    Element, charge and bond order come from the file; an eta-n attachment is drawn as single bonds.
    """
    rw = Chem.RWMol()
    index: dict[str, int] = {}
    attach: dict[str, list[str]] = {}
    for node in fragment.findall("n"):
        if node.get("NodeType") == "MultiAttachment":
            attach[node.get("id", "")] = (node.get("Attachments") or "").split()
            continue
        atom = Chem.Atom(int(node.get("Element") or 6))
        atom.SetFormalCharge(int(node.get("Charge") or 0))
        if node.get("NumHydrogens") is not None:
            atom.SetNumExplicitHs(int(node.get("NumHydrogens")))
        atom.SetNoImplicit(node.get("NumHydrogens") is not None)
        index[node.get("id", "")] = rw.AddAtom(atom)
    for bond in fragment.findall("b"):
        begin, end = bond.get("B", ""), bond.get("E", "")
        ends = [[begin], [end]]
        for k, ref in enumerate((begin, end)):
            if ref in attach:
                ends[k] = attach[ref]
        for a in ends[0]:
            for b in ends[1]:
                if a in index and b in index and rw.GetBondBetweenAtoms(index[a], index[b]) is None:
                    rw.AddBond(index[a], index[b], _BOND_ORDERS.get(bond.get("Order", "1"), Chem.BondType.SINGLE)
                               if len(ends[0]) == len(ends[1]) == 1 else Chem.BondType.SINGLE)
    rw.UpdatePropertyCache(strict=False)
    return rw.GetMol()


def hapto_rings(smiles: str) -> tuple:
    """The eta-n rings of a structure that is drawn from a template, as (metal, ring atoms) pairs."""
    template = find_template(smiles=smiles)
    return template.hapto if template is not None and template.smiles == smiles else ()


def template_molecule(template: MetalTemplate) -> Chem.Mol:
    """An eta-n template's molecule with the 2D coordinates it is drawn at."""
    mol = Chem.MolFromSmiles(template.smiles)
    sandwich_coordinates(mol, template.hapto)
    return mol


def hapto_fragment(template: MetalTemplate, center_x: float, center_y: float, first_id: int) -> ET.Element:
    """A CDXML fragment of an eta-n template centred on the given point, ids from ``first_id``."""
    from ..render import renderer

    atoms, bonds = renderer._mol_fragment_data(template_molecule(template), center_x, center_y, renderer._BOND_UNIT,
                                              part_ions=False)
    ids = renderer._IDGen(first_id)
    xml, atom_map, _ = renderer._build_fragment(atoms, bonds, ids)
    fragment = ET.fromstring(xml)
    by_index = {a["index"]: a for a in atoms}
    for metal, ring in template.hapto:
        fragment.extend(eta_attachment(
            ids.next(), ids.next(), [(atom_map[k + 1], by_index[k + 1]["x"], by_index[k + 1]["y"]) for k in ring],
            atom_map[metal + 1]))
    return fragment


def apply_hapto_templates(cdxml: str, templates: dict[str, MetalTemplate]) -> str:
    """Replace each drawn fragment whose structure is an eta-n template by the template drawing.

    ``templates`` maps a structure key (of the SMILES the renderer drew) to its template.
    """
    if not templates:
        return cdxml
    text = str(cdxml)
    head, sep, body = text.partition("?>") if text.lstrip().startswith("<?xml") else ("", "", text)
    root = ET.fromstring(body)
    used = [int(v) for el in root.iter() for v in [el.get("id")] if v and v.isdigit()]
    next_id = max(used, default=0) + 1
    changed = False
    for page in root.iter("page"):
        for k, fragment in enumerate(list(page)):
            if fragment.tag != "fragment":
                continue
            try:
                mols = read_fragment_element(fragment)
            except Exception:
                continue
            if len(mols) != 1:
                continue
            template = templates.get(semantic_key(mols[0]))
            if template is None or not template.hapto:
                continue
            pts = [tuple(map(float, n.get("p", "0 0").split()[:2])) for n in fragment.findall("n")]
            cx = (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2
            cy = (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2
            new = hapto_fragment(template, cx, cy, next_id)
            next_id = max(int(v) for el in new.iter() for v in [el.get("id")] if v and v.isdigit()) + 1
            new.set("id", fragment.get("id", new.get("id")))
            page.remove(fragment)
            page.insert(k, new)
            changed = True
    if not changed:
        return cdxml
    out = (head + sep if sep else "") + ("\n" if sep else "") + ET.tostring(root, encoding="unicode")
    from ..render import renderer

    wrapped = renderer._ValidatedCDXML(out)
    wrapped.chemistry_validation = getattr(cdxml, "chemistry_validation", None)
    return wrapped

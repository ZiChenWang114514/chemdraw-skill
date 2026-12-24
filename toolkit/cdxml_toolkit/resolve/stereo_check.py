"""Check the stereochemistry a name converter returns before it is trusted.

ChemDraw's name conversion reads a systematic name by rule, but looks a trivial
name up in its own dictionary.  Some dictionary entries lack stereochemistry
((-)-menthol, cocaine), some carry the wrong one (quinine, simvastatin) and some
are a salt of the compound asked for.  A name that does not spell its
stereochemistry out is therefore compared with PubChem; when that is not
possible the result says that nobody checked it.  A racemate is never narrowed to
one of its enantiomers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import product
from typing import Callable, Optional

from rdkit import Chem

from .. import ligand_stereo
from ..chemistry_semantics import ATROPISOMERS, mol_from_smiles, stereo_smiles
from .name_check import plain, structure_composition
from .reagent_quality import fixed_bridgeheads, is_neutral_nitrogen

CONFIRMED = "confirmed"      # the name spells the stereochemistry out, or two sources agree
COMPLETED = "completed"      # the converter left stereocentres open; PubChem's structure is used
CONFLICT = "conflict"        # two sources give different structures
UNVERIFIED = "unverified"    # one source only
MISSING = "missing"          # the name asks for one stereoisomer; the structure does not show it

# Statuses that leave the identity of the compound open.
UNRESOLVED = frozenset({CONFLICT, MISSING})

_SIGN = re.compile(r"\([+-]\)")
_DL_PREFIX = re.compile(r"(?:^|-)([DL])-(?=[A-Za-z])")
_CIS_TRANS = re.compile(r"(?<![A-Za-z])(cis|trans)-", re.I)
_DESCRIPTORS = re.compile(r"\(((?:\d+[a-z]*'*)?[RSEZ](?:\s*,\s*(?:\d+[a-z]*'*)?[RSEZ])*)\)", re.I)
# (Ra), (R_a), (aS), (S,Rp): an axis marked as such; (M) and (P) in front of a name are helicities.
_AXIAL = re.compile(r"(?<=[(,])\s*(?:a([RS])|([RS])_?a)\s*(?=[,)])")
_HELICITY = re.compile(r"^\(([MP])\)(?=-)")
_LEADING = re.compile(r"^(?:\([^()]*\)-)*\((?:[RSEZ](?:,\s*[RSEZ])*)\)-(?:\([+-]\)-)?(?=\S)")
_RACEMATE = re.compile(r"^rac-|(?<![A-Za-z])racem(?:ic|ate)\b|(?<![A-Za-z])(?:DL|dl)-(?=[A-Za-z])|"
                       r"\((?:\u00b1|\+/-|\+-|rac)\)|\((?:\d+[a-z]*)?RS(?:\s*,\s*(?:\d+[a-z]*)?(?:RS|SR))*\)")
_BOTH = re.compile(r"\((?:R,\s*S|S,\s*R)\)")
# "1-phenylethanol", "17b-estradiol": a locant makes the name a systematic one, read by rule.
_LOCANT = re.compile(r"(?<![A-Za-z\d])\d+[a-z]?'*(?:,\d+[a-z]?'*)*-")


def _letters(name: str) -> list[str]:
    """The descriptors R, S, E and Z in the name one by one; an axis that is M is R, one that is P is S."""
    name = _AXIAL.sub(lambda m: m.group(1) or m.group(2), name)
    name = _HELICITY.sub(lambda m: "(R)" if m.group(1) == "M" else "(S)", name)
    return [part.strip()[-1].upper() for m in _DESCRIPTORS.finditer(name) for part in m.group(1).split(",")]


def _stated(name: str) -> tuple[int, int]:
    """(R/S, E/Z) descriptors in the name, counted one by one."""
    letters = _letters(name)
    return sum(c in "RS" for c in letters), sum(c in "EZ" for c in letters)


def has_descriptors(name: str) -> bool:
    """True for (R), (2S,3R), (E), ...: stereochemistry a converter reads by rule."""
    return any(_stated(plain(name)))


def names_one_stereoisomer(name: str) -> bool:
    """True when the name asks for a single stereoisomer by descriptor, sign, cis/trans or D/L prefix."""
    name = plain(name)
    return has_descriptors(name) or any(p.search(name) for p in (_SIGN, _DL_PREFIX, _CIS_TRANS))


@dataclass(frozen=True)
class _Elements:
    """Stereo elements of a structure, inverting amines and cage bridgeheads apart; an axis counts as a centre."""

    centres: int        # assigned
    fixed: int          # assigned although an amine or a cage bridgehead
    bonds: int          # assigned double bonds
    open_centres: int
    open_bonds: int

    @property
    def assigned(self) -> int:
        return self.centres + self.bonds

    @property
    def open(self) -> int:
        return self.open_centres + self.open_bonds


def _elements(mol) -> _Elements:
    fixed = fixed_bridgeheads(mol)
    counts = dict(centres=0, fixed=0, bonds=0, open_centres=0, open_bonds=0)
    for item in Chem.FindPotentialStereo(mol):
        known = item.specified != Chem.StereoSpecified.Unspecified
        if item.type == Chem.StereoType.Atom_Tetrahedral:
            if item.centeredOn in fixed or is_neutral_nitrogen(mol.GetAtomWithIdx(item.centeredOn)):
                counts["fixed"] += known
            else:
                counts["centres" if known else "open_centres"] += 1
        elif item.type == Chem.StereoType.Bond_Double:
            if ligand_stereo.chain_holders(mol.GetBondWithIdx(item.centeredOn)):
                continue  # the geometry belongs to the whole cumulated chain
            counts["bonds" if known else "open_bonds"] += 1
        else:  # a stereogenic axis or a metal centre
            counts["centres" if known else "open_centres"] += 1
    for element, _ in ligand_stereo.marked(mol):
        counts["bonds" if element.kind == ligand_stereo.PLANE else "centres"] += 1
    return _Elements(**counts)


def _labels(mol) -> list[str]:
    """R, S, E and Z of every assigned element that a name states, in alphabetical order."""
    from rdkit.Chem import rdCIPLabeler

    mol = Chem.Mol(mol)
    rdCIPLabeler.AssignCIPLabels(mol)
    found = [a.GetProp("_CIPCode") for a in mol.GetAtoms() if a.HasProp("_CIPCode") and not is_neutral_nitrogen(a)]
    found += [{"M": "R", "P": "S"}.get(b.GetProp("_CIPCode"), b.GetProp("_CIPCode"))
              for b in mol.GetBonds() if b.HasProp("_CIPCode")]
    return sorted([*map(str.upper, found), *(label or "?" for _, label in ligand_stereo.descriptors(mol))])


def _comparable(smiles: str):
    """The molecule with neutral charges and without inverting amine centres, or None."""
    from rdkit import rdBase
    from rdkit.Chem.MolStandardize import rdMolStandardize

    mol = mol_from_smiles(smiles)
    if mol is None:
        return None
    with rdBase.BlockLogs():
        mol = rdMolStandardize.Uncharger().uncharge(mol)
    for atom in mol.GetAtoms():
        if is_neutral_nitrogen(atom):
            atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    return mol_from_smiles(stereo_smiles(mol))


def compare(ours: str, theirs: str) -> str:
    """same, tautomer, ring_chain, theirs_complete, ours_complete (one leaves stereo open), stereo or structure."""
    a, b = _comparable(ours), _comparable(theirs)
    return "structure" if a is None or b is None else _compare(a, b)


def _tautomer_key(mol) -> str:
    from rdkit import rdBase
    from rdkit.Chem.MolStandardize import rdMolStandardize

    with rdBase.BlockLogs():
        return Chem.MolToSmiles(rdMolStandardize.TautomerEnumerator().Canonicalize(mol))


def _opens_a_ring(ours, theirs) -> bool:
    """True for the chain and the ring form of one hydroxy aldehyde or ketone (a sugar)."""
    chain, ring = sorted((ours, theirs), key=lambda m: m.GetRingInfo().NumRings())
    carbonyl = Chem.MolFromSmarts("[CX3;$([CX3][#6]);!$(C(=O)[!#6;!#1])]=O")
    hemiacetal = Chem.MolFromSmarts("[OX2H][CX4;R][OX2;R]")
    return (ring.GetRingInfo().NumRings() == chain.GetRingInfo().NumRings() + 1
            and chain.HasSubstructMatch(carbonyl) and ring.HasSubstructMatch(hemiacetal))


def _compare(ours, theirs) -> str:
    if stereo_smiles(ours) == stereo_smiles(theirs):
        return "same"
    if Chem.MolToSmiles(ours, isomericSmiles=False) != Chem.MolToSmiles(theirs, isomericSmiles=False):
        if structure_composition(ours) == structure_composition(theirs):
            if _opens_a_ring(ours, theirs):
                return "ring_chain"
            if max(ours.GetNumHeavyAtoms(), theirs.GetNumHeavyAtoms()) <= 60 and _tautomer_key(ours) == _tautomer_key(theirs):
                return "tautomer"
        return "structure"
    if _completes(theirs, ours):
        return "theirs_complete"
    if _completes(ours, theirs):
        return "ours_complete"
    return "stereo"


def _completes(full, partial) -> bool:
    """Whether ``full`` is ``partial`` with more of its stereo elements assigned."""
    axes = _axes(full)
    if len(axes) > MAX_AXES or len(axes) < len(_axes(partial)):
        return False
    if not axes:
        return full.HasSubstructMatch(partial, useChirality=True)
    for kept in product((True, False), repeat=len(axes)):
        trial = Chem.Mol(full)
        for axis, keep in zip(axes, kept):
            if not keep:
                _set_axis(trial, axis, 0)
        # The axes must be the same ones; what is left of the centres is compared by substructure.
        if _axis_key(trial) == _axis_key(partial) and trial.HasSubstructMatch(partial, useChirality=True):
            return True
    return False


# --- axes: biaryls, allenes, cumulenes and spiro atoms ----------------------------------------------------

MAX_AXES = 4  # every combination is tried


def _axes(mol) -> list:
    """The assigned axes of ``mol``: index of an atropisomeric bond, or a ``ligand_stereo.Element``."""
    return [*(b.GetIdx() for b in mol.GetBonds() if b.GetStereo() in ATROPISOMERS),
            *(element for element, _ in ligand_stereo.marked(mol))]


def _set_axis(mol, axis, sign: int) -> None:
    """Give an axis of :func:`_axes` or :func:`open_axes` one of its two configurations, or none for 0."""
    if isinstance(axis, ligand_stereo.Element):
        ligand_stereo.mark(mol, axis, sign) if sign else ligand_stereo.clear(mol, axis)
    else:
        mol.GetBondWithIdx(axis).SetStereo(ATROPISOMERS[sign > 0] if sign else Chem.BondStereo.STEREONONE)


def _axis_key(mol) -> str:
    """The structure with its axes and without its other stereo elements."""
    mol = Chem.Mol(mol)
    for atom in mol.GetAtoms():
        atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    for bond in mol.GetBonds():
        if bond.GetStereo() not in ATROPISOMERS:
            bond.SetStereo(Chem.BondStereo.STEREONONE)
    return stereo_smiles(mol)


def open_axes(mol) -> list:
    """The axes of ``mol`` that have two configurations and state none.

    A biaryl axis counts when at least three of the four ortho positions carry a substituent or a fused ring,
    so that it does not turn at room temperature.
    """
    def hindered(ends) -> bool:
        ortho = [near for end, far in (ends, ends[::-1]) for near in end.GetNeighbors() if near.GetIdx() != far.GetIdx()]
        return sum(atom.GetDegree() == 3 for atom in ortho) >= 3

    ranks = list(Chem.CanonicalRankAtoms(mol, breakTies=False, includeAtomMaps=False))

    def lopsided(end, far) -> bool:
        """Whether the two sides of an aromatic ring differ, unlike those of a 2,4,6-triisopropylphenyl group."""
        return len({ranks[near.GetIdx()] for near in end.GetNeighbors() if near.GetIdx() != far.GetIdx()}) == 2

    found = []
    for bond in mol.GetBonds():
        ends = bond.GetBeginAtom(), bond.GetEndAtom()
        if (bond.GetBondType() != Chem.BondType.SINGLE or bond.IsInRing() or bond.GetStereo() in ATROPISOMERS
                or not all(end.GetIsAromatic() and end.GetDegree() == 3 for end in ends)):
            continue
        if hindered(ends) and lopsided(*ends) and lopsided(*ends[::-1]) and _two_forms(mol, bond.GetIdx()):
            found.append(bond.GetIdx())
    assigned = {i for element, _ in ligand_stereo.marked(mol) for i in element.holders}
    for atom in mol.GetAtoms():
        spiro = atom.GetDegree() == 4 and all(bond.IsInRing() for bond in atom.GetBonds())
        element = ligand_stereo.element_at(mol, atom.GetIdx()) if spiro or atom.GetDegree() < 4 else None
        if (element is None or element.holders[0] != atom.GetIdx() or assigned & set(element.holders)
                or element.biaryl and not hindered([mol.GetAtomWithIdx(i) for i in element.holders])
                or spiro != (element.kind == ligand_stereo.CENTRE)):
            continue
        if ligand_stereo.is_stereogenic(mol, element) and not _ordinary_centre(mol, atom):
            found.append(element)
    return found


def _ordinary_centre(mol, atom) -> bool:
    """A centre RDKit knows by itself, which is counted with the other centres."""
    return any(item.centeredOn == atom.GetIdx() and item.type == Chem.StereoType.Atom_Tetrahedral
               for item in Chem.FindPotentialStereo(mol))


def _two_forms(mol, bond: int) -> bool:
    """Whether the two configurations of a biaryl axis are different molecules."""
    forms = []
    for sign in (1, -1):
        trial = Chem.Mol(mol)
        _set_axis(trial, bond, sign)
        forms.append(stereo_smiles(trial))
    return forms[0] != forms[1]


def without_leading_descriptor(name: str) -> Optional[str]:
    """``BINAP`` of ``(R)-(+)-BINAP``; None for a name that does not begin with its descriptors."""
    name = _HELICITY.sub("(R)", _AXIAL.sub(lambda m: m.group(1) or m.group(2), plain(name)))
    match = _LEADING.match(name)
    return name[match.end():] if match else None


def with_named_axes(name: str, smiles: str) -> Optional[str]:
    """The structure with its open axes set as the descriptors of the name say.

    Name converters and PubChem leave the axis of (R)-BINAP, (S)-SPINOL or an (R)-allene open. Both
    configurations are built and the CIP rules decide which one the name means. None when nothing is
    open, or when the descriptors do not single out one structure.
    """
    letters = _letters(plain(name))
    mol = mol_from_smiles(smiles) if letters else None
    if mol is None or names_a_racemate(name, smiles) or _elements(mol).open:
        return None
    axes = open_axes(mol)
    if not 0 < len(axes) <= MAX_AXES:
        return None
    fits = set()
    for signs in product((1, -1), repeat=len(axes)):
        trial = Chem.Mol(mol)
        for axis, sign in zip(axes, signs):
            _set_axis(trial, axis, sign)
        if _labels(trial) == sorted(letters):
            fits.add(stereo_smiles(trial))
    return fits.pop() if len(fits) == 1 else None


def _finding(status: str, message: str, **more) -> dict:
    return {"status": status, "message": message, **more}


# --- racemates --------------------------------------------------------------------------------------

def names_a_racemate(name: str, smiles: str) -> bool:
    """True for rac-, racemic, DL-, (+/-), (RS), and (R,S) on a compound with one stereocentre."""
    name = plain(name)
    if _RACEMATE.search(name):
        return True
    mol = mol_from_smiles(smiles) if _BOTH.search(name) else None
    if mol is None:
        return False
    found = _elements(mol)
    return found.centres + found.open_centres + len(open_axes(mol)) == 1


def racemate(name: str, smiles: str) -> tuple[str, dict]:
    """The structure with its stereocentres open, as a racemate is drawn, and what that leaves unsaid."""
    mol = mol_from_smiles(smiles)
    found = _elements(mol)
    for atom in mol.GetAtoms():
        atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    for axis in _axes(mol):
        _set_axis(mol, axis, 0)
    flat = stereo_smiles(mol)
    if found.centres + found.open_centres <= 1:
        return flat, _finding(CONFIRMED, "The name is a racemate; its stereocentre is drawn open.")
    return flat, _finding(UNVERIFIED, f"{name!r} is a racemate, so its stereocentres are drawn open; this does not show "
                                      "their relative configuration. Give the SMILES of one enantiomer to show it.")


# --- descriptors that can be read from the structure ---------------------------------------------------

def follows_name(name: str, smiles: str) -> Optional[bool]:
    """Whether the structure has the configuration the name states, where one rule decides it; else None.

    Read are a single R/S or E/Z descriptor on a structure with one such element (an axis and a spiro
    atom are elements like a centre), cis/trans on a double bond with one hydrogen at each end, and D/L on an amino acid.
    """
    name = plain(name)
    mol = mol_from_smiles(smiles)
    if mol is None or names_a_racemate(name, smiles):
        return None
    found = _elements(mol)
    centres, bonds = _stated(name)
    stated, labels = _letters(name), _labels(mol)
    answers = []
    here = [label for label in labels if label in "RS"]
    if centres == 1 and found.centres == 1 and not found.open_centres and len(here) == 1:
        answers.append(here == [c for c in stated if c in "RS"])
    here = [label for label in labels if label in "EZ"]
    if found.bonds == 1 and not found.open_bonds and len(here) == 1:
        cis_trans = _CIS_TRANS.findall(name)
        if bonds == 1:
            answers.append(here == [c for c in stated if c in "EZ"])
        elif len(cis_trans) == 1 and not (found.centres or found.open_centres) and _one_hydrogen_at_each_end(mol):
            answers.append(here == ["Z" if cis_trans[0].lower() == "cis" else "E"])
    series = _DL_PREFIX.findall(name)
    if len(series) == 1:
        backbone = "[NX3,NX4+][C{}H]([#6])C(=O)[O,N]"
        forms = {letter: mol.GetSubstructMatches(Chem.MolFromSmarts(backbone.format(tag)), useChirality=True)
                 for letter, tag in (("L", "@@"), ("D", "@"))}
        if len(forms["L"]) + len(forms["D"]) == 1:
            answers.append(bool(forms[series[0]]))
    return all(answers) if answers else None


def _one_hydrogen_at_each_end(mol) -> bool:
    """Whether the only double bond or cumulated chain with a geometry has one hydrogen at each end."""
    ends = [end for element, _ in ligand_stereo.marked(mol) if element.kind == ligand_stereo.PLANE
            for end in set(element.anchors)]
    ends = ends or [end.GetIdx() for bond in mol.GetBonds() if bond.GetStereo() > Chem.BondStereo.STEREOANY
                    and bond.GetStereo() not in ATROPISOMERS for end in (bond.GetBeginAtom(), bond.GetEndAtom())]
    return all(mol.GetAtomWithIdx(end).GetTotalNumHs() == 1 for end in ends)


# --- findings --------------------------------------------------------------------------------------------

def missing_stereo(name: str, smiles: str) -> Optional[dict]:
    """A finding when the name asks for one stereoisomer and the structure shows less than the name states."""
    name = plain(name)
    mol = mol_from_smiles(smiles)
    if mol is None or not names_one_stereoisomer(name) or names_a_racemate(name, smiles):
        return None
    found = _elements(mol)
    centres, bonds = _stated(name)
    if centres or bonds:
        short = found.centres + found.fixed < centres or found.bonds < bonds
    else:
        # The D/L of a trade name ("L-Selectride") says nothing about the stereocentres of an ionic hydride.
        borohydride = mol.HasSubstructMatch(Chem.MolFromSmarts("[#5-;!H0]"))
        if _DL_PREFIX.search(name) and borohydride and not _SIGN.search(name):
            return None
        anomeric = len(mol.GetSubstructMatches(Chem.MolFromSmarts("[OX2H][CX4;R][OX2;R]")))
        short = not found.assigned or found.open_centres > anomeric
    if not short:
        return None
    return _finding(MISSING, f"{name!r} names one stereoisomer, but the structure found for it does not define "
                             "its stereochemistry. Give the confirmed SMILES." + _axis_hint(mol))


def _axis_hint(mol) -> str:
    """How to write the configuration when the open element is an axis or a spiro atom."""
    axes = open_axes(mol)
    if any(not isinstance(axis, ligand_stereo.Element) for axis in axes):
        return (" An ordinary SMILES cannot state the configuration of a biaryl axis: write it as CXSMILES, e.g. "
                "(R)-BINOL is Oc1ccc2ccccc2c1-c1c(O)ccc2ccccc12 |wD:10.10| (wU is S), and check the axis with "
                "rdkit_workbench inspect (stereo_axes).")
    if any(axis.kind != ligand_stereo.PLANE for axis in axes):
        return (" The configuration of an allene or a spiro atom is written with @ on its central atom, e.g. "
                "CC=[C@]=CC and O=C1CC[C@]2(C1)CCC(=O)C2; check it with rdkit_workbench inspect (ligand_stereo).")
    if axes:
        return " The geometry of a cumulene is written with / and \\ at its ends, e.g. C/C=C=C=C/C."
    return ""


def _still_open(found: _Elements) -> str:
    kinds = [word for word, number in (("stereocentre", found.open_centres), ("double bond", found.open_bonds)) if number]
    return f" The name leaves a {' and a '.join(kinds)} open." if kinds else ""


def _parent(mol) -> str:
    """The largest organic component, neutral and without stereochemistry."""
    from rdkit import rdBase
    from rdkit.Chem.MolStandardize import rdMolStandardize

    with rdBase.BlockLogs():
        parts = [Chem.MolToSmiles(rdMolStandardize.Uncharger().uncharge(part), isomericSmiles=False)
                 for part in Chem.GetMolFrags(mol, asMols=True)]
    return max(parts, key=lambda s: (s.count("C") + s.count("c"), s))


def check(name: str, smiles: str,
          second_source: Optional[Callable[[str], Optional[str]]]) -> tuple[Optional[str], Optional[dict]]:
    """Compare a converter's structure with ``second_source`` (None when it may not be asked).

    Returns ``(replacement, finding)``: the second source's structure when it replaces the
    converter's, else None, and what was found (None when there was nothing to check).
    """
    name = plain(name)
    mol = _comparable(smiles)
    if mol is None or names_a_racemate(name, smiles):
        return None, None
    found = _elements(mol)
    centres, bonds = _stated(name)
    rule = follows_name(name, smiles)
    if rule is not False:
        if (centres or bonds) and found.centres <= centres <= found.centres + found.fixed and found.bonds == bonds:
            return None, _finding(CONFIRMED, "The name states the stereochemistry." + _still_open(found))
        if rule and not found.open and found.assigned == 1:
            return None, _finding(CONFIRMED, "The structure has the configuration the name states.")
    systematic = bool(_LOCANT.search(name))
    if not names_one_stereoisomer(name) and systematic and not found.assigned and "." not in smiles:
        return None, None
    if not (found.assigned or found.open or "." in smiles):
        return None, None

    answer = second_source(name) if second_source else None
    other = _comparable(answer) if answer else None
    if other is None:
        if not (found.assigned or found.open):
            return None, None
        if rule is False:
            return None, _finding(CONFLICT, f"The name converter's structure does not have the configuration {name!r} "
                                            "states. Give the confirmed SMILES.")
        reason = "PubChem gave no structure" if second_source else "PubChem was not asked"
        return None, _finding(UNVERIFIED, f"The stereochemistry of {name!r} comes from the name converter alone "
                                          f"({reason}). Check it against the source.")
    verdict = _compare(mol, other)
    if verdict in ("same", "tautomer"):
        return None, _finding(CONFIRMED, "The name converter and PubChem agree" + (
            "; they write different tautomers." if verdict == "tautomer" else "."))
    if verdict == "structure" and not (found.assigned or found.open) and _parent(mol) == _parent(other):
        return None, None  # the salts are written with different counts or charges; no stereochemistry is at stake
    if verdict == "ring_chain":
        cyclic = other.GetRingInfo().NumRings() > mol.GetRingInfo().NumRings()
        return answer if cyclic else None, _finding(
            UNVERIFIED, f"{name!r} has an open-chain and a cyclic form; the cyclic form is used. "
                        "Give the SMILES if the open-chain form or one anomer is meant.",
            difference="ring_chain", alternative_smiles=smiles if cyclic else answer)
    if verdict == "theirs_complete":
        return answer, _finding(COMPLETED, f"The name converter left stereocentres of {name!r} open; PubChem's "
                                           "structure is used. Check that this stereoisomer is meant.")
    if verdict == "ours_complete":
        return None, _finding(UNVERIFIED, f"PubChem's structure for {name!r} leaves stereocentres open that the "
                                          "name converter sets. Check them against the source.")
    # A salt or a wrong stereoisomer from the dictionary gives way; a name read by rule does not.
    use = (verdict == "stereo" and not systematic) or ("." in smiles and "." not in answer)
    kept, dropped = ("PubChem's structure", smiles) if use else ("the name converter's structure", answer)
    what = "stereochemistry" if verdict == "stereo" else "structures"
    return answer if use else None, _finding(
        CONFLICT, f"The name converter and PubChem give different {what} for {name!r}; {kept} is used, the other is "
                  f"{dropped}. Confirm it against the source or give the SMILES.",
        difference="stereochemistry" if verdict == "stereo" else "structure", alternative_smiles=dropped)

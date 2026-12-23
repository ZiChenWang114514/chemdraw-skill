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
from typing import Callable, Optional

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
_RACEMATE = re.compile(r"^rac-|(?<![A-Za-z])racem(?:ic|ate)\b|(?<![A-Za-z])(?:DL|dl)-(?=[A-Za-z])|"
                       r"\((?:\u00b1|\+/-|\+-|rac)\)|\((?:\d+[a-z]*)?RS(?:\s*,\s*(?:\d+[a-z]*)?(?:RS|SR))*\)")
_BOTH = re.compile(r"\((?:R,\s*S|S,\s*R)\)")
# "1-phenylethanol", "17b-estradiol": a locant makes the name a systematic one, read by rule.
_LOCANT = re.compile(r"(?<![A-Za-z\d])\d+[a-z]?'*(?:,\d+[a-z]?'*)*-")


def _stated(name: str) -> tuple[int, int]:
    """(R/S, E/Z) descriptors in the name, counted one by one."""
    letters = [part.strip()[-1].upper() for m in _DESCRIPTORS.finditer(name) for part in m.group(1).split(",")]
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
    """Stereo elements of a structure, inverting amines and cage bridgeheads apart."""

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
    from rdkit import Chem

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
            counts["bonds" if known else "open_bonds"] += 1
        else:  # a stereogenic axis or a metal centre
            counts["centres" if known else "open_centres"] += 1
    return _Elements(**counts)


def _comparable(smiles: str):
    """The molecule with neutral charges and without inverting amine centres, or None."""
    from rdkit import Chem, rdBase
    from rdkit.Chem.MolStandardize import rdMolStandardize

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    with rdBase.BlockLogs():
        mol = rdMolStandardize.Uncharger().uncharge(mol)
    for atom in mol.GetAtoms():
        if is_neutral_nitrogen(atom):
            atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    return Chem.MolFromSmiles(Chem.MolToSmiles(mol))


def compare(ours: str, theirs: str) -> str:
    """same, tautomer, ring_chain, theirs_complete, ours_complete (one leaves stereo open), stereo or structure."""
    a, b = _comparable(ours), _comparable(theirs)
    return "structure" if a is None or b is None else _compare(a, b)


def _tautomer_key(mol) -> str:
    from rdkit import Chem, rdBase
    from rdkit.Chem.MolStandardize import rdMolStandardize

    with rdBase.BlockLogs():
        return Chem.MolToSmiles(rdMolStandardize.TautomerEnumerator().Canonicalize(mol))


def _opens_a_ring(ours, theirs) -> bool:
    """True for the chain and the ring form of one hydroxy aldehyde or ketone (a sugar)."""
    from rdkit import Chem

    chain, ring = sorted((ours, theirs), key=lambda m: m.GetRingInfo().NumRings())
    carbonyl = Chem.MolFromSmarts("[CX3;$([CX3][#6]);!$(C(=O)[!#6;!#1])]=O")
    hemiacetal = Chem.MolFromSmarts("[OX2H][CX4;R][OX2;R]")
    return (ring.GetRingInfo().NumRings() == chain.GetRingInfo().NumRings() + 1
            and chain.HasSubstructMatch(carbonyl) and ring.HasSubstructMatch(hemiacetal))


def _compare(ours, theirs) -> str:
    from rdkit import Chem

    if Chem.MolToSmiles(ours) == Chem.MolToSmiles(theirs):
        return "same"
    if Chem.MolToSmiles(ours, isomericSmiles=False) != Chem.MolToSmiles(theirs, isomericSmiles=False):
        if structure_composition(ours) == structure_composition(theirs):
            if _opens_a_ring(ours, theirs):
                return "ring_chain"
            if max(ours.GetNumHeavyAtoms(), theirs.GetNumHeavyAtoms()) <= 60 and _tautomer_key(ours) == _tautomer_key(theirs):
                return "tautomer"
        return "structure"
    if theirs.HasSubstructMatch(ours, useChirality=True):
        return "theirs_complete"
    if ours.HasSubstructMatch(theirs, useChirality=True):
        return "ours_complete"
    return "stereo"


def _finding(status: str, message: str, **more) -> dict:
    return {"status": status, "message": message, **more}


# --- racemates --------------------------------------------------------------------------------------

def names_a_racemate(name: str, smiles: str) -> bool:
    """True for rac-, racemic, DL-, (+/-), (RS), and (R,S) on a compound with one stereocentre."""
    from rdkit import Chem

    name = plain(name)
    if _RACEMATE.search(name):
        return True
    mol = Chem.MolFromSmiles(smiles) if _BOTH.search(name) else None
    if mol is None:
        return False
    found = _elements(mol)
    return found.centres + found.open_centres == 1


def racemate(name: str, smiles: str) -> tuple[str, dict]:
    """The structure with its stereocentres open, as a racemate is drawn, and what that leaves unsaid."""
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles)
    found = _elements(mol)
    for atom in mol.GetAtoms():
        atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    flat = Chem.MolToSmiles(mol)
    if found.centres + found.open_centres <= 1:
        return flat, _finding(CONFIRMED, "The name is a racemate; its stereocentre is drawn open.")
    return flat, _finding(UNVERIFIED, f"{name!r} is a racemate, so its stereocentres are drawn open; this does not show "
                                      "their relative configuration. Give the SMILES of one enantiomer to show it.")


# --- descriptors that can be read from the structure ---------------------------------------------------

def follows_name(name: str, smiles: str) -> Optional[bool]:
    """Whether the structure has the configuration the name states, where one rule decides it; else None.

    Read are a single R/S or E/Z descriptor on a structure with one such element, cis/trans on a
    double bond with one hydrogen at each end, and D/L on an amino acid.
    """
    from rdkit import Chem
    from rdkit.Chem import rdCIPLabeler

    name = plain(name)
    mol = Chem.MolFromSmiles(smiles)
    if mol is None or names_a_racemate(name, smiles):
        return None
    found = _elements(mol)
    centres, bonds = _stated(name)
    letters = [part.strip()[-1].upper() for m in _DESCRIPTORS.finditer(name) for part in m.group(1).split(",")]
    answers = []
    rdCIPLabeler.AssignCIPLabels(mol)
    if centres == 1 and found.centres == 1 and not found.open_centres:
        labels = {a.GetProp("_CIPCode") for a in mol.GetAtoms() if a.HasProp("_CIPCode") and not is_neutral_nitrogen(a)}
        if labels in ({"R"}, {"S"}):
            answers.append(labels == {next(c for c in letters if c in "RS")})
    double = [b for b in mol.GetBonds() if b.GetBondType() == Chem.BondType.DOUBLE and b.HasProp("_CIPCode")]
    if found.bonds == 1 and not found.open_bonds and len(double) == 1:
        label = double[0].GetProp("_CIPCode")
        cis_trans = _CIS_TRANS.findall(name)
        if bonds == 1:
            answers.append(label == next(c for c in letters if c in "EZ"))
        elif len(cis_trans) == 1 and not any(centres for centres in (found.centres, found.open_centres)) and all(
                end.GetTotalNumHs() == 1 for end in (double[0].GetBeginAtom(), double[0].GetEndAtom())):
            answers.append(label == ("Z" if cis_trans[0].lower() == "cis" else "E"))
    series = _DL_PREFIX.findall(name)
    if len(series) == 1:
        backbone = "[NX3,NX4+][C{}H]([#6])C(=O)[O,N]"
        forms = {letter: mol.GetSubstructMatches(Chem.MolFromSmarts(backbone.format(tag)), useChirality=True)
                 for letter, tag in (("L", "@@"), ("D", "@"))}
        if len(forms["L"]) + len(forms["D"]) == 1:
            answers.append(bool(forms[series[0]]))
    return all(answers) if answers else None


# --- findings --------------------------------------------------------------------------------------------

_AXIS = "[c;R]!@-[c;R]"


def missing_stereo(name: str, smiles: str) -> Optional[dict]:
    """A finding when the name asks for one stereoisomer and the structure shows less than the name states."""
    from rdkit import Chem

    name = plain(name)
    mol = Chem.MolFromSmiles(smiles)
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
    if not found.centres and not found.open_centres and mol.HasSubstructMatch(Chem.MolFromSmarts(_AXIS)):
        return _finding(MISSING, f"{name!r} is one form of an axially chiral compound, and an ordinary SMILES cannot "
                                 "state the axis. Give the configuration of the source as CXSMILES, e.g. (R)-BINOL is "
                                 "Oc1ccc2ccccc2c1-c1c(O)ccc2ccccc12 |wD:10.10| (wU is S).")
    return _finding(MISSING, f"{name!r} names one stereoisomer, but the structure found for it does not define "
                             "its stereochemistry. Give the confirmed SMILES." + _axis_hint(mol))


def _axis_hint(mol) -> str:
    """How to write the configuration when the open element is a stereo axis or an allene."""
    from rdkit import Chem

    if mol.HasSubstructMatch(Chem.MolFromSmarts("[C]=[C;D2]=[C]")):
        return " The configuration of an allene cannot be drawn from SMILES; add the wedges in ChemDraw."
    biaryl = mol.GetSubstructMatch(Chem.MolFromSmarts("a:a(!:[!#1]):a(-!@a(:a(!:[!#1])):a):a"))
    if not biaryl:
        return ""
    return (" An ordinary SMILES cannot state the configuration of a biaryl axis: write it as CXSMILES, e.g. (R)-BINOL "
            "is Oc1ccc2ccccc2c1-c1c(O)ccc2ccccc12 |wD:10.10| (wU is S), and check the axis with "
            "rdkit_workbench inspect (stereo_axes).")


def _still_open(found: _Elements) -> str:
    kinds = [word for word, number in (("stereocentre", found.open_centres), ("double bond", found.open_bonds)) if number]
    return f" The name leaves a {' and a '.join(kinds)} open." if kinds else ""


def _parent(mol) -> str:
    """The largest organic component, neutral and without stereochemistry."""
    from rdkit import Chem, rdBase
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

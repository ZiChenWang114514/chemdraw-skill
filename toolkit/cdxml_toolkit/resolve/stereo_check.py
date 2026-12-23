"""Check the stereochemistry a name converter returns before it is trusted.

ChemDraw's name conversion reads a systematic name by rule, but looks a trivial
name up in its own dictionary.  Some dictionary entries lack stereochemistry
((-)-menthol, cocaine), some carry the wrong one (quinine, simvastatin) and some
are a salt of the compound asked for.  A name that does not spell its
stereochemistry out is therefore compared with PubChem; when that is not
possible the result says that nobody checked it.
"""
from __future__ import annotations

import re
from typing import Callable, Optional

from .reagent_quality import _CIP, is_neutral_nitrogen, unspecified_stereocentres

CONFIRMED = "confirmed"      # the name spells the stereochemistry out, or two sources agree
COMPLETED = "completed"      # the converter left stereocentres open; PubChem's structure is used
CONFLICT = "conflict"        # two sources give different structures
UNVERIFIED = "unverified"    # one source only
MISSING = "missing"          # the name asks for one stereoisomer; the structure does not show it

# Statuses that leave the identity of the compound open.
UNRESOLVED = frozenset({CONFLICT, MISSING})

_SIGN = re.compile(r"\([+-]\)")
_DL_PREFIX = re.compile(r"^[DL]-(?=[A-Za-z])")
# "1-phenylethanol", "17b-estradiol": a locant makes the name a systematic one, read by rule.
_LOCANT = re.compile(r"(?<![A-Za-z\d])\d+[a-z]?'*(?:,\d+[a-z]?'*)*-")


def _plain(name: str) -> str:
    return name.replace("\u2212", "-").replace("\u2013", "-")


def has_descriptors(name: str) -> bool:
    """True for (R), (2S,3R), (E), ...: stereochemistry a converter reads by rule."""
    return any(not _SIGN.fullmatch(m.group(0)) for m in _CIP.finditer(_plain(name).lower()))


def names_one_stereoisomer(name: str) -> bool:
    """True when the name asks for a single stereoisomer by descriptor, sign or D/L prefix."""
    name = _plain(name)
    return has_descriptors(name) or bool(_SIGN.search(name) or _DL_PREFIX.match(name))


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


def _open_elements(mol) -> tuple[int, int]:
    """(assigned, unassigned) stereocentres and double bonds."""
    from rdkit import Chem

    info = [item for item in Chem.FindPotentialStereo(mol)
            if item.type != Chem.StereoType.Atom_Tetrahedral
            or not is_neutral_nitrogen(mol.GetAtomWithIdx(item.centeredOn))]
    open_ = sum(1 for item in info if item.specified == Chem.StereoSpecified.Unspecified)
    return len(info) - open_, open_


def compare(ours: str, theirs: str) -> str:
    """same, theirs_complete, ours_complete (one leaves stereo open), stereo or structure."""
    a, b = _comparable(ours), _comparable(theirs)
    return "structure" if a is None or b is None else _compare(a, b)


def _compare(ours, theirs) -> str:
    from rdkit import Chem

    if Chem.MolToSmiles(ours) == Chem.MolToSmiles(theirs):
        return "same"
    if Chem.MolToSmiles(ours, isomericSmiles=False) != Chem.MolToSmiles(theirs, isomericSmiles=False):
        return "structure"
    if theirs.HasSubstructMatch(ours, useChirality=True):
        return "theirs_complete"
    if ours.HasSubstructMatch(theirs, useChirality=True):
        return "ours_complete"
    return "stereo"


def _finding(status: str, message: str) -> dict:
    return {"status": status, "message": message}


def missing_stereo(name: str, smiles: str) -> Optional[dict]:
    """A finding when the name asks for one stereoisomer and the structure leaves it open."""
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles)
    if mol is None or not names_one_stereoisomer(name):
        return None
    assigned, _ = _open_elements(mol)
    if assigned and not unspecified_stereocentres(mol):
        return None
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


def check(name: str, smiles: str, second_source: Optional[Callable[[str], Optional[str]]]) -> tuple[bool, Optional[dict]]:
    """Compare a converter's structure with ``second_source`` (None when it may not be asked).

    Returns ``(use_second, finding)``: whether the second source's structure
    replaces the converter's, and what was found (None when there was nothing to
    check).  The caller asks the second source through a cached callable.
    """
    mol = _comparable(smiles)
    if mol is None:
        return False, None
    assigned, open_ = _open_elements(mol)
    if has_descriptors(name) and not unspecified_stereocentres(mol):
        return False, _finding(CONFIRMED, "The name states the stereochemistry.") if assigned else None
    systematic = bool(_LOCANT.search(name))
    if not names_one_stereoisomer(name) and systematic and not assigned and "." not in smiles:
        return False, None
    if not (assigned or open_ or "." in smiles):
        return False, None

    found = second_source(_plain(name)) if second_source else None
    other = _comparable(found) if found else None
    if other is None:
        if not (assigned or open_):
            return False, None
        reason = "PubChem gave no structure" if second_source else "PubChem was not asked"
        return False, _finding(UNVERIFIED, f"The stereochemistry of {name!r} comes from the name converter alone "
                                           f"({reason}). Check it against the source.")
    verdict = _compare(mol, other)
    if verdict == "same":
        return False, _finding(CONFIRMED, "The name converter and PubChem agree.")
    if verdict == "theirs_complete":
        return True, _finding(COMPLETED, f"The name converter left stereocentres of {name!r} open; PubChem's "
                                         "structure is used. Check that this stereoisomer is meant.")
    if verdict == "ours_complete":
        return False, _finding(UNVERIFIED, f"PubChem's structure for {name!r} leaves stereocentres open that the "
                                           "name converter sets. Check them against the source.")
    # A salt or a wrong stereoisomer from the dictionary gives way; a name read by rule does not.
    use = (verdict == "stereo" and not systematic) or ("." in smiles and "." not in found)
    kept = "PubChem's structure is used" if use else "the name converter's structure is used"
    what = "stereochemistry" if verdict == "stereo" else "structures"
    return use, _finding(CONFLICT, f"The name converter and PubChem give different {what} for {name!r}; {kept}. "
                                   "Confirm it against the source or give the SMILES.")

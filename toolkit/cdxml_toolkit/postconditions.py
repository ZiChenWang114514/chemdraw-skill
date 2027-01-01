"""Result post-conditions: checks a tool runs on its own output before it reports success.

Every check is a small pure function that returns a :class:`PostconditionResult`.
A tool that gets ``ok=False`` from a check turns it into a failure payload with
:func:`failure_payload` instead of returning the chemically wrong result as a success.

Structures are given as SMILES strings or RDKit molecules; CDXML is read with
:mod:`cdxml_toolkit.chemistry_semantics` and structural differences come from
:func:`cdxml_toolkit.chemistry_diff.structural_diff`.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Mapping, Union

from rdkit import Chem

from .chemistry_semantics import mol_from_smiles, semantic_key
from .constants import NONMETALS

Structure = Union[str, "Chem.Mol"]


@dataclass(frozen=True)
class PostconditionResult:
    """Outcome of one check. ``code`` is a stable machine-readable identifier."""

    ok: bool
    code: str
    message: str
    details: dict = field(default_factory=dict)

    def __bool__(self) -> bool:
        return self.ok


def _passed(code: str, message: str, **details: Any) -> PostconditionResult:
    return PostconditionResult(True, code, message, details)


def _failed(code: str, message: str, **details: Any) -> PostconditionResult:
    return PostconditionResult(False, code, message, details)


def _mol(value: Structure) -> "Chem.Mol":
    if isinstance(value, Chem.Mol):
        return value
    if isinstance(value, str):
        mol = mol_from_smiles(value)
        if mol is not None:
            return mol
    raise ValueError(f"not a readable structure: {value!r}")


# --- structure-level checks -----------------------------------------------------------------

def check_changed(before: Structure, after: Structure) -> PostconditionResult:
    """An edit must change the structure; a no-op is not a successful edit."""
    old, new = semantic_key(_mol(before)), semantic_key(_mol(after))
    if old == new:
        return _failed("no_change", "The edit left the structure unchanged.", structure=new)
    return _passed("changed", "The structure changed.", before=old, after=new)


_HALOGENS = {9, 17, 35, 53}


def is_transition_metal(atom: "Chem.Atom") -> bool:
    """A d-block metal, groups 3 to 12."""
    return any(first <= atom.GetAtomicNum() < first + 10 for first in (21, 39, 71)) or atom.GetAtomicNum() in (57, 89)


def is_carbon_monoxide(carbon: "Chem.Atom") -> bool:
    """The carbon of CO, free or on a metal: its only other neighbour is a terminal oxygen."""
    others = [n for n in carbon.GetNeighbors() if n.GetAtomicNum() in NONMETALS]
    return (carbon.GetAtomicNum() == 6 and len(others) == 1 and others[0].GetAtomicNum() == 8
            and others[0].GetDegree() == 1 and carbon.GetTotalNumHs() == 0)


def _bare_metal(fragment: "Chem.Mol") -> bool:
    """A metal that holds no real ligand.

    That is one neutral metal atom, or a transition metal (ion) with nothing on it but
    hydrogen, halide, oxygen or CO.
    """
    metals = [a for a in fragment.GetAtoms() if a.GetAtomicNum() not in NONMETALS]
    if not metals:
        return False
    if fragment.GetNumAtoms() == 1 and not metals[0].GetFormalCharge():
        return True
    return all(is_transition_metal(m) for m in metals) and all(
        a.GetAtomicNum() in _HALOGENS | {1} or is_carbon_monoxide(a)
        or (a.GetAtomicNum() == 8 and all(n.GetAtomicNum() not in NONMETALS or is_carbon_monoxide(n)
                                          for n in a.GetNeighbors()))
        for a in fragment.GetAtoms() if a.GetAtomicNum() in NONMETALS)


_LIGANDS = tuple(map(Chem.MolFromSmarts, (
    "[PX3,AsX3;+0]",                        # phosphine
    "[$([nX2]),$([n-])]",                   # pyridine, azolate or porphyrin nitrogen
    "[$([NX2]=[#6]),$([NX1]#[CX2][#6])]",   # imine, nitrile
    "[c-,$([C-;!$([C-]#[NX1])])]",          # cyclopentadienide, aryl or alkyl anion, CO, isonitrile; not cyanide
    "[#6X2;+0;$([#6](~[#7])~[#7,#16])]",    # N-heterocyclic carbene
)))
_NEUTRAL_LIGANDS = tuple(map(Chem.MolFromSmarts, (
    "[NX3;+0;!$(N[#6,#16]=[#8,#16]);!$(Na);!$(N~[!#6;!#1])]",  # ammonia or an amine
    "[CX3]=[CX3]", "[CX2]#[CX2]",           # alkene or diene, alkyne
    "c1ccccc1",
)))


def free_ligand(fragment: "Chem.Mol") -> bool:
    """A separate piece that is a ligand of a transition metal rather than a counter-ion or a solvent."""
    piece = Chem.Mol(fragment)
    Chem.SanitizeMol(piece, catchErrors=True)
    if any(a.GetAtomicNum() not in NONMETALS for a in piece.GetAtoms()):
        return False
    patterns = _LIGANDS if Chem.GetFormalCharge(piece) else _LIGANDS + _NEUTRAL_LIGANDS
    return any(piece.HasSubstructMatch(p) for p in patterns)


def check_connected_metal(value: Structure, *, max_ligand_fragments: int = 1) -> PostconditionResult:
    """Flag a complex drawn as a metal beside its ligands instead of bonded to them.

    ``[Pd].P(c1ccccc1)(c1ccccc1)c1ccccc1.P(...)...`` and ``Cl[Pd]Cl.P(...)...`` are complexes
    whose metal-ligand bonds were lost. Simple salts (``[K+].[K+].[O-]C([O-])=O``,
    ``[Cu+2].CC(=O)[O-].CC(=O)[O-]``) are not affected.
    """
    fragments = Chem.GetMolFrags(_mol(value), asMols=True, sanitizeFrags=False)
    metals = [f for f in fragments if _bare_metal(f)]
    others = [f for f in fragments if not _bare_metal(f)]
    ligands = []
    if any(is_transition_metal(a) for f in metals for a in f.GetAtoms()):
        ligands = [f for f in others if free_ligand(f)]
    if not ligands and any(f.GetNumAtoms() == 1 and not Chem.GetFormalCharge(f) for f in metals):
        carbon = [f for f in others if any(a.GetAtomicNum() == 6 for a in f.GetAtoms())]
        ligands = carbon if len(carbon) > max_ligand_fragments else []
    if ligands:
        names = [Chem.MolToSmiles(f) for f in metals]
        return _failed("disconnected_organometallic",
                       f"A metal ({', '.join(names)}) sits beside {len(ligands)} separate ligand "
                       "fragment(s); the metal-ligand bonds are missing. Give a SMILES with donor bonds, "
                       "written from the ligand atom to the metal: Cl[Pd](Cl)(<-P(C)(C)C)<-P(C)(C)C.",
                       metals=names, ligands=[Chem.MolToSmiles(f) for f in ligands])
    return _passed("metal_connectivity_plausible", "No bare metal with separate ligands.")


# --- formula ----------------------------------------------------------------------------------

_FORMULA_TOKEN = re.compile(r"([A-Z][a-z]?|\(|\))(\d*)")


def formula_counts(value: Union[str, Mapping[str, int], "Chem.Mol"]) -> Counter:
    """Element counts (hydrogens included) of a molecule, a mapping, or a plain formula
    such as ``C4H9Br`` or ``Ca(OH)2``. A SMILES string is not a formula: pass a Mol."""
    if isinstance(value, Chem.Mol):
        counts = Counter()
        for atom in value.GetAtoms():
            counts[atom.GetSymbol()] += 1
            if atom.GetTotalNumHs():
                counts["H"] += atom.GetTotalNumHs()
        return counts
    if isinstance(value, Mapping):
        return Counter({k: int(v) for k, v in value.items() if v})
    text = str(value).replace(" ", "")
    stack = [Counter()]
    position = 0
    for match in _FORMULA_TOKEN.finditer(text):
        if match.start() != position:
            raise ValueError(f"not a molecular formula: {value!r}")
        position = match.end()
        token, digits = match.group(1), match.group(2)
        count = int(digits) if digits else 1
        if token == "(":
            if digits:
                raise ValueError(f"not a molecular formula: {value!r}")
            stack.append(Counter())
        elif token == ")":
            if len(stack) == 1:
                raise ValueError(f"unbalanced parentheses in {value!r}")
            inner = stack.pop()
            for element, n in inner.items():
                stack[-1][element] += n * count
        else:
            stack[-1][token] += count
    if position != len(text) or len(stack) != 1 or not text:
        raise ValueError(f"not a molecular formula: {value!r}")
    return stack[0]


def hill_formula(counts: Mapping[str, int]) -> str:
    counts = {k: v for k, v in counts.items() if v}
    first = [k for k in ("C", "H") if k in counts] if "C" in counts else []
    order = first + sorted(k for k in counts if k not in first)
    return "".join(f"{k}{counts[k] if counts[k] != 1 else ''}" for k in order)


def check_formula(expected: Union[str, Mapping[str, int]], value: Structure) -> PostconditionResult:
    """The formula computed from the input notation equals the formula of the result."""
    want = formula_counts(expected)
    got = formula_counts(_mol(value))
    if want != got:
        return _failed("formula_mismatch",
                       f"The notation gives {hill_formula(want)} but the structure is {hill_formula(got)}.",
                       expected=hill_formula(want), actual=hill_formula(got))
    return _passed("formula_matches", "Formula matches the notation.", formula=hill_formula(got))


# --- CDXML annotations ----------------------------------------------------------------------


# --- tool payload ---------------------------------------------------------------------------

def failure_payload(result: PostconditionResult, rejected_result: Any = None, *,
                    hint: str | None = None) -> dict:
    """Tool-level failure for a failed post-condition, keeping the rejected output for inspection."""
    if result.ok:
        raise ValueError("failure_payload needs a failed post-condition")
    return {
        "ok": False,
        "error": {"code": "postcondition_failed", "message": result.message,
                  "hint": hint or f"Post-condition {result.code!r} failed; the output was not accepted.",
                  "postcondition": result.code, "details": result.details},
        "rejected_result": rejected_result,
    }


def first_failure(*results: PostconditionResult) -> PostconditionResult | None:
    """The first failed result, or None when every check passed."""
    return next((r for r in results if not r.ok), None)

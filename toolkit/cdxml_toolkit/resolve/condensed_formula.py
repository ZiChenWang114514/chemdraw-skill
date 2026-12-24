"""Condensed structural formula parser.

Converts chemist-shorthand condensed formulae (PhB(OH)₂, Et₃N, MeI)
to canonical SMILES by tokenizing against the superatom fragment
vocabulary (~2,850 entries) and assembling via RDKit.

This is a *generative* parser — it handles novel combinations like
PhB(OMe)₂ or PhB(OEt)₂ without needing a dictionary entry for every
whole molecule.

Grammar patterns handled:

  group + atom/group            MeI, BzCl, EtOH
  group_n + central (+ more)    Et₃N, Ph₃P, Me₃SiCl
  left + atom + (group)_n       PhB(OH)₂, PhB(OMe)₂
  elem_n + chain                Cl₂CHOCH₃, PhCH₂Br

Usage::

    >>> from cdxml_toolkit.condensed_formula import resolve_condensed_formula
    >>> resolve_condensed_formula("PhB(OH)2")
    'OB(O)c1ccccc1'
    >>> resolve_condensed_formula("Et3N")
    'CCN(CC)CC'
"""

import re
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Element table (symbols recognised as bare atoms in condensed formulae)
# ---------------------------------------------------------------------------

# Two-letter elements — checked before single-letter to avoid ambiguity.
_TWO_LETTER_ELEMENTS = {
    "He", "Li", "Be", "Ne", "Na", "Mg", "Al", "Si", "Cl", "Ar",
    "Ca", "Sc", "Ti", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn",
    "Ga", "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Zr", "Nb",
    "Mo", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn", "Sb", "Te",
    "Cs", "Ba", "La", "Ce", "Hf", "Ta", "Re", "Os", "Ir", "Pt",
    "Au", "Hg", "Tl", "Pb", "Bi",
}

# Single-letter elements.
_ONE_LETTER_ELEMENTS = {
    "H", "B", "C", "N", "O", "F", "P", "S", "K", "I", "V", "Y", "W", "U",
}

# Elements that should use bracket notation in SMILES.
_BRACKET_ELEMENTS = {
    "H",  # explicit hydrogen needs brackets
    "Li", "Be", "Na", "Mg", "Al", "Si", "Ca", "Sc", "Ti", "Cr", "Mn",
    "Fe", "Co", "Ni", "Cu", "Zn", "Ga", "Ge", "As", "Se", "Rb", "Sr",
    "Zr", "Nb", "Mo", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn", "Sb",
    "Te", "Cs", "Ba", "La", "Ce", "Hf", "Ta", "Re", "Os", "Ir", "Pt",
    "Au", "Hg", "Tl", "Pb", "Bi", "K", "V", "Y", "W", "U",
}

# Organic-subset elements that don't need brackets in SMILES.
_ORGANIC_SUBSET = {"B", "C", "N", "O", "P", "S", "F", "Cl", "Br", "I"}

# Superatom table keys to EXCLUDE from abbreviation matching because they
# collide with element symbols.  These single/double-letter entries map to
# bare atoms (n→N, o→O) or to wrong molecules (co→CO carbonyl, sn→NS,
# zn→CBz-variant).  They must be handled by element matching instead.
_ELEMENT_COLLISIONS = {
    sym.lower() for sym in (_ONE_LETTER_ELEMENTS | _TWO_LETTER_ELEMENTS)
}


# ---------------------------------------------------------------------------
# Tokenizer
# ---------------------------------------------------------------------------

def _get_abbrev_table() -> Dict[str, str]:
    """Return the superatom abbreviation table (label → SMILES)."""
    from .superatom_table import get_superatom_table
    return get_superatom_table()


def tokenize(formula: str) -> List[Tuple[str, Any]]:
    """Tokenize a condensed structural formula.

    Returns a list of ``(token_type, value)`` tuples where *token_type*
    is one of ``'abbrev'``, ``'element'``, ``'count'``,
    ``'paren_open'``, ``'paren_close'``.

    Uses the superatom table (~2,854 entries) for abbreviation matching
    with greedy longest-match, case-insensitive.  Abbreviations take
    priority over element symbols.

    Returns an empty list if the formula contains unrecognisable tokens.
    """
    from .superatom_table import lookup_smiles

    table = _get_abbrev_table()
    tokens: List[Tuple[str, Any]] = []
    i = 0
    s = formula

    # Pre-compute max abbreviation length for the search window.
    max_abbrev_len = max((len(k) for k in table), default=0)

    while i < len(s):
        ch = s[i]

        # Skip whitespace
        if ch == " ":
            i += 1
            continue

        # Parentheses
        if ch == "(":
            tokens.append(("paren_open", "("))
            i += 1
            continue
        if ch == ")":
            tokens.append(("paren_close", ")"))
            i += 1
            continue

        # Digit run → count
        if ch.isdigit():
            j = i
            while j < len(s) and s[j].isdigit():
                j += 1
            tokens.append(("count", int(s[i:j])))
            i = j
            continue

        # Try two-letter element FIRST (exact case: uppercase + lowercase).
        # This prevents superatom entries like "co"→CO (carbonyl) from
        # shadowing the element Co (cobalt).
        if i + 1 < len(s) and s[i:i + 2] in _TWO_LETTER_ELEMENTS:
            tokens.append(("element", s[i:i + 2]))
            i += 2
            continue

        # Try abbreviation (longest match first, case-insensitive).
        # Skip matches whose key collides with an element symbol
        # (single-letter n/o/s/h or two-letter co/sn/zn) — those are
        # handled by element matching above and below.
        matched = False
        hi = min(max_abbrev_len, len(s) - i)
        for length in range(hi, 0, -1):
            candidate = s[i:i + length]
            key = candidate.lower()
            if lookup_smiles(candidate) and key not in _ELEMENT_COLLISIONS:
                tokens.append(("abbrev", candidate))
                i += length
                matched = True
                break
        if matched:
            continue

        # Try single-letter element (uppercase only)
        if ch in _ONE_LETTER_ELEMENTS:
            tokens.append(("element", ch))
            i += 1
            continue

        # Unrecognised character → bail out
        return []

    return tokens


# ---------------------------------------------------------------------------
# Recursive-descent parser
# ---------------------------------------------------------------------------
#
# A condensed formula is read left to right as a chain.  Each item is an
# element, a named group or a bracketed sub-formula, optionally followed by a
# multiplier.
#
# * An item bonds to the nearest earlier atom that has valence left, so a full
#   atom is a branch ("CHBrCl2", "CH3CH(OH)CH3").  A multiplied item that finds
#   no room waits for the next centre ("Et3N", "PhMe2SiCl").
# * Atoms have their lowest valence.  Phosphorus and sulfur go above it only by
#   a double bond ("Ph3PO", "PhSOMe") or by halogens ("PCl5", "Et2NSF3"),
#   iodine by halogens or oxygen ("PhICl2", "PhI(OAc)2").
# * An oxygen after carbon, phosphorus or sulfur is terminal (=O) or a link
#   (-O-); _oxygen_is_terminal decides, and refuses where both are in use.
# * On a d-block metal (CO) is a terminal ligand.  Electron count and
#   coordination number limit what a metal can hold; anions beyond that are
#   counter-ions ("Pt(NH3)4Cl2") or the formula is refused.
# * A bracketed unit is a branch when one open valence completes it ("CN",
#   "PPh2"), a repeat unit when two do ("CH2"), and a ligand of a d-block metal
#   when it is a whole molecule with a donor atom ("PPh3").
# * Bond orders follow from the remaining valences ("CH3CN", "(CH3)2CO").
#
# A formula that these rules do not complete stays unread, and the formula
# counted from the notation must equal that of the molecule.

class _ParseError(ValueError):
    pass


# Named groups, case-sensitive; "*" marks each attachment point.  One "*" is a
# terminal group; two make a linker continued at the second attachment.
_GROUPS: Dict[str, str] = {
    "Ph": "*c1ccccc1", "Me": "*C", "Et": "*CC", "Pr": "*CCC", "nPr": "*CCC",
    "iPr": "*C(C)C", "Bu": "*CCCC", "nBu": "*CCCC", "iBu": "*CC(C)C",
    "sBu": "*C(C)CC", "tBu": "*C(C)(C)C", "Bn": "*Cc1ccccc1",
    "Bz": "*C(=O)c1ccccc1", "Ac": "*C(C)=O", "Piv": "*C(=O)C(C)(C)C",
    "Ts": "*S(=O)(=O)c1ccc(C)cc1", "Ms": "*S(C)(=O)=O", "Tf": "*S(=O)(=O)C(F)(F)F",
    "Cy": "*C1CCCCC1", "Tol": "*c1ccc(C)cc1", "Mes": "*c1c(C)cc(C)cc1C",
    "Boc": "*C(=O)OC(C)(C)C", "Cbz": "*C(=O)OCc1ccccc1",
    "TMS": "*[Si](C)(C)C", "TBS": "*[Si](C)(C)C(C)(C)C", "TBDMS": "*[Si](C)(C)C(C)(C)C",
    "TIPS": "*[Si](C(C)C)(C(C)C)C(C)C",
    "NO2": "*[N+](=O)[O-]", "N3": "*N=[N+]=[N-]", "SO3H": "*S(=O)(=O)O", "SO2H": "*S(=O)O",
    "SO2Na": "*S(=O)O[Na]", "COOH": "*C(=O)O", "CO2H": "*C(=O)O",
    "COO": "*C(=O)O*", "CO2": "*C(=O)O*", "SO2": "*S(=O)(=O)*",
    "SO3": "*S(=O)(=O)O*", "CO3H": "*C(=O)OO", "PO3H2": "*P(=O)(O)O", "PO2H": "*P(*)(=O)O",
    "C6H5": "*c1ccccc1", "C2H5": "*CC", "C6F5": "*c1c(F)c(F)c(F)c(F)c1F",
}
# Groups written from their far end, in front of what they are bonded to ("EtO2CCH2CO2Et", "O2NCH2CO2Et").
_REVERSED_GROUPS: Dict[str, str] = {
    "O2C": "*OC(*)=O", "OOC": "*OC(*)=O", "O2N": "*[N+](=O)[O-]", "OHC": "*C=O",
}
# The diazonium group is reached only through a salt ("PhN2BF4").
_GROUP_SMILES = {**_GROUPS, **_REVERSED_GROUPS, "N2+": "*[N+]#N"}
_MAX_GROUP_LEN = max(len(k) for k in _GROUPS)

# Allowed valences of elements whose bonding the parser checks; other elements
# (transition metals) are accepted with whatever they are bonded to.
_VALENCES: Dict[str, Tuple[int, ...]] = {
    "H": (1,), "B": (3,), "C": (4,), "N": (3,), "O": (2,), "F": (1,),
    "Cl": (1,), "Br": (1,), "I": (1, 3, 5, 7), "Si": (4,), "P": (3, 5),
    "S": (2, 4, 6), "Se": (2,), "Al": (3,), "Ga": (3,), "In": (3,), "Ge": (4,),
    "Sn": (2, 4), "Pb": (2, 4), "Zn": (2,), "Cd": (2,),
    "Li": (1,), "Na": (1,), "K": (1,), "Rb": (1,), "Cs": (1,),
    "Be": (2,), "Mg": (2,), "Ca": (2,), "Sr": (2,), "Ba": (2,),
}
# Phosphorus, sulfur and iodine reach the higher valences through these ligands only.
_EXPANDING = {"P": ("F", "Cl", "Br", "I"), "S": ("F", "Cl", "Br"), "I": ("F", "Cl", "O")}
# Atoms that are terminal on a double bond to the element.
_TERMINAL = {"C": ("O", "S", "Se"), "P": ("O", "S", "Se"), "S": ("O",)}
_HALOGENS = ("F", "Cl", "Br", "I")
_ALKALI = ("Li", "Na", "K", "Rb", "Cs")

# Highest order of a bond between two elements; pairs not listed form single bonds.
_BOND_ORDERS: Dict[frozenset, int] = {
    frozenset(pair): order for pair, order in (
        (("C",), 3), (("C", "N"), 3), (("N",), 3), (("C", "O"), 2), (("C", "S"), 2), (("C", "Se"), 2),
        (("N", "O"), 2), (("S", "N"), 2), (("Sn", "O"), 2))
}

# A cationic centre has one bond more than the neutral atom; it bonds to carbon
# (N and P also to hydrogen) and, for sulfur, to a sulfoxide oxygen.
_ONIUM_VALENCES: Dict[str, Tuple[int, ...]] = {"N": (4,), "P": (4,), "S": (3, 5), "O": (3,), "I": (2,)}

# "PtBu3" is P(tBu)3 and "HNiPr2" is HN(iPr)2: a non-metal before tBu, iPr, ... may look like a metal.
_ALKYL_AFTER_ATOM = re.compile(r"([BCNOPSI])(?=[tisn]Bu|[inc]Pr)")

# Closed by a bond although they are ions: an iminium halide ("CH2NMe2I"), an amidinium halide ("PhC(NH2)NH2Cl")
# and the acid of a halometalate ("HAuCl4"), an ylide with a leaving group beside it (a vinylphosphonium salt,
# "CH2CHPPh3Br"). Se-O-C, Se-O-O and Se-O-X are how selenium(IV) compounds look when they are read as selenium(II).
_NOT_COVALENT = ("[$([CX4]([Cl,Br,I,$(OS(=O)=O)])C=[PX4,SX3]),$([SeX2][OX2][!#1;!Si;!Se]),"
                 "$([CX4]([Br,I])[NX3]([CX4])[CX4]),$([CX4]([Cl,Br,I])([NX3])[NX3]),"
                 "$([Pd,Pt,Au;!H0]([F,Cl,Br,I])([F,Cl,Br,I])([F,Cl,Br,I])[F,Cl,Br,I])]")
# "C2H5NO2" and "CHN" list atoms and say nothing about bonds.
_MOLECULAR_FORMULA = re.compile(r"CHN[OS]*|C\d+H\d+N?\d*O?\d*P?\d*S?\d*")

# Ionic salts: cation + anion written as one formula (K2CO3, NaOtBu, Ca(OH)2).
_CATIONS: Dict[str, str] = {
    "Li": "[Li+]", "Na": "[Na+]", "K": "[K+]", "Rb": "[Rb+]", "Cs": "[Cs+]",
    "Mg": "[Mg+2]", "Ca": "[Ca+2]", "Sr": "[Sr+2]", "Ba": "[Ba+2]", "NH4": "[NH4+]",
}
_ANIONS: Dict[str, str] = {
    "H": "[H-]", "F": "[F-]", "Cl": "[Cl-]", "Br": "[Br-]", "I": "[I-]",
    "OH": "[OH-]", "CN": "[C-]#N", "N3": "[N-]=[N+]=[N-]", "O": "[O-2]", "S": "[S-2]",
    "OMe": "C[O-]", "OEt": "CC[O-]", "OtBu": "CC(C)(C)[O-]", "OAc": "CC(=O)[O-]",
    "CO3": "[O-]C([O-])=O", "HCO3": "OC(=O)[O-]", "SO4": "[O-]S(=O)(=O)[O-]",
    "HF2": "F[H-]F", "SCN": "[S-]C#N", "OCN": "[O-]C#N",
    "OTs": "Cc1ccc(S(=O)(=O)[O-])cc1", "OMs": "CS(=O)(=O)[O-]", "BF4": "F[B-](F)(F)F",
    "PF6": "F[P-](F)(F)(F)(F)F", "SbF6": "F[Sb-](F)(F)(F)(F)F",
    "BPh4": "c1ccc([B-](c2ccccc2)(c2ccccc2)c2ccccc2)cc1",
    "HSO4": "OS(=O)(=O)[O-]", "SO3": "[O-]S([O-])=O", "HSO3": "OS([O-])=O",
    "S2O3": "[O-]S(=O)(=S)[O-]", "PO4": "[O-]P(=O)([O-])[O-]",
    "HPO4": "OP(=O)([O-])[O-]", "H2PO4": "OP(=O)(O)[O-]", "NO3": "[O-][N+](=O)[O-]",
    "NO2": "[O-]N=O", "BH4": "[BH4-]", "AlH4": "[AlH4-]", "ClO": "[O-]Cl",
    "ClO4": "[O-]Cl(=O)(=O)=O", "MnO4": "[O-][Mn](=O)(=O)=O",
    "OTf": "O=S(=O)([O-])C(F)(F)F", "NTf2": "O=S(=O)([N-]S(=O)(=O)C(F)(F)F)C(F)(F)F", "acac": "CC(=O)[CH-]C(C)=O",
}
# Anions that also make a transition-metal formula a salt; its cation takes the charge they leave.
_WEAK_LIGANDS = ("OTf", "NTf2", "acac", "BF4", "PF6", "SbF6", "BPh4")
# Anions that never bind; they also pair with cations that exist only beside them.
_FREE_ANIONS = ("BF4", "PF6", "SbF6", "BPh4", "ClO4")
_REACTIVE_CATIONS = {"NO": "N#[O+]", "NO2": "O=[N+]=O"}
# Acids whose alkyl esters are written R(n)A ("Me2SO4"), with the esters written out.
_ESTERS = {"CO3": (2, "CO"), "SO4": (2, "SO2"), "PO4": (3, "PO"), "BO3": (3, "B")}
_SALT = re.compile(r"^(NH4|Li|Na|Rb|Cs|Mg|Ca|Sr|Ba|K|[A-Z][a-z]?)(\d*)(?:\(([A-Za-z0-9]+)\)(\d+)|([A-Za-z0-9]+))$")


class _Unit:
    """A piece of the molecule with open attachment points (``slots``).

    ``spine`` lists the atoms the chain can continue from, first to last.
    ``kind`` is "element", "hydrogen", "group", "branch", "repeat", "ligand" or,
    for a leading atom that is double bonded to the next one, "terminal";
    ``entry`` is the atom that bonds to what the unit is attached to.
    """

    def __init__(self, mol, spine, slots, tracked, kind, entry=None):
        self.mol, self.spine, self.slots, self.tracked, self.kind = mol, spine, slots, tracked, kind
        self.entry = spine[0] if entry is None else entry


def _fixed_hydrogens(mol) -> None:
    for atom in mol.GetAtoms():
        atom.SetNumExplicitHs(atom.GetTotalNumHs())
        atom.SetNoImplicit(True)


def _group_unit(smiles: str) -> _Unit:
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise _ParseError(smiles)
    _fixed_hydrogens(mol)
    dummies = [a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() == 0]
    if not dummies or any(mol.GetAtomWithIdx(d).GetDegree() != 1 for d in dummies):
        raise _ParseError(smiles)
    ends = [mol.GetAtomWithIdx(d).GetNeighbors()[0].GetIdx() for d in dummies]
    rw = Chem.RWMol(mol)
    for d in sorted(dummies, reverse=True):
        rw.RemoveAtom(d)

    def shifted(i):
        return i - sum(1 for d in dummies if d < i)

    slots: Dict[int, int] = {}
    for end in ends:
        slots[shifted(end)] = slots.get(shifted(end), 0) + 1
    return _Unit(rw.GetMol(), list(dict.fromkeys(map(shifted, ends))), slots, {}, "group")


def _element_unit(symbol: str, valences: Dict[str, Tuple[int, ...]]) -> _Unit:
    from rdkit import Chem

    mol = Chem.RWMol()
    atom = Chem.Atom(symbol)
    atom.SetNoImplicit(True)
    mol.AddAtom(atom)
    tracked = {0: valences[symbol]} if symbol in valences else {}
    return _Unit(mol.GetMol(), [0], {}, tracked, "hydrogen" if symbol == "H" else "element")


_CAPITALS = re.compile(r"(?:[A-Z](?![a-z])){3,}")


def _lex(text: str, reverse: bool = False) -> List[Tuple[str, Any]]:
    """Tokens ``("(",)``, ``(")",)``, ``("count", n)``, ``("group", key)``,
    ``("element", symbol)`` or ``("superatom", text)``; raises on anything else.
    "|" separates two items that would otherwise be read as one; ``reverse``
    also takes the groups that are written from their far end."""
    from .superatom_table import lookup_smiles

    table = None
    groups = {**_GROUPS, **_REVERSED_GROUPS} if reverse else _GROUPS
    tokens: List[Tuple[str, Any]] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "|":
            i += 1
            continue
        if ch in "()":
            tokens.append((ch, ch))
            i += 1
            continue
        if ch.isdigit():
            j = i
            while j < len(text) and text[j].isdigit():
                j += 1
            tokens.append(("count", int(text[i:j])))
            i = j
            continue
        for length in range(min(_MAX_GROUP_LEN, len(text) - i), 0, -1):
            word = text[i:i + length]
            if word in groups and not (word == "OHC" and (i or re.match(r"[H\d]|$", text[3:]))):
                tokens.append(("group", text[i:i + length]))
                i += length
                break
        else:
            if text[i:i + 2] in _TWO_LETTER_ELEMENTS:
                tokens.append(("element", text[i:i + 2]))
                i += 2
            elif ch in _ONE_LETTER_ELEMENTS:
                tokens.append(("element", ch))
                i += 1
            else:
                # Other abbreviations come from the superatom vocabulary, but an
                # acronym ("DPPH") is not taken apart into them.
                if text.isalpha() and text.isupper():
                    raise _ParseError(f"{text!r} is an acronym")
                if ch == "D" and any(m.start() <= i < m.end() for m in _CAPITALS.finditer(text)):
                    raise _ParseError("the D of an acronym is not deuterium")
                table = table if table is not None else _get_abbrev_table()
                longest = max((len(k) for k in table), default=0)
                for length in range(min(longest, len(text) - i), 0, -1):
                    smiles = lookup_smiles(text[i:i + length])
                    if smiles and text[i:i + length].lower() not in _ELEMENT_COLLISIONS:
                        tokens.append(("superatom", smiles))
                        i += length
                        break
                else:
                    raise _ParseError(f"unrecognised text at {text[i:]!r}")
    return tokens


def _is_metal(symbol: Optional[str]) -> bool:
    return symbol in _BRACKET_ELEMENTS and symbol not in ("H", "Si", "Ge", "As", "Se", "Te")


class _Chain:
    """The molecule being built and the atoms the next item can bond to."""

    def __init__(self):
        from rdkit import Chem

        self.mol = Chem.RWMol()
        self.tracked: Dict[int, Tuple[int, ...]] = {}  # allowed valences
        self.limit: Dict[int, int] = {}
        self.slots: Dict[int, int] = {}
        self.spine: List[int] = []
        self.pending: List[Tuple[_Unit, int]] = []

    # -- valence bookkeeping --
    def symbol(self, i: int) -> str:
        return self.mol.GetAtomWithIdx(i).GetSymbol()

    def is_metal(self, i: int) -> bool:
        from ..postconditions import is_transition_metal

        return is_transition_metal(self.mol.GetAtomWithIdx(i))

    def used(self, i: int) -> int:
        from rdkit import Chem

        atom = self.mol.GetAtomWithIdx(i)
        return atom.GetNumExplicitHs() + int(sum(
            b.GetBondTypeAsDouble() for b in atom.GetBonds() if b.GetBondType() != Chem.BondType.DATIVE))

    def free(self, i: int) -> int:
        if i in self.limit:
            return self.limit[i] - self.used(i)
        return self.slots.get(i, 99)

    def _expand(self, i: int, limit: int) -> None:
        """Raise phosphorus, sulfur or iodine to a higher valence."""
        if limit not in self.tracked.get(i, ()):
            raise _ParseError("valence exceeded")
        self.limit[i] = limit

    def anchor(self) -> Optional[int]:
        """The nearest earlier atom with valence left."""
        return next((i for i in reversed(self.spine) if self.free(i) > 0), None)

    # -- building --
    def merge(self, unit: _Unit) -> int:
        """Copy the unit into the molecule and return the index shift."""
        from rdkit import Chem

        offset = self.mol.GetNumAtoms()
        self.mol = Chem.RWMol(Chem.CombineMols(self.mol, unit.mol))
        for i, n in unit.slots.items():
            self.slots[i + offset] = n
        for i, valences in unit.tracked.items():
            self.tracked[i + offset] = valences
            self.limit[i + offset] = valences[-1] if self.symbol(i + offset) not in _EXPANDING else valences[0]
        return offset

    def bond(self, i: int, j: int, order: int = 1) -> None:
        from rdkit import Chem

        for atom in (i, j):
            if self.free(atom) < order:
                raise _ParseError("valence exceeded")
            if atom in self.slots:
                self.slots[atom] -= order
        self.mol.AddBond(i, j, {1: Chem.BondType.SINGLE, 2: Chem.BondType.DOUBLE}[order])

    def donate(self, donor: int, metal: int) -> None:
        from rdkit import Chem

        self.mol.AddBond(donor, metal, Chem.BondType.DATIVE)

    def add_h(self, i: int, n: int) -> None:
        if self.free(i) < n:
            raise _ParseError("valence exceeded")
        if i in self.slots:
            self.slots[i] -= n
        atom = self.mol.GetAtomWithIdx(i)
        atom.SetNumExplicitHs(atom.GetNumExplicitHs() + n)

    def attach(self, i: int, unit: _Unit, n: int) -> None:
        """Hang ``n`` copies of ``unit`` on atom ``i``."""
        if unit.kind == "hydrogen":
            self.add_h(i, n)
            return
        if unit.kind == "ligand" and not self.is_metal(i):
            raise _ParseError("a whole molecule has no open valence")
        for _ in range(n):
            entry = self.merge(unit) + unit.entry
            if unit.kind == "ligand":
                self.donate(entry, i)
            else:
                self.bond(i, entry)

    def _oxo_first(self, i: int, n: int) -> None:
        """Double the bond before a centre that lacks one valence: "OPPh3", "SP(OMe)3" and the ylides "CH2PPh3", "TsNPPh3"."""
        from rdkit import Chem

        if self.symbol(i) not in _EXPANDING or i not in self.limit or self.free(i) != n - 1:
            return
        for bond in self.mol.GetAtomWithIdx(i).GetBonds():
            other = bond.GetOtherAtomIdx(i)
            terminal = (self.symbol(other) in _TERMINAL.get(self.symbol(i), ())
                        and self.used(other) == 1 and self.mol.GetAtomWithIdx(other).GetDegree() == 1)
            if other in self.limit and (terminal or self.symbol(other) in ("C", "N") and self.free(other) == 1):
                self._expand(i, self.limit[i] + 2)
                bond.SetBondType(Chem.BondType.DOUBLE)
                return

    def make_room(self, i: int, unit: _Unit, n: int) -> None:
        """Give phosphorus, sulfur or iodine the higher valence that ``n`` more groups ask for."""
        self._oxo_first(i, n)
        self.halogenate(i, unit, n)

    def halogenate(self, i: int, unit: _Unit, n: int) -> None:
        """Raise the valence of ``i`` when ``n`` halogens (or O groups on iodine) need it ("PCl5", "PhI(OAc)2")."""
        if unit.kind in ("element", "branch") and unit.mol.GetAtomWithIdx(unit.entry).GetSymbol() in _EXPANDING.get(
                self.symbol(i), ()):
            if i in self.limit and n > max(self.free(i), 1):
                self._expand(i, self.used(i) + n)

    def oxo(self, i: int, unit: _Unit) -> None:
        """Bond a terminal oxygen or sulfur by a double bond; P and S gain two valences for it."""
        if self.symbol(i) in _EXPANDING:
            self._expand(i, self.limit[i] + 2)
        self.bond(i, self.merge(unit), order=2)

    def has_oxo(self, i: int) -> bool:
        return any(b.GetBondTypeAsDouble() == 2 and self.symbol(b.GetOtherAtomIdx(i)) in _TERMINAL.get(self.symbol(i), ())
                   for b in self.mol.GetAtomWithIdx(i).GetBonds())

    def amine_oxide(self, i: int, oxygen: _Unit) -> None:
        """Bond an oxygen to a nitrogen without free valence ("Me3NO")."""
        head = self.merge(oxygen)
        for atom, charge in ((i, 1), (head, -1)):
            self.mol.GetAtomWithIdx(atom).SetFormalCharge(charge)
        self.tracked[i], self.limit[i] = (4,), 4
        self.tracked[head], self.limit[head] = (1,), 1
        self.bond(i, head)

    def double_branch(self, unit: _Unit) -> bool:
        """Bond a bracketed =CH2, =NH or =NOH ("PhC(NH)NH2", "Me2S(O)(NH)"); False when it has to be a link."""
        i = self.anchor()
        i = self.spine[-1] if i is None else i
        entry = unit.mol.GetAtomWithIdx(unit.entry).GetSymbol()
        if self.pending or i not in self.limit or unit.entry not in unit.tracked:
            return False
        if self.symbol(i) in _EXPANDING and entry == "N":
            self._expand(i, self.limit[i] + 2)
        elif self.free(i) < 2 or _BOND_ORDERS.get(frozenset((self.symbol(i), entry)), 1) < 2:
            return False
        head = self.merge(unit) + unit.entry
        if self.free(head) < 2:
            raise _ParseError("a bracketed group with an unfilled valence")
        self.bond(i, head, order=2)
        return True

    def place(self, unit: _Unit) -> None:
        """Add the next chain unit; pending prefixes attach to it first."""
        offset = self.merge(unit)
        head = offset + unit.entry
        for prefix, n in self.pending:
            if prefix.kind == "terminal":
                for _ in range(n):
                    self.oxo(head, prefix)
                continue
            self.make_room(head, prefix, n)
            self.attach(head, prefix, n)
        self.pending = []
        if self.spine:
            anchor = self.anchor()
            if anchor is not None:
                self.bond(self._past_onium(anchor, head), head)
            else:
                self._join_full(self.spine[-1], head)
        self.spine += [offset + i for i in unit.spine]

    def _past_onium(self, anchor: int, head: int) -> int:
        """Where a group goes when a full phosphorus or sulfur stands after the open atom.

        It is a further carbon group on that centre, whose bond to the open atom becomes double
        ("CH2PPh2Me", "TsNSMePh"); the group never goes back to the open atom.
        """
        from rdkit import Chem

        centre = next((i for i in reversed(self.spine[self.spine.index(anchor) + 1:])
                       if self.symbol(i) in ("P", "S") and i in self.limit), None)
        if centre is None:
            return anchor
        bond = self.mol.GetBondBetweenAtoms(anchor, centre)
        if (bond is None or self.symbol(anchor) not in ("C", "N") or self.free(anchor) != 1
                or self.symbol(head) != "C" or self.slots.get(head) != 1):
            raise _ParseError("a group after a full phosphorus or sulfur")
        self._expand(centre, self.limit[centre] + 2)
        bond.SetBondType(Chem.BondType.DOUBLE)
        return centre

    def _join_full(self, last: int, head: int) -> None:
        """Continue from an atom without free valence: a donor to a metal, or an ylide ("Ph3PCHR")."""
        if self.is_metal(head) and self.symbol(last) in ("N", "P", "S", "O"):
            self.donate(last, head)
        elif (self.symbol(last) in ("P", "S") and self.symbol(head) in ("C", "N") or
              self.symbol(last) == "I" and self.symbol(head) == "N") and last in self.limit:
            self._expand(last, self.limit[last] + 2)
            self.bond(last, head, order=2)
        else:
            raise _ParseError("the chain has no open end")

    # -- completing --
    def copy(self) -> "_Chain":
        from rdkit import Chem

        other = _Chain()
        other.mol = Chem.RWMol(self.mol)
        other.tracked, other.limit, other.slots = dict(self.tracked), dict(self.limit), dict(self.slots)
        other.spine = list(self.spine)
        return other

    def closes(self, *ends: int) -> bool:
        """True when one bond at each of ``ends`` completes the molecule."""
        trial = self.copy()
        try:
            for i in ends:
                trial.add_h(i, 1)
            trial.saturate()
        except _ParseError:
            return False
        return True

    def saturate(self) -> None:
        """Raise bond orders where both ends still have valence (C=O, C#N), then check every valence.

        Phosphorus and sulfur got their double bonds to oxygen while the chain was built; a double
        bond from sulfur to nitrogen needs such a higher valence ("PhNSO").
        """
        from rdkit import Chem

        orders = {2: Chem.BondType.DOUBLE, 3: Chem.BondType.TRIPLE}
        for bond in self.mol.GetBonds():
            i, j = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
            if i not in self.tracked or j not in self.tracked:
                continue
            pair = {self.symbol(i), self.symbol(j)}
            highest = _BOND_ORDERS.get(frozenset(pair), 1)
            if pair == {"S", "N"} and 2 in (self.limit[i], self.limit[j]):
                highest = 1
            while self.free(i) > 0 and self.free(j) > 0 and bond.GetBondTypeAsDouble() < highest:
                bond.SetBondType(orders[int(bond.GetBondTypeAsDouble()) + 1])
        for i, valences in self.tracked.items():
            used = self.used(i)
            if used not in valences or (self.symbol(i) in _EXPANDING and used != self.limit[i]):
                raise _ParseError("unfilled or overfilled valence")
        if any(self.slots.values()):
            raise _ParseError("group with an open attachment point")


def _parse_items(tokens: List[Tuple[str, Any]], pos: int, nested: bool):
    """Read ``item count?`` pairs up to a closing bracket (when nested) or the end."""
    items: List[Tuple[Tuple[str, Any], int]] = []
    while pos < len(tokens):
        kind, value = tokens[pos]
        if kind == ")":
            if not nested:
                raise _ParseError("unmatched )")
            return items, pos + 1
        if kind == "count":
            raise _ParseError("count without a group")
        if kind == "(":
            inner, pos = _parse_items(tokens, pos + 1, True)
            if not inner:
                raise _ParseError("empty brackets")
            item: Tuple[str, Any] = ("bracket", inner)
        else:
            item = (kind, value)
            pos += 1
        count = 1
        if pos < len(tokens) and tokens[pos][0] == "count":
            count = tokens[pos][1]
            pos += 1
        if count < 1:
            raise _ParseError("zero multiplier")
        items.append((item, count))
    if nested:
        raise _ParseError("unclosed (")
    return items, pos


def _unit_for(item: Tuple[str, Any], valences: Dict[str, Tuple[int, ...]], prefix: bool = False) -> _Unit:
    """The unit an item stands for; ``prefix`` means that it is written before the atom it bonds to."""
    kind, value = item
    if kind == "element":
        return _element_unit(value, valences)
    if kind == "group":
        return _group_unit(_GROUP_SMILES[value])
    if kind == "superatom":
        return _group_unit("*" + value)
    chain = _build(value, valences, nested=True)
    if chain.pending or not chain.spine:
        raise _ParseError("multiplied group without a centre")

    def unit(kind, spine, entry):
        return _Unit(chain.mol.GetMol(), spine, chain.slots, chain.tracked, kind, entry)

    first, backwards = chain.spine[0], chain.spine[::-1]
    if chain.closes():
        donor = next((i for i in (first, backwards[0]) if chain.symbol(i) in ("N", "P", "S", "O")), None)
        if donor is None:
            raise _ParseError("a whole molecule has no open valence")
        return unit("ligand", chain.spine, donor)
    # "(CH3O)2CH2" bonds through its last atom, "CH2(OCH3)2" through its first.
    for i in dict.fromkeys([*backwards, first] if prefix else [first, *backwards]):
        if chain.free(i) > 0 and chain.closes(i):
            return unit("branch", chain.spine, i)
    for i in backwards:
        if chain.closes(first, i):
            return unit("repeat", chain.spine[:chain.spine.index(i) + 1], first)
    raise _ParseError("a bracketed group with an unfilled valence")


def _first_atom(item: Tuple[str, Any]) -> Optional[str]:
    """The element an item starts with, None for a named group."""
    kind, value = item
    if kind == "bracket":
        return _first_atom(value[0][0])
    return value if kind == "element" else None


def _group_matches(item: Tuple[str, Any], attached: str) -> bool:
    """Whether the first group of an item is bonded through an atom that matches the SMARTS."""
    from rdkit import Chem

    kind, value = item
    if kind == "bracket":
        return _group_matches(value[0][0], attached)
    return kind == "group" and Chem.MolFromSmiles(_GROUP_SMILES[value]).HasSubstructMatch(
        Chem.MolFromSmarts(f"[#0]-[{attached}]"))


def _keeps_oxygen(item: Tuple[str, Any]) -> bool:
    """Whether an oxygen before the group is its ester oxygen: acyl, sulfonyl and silyl groups ("OAc", "OTf", "OTMS")."""
    return _group_matches(item, "$([#6]=O),$(S=O),$([Si])")


def _is_pseudohalide(items) -> bool:
    """Whether the rest of a formula is an azide or cyanide group."""
    return items in ([(("group", "N3"), 1)], [(("element", "C"), 1), (("element", "N"), 1)])


def _is_stabilised_carbon(items) -> bool:
    """Whether the items start with a carbon that carries an acceptor ("CH2CO2Et", "CH2CN", "CHN2").

    This is the carbon of a Horner-Wadsworth-Emmons reagent, which binds to phosphorus and not to its oxygen.
    """
    if not items or items[0] != (("element", "C"), 1):
        return False
    rest = items[1:]
    if rest and rest[0][0] == ("element", "H"):
        rest = rest[1:]
    for k, (item, count) in enumerate(rest):
        inner = item[1] + [None] if item[0] == "bracket" else rest[k:] + [None]
        if _group_matches(item, "$([#6]=O),$(S=O),$([N+](=O))"):
            return True
        if inner[0] == (("element", "N"), 2):
            return True
        if inner[0] == (("element", "C"), 1) and inner[1] in ((("element", "N"), 1), (("element", "O"), 1)):
            return True
        if not (item[0] == "bracket" or item[1] in _HALOGENS or _group_matches(item, "CX4")):
            return False
    return False


def _oxygen_is_terminal(chain: _Chain, item: Tuple[str, Any], count: int, rest) -> bool:
    """Whether an oxygen (or S, Se) after a C, P, S or I atom is a terminal =O, not a link of the chain.

    ``rest`` holds the items after it.  Raises when both readings are in use and nothing decides.
    """
    if chain.pending or not chain.spine:
        return False
    i = chain.anchor()
    i = chain.spine[-1] if i is None else i
    centre = chain.symbol(i)
    bracketed = item[0] == "bracket" and [n for _, n in item[1]] == [1]
    symbol = _first_atom(item) if bracketed or item[0] == "element" else None
    if i not in chain.limit:
        return False
    if centre == "Se" and bracketed and symbol == "O":
        raise _ParseError("an oxygen on selenium(IV)")
    if centre == "I":
        return symbol == "O" and count == 1 and not rest and chain.free(i) == 0
    if symbol not in _TERMINAL.get(centre, ()):
        return False
    if bracketed:
        return True
    if count != 1:
        return False
    if centre != "C" and (not rest or chain.free(i) == 0):
        return True
    if not rest:
        return False
    after, times = rest[0]
    first = _first_atom(after)
    if first == "H" or (_is_metal(first) and first not in ("Sn", "Pb")):
        return False
    if centre == "C":
        return chain.free(i) >= 3
    others = {n.GetSymbol() for n in chain.mol.GetAtomWithIdx(i).GetNeighbors()}
    if not chain.has_oxo(i) and (centre == "S" or others == {"O"}) and (
            _is_carbonyl(after) or _group_matches(after, "$([#6]=O)")
            or centre == "S" and [r[0] for r in rest[:2]] == [("element", "C"), ("element", "O")]):
        raise _ParseError("an acyl group on oxygen or on the centre")
    if chain.has_oxo(i) or first == "Si" or _is_metal(first) or _keeps_oxygen(after):
        return False
    if centre == "S" or first in ("N", "O", "S", *_HALOGENS) or (times > 1 and first != "C"):
        return True
    if _is_pseudohalide(rest) or _is_stabilised_carbon(rest):
        return True
    if first in ("C", None) and others == {"O"}:
        raise _ParseError("a phosphite ester or a phosphonate")
    return False


def _is_d_block(symbol: Optional[str]) -> bool:
    from rdkit import Chem

    from ..postconditions import is_transition_metal

    return symbol in _BRACKET_ELEMENTS and is_transition_metal(Chem.Atom(symbol))


def _has_d_block(items) -> bool:
    return any(_has_d_block(value) if kind == "bracket" else kind == "element" and _is_d_block(value)
               for (kind, value), _ in items)


def _is_carbonyl(item: Tuple[str, Any]) -> bool:
    """Whether an item is "(CO)" or "(OC)"."""
    return item[0] == "bracket" and sorted(item[1]) == [(("element", "C"), 1), (("element", "O"), 1)]


def _carbon_monoxide() -> _Unit:
    from rdkit import Chem

    mol = Chem.MolFromSmiles("[C-]#[O+]")
    _fixed_hydrogens(mol)
    return _Unit(mol, [0], {}, {}, "ligand")


def _is_dinitrogen(item: Tuple[str, Any], count: int) -> bool:
    if item[0] == "bracket" and count == 1 and len(item[1]) == 1:
        item, count = item[1][0]
    return (item, count) == (("element", "N"), 2)


def _diazo_unit() -> _Unit:
    from rdkit import Chem

    mol = Chem.MolFromSmiles("[N+]=[N-]")
    _fixed_hydrogens(mol)
    return _Unit(mol, [0], {0: 2}, {}, "terminal")


def _build(items, valences: Dict[str, Tuple[int, ...]], nested: bool = False) -> _Chain:
    chain = _Chain()
    for k, (item, count) in enumerate(items):
        following = items[k + 1] if k + 1 < len(items) else None
        starts = not chain.spine and not chain.pending
        anchor = chain.anchor()
        if starts and not nested and following and item[0] == "element" and following[1] == 1 and (
                item[1] in _TERMINAL.get(_first_atom(following[0]), ()) and following[0][1] in ("P", "S")):
            leading = _element_unit(item[1], valences)
            leading.kind = "terminal"
            chain.pending.append((leading, count))  # "OPPh2Cl", "O2SMe2"
            continue
        if _is_dinitrogen(item, count):
            if starts and following and following[0] == ("element", "C"):
                chain.pending.append((_diazo_unit(), 1))
                continue
            if not chain.pending and anchor is not None and chain.symbol(anchor) == "C" and (
                    chain.free(anchor) >= 2 if item[0] == "bracket" else chain.free(anchor) == 2 and following is None):
                chain.oxo(anchor, _diazo_unit())
                continue
        if _is_carbonyl(item):
            if (starts and following and _is_d_block(_first_atom(following[0]))) or (
                    not chain.pending and anchor is not None and chain.is_metal(anchor)):
                if starts:
                    chain.pending.append((_carbon_monoxide(), count))
                else:
                    chain.attach(anchor, _carbon_monoxide(), count)
                continue
            if count > 1:
                raise _ParseError("a chain of carbonyl groups")
        if (item == ("element", "O") and count == 1 and following is None and not chain.pending and chain.spine
                and anchor is None and chain.symbol(chain.spine[-1]) == "N"
                and not chain.mol.GetAtomWithIdx(chain.spine[-1]).GetNumExplicitHs()):
            chain.amine_oxide(chain.spine[-1], _element_unit("O", valences))
            continue
        if _oxygen_is_terminal(chain, item, count, items[k + 1:]):
            oxygen = _element_unit(_first_atom(item), valences)
            for _ in range(count):
                centre = chain.anchor()
                chain.oxo(chain.spine[-1] if centre is None else centre, oxygen)
            continue
        unit = _unit_for(item, valences, prefix=not chain.spine)
        if unit.kind == "hydrogen":
            if chain.spine and not chain.pending:
                chain.add_h(chain.spine[-1], count)
            else:
                chain.pending.append((unit, count))
            continue
        if unit.kind == "repeat" and count == 1 and chain.spine and chain.double_branch(unit):
            continue
        if unit.kind == "repeat":
            for _ in range(count):
                chain.place(unit)
            continue
        if count > 1 or unit.kind in ("branch", "ligand"):
            centre = None if chain.pending else chain.anchor()
            if centre is None and chain.spine and not chain.pending:
                centre = chain.spine[-1]
            if centre is not None:
                chain.make_room(centre, unit, count)
            if centre is not None and (unit.kind == "ligand" or chain.free(centre) >= count):
                chain.attach(centre, unit, count)
            else:
                chain.pending.append((_unit_for(item, valences, prefix=True), count))
            continue
        if (unit.kind == "group" and chain.pending and not chain.spine and following is not None
                and sum(unit.slots.values()) == 1):
            chain.pending.append((unit, 1))  # "Me2PhSiCl"
            continue
        chain.place(unit)
    return chain


def _half(items) -> Optional[list]:
    """One half of a molecule written as two equal ones ("(Me3Sn)2", "Ph2S2", "B2(OH)4"), else None."""
    if len(items) == 1 and items[0][1] == 2 and items[0][0][0] == "bracket":
        return items[0][0][1]
    centre = [k for k, (item, count) in enumerate(items)
              if count == 2 and item[0] == "element" and item[1] in ("O", "S", "Se", "N", "P", "B", "Si", "Ge", "Sn")]
    others = [k for k in range(len(items)) if k not in centre[-1:]]
    if not centre or not 2 <= len(items) <= 3 or any(items[k][1] % 2 or _is_metal(_first_atom(items[k][0])) for k in others):
        return None
    return [(item, count // 2) for item, count in items]


def _dimer(half, valences: Dict[str, Tuple[int, ...]], bracketed: bool) -> _Chain:
    """Two copies of ``half`` joined at their open atoms.

    A bracketed substituent such as (OMe)2 or (CF3)2 is what is left of a larger formula, not a molecule: the open
    atom has to end the text of the half ("tBuO") or be a carbon with something other than H or three halogens on it.
    """
    from rdkit import Chem

    chain = _build(half, valences, nested=True)
    if chain.pending or not chain.spine:
        raise _ParseError("multiplied group without a centre")
    first = half[0][0]
    ends = chain.spine if first[0] == "element" and first[1] != "H" else chain.spine[::-1]
    joint = next((i for i in ends if chain.free(i) > 0 and chain.closes(i)), None)
    if joint is None:
        raise _ParseError("two groups that do not join")
    atom = chain.mol.GetAtomWithIdx(joint)
    if bracketed and len(half) == 1 and not (first[0] == "group" and first[1].startswith("CO")):
        raise _ParseError("a multiplied substituent")
    if bracketed and atom.GetSymbol() == "C":
        around = [n.GetSymbol() for n in atom.GetNeighbors()]
        if all(a.GetSymbol() == "C" for a in chain.mol.GetAtoms()) or sum(s in _HALOGENS for s in around) == 3:
            raise _ParseError("a multiplied substituent")
    elif bracketed and first in (("element", atom.GetSymbol()), ("element", "H")):
        raise _ParseError("a multiplied substituent")
    unit = _Unit(chain.mol.GetMol(), [joint], chain.slots, chain.tracked, "branch", joint)
    whole = _Chain()
    a, b = whole.merge(unit) + joint, whole.merge(unit) + joint
    for offset in (0, chain.mol.GetNumAtoms()):
        whole.limit.update({i + offset: limit for i, limit in chain.limit.items()})
    whole.bond(a, b)
    whole.spine = [a, b]
    return whole


def _chain_of(items, valences: Dict[str, Tuple[int, ...]]) -> _Chain:
    half = _half(items)
    if half is not None:
        try:
            return _dimer(half, valences, len(items) == 1)
        except _ParseError:
            if len(items) == 1:
                raise
    return _build(items, valences)


def _assemble(items, valences: Dict[str, Tuple[int, ...]], charge: int = 0) -> _Chain:
    """The completed chain of a parsed formula; raises when a valence stays open.

    ``charge`` is the charge of a d-block metal, which its caller sets on the atom.
    """
    chain = _chain_of(items, valences)
    if chain.pending or not chain.spine:
        raise _ParseError("multiplied group without a centre")
    chain.saturate()
    for atom in chain.mol.GetAtoms():
        symbol = atom.GetSymbol()
        if symbol in _EXPANDING and chain.used(atom.GetIdx()) > _VALENCES[symbol][0] and (
                any(_is_metal(n.GetSymbol()) for n in atom.GetNeighbors()) or (symbol == "S" and atom.GetNumExplicitHs())):
            raise _ParseError("a metal or hydrogen that belongs on oxygen")
        if chain.is_metal(atom.GetIdx()):
            _check_metal(atom, charge)
        if symbol in _ALKALI and any(chain.is_metal(n.GetIdx()) or n.GetSymbol() in ("B", "Al") for n in atom.GetNeighbors()):
            raise _ParseError("a counter-ion read as a bond")
    return chain


def _donors(metal) -> list:
    from rdkit import Chem

    return [b.GetOtherAtom(metal) for b in metal.GetBonds() if b.GetBondType() == Chem.BondType.DATIVE]


def _coordination_number(symbol: str, donors, anionic: int) -> int:
    """How many ligands the metal holds beside ``anionic`` covalent ones."""
    if symbol in ("Pd", "Pt"):
        return 4 if anionic <= 2 else 6
    if symbol in ("Ag", "Au") and anionic <= 1 and all(d.GetSymbol() == "N" for d in donors):
        return 2
    if symbol in ("Cu", "Ag", "Au", "Zn", "Cd", "Hg"):
        return 4 if any(d.GetSymbol() != "O" for d in donors) else 6
    if symbol in ("Sc", "Y", "La", "Zr", "Hf", "Nb", "Ta"):
        return 9
    return 7 if symbol in ("Mo", "W") else 6


def _check_metal(metal, charge: int) -> None:
    """Refuse more ligands than a metal holds: 18 electrons with CO or phosphines, else its coordination number."""
    donors = _donors(metal)
    if not donors:
        return
    anionic = metal.GetDegree() - len(donors) + metal.GetNumExplicitHs()
    if len(donors) + anionic > _coordination_number(metal.GetSymbol(), donors, anionic):
        raise _ParseError("more ligands than the metal holds")
    if not any(d.GetSymbol() in ("C", "P") for d in donors):
        return
    z = metal.GetAtomicNum()
    electrons = z - (18 if z < 37 else 36 if z < 55 else 54 if z == 57 else 68) + anionic + 2 * len(donors) - charge
    carbonyls = [d for d in donors if d.GetSymbol() == "C"]
    fragment = carbonyls and (electrons % 2 or len(carbonyls) == metal.GetDegree() and not anionic and electrons != 18)
    if electrons > 18 or fragment:
        raise _ParseError("not a stable electron count")


def _onium_cation(text: str) -> Optional[str]:
    """SMILES of a cation such as Bu4N, Et3NH, MePPh3 or Me3SO, else None."""
    from rdkit import Chem

    if text.endswith("N2"):
        try:
            mol = _assemble(_parse_items(_lex(text[:-2]), 0, False)[0] + [(("group", "N2+"), 1)], _VALENCES).mol.GetMol()
            Chem.SanitizeMol(mol)
            if mol.HasSubstructMatch(Chem.MolFromSmarts("c[N+]#N")):
                return Chem.MolToSmiles(mol)
        except (_ParseError, ValueError, RuntimeError):
            pass
    items = _items(text)
    for symbol, raised in _ONIUM_VALENCES.items():
        try:
            chain = _assemble(items, {**_VALENCES, symbol: raised})
        except _ParseError:
            continue
        centres = [chain.mol.GetAtomWithIdx(i) for i in chain.tracked if chain.symbol(i) == symbol]
        if len(centres) != 1 or (centres[0].GetNumExplicitHs() and symbol not in ("N", "P")):
            continue
        if any(n.GetSymbol() != "C" and not (symbol == "S" and n.GetSymbol() == "O" and n.GetDegree() == 1)
               for n in centres[0].GetNeighbors()):
            continue
        centres[0].SetFormalCharge(1)
        mol = chain.mol.GetMol()
        Chem.SanitizeMol(mol)
        return Chem.MolToSmiles(mol)
    return None


def _onium_salt(text: str) -> Optional[str]:
    """Separate ions for an onium cation and a single-charged anion ("Bu4NBr", "Me3SOI")."""
    from rdkit import Chem

    for anion in sorted(_ANIONS, key=len, reverse=True):
        rest = text[:-len(anion)]
        if not rest or not text.endswith(anion):
            continue
        if Chem.GetFormalCharge(Chem.MolFromSmiles(_ANIONS[anion])) != -1:
            continue
        if anion in _FREE_ANIONS and rest in _REACTIVE_CATIONS:
            return Chem.CanonSmiles(f"{_REACTIVE_CATIONS[rest]}.{_ANIONS[anion]}")
        try:
            cation = _onium_cation(rest)
        except (_ParseError, ValueError, RuntimeError):
            continue
        if cation:
            return Chem.CanonSmiles(f"{cation}.{_ANIONS[anion]}")
    return None


def _borate_salt(text: str) -> Optional[str]:
    """Alkali salts of four-coordinate boron and aluminium ("NaBH(OAc)3", "PhBF3K")."""
    from rdkit import Chem

    match = re.fullmatch(r"(Li|Na|K|Cs)(?![a-z])(.+)|(.+?)(Li|Na|K|Cs)", text)
    if not match:
        return None
    metal, rest = match.group(1) or match.group(4), match.group(2) or match.group(3)
    for symbol in ("B", "Al"):
        try:
            chain = _assemble(_items(rest), {**_VALENCES, symbol: (4,)})
            centres = [chain.mol.GetAtomWithIdx(i) for i in chain.tracked if chain.symbol(i) == symbol]
            if len(centres) != 1 or any(_is_metal(n.GetSymbol()) for n in centres[0].GetNeighbors()):
                continue
            centres[0].SetFormalCharge(-1)
            mol = chain.mol.GetMol()
            Chem.SanitizeMol(mol)
        except (_ParseError, ValueError, RuntimeError):
            continue
        return Chem.CanonSmiles(f"{_CATIONS[metal]}.{Chem.MolToSmiles(mol)}")
    return None


def _ammonium_salt(text: str) -> Optional[str]:
    """An ammonium salt with the cation written last ("HCO2NH4")."""
    from rdkit import Chem

    acid = _covalent(text[:-3] + "H") if text.endswith("NH4") else None
    if acid is None:
        return None
    mol = Chem.MolFromSmiles(acid)
    sites = mol.GetSubstructMatches(Chem.MolFromSmarts("[OX2H][$(C=O),$(S(=O)=O)]"))
    if len(sites) != 1:
        return None
    oxygen = mol.GetAtomWithIdx(sites[0][0])
    oxygen.SetFormalCharge(-1)
    oxygen.SetNumExplicitHs(0)
    return Chem.CanonSmiles(f"{_CATIONS['NH4']}.{Chem.MolToSmiles(mol)}")


def _split_anions(text: str):
    """Yield (rest, anion, count) for every anion that can end the text ("Cl3", "(BF4)2", "SO4")."""
    for anion in sorted(_ANIONS, key=len, reverse=True):
        match = re.fullmatch(rf"(.+?)(?:\({anion}\)(\d+)|{anion}(\d?))", text)
        if match:
            yield match.group(1), anion, int(match.group(2) or match.group(3) or 1)


def _complex_salt(text: str) -> Optional[str]:
    """A cationic complex and its counter-ions ("Pt(NH3)4Cl2", "Cu(MeCN)4PF6").

    The neutral ligands stand before the anions and fill the coordination sphere, unless the anion never binds. A
    chloride of an ammine complex takes what is left of six places ("Co(NH3)5Cl3").
    """
    from rdkit import Chem

    match = re.match(r"[A-Z][a-z]?", text)
    if not match or not _is_d_block(match.group()):
        return None
    for rest, anion, count in _split_anions(text):
        charge = -Chem.GetFormalCharge(Chem.MolFromSmiles(_ANIONS[anion]))
        for bound in range(count if anion in _HALOGENS else 1):
            try:
                chain = _assemble(_items(rest + (f"{anion}{bound}" if bound else "")),
                                  {k: v for k, v in _VALENCES.items() if k != match.group()}, charge * (count - bound))
            except (_ParseError, ValueError, KeyError, RuntimeError):
                continue
            metals = [a for a in chain.mol.GetAtoms() if chain.is_metal(a.GetIdx())]
            donors = _donors(metals[0]) if len(metals) == 1 else []
            if not donors or metals[0].GetDegree() + metals[0].GetNumExplicitHs() != len(donors) + bound:
                continue
            weak = any(d.GetSymbol() in ("C", "P", "S") for d in donors)
            symbol = metals[0].GetSymbol()
            full = len(donors) + bound == min(6, _coordination_number(symbol, donors, 0))
            ammine = all(d.GetSymbol() == "N" and d.GetTotalNumHs() == 3 for d in donors)
            if bound and not (full and ammine and symbol in ("Co", "Cr", "Rh", "Ir", "Ru")):
                continue
            if anion not in _FREE_ANIONS and (not full or weak):
                continue
            metals[0].SetFormalCharge(charge * (count - bound))
            mol = chain.mol.GetMol()
            Chem.SanitizeMol(mol)
            return Chem.CanonSmiles(".".join([Chem.MolToSmiles(mol)] + [_ANIONS[anion]] * (count - bound)))
    return None


def _metalate_salt(text: str) -> Optional[str]:
    """An anionic complex with its alkali cations or protons ("K2PtCl4", "NaCo(CO)4", "HAuCl4", "Me2CuLi")."""
    from rdkit import Chem

    match = re.fullmatch(r"(Li|Na|K|Rb|Cs|H)(\d?)([A-Z(].+)|([A-Z(].*?)(Li|Na|K)", text)
    if not match:
        return None
    cation, rest = match.group(1) or match.group(5), match.group(3) or match.group(4)
    count = int(match.group(2) or 1)
    try:
        chain = _assemble(_items(rest), _VALENCES, -count)
    except (_ParseError, ValueError, KeyError, RuntimeError):
        return None
    metals = [a for a in chain.mol.GetAtoms() if chain.is_metal(a.GetIdx())]
    if len(metals) != 1 or not count:
        return None
    around = {n.GetSymbol() for n in metals[0].GetNeighbors()}
    if not around <= {"C", *_HALOGENS} or (cation == "H" and not around <= set(_HALOGENS)):
        return None
    metals[0].SetFormalCharge(-count)
    mol = chain.mol.GetMol()
    Chem.SanitizeMol(mol)
    return Chem.CanonSmiles(".".join([_CATIONS.get(cation, "[H+]")] * count + [Chem.MolToSmiles(mol)]))


def _ester(text: str) -> Optional[str]:
    """The full ester of an oxoacid written with the acid's formula ("Me2SO4", "Et2CO3")."""
    match = re.fullmatch(r"\(?([A-Za-z0-9]+?)\)?(\d)([CSPB]O\d)", text)
    if not match or match.group(3) not in _ESTERS or int(match.group(2)) != _ESTERS[match.group(3)][0]:
        return None
    if match.group(1) != "CH3" and match.group(1) not in _GROUPS:
        return None
    return _covalent(f"({match.group(1)}O){match.group(2)}{_ESTERS[match.group(3)][1]}")


def _acid(anion: str, count: int) -> Optional[str]:
    """The neutral acid H(n)A of an oxoanion, halide or pseudohalide ("H2CO3", "HNO2")."""
    from rdkit import Chem

    mol = Chem.MolFromSmiles(_ANIONS[anion])
    if Chem.GetFormalCharge(mol) != -count:
        return None
    sites = [a for a in mol.GetAtoms() if a.GetFormalCharge() == -1
             and a.GetSymbol() in ("C", "N", "O", "S", *_HALOGENS)]
    sites += [a for a in mol.GetAtoms() if a.GetFormalCharge() == -2 for _ in range(2)]
    if len(sites) < count:
        return None
    for atom in sites[:count]:
        atom.SetFormalCharge(atom.GetFormalCharge() + 1)
        atom.SetNumExplicitHs(atom.GetNumExplicitHs() + 1)
    Chem.SanitizeMol(mol)
    return Chem.MolToSmiles(Chem.MolFromSmiles(Chem.MolToSmiles(mol)))


def _salt(text: str) -> Optional[str]:
    """Charge-separated SMILES for an ionic salt such as K2CO3 or Ca(OH)2."""
    from rdkit import Chem

    from .name_check import element_symbol

    match = _SALT.match(text)
    if not match:
        return None
    cation, n_cation, bracketed, n_bracketed, plain = match.groups()
    if bracketed:
        anion, n_anion = bracketed, int(n_bracketed)
    elif plain in _ANIONS:
        anion, n_anion = plain, 1
    else:
        split = re.match(r"^(.*?)(\d+)$", plain)
        if not split or split.group(1) not in _ANIONS:
            return None
        anion, n_anion = split.group(1), int(split.group(2))
    if anion not in _ANIONS:
        return None
    n_cation = int(n_cation) if n_cation else 1
    if cation == "H":
        return _acid(anion, n_cation) if n_anion == 1 else None
    ion = _CATIONS.get(cation)
    if ion is None:
        if anion not in _WEAK_LIGANDS or n_cation != 1 or not element_symbol(cation):
            return None
        ion = f"[{cation}+{n_anion}]"
    parts = [ion] * n_cation + [_ANIONS[anion]] * n_anion
    mol = Chem.MolFromSmiles(".".join(parts))
    if mol is None or sum(a.GetFormalCharge() for a in mol.GetAtoms()) != 0:
        return None
    return Chem.MolToSmiles(mol)


def _notation_counts(items) -> Dict[str, int]:
    """Element counts read directly from the notation, independent of bonding."""
    from collections import Counter

    from ..postconditions import formula_counts

    total: Counter = Counter()
    for item, count in items:
        kind, value = item
        if kind == "bracket":
            part = Counter(_notation_counts(value))
        elif kind == "element":
            part = Counter({value: 1})
        else:
            part = formula_counts(_unit_for(item, _VALENCES).mol)
        for element, n in part.items():
            total[element] += n * count
    return total


def _items(text: str, reverse: bool = False) -> list:
    tokens = _lex(text, reverse)
    if sum(1 for t in tokens if t[0] not in ("count", "(", ")")) < 2 and not text.startswith("("):
        raise _ParseError("a single symbol")
    items = _parse_items(tokens, 0, False)[0]
    # A vocabulary group on a metal is mostly a ligand such as dppe that the table lists as a carbon group.
    if any(kind == "superatom" for kind, _ in tokens) and _has_d_block(items):
        raise _ParseError("a ligand of unknown binding")
    return items


def _covalent(text: str, reverse: bool = False) -> Optional[str]:
    """SMILES of a formula read as one molecule; None when the valences do not work out."""
    from rdkit import Chem

    from ..postconditions import check_formula

    try:
        items = _items(text, reverse)
        mol = _assemble(items, _VALENCES).mol.GetMol()
        Chem.SanitizeMol(mol)
        counts = _notation_counts(items)
        if set(counts) <= {"C", "O"} or mol.HasSubstructMatch(Chem.MolFromSmarts(_NOT_COVALENT)):
            return None
        return Chem.MolToSmiles(mol) if check_formula(counts, mol).ok else None
    except (_ParseError, ValueError, KeyError, RuntimeError):
        return None


def _parse(text: str) -> Optional[str]:
    """Parse a condensed formula; None when it cannot be read with full confidence."""
    from rdkit import rdBase

    from .name_check import plain_alkyl

    text = plain_alkyl(text)
    with rdBase.BlockLogs():
        if _MOLECULAR_FORMULA.fullmatch(text):
            return None
        salt = _salt(text)
        if salt is not None:
            return salt
        split = _ALKYL_AFTER_ATOM.sub(r"\1|", text)
        readings = [_covalent(split), _covalent(split, reverse=True)]
        if split != text:
            metal = _covalent(text)
            if metal and any(_is_d_block(text[m.start():m.start() + 2]) for m in _ALKYL_AFTER_ATOM.finditer(text)):
                metal = None  # "PtBu2" is not evidence for platinum
            readings.append(metal)
        found = [smiles for smiles in dict.fromkeys(readings) if smiles]
        if found:
            return found[0] if len(found) == 1 else None
        return next(filter(None, (read(split) for read in (
            _onium_salt, _borate_salt, _ammonium_salt, _complex_salt, _metalate_salt, _ester))), None)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

# Quick-reject patterns: strings that look like IUPAC names or sentences.
_IUPAC_LIKE = re.compile(
    r"(?:^[a-z].*\s)"   # starts lowercase and has spaces → sentence/name
    r"|(?:amine$|acid$|ether$|oxide$|chloride$|bromide$|iodide$|"
    r"hydride$|phosphine$|carbonate$|aldehyde$|ketone$|alcohol$)",
    re.IGNORECASE,
)

# Quick-reject: too long to be a condensed formula
_MAX_FORMULA_LEN = 40


def resolve_condensed_formula(formula: str) -> Optional[str]:
    """Parse a condensed structural formula to canonical SMILES.

    Reads named groups (Ph, Et, tBu, NO2, CO2H, ...), the superatom
    abbreviation vocabulary, elements, hydrogens and bracketed groups with
    leading or trailing multipliers, and writes ionic salts (K2CO3, NaOtBu)
    as separate ions.

    Returns a canonical SMILES string, or ``None`` if parsing fails, the
    input doesn't look like a condensed formula, or the formula counted from
    the notation differs from that of the molecule built from it.

    This function is designed as a tier in the reagent resolution chain
    (between the reagent dictionary and OPSIN).  It returns ``None``
    quickly for inputs it can't handle, letting downstream tiers try.
    """
    if not formula or len(formula) > _MAX_FORMULA_LEN:
        return None

    clean = formula.strip()
    if not clean:
        return None

    # Skip things that look like IUPAC names or common names.
    if _IUPAC_LIKE.search(clean):
        return None

    # Skip things with multiple words (IUPAC names, reaction descriptions).
    if " " in clean or "|" in clean:
        return None

    return _parse(clean)

"""Compare a resolver's structure with what the name itself states.

A name often says more than a lookup checks: a formula states its composition,
"-d6" an isotope, "poly" a polymer, a short abbreviation that several compounds
may share it.  PubChem and the converter dictionaries ignore capitals, file a
polymer under its monomer and a complex as protonated pieces, so every hit of
every tier passes :func:`judge` before it is used.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from itertools import product
from typing import Optional

from .reagent_quality import nonmetal_radical_atoms
from .superatom_table import lookup_smiles

# --- spelling ---------------------------------------------------------------------------------

_GREEK = dict(zip("\u03b1\u03b2\u03b3\u03b4\u03b5\u03b6\u03b7\u03ba\u03bb\u03bc\u03bd\u03be\u03c0\u03c1\u03c3\u03c4\u03c7\u03c8\u03c9\u0394\u03a9\u00b5",
                  ("alpha beta gamma delta epsilon zeta eta kappa lambda mu nu xi pi rho sigma tau chi psi omega "
                   "delta omega mu").split()))
_PLAIN = str.maketrans({**_GREEK, **{c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2212"},
                        **{c: "'" for c in "\u2032\u2019\u02b9"}, "\u2033": "''", "\u00a0": " ",
                        **{chr(0x2080 + n): str(n) for n in range(10)}})


def plain(name: str) -> str:
    """The name as tables and converters spell it: Greek letters as words, plain dashes, primes and digits."""
    return " ".join(name.translate(_PLAIN).split())


# --- the composition a formula states -----------------------------------------------------------

# Ligands and protecting groups written inside formulas, beside the groups of the formula parser.
_GROUP_FORMULAS = {
    "Cp": "C5H5", "Cp*": "C10H15", "cod": "C8H12", "COD": "C8H12", "coe": "C8H14", "nbd": "C7H8",
    "dba": "C17H14O", "acac": "C5H7O2", "bpy": "C10H8N2", "phen": "C12H8N2", "ppy": "C11H8N", "py": "C5H5N",
    "dppm": "C25H22P2", "dppe": "C26H24P2", "dppp": "C27H26P2", "dppb": "C28H28P2", "dppf": "C34H28FeP2",
    "BINAP": "C44H32P2", "binap": "C44H32P2", "dme": "C4H10O2", "DME": "C4H10O2", "glyme": "C4H10O2",
    "TMEDA": "C6H16N2", "tmeda": "C6H16N2", "thf": "C4H8O", "THF": "C4H8O", "allyl": "C3H5", "pin": "C6H12O2",
    "TFA": "C2F3O2", "HMDS": "C6H18NSi2", "TES": "C6H15Si", "TBDPS": "C16H19Si", "SEM": "C6H15OSi",
    "MOM": "C2H5O", "PMB": "C8H9O", "Fmoc": "C15H11O2", "Alloc": "C4H5O2", "Troc": "C3H2Cl3O2", "Tr": "C19H15",
    "cPr": "C3H5",
}
_ALKYL = re.compile(r"(?:(?<![a-z])tert|(?<![a-z])sec|[tnisc])-(?=Bu|Pr)")
_ADDUCT = re.compile(r"\s*[\u00b7\u2022\u22c5*]\s*(?=\d*[A-Za-z(\[])|(?<=[A-Za-z0-9)\]])\.(?=\d*[A-Z(\[])")
_HYDRATE = re.compile(r"\s*(mono|di|tri|tetra|penta|hexa|hepta|octa|nona|deca)?hydrate$", re.I)
_MULTIPLES = ("mono", "di", "tri", "tetra", "penta", "hexa", "hepta", "octa", "nona", "deca")
_MAX_READINGS = 12


def plain_alkyl(text: str) -> str:
    """``t-Bu``, ``tert-Bu`` and ``i-Pr`` as the groups ``tBu`` and ``iPr``."""
    return _ALKYL.sub(lambda m: m.group()[0], text)


def _counts(formula: str) -> Counter:
    out: Counter = Counter()
    for symbol, number in re.findall(r"([A-Z][a-z]?)(\d*)", formula):
        out[symbol] += int(number or 1)
    return out


@lru_cache(maxsize=None)
def _atomic_numbers() -> dict[str, int]:
    from rdkit import Chem

    table = Chem.GetPeriodicTable()
    return {table.GetElementSymbol(z): z for z in range(1, 119)}


@lru_cache(maxsize=None)
def _vocabulary() -> dict[str, Counter]:
    """Element symbols, D and the named groups with the atoms each stands for."""
    from rdkit import Chem

    from .condensed_formula import _GROUPS

    # Astatine and francium are never meant: "HOAt" is a reagent.
    words = {symbol: Counter({symbol: 1}) for symbol in _atomic_numbers() if symbol not in ("At", "Fr")}
    words["D"] = Counter({"D": 1})
    for name, smiles in _GROUPS.items():
        words.setdefault(name, structure_composition(Chem.MolFromSmiles(smiles)))
    for name, formula in _GROUP_FORMULAS.items():
        words.setdefault(name, _counts(formula))
    # Groups that share their letters with an element (Pr, Ac, Ts) keep both readings.
    for name in ("Pr", "Ac", "Ts"):
        words[name + " group"] = structure_composition(Chem.MolFromSmiles(_GROUPS[name]))
    return words


def structure_composition(mol) -> Counter:
    """Atoms of a structure by symbol, deuterium as D and tritium as T; attachment points are not counted."""
    out: Counter = Counter()
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() == 1:
            out[{2: "D", 3: "T"}.get(atom.GetIsotope(), "H")] += 1
        elif atom.GetAtomicNum():
            out[atom.GetSymbol()] += 1
        if atom.GetTotalNumHs():
            out["H"] += atom.GetTotalNumHs()
    return out


def _add(a: Counter, b: Counter, times: int = 1) -> Counter:
    out = Counter(a)
    for key, number in b.items():
        out[key] += number * times
    return out


def _readings(text: str) -> list[Counter]:
    """Every composition the text can be read as, group by group; empty when it is not a formula."""
    words = _vocabulary()
    longest = max(map(len, words))

    @lru_cache(maxsize=None)
    def read(pos: int, closing: str) -> tuple:
        """((end, composition items), ...) of the text from ``pos`` up to ``closing`` or the end."""
        if pos == len(text):
            return () if closing else ((pos, ()),)
        if text[pos] in ")]":
            return ((pos + 1, ()),) if text[pos] == closing else ()
        units = []
        if text[pos] in "([":
            units = [(end, Counter(dict(items))) for end, items in read(pos + 1, ")" if text[pos] == "(" else "]") if items]
        for size in range(min(longest, len(text) - pos), 0, -1):
            word = text[pos:pos + size]
            units += [(pos + size, words[key]) for key in (word, word + " group") if key in words]
        found = {}
        for end, unit in units:
            digits = re.match(r"\d*", text[end:]).group()
            if digits and int(digits) == 0:
                continue
            for last, rest in read(end + len(digits), closing):
                total = _add(Counter(dict(rest)), unit, int(digits or 1))
                found.setdefault((last, tuple(sorted(total.items()))))
        return tuple(found)[:_MAX_READINGS]

    if len(text) > 60:
        return []
    return [Counter(dict(items)) for _, items in read(0, "") if items]


@lru_cache(maxsize=1024)
def _formula_readings(name: str) -> tuple:
    text = plain_alkyl(name)
    if not re.fullmatch(r"(?:[tins]Bu|[inc]Pr|[A-Z(\[])[A-Za-z0-9()\[\]*.\u00b7\u2022\u22c5 ]*", text) or re.search(r"[A-Za-z] [A-Za-z]", text):
        return ()
    parts = split_adduct(text) or [(1, text)]
    options = [[(count, reading) for reading in _readings(part)] for count, part in parts]
    out = []
    for choice in product(*options):
        total: Counter = Counter()
        for count, reading in choice:
            total = _add(total, reading, count)
        out.append(total)
    return tuple(out[:_MAX_READINGS])


def formula_compositions(name: str) -> tuple:
    """Compositions stated by a name that is written as a formula ("COCl2", "Pd(PPh3)4"), read by its capitals."""
    return _formula_readings(plain(name))


def pubchem_spellings(name: str) -> list[str]:
    """The name, and an isotope label in front ("13C-methanol") moved behind it as PubChem writes it."""
    match = re.fullmatch(r"[\[(]?(\d+[A-Z][a-z]?\d*)[\])]?-?([A-Za-z].*)", name)
    return [name, f"{match.group(2)}-{match.group(1)}"] if match and _ISOTOPE.match(match.group(1)) else [name]


def formula_key(name: str) -> Optional[tuple]:
    """Equal for a metal complex written with its ligands in another order ("PdCl2(PPh3)2", "Pd(PPh3)2Cl2").

    None for anything else: only a bracketed ligand beside a metal makes the spelling ambiguous enough to need it.
    """
    text = plain_alkyl(plain(name)).strip("[]") if "(" in name else ""
    units = re.findall(r"\(((?:[^()]|\([^()]*\))*)\)(\d*)|([A-Z][a-z]?)(\d*)", text)
    if not units or "".join(f"({a}){b}" if a else c + d for a, b, c, d in units) != text or units[0][0]:
        return None
    if not element_symbol(units[0][2]):
        return None
    return tuple(sorted((a or c, int(b or d or 1)) for a, b, c, d in units))


def split_adduct(name: str) -> Optional[list[tuple[int, str]]]:
    """``"CeCl3.7H2O"`` or ``"TBAF trihydrate"`` as (count, component) pairs, else None."""
    parts = [p for p in _ADDUCT.split(name) if p]
    if len(parts) > 1:
        pairs = [re.match(r"(\d*)\s*(.+)", p, re.S) for p in parts]
        return [(1 if k == 0 else int(m.group(1) or 1), p if k == 0 else m.group(2))
                for k, (p, m) in enumerate(zip(parts, pairs))]
    match = _HYDRATE.search(name)
    if match and match.group(1) and match.start():
        return [(1, name[:match.start()]), (_MULTIPLES.index(match.group(1).lower()) + 1, "H2O")]
    return None


# --- kinds of name --------------------------------------------------------------------------------

_POLYMER = re.compile(
    r"^poly\s*[(\[]|(?<![a-z])(?:co|ter|homo)?polymer|-(?:co|block|graft)-(?=poly|[(\[])|"
    r"^poly-?\s?(?:(?:tetrafluoro)?ethylene|styrene|propylene|vinyl|acryl|methacryl|methyl ?methacryl|lact|glycol|"
    r"caprolact|ester|ether|urethane|amide|imide|carbonate|aniline|pyrrole|thiophene|butadiene|isoprene|isobutylene|"
    r"dimethylsiloxane|siloxane|phosph|oxy|ethyleneimine|lysine|glutam|saccharide)", re.I)
_POLYMER_SHORT = re.compile(r"(?:PEG|PEO|PPG|PVP|PVC|PVA|PVDF|PMMA|PTFE|PDMS|PLGA|PLA|PCL|PET|PAN|PEI)(?:[- ]?\d+k?)?")

# Names of a family; no single structure answers to them.
_FAMILIES = {
    "josiphos": "a member by its code or systematic name, such as Josiphos SL-J001-1",
    "duphos": "the alkyl group and configuration, such as (R,R)-Me-DuPhos",
    "macmillan catalyst": "the generation and configuration, or the imidazolidinone's systematic name",
    "jacobsen catalyst": "the metal and configuration, such as (R,R)-Jacobsen's catalyst",
    "buchwald ligand": "the ligand itself, such as XPhos or SPhos",
}
_ENGLISH_HINT = ("Try the English or IUPAC name or the CAS number; give a SMILES only if the user or a source supplies it.")
_SMILES_ONLY = re.compile(r"[=#@\\/\[\]()]|[cnos]\d")


def refusal(name: str) -> Optional[str]:
    """Why a name cannot stand for one structure, before anything is looked up; None when it may."""
    family = _FAMILIES.get(re.sub(r"[\u2019']s\b|\s*ligands?$", "", name.lower()).strip())
    if family:
        return f"{name!r} is a family of compounds, not one structure; give {family}."
    if _POLYMER.search(name) or _POLYMER_SHORT.fullmatch(name):
        return (f"{name!r} names a polymer, and a resolver would return its monomer. Give the repeat unit as a SMILES "
                "with * at both ends, or name the monomer if that is what is meant.")
    return None


# Text at a reaction arrow that is a condition and not a chemical. The text comes from files, so no two parts of a
# pattern that stand side by side may match the same characters: a long run of digits would take minutes.
_CONDITION_PATTERNS = [
    re.compile(r"^-?\d+(?:\.\d*)?\s+.{0,2}C\b.*$"),             # temperature: "80 \u00b0C", "105 C", encoding issues
    re.compile(r"^-?\d+(?:\.\d*)?\s*[\u00b0\ufffd].*$"),     # temperature: "80\u00b0C", degree prefix
    re.compile(r"^(?:r\.?t\.?|room temperature)$", re.IGNORECASE),
    re.compile(r"^reflux$", re.IGNORECASE),
    re.compile(r"^refl\.?$", re.IGNORECASE),
    re.compile(r"^\d+(?:\.\d*)?(?:\s*(?:-|to)\s*\d+(?:\.\d*)?)?\s*(h|hrs?|hours?|mins?|minutes?|d|days?)$",
               re.IGNORECASE),  # time: "16 h", "2-4 h"
    re.compile(r"^\d+(?:\.\d*)?\s*(mol|wt)\s*%$", re.IGNORECASE),   # catalyst loading
    re.compile(r"^overnight$", re.IGNORECASE),
    re.compile(r"^o\.?n\.?$", re.IGNORECASE),
    re.compile(r"^\d+(?:\.\d*)?\s*(bar|atm|psi|torr|[kM]?Pa)$", re.IGNORECASE),  # pressure
    re.compile(r"^N[2\u2082]\s*(atm)?$"),                   # N2 atmosphere
    re.compile(r"^Ar\s*(atm)?$"),                           # argon atmosphere
    re.compile(r"^MW$", re.IGNORECASE),                     # microwave
    re.compile(r"^sealed\s+tube$", re.IGNORECASE),
    re.compile(r"^-?\d+\s+to\s+-?\d+", re.IGNORECASE),     # temp range: "-78 to RT", "0 to 25"
    re.compile(r"^-?\d+\s*(?:[\u00b0\ufffd]\s*)?(?:C\s+)?to\s+(?:RT|r\.?t\.?|-?\d+)", re.IGNORECASE),
    re.compile(r"^\d+(?:\.\d*)?\s*equiv?\.?$", re.IGNORECASE),  # equivalents
    re.compile(r"^\d+(?:\.\d*)?\s*eq\.?$", re.IGNORECASE),
    re.compile(r"^\d+\s*M$"),                               # molarity: "2 M"
    re.compile(r"^\d+(?:\.\d*)?\s*mL$", re.IGNORECASE),         # volume
    re.compile(r"^then$", re.IGNORECASE),
]


# The minus sign, the en dash and the one-character degree Celsius, as they are often typeset.
_TYPESET = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2103": "\u00b0C"})


def is_condition(text: str) -> bool:
    """True for a temperature, time, amount or atmosphere, which no converter has to be asked about."""
    text = text.translate(_TYPESET)
    return any(pattern.match(text) for pattern in _CONDITION_PATTERNS)


# The space keeps (1M)-, the descriptor of an axis, a part of the name.
_AMOUNT = re.compile(r"\d\s*(?:(?:mol|wt)\s*)?%|\(\s*[\d.]+\s+(?:equiv|eq|M|N|mmol|mol|mg|g|mL)\.?\s*\)")


def states_an_amount(text: str) -> bool:
    """True for "Pd(PPh3)4 (5 mol%)" or "K2CO3 (2 equiv)", which is no name a converter can read."""
    return bool(_AMOUNT.search(text))


def failure_hint(name: str) -> str:
    """The next step after a failed lookup."""
    if any(ch.isalpha() and ord(ch) > 0x24F for ch in plain(name)):
        return "Names must be in English. " + _ENGLISH_HINT
    return _ENGLISH_HINT


def is_smiles(text: str) -> bool:
    """True for text that can only be a SMILES, so it is not a name to look up."""
    from rdkit import Chem, rdBase

    if not _SMILES_ONLY.search(text) or formula_compositions(text):
        return False
    with rdBase.BlockLogs():
        return Chem.MolFromSmiles(text) is not None


def is_abbreviation(name: str) -> bool:
    """Letters only and mostly capitals ("CSA", "m-CPBA"), or a short lower-case run without a vowel ("dppm")."""
    match = re.fullmatch(r"(?:\d+-|[a-z]-)?([A-Za-z]{2,7})", name)
    if not match:
        return False
    letters = match.group(1)
    capitals = sum(ch.isupper() for ch in letters)
    return (capitals >= 2 and capitals * 2 > len(letters)) or bool(re.fullmatch(r"[b-df-hj-np-tv-xz]{3,6}", letters))


def is_acronym(name: str) -> bool:
    """Three or more capitals that may be read as a formula but usually are not one ("BOP", "HFIP")."""
    return bool(re.fullmatch(r"[A-Z]{3,}", name))


def element_symbol(name: str) -> Optional[str]:
    """The metal a bare symbol names; non-metals are not single atoms, and Ac, Pr, Ts are also groups."""
    z = _atomic_numbers().get(name)
    if z is None or name in ("Ac", "Pr", "Ts"):
        return None
    nonmetal = z in (1, 2, 5, 6, 7, 8, 9, 10, 14, 15, 16, 17, 18, 33, 34, 35, 36, 52, 53, 54, 85, 86)
    return None if nonmetal or z > 94 else name


def substituent(name: str) -> Optional[str]:
    """SMILES of a common protecting or alkyl group ("Boc", "SEM", "CF3") closed with hydrogen, else None.

    From the superatom vocabulary only named protecting groups and labels that are their own formula ("OMe") count:
    a rare label such as "MMS" is more often a reagent's abbreviation.
    """
    from rdkit import Chem

    from .condensed_formula import _GROUPS

    if name in _GROUPS and _GROUPS[name].count("*") == 1:
        return Chem.MolToSmiles(Chem.RemoveHs(Chem.MolFromSmiles(_GROUPS[name].replace("*", "[H]"))))
    mol = None if element_symbol(name) else Chem.MolFromSmiles(lookup_smiles(name) or "")
    if mol is None or not mol.GetNumAtoms():
        return None
    for atom in mol.GetAtoms():
        atom.SetNumExplicitHs(atom.GetNumExplicitHs() + atom.GetNumRadicalElectrons())
        atom.SetNumRadicalElectrons(0)
    closed = Chem.MolFromSmiles(Chem.MolToSmiles(mol))
    if name not in _GROUP_FORMULAS and not _adds_hydrogen(name, structure_composition(closed)):
        return None
    return Chem.MolToSmiles(closed)


def _adds_hydrogen(name: str, found: Counter) -> bool:
    """True when the structure is what the formula states with one more hydrogen."""
    return any(+_add(counts, Counter({"H": 1})) == +found for counts in formula_compositions(name))


# --- what a name asks of the structure --------------------------------------------------------------

_ISOTOPE = re.compile(r"(?<![A-Za-z0-9])(1[134]C|15N|1[78]O|18F|32P|35S|12[345]I|131I)(?![a-z])")
_BRACKET_ISOTOPE = re.compile(r"\[(\d+)([A-Z][a-z]?)\d*\]")
# The d of a fusion locant, thieno[3,2-d]pyrimidine, is a bond.
_DEUTERIUM = re.compile(r"-d(\d+)(?![A-Za-z0-9])|-d()(?![A-Za-z0-9]|[^\[]*\])|^d(\d+)-|\[D(\d*)\]")
_RADICAL_NAME = re.compile(r"radical|oxyl\b|TEMPO|PROXYL|nitroxide|picrylhydrazyl|^nitric oxide$|^nitrogen dioxide$", re.I)
_ION_NAME = re.compile(r"[+-]\)?$|\b(?:an|cat)?ion\b|(?:ate|ide|ium|yl)(?:\(\d?[+-]\d?\))?$", re.I)
_SALT_WORD = re.compile(r"hydrate|solvate|salt|hydro(?:chlor|brom|iod)ide|ate\b|complex|adduct|racem", re.I)


def _isotopes_missing(name: str, mol) -> Optional[str]:
    have = Counter((a.GetIsotope(), a.GetSymbol()) for a in mol.GetAtoms() if a.GetIsotope())
    wanted = [(int(re.match(r"\d+", label).group()), label.lstrip("0123456789")) for label in _ISOTOPE.findall(name)]
    wanted += [(int(mass), symbol) for mass, symbol in _BRACKET_ISOTOPE.findall(name)]
    for mass, symbol in wanted:
        if not have[(mass, symbol)]:
            return f"{mass}{symbol}"
    match = _DEUTERIUM.search(name)
    if match:
        count = int(next((g for g in match.groups() if g), 1))
        if have[(2, "H")] != count:
            return f"{count} deuterium"
    if re.search(r"deuter(?!on)", name, re.I) and not have[(2, "H")]:
        return "deuterium"
    return None


def broken_complex(name: str, smiles: str) -> Optional[str]:
    """What is wrong with a record that stores a transition-metal compound as loose, reprotonated pieces."""
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles)
    if mol is None or not any(21 <= z <= 30 or 39 <= z <= 48 or 57 <= z <= 80 for z in (a.GetAtomicNum() for a in mol.GetAtoms())):
        return None
    if mol.HasSubstructMatch(Chem.MolFromSmarts("[#15;+;!H0]")) and "phosphonium" not in name.lower():
        return "a protonated phosphine beside the metal"
    if any(Chem.MolToSmiles(part) == "C1CCCC1" for part in Chem.GetMolFrags(mol, asMols=True)):
        return "cyclopentane in place of a cyclopentadienyl ring"
    acid = Chem.MolFromSmarts("[$([OX2H]C=O),$([OX2H]S(=O)=O)]")
    if mol.HasSubstructMatch(acid) and not re.search(r"hydrogen|acid|\bbi(?:sulf|carb)", name, re.I):
        return "a free acid beside the metal instead of its salt"
    charge = Chem.GetFormalCharge(mol)
    if charge and not _ION_NAME.search(name):
        return f"a net charge of {charge:+d}"
    return None


def _listed(name: str, mol) -> Optional[list[str]]:
    """The names in a comma or semicolon list that a converter read as one mixture, else None."""
    from rdkit import Chem

    neutral = {Chem.MolToSmiles(part) for part in Chem.GetMolFrags(mol, asMols=True)
               if any(a.GetAtomicNum() == 6 for a in part.GetAtoms())
               and not any(a.GetFormalCharge() and not any(n.GetFormalCharge() for n in a.GetNeighbors())
                           for a in part.GetAtoms())}
    parts = [p.strip() for p in re.split(r";|,\s+|(?<=[a-z)])\s*,(?=[A-Za-z(])", name) if p.strip()]
    if len(neutral) < 2 or len(parts) < 2 or _SALT_WORD.search(name) or any(len(p) < 3 for p in parts):
        return None
    return parts


@dataclass(frozen=True)
class Verdict:
    """``ok`` uses the structure, ``doubt`` offers it as a low-confidence candidate, ``reject`` drops it."""

    status: str
    reason: str = ""


_OK = Verdict("ok")


def _formula_text(counts: Counter) -> str:
    order = [s for s in ("C", "H", "D") if counts[s]] if counts["C"] else []
    order += sorted(s for s in counts if s not in order and counts[s])
    return "".join(s + (str(counts[s]) if counts[s] > 1 else "") for s in order)


def _same_composition(stated: Counter, found: Counter) -> bool:
    if +stated == +found:
        return True
    # An empirical formula of a carbon-free solid ("P2O5") also stands for its molecule (P4O10).
    first = next(iter(stated))
    factor, rest = divmod(found[first], stated[first])
    return not rest and factor > 1 and not stated["C"] and _add(Counter(), stated, factor) == +found


def _differs_by_case(name: str, found: Counter) -> bool:
    """True when other capitals would make the name the formula of the structure ("PBS" and PbS)."""
    if len(name) > 8 or name.lower() == name:
        return False
    choices = [{ch.upper(), ch.lower()} for ch in name]
    if sum(len(c) > 1 for c in choices) > 6:
        return False
    return any(_same_composition(stated, found) for letters in product(*choices)
               for stated in formula_compositions("".join(letters)))


def formula_conflict(name: str, smiles: str) -> Optional[str]:
    """How a structure contradicts the composition that the capitals of a formula state, else None.

    A formula shouted in capitals ("CS2CO3") is not held to them here, because the caller found it by name.
    """
    from rdkit import Chem

    text = plain(name)
    if text == text.upper() and len(text) > 2:
        return None
    stated = formula_compositions(text)
    mol = Chem.MolFromSmiles(smiles) if stated else None
    if mol is None:
        return None
    found = structure_composition(mol)
    if any(_same_composition(counts, found) for counts in stated):
        return None
    return f"{_formula_text(found)} is not the composition {name!r} states"


def judge(name: str, smiles: str, tier: str) -> Verdict:
    """Decide whether a structure found for ``name`` can be what the name says."""
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return Verdict("reject", "the structure found cannot be read")
    found = structure_composition(mol)
    radical = nonmetal_radical_atoms(mol)
    if radical and not _RADICAL_NAME.search(name):
        group = "; the name is that of a substituent, so name the whole compound" if name.endswith("yl") else ""
        return Verdict("reject", f"the structure found is a radical on {radical[0]}{group}")
    missing = _isotopes_missing(name, mol)
    if missing:
        return Verdict("reject", f"the structure found does not carry the {missing} label")
    stated = formula_compositions(name)
    if any(_same_composition(counts, found) for counts in stated):
        return _OK
    if _adds_hydrogen(name, found):
        return Verdict("doubt", f"{name!r} names a substituent; the structure is that group closed with hydrogen")
    if (stated and not is_acronym(name)) or _differs_by_case(name, found):
        return Verdict("reject", f"the structure found is {_formula_text(found)}, which is not the composition the "
                                 "name states")
    broken = broken_complex(name, smiles)
    if broken:
        return Verdict("reject", f"the record found for this metal compound shows {broken}")
    parts = _listed(name, mol)
    if parts:
        return Verdict("reject", "the name lists several compounds; give them one at a time: " + "; ".join(parts))
    if tier == "secondary":
        return Verdict("doubt", "it comes from an unreviewed table")
    if tier == "condensed":
        return Verdict("doubt", "it was assembled from an abbreviation list")
    if is_abbreviation(name) and tier != "cas":
        return Verdict("doubt", "the abbreviation was found in one source only, and abbreviations are shared by "
                                "different compounds")
    return _OK

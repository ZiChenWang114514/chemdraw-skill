"""text_formatting.py — Shared chemical text formatting for ChemDraw CDXML.

One formatter for the free text of every figure: condition lines, titles,
captions, footnotes, table values and condensed labels. :func:`styled_runs`
splits a text into runs with these ChemDraw face codes:

  - 0  (plain)       — everything not listed below
  - 2  (italic)      — name prefixes (*n*-BuLi, *tert*-butyl, *N*-Boc) and stereodescriptors
  - 32 (subscript)   — atom counts of formulas (K2CO3, Pd2(dba)3), IC50, S_N2, t_1/2
  - 64 (superscript) — charges, isotope numbers, R-group numbers, sp3, unit exponents, powers of ten

A digit is an atom count only when the whole word reads as a formula, so names
such as B3LYP, P450 and C18 stay as typed. ChemDraw's own formula face (96) is
not used: it also lowers the digits of ">20:1", "~2 h" and "±5 °C".

Explicit markup wins over these rules and is not drawn: ``^{...}`` superscript,
``_{...}`` subscript, ``!{...}`` exactly as typed, and the short forms ``SO4^2-``,
``cm^2`` and ``88%^a``.
"""

from __future__ import annotations

import re
from typing import Iterable, Tuple


def xml_escape(data: str) -> str:
    """Escape &, < and > as xml.sax.saxutils.escape does, without that module's import cost."""
    return data.replace("&", "&amp;").replace(">", "&gt;").replace("<", "&lt;")


PLAIN, ITALIC, SUBSCRIPT, SUPERSCRIPT = "0", "2", "32", "64"

# Characters (for use inside [...]) that continue a word: Latin, Greek and Cyrillic letters and digits.
# \w also holds the letters of Chinese, Japanese and Korean, which follow a formula or a unit without a space.
_WORD = (r"A-Za-z0-9_\u00aa\u00b2\u00b3\u00b5\u00b9\u00ba\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02af"
         r"\u0370-\u052f\u2070-\u209c\u2126\u212b")
# Those scripts with their punctuation.
_CJK = r"\u2e80-\ud7af\uf900-\ufaff\uff00-\uffef"

# ---------------------------------------------------------------------------
# Explicit markup
# ---------------------------------------------------------------------------
_MARKUP_RE = re.compile(
    r"(?P<kind>[\^_!])\{(?P<braced>[^{}]*)\}"
    rf"|\^(?P<short>\d*[+\-−](?![{_WORD}])"
    r"|[+\-−]?\d+|[a-z](?:,[a-z])*(?![A-Za-z]))")
_MARKUP_FACES = {"^": SUPERSCRIPT, "_": SUBSCRIPT, "!": PLAIN}
_MASK = "\x00"  # stands for marked-up text while the automatic rules run

# ---------------------------------------------------------------------------
# Formulas: element symbols, group and ligand abbreviations, counts
# ---------------------------------------------------------------------------
_METALS = ("Li|Na|K|Rb|Cs|Be|Mg|Ca|Sr|Ba|Al|Ga|In|Tl|Sn|Pb|Bi|Sc|Ti|V|Cr|Mn|Fe|Co|Ni|Cu|Zn|Y|Zr|Nb|Mo|Tc|"
           "Ru|Rh|Pd|Ag|Cd|La|Ce|Pr|Nd|Sm|Eu|Gd|Tb|Dy|Ho|Er|Tm|Yb|Lu|Hf|Ta|W|Re|Os|Ir|Pt|Au|Hg|Th|U")
_NONMETALS = "H|D|He|B|C|N|O|F|Ne|Si|P|S|Cl|Ar|Ge|As|Se|Br|Kr|Sb|Te|I|Xe"
_GROUPS = (
    "nPr|iPr|nBu|iBu|sBu|tBu|tAm|Pr|Bu|Me|Et|Am|Pent|Hex|Hept|Oct|Ph|Bn|Bz|Ac|Piv|Ts|Ms|Ns|Tf|Cy|Cp\\*|Cp|Vi|"
    "Tol|tol|Mes|mes|Xyl|Dipp|Naph|Np|Fc|Py|py|All|Alloc|Boc|Cbz|Fmoc|Troc|Teoc|TMS|TES|TBS|TIPS|TBDPS|TBDMS|"
    "SEM|MOM|PMB|DMB|Trt|Tr|TBA|TMP|HMDS|pin|Pin|cat|neop|nep|dan|dba|cod|coe|nbd|acac|hfac|bpy|dtbbpy|phen|ppy|"
    "en|dppm|dppe|dppp|dppb|dppf|dcype|binap|BINAP|dme|DME|thf|THF|dmso|DMSO|OAc|OTf|R|Ar|Ln|Nu")
_COUNT = r"(?:\d+\.\d+|[2-9]|[1-9]\d|1[0-4]\d)n?"
# L (ligand) needs a metal, a halide or a bracket before it, and M (metal) opens a formula:
# B3LYP, PM6, MCF7 and HL60 are names.
_FORMULA_RE = re.compile(
    rf"(?:M(?=\d|X|L|[OHFSI]\d|Cl|Br)(?:{_COUNT})?)?"
    rf"(?:(?:{_GROUPS}|{_METALS}|{_NONMETALS}|(?<!O)X"
    rf"|(?:(?<=[MX)\]])|(?<=[A-Z][a-z])|(?<=[Xlr)\]FI]\d))L)(?:{_COUNT})?)*")
# A lone element with a count is a species only for these; C18, F254 and P450 are names, C2 is a position.
_LONE_COUNTS = {"H": {"2"}, "D": {"2"}, "O": {"2", "3"}, "N": {"2", "3"}, "F": {"2"}, "I": {"2", "3"},
                "S": {"8"}, "P": {"4"}, "C": {"60", "70"}}
# Names that would also parse as formulas.
_NAMES = frozenset("U2OS COS7 PC3 PC9 PC12 OP9 BP86 PW91 NOS2 NOS3 PI3K SH3 CB2 CK2 SKOV3 DH5 Cy3 Cy5 Cy7 "
                   "COVID19".split())
# "La0.6Sr0.4CoO3" is one word; the point of "CuSO4.5H2O" separates two.
_WORD_RE = re.compile(r"[A-Za-z0-9\u0370-\u03ff]+(?:\*[A-Za-z0-9]*|(?<=\d)\.(?=\d)(?!\d*H2O)[A-Za-z0-9]+)*")
_R_NUMBER_RE = re.compile(r"(?:R|Ar)(\d)(?!\d)")

# ---------------------------------------------------------------------------
# Charges
# ---------------------------------------------------------------------------
_ANIONS = frozenset("H D F Cl Br I OH HO SH CN SCN OCN MeO EtO iPrO tBuO PhO AcO TsO TfO RO ArO".split())
# A charge ends its token ("K2CO3-mediated" and "A+B" carry none), and the hyphen of
# "Pd-/Cu-catalyzed" or "Ir- and Ni-catalysed" is suspended, not a charge.
_SUSPENDED = (r"(?:\s*[,/]\s*[A-Z][A-Za-z0-9]*-)*(?:\s*/\s*|,?\s+(?:and|or|to)\s+)[A-Z][A-Za-z0-9]*-[a-z]{2}")
_SIGN = rf"(?:\+|[\-−](?!{_SUSPENDED}))(?![{_WORD}(\[\x00])"
_SIGN_RE = re.compile(_SIGN)
# Chinese, Japanese and Korean also write a hyphen or a plus sign straight before the next word, as in
# "K2CO3-mediated", "MeO-benzene" or "Na + liquid ammonia". There a sign is a charge only on an ion that
# cannot be read otherwise, or when the next word speaks of an ion.
_SURE_CATION_RE = re.compile(r"[HD]|(?:H|D|Me|Et|Pr|Bu|Ph)(?:4(?:N|P|As|Sb)|3(?:O|S|Se|C))"
                             r"|(?:N|P|As|Sb)(?:H|D|Me|Et|Pr|Bu|Ph)4")
_SURE_ANION_RE = re.compile(r"HCO3|HSO[34]|H2PO4|NO3|(?:Cl|Br|I)O[34]|ClO2|MnO4|[BP]F[46]|(?:As|Sb)F6|BH4|BPh4|AlH4|"
                            r"(?:Al|Fe|Au|Ga)Cl4|(?:I|Br)3")
_CATION_RE = re.compile(r"Li|Na|K|Rb|Cs|Cu|Ag|Au|Tl|Cl|Br|I|NO2?")
_ANION_RE = re.compile(r"N3|NO2|(?:CF3|CH3|Me|Ph|H)CO2|CF3SO3|S2|Se2|Te2")
# "ion", but not "ionic liquid"
_ION = (
    r"(?:[\u9634\u9633\u8ca0\u8d1f\u6b63\u9670\u967d]|\u914d)?[\u79bb\u96e2]\u5b50(?!\u6db2)|(?:\u9670"
    r"|\u967d)?\u30a4\u30aa\u30f3(?!\u6db2)|[\uc74c\uc591]?\uc774\uc628")
# After either sign: "attack", "salt" (not "hydrochloric acid" or "brine"), "solution", "concentration",
# "content", "activity", "channel", "pump", "gradient", "influx", "efflux", "transport", "conduction",
# "conductivity", "diffusion", "insertion", "extraction", "coordination", "trapping", "dissociation", "leaves",
# "present", "takes part", "dependent", "catalysis", "promoted", "mediated", the possessive and case particles,
# and "and" and "or".
# The agents made from these words ("catalyst", "chelator") are reagents.
_ATTACK = (
    r"[\u8fdb\u9032]\u653b|\u653b[\u51fb\u64ca\u6483]|\uacf5\uaca9")
_ION_TOPIC = (
    r"[\u76d0\u9e7d](?![\u9178\u6c34\u6790\u6d74\u6865\u6a4b])"
    r"|\u5869(?![\u9178\u6c34\u6790\u6d74\u57fa\u5316\u6a4b])|\uc5fc(?![\uc0b0\uae30\ud654])|\u6eb6\u6db2"
    r"|\u6c34\u6eb6\u6db2|\uc6a9\uc561|[\u6d53\u6fc3]\u5ea6|\ub18d\ub3c4|\u542b\u91cf|\u6d3b\u5ea6|\u901a\u9053"
    r"|\u30c1\u30e3\u30cd\u30eb|\u6cf5|\u68af\u5ea6|\u5185\u6d41|\u5916\u6d41|[\u8f6c\u8f49][\u8fd0\u904b]"
    r"|[\u4f20\u50b3][\u8f93\u8f38\u5bfc\u5c0e]|[\u8f93\u8f38][\u8fd0\u904b]|[\u5bfc\u5c0e]\u4f53"
    r"|[\u7535\u96fb][\u5bfc\u5c0e]|\u4f1d\u5c0e|[\u6269\u64f4][\u6563]|\u62e1\u6563|\u5d4c\u5165"
    r"|\u5d4c[\u8131\u51fa]|\u8131\u5d4c|\u8131\u51fa|\u63d2[\u5c42\u5c64]|\u914d\u4f4d(?![\u4f53\u9ad4\u5b50])"
    r"|\u6355[\u83b7\u7372]|\u89e3[\u79bb\u96e2]|[\u79bb\u96e2]\u53bb(?!\u57fa)|\u5b58\u5728"
    r"|[\u53c2\u53c3][\u4e0e\u8207\u52a0]|\u4f9d[\u8d56\u8cf4]|\u50ac\u5316|\u89e6\u5a92|\u4fc3[\u8fdb\u9032]"
    r"|\u4ecb[\u5bfc\u5c0e]|\u7684|[\u548c\u4e0e\u8207\u6216\u53ca]|\u4ee5\u53ca"
    r"|[\u306e\u3092\u304c\u306f\u306b\u3067]|[\uc744\ub97c\uc740\ub294\uc758]")
# "transfer", "migration", "exchange" and "binding" follow a cation; after a hyphen they may be those of an atom
# or a group. "nucleophilic" follows an anion; after a plus sign it opens the name of the next reagent.
_CATION_TOPIC = (
    r"[\u8f6c\u8f49]\u79fb|[\u8fc1\u9077]\u79fb|\u79fb\u52d5|\u4ea4[\u6362\u63db]|[\u7ed3\u7d50]\u5408")
_ANION_TOPIC = (
    r"[\u4eb2\u89aa]\u6838|\u6c42\u6838")
_AGENT = r"(?!\u5242|\u5291|\u5264)"
_ION_WORD_RE = re.compile(_ION)
_ATTACK_WORD_RE = re.compile(rf"{_ION}|{_ATTACK}")
_CATION_WORD_RE = re.compile(rf"{_ION}|(?:{_ATTACK}|{_ION_TOPIC}|{_CATION_TOPIC}){_AGENT}")
_ANION_WORD_RE = re.compile(rf"{_ION}|(?:{_ATTACK}|{_ION_TOPIC}|{_ANION_TOPIC}){_AGENT}")
# "and", "or", a slash or an enumeration comma between two ions or two prefixes
_LISTED_RE = re.compile(r"\s*(?:[\u548c\u4e0e\u8207\u6216\u53ca\u3001/]|\u4ee5\u53ca)\s*(?=[A-Za-z(\[])")
# A hyphen after a square bracket: "X-catalysed", "-mediated", "-promoted", "-supported".
_BY_RE = re.compile(
    r"(?:\u50ac\u5316|\u89e6\u5a92|\u4ecb[\u5bfc\u5c0e]|\u4fc3[\u8fdb\u9032]|[\u8d1f\u8ca0][\u8f7d\u8f09]|\u62c5\u6301)")
# A mass spectrometry adduct, "[M+H]+", and the ligands that join two metals in a neutral dimer, "[Ir(cod)Cl]2".
_ADDUCT_RE = re.compile(r"\d?M(?:[+\-−]|$)")
_BRIDGE_RE = re.compile(r"Cl|Br|I(?![nr])|OH(?!2)|OMe|OEt|OAc|SR")
_HOMOLEPTIC_RE = re.compile(rf"(?:{_METALS}|{_NONMETALS})(?:\([^()]*\)|[A-Z][a-z]?)[3-9]")
_ONIUM_RE = re.compile(r"4(?:N|P|As|Sb)$|3(?:S|Se|O|C)$")
_METAL_RE = re.compile(rf"({_METALS})([2-7]?)")
_BRACKET_CHARGE_RE = re.compile(rf"\](\d?{_SIGN})")

# ---------------------------------------------------------------------------
# Isotopes. A glued 11C, 13C or 14C is a label, never a temperature, unless a
# range, a sign or "at" shows that it is one ("10-14C").
# ---------------------------------------------------------------------------
_CARBON_ISOTOPE = (rf"(?<![{_WORD}.])(?<!^[-−])(?<![\s\d][-–−])(?<![\dC] to )(?<!\bat )"
                   r"(?:1[134]|12(?=C/1[34]C)|(?<=1[134]C/)12)C(?![a-z])")
_ISOTOPE_CONTEXT = r"(?=\s*NMR|\{|\]|=|[HO]\d?|\d|\s*(?:label|enriched|satellite)|[-–]label|[-–/]\d+[A-Z]|,\s*\d+\s*MHz)"
_ISOTOPE_RES = tuple(re.compile(p) for p in (
    r"(?:(?<=\[)|(?<=\[U-)|(?<=\[\d\d[A-Z],))(\d{1,3}m?)(?=(?:[A-Z][a-z]?)\d{0,2}[\],])",  # [13C]MeI, [13C,15N]
    rf"(?={_CARBON_ISOTOPE})(\d+)",
    rf"(?<![{_WORD}.])([123])(?=H(?:\s*NMR|\{{|\}}|\s*label|[-–/]\d+[A-Z]|,\s*\d+\s*MHz))",
    rf"(?<![{_WORD}.])(10|11|15|17|18|19|29|31|77|119|195)(?=(?:B|N|O|F|Si|P|Se|Sn|Pt){_ISOTOPE_CONTEXT})",
))

# ---------------------------------------------------------------------------
# Units with exponents, powers of ten, hybrid orbitals, hapticity
# ---------------------------------------------------------------------------
_UNIT = (r"(?:[kmcdnpfµμ]?(?:mol|m|g|L|l|s|A|W|V|J|Pa|M|eq|C|F|S|N)|K|h|min|d|[kMG]?Hz|k?eV|k?cal|m?bar|atm|Å|"
         r"m?[AW]h|equiv|Ω|photons?)")
_EXPONENT_RE = re.compile(rf"(?<![A-Za-zÅΩµμ])({_UNIT})([-−]?[1-4])(?![{_WORD}]|\.\d|\s+\1\b)")
_LENGTH_RE = re.compile(r"(?:[cmnpdkµμ]?m|Å)")
_AFTER_UNIT = re.compile(rf"(?:^|[\d\s/(·.×]){_UNIT}(?:[-−]?\d|\x00+)?[\s·./]*$")
_AFTER_NUMBER = re.compile(r"(?:\d\s?|/\s?|%\s|\x00\s?)$")
_POWER_RE = re.compile(
    rf"(?:(?<=[×·])|(?<=[×·]\s)|(?<=\dx)|(?<=\dx\s)|(?<=\sx\s))10([-−]\d{{1,2}})(?![{_WORD}])"
    rf"|(?<![{_WORD}.])10([-−]\d)(?=\s*(?:M|mol|mbar|Torr|Pa|S\s*cm|s[-−]1)(?![{_WORD}]))")
_SUPERSCRIPT_RES = (
    re.compile(r"(?<![A-Za-z])C?sp([1-3])(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z])sp([1-3])d([1-3])?(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])[ηκ](\d)(?!\d)"),
)
# Subscripts that are not atom counts.
_SUBSCRIPT_RES = (
    re.compile(r"(?<![A-Za-z0-9])(?:IC|EC|LD|LC|GI|CC|DC|ED|ID|TD|MIC)(50|90|99)(?!\d)"),
    re.compile(r"(?<![A-Za-z0-9])S([NE])(?:[12]'?|Ar|i)(?![A-Za-z0-9])"),
    re.compile(rf"(?<![A-Za-z0-9])[tE](1/2)(?![{_WORD}/])"),
    re.compile(r"(?<![A-Za-z0-9])k([HD])/k([HD])(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])C(n)H(2?n(?:[+\-−]\d)?)"),
    re.compile(r"(?<=-)d(\d{1,2})(?![A-Za-z0-9])"),  # DMSO-d6
)
_DESCRIPTOR_RE = re.compile(
    r"(?<![A-Za-z])\((?:\d*[a-z]?[RSEZ])(?:,\s*\d*[a-z]?[RSEZ])*\)"
    rf"|(?<![{_WORD}/])(?:E/Z|Z/E|R/S)(?![{_WORD}/])")

# ---------------------------------------------------------------------------
# Italic prefixes of organic nomenclature: prefix -> what must follow it.
# ---------------------------------------------------------------------------
_ALKYL = r"(?=(?:Pr|Bu|Am|Pent|Hex|Hept|Oct|Non|Dec|C\d|prop|but|pent|hex|hept|oct|non|dec|undec|dodec|amyl|alk))"
_NAME = r"(?=[A-Za-z0-9(])(?!(?:type|value|block|group|factor|shaped|rate|doped|rich|bound|cent|donor|atom|termin|hetero|ligand|Markovnikov)"
_ARENE = _NAME + r"|n\b)(?=[A-Za-z(]{2}|[A-Z(])"
_DESCRIBED = _NAME + r"|[A-Z][a-z]?\b)"
# A heteroatom locant needs a group or a name after it: C-H, N-H and C-N are bonds.
_LOCANT = (_NAME + rf"|(?!(?:Ac|Pr|Ts|Np)\b)(?:{_METALS}|{_NONMETALS})(?![A-Za-z0-9]))")
_ITALIC_RULES: dict[str, str] = {
    "tert-": _NAME + ")", "sec-": _NAME + ")", "iso-": _NAME + ")",
    "n-": _ALKYL, "t-": _ALKYL, "s-": r"(?:" + _ALKYL + r"|(?=cis|trans))", "i-": _ALKYL,
    "o-": _ARENE, "m-": _ARENE, "p-": _ARENE,
    "cis-": _NAME + ")", "trans-": _NAME + ")", "rac-": _NAME + ")", "meso-": _NAME + ")",
    "syn-": _NAME + ")", "anti-": _NAME + ")", "exo-": _NAME + ")", "endo-": _NAME + ")",
    "R-": _DESCRIBED, "E-": _DESCRIBED, "Z-": _DESCRIBED,
    "N-": _LOCANT, "O-": _LOCANT, "S-": _LOCANT, "P-": _LOCANT, "C-": _NAME + r")(?=[a-z])",
}
ITALIC_PREFIXES: list[str] = list(_ITALIC_RULES)
_ITALIC_RE = re.compile(
    r"(?:(?<![^\s,;/(\[{+·•:\-–\x00" + _CJK + r"])|(?<=O)(?=[nsti]-))"
    r"(?:(?:[NOSCP]'?,)+[NOSCP]'?-(?=[A-Za-z(])|"
    + "|".join(re.escape(prefix) + rule for prefix, rule in _ITALIC_RULES.items()) + ")")

# Notation used in reaction conditions: temperature, room temperature, times.
# The number must not be glued to a preceding word character, so formulas such
# as "H2C" or "C10H21Br" are never read as temperatures.
# ---------------------------------------------------------------------------
_TEMPERATURE_RE = re.compile(rf"(?<![{_WORD}.])([-−]?\d+(?:\.\d+)?)(\s*)(°|deg(?:rees?)?\.?)?\s*C(?![{_WORD}])")
_CARBON_ISOTOPE_RE = re.compile(_CARBON_ISOTOPE)
# What follows a bare "C" that means carbon, coulombs or a battery rate: "2 C–C bonds", "0.1 C passed".
_CARBON_AFTER_RE = re.compile(
    r"-(?!\d|rt\b)|\s*[A-Z]{2}|\s*[-–—=≡]\s*[A-Z]"
    r"|\s+(?:atom|bond|rate|passed|unit|cent|chain|signal|peak|site|position|nucle)")
# The same before Chinese and Japanese text. Carbon: "atom", "bond", "ring" (not "environment" or "cyclohexane"),
# "chain", "fragment", "skeleton", "synthon", "unit", "centre", "bridge", "sugar", "acid" (not "acidic"),
# "alcohol", "alkane", "extension". Battery: "rate", "cycling", "charge", "discharge", "current", "capacity".
_CARBON_WORDS = (
    r"\u539f\u5b50|[\u952e\u9375]|\u7d50\u5408|[\u73af\u74b0](?![\u5883\u5df1\u620a\u5e9a\u8f9b\u6c27])"
    r"|[\u957f\u9577\u77ed\u76f4\u652f]?[\u94fe\u93c8\u9396]|\u78b3(?!\u9178)|\u7247\u6bb5|\u9aa8\u67b6"
    r"|\u5408\u6210\u5b50|\u780c[\u5757\u584a]|[\u5355\u55ae][\u5143\u4f4d]|\u4e2d[\u5fc3\u95f4\u9593]\u4f53?"
    r"|\u6865|\u6a4b|\u4fe1[\u53f7\u865f]|\u5cf0|[\u53f7\u865f]?\u4f4d|\u6838(?!\u9178)|\u7cd6(?!\u5316)"
    r"|[\u7fa7\u8102]?\u9178(?![\u5316\u6027\u89e3\u6d17])|\u9187(?!\u89e3)|\u919b|\u916e|\u70c3|\u70f4"
    r"|[\u70f7\u70ef\u7094]|\u5bcc\u52d2|\u540c\u7cfb|\u589e[\u957f\u9577]|\u5ef6[\u957f\u9577]"
    r"|[\u6807\u6a19][\u8bb0\u8a18]")
_RATE_WORDS = (
    r"\u500d\u7387|\u901f\u7387|[\u957f\u9577]?\u5faa[\u73af\u74b0](?!\u6c34)|\u30b5\u30a4\u30af\u30eb"
    r"|\u5feb?[\u5145\u653e][\u7535\u96fb]|\u5feb[\u5145\u653e]|\u6052\u6d41|[\u7535\u96fb]\u6d41|\u5bb9\u91cf")
_CJK_COUNT_RE = re.compile(
    rf"\s*(?:\u7684|\u306e|[\u4e0b\u65f6\u6642]|\u6052\u6d41|\u9ad8)*(?:{_CARBON_WORDS}|{_RATE_WORDS})")
_BATTERY_RE = re.compile(rf"{_RATE_WORDS}|[\u7535\u96fb]\u6c60|mA\s?h|(?<![\d.])\d\.\d+\s?C(?![A-Za-z])")
# Words after a temperature: "heated", "stirred", "reacted", "refluxed", "kept", "dried", "calcined", "annealed",
# "sintered", "bath", "incubated", "cultured", "overnight", "added", "quenched", "cooled", "stored" and the like;
# "under", "when", "after", "about", "environment" and the particles "at" and "to" say less.
_HEATED = (
    r"\u52a0[\u70ed\u71b1]|[\u6405\u652a]\u62cc|\u64b9\u62cc|\u53cd[\u5e94\u61c9\u5fdc]|\u56de\u6d41"
    r"|\u9084\u6d41|\u4fdd[\u6e29\u6eab\u6301\u5b58]|[\u7ef4\u7dad]\u6301|\u5e72\u71e5|\u4e7e\u71e5|\u70d8"
    r"|[\u7145\u7119\u707c]|\u9000\u706b|[\u70e7\u71d2\u713c]|[\u70ed\u71b1]|[\u6052\u6c34\u6cb9\u51b0]?\u6d74"
    r"|\u51b0\u7bb1|\u5b75|\u6e29\u80b2|\u57f9[\u517b\u990a]|[\u8fc7\u904e]\u591c|\u6052[\u6e29\u6eab]"
    r"|[\u9759\u975c]\u7f6e|\u653e\u7f6e|[\u8001\u9648\u9673]\u5316|\u6ef4\u52a0|\u52a0\u5165"
    r"|[\u6dec\u731d][\u706d\u6ec5]|\u51b7|\u5347[\u6e29\u6eab]|\u964d[\u6e29\u6eab]"
    r"|[\u9884\u9810][\u70ed\u71b1]|\u9176\u5207|[\u8bf1\u8a98][\u5bfc\u5c0e]|\u805a\u5408(?!\u7269)"
    r"|\u56fa\u5316|\u84b8|[\u51cf\u6e1b][\u538b\u58d3]|\u771f\u7a7a|[\u79bb\u96e2]\u5fc3"
    r"|[\u50a8\u5132\u8d2e\u8caf]\u5b58|[\u7ed3\u7d50\u91cd]\u6676|\u91cd[\u7ed3\u7d50]\u6676"
    r"|\u6c34[\u70ed\u71b1\u89e3]|\u6eb6|[\u5904\u8655]\u7406|[\u73af\u74b0]\u5883")
_AT = (
    r"\u5de6\u53f3|\u4ee5[\u4e0b\u4e0a]|[\u6761\u689d]\u4ef6|[\u4e0b\u65f6\u6642\u540e\u5f8c]|[\u3067\u306b]"
    r"|\u304b\u3089|\u307e\u3067|\uc5d0\uc11c")
_HEATED_RE = re.compile(rf"(?:{_AT})*(?:{_HEATED})")
_AT_RE = re.compile(_AT)
# "heated to", "cooled to", "temperature", or a range from 0
_HEATED_TO_RE = re.compile(
    r"(?:(?:[\u6e29\u6eab\u70ed\u71b1]|\u51b7[\u5374\u537b]?|[\u6e29\u6eab]\u5ea6)[^\s\d\uff0c\u3002\uff1b\u3001]{0,2}"
    r"|(?<![\d.])0\s*(?:°\s*C)?\s*[-–~\uff5e])\s*$")
_ROOM_TEMP_RE = re.compile(rf"(?<![{_WORD}])(?:r\.t\.|RT|room\s+temp(?:erature)?\.?)(?![{_WORD}])")
_HOURS_RE = re.compile(rf"(?<![{_WORD}.])(\d+(?:\.\d+)?)\s*(?:hrs?|hours?)(?![{_WORD}])")
_MINUTES_RE = re.compile(rf"(?<![{_WORD}.])(\d+(?:\.\d+)?)\s*(?:mins|minutes?)(?![{_WORD}])")


def _is_glued_temperature(text: str, start: int, end: int, value: float) -> bool:
    """Whether the "n C" of text[start:end], straight before Chinese, Japanese or Korean text, is a temperature.

    A carbon count or a battery rate can be any small number, so those need a word that speaks of a temperature.
    """
    if value <= 0:
        return True
    if value < 10 and not value.is_integer():
        return False
    if _HEATED_RE.match(text, end) or _HEATED_TO_RE.search(text[:start]):
        return True
    return not _BATTERY_RE.search(text) and (value >= 50 or (value >= 10 and bool(_AT_RE.match(text, end))))


def _temperature(m: re.Match) -> str:
    number, space, degree = m.groups()
    if not degree:
        text = m.string
        rate = not space and ("." in number or text[:m.start()].endswith("C/")
                              or bool(re.match(r"/\d+(?:\.\d+)?C(?![A-Za-z])", text[m.end():])))  # 0.2C, 0.5C/1C
        if (rate or _CARBON_ISOTOPE_RE.match(text, m.start()) or _CARBON_AFTER_RE.match(text, m.end())
                or _CJK_COUNT_RE.match(text, m.end())):
            return m.group(0)
        if re.match(r"\w", text[m.end():]) and not _is_glued_temperature(
                text, m.start(), m.end(), float(number.replace("−", "-"))):
            return m.group(0)
    return f"{number} °C"


def normalize_condition_text(text: str) -> str:
    """Write temperatures, room temperature and times the way papers do.

    "80 C" / "80C" / "80 deg C" -> "80 °C"; "RT" / "r.t." / "room temperature"
    -> "rt"; "12 hr" / "12 hours" -> "12 h"; "30 mins" -> "30 min". Anything
    else, including formulas, isotope labels ("[13C]MeI"), carbon counts and text
    inside explicit markup, is returned unchanged, and the result is stable when
    normalised again.
    """
    out, at = [], 0
    for m in [*_MARKUP_RE.finditer(text), None]:
        piece = text[at:m.start() if m else len(text)]
        piece = _ROOM_TEMP_RE.sub("rt", piece)
        piece = _TEMPERATURE_RE.sub(_temperature, piece)
        piece = _HOURS_RE.sub(lambda n: f"{n.group(1)} h", piece)
        out.append(_MINUTES_RE.sub(lambda n: f"{n.group(1)} min", piece))
        if m:
            out.append(m.group(0))
            at = m.end()
    return "".join(out)


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

def _is_formula(text: str, start: int, end: int, joined: bool) -> bool:
    """Whether text[start:end] reads as a formula; ``joined`` when a bracket or isotope adjoins it."""
    body = text[start:end]
    if body in _NAMES or not _FORMULA_RE.fullmatch(text, start, end):
        return False
    lone = re.fullmatch(r"([A-Z])(\d+)", body)
    if not lone or (joined and lone[1] != "D"):
        return True
    return lone[2] in _LONE_COUNTS.get(lone[1], ())


def _own_charge(text: str, start: int, end: int) -> bool:
    """Whether the digits that end text[start:end] hold a count and a charge, as in SO42- and Fe(CN)63-.

    Au24, Li4Ti5O12, Ca12Al14O33 and Au38(SR)24 are counts only: the atoms that carry the charge surround
    other atoms, and outnumber them.
    """
    digits = re.search(r"(?<!\d)([2-9]|\d\d)[234]$", text[start:end])
    if not digits:
        return False
    whole = re.search(r"[A-Za-z0-9()*]*$", text[:start + digits.start()])[0]
    bare = re.sub(r"^\d+|\([^()]*\)", lambda m: "()" if m[0][0] == "(" else "", whole)
    if re.search(r"[CHD]$", bare) or len(re.findall(r"[A-Z][a-z]?|\(\)", bare)) < 2:
        return False
    return all(int(n) <= int(digits[1]) for n in re.findall(r"\d+", bare))


def _is_bracket_ion(text: str, close: int, sign: re.Match) -> bool:
    """Whether the sign after the square bracket closed at ``close``, and a digit before it, is its charge."""
    if _numeric_bracket(text, close):  # [2]-rotaxane
        return False
    opened, depth = close, 0
    while opened >= 0:
        depth += {"]": 1, "[": -1}.get(text[opened], 0)
        if not depth:
            break
        opened -= 1
    inside, digit = text[opened + 1:close], sign.start() > close + 1
    if _ADDUCT_RE.match(inside) or _ION_WORD_RE.match(text, sign.end()):
        return True
    if sign[0] != "+" and _BY_RE.match(text, sign.end()):
        return False
    if digit:
        return not _BRIDGE_RE.search(inside) or bool(_HOMOLEPTIC_RE.fullmatch(inside))
    sure = _SURE_CATION_RE if sign[0] == "+" else _SURE_ANION_RE
    topic = _CATION_WORD_RE if sign[0] == "+" else _ANION_WORD_RE
    paired = text[opened - 1:opened] == "]"  # [bmim][PF6] is neutral
    return not paired and bool(sure.fullmatch(inside) or topic.match(text, sign.end()))


def _charge_after(text: str, start: int, end: int) -> re.Match | None:
    """The sign after text[start:end] when it is the charge of that word."""
    sign = _SIGN_RE.match(text, end)
    if not sign:
        return None
    name, positive, after = text[start:end], sign[0] == "+", sign.end()
    listed = _LISTED_RE.match(text, after)
    glued = bool(re.match(r"\w", text[after:]))
    if not glued and (not listed or positive):
        return sign
    if text[start - 1:start] == "]" and len(name) == 1 and name.isdigit():
        return sign if not glued or _is_bracket_ion(text, start - 1, sign) else None
    metal = _METAL_RE.fullmatch(name)
    if positive and metal and metal[2]:
        return sign
    if (_SURE_CATION_RE if positive else _SURE_ANION_RE).fullmatch(name) or _own_charge(text, start, end):
        return sign
    if listed:  # "Cl- and Br- ions", but "Cl- and Br-substituted"
        word = _WORD_RE.match(text, listed.end())
        following = word and _SIGN_RE.match(text, word.end())
        if following and (following[0] == "+") == positive:
            return sign if _charge_after(text, *word.span()) else None
        if not glued:
            return sign
    if _ION_WORD_RE.match(text, after):
        return sign if positive or not metal else None
    if positive:
        ion = _CATION_RE.fullmatch(name) and _CATION_WORD_RE.match(text, after)
    elif name in ("H", "D"):  # hydride, but "H-transfer" and "D-glucose"
        ion = _ATTACK_WORD_RE.match(text, after)
    else:
        ion = (name in _ANIONS or _ANION_RE.fullmatch(name)) and _ANION_WORD_RE.match(text, after)
    return sign if ion else None


def _numeric_bracket(text: str, close: int) -> bool:
    """Whether the bracket closed at ``close`` holds only a number, as in a citation or a list mark."""
    opened = max(text.rfind("(", 0, close), text.rfind("[", 0, close))
    return opened < 0 or not re.search(r"[A-Za-z]", text[opened:close])


def _style_words(text: str, mark, ambiguous: list) -> None:
    """Mark the atom counts, R-group numbers and charges of every word."""
    for word in _WORD_RE.finditer(text):
        start, end = word.span()
        sign = _charge_after(text, start, end)
        before = text[start - 1] if start else ""
        lead = re.match(r"\d+(?:\.\d+(?=[A-Z]))?", word[0])
        body = start + (lead.end() if lead else 0)
        closes = before in (")", "]") and bool(before) and not _numeric_bracket(text, start - 1)
        if closes and lead and body < end:
            mark(start, body, SUBSCRIPT)
        if body == end:  # digits only: a count or a charge after a bracket
            if not closes:
                continue
            digits = word[0]
            if sign and before == "]" and len(digits) == 1:
                mark(start, sign.end(), SUPERSCRIPT)  # [Fe(CN)6]3-
                continue
            split = end - 1 if sign and len(digits) > 1 and digits[-1] in "234" else end
            mark(start, split, SUBSCRIPT)
            if sign:
                mark(split, sign.end(), SUPERSCRIPT)  # Fe(CN)63-
            continue
        isotope = bool(lead) and text[start:body] in ("2", "11", "13", "14", "15") and before == "["
        joined = closes or isotope or text[end:end + 1] in ("(", "[") and bool(text[end:end + 1])
        name = text[body:end]
        tail = re.search(r"(?:([A-Z][a-z]?)|[a-z*])(\d+)$", name)
        if sign and before not in (")", "]"):
            metal = _METAL_RE.fullmatch(name)
            if metal and sign[0] == "+":
                mark(body + len(metal[1]), sign.end(), SUPERSCRIPT)  # Fe3+, Na+
                continue
            if name in ("S2", "Se2", "Te2") and sign[0] != "+":
                mark(end - 1, sign.end(), SUPERSCRIPT)
                continue
        if sign and not tail and name in _ANIONS and (
                before not in (")", "]", "-") or re.search(r"\[\d+[A-Z][a-z]?\]$", text[:start])):
            mark(end, sign.end(), SUPERSCRIPT)  # Cl-, MeO-, [18F]F-
            continue
        if sign and sign[0] == "+" and _ONIUM_RE.search(name) and _is_formula(text, body, end, True):
            mark(end, sign.end(), SUPERSCRIPT)  # Bu4N+
        if not tail:
            if not re.search(r"\d", name):
                continue
        elif sign:
            element, digits = tail.groups()
            carbon = element in ("C", "H", "D")
            split = end - 1 if len(digits) > 1 and digits[-1] in "234" and not carbon else end
            if len(digits) > 2 and split == end:
                ambiguous.append(text[start:sign.end()])
            if _is_formula(text, body, split, True) and not (carbon and not _is_formula(text, body, split, joined)):
                mark(split, sign.end(), SUPERSCRIPT)  # SO42-, PtCl62-, NH4+
                end, joined = split, True
        numbers = [m.span(1) for m in _R_NUMBER_RE.finditer(text, body, end)]
        alone = len(numbers) == 1 and _R_NUMBER_RE.fullmatch(text, body, end)
        if numbers and (alone or any(text[a:b] == "1" for a, b in numbers)):
            for a, b in numbers:
                mark(a, b, SUPERSCRIPT)  # R1, NR1R2
            rest = _R_NUMBER_RE.sub(lambda m: m[0][:-1], text[body:end])
            if not _is_formula(rest, 0, len(rest), True):
                continue
        elif numbers or _is_formula(text, body, end, joined):
            numbers = []
        else:
            continue
        for m in re.finditer(r"\d+(?:\.\d+)?n?", text[body:end]):
            if (body + m.start(), body + m.end()) not in numbers:
                mark(body + m.start(), body + m.end(), SUBSCRIPT)


def _is_exponent(text: str, m: re.Match) -> bool:
    """Whether the number after a unit symbol is its exponent: cm2, h-1, mol-1."""
    unit, power = m.groups()
    before = text[:m.start()]
    after_unit = bool(_AFTER_UNIT.search(before))
    if power.isdigit():
        return power in "23" and bool(_LENGTH_RE.fullmatch(unit)) and (
            len(unit) > 1 or after_unit or bool(_AFTER_NUMBER.search(before)))
    if unit in ("h", "min", "d") and (power[1:] != "1" or re.match(r"\s+(?:h|min|d|days?)\b", text[m.end():])):
        return False  # "1 h-2 h" is a range
    if unit in tuple("ACFSNVWKL"):
        return after_unit or before.endswith("/")
    return after_unit or bool(_AFTER_NUMBER.search(before)) or (before.endswith("(") and unit in ("h", "s", "min"))


def _faces(text: str) -> tuple[list[str], list[str]]:
    """A face for every character ("" for markup that is not drawn) and the ambiguous charges."""
    faces = [PLAIN] * len(text)
    masked = text
    fixed: list[tuple[int, int, str]] = []
    for m in _MARKUP_RE.finditer(text):
        group = "braced" if m["kind"] else "short"
        fixed += [(m.start(), m.end(), ""), (*m.span(group), _MARKUP_FACES[m["kind"] or "^"])]
        masked = masked[:m.start()] + _MASK * (m.end() - m.start()) + masked[m.end():]

    def mark(start: int, end: int, face: str) -> None:
        faces[start:end] = [face] * (end - start)

    ambiguous: list[str] = []
    _style_words(masked, mark, ambiguous)
    for m in _BRACKET_CHARGE_RE.finditer(masked):
        sign = _SIGN_RE.match(masked, m.end() - 1)
        if not re.match(r"\w", masked[m.end():]) or _is_bracket_ion(masked, m.start(), sign):
            mark(*m.span(1), SUPERSCRIPT)
    for m in _EXPONENT_RE.finditer(masked):
        if _is_exponent(masked, m):
            mark(*m.span(2), SUPERSCRIPT)
    for patterns, face in ((_ISOTOPE_RES, SUPERSCRIPT), ((_POWER_RE, *_SUPERSCRIPT_RES), SUPERSCRIPT),
                           (_SUBSCRIPT_RES, SUBSCRIPT)):
        for pattern in patterns:
            for m in pattern.finditer(masked):
                if face == SUBSCRIPT:
                    mark(*m.span(), PLAIN)  # the 2 of SN2 is no atom count
                for n in range(1, pattern.groups + 1):
                    if m[n]:
                        mark(*m.span(n), face)
    for m in _DESCRIPTOR_RE.finditer(masked):
        for i in range(m.start(), m.end()):
            if masked[i] in "RSEZ":
                faces[i] = ITALIC
    for m in _ITALIC_RE.finditer(masked):
        mark(*m.span(), ITALIC)
    for start, end, face in fixed:
        mark(start, end, face)
    return faces, ambiguous


def styled_runs(text: str) -> list[tuple[str, str]]:
    """Split *text* into ``(characters, face)`` runs; markup characters are dropped."""
    runs: list[tuple[str, str]] = []
    for char, face in zip(text, _faces(text)[0]):
        if not face:
            continue
        if runs and runs[-1][1] == face:
            runs[-1] = (runs[-1][0] + char, face)
        else:
            runs.append((char, face))
    return runs


def drawn_text(text: str) -> str:
    """The characters :func:`build_formatted_s_xml` writes for *text* (markup removed)."""
    return "".join(chunk for chunk, _ in styled_runs(text))


def ambiguous_charge_warnings(texts: Iterable[str]) -> list[str]:
    """One warning for each charge whose digits can be split in more than one way, such as "B12H122-"."""
    found = dict.fromkeys(token for text in texts for token in _faces(text)[1])
    return [f"The charge of {token!r} can be read in more than one way; write it with a caret, "
            "for example B12H12^2-." for token in found]


def needs_subscript(text: str) -> bool:
    """Whether *text* contains digits that are drawn as subscripts, such as atom counts.

    Temperatures, times, percentages, names (``"B3LYP"``) and isotope labels have
    none; a line that mixes them with formulas (``"K2CO3, DMF, 80 °C"``) has.
    """
    return any(face == SUBSCRIPT for _, face in styled_runs(text))


# Private-name alias for callers that import ``_needs_subscript``.
_needs_subscript = needs_subscript


def split_italic_prefix(text: str) -> Tuple[str, str]:
    """Split *text* into ``(italic_prefix, remainder)``; the prefix is "" when it has none.

    Examples::

        >>> split_italic_prefix("n-BuLi")
        ('n-', 'BuLi')
        >>> split_italic_prefix("C-H activation")
        ('', 'C-H activation')
    """
    m = _ITALIC_RE.match(text)
    return (m[0], text[m.end():]) if m else ("", text)


_split_italic_prefix = split_italic_prefix  # backward-compat alias


def build_formatted_s_xml(
    text: str,
    font: str = "3",
    size: str = "10",
    color: str = "0",
    italic_font: str | None = None,
) -> str:
    """The CDXML ``<s>`` elements of *text*, one for each run of :func:`styled_runs`.

    ``font``, ``size`` (points) and ``color`` are CDXML ids and values;
    ``italic_font`` names another font entry for the italic runs. The text is
    XML-escaped. Example for ``"n-BuLi"``::

        <s font="3" size="10" color="0" face="2">n-</s>
        <s font="3" size="10" color="0" face="0">BuLi</s>
    """
    return "".join(
        f'<s font="{italic_font if italic_font is not None and face == ITALIC else font}" size="{size}" '
        f'color="{color}" face="{face}">{xml_escape(chunk)}</s>'
        for chunk, face in styled_runs(text))


# Backward-compatible aliases (used by scheme_polisher and reaction_from_image).
_build_formatted_s_xml = build_formatted_s_xml
build_subscripted_s_xml = build_formatted_s_xml
_build_subscripted_s_xml = build_formatted_s_xml

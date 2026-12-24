"""
schema.py — Dataclasses for the scheme DSL descriptor.

Represents the parsed content of a YAML scheme file. The LLM specifies
chemistry content and topology; the renderer handles all spatial layout.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class StructureRef:
    """Reference to a chemical structure — resolved later by the renderer."""
    id: str                          # user-assigned key (e.g. "ArBr")
    smiles: Optional[str] = None     # SMILES string
    name: Optional[str] = None       # compound name (for resolution)
    file: Optional[str] = None       # path to CDXML file
    cdxml_id: Optional[int] = None   # existing fragment ID
    label: Optional[str] = None      # compound number displayed below (e.g. "1")
    orientation: Optional[str] = None  # "flip_horizontal", "flip_vertical" or "rotate_180"
    ligand_labels: tuple = ()  # phosphines to lay out at the size of their label (see render.ligand_labels)
    hapto: tuple = ()  # (metal, ring atoms) pairs of a sandwich complex (see render.sandwich_layout)
    geometry: Optional[str] = None  # "cis", "trans", "fac" or "mer" of a metal complex (see render.coordination_layout)
    chain: tuple = ()  # the two end atoms of a polymer chain to lay out horizontally (see render.chain_layout)
    written_hydrogens: bool = False  # draw every [H] the SMILES spells out as an atom of its own
    contract: tuple = ()  # groups that become labels: (name, atoms, atom they hang on), see render.group_labels
    label_tail: str = ""  # text that will follow the number on its line; the layout keeps room for it
    under_lines: tuple = ()  # text lines that will go under the number; the layout keeps room for them
    framed: bool = False  # a frame will surround the structure and its text


@dataclass
class ArrowContent:
    """Content placed above or below an arrow."""
    structures: list[str] = field(default_factory=list)  # refs to StructureRef ids
    text: list[str] = field(default_factory=list)        # condition text lines


@dataclass
class StepDescriptor:
    """A single reaction step."""
    substrates: list[str]            # refs to StructureRef ids
    products: list[str]              # refs to StructureRef ids
    above_arrow: Optional[ArrowContent] = None
    below_arrow: Optional[ArrowContent] = None
    yield_: Optional[str] = None
    number: Optional[int] = None     # for numbered steps
    id: Optional[str] = None
    arrow_style: str = "solid"       # "solid", "dashed", "failed" (X on arrow)
    carried: Optional[str] = None    # the product the next step starts from (set by route_graph.linked_steps)

    @property
    def main_product(self) -> Optional[str]:
        """The product that takes the yield: the one carried forward, else the first."""
        return self.carried or (self.products[0] if self.products else None)


@dataclass
class RunArrowEntry:
    """A single run (one scale) of a reaction step."""
    input_label: str         # e.g. "2.15 g"
    output_label: str        # e.g. "1.60 g, 72% yield"
    note: Optional[str] = None  # per-run annotation, e.g. "HATU (1.2 eq)"


@dataclass
class StepRunArrows:
    """Run arrows for a specific step (may have multiple scales)."""
    step: int                # 1-indexed step number
    runs: list[RunArrowEntry] = field(default_factory=list)


# Layout names; each has one renderer in ``renderer.LAYOUT_RENDERERS``.
VALID_LAYOUTS = frozenset({
    "linear", "sequential", "divergent", "stacked-rows",
    "convergent", "branched", "catalytic-cycle",
})

VALID_WRAPS = frozenset({"repeat", "serpentine", "none"})
# A linear route that wraps continues on the next row with a vertical arrow, so
# every intermediate is drawn once; "repeat" redraws the last product instead.
DEFAULT_WRAP = "serpentine"

VALID_ARROW_STYLES = frozenset({"solid", "dashed", "failed", "reversible", "resonance", "retrosynthetic"})


@dataclass
class SectionDescriptor:
    """A section in a stacked-rows layout."""
    label: Optional[str] = None          # "(i)", "(a)", etc.
    steps: list[StepDescriptor] = field(default_factory=list)
    layout: str = "linear"               # each section's internal layout


@dataclass(frozen=True)
class LayoutRules:
    """How a reaction layout draws arrows, fresh structures and yields."""
    min_arrow_bonds: float = 5.0     # shortest reaction arrow, in bond lengths
    # Bond lengths of arrow beyond its widest text at each end, the text measured by
    # its characters. None: 5 pt at each end of a width guessed from the character count.
    arrow_end_bonds: Optional[float] = None
    straighten: bool = False         # fresh coordinates are turned so that bonds run at multiples of 30 degrees
    yield_under_product: bool = False  # under the first product (and its number), not the arrow


# ACS Document 1996 reaction schemes.
ACS_LAYOUT_RULES = LayoutRules(min_arrow_bonds=2.5, arrow_end_bonds=1.0, straighten=True,
                               yield_under_product=True)


@dataclass
class SchemeDescriptor:
    """Complete scheme description."""
    source: Optional[str] = None     # path to reaction_parser JSON file
    structures: dict[str, StructureRef] = field(default_factory=dict)
    steps: list[StepDescriptor] = field(default_factory=list)
    layout: str = "linear"           # layout pattern keyword
    wrap: str = DEFAULT_WRAP         # "repeat", "serpentine", "none"
    steps_per_row: Optional[int] = None  # one row if omitted, unless max_row_width is set
    max_row_width: Optional[float] = None  # pt; picks steps_per_row so each row fits
    gap_scale: float = 1.0           # multiplies the gaps between structures and arrows
    substrate_layout: str = "inline"  # "inline" (A + B) or "stacked_plus" (A over B, "+" between)
    rules: LayoutRules = field(default_factory=LayoutRules)
    title: Optional[str] = None
    run_arrows: list[StepRunArrows] = field(default_factory=list)
    condition_key: Optional[dict[str, str]] = None  # letter conditions: {"a": "..."}
    sections: list[SectionDescriptor] = field(default_factory=list)

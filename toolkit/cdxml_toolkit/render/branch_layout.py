"""Layout of routes that fork or merge: every tree of the route drawn once, its arrows never crossing.

A species is followed by the steps that start from it, either to its right or below it:

* one step continues the row, or turns down with a vertical arrow and runs back below the row;
* several steps leave from one line, each on its own row with a horizontal arrow. The line
  stands beside the species, or hangs from it when the rows go below.

Precursors of a retrosynthetic step, and products that are each carried on, stand side by side
below a vertical arrow with everything that follows below each of them, or in a column with
their rows to the right. Every place is measured
first; of the drawings that fit the row width the lowest one is made. Lengths in the measured
shapes run along the reading direction, so a row that runs right to left is the same shape.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from ..constants import ACS_BOND_LENGTH, LAYOUT_FRAG_GAP_BONDS, LAYOUT_INTER_GAP_BONDS, LAYOUT_PLUS_GAP, LAYOUT_ROW_GAP
from ..text_formatting import normalize_condition_text
from . import renderer as R
from .route_graph import RouteStep, RouteTree, route_trees
from .schema import SchemeDescriptor, StructureRef

START_X, START_Y = 80.0, 300.0   # left edge and first row, as in the other layouts
BRANCH_GAP = 1.25 * ACS_BOND_LENGTH  # white space between two rows of one fork
STEM_GAP = 8.0                   # from a structure's text to an arrow that starts below it
SHAFT = 40.0                     # least length of a vertical arrow below its row
SIDE_GAP = 12.0                  # from a vertical arrow or line to what stands beside it
TWO_HEADED = 14.0                # from the line of a fork to an arrow that also points back at it
TURN_COST = 30.0                 # height that a turn has to save
EARLY = 0.1                      # part of a turn's cost for every arrow below it, so rows fill from the top
UNUSUAL = 1                      # so does one in which a "+" is read downwards or from right to left
AWKWARD = 3                      # a drawing that is harder to read counts as this many turns more
PLUS_ROOM = 26.0                 # height of the "+" between two stacked pieces
TREE_GAP = 14.0                  # white space between two pieces side by side
KEEP = 24                        # shapes kept for one species


@dataclass
class _Item:
    """A structure with its number and yield, measured on the axis of its row."""
    frag: Any
    yield_text: Optional[str] = None

    def __post_init__(self):
        self.width = R._slot_width(self.frag, self.yield_text)
        self.up = self.frag.cy - self.frag.bbox[1] + R._slot_rise(self.frag)
        self.down = self.frag.bbox[3] - self.frag.cy + R._slot_depth(self.frag, self.yield_text)


@dataclass
class _Arrow:
    """A step with everything that stands at its arrow."""
    node: RouteStep
    others: List[_Item]        # substrates other than the one it starts from
    products: List[_Item]
    above: List[Any]
    below: List[Any]
    above_text: List[str]
    below_text: List[str]
    letters: str
    start: _Item               # the structure it starts from
    meta: Dict[str, Any] = field(default_factory=lambda: {
        "reactant_ids": [], "product_ids": [], "arrow_id": 0, "above_ids": [], "below_ids": []})

    def saved_step(self) -> Dict[str, Any]:
        """The ids of what was drawn, structures in the order of the step."""
        return {**self.meta, "reactant_ids": [i.frag.frag_id for i in (self.start, *self.others)],
                "product_ids": [i.frag.frag_id for i in self.products]}


@dataclass(frozen=True)
class _Block:
    """A finished piece around its entry point: the axis height at its near edge."""
    back: float                # reach against the reading direction
    fwd: float
    up: float
    down: float
    turns: float
    run: int                   # most arrows on one row
    draw: Callable             # (canvas, x, y, direction)
    clear: bool = True         # nothing hangs below the structure it starts with

    @property
    def width(self) -> float:
        return self.back + self.fwd

    @property
    def cost(self) -> float:
        return self.up + self.down + TURN_COST * self.turns


@dataclass(frozen=True)
class _Hang:
    """What goes below a row, measured from the vertical line it hangs on."""
    at: float                  # where on the row the line stands
    start: float               # depth at which the line may begin
    block: _Block              # up is 0: the block begins at the floor below the row
    turned: bool               # runs against the direction of the row
    draw: Callable             # (canvas, x, y of the line's start, y of the floor, direction)


@dataclass(frozen=True)
class _Row:
    """A row that may still be continued to the left; its hang is placed when the row is complete."""
    fwd: float
    up: float
    down: float
    turns: float
    run: int
    draw: Callable             # (canvas, x, y, direction, y of the floor)
    hang: Optional[_Hang] = None

    def closed(self, clear: float = 0.0) -> _Block:
        """The finished row; ``clear`` is the white space from its start to what hangs beside it."""
        hang = self.hang
        if hang is None:
            return _Block(0.0, self.fwd, self.up, self.down, self.turns, self.run,
                          lambda canvas, x, y, s: self.draw(canvas, x, y, s, y))
        floor = max(hang.start, self.down) + STEM_GAP
        near, far = (hang.block.fwd, hang.block.back) if hang.turned else (hang.block.back, hang.block.fwd)
        return _Block(max(0.0, near - hang.at + clear), max(self.fwd, hang.at + far), self.up, floor + hang.block.down,
                      self.turns + hang.block.turns + 1, max(self.run, hang.block.run),
                      lambda canvas, x, y, s: self.draw(canvas, x, y, s, y + floor), False)


@dataclass
class _Canvas:
    ids: Any
    xml: List[str] = field(default_factory=list)

    def text(self, lines: List[str], x: float, y: float) -> None:
        self.xml.append(R._build_text_element(lines, x, y, self.ids)[0])

    def line(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self.xml.append(f'<graphic id="{self.ids.next()}" Z="{self.ids.next()}" GraphicType="Line" '
                        f'BoundingBox="{x1:.2f} {y1:.2f} {x2:.2f} {y2:.2f}"/>')


class _Planner:
    """Measures the shapes a route tree can take."""

    def __init__(self, scheme: SchemeDescriptor, source_data, reference_mol):
        self.scheme, self.rules = scheme, scheme.rules
        self.source_data, self.reference = source_data, reference_mol
        self.budget = (scheme.max_row_width if scheme.wrap != "none" else None) or float("inf")
        self.per_row = (scheme.steps_per_row if scheme.wrap != "none" else None) or float("inf")
        self.wraps = self.budget < float("inf") or self.per_row < float("inf")
        self.gap = ACS_BOND_LENGTH * LAYOUT_FRAG_GAP_BONDS * scheme.gap_scale
        self.between = max(ACS_BOND_LENGTH * LAYOUT_INTER_GAP_BONDS, LAYOUT_PLUS_GAP) * scheme.gap_scale
        self.arrows: Dict[int, _Arrow] = {}
        self.chosen: Dict[int, List[_Row]] = {}   # by structure
        self.made: Dict[int, List[_Row]] = {}     # by step
        self.stacked = scheme.substrate_layout == "stacked_plus"

    # -- measuring what a step holds -------------------------------------------------

    def resolve(self, species: str) -> Any:
        ref = self.scheme.structures.get(species) or StructureRef(id=species)
        return R._resolve_structure(ref, source_data=self.source_data, reference_mol=self.reference,
                                    straighten=self.rules.straighten)

    def arrow(self, node: RouteStep, start: _Item) -> _Arrow:
        if id(node) not in self.arrows:
            step = node.step
            text = [[normalize_condition_text(t) for t in content.text] if content else []
                    for content in (step.above_arrow, step.below_arrow)]
            letters, text[1] = R._split_letters(text[1], self.scheme.condition_key)
            under = R._yield_under_product(step, self.rules)
            if step.yield_ and not under:
                text[1].append(step.yield_)
            self.arrows[id(node)] = _Arrow(
                node, [_Item(self.resolve(s)) for s in step.substrates[1:]],
                [_Item(self.resolve(p), under if k == step.products.index(step.main_product) else None)
                 for k, p in enumerate(step.products)],
                *([self.resolve(s) for s in content.structures] if content else []
                  for content in (step.above_arrow, step.below_arrow)), *text, letters, start)
        return self.arrows[id(node)]

    def content_width(self, arrow: _Arrow, over: Sequence[_Item]) -> float:
        return max(R._condition_width(arrow.above_text, self.rules), R._condition_width(arrow.below_text, self.rules),
                   R._structures_width([i.frag for i in over] + arrow.above, self.between),
                   R._structures_width(arrow.below, self.between))

    # -- shapes ------------------------------------------------------------------------

    def best(self, rows: Iterable[_Row]) -> List[_Row]:
        """The rows worth keeping: those that fit, no other being smaller on every side."""
        measured = [(row, row.closed()) for row in rows]
        fitting = [m for m in measured if m[1].width <= self.budget and m[1].run <= self.per_row]
        if not fitting and measured:  # only the least excess is worth anything
            excess = [(max(block.run - self.per_row, 0), round(block.width)) for _, block in measured]
            fitting = [m for m, over in zip(measured, excess) if over == min(excess)]
        measured = fitting
        kept: List[Tuple[_Row, _Block]] = []
        for row, block in sorted(measured, key=lambda m: (m[1].cost, m[1].width)):
            if not any(other.fwd <= row.fwd and other.up <= row.up and whole.back <= block.back
                       and whole.fwd <= block.fwd and whole.down <= block.down and whole.turns <= block.turns
                       and whole.run <= block.run for other, whole in kept):
                kept.append((row, block))
        narrow = sorted(kept[KEEP:], key=lambda m: m[1].width)[:3]
        return [row for row, _ in kept[:KEEP] + narrow]

    @staticmethod
    def alone(item: _Item) -> _Row:
        """A structure that nothing follows."""
        return _Row(item.width, item.up, item.down, 0, 0, lambda canvas, x, y, s, floor: R._draw_structure(
            item.frag, x + s * item.width / 2.0, y, canvas.ids, canvas.xml, item.yield_text))

    def species(self, item: _Item, steps: List[RouteStep]) -> List[_Row]:
        """A structure and the steps that start from it."""
        if id(item) not in self.chosen:
            self.chosen[id(item)] = self.continued(item, steps)
        return self.chosen[id(item)]

    def continued(self, item: _Item, steps: List[RouteStep]) -> List[_Row]:
        own = self.alone(item)
        if not steps:
            return [own]
        rows = [self.after(own, row) for row in
                (self.step(steps[0], item) if len(steps) == 1 else self.fork(steps, item))]
        if self.wraps or len(steps) == 1 and self.stacks(steps[0]):
            rows += [replace(own, hang=hang, draw=lambda canvas, x, y, s, floor, hang=hang: (
                own.draw(canvas, x, y, s, floor),
                hang.draw(canvas, x + s * hang.at, y + hang.start, floor, -s if hang.turned else s)))
                for hang in self.hangs(item, steps)]
        return self.best(rows)

    @staticmethod
    def after(first: _Row, second: _Row) -> _Row:
        """``second`` following ``first`` on the same axis."""
        hang = second.hang and replace(second.hang, at=second.hang.at + first.fwd)

        def draw(canvas, x, y, s, floor):
            first.draw(canvas, x, y, s, floor)
            second.draw(canvas, x + s * first.fwd, y, s, floor)

        return _Row(first.fwd + second.fwd, max(first.up, second.up), max(first.down, second.down),
                    first.turns + second.turns, first.run + second.run, draw, hang)

    def plus(self) -> _Row:
        return _Row(self.between, 0.0, 0.0, 0, 0,
                    lambda canvas, x, y, s, floor: canvas.text(["+"], x + s * self.between / 2.0, y + 3.5))

    def leaves(self, items: Sequence[_Item], stacked: bool = False) -> _Row:
        """Structures side by side, or stacked, with a "+" between them."""
        row = self.alone(items[0])
        if stacked and len(items) > 1:
            return self.column([[self.alone(item).closed()] for item in items], items)[0]
        for item in items[1:]:
            row = self.after(self.after(row, self.plus()), self.alone(item))
        return row

    def step(self, node: RouteStep, start: _Item) -> List[_Row]:
        """The step continuing the row of ``start``: its other substrates, its arrow, its products."""
        arrow = self.arrow(node, start)
        shaft = self.after(_Row(self.between, 0.0, 0.0, 0, 0, lambda *_: None), self.shaft(arrow, []))
        if arrow.others:
            shaft = self.after(self.after(self.plus(), self.leaves(arrow.others, self.stacked)), shaft)
        return [self.after(shaft, row) for row in self.products(arrow)]

    def shaft(self, arrow: _Arrow, over: Sequence[_Item], length: float = 0.0,
              tail: Optional[float] = None) -> _Row:
        """A horizontal arrow with its text; ``over`` are substrates of the step drawn above it."""
        step = arrow.node.step
        length = length or R._arrow_length(self.content_width(arrow, over), self.rules)
        tail = self.gap * 0.3 if tail is None else tail
        above = [item.frag for item in over] + arrow.above

        def draw(canvas, x, y, s, floor):
            x1, x2 = x + s * tail, x + s * (tail + length)
            xml, arrow.meta["arrow_id"] = R._build_arrow(
                x1, y, x2, y, canvas.ids, dashed=step.arrow_style == "dashed", nogo=step.arrow_style == "failed",
                kind=R._arrow_kind(step.arrow_style))
            canvas.xml.append(xml)
            R._draw_arrow_content((x1 + x2) / 2.0, y, above, arrow.above_text, arrow.below, arrow.below_text,
                                  self.between, canvas.ids, canvas.xml, arrow.meta, arrow.letters, len(over))

        return _Row(tail + length + self.gap, R._above_arrow_height(above, arrow.above_text, arrow.letters),
                    R._below_arrow_height(arrow.below, arrow.below_text), 0, 1, draw)

    def products(self, arrow: _Arrow) -> List[_Row]:
        """The products on the axis of their arrow, with the steps that start from them."""
        node = arrow.node
        if id(node) in self.made:
            return self.made[id(node)]
        later = [node.next.get(p, []) if p not in node.step.products[:k] else []
                 for k, p in enumerate(node.step.products)]
        if self.stacks(node):
            rows = self.column([[row.closed() for row in self.species(item, steps)]
                                for item, steps in zip(arrow.products, later)], arrow.products)
            self.made[id(node)] = self.best(replace(row, turns=row.turns + AWKWARD) for row in rows)
            return self.made[id(node)]
        # The product that is carried on goes last: the next arrow starts at it.
        order = sorted(range(len(later)), key=lambda k: bool(later[k]))
        rows = self.species(arrow.products[order[-1]], later[order[-1]])
        if len(order) > 1:
            lead = self.after(self.leaves([arrow.products[k] for k in order[:-1]]), self.plus())
            rows = [self.after(lead, row) for row in rows]
            if not any(later):
                rows += [replace(row, turns=row.turns + UNUSUAL) for row in
                         self.column([[self.alone(i).closed()] for i in arrow.products], arrow.products)]
        self.made[id(node)] = self.best(rows)
        return self.made[id(node)]

    @staticmethod
    def stacks(node: RouteStep) -> bool:
        """Whether the products stand in a column, each with its own continuation."""
        carried = sum(bool(steps) for steps in node.next.values())
        return carried > 1 or bool(carried) and node.step.arrow_style == "retrosynthetic" and len(node.step.products) > 1

    def column(self, choices: List[List[_Block]], items: Sequence[_Item]) -> List[_Row]:
        """Pieces stacked with a "+" between them, their structures centred on one line."""
        wide = max(item.width for item in items)
        insets = [(wide - item.width) / 2.0 for item in items]
        out = []
        for blocks, starts in self.stackings(choices, insets):
            # A piece that reaches back moves the whole column, so that its structures stay on one line.
            shift = max(start - inset for start, inset in zip(starts, insets))
            starts = [shift + inset for inset in insets]
            gap = PLUS_ROOM * self.scheme.gap_scale
            tops = list(itertools.accumulate([b.up + b.down + gap for b in blocks[:-1]], initial=0.0))
            axes = [top + b.up for top, b in zip(tops, blocks)]
            height = tops[-1] + blocks[-1].up + blocks[-1].down
            # With more below a structure the "+" is far from it: only when nothing else fits.
            hidden = 3 * AWKWARD * sum(not block.clear for block in blocks[:-1])
            # Each sign stands halfway between the two structures it joins.
            signs = [(axis + (item.down if block.clear else block.down) + after - below.up) / 2.0
                     for axis, item, block, after, below in zip(axes, items, blocks, axes[1:], items[1:])]
            # The arrow points at the middle: at the sign between two pieces, at the second of three.
            middle = signs[0] if len(blocks) == 2 else axes[len(blocks) // 2] if len(blocks) % 2 else signs[len(signs) // 2]

            def draw(canvas, x, y, s, floor, blocks=blocks, starts=starts, axes=axes, signs=signs, middle=middle,
                     centre=shift + wide / 2.0):
                for block, axis, start in zip(blocks, axes, starts):
                    block.draw(canvas, x + s * start, y + axis - middle, s)
                for sign in signs:
                    canvas.text(["+"], x + s * centre, y + sign - middle + 3.5)

            out.append(_Row(max(b.fwd + i for b, i in zip(blocks, starts)), middle, height - middle,
                            sum(b.turns for b in blocks) + hidden, max(b.run for b in blocks), draw))
        return out

    @staticmethod
    def stackings(choices: List[List[_Block]], insets: Sequence[float]) -> List[Tuple[List[_Block], List[float]]]:
        """For every width the pieces can have, the cheapest piece of each that is no wider, and its place.

        A piece starts at its inset, or further on when it reaches back.
        """
        def reach(block: _Block, inset: float) -> float:
            return max(block.back, inset) + block.fwd

        found: Dict[Tuple[int, ...], Tuple[List[_Block], List[float]]] = {}
        for width in sorted({reach(b, i) for blocks, i in zip(choices, insets) for b in blocks}):
            pick = [min((b for b in blocks if reach(b, i) <= width), key=lambda b: (b.cost, b.fwd), default=None)
                    for blocks, i in zip(choices, insets)]
            if all(pick):
                found.setdefault(tuple(id(b) for b in pick), (pick, [max(b.back, i) for b, i in zip(pick, insets)]))
        return list(found.values())

    def fork(self, steps: List[RouteStep], start: _Item, stem: bool = False) -> List[_Row]:
        """Several steps from one species: rows whose arrows leave from one vertical line.

        The line stands beside the species, or is the ``stem`` that hangs from it.
        """
        arrows = [self.arrow(node, start) for node in steps]
        length = R._arrow_length(max(self.content_width(a, a.others) for a in arrows), self.rules)
        choices = []
        tails = [TWO_HEADED if node.step.arrow_style in ("reversible", "resonance") else 0.0 for node in steps]
        for arrow, tail in zip(arrows, tails):
            shaft = self.shaft(arrow, arrow.others, length, tail)
            choices.append([self.after(shaft, row).closed(SIDE_GAP) for row in self.products(arrow)])
        lead = 0.0 if stem else SIDE_GAP
        out = []
        for blocks, shifts in self.stackings(choices, [0.0] * len(steps)):
            axes = [blocks[0].up]
            for before, block in zip(blocks, blocks[1:]):
                axes.append(axes[-1] + before.down + BRANCH_GAP + block.up)
            height = axes[-1] + blocks[-1].down
            middle = 0.0 if stem else (axes[len(axes) // 2] if len(axes) % 2 else (axes[0] + axes[-1]) / 2.0)

            def draw(canvas, x, y, s, floor, blocks=blocks, shifts=shifts, axes=axes, middle=middle):
                x += s * lead
                for block, axis, shift, tail in zip(blocks, axes, shifts, tails):
                    block.draw(canvas, x + s * shift, y + axis - middle, s)
                    if reach := shift + tail * 2.0 / 3.0:
                        canvas.line(x, y + axis - middle, x + s * reach, y + axis - middle)
                canvas.line(x, floor if stem else y + axes[0] - middle, x, y + axes[-1] - middle)

            out.append(_Row(lead + max(b.fwd + i for b, i in zip(blocks, shifts)), middle, height - middle,
                            sum(b.turns for b in blocks), max(b.run for b in blocks), draw))
        return self.best(out)

    def hangs(self, item: _Item, steps: List[RouteStep]) -> List[_Hang]:
        """The ways to go on below ``item``, in both directions."""
        # A stem may also stand under the end of the structure away from its rows, which saves width.
        middle, end = item.width / 2.0, item.width - 4.0
        made = [(middle, *found) for found in self.down_arrow(steps[0], item)] if len(steps) == 1 else []
        if self.wraps and (len(steps) > 1 or self.stacks(steps[0])):
            strain = AWKWARD if len(steps) == 1 else 0
            for row in self.fork(steps, item, stem=True):
                block = _Block(0.0, row.fwd, 0.0, BRANCH_GAP / 2.0 + row.down, row.turns + strain, row.run, None)
                for at in (middle, end):
                    made.append((at, replace(block, turns=block.turns + (at == end)),
                                 lambda canvas, x, start, floor, s, row=row: row.draw(
                                     canvas, x, floor + BRANCH_GAP / 2.0, s, start + STEM_GAP)))
        early = EARLY * sum(1 for step in steps for _ in step.walk())
        mirrored = UNUSUAL if len(steps) == 1 and self.beside(steps[0]) else 0
        return [_Hang(at if turned or at == middle else item.width - at, item.down,
                      replace(block, turns=block.turns + early + mirrored * turned), turned, draw)
                for at, block, draw in made
                for turned in ((False, True) if self.wraps else (False,))]

    def down_arrow(self, node: RouteStep, start: _Item) -> List[Tuple[_Block, Callable]]:
        """A vertical arrow down to the products of the step."""
        arrow = self.arrow(node, start)
        return self.shafts(node, arrow, self.below(node, arrow))

    def shafts(self, node: RouteStep, arrow: _Arrow, landings: List[_Block]) -> List[Tuple[_Block, Callable]]:
        """The vertical arrow, with everything that belongs to it at its side, over each of the landings."""
        step = node.step
        above_text = ([f"({arrow.letters})"] if arrow.letters else []) + arrow.above_text
        beside = [(item.frag, "reactant_ids") for item in arrow.others]
        beside += [(frag, "above_ids") for frag in arrow.above] + [(frag, "below_ids") for frag in arrow.below]
        reserve = sum(R._slot_rise(f) + R._bbox_height(f.bbox) + R._slot_depth(f) + 6.0 for f, _ in beside)
        lines = above_text + arrow.below_text
        text_room = R._estimate_text_height(lines) + 6.0 if lines else 0.0
        reach = max([R._slot_width(f) for f, _ in beside] + [R._condition_width(lines, self.rules)] * bool(lines),
                    default=0.0) + SIDE_GAP
        length = max(SHAFT, reserve + text_room)
        # Several first substrates belong side by side, not one of them beside the arrow.
        strain = AWKWARD if arrow.others and node.start is None else 0
        drop = length + self.gap
        out = []
        for landing in landings:
            def draw(canvas, x, start_y, floor, s, landing=landing):
                y = floor
                for frag, role in beside:
                    y = R._draw_structure(frag, x + s * (SIDE_GAP + R._slot_width(frag) / 2.0),
                                          y + R._slot_rise(frag) + R._bbox_height(frag.bbox) / 2.0,
                                          canvas.ids, canvas.xml) + 6.0
                    arrow.meta[role].append(frag.frag_id)
                top = start_y + STEM_GAP
                xml, arrow.meta["arrow_id"], texts = R._build_vertical_arrow(
                    x, top, floor + length, canvas.ids, condition_lines=above_text, below_lines=arrow.below_text,
                    condition_side="right" if s > 0 else "left", dashed=step.arrow_style == "dashed",
                    nogo=step.arrow_style == "failed", kind=R._arrow_kind(step.arrow_style),
                    reserve_top=floor + reserve - top)
                canvas.xml.append(xml)
                if above_text:
                    arrow.meta["above_ids"].append(texts.pop(0))
                arrow.meta["below_ids"].extend(texts)
                landing.draw(canvas, x, floor + drop + landing.up, s)

            out.append((_Block(landing.back, max(reach, landing.fwd), 0.0, drop + landing.up + landing.down,
                               landing.turns + strain, max(landing.run, 1), None), draw))
        return out

    def beside(self, node: RouteStep) -> bool:
        """Whether the products under a vertical arrow stand side by side, with what follows below each."""
        return self.stacks(node) or len(node.step.products) > 1 and not any(node.next.values())

    def below(self, node: RouteStep, arrow: _Arrow) -> List[_Block]:
        """The products of a step under the head of its vertical arrow, the arrow at their zero."""
        if self.beside(node):
            sides = [self.side_by_side(node, arrow, piled) for piled in (False, True)]
            return [replace(side, turns=side.turns + k) for k, side in enumerate(sides) if side]
        products = node.step.products
        carried = next((k for k, p in enumerate(products) if node.next.get(p)),
                       products.index(node.step.main_product))
        main = arrow.products[carried]
        rest = [item for k, item in enumerate(arrow.products) if k != carried]
        outer = self.after(self.plus(), self.leaves(rest)) if rest else _Row(0.0, 0.0, 0.0, 0, 0, lambda *_: None)
        half, out = main.width / 2.0, []
        for row in self.species(main, node.next.get(products[carried], [])):
            block = row.closed()

            def draw(canvas, x, y, s, block=block):
                block.draw(canvas, x - s * half, y, s)
                outer.draw(canvas, x - s * half, y, -s, y)

            out.append(_Block(half + max(block.back, outer.fwd), block.fwd - half, max(block.up, outer.up),
                              max(block.down, outer.down), block.turns, block.run, draw))
        return out

    def side_by_side(self, node: RouteStep, arrow: _Arrow, piled: bool) -> Optional[_Block]:
        """The products in a row, each centred over all that follows from it; None if one of them forks.

        ``piled`` stacks the products that end the route, for a narrow page.
        """
        if piled and not any(node.next.values()) and len(arrow.products) > 1:
            pile, half = self.leaves(arrow.products, True), max(i.width for i in arrow.products) / 2.0
            return _Block(half, half, pile.up, pile.down, 0, 1,
                          lambda canvas, x, y, s: pile.draw(canvas, x - s * half, y, s, y))
        pieces = [self.centred(item, node.next.get(p, []) if p not in node.step.products[:k] else [], piled)
                  for k, (p, item) in enumerate(zip(node.step.products, arrow.products))]
        if not all(pieces):
            return None
        half = [item.width / 2.0 for item in arrow.products]
        at = [0.0]
        for k in range(1, len(pieces)):
            at.append(at[-1] + max(half[k - 1] + self.between + half[k],
                                   pieces[k - 1].fwd + TREE_GAP + pieces[k].back))
        signs = [(at[k] + half[k] + at[k + 1] - half[k + 1]) / 2.0 for k in range(len(at) - 1)]
        # The arrow points at the middle: at the sign between two products, at the second of three.
        middle = at[len(at) // 2] if len(at) % 2 else signs[len(signs) // 2]

        def draw(canvas, x, y, s):
            for piece, place in zip(pieces, at):
                piece.draw(canvas, x + s * (place - middle), y, s)
            for sign in signs:
                canvas.text(["+"], x + s * (sign - middle), y + 3.5)

        return _Block(middle - min(a - p.back for a, p in zip(at, pieces)),
                      max(a + p.fwd for a, p in zip(at, pieces)) - middle, max(p.up for p in pieces),
                      max(p.down for p in pieces), 0, 1, draw)

    def centred(self, item: _Item, steps: List[RouteStep], piled: bool) -> Optional[_Block]:
        """A structure with all its later steps below it, its centre at zero."""
        half = item.width / 2.0
        if not steps:
            own = self.alone(item)
            return _Block(half, half, item.up, item.down, 0, 0,
                          lambda canvas, x, y, s: own.draw(canvas, x - s * half, y, s, y))
        if len(steps) > 1:
            return None
        arrow = self.arrow(steps[0], item)
        landing = self.side_by_side(steps[0], arrow, piled)
        if landing is None:
            return None
        block, hang = self.shafts(steps[0], arrow, [landing])[0]
        floor = item.down + STEM_GAP

        def draw(canvas, x, y, s):
            R._draw_structure(item.frag, x, y, canvas.ids, canvas.xml, item.yield_text)
            hang(canvas, x, y + item.down, y + floor, s)

        return _Block(max(half, block.back), max(half, block.fwd), item.up, floor + block.down, 0, 1, draw)

    def tree(self, tree: RouteTree) -> _Block:
        """The lowest drawing of a tree that fits the row width, or its narrowest one."""
        first = tree.steps[0]
        start = _Item(self.resolve(first.step.substrates[0]))
        rows = self.species(start, tree.steps)
        if len(tree.steps) == 1 and len(first.step.substrates) > 1:
            arrow = self.arrow(first, start)
            lead = self.after(self.leaves([start, *arrow.others], True), self.shaft(arrow, []))
            column = [self.after(lead, row) for row in self.products(arrow)]
            rows = column if self.stacked else rows + [replace(row, turns=row.turns + UNUSUAL) for row in column]
        return min((row.closed() for row in self.best(rows)), key=lambda b: (b.cost, b.width))


def _reference(tree: RouteTree, scheme: SchemeDescriptor, source_data) -> Optional[Any]:
    """The structure the others are aligned to: where the tree first forks, else its last product."""
    for node in tree.walk():
        if sum(len(steps) for steps in node.next.values()) > 1:
            carried = [p for p, steps in node.next.items() if steps]
            species = node.step.substrates[0] if _Planner.stacks(node) else carried[0]
            return R._product_mol_for_steps([replace(node.step, products=[species])], scheme.structures, source_data,
                                            straighten=scheme.rules.straighten)
    last = tree.steps[0]
    while len(tree.steps) == 1 and (later := [n for steps in last.next.values() for n in steps]):
        last = later[0]
    return R._product_mol_for_steps([last.step], scheme.structures, source_data, straighten=scheme.rules.straighten)


def layout_trees(scheme: SchemeDescriptor, ids: Any, source_data=None, reference_mol=None) -> Tuple[str, float]:
    """Draw the route of a scheme tree by tree, one below the other; (xml, lowest y)."""
    canvas = _Canvas(ids)
    steps, bottom = [], None
    for tree in route_trees(scheme.steps):
        planner = _Planner(scheme, source_data, _reference(tree, scheme, source_data) or reference_mol)
        block = planner.tree(tree)
        axis = START_Y if bottom is None else bottom + LAYOUT_ROW_GAP + block.up
        block.draw(canvas, START_X + block.back, axis, 1)
        bottom = axis + block.down
        steps += [planner.arrows[id(node)].saved_step() for node in tree.walk()]
    canvas.xml.append(R._scheme_xml(steps, ids))
    return "\n".join(canvas.xml), bottom


__all__ = ["layout_trees"]

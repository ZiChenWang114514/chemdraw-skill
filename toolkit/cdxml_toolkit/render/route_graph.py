"""Shape of a multi-step route, read from which step makes what another step uses.

A route is a set of steps, each with substrates and products. This module
decides whether the steps form a linear chain, a convergent route (arms that
merge), reactions from one starting material (divergent) or anything between
these (branched), and splits a route into the trees that the drawing is made
of. Only a compound that one step makes and another uses links two steps: a
reagent used in several steps, or a by-product several steps give, is drawn at
each of them and does not change the shape.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from .schema import DEFAULT_WRAP, StepDescriptor, StepRunArrows

_CYCLE = (
    "The steps form a cycle: a product feeds back into its own route. Draw it with "
    "layout catalytic-cycle, or remove the step that closes the loop."
)


def _later_steps(species: str, steps: list[StepDescriptor], consumers: dict[str, list[int]]) -> set[int]:
    """Every step that uses ``species`` or anything made from it."""
    found: set[int] = set()
    ahead = [species]
    while ahead:
        for index in consumers.get(ahead.pop(), ()):
            if index not in found:
                found.add(index)
                ahead += steps[index].products
    return found


def _graph(steps: list[StepDescriptor]):
    """(species -> step it is carried on from, species -> steps that use it, step -> steps it needs)."""
    makers: dict[str, list[int]] = {}
    for index, step in enumerate(steps):
        for species in dict.fromkeys(step.products):
            makers.setdefault(species, []).append(index)
    consumers: dict[str, list[int]] = {}
    for index, step in enumerate(steps):
        for species in step.substrates:
            consumers.setdefault(species, []).append(index)
    # Later steps continue from the last maker of a species that does not need it itself; every
    # other one ends with a copy of it.
    producer = {species: found[0] if len(found) == 1 else
                next((i for i in reversed(found) if i not in _later_steps(species, steps, consumers)), found[0])
                for species, found in makers.items()}
    feeders = [
        list(dict.fromkeys(producer[s] for s in step.substrates if s in producer and producer[s] != i))
        for i, step in enumerate(steps)
    ]
    return producer, consumers, feeders


def linked_steps(steps: list[StepDescriptor]) -> list[StepDescriptor]:
    """The steps of a chain with each intermediate marked in both steps that share it.

    ``carried`` names the product the next step uses, wherever it stands among the
    products, and that species comes first among the next step's substrates, so the
    row layout draws it once and continues from it.
    """
    out = list(steps)
    for i in range(1, len(out)):
        carried = next((p for p in out[i - 1].products if p in out[i].substrates), None)
        if carried is None:
            continue
        out[i - 1] = replace(out[i - 1], carried=carried)
        others = list(out[i].substrates)
        others.remove(carried)  # one copy: a step that takes two molecules of it shows both
        out[i] = replace(out[i], substrates=[carried, *others])
    return out


Ring = list[tuple[int, str]]  # each step on the circle, and the species there that it starts from
MAX_RINGS = 4         # circles in one figure
MAX_RING_CHOICES = 80  # closed walks tried as the first circle
MAX_NEXT_RINGS = 12    # and as each circle after it


@dataclass(frozen=True)
class OffRing:
    """A step that is not on a circle: an arrow from ``start`` to ``end``.

    ``new`` is the one of them that this step brings into the drawing; None when both stand there already.
    ``beside`` marks the steps of a chain that starts from a species entering or leaving the cycle, not from one on it.
    """
    step: int
    start: str
    end: str
    new: str | None
    beside: bool = False


@dataclass(frozen=True)
class Contact:
    """How a circle meets one before it: a reaction or a species they share, or a species one hands the other."""
    ring: int   # the earlier circle
    kind: str   # "step", "species" or "exchange"
    here: int   # place on this circle: of the step ("step", "exchange") or the species ("species")
    there: int  # the same on the earlier circle
    name: str = ""


@dataclass(frozen=True)
class CatalyticCycle:
    """One or more circles that touch, and the steps beside them, as indices into the given steps."""
    rings: list[Ring]
    contacts: list[Contact]   # one for each circle after the first
    branches: list[OffRing]

    @property
    def ring(self) -> Ring:
        return self.rings[0]


def _closed_walks(steps: list[StepDescriptor]) -> list[Ring]:
    """Every closed walk that uses each step and each species at most once, best first.

    Consecutive steps share a species: a product of one is a substrate of the next. The longest
    walk is best. When several are as long (a proton that every step passes on links them too),
    the species that take part in the fewest steps come first, then those listed first.
    """
    users: dict[str, list[int]] = {}
    for index, step in enumerate(steps):
        for species in dict.fromkeys(step.substrates):
            users.setdefault(species, []).append(index)
    uses = _uses(steps)
    found: list[tuple[tuple, Ring]] = []

    def walk(path: Ring, seen: set[int]) -> None:
        first, start = path[0]
        here = path[-1][0]
        for species in dict.fromkeys(steps[here].products):
            if species == start:
                names = [name for _, name in path]
                place = sum(steps[i].substrates.index(name) for i, name in path)
                place += sum(steps[i].products.index(name)
                             for (i, _), name in zip(path, names[1:] + names[:1]))
                if len(path) > 1:
                    found.append(((-len(path), sum(uses[name] for name in names), place), list(path)))
                continue
            if any(species == name for _, name in path):
                continue
            for index in users.get(species, ()):
                if index > first and index not in seen:
                    walk(path + [(index, species)], seen | {index})

    for index, step in enumerate(steps):  # every ring is found once, from its first listed step
        for species in dict.fromkeys(step.substrates):
            walk([(index, species)], {index})
    return [ring for _, ring in sorted(found, key=lambda item: item[0])]


def _uses(steps: list[StepDescriptor]) -> dict[str, int]:
    """In how many steps each species takes part."""
    uses: dict[str, int] = {}
    for step in steps:
        for species in dict.fromkeys([*step.substrates, *step.products]):
            uses[species] = uses.get(species, 0) + 1
    return uses


def _contact(steps: list[StepDescriptor], rings: list[Ring], ring: Ring) -> Contact | None:
    """Where ``ring`` meets one of ``rings``; None when it does not, or could not be drawn beside them."""
    names = [name for _, name in ring]
    numbers = [index for index, _ in ring]
    uses = _uses(steps)
    met: list[tuple[tuple[int, int], Contact]] = []
    for k, other in enumerate(rings):
        other_names = [name for _, name in other]
        other_numbers = [index for index, _ in other]
        species = [name for name in names if name in other_names]
        shared = [index for index in numbers if index in other_numbers]
        if len(species) > 1 or species and shared:
            return None  # these two are one circle with a shortcut, not two circles
        if shared:
            met.append(((0, 0), Contact(k, "step", numbers.index(shared[0]), other_numbers.index(shared[0]))))
        elif species:
            met.append(((1, 0), Contact(k, "species", names.index(species[0]), other_names.index(species[0]), species[0])))
        else:
            for there, i in enumerate(other_numbers):
                for here, j in enumerate(numbers):
                    handed = [s for a, b in ((i, j), (j, i)) for s in steps[a].products if s in steps[b].substrates]
                    # Water or a base that many steps use says less about where the circles meet.
                    met += [((2, uses[s]), Contact(k, "exchange", here, there, s)) for s in handed]
    return min(met, key=lambda item: item[0])[1] if met else None


def _beside(steps: list[StepDescriptor], rings: list[Ring]) -> tuple[list[OffRing], list[int]]:
    """The steps off the circles in the order they can be drawn, and those that nothing leads to."""
    uses = _uses(steps)
    on_ring = {index for ring in rings for index, _ in ring}
    drawn = {name for ring in rings for _, name in ring}
    todo = [index for index in range(len(steps)) if index not in on_ring]
    # What enters or leaves at an arrow already drawn: a chain may lead to it or go on from it.
    around = {s for index in on_ring for s in (*steps[index].substrates, *steps[index].products)}
    out: list[OffRing] = []
    hung: set[str] = set()  # drawn in a chain beside the cycle

    def best(species: list[str], known: set[str]) -> str | None:
        return min((s for s in species if s in known), key=lambda s: uses[s], default=None)

    def far(species: list[str], other_side: str) -> str:
        """The species that carries a chain on: the one another waiting step makes or uses."""
        linked = {s for index in todo for s in getattr(steps[index], other_side)}
        return best(species, linked) or species[0]

    while todo:
        for known, beside in ((drawn, False), (around - drawn, True)):
            index = next((i for i in todo if {*steps[i].substrates, *steps[i].products} & known), None)
            if index is not None:
                break
        else:
            break
        todo.remove(index)
        step = steps[index]
        start, end, new = best(step.substrates, known), best(step.products, known), None
        if start is None:
            start = new = far(step.substrates, "products")
        elif end is None:
            end = new = far(step.products, "substrates")
        elif beside:
            new = end  # it joins two species that are not on the cycle; the second is drawn again
        beside = beside or bool({start, end} & hung)
        if beside and new:
            hung.add(new)
        out.append(OffRing(index, start, end, new, beside))
        drawn |= {start, end}
        around |= {*step.substrates, *step.products}
    return out, todo


def _hanging(steps: list[StepDescriptor], rings: list[Ring], contacts: list[Contact]) -> tuple[int, set[int]]:
    """How many steps nothing leads to, and the steps that would read better on a circle of their own."""
    branches, left = _beside(steps, rings)
    loose = {*left, *(b.step for b in branches if b.beside)}
    root = {name: name for ring in rings for _, name in ring}
    for branch in branches:
        if branch.new:
            origin = branch.end if branch.new == branch.start else branch.start
            root[branch.new] = root.get(origin, origin)
        elif root.get(branch.start, branch.start) == root.get(branch.end, branch.end):
            loose.add(branch.step)  # a chain that comes back to where it began
    for ring, contact in zip(rings[1:], contacts):
        if contact.kind == "exchange":
            here, there = steps[ring[contact.here][0]], steps[rings[contact.ring][contact.there][0]]
            if {*here.products} & {*there.substrates} and {*there.products} & {*here.substrates}:
                loose |= {ring[contact.here][0]}  # a pair that shuttles between two circles turns over itself
    return len(left), loose


def _loses_catalyst(ring: Ring, metals: Mapping[str, frozenset[str]]) -> bool:
    """Whether a circle starts on a metal and goes on through species without it, such as a reagent it passes on."""
    held = [metals.get(name, frozenset()) for _, name in ring]
    return any(held) and not frozenset.intersection(*held)


def _best_rings(steps: list[StepDescriptor], walks: list[Ring],
                metals: Mapping[str, frozenset[str]]) -> tuple[list[Ring], list[Contact]]:
    """The circles that follow one catalyst each, leave no step hanging in the air and hold the most steps.

    Of those that do so equally well, the fewest circles, then the walks that come first.
    """
    order = {id(ring): k for k, ring in enumerate(walks)}
    strays = {id(ring): _loses_catalyst(ring, metals) for ring in walks}
    uses = _uses(steps)
    best: tuple[tuple, list[Ring], list[Contact]] | None = None

    def extend(rings: list[Ring], contacts: list[Contact]) -> None:
        nonlocal best
        left, loose = _hanging(steps, rings, contacts)
        off = {*range(len(steps))} - {index for ring in rings for index, _ in ring}
        rank = (left, sum(strays[id(ring)] for ring in rings), len(loose), len(off), len(rings),
                sum(uses[c.name] for c in contacts if c.kind == "exchange"), [order[id(ring)] for ring in rings])
        if best is None or rank < best[0]:
            best = (rank, rings, contacts)
        if not off or len(rings) == MAX_RINGS:
            return
        nexts = [(ring, _contact(steps, rings, ring), {index for index, _ in ring}) for ring in walks]
        # A step that has its place beside the circles goes on a further one only where that one touches them.
        nexts = [(ring, contact) for ring, contact, on in nexts
                 if contact and (on & loose or on & off and contact.kind != "exchange")]
        for ring, contact in nexts[:MAX_NEXT_RINGS]:
            extend([*rings, ring], [*contacts, contact])

    for ring in walks[:MAX_RING_CHOICES]:
        extend([ring], [])
        if best and best[0][:4] == (0, 0, 0, 0):
            break
    return best[1], best[2]


def catalytic_cycle(steps: list[StepDescriptor],
                    metals: Mapping[str, frozenset[str]] = MappingProxyType({})) -> CatalyticCycle:
    """Split the steps into circles that touch and the steps beside them; ValueError if they do not fit.

    ``metals`` gives the metals in each species, so that a circle follows its catalyst.
    """
    if not steps:
        raise ValueError("The route has no steps.")
    walks = _closed_walks(steps)
    if not walks:
        used = {s for step in steps for s in step.substrates}
        made = {s for step in steps for s in step.products}
        breaks = [f"no step uses a product of step {n} ({', '.join(step.products)})"
                  for n, step in enumerate(steps, 1) if not used & set(step.products)]
        breaks += [f"no step makes a substrate of step {n} ({', '.join(step.substrates)})"
                   for n, step in enumerate(steps, 1) if not made & set(step.substrates)]
        raise ValueError("The steps do not form a closed catalytic cycle: " + ("; ".join(breaks) or "they do not "
                         "join up one after another") + ". The last step has to give back the species the first "
                         "one starts from, under the same id; for an open route leave out layout catalytic-cycle.")
    rings, contacts = _best_rings(steps, walks, metals)
    branches, left = _beside(steps, rings)
    if left:
        numbers = ", ".join(str(index + 1) for index in left)
        circles = "; ".join(", ".join(name for _, name in ring) for ring in rings)
        raise ValueError(
            f"Step {numbers} does not touch the rest of the figure. The cycle runs through {circles}; every other step "
            "must share a species id with it, or with a step that leads to or from it. Draw it as a separate figure.")
    return CatalyticCycle(rings, contacts, branches)


def cycle_order(steps: list[StepDescriptor]) -> list[int]:
    """The steps around a catalytic cycle, then those attached to it; ValueError if there is no cycle."""
    cycle = catalytic_cycle(steps)
    return list(dict.fromkeys([index for ring in cycle.rings for index, _ in ring] + [b.step for b in cycle.branches]))


def _topological(feeders: list[list[int]]) -> list[int]:
    remaining, order = set(range(len(feeders))), []
    while remaining:
        ready = [i for i in sorted(remaining) if all(f not in remaining for f in feeders[i])]
        if not ready:
            raise ValueError(_CYCLE)
        order.append(ready[0])
        remaining.discard(ready[0])
    return order


def _splits_target(step: StepDescriptor) -> bool:
    """Whether a retrosynthetic step cuts its target into several precursors."""
    return step.arrow_style == "retrosynthetic" and len(set(step.products)) > 1


def classify_route(steps: list[StepDescriptor]) -> tuple[str, list[int]]:
    """Return ``(kind, order)``: kind is linear, convergent, divergent, branched or catalytic-cycle.

    ``branched`` is any other route without a cycle: an intermediate carried on to several
    products, arms that merge as well, a retrosynthetic tree, or steps that share nothing.
    """
    if not steps:
        raise ValueError("The route has no steps.")
    # A cycle is looked for first: there a proton or water may leave in several steps.
    walks = _closed_walks(steps)
    if walks and len(walks[0]) > 2:
        return "catalytic-cycle", cycle_order(steps)
    _, consumers, feeders = _graph(steps)
    order = _topological(feeders)
    if len(steps) == 1:
        return "linear", [0]

    if not any(feeders):
        shared = any(len(users) == len(steps) for users in consumers.values())
        return ("divergent" if shared else "branched"), list(range(len(steps)))
    followers = [sum(index in feeds for feeds in feeders) for index in range(len(steps))]
    if (max(followers) > 1 or followers.count(0) > 1
            or any(followers[i] and _splits_target(step) for i, step in enumerate(steps))):
        return "branched", order
    chain = all(feeders[order[k]] == ([order[k - 1]] if k else []) for k in range(len(order)))
    return ("linear" if chain else "convergent"), order


def separate_routes(steps: list[StepDescriptor]) -> int:
    """How many groups of steps share no species with each other."""
    groups: list[set[str]] = []
    for step in steps:
        species = {*step.substrates, *step.products}
        apart = [group for group in groups if not group & species]
        groups = [*apart, species.union(*(group for group in groups if group & species))]
    return len(groups)


def arrange_route(steps: list[StepDescriptor], run_arrows: list[StepRunArrows]
                  ) -> tuple[str, list[StepDescriptor], list[StepRunArrows]]:
    """The layout the steps ask for, the steps in drawing order, and the run arrows renumbered to it."""
    kind, order = classify_route(steps)
    if kind == "linear" and len(steps) > 1:
        kind = "sequential"
    return kind, [steps[i] for i in order], [
        StepRunArrows(step=order.index(r.step - 1) + 1, runs=r.runs) for r in run_arrows]


@dataclass
class RouteStep:
    """One arrow of a drawn route and the arrows that start from its products."""
    step: StepDescriptor        # the species it starts from comes first among its substrates
    start: str | None = None    # that species, when it is already drawn as a product or shared start
    next: dict[str, list["RouteStep"]] = field(default_factory=dict)  # product -> steps that start from it

    def walk(self):
        """This step and every later one of its tree, each before the steps that follow it."""
        yield self
        for later in self.next.values():
            for step in later:
                yield from step.walk()


@dataclass
class RouteTree:
    """Steps drawn as one connected piece; several of them start from one shared species."""
    steps: list[RouteStep]

    def walk(self):
        for step in self.steps:
            yield from step.walk()


def _starting_from(step: StepDescriptor, species: str) -> StepDescriptor:
    return replace(step, substrates=[species, *(s for s in step.substrates if s != species)])


def _shared_starts(steps: list[StepDescriptor], feeders: list[list[int]], producer: dict[str, int]
                   ) -> list[tuple[str, list[int]]]:
    """Starting materials drawn once for several first steps, with those steps.

    One does this when it is the first substrate of each, or joins parts that share nothing else.
    """
    part = list(range(len(steps)))

    def find(i: int) -> int:
        while part[i] != i:
            i = part[i]
        return i

    for index, feeds in enumerate(feeders):
        for feeder in feeds:
            part[find(index)] = find(feeder)
    first = [i for i, feeds in enumerate(feeders) if not feeds]
    users: dict[str, list[int]] = {}
    for index in first:
        for species in dict.fromkeys(steps[index].substrates):
            if species not in producer:
                users.setdefault(species, []).append(index)

    def leads(species: str) -> bool:
        return all(steps[i].substrates[0] == species for i in users[species])

    groups, taken = [], set()
    for species in sorted(users, key=lambda s: not leads(s)):
        free = [i for i in users[species] if i not in taken]
        if len(free) > 1 and (leads(species) or len({find(i) for i in free}) > 1):
            groups.append((species, free))
            taken.update(free)
            for index in free[1:]:
                part[find(index)] = find(free[0])
    return groups


def route_trees(steps: list[StepDescriptor]) -> list[RouteTree]:
    """The route as trees, each before the ones that use what it makes.

    A step continues from the drawn product it uses. A step that joins several made
    compounds starts a tree of its own, where they are drawn again, unless one of them is
    carried on in other steps too: then it is one of the branches from there.
    """
    producer, consumers, feeders = _graph(steps)
    order = _topological(feeders)
    # The yield goes to the product that another step uses.
    nodes = [RouteStep(replace(step, carried=step.carried or next(
        (p for p in step.products if any(i != index for i in consumers.get(p, ()))), None)))
        for index, step in enumerate(steps)]
    root_of: dict[int, int] = {}
    tops: dict[int, list[int]] = {}
    shared = {i: (species, group) for species, group in _shared_starts(steps, feeders, producer) for i in group}
    for index in order:
        made = [s for s in dict.fromkeys(steps[index].substrates) if s in producer and producer[s] != index]
        forks = [s for s in made if len(consumers[s]) > 1]
        start = forks[0] if forks else made[0] if len(feeders[index]) == 1 else None
        if start is not None:
            feeder = producer[start]
            nodes[index] = RouteStep(_starting_from(nodes[index].step, start), start)
            nodes[feeder].next.setdefault(start, []).append(nodes[index])
            root_of[index] = root_of[feeder]
            continue
        species, group = shared.get(index, (None, [index]))
        if species is not None:
            nodes[index] = RouteStep(_starting_from(nodes[index].step, species), species if index != group[0] else None)
        root_of[index] = group[0]
        tops.setdefault(group[0], []).append(index)

    trees: list[RouteTree] = []
    seen: set[int] = set()

    def visit(root: int) -> None:
        if root in seen:
            return
        seen.add(root)
        for index in order:
            if root_of[index] == root:
                for feeder in feeders[index]:
                    visit(root_of[feeder])
        trees.append(RouteTree([nodes[i] for i in tops[root]]))

    for root in _last_first(tops, order, feeders, root_of):
        visit(root)
    return trees


def _last_first(tops: dict[int, list[int]], order: list[int], feeders: list[list[int]],
                root_of: dict[int, int]) -> list[int]:
    """Roots of the trees that no other tree uses, then the rest."""
    used = {root_of[f] for i in order for f in feeders[i] if root_of[f] != root_of[i]}
    return sorted(tops, key=lambda root: (root in used, order.index(root)))


def convergent_sections(steps: list[StepDescriptor]) -> list[list[StepDescriptor]]:
    """Rows of a route in which every row starts by drawing its substrates again.

    Each arm of a convergent route comes before the row in which it merges, and each branch
    after the row that makes what it starts from.
    """
    rows: list[list[StepDescriptor]] = []

    def follow(node: RouteStep, row: list[StepDescriptor]) -> None:
        row.append(node.step)
        later = [step for steps in node.next.values() for step in steps]
        if len(later) == 1 and not _splits_target(node.step):
            follow(later[0], row)
            return
        for step in later:
            rows.append([])
            follow(step, rows[-1])

    kind = classify_route(steps)[0]
    if kind == "divergent":
        raise ValueError("A route from one starting material is divergent, not convergent.")
    if kind == "catalytic-cycle":
        raise ValueError(_CYCLE)
    for tree in route_trees(steps):
        for node in tree.steps:
            rows.append([])
            follow(node, rows[-1])
    return rows


def draws_once(layout: str, wrap: str = DEFAULT_WRAP, runs: bool = False) -> bool:
    """Whether a layout draws the route as :func:`route_trees`, with every intermediate drawn once."""
    return layout in ("convergent", "divergent", "branched") and wrap != "repeat" and not runs


def drawn_steps(steps: list[StepDescriptor], layout: str, wrap: str = DEFAULT_WRAP
                ) -> list[tuple[StepDescriptor, str | None]]:
    """The steps in the order a layout writes them, each with the substrate that is already drawn.

    The substrates and products stand in the order in which the saved step lists them.
    """
    if layout == "catalytic-cycle":
        return [(step, None) for step in steps]
    if draws_once(layout, wrap):
        return [(node.step, node.start) for tree in route_trees(steps) for node in tree.walk()]
    out: list[tuple[StepDescriptor, str | None]] = []
    for row in route_rows(steps, layout):
        row = linked_steps(row)
        out += [(step, row[k - 1].carried if k else None) for k, step in enumerate(row)]
    return out


def route_rows(steps: list[StepDescriptor], layout: str) -> list[list[StepDescriptor]]:
    """The rows of a layout that redraws intermediates (see :func:`convergent_sections`)."""
    if layout == "divergent":
        return [[step] for step in steps]
    return convergent_sections(steps) if layout in ("convergent", "branched") else [steps]

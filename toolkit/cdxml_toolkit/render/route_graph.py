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

from dataclasses import dataclass, field, replace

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
        out[i] = replace(out[i], substrates=[carried, *(s for s in out[i].substrates if s != carried)])
    return out


@dataclass(frozen=True)
class CatalyticCycle:
    """The steps on the circle and the steps that hang off it, as indices into the given steps."""
    ring: list[tuple[int, str]]            # step, and the species on the circle it starts from
    branches: list[tuple[int, str, bool]]  # step, the ring species it touches, whether it starts there


def _find_ring(steps: list[StepDescriptor], min_steps: int) -> list[tuple[int, str]] | None:
    """The longest closed walk that uses each step and each species at most once.

    Consecutive steps share a species: a product of one is a substrate of the next. When
    several walks are as long (a proton that every step passes on links them too), the
    species that take part in the fewest steps make the ring, then those listed first.
    """
    users: dict[str, list[int]] = {}
    uses: dict[str, int] = {}
    for index, step in enumerate(steps):
        for species in dict.fromkeys(step.substrates):
            users.setdefault(species, []).append(index)
        for species in dict.fromkeys([*step.substrates, *step.products]):
            uses[species] = uses.get(species, 0) + 1

    best: tuple[tuple, list[tuple[int, str]]] | None = None

    def walk(path: list[tuple[int, str]], seen: set[int]) -> None:
        nonlocal best
        first, start = path[0]
        here = path[-1][0]
        for species in dict.fromkeys(steps[here].products):
            if species == start:
                names = [name for _, name in path]
                place = sum(steps[i].substrates.index(name) for i, name in path)
                place += sum(steps[i].products.index(name)
                             for (i, _), name in zip(path, names[1:] + names[:1]))
                rank = (-len(path), sum(uses[name] for name in names), place)
                if len(path) >= min_steps and (best is None or rank < best[0]):
                    best = (rank, list(path))
                continue
            if any(species == name for _, name in path):
                continue
            for index in users.get(species, ()):
                if index > first and index not in seen:
                    walk(path + [(index, species)], seen | {index})

    for index, step in enumerate(steps):  # every ring is found once, from its first listed step
        for species in dict.fromkeys(step.substrates):
            walk([(index, species)], {index})
    return best[1] if best else None


def catalytic_cycle(steps: list[StepDescriptor], min_steps: int = 2) -> CatalyticCycle:
    """Split the steps into one ring and the branches attached to it; ValueError if they do not fit."""
    if not steps:
        raise ValueError("The route has no steps.")
    ring = _find_ring(steps, min_steps)
    if ring is None:
        used = {s for step in steps for s in step.substrates}
        made = {s for step in steps for s in step.products}
        breaks = [f"no step uses a product of step {n} ({', '.join(step.products)})"
                  for n, step in enumerate(steps, 1) if not used & set(step.products)]
        breaks += [f"no step makes a substrate of step {n} ({', '.join(step.substrates)})"
                   for n, step in enumerate(steps, 1) if not made & set(step.substrates)]
        raise ValueError("The steps do not form a closed catalytic cycle: " + ("; ".join(breaks) or "they do not "
                         "join up one after another") + ". The last step has to give back the species the first "
                         "one starts from, under the same id; for an open route leave out layout catalytic-cycle.")
    on_ring = {name for _, name in ring}
    ring_steps = {index for index, _ in ring}
    branches = []
    for index, step in enumerate(steps):
        if index in ring_steps:
            continue
        starts = [s for s in dict.fromkeys(step.substrates) if s in on_ring]
        ends = [s for s in dict.fromkeys(step.products) if s in on_ring]
        if len(starts) + len(ends) != 1:
            where = (f"touches the cycle at more than one species ({', '.join(starts + ends)})" if starts or ends
                     else "does not touch any species of the cycle")
            raise ValueError(
                f"Step {index + 1} {where}. The cycle runs through {', '.join(name for _, name in ring)}; a step "
                "outside it (precatalyst activation, a resting state) must start from or end at exactly one of "
                "them. Draw anything else as a separate figure.")
        branches.append((index, (starts + ends)[0], bool(starts)))
    return CatalyticCycle(ring, branches)


def cycle_order(steps: list[StepDescriptor]) -> list[int]:
    """The steps around a catalytic cycle, then those attached to it; ValueError if there is no cycle."""
    cycle = catalytic_cycle(steps)
    return [index for index, *_ in (*cycle.ring, *cycle.branches)]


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
    if _find_ring(steps, min_steps=3) is not None:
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

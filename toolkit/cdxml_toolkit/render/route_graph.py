"""Shape of a multi-step route, read from which step makes what another step uses.

A route is a set of steps, each with substrates and products. This module
decides whether the steps form a linear chain, a convergent route (arms that
merge) or reactions from one starting material (divergent), and for a
convergent route splits it into rows. Anything else is refused rather than
approximated.
"""
from __future__ import annotations

from dataclasses import dataclass

from .schema import StepDescriptor

_UNSUPPORTED = (
    "The steps are not a linear route, a convergent route (arms that merge) or a set of "
    "reactions from one starting material, so they cannot be laid out."
)

_CYCLE = (
    "The steps form a cycle: a product feeds back into its own route. Draw it with "
    "layout catalytic-cycle, or remove the step that closes the loop."
)


def _graph(steps: list[StepDescriptor]):
    producer: dict[str, int] = {}
    for index, step in enumerate(steps):
        for species in step.products:
            if species in producer:
                raise ValueError(f"Species {species} is produced by more than one step. Give the second one "
                                 "its own id with the same smiles.")
            producer[species] = index
    consumers: dict[str, list[int]] = {}
    for index, step in enumerate(steps):
        for species in step.substrates:
            consumers.setdefault(species, []).append(index)
    feeders = [
        list(dict.fromkeys(producer[s] for s in step.substrates if s in producer and producer[s] != i))
        for i, step in enumerate(steps)
    ]
    return producer, consumers, feeders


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


def classify_route(steps: list[StepDescriptor]) -> tuple[str, list[int]]:
    """Return ``(kind, order)``: kind is linear, convergent, divergent or catalytic-cycle."""
    if not steps:
        raise ValueError("The route has no steps.")
    # A cycle is looked for first: there a proton or water may leave in several steps.
    if _find_ring(steps, min_steps=3) is not None:
        return "catalytic-cycle", cycle_order(steps)
    producer, consumers, feeders = _graph(steps)
    order = _topological(feeders)
    if len(steps) == 1:
        return "linear", [0]

    consumed = {species for species in consumers if species in producer}
    finals = [i for i, step in enumerate(steps) if not any(p in consumed for p in step.products)]
    shared = [species for species, users in consumers.items() if len(users) > 1]

    if not shared and len(finals) == 1:
        chain = all(feeders[order[k]] == ([order[k - 1]] if k else []) for k in range(len(order)))
        return ("linear" if chain else "convergent"), order
    if len(shared) == 1 and len(finals) == len(steps) and all(shared[0] in s.substrates for s in steps):
        return "divergent", list(range(len(steps)))
    raise ValueError(_UNSUPPORTED)


def convergent_sections(steps: list[StepDescriptor]) -> list[list[StepDescriptor]]:
    """Rows of a convergent route: each arm first, then the merge row (with any chain after it)."""
    kind, order = classify_route(steps)
    if kind == "divergent":
        raise ValueError("A route from one starting material is divergent, not convergent.")
    if kind == "catalytic-cycle":
        raise ValueError(_CYCLE)
    _, _, feeders = _graph(steps)
    sections: list[list[StepDescriptor]] = []
    seen: set[int] = set()

    def build(last: int) -> None:
        chain, current = [last], last
        seen.add(last)
        while len(feeders[current]) == 1:
            current = feeders[current][0]
            if current in seen:
                raise ValueError(_CYCLE)
            seen.add(current)
            chain.insert(0, current)
        for feeder in feeders[current]:
            build(feeder)
        sections.append([steps[i] for i in chain])

    build(order[-1])
    return sections

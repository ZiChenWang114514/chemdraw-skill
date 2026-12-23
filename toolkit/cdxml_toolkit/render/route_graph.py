"""Shape of a multi-step route, read from which step makes what another step uses.

A route is a set of steps, each with substrates and products. This module
decides whether the steps form a linear chain, a convergent route (arms that
merge) or reactions from one starting material (divergent), and for a
convergent route splits it into rows. Anything else is refused rather than
approximated. Only a compound that one step makes and another uses links two
steps: a reagent used in several steps, or a by-product several steps give, is
drawn at each of them and does not change the shape.
"""
from __future__ import annotations

from dataclasses import replace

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
    used = {species for step in steps for species in step.substrates}
    producer: dict[str, int] = {}
    for index, step in enumerate(steps):
        for species in step.products:
            if species in producer and species in used:
                raise ValueError(f"Species {species} is produced by more than one step and used by another. If it "
                                 "is meant as a separate copy, list it under a second id.")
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


def _detect_catalytic_cycle(
    steps: list[StepDescriptor],
    producer: dict[str, int],
    consumers: dict[str, list[int]],
    feeders: list[list[int]],
    *,
    min_steps: int = 3,
) -> list[int] | None:
    """Return the step indices around a closed catalytic cycle, or None if not a single cycle."""
    n = len(steps)
    if n < min_steps:
        return None
    if any(len(f) != 1 for f in feeders):
        return None
    if any(len(users) > 1 for sp, users in consumers.items() if sp in producer):
        return None
    successors: dict[int, list[int]] = {i: [] for i in range(n)}
    for step_idx, f_list in enumerate(feeders):
        successors[f_list[0]].append(step_idx)
    if any(len(succ) != 1 for succ in successors.values()):
        return None
    order: list[int] = []
    visited: set[int] = set()
    cur = 0
    while cur not in visited:
        visited.add(cur)
        order.append(cur)
        cur = successors[cur][0]
    if cur == 0 and len(order) == n:
        return order
    return None


def cycle_order(steps: list[StepDescriptor]) -> list[int]:
    """Return the step order for a catalytic cycle (or sequential order if open)."""
    if not steps:
        raise ValueError("The route has no steps.")
    producer, consumers, feeders = _graph(steps)
    detected = _detect_catalytic_cycle(steps, producer, consumers, feeders, min_steps=2)
    if detected is not None:
        return detected
    return list(range(len(steps)))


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
    producer, consumers, feeders = _graph(steps)
    cycle = _detect_catalytic_cycle(steps, producer, consumers, feeders, min_steps=3)
    if cycle is not None:
        return "catalytic-cycle", cycle
    order = _topological(feeders)
    if len(steps) == 1:
        return "linear", [0]

    if not any(feeders):
        if any(len(users) == len(steps) for users in consumers.values()):
            return "divergent", list(range(len(steps)))
        made = [p for step in steps for p in dict.fromkeys(step.products)]
        twice = [p for p in dict.fromkeys(made) if made.count(p) > 1]
        raise ValueError((f"Species {', '.join(twice)} is produced by more than one step. " if twice else "")
                         + _UNSUPPORTED)
    followers = [[i for i, feeds in enumerate(feeders) if index in feeds] for index in range(len(steps))]
    for index, step in enumerate(steps):
        if len(followers[index]) > 1:
            branch = [p for p in dict.fromkeys(step.products) if any(i != index for i in consumers.get(p, ()))]
            raise ValueError(_branch_message(branch))
    if sum(not later for later in followers) != 1:
        raise ValueError(_UNSUPPORTED)
    chain = all(feeders[order[k]] == ([order[k - 1]] if k else []) for k in range(len(order)))
    return ("linear" if chain else "convergent"), order


def _branch_message(species: list[str]) -> str:
    """Why a route that splits part-way is refused, and how to draw it."""
    names = ", ".join(species)
    start = f"the reactions of {names}" if len(species) == 1 else f"one figure for each branch, from {names}"
    return (f"The route branches at {names}: more than one later step uses what one step makes, and no layout "
            f"draws a route that branches part-way. Draw separate figures: the steps up to {names}, then {start}.")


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

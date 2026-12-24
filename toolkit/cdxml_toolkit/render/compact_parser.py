"""compact_parser.py — Parse compact reaction scheme syntax into SchemeDescriptor.

Transforms a concise text notation (see COMPACT_SYNTAX.md) into the same
SchemeDescriptor dataclasses produced by the YAML parser.

Grammar highlights:
    ArBr{BrC1=CC=CC=C1} --> product{c1ccc(N2CCCCC2)cc1} (94%)
      above: piperidine{C1CCNCC1}, "Pd-RuPhos (0.5 mol%)"
      below: "NaOtBu, THF", "85 deg C, 6 hrs"
"""

from __future__ import annotations

import re
from typing import Optional

from .route_graph import arrange_route
from .schema import (
    StructureRef,
    ArrowContent,
    StepDescriptor,
    RunArrowEntry,
    StepRunArrows,
    SchemeDescriptor,
    VALID_LAYOUTS,
    DEFAULT_WRAP,
    VALID_WRAPS,
    VALID_ARROW_STYLES,
)


# Directives, written "@name value"; "@conditions" opens the condition key.
DIRECTIVES = ("layout", "wrap", "steps_per_row", "max_row_width", "gap_scale", "title", "conditions")


# ── Error type ────────────────────────────────────────────────────────

class ParseError(Exception):
    """Syntax or semantic error with optional line number."""

    def __init__(self, message: str, line: int | None = None):
        self.line = line
        if line is not None:
            super().__init__(f"Line {line}: {message}")
        else:
            super().__init__(message)


# ── Low-level helpers ─────────────────────────────────────────────────

def _split_respecting(text: str, delimiter: str) -> list[str]:
    """Split *text* on *delimiter*, skipping occurrences inside ``{}`` or ``\"\"``."""
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    in_quote = False
    i = 0
    dlen = len(delimiter)
    while i < len(text):
        ch = text[i]
        if ch == '"' and depth == 0:
            in_quote = not in_quote
            current.append(ch)
        elif ch == '{' and not in_quote:
            depth += 1
            current.append(ch)
        elif ch == '}' and not in_quote:
            depth = max(depth - 1, 0)
            current.append(ch)
        elif (
            not in_quote
            and depth == 0
            and text[i : i + dlen] == delimiter
        ):
            parts.append("".join(current))
            current = []
            i += dlen
            continue
        else:
            current.append(ch)
        i += 1
    parts.append("".join(current))
    return parts


# Arrow regex fragments (compiled once)
_ARROW_PATTERNS = [
    # order matters: longer/more-specific first
    (re.compile(r"<=>"), "reversible"),  # equilibrium arrow
    (re.compile(r"<->"), "resonance"),   # double-headed resonance arrow
    (re.compile(r"==>"), "solid"),       # a plain solid arrow (no separate parallel layout)
    (re.compile(r"=>"), "retrosynthetic"),  # open arrow, target to precursors
    (re.compile(r"\.\.>"), "dashed"),
    (re.compile(r"-->"), "solid"),
    (re.compile(r"[Xx]>"), "failed"),
]


def _find_arrows(line: str) -> list[tuple[int, int, str, str | None]]:
    """Return ``[(start, end, arrow_style, label_or_None), ...]`` for every
    arrow token in *line* that is outside ``{}`` and ``\"\"``."""
    arrows: list[tuple[int, int, str, str | None]] = []
    depth = 0
    in_quote = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == '"' and depth == 0:
            in_quote = not in_quote
            i += 1
            continue
        if ch == '{' and not in_quote:
            depth += 1
            i += 1
            continue
        if ch == '}' and not in_quote:
            depth = max(depth - 1, 0)
            i += 1
            continue
        if depth > 0 or in_quote:
            i += 1
            continue
        # Try each arrow pattern at position i
        for pat, style in _ARROW_PATTERNS:
            m = pat.match(line, i)
            if m:
                end = m.end()
                # Check for |label| immediately after
                label: str | None = None
                if end < len(line) and line[end] == '|':
                    pipe_close = line.find('|', end + 1)
                    if pipe_close > end:
                        label = line[end + 1 : pipe_close]
                        end = pipe_close + 1
                arrows.append((m.start(), end, style, label))
                i = end
                break
        else:
            i += 1
    return arrows


def _strip_trailing_yield(line: str) -> tuple[str, str | None]:
    """Remove a trailing ``(N%)`` yield annotation that is outside ``{}``.

    Returns ``(cleaned_line, yield_string_or_None)``.
    """
    depth = 0
    in_quote = False
    last_close = -1
    for i, ch in enumerate(line):
        if ch == '"' and depth == 0:
            in_quote = not in_quote
        elif ch == '{' and not in_quote:
            depth += 1
        elif ch == '}' and not in_quote:
            depth = max(depth - 1, 0)
        elif ch == ')' and depth == 0 and not in_quote:
            last_close = i
    if last_close < 1:
        return line, None
    # Walk backwards from last_close to find matching '('
    depth = 0
    in_quote = False
    open_pos = -1
    for i in range(last_close, -1, -1):
        ch = line[i]
        if ch == ')':
            depth += 1
        elif ch == '(':
            depth -= 1
            if depth == 0:
                open_pos = i
                break
    if open_pos < 0:
        return line, None
    content = line[open_pos + 1 : last_close]
    if '%' in content:
        return line[:open_pos].rstrip(), content
    return line, None


# ── Species token parsing ─────────────────────────────────────────────

_ID_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_-]*$')


def _parse_species_token(
    token: str, lineno: int | None = None
) -> tuple[str, str | None, str | None]:
    """Parse a single species token into ``(id, smiles_or_None, label_or_None)``.

    Accepted forms::

        ArBr                     → ("ArBr",  None,    None)
        ArBr{BrC1=CC=CC=C1}     → ("ArBr",  "BrC1…", None)
        "1"{BrC1=CC=CC=C1}      → ("1",     "BrC1…", "1")
        "1"                      → ("1",     None,    "1")
    """
    token = token.strip()
    if not token:
        raise ParseError("Empty species token", lineno)

    smiles: str | None = None
    label: str | None = None

    # Extract {SMILES}
    brace_open = -1
    depth = 0
    in_q = False
    for i, ch in enumerate(token):
        if ch == '"':
            in_q = not in_q
        elif ch == '{' and not in_q and depth == 0:
            brace_open = i
            depth += 1
        elif ch == '{' and not in_q:
            depth += 1
        elif ch == '}' and not in_q:
            depth -= 1

    if brace_open >= 0:
        brace_close = token.rfind('}')
        if brace_close <= brace_open:
            raise ParseError(f"Unclosed '{{' in species: {token}", lineno)
        smiles = token[brace_open + 1 : brace_close]
        if token[brace_close + 1:].strip():
            raise ParseError(
                f"Unexpected text after a structure: {token[brace_close + 1:].strip()!r}. "
                "A number is written in front of the braces as \"3a\"{SMILES}, a condition-key letter "
                "after the arrow as -->|a|", lineno)
        id_part = token[:brace_open].strip()
    else:
        id_part = token

    # Quoted ID → also becomes label
    if id_part.startswith('"') and id_part.endswith('"') and len(id_part) >= 2:
        id_str = id_part[1:-1]
        label = id_str
    elif id_part.startswith('"'):
        raise ParseError(f"Unclosed quote in species ID: {token}", lineno)
    else:
        id_str = id_part

    if not id_str:
        raise ParseError(f"Empty species ID: {token}", lineno)

    return id_str, smiles, label


def _same_structure(first: str, second: str) -> bool:
    """Whether two SMILES describe one structure; unreadable ones must be the same text."""
    from rdkit import Chem

    from ..chemistry_semantics import semantic_key

    if first.strip() == second.strip():
        return True
    mols = [Chem.MolFromSmiles(smiles) for smiles in (first, second)]
    return None not in mols and semantic_key(mols[0]) == semantic_key(mols[1])


def _add_structure(structures: dict[str, StructureRef], sid: str, smiles: str | None, label: str | None,
                   lineno: int | None) -> None:
    """Enter an inline species, or complete the entry its id already has; one id is one structure."""
    known = structures.setdefault(sid, StructureRef(id=sid))
    if smiles and known.smiles and not _same_structure(known.smiles, smiles):
        raise ParseError(f"{sid!r} is given two different structures, {known.smiles} and {smiles}. "
                         "Use another id for the second one", lineno)
    known.smiles = known.smiles or smiles
    known.label = known.label or label


# ── Condition items parsing ───────────────────────────────────────────

def _parse_condition_items(
    text: str,
    structures: dict[str, StructureRef],
    lineno: int | None = None,
) -> ArrowContent:
    """Parse a comma-separated list of condition items into :class:`ArrowContent`.

    Rules:
    - ``"quoted text"`` → text label
    - ``bare_id`` → structure reference
    - ``bare_id{SMILES}`` → define structure inline + reference it
    """
    ac = ArrowContent()
    items = _split_respecting(text.strip(), ",")
    for raw in items:
        item = raw.strip()
        if not item:
            continue
        if item.startswith('"') and item.endswith('"') and len(item) >= 2:
            # Text label
            ac.text.append(item[1:-1])
        elif '{' in item:
            # Inline structure definition
            sid, smi, lbl = _parse_species_token(item, lineno)
            _add_structure(structures, sid, smi, lbl, lineno)
            ac.structures.append(sid)
        else:
            # Bare structure reference
            ac.structures.append(item)
    return ac


# ── Run arrow parsing ─────────────────────────────────────────────────

def _parse_run_arrow(text: str, lineno: int | None = None) -> RunArrowEntry:
    """Parse ``"input" -> "output"`` into a :class:`RunArrowEntry`."""
    parts = text.split('->')
    if len(parts) != 2:
        raise ParseError(
            f"Run arrow must have exactly one '->': {text!r}", lineno
        )
    inp = parts[0].strip().strip('"')
    out = parts[1].strip().strip('"')
    if not inp or not out:
        raise ParseError(f"Empty input or output in run arrow: {text!r}", lineno)
    return RunArrowEntry(input_label=inp, output_label=out)


# ── Reaction lines ────────────────────────────────────────────────────

def _parse_chain(
    line: str, lineno: int, structures: dict[str, StructureRef],
) -> tuple[list[list[str]], list[tuple[str, str | None]], str | None]:
    """One reaction line as (species ids between the arrows, (style, letters) of each arrow, yield).

    Structures defined inline are added to *structures*.
    """
    chain, yield_str = _strip_trailing_yield(line)
    arrows = _find_arrows(chain)
    if not arrows:
        raise ParseError("No arrow found in reaction chain", lineno)
    starts = [0] + [end for _, end, _, _ in arrows]
    ends = [start for start, _, _, _ in arrows] + [len(chain)]
    groups: list[list[str]] = []
    for idx, (start, end) in enumerate(zip(starts, ends)):
        group = []
        for token in _split_respecting(chain[start:end].strip(), '+'):
            if not token.strip():
                continue
            sid, smi, lbl = _parse_species_token(token, lineno)
            group.append(sid)
            _add_structure(structures, sid, smi, lbl, lineno)
        if not group:
            raise ParseError("Missing substrates before first arrow" if idx == 0
                             else f"Missing species after arrow {idx}", lineno)
        groups.append(group)
    return groups, [(style, letters) for _, _, style, letters in arrows], yield_str


def _step_conditions(
    given: dict[int, list[tuple[str, int]]], step_num: int, num_steps: int,
    structures: dict[str, StructureRef],
) -> ArrowContent:
    """What was written above (or below) one arrow; key 0 holds lines given without a step number."""
    content = ArrowContent()
    key = step_num if step_num in given or num_steps > 1 else 0
    for raw_text, lineno in given.get(key, []):
        part = _parse_condition_items(raw_text, structures, lineno)
        content.structures.extend(part.structures)
        content.text.extend(part.text)
    return content


# ── Main parser ───────────────────────────────────────────────────────

def parse_compact(text: str) -> SchemeDescriptor:
    """Parse compact syntax text into a :class:`SchemeDescriptor`."""
    lines = text.split('\n')

    # Collected state
    directives: dict[str, str] = {}
    structures: dict[str, StructureRef] = {}
    chains: list[tuple[str, int]] = []  # reaction lines in the order given; steps are numbered through them
    steps_so_far = 0
    # Conditions collected per step-number (1-indexed); 0 = implicit single-step
    step_above: dict[int, list[tuple[str, int]]] = {}   # step → [(raw_text, lineno)]
    step_below: dict[int, list[tuple[str, int]]] = {}
    step_runs: dict[int, list[tuple[str, int]]] = {}
    condition_key_entries: dict[str, str] = {}

    current_step: int = 0  # 0 = implicit single-step context
    in_conditions_block = False

    for raw_lineno, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip()

        # Blank line
        if not line or line.isspace():
            continue

        # Comment
        if line.lstrip().startswith('#'):
            continue

        # Row separator — not supported in compact syntax
        if line.strip() == '---':
            raise ParseError(
                "Row separators (---) are not supported in compact syntax. "
                "Use YAML format for stacked-rows layout.",
                raw_lineno,
            )

        # Directive
        if line.startswith('@'):
            in_conditions_block = False
            rest = line[1:].strip()
            parts = rest.split(None, 1)
            if not parts:
                raise ParseError("Empty directive", raw_lineno)
            key = parts[0].rstrip(':')
            if key not in DIRECTIVES:
                raise ParseError(f"Unknown directive '@{key}'. Accepted: "
                                 + ", ".join(f"@{name}" for name in DIRECTIVES), raw_lineno)
            if key == 'conditions':
                in_conditions_block = True
                continue
            val = parts[1].strip('"') if len(parts) > 1 else ""
            directives[key] = val
            continue

        # Condition key entry: (a) "..."
        if in_conditions_block:
            m = re.match(r'^\(([a-zA-Z0-9]+)\)\s*"(.*)"', line.strip())
            if m:
                condition_key_entries[m.group(1)] = m.group(2)
                continue
            else:
                in_conditions_block = False
                # fall through to other parsing

        # Step block header: "step N:"
        m_step = re.match(r'^step\s+(\d+)\s*:', line)
        if m_step:
            current_step = int(m_step.group(1))
            continue

        # Definition line: "id: {SMILES}" or "id: name ..." or "id: file ..."
        m_def = re.match(
            r'^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)', line
        )
        if m_def and not line.lstrip().startswith(('above', 'below', 'run')):
            sid = m_def.group(1)
            spec = m_def.group(2).strip()
            sref = StructureRef(id=sid)

            if spec.startswith('{'):
                close = spec.rfind('}')
                if close < 0:
                    raise ParseError(f"Unclosed '{{' in definition of {sid}", raw_lineno)
                sref.smiles = spec[1:close]
                remainder = spec[close + 1 :].strip()
                # Check for label "..."
                lm = re.match(r'label\s+"([^"]*)"', remainder)
                if lm:
                    sref.label = lm.group(1)
            elif spec.startswith('name'):
                nm = re.match(r'name\s+"([^"]*)"', spec)
                if nm:
                    sref.name = nm.group(1)
                else:
                    raise ParseError(f"Invalid name spec for {sid}", raw_lineno)
            elif spec.startswith('file'):
                fm = re.match(r'file\s+"([^"]*)"', spec)
                if fm:
                    sref.file = fm.group(1)
                else:
                    raise ParseError(f"Invalid file spec for {sid}", raw_lineno)
            else:
                raise ParseError(f"Unknown definition spec for {sid}: {spec}", raw_lineno)

            if sid in structures:
                raise ParseError(f"Duplicate structure definition: {sid}", raw_lineno)
            structures[sid] = sref
            continue

        # Indented condition/run line
        if line.startswith((' ', '\t')):
            stripped = line.strip()

            # Step-indexed: [N] above: ... or [N] below: ...
            m_idx = re.match(r'^\[(\d+)\]\s*(above|below)\s*:\s*(.*)', stripped)
            if m_idx:
                step_num = int(m_idx.group(1))
                position = m_idx.group(2)
                content = m_idx.group(3)
                target = step_above if position == 'above' else step_below
                target.setdefault(step_num, []).append((content, raw_lineno))
                continue

            # above: / below:
            if stripped.startswith('above:') or stripped.startswith('below:'):
                position = 'above' if stripped.startswith('above') else 'below'
                content = stripped.split(':', 1)[1].strip()
                target = step_above if position == 'above' else step_below
                target.setdefault(current_step, []).append((content, raw_lineno))
                continue

            # run: "in" -> "out"  or  run[N]: "in" -> "out"
            m_run = re.match(r'^run(?:\[(\d+)\])?\s*:\s*(.*)', stripped)
            if m_run:
                step_num = int(m_run.group(1)) if m_run.group(1) else current_step
                step_runs.setdefault(step_num, []).append(
                    (m_run.group(2), raw_lineno)
                )
                continue

        # If none of the above matched, try reaction chain
        # A reaction chain must contain at least one arrow
        arrows = _find_arrows(line)
        if arrows:
            chains.append((line, raw_lineno))
            # Indented lines under a reaction with one arrow belong to that arrow.
            current_step = steps_so_far + 1 if len(arrows) == 1 else 0
            steps_so_far += len(arrows)
            continue

        # Before giving up, check for common syntax errors
        if '{' in line and line.count('{') != line.count('}'):
            raise ParseError(
                "Unclosed '{' in line (mismatched braces)", raw_lineno
            )
        if line.count('"') % 2 != 0:
            raise ParseError(
                "Unclosed quote in line (odd number of '\"')", raw_lineno
            )
        raise ParseError(f"Unrecognized line: {line!r}", raw_lineno)

    # ── Require a reaction chain ──────────────────────────────────
    if not chains:
        raise ParseError("No reaction chain found (missing --> arrow)")
    num_steps = steps_so_far
    for given in (step_above, step_below, step_runs):
        for step_num, entries in given.items():
            if step_num > num_steps or (step_num == 0 and num_steps > 1 and given is not step_runs):
                named = f" (it names step {step_num})" if step_num else ""
                raise ParseError(
                    f"This line belongs to no arrow{named}: the scheme has {num_steps} step(s). Name the step it goes "
                    "with (step 1:, step 2:), or write it directly under a reaction line that has one arrow",
                    entries[0][1])

    # ── Parse the reaction lines into steps ───────────────────────
    cyclic = directives.get('layout') == 'catalytic-cycle'
    steps: list[StepDescriptor] = []
    for line, lineno in chains:
        groups, arrows, yield_str = _parse_chain(line, lineno, structures)
        extra = next((group for group in groups[1:-1] if len(group) > 1), None)
        if cyclic and extra:
            raise ParseError(
                f"In a catalytic cycle '{' + '.join(extra)}' between two arrows does not say which species leaves "
                "the first step and which enters the second. Write one reaction line per step, for example "
                "'A + X --> B' and 'B + Y --> C + Z'", lineno)
        for i, (style, letters) in enumerate(arrows):
            step_num = len(steps) + 1  # 1-indexed
            above = _step_conditions(step_above, step_num, num_steps, structures)
            below = _step_conditions(step_below, step_num, num_steps, structures)
            # Letters on the arrow point into the condition key, which holds the text.
            marks = [part for part in re.split(r'[,\s]+', letters or "") if part]
            missing = [mark for mark in marks if mark not in condition_key_entries]
            if missing:
                raise ParseError(
                    f"The arrow is marked ({', '.join(missing)}) but the condition key has no such entry. "
                    'Add "@conditions" and a line like (a) "Pd/C, H2"', lineno)
            if marks:
                below.text.insert(0, ",".join(marks))
            steps.append(StepDescriptor(
                substrates=groups[i],
                products=groups[i + 1],
                above_arrow=above if (above.structures or above.text) else None,
                below_arrow=below if (below.structures or below.text) else None,
                yield_=(yield_str if i == len(arrows) - 1 else None),
                number=step_num if num_steps > 1 else None,
                arrow_style=style,
            ))

    # ── Build run arrows ──────────────────────────────────────────
    run_arrows: list[StepRunArrows] = []
    for step_key, run_lines in sorted(step_runs.items()):
        # Map key 0 → step 1
        step_num = step_key if step_key > 0 else 1
        entries: list[RunArrowEntry] = []
        for raw_text, ln in run_lines:
            entries.append(_parse_run_arrow(raw_text, ln))
        run_arrows.append(StepRunArrows(step=step_num, runs=entries))

    # ── Determine layout ──────────────────────────────────────────
    explicit_layout = 'layout' in directives
    layout = directives.get('layout', 'linear')
    if not explicit_layout:
        if num_steps > 1:
            layout = 'sequential'
    if layout not in VALID_LAYOUTS:
        raise ParseError(f"Unknown layout: {layout!r}")
    if layout == 'divergent' and len(chains) == 1 and num_steps > 1:
        raise ParseError("One reaction chain cannot be divergent. Write each reaction of the common starting "
                         "material on its own line")
    if len(chains) > 1 and not cyclic:
        # Separate reaction lines may form any route, so read its shape from the steps.
        try:
            kind, steps, run_arrows = arrange_route(steps, run_arrows)
        except ValueError as exc:
            raise ParseError(str(exc)) from exc
        # A branched route holds forks, merges or both, so either name fits it.
        if explicit_layout and layout != kind and not (kind == 'branched' and layout in ('convergent', 'divergent')):
            raise ParseError(f"These reaction lines form a {kind} route, not @layout {layout}; "
                             "leave the directive out or change the steps")
        layout = kind

    wrap = directives.get('wrap', DEFAULT_WRAP)
    if wrap not in VALID_WRAPS:
        raise ParseError(f"Unknown wrap: {wrap!r}")

    steps_per_row: int | None = None
    if 'steps_per_row' in directives:
        try:
            steps_per_row = int(directives['steps_per_row'])
        except ValueError:
            raise ParseError(f"steps_per_row must be integer: {directives['steps_per_row']!r}")

    max_row_width: float | None = None
    if 'max_row_width' in directives:
        try:
            max_row_width = float(directives['max_row_width'])
        except ValueError:
            raise ParseError(f"max_row_width must be a number: {directives['max_row_width']!r}")
        if max_row_width <= 0:
            raise ParseError("max_row_width must be > 0")

    gap_scale = 1.0
    if 'gap_scale' in directives:
        try:
            gap_scale = float(directives['gap_scale'])
        except ValueError:
            raise ParseError(f"gap_scale must be a number: {directives['gap_scale']!r}")
        if gap_scale <= 0:
            raise ParseError("gap_scale must be > 0")

    title = directives.get('title')

    cond_key = condition_key_entries if condition_key_entries else None

    # ── Validate references ───────────────────────────────────────
    for step in steps:
        for sid in step.substrates + step.products:
            if sid not in structures:
                raise ParseError(f"Undefined structure reference: {sid!r}")
        for ac in (step.above_arrow, step.below_arrow):
            if ac:
                for sid in ac.structures:
                    if sid not in structures:
                        raise ParseError(f"Undefined structure reference in conditions: {sid!r}")

    return SchemeDescriptor(
        structures=structures,
        steps=steps,
        layout=layout,
        wrap=wrap,
        steps_per_row=steps_per_row,
        max_row_width=max_row_width,
        gap_scale=gap_scale,
        title=title,
        run_arrows=run_arrows,
        condition_key=cond_key,
    )


def parse_compact_file(path: str) -> SchemeDescriptor:
    """Read a file and parse it as compact syntax."""
    with open(path, 'r', encoding='utf-8') as f:
        return parse_compact(f.read())

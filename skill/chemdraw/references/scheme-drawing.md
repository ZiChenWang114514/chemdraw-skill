# ⚗️ Reaction schemes

Use a [drawing brief](#one-call-draw_figure) for a new reaction or multi-step route with known structures, conditions and yields. For an existing drawing, [inspect or clean the scheme](#a-scheme-file-that-already-exists) or [change one group](#change-one-group-in-a-scheme-that-exists). For a source image, start with [image reconstruction](image-visual-review.md).

## <a id="which-tool"></a>🧰 Which tool

| Need | Use |
| --- | --- |
| A molecule, structure grid, reaction, route, substrate-scope panel or mechanism from a request, drawn and checked in one call | `draw_figure` / `cdx.py draw` (next sections) |
| Reactants, reagents, products, conditions and yields laid out by hand-written compact text | `render_scheme` (below) |
| Exam or lecture drawing with abbreviations (C10H21), Chinese notes, boxed compound codes, hand-placed objects | [ACS 1996 drawings](acs1996-drawings.md), `cdx.py build` |
| Exact coordinates, hand-placed curved arrows, grids | [Figure manifest](publication-figures.md), `compose_chemical_figure` |
| Many compounds already in a CSV/XLSX table (scope, SAR), or an edit of such a figure | [Data-driven figures](data-driven-figures.md) |

## <a id="one-call-draw_figure"></a>▶️ One call: draw_figure

For simple reactions or multi-step schemes without writing a JSON file, pass `--reaction` directly (repeatable for multi-step linear/convergent/divergent routes):

<!-- example: commands -->
```bash
cdx.py draw --reaction "CC(=O)O.CCO>O=S(=O)(O)O>CCOC(C)=O" --below "rt, 2 h" --yield "85%" rxn.cdxml --render
cdx.py draw --compact scheme.dsl scheme.cdxml --render   # Compact Scheme DSL via render_scheme
```

New single-step reactions with a solid forward arrow use ChemDraw’s **Structure → Clean Up Reaction** on a temporary copy when the desktop application is available. This also applies to an ordinary JSON scheme brief. On macOS cleanup runs in a separate ChemDraw process. On Windows it runs in a ChemDraw process that the toolkit starts itself, also while another ChemDraw is running. If Windows provides no such process, the initial drawing is delivered and a warning names each ChemDraw that is running (process ID, start time, with or without a window) and what to do. To retain the generated layout, use `--no-cleanup` or set `"cleanup_reaction": false` in the brief. Multi-step routes, mechanisms, specialized arrows, atom-mapped reactions, house-style layouts and explicitly styled species keep their requested placement. For a paper replica with hand-positioned objects, use the figure manifest or native template workflow.

For full styling (runs, highlights, boxes, atom colours, scope panels, mechanisms), turn the request into a brief, then run `cdx.py draw brief.json out.cdxml --render` (or `draw_figure(brief=..., output_path=..., render=true)`). You decide what the user asked for; the tool grounds the structures, checks the chemistry and the geometry, and reports what it verified. It draws one reaction, a linear route, a convergent route (arms that merge into one step) or one starting material with several products. A substrate-scope panel, a mechanism, and a standalone molecule or structure grid (kind: "molecule" / "structure_panel") each have their own [brief and examples](scope-mechanism-figures.md).

<!-- example: call draw_figure arg=brief output_path=scheme.cdxml -->
```json
{
  "species": [
    {"id": "SA", "smiles": "OC(=O)c1ccccc1O", "label": "1"},
    {"id": "Ac2O", "name": "Ac2O"},
    {"id": "ASP", "smiles": "CC(=O)Oc1ccccc1C(=O)O", "label": "2"}
  ],
  "steps": [
    {"substrates": ["SA", "Ac2O"], "products": ["ASP"],
     "above": ["H2SO4 (cat.)"], "below": ["rt, 2 h"], "yield": "85%"}
  ],
  "max_width": 504
}
```

- `species` lists every structure with an `id` and either `smiles` (used as given) or `name` (curated reagent table, then PubChem unless `CHEMDRAW_OFFLINE=1`). A name that cannot be resolved stops the run and nothing is written; give a SMILES instead.
  - **Coordination/dative bonds:** write a donor bond to a metal with `->` in the SMILES, for example `c1ccccc1P(c1ccccc1)(c1ccccc1)->[Pd]`; it is saved as a native `Order="dative"` bond. An adduct of boron or another main-group acid is written with charges, `[NH3+][BH3-]` or `C1CC[O+](C1)[B-](F)(F)F`; `->` to such an atom is refused with that advice.
  - **Double bonds without E/Z:** a C=C, C=N or N=N written without `/` and `\` is drawn as a plain double bond, and `notes` names it: the side its groups lie on then means nothing. A geometry that is written is kept exactly, also when a neighbouring structure with the other geometry is aligned to it. Do not add E or Z that the source does not state. For a visible "either" sign, put a wavy bond on a neighbour with CXSMILES, `CC=CC |w:1.0|` (`w:atom.bond`, counted from 0); the same mark shows an undefined centre, `CC(O)CC |w:1.0|`.
  - **Chirality of allenes and spiro centres:** write `@` on the central atom, `CC=[C@]=CC` or `O=C1CC[C@]2(C1)CCC(=O)C2`. An allene gets its wedge or hash at one end, a spiro atom in one ring, and the saved drawing is read back and compared. The two sides of a butatriene are written with `/` and `\`. See [Axial chirality](molecules.md#axial-chirality) for names, biaryls and checks.
  - **Layout and hydrogens:** every figure kind picks the clearest of several layouts for a structure, so a cage or macrocycle looks alike in a scheme and in a molecule panel, and steroids stand with ring A at the lower left. A hydrogen written as `[H]` on a stereocentre is drawn; a stereocentre at a ring fusion gets its hydrogen, on a wedge or hash, wherever there is room. Other written hydrogens are folded into their atom, except in mechanisms. A valid structure whose stereochemistry no flat layout can show is refused with a message that asks for coordinates; one that is drawn but still crowded or distorted fails the check, so arrange it in ChemDraw. A macrocycle of equal units (cyclodextrins, cucurbiturils) keeps its rotational symmetry. A cage (C60, aconitine, ryanodine) is drawn in perspective from a 3D model, and the bond at the back of each crossing is interrupted (`CrossingBonds`).
  - **Metal complexes:** a phosphine or pyridine typed with a plain bond to the metal (`[Pd]P(...)`) is read as a donor bond. When PPh3, PCy3 or P(t-Bu)3 groups would be drawn across the rest of the complex they are written as labels, and `lint.relayout` says so; `"abbreviate": []` keeps them drawn out. CF3 groups whose labels still collide in the drawn structure are written as `CF3` in the same way. E/Z and R/S marks are kept. `M=C=O` is read as `M<-[C-]#[O+]`, and a bound carbon monoxide is written CO. Metal bonds, and the bonds from a chelate's donors to their other groups, are drawn longer where that keeps the drawing clear.
  - **Sandwich complexes:** one or two cyclopentadienyl rings beside a transition-metal ion (`[Fe+2].c1cc[cH-]c1.c1cc[cH-]c1`, `[Co+3]`, `[Ti+4]` with two `[Cl-]`), an arene beside a metal that reaches 16 or 18 electrons with it, or a name such as `Pd(dppf)Cl2` are drawn with the ring centres bonded to the metal. Halides, hydrides, alkyls and CO in the same SMILES are bonded too when charge and electron count allow; the rest stay counter-ions. Eta-2 and eta-3 ligands have no such drawing in `draw_figure`.
  - **Known catalysts:** names such as `Pd(PPh3)4`, `PdCl2(PPh3)2`, `NiCl2(dppp)`, `PEPPSI-IPr`, `Hoveyda-Grubbs II`, `Ir(ppy)3`, `Ru(bpy)3Cl2` and `cisplatin` are drawn with their metal-ligand bonds.
  - **Loose complexes:** a metal, or its halide, beside ligands it is not bonded to gives a `Metal complex:` warning and `checks_passed: false`. Write the donor bonds in the SMILES.
  - **Isomers (`geometry`):** give a species with one four- or six-coordinate metal `"geometry"`, one or more of these separated by spaces: `cis`, `trans`, `fac`, `mer`; `trans-N,N` or `cis-C,C` for the donors of two elements; `delta` or `lambda` (also Δ, Λ) for the hand of the chelate rings; `rac` when the drawing stands for both hands. Examples: `"delta"` for [Ru(bpy)3]2+, `"fac lambda"` for Ir(ppy)3, `"trans-N,N delta"` for [Ir(ppy)2(bpy)]+. With three pairs of donors, `cis` and `trans` mean the one pair that no chelate holds; beside a tetradentate ligand (salen, cyclam, trien) they mean the other two donors. For a tridentate ligand `fac` and `mer` say how it lies on the metal. A name that starts with an isomer (`fac-Ir(ppy)3`, `Δ-[Ru(bpy)3]Cl2`) states it too.
  - **Stereo tags:** `@OH1` to `@OH30`, `@SP1` to `@SP3` and `@TB1` to `@TB20` on a metal in the SMILES are drawn too, so an isomer without a name can be stated. Use a tag or `geometry`; the two together must agree.
  - **How it looks:** an octahedron has two bonds in the plane, two wedged and two hashed; a ligand that reaches across the metal (terpyridine, salen, a macrocycle) lies in the plane, with one wedged and one hashed bond beside it. ChemDraw ignores the wedge of a donor arrow, so at an octahedral or trigonal bipyramidal centre donor bonds are plain, wedged or hashed bonds; they still read back as donor bonds.
  - **Check:** the isomer is read again from the places and wedges of the saved drawing, and any other isomer than the one asked for fails. An isomer left open is named in a warning with the `geometry` that states it. With ligands of three or more donors the hand is that of most pairs of chelate rings that share no donor ([Co(edta)]-). Rings that cannot all lie side by side (edta, tren) cross each other in the drawing. A large axial ligand inside a macrocycle (porphyrin) crosses the ring and fails the layout check.
  - **R groups:** `*` is drawn R, and `[1*]` or `[*:1]` is drawn R¹. A step with R groups has no balance verdict.
  - **Radicals:** every unpaired electron written in the SMILES (`[CH2]c1ccccc1`, `[O]C(C)(C)C`, `[Br]`) is drawn as a native electron dot beside its atom, and a radical carbon gets its letter. A two-coordinate carbon or silicon (`Cl[C]Cl`) is a singlet carbene or silylene and gets a lone pair. The d electrons of a metal are not drawn. The state is stored as `Radical` on the CDXML `<n>` node, and the layout check fails on a radical without a dot (`radical_not_shown`). Pair radicals with 1-electron fishhook arrows (`electrons: 1`).
- `steps` take `substrates`, `products`, `above` / `below` (text lines), `yield` and `arrow` (`solid`, `dashed`, `failed`, `reversible` for an equilibrium, `resonance` for a double-headed arrow, `retrosynthetic` for the open arrow from a target to its precursors). A product of one step may be the substrate of the next; list the steps in any order and the tool works out the route:
  - **Convergent routes:** arms that meet in one step are drawn as rows, one per arm, and the last row repeats the intermediates that are joined. There is no merging arrow; draw one with a [figure manifest](publication-figures.md).
  - **Divergent routes:** one substrate with several products is drawn once on the left, each product on its own row with a horizontal arrow, the arrows joined by a vertical line so every product reads as made from that substrate. The other substrates of a branch are drawn over its arrow. When the row is too wide, the vertical line hangs below the substrate instead.
  - **Branched routes:** a route may fork at any step, a branch may be carried on or fork again, and arms may meet before or after a fork. Each intermediate is drawn once with its branches below or beside it, folded to fit `max_width`; only the substrates of a step in which made arms meet are drawn again, on the row of that step. An intermediate that several steps make (two ways to one compound) keeps one id: the route goes on from the last of these steps, and the others end with a copy under the same number. Give the shared compound one id in every step that uses it: steps that share no species are drawn as separate routes, and `notes` says so.
  - **Branching retrosynthesis:** steps with `"arrow": "retrosynthetic"`, the target or precursor in `substrates` and all its precursors in `products`, are drawn as a tree with the target once and an open arrow at each precursor that is cut further. The precursors stand side by side below the target, or in a column to its right when that is lower.
  - **Catalytic cycles (`layout: "catalytic-cycle"`):** when `"layout": "catalytic-cycle"` is set (or when the steps form a closed catalytic loop), intermediates are arranged around a circle whose radius grows with the number of steps until the structures no longer overlap (there is no radius option), each step is an arc of that circle, and its `above` / `below` text stands beside the arc. The other substrates and products of a step are drawn outside the circle and join its arc on a small curve: a substrate comes in on a plain line, a product leaves on an arrow.
    - The last step gives back the species the first one starts from, under the same id. Steps that do not close are refused, and the message names the step where the ring breaks. The steps may be listed in any order.
    - A proton, water, halide or ligand may enter or leave in any number of steps under one id; it is drawn at each arc. If two sets of species could stand on the circle, those that take part in the fewest steps do, then those listed first in `substrates` and `products`.
    - A step beside the cycle (precatalyst activation, a resting state, deactivation) starts from or ends at exactly one species on the circle. It is drawn as a straight arrow outside the circle, in its own `arrow` style (`reversible` for an equilibrium). A chain of several steps outside the circle, a second cycle that shares a step, or a step between two species of the circle is refused: draw it as a separate figure.
    - A cycle has no rows, so `max_width` does not reshape it. When it is too wide, abbreviate ligands, write entering and leaving species as text, or raise `max_width`.
  - The layout follows from the steps. `layout` may name `linear`, `sequential`, `convergent`, `divergent`, `branched` or `catalytic-cycle`; a name the steps do not fit is reported in `notes`. The same reagent, by-product or starting material may appear in several steps and is drawn in each.
  - A by-product may be listed anywhere in `products`. The arrow of the next step starts at the product that step uses, and that product takes the yield.
  - **A reagent drawn at the arrow:** `{"structure": "bz"}` in `above` or `below` draws species `bz` there with its number. A plain `"bz"` does the same when that species is used nowhere else in the steps; otherwise it is printed as text and `notes` says so. SMILES written as condition text are printed as they are and fail `checks_passed`; write a name or formula.
  - Put in `above` / `below` only what the user gave: a step without conditions is drawn without them and the report says so.
- `max_width` is the row budget in points (default 504). A longer route wraps onto more rows; long condition lines are broken when a step does not fit, and where it still does not, the arrows of the route point down.
- `wrap` says how a wrapped linear route continues. `serpentine` (the default) turns down with a vertical arrow and runs the next row the other way, so every intermediate is drawn once. `repeat` starts each new row, and each branch of a route that forks, by drawing its substrate again, and `none` keeps one row. `steps_per_row` fixes the number of steps on a row instead of fitting them to `max_width`.
- In a route, list each intermediate once in `species` and refer to it by id: as the product of one step and a substrate of the next. A species drawn more often than the steps use it is reported in `warnings` and fails `checks_passed`. A by-product made in two steps keeps one id.

A three-step route, one id per compound:

<!-- example: call draw_figure arg=brief output_path=route3.cdxml -->
```json
{
  "species": [
    {"id": "acid", "smiles": "O=C(O)c1ccc([N+](=O)[O-])cc1", "label": "1"},
    {"id": "ester", "smiles": "COC(=O)c1ccc([N+](=O)[O-])cc1", "label": "2"},
    {"id": "amine", "smiles": "COC(=O)c1ccc(N)cc1", "label": "3"},
    {"id": "amide", "smiles": "COC(=O)c1ccc(NC(C)=O)cc1", "label": "4"}
  ],
  "steps": [
    {"substrates": ["acid"], "products": ["ester"], "above": ["SOCl2"], "below": ["MeOH, reflux"]},
    {"substrates": ["ester"], "products": ["amine"], "above": ["H2 (1 atm), Pd/C"], "below": ["MeOH"]},
    {"substrates": ["amine"], "products": ["amide"], "above": ["Ac2O, pyridine"], "below": ["DCM"]}
  ]
}
```
- Keys outside the [accepted ones](#accepted-keys) stop the run, and the error lists what is accepted.
- `style` names a style preset (default `acs1996`) or a house style, and a species can carry its own colour, abbreviations, orientation, caption and box: see [figure styles](figure-styles.md).


Read the report before you answer:

| Field | Meaning |
| --- | --- |
| `species[].source` | `user` for a SMILES you were given, otherwise the table that resolved the name; `resolution.stereo_check` says whether its stereochemistry was confirmed (see [molecules](molecules.md)) |
| `steps[].balanced`, `missing` | atom and charge balance of each step; a missing by-product (for example acetic acid) is named, not drawn |
| `balanced` | `true` when every step balances, `false` when one does not, `null` when one could not be checked |
| `layout` | `linear`, `sequential`, `convergent`, `divergent`, `branched` or `catalytic-cycle`: how the steps were arranged |
| `lint` | overlaps between objects, parts of one structure drawn across each other or atoms on one spot (`bond_overlap`), a skeleton with collapsed or stretched bonds, flattened rings or atoms lying on other bonds (`distorted_skeleton`), text under 6 pt, a frame border through another object (`frame_crossing`), drawing wider than `max_width`; `lint.relayout` appears when a failed check triggered the one automatic re-layout, with what changed and the original problems |
| `readback` | the saved file's structures compared with the brief (`matched` or `mismatch`); `redrawn` lists species drawn more than once, `extra_copies` those drawn more often than the steps use them, `labels_missing` those without their number directly below |
| `readback.scheme.steps` | Brief step number, supplied conditions and yield, and the text actually linked above/below its saved arrow. Matches use the chemical identities on both sides. For a single step, a unique yield directly below its product can be associated by position. The report identifies the evidence used. An ambiguous association stays `unverified`. `saved_step` is `missing` when no saved arrow joins the substrates and products of that step; this fails `checks_passed`. |
| `readback.scheme.geometry` | Eight numeric document settings are compared with the requested preset and measured house-style overrides. The report also gives the median bond length measured from saved coordinates. Journal compliance, final publication scaling and transcription of source images require separate review. |
| `reaction_cleanup` | `applied` means the native menu command ran and its saved result passed the checks. A skipped, unavailable, failed or rejected cleanup retains the initial drawing and records the reason. Literal captions such as EtOH stay plain text when the saved drawing is reopened. Rendering has its own status. |
| `native` | `rendered` with `png_path`, or `not_run` with the reason; `not_run` means unrendered draft |
| `notes`, `warnings` | steps without conditions, unused species, balance and layout problems that remain |

`ok` means a file was written; `checks_passed` means the layout and readback checks both passed, so it is about the drawing. `balanced` is about the chemistry and does not change `checks_passed`: a cross-coupling or condensation drawn without its by-product is a correct drawing with `balanced: false`. One note lists the by-products that are not drawn (`BBrH2O2`, `H2O`); that is normal. One warning lists atoms the products gain although no drawn reactant supplies them: check that a reagent written as text accounts for them. In the finished PNG, check that each condition is on the intended side of the arrow and each yield sits with its intended product. Compare those values and stereocenters with the experimental source or handwritten original when one exists. The saved-file checks use the supplied brief as their reference. The output is never written over an existing file: without an output path a fresh name is made in the temp folder.

### <a id="accepted-keys"></a>Accepted keys

| Kind | Top level | Species | Step |
| --- | --- | --- | --- |
| `scheme` | `cleanup_reaction`, `kind`, `layout`, `max_width`, `panel_label`, `species`, `steps`, `steps_per_row`, `style`, `title`, `wrap` | `abbreviate`, `atom_colors`, `atom_halos`, `bond_colors`, `box`, `caption`, `color`, `geometry`, `id`, `label`, `name`, `orientation`, `repeat_unit`, `ring_fills`, `smiles`, `template`, `ts_bracket` | `above`, `arrow`, `below`, `products`, `substrates`, `ts_bracket`, `yield` |
| `scope` | `conditions`, `fields`, `footnotes`, `height_mm`, `kind`, `reaction`, `species`, `style`, `title`, `width_mm` | `abbreviate`, `atom_colors`, `bond_colors`, `color`, `geometry`, `group`, `id`, `label`, `name`, `smiles`, `values` | in `reaction`, as in a scheme |
| `mechanism` | `kind`, `max_width`, `show_atom_numbers`, `species`, `steps`, `style`, `title` | `id`, `label`, `name`, `smiles` | `above`, `arrow`, `below`, `moves`, `products`, `substrates`, `yield` |
| `molecule` | `columns`, `kind`, `max_width`, `numbering`, `panel_label`, `properties`, `species`, `style`, `title` | `abbreviate`, `atom_colors`, `atom_halos`, `bond_colors`, `box`, `caption`, `color`, `geometry`, `id`, `label`, `name`, `orientation`, `repeat_unit`, `ring_fills`, `smiles`, `ts_bracket` | none |

`structures` and `structure_panel` take the keys of `molecule`. In a brief, structures can be decorated with `ring_fills` (`ring_index` or `atoms`, `color`, `style`, `inset`), `atom_halos` (`atoms`, `color`, `radius`) and `ts_bracket`; a ring, atom or species that does not exist is refused. Orbitals, interactions, multi-centre attachments and conformer templates need `build_acs_figure` or `cdx.py build`.

### Other kinds of figure

`"kind": "scope"` (substrate-scope panel), `"kind": "mechanism"` (curved arrows for the electron moves you list) and `"kind": "molecule"` (one structure or a grid, no arrows) take the same call: see [scope panels, mechanisms and structure grids](scope-mechanism-figures.md).

## <a id="render_scheme"></a>🧰 render_scheme

Pass exactly one of `compact_text`, `yaml_text` or `json_path` (a `parse_reaction` result). Ground every structure first: give a SMILES from the user, a resolver or a parser. A structure given only as `name "..."` is looked up in the curated reagent table (common reagents, solvents and abbreviations); there is no PubChem or IUPAC lookup on this path, and an unknown name stops with an error asking for a SMILES.

Compact text, one scheme in a few lines:

<!-- example: call render_scheme arg=compact_text output_path=compact.cdxml -->
```text
"1"{OC(=O)c1ccccc1O} + Ac2O{CC(=O)OC(C)=O} --> "2"{CC(=O)Oc1ccccc1C(=O)O} (85%)
  above: "H2SO4 (cat.)"
  below: "rt, 2 h"
```

- `ID{SMILES}` defines a structure inline; a quoted ID such as `"1"` also becomes its compound label below the structure.
- `-->` is a solid arrow, `..>` a dashed one, `<=>` an equilibrium arrow, `<->` a resonance arrow, `X>` a failed one, `=>` the open retrosynthetic arrow (`T => A + B`). `A --> B --> C` makes two steps and draws the shared intermediate once.
- `(85%)` after the last product is the yield, printed under the arrow.
- `above:` and `below:` take quoted text lines or bare structure IDs (drawn as structures). For several steps use `step 1:`, `step 2:` blocks, write each step on its own line with its conditions under it, or `-->|a|` with an `@conditions` block of lettered conditions: the letter stands on the arrow, its text in the key below, and a letter without an entry is an error.
- `run: "2.15 g" -> "1.60 g, 72% yield"` (or `run[1]: ...` for step 1) adds per-run scale and yield annotations; each run line needs exactly one `->`.
- Directives start with `@`: `@layout linear|sequential|catalytic-cycle`, `@wrap repeat|serpentine|none`, `@steps_per_row N`, `@max_row_width PT`, `@gap_scale N`, `@title "..."` and `@conditions`; any other is an error. For a route that forks or merges, write one line per step and use one id for the shared compound; the layout follows from the steps, as in `draw_figure`.

### Compact Scheme DSL (`compact_text` — "Mermaid for reaction schemes")

`compact_text` lets you write complete multi-step schemes and divergent routes in a concise declarative syntax. A label is written `label "..."` after the SMILES. Write the reactions as one chain (`A --> B --> C`) or as one line per step, in any order; the shape of the route is then read from the steps. Steps are numbered through the lines from the top. One id is one structure: a second, different SMILES for the same id is an error.

Catalytic cycles use `@layout catalytic-cycle`, drawn as described above for `draw_figure`. Write one line per step, so that each entering and leaving species belongs to one arrow. A chain such as `A + X --> B + Y --> C` is refused in a cycle because it does not say which arrow `Y` belongs to. A structure given in `above:` enters at that arc, one in `below:` leaves.

<!-- example: call render_scheme arg=compact_text output_path=cycle.cdxml -->
```text
@layout catalytic-cycle
Pd: {[Pd]}
OA: {Br[Pd]c1ccccc1}
TM: {COc1ccc([Pd]c2ccccc2)cc1}
ArBr: {Brc1ccccc1} label "1"
ArB: {COc1ccc(B(O)O)cc1} label "2"
P: {COc1ccc(-c2ccccc2)cc1} label "3"

Pd + ArBr --> OA
OA + ArB --> TM
  below: "K2CO3"
TM --> Pd + P
```

<!-- example: call render_scheme arg=compact_text output_path=route.cdxml -->
```text
@layout sequential
SA: {OC(=O)c1ccccc1O} label "1"
ASP: {CC(=O)Oc1ccccc1C(=O)O} label "2"
AMD: {CC(=O)Oc1ccccc1C(=O)N} label "3"
SA -->|a| ASP -->|b| AMD
  run[1]: "2.15 g" -> "1.60 g, 85%"
@conditions
(a) "Ac2O, H2SO4 (cat.), rt, 2 h"
(b) "SOCl2, then NH3"
```

### JACS / Angew publication styling & 3D conformers

When a figure needs highlights, transition states, organometallic hapticity, orbitals or 3D conformer projections, the tools named below draw them. A `draw_figure` brief takes only its [accepted keys](#accepted-keys):

- **`ring_fills` & `atom_halos`:** pastel JACS/Angew ring-interior polygon shading (`ring_fills`) and circular pharmacophore atom highlights (`atom_halos`) placed on a background layer behind bonds and labels.
- **`multi_attachments` ($\eta^5$-Cp ferrocene & organometallics):** for `build_acs_figure`, `compose_chemical_figure` and `acs_builder.py`; `draw_figure` finds its rings itself. Each entry is `{"metal_atom": 0, "ligand_atoms": [1, 2, 3, 4, 5]}` and gives a plain line from the centre of the ligand atoms to the metal; `bond_display: "Dash"` gives a dashed line and `bond_order: "dative"` an arrow from the ligand to the metal.
- **`ts_bracket` (`[...]‡`):** upright square transition-state brackets with a superscript double-dagger `‡` (`\u2021`) annotation. In a `draw_figure` brief, set `ts_bracket: true` (or `{superscript, charge, label, bracket_type, lip_size, color}`) on the species, or `ts_bracket: "<species id>"` on a step; a step's `ts_bracket: true` is refused because it does not say which species is the transition state.
- **`repeat_unit` (polymers):** in a `draw_figure` brief of kind reaction or molecule, `repeat_unit: true` (or `{atoms, label}`) on a species written with `*` chain ends draws brackets across the two chain bonds with a subscript-position `n`; an `Sg:n` group in a CXSMILES does the same. Scope tables, mechanisms, `draw_molecule` and the figure manifest do not draw it and say so in `warnings`.
- **`orbital` & `interaction`:** native orbitals (`s`, `p`, `sp3`, `dz2`, `dxy`, `lobe`, shaded/filled/unfilled) and non-covalent H-bond / $\pi$-stacking dashed interaction lines with distance labels (`"2.8 Å"`).
- **Conformer templates (`chair`, `newman`, `haworth`, `fischer`, `norbornane`):** deterministic 2D coordinate generators for cyclohexane chairs (`substituents` keyed by ring position 1-6, each `{"ax": label, "eq": label}`, for example `{"1": {"eq": "OH"}, "4": {"ax": "Me"}}`; optional `flip`), Newman projections (`front`, `back`, `dihedral_deg`), Haworth pyranose rings, Fischer projections, and bridged bicyclic `[2.2.1]` norbornane skeletons.

A route stays on one row unless told otherwise. Set `@max_row_width 504` (points, the width of a two-column journal page) and the renderer picks the largest number of steps per row that fits; an explicit `@steps_per_row` always wins. In YAML the keys are `max_row_width` and `steps_per_row`. A wrapped route is `@wrap serpentine` unless you say otherwise, as in `draw_figure`.

Condition lines are tidied on every path: `80 C` becomes `80 °C`, `RT` and `room temperature` become `rt`, `12 hrs` becomes `12 h`, formula digits become subscripts, charges (`Fe3+`, `SO42-`, `OH-`), isotope numbers (`13C NMR`, `[18F]KF`), R-group numbers (`R1`), `sp3`, unit exponents (`mA/cm2`, `h-1`) and powers of ten become superscripts, and prefixes such as `n-` and `tert-` and the descriptors in `E/Z` and `(2R,3S)` are italic. Names with digits (`B3LYP`, `P450`, `C18`) and text that is already correct are left alone. The same rules format titles, captions, footnotes and the values of scope panels.

To decide the format yourself, write `^{...}` for superscript, `_{...}` for subscript and `!{...}` for text exactly as typed (`!{K2CO3}`); the short forms `SO4^2-`, `cm^2` and `88%^a` also work. The marks are not drawn. A charge that can be read two ways (`B12H122-`) is named in the report's warnings; write it with a caret. Chinese or Japanese text may follow a formula directly (`Fe3+`, `SO42-`, `NH4+`, `[Cu(NH3)4]2+`); there any other sign (`MeO-`, `Na+`) is a charge only before the word for ion or attack or in a list of ions, and a bare `80 C` stays as typed. Write such a charge with a caret and the temperature with `°C`.

## <a id="a-scheme-file-that-already-exists"></a>🖼️ A scheme file that already exists

Read it with `parse_scheme` (ordered steps) or `parse_reaction` (species, roles and SMILES of one reaction, also from ELN files; a scheme of several steps is refused and belongs to `parse_scheme`); `route_summary` gives overall yield and PMI. In `parse_reaction`, `position` says where a species is drawn (`reactant`, `above_arrow`, `below_arrow`) and `role` whether its atoms reach the product. Both write donor bonds as `->`, and give a sandwich complex as separate components with a warning, since SMILES has no eta bond. Tidy it with `clean_scheme_layout`, combine files with `merge_reaction_schemes` (modes auto, parallel, sequential, adjacent; `force_sequential=true` needs a manual review), or normalize everything with `polish_reaction_scheme`. These keep the molecules but still need a look at the render. Convert binary CDX with `convert_cdx_cdxml` and edit the CDXML. Render with `cdx.py render A.cdxml [B.cdxml ...]` (`--help` for `--out-dir` and `--replace`), or `render_cdxml_files` for SVG.

Both readers follow the arrow from tail to head, whatever its direction on the page. `arrow_style` is `solid`, `dashed`, `failed`, `reversible`, `resonance` or `retrosynthetic`, with a warning for each arrow that is not a plain forward reaction: after a retrosynthetic arrow `parse_scheme` gives the target in `reactant_ids`, and `parse_reaction` writes the precursors as reactants. Text at the arrow that no local source resolves stays without a structure and is listed in `unresolved_labels`. With `confirm_pubchem=true` such labels are sent to PubChem; `pubchem_lookups` lists every string sent. Labels can hold project names, so ask first.

## <a id="change-one-group-in-a-scheme-that-exists"></a>🧭 Change one group in a scheme that exists

Redraw from the brief; do not edit atoms in the file. Three calls:

<!-- example: commands -->
```text
cdx.py inspect old.cdxml                       # each structure's SMILES and compound number
cdx.py call modify_molecule -a 'mol_json={"smiles":"COc1ccc(-c2ccccc2)cc1"}' -a operation=smarts -a 'smarts=[c:1]O[CH3]>>[c:1][OH]'
cdx.py draw brief.json new.cdxml --render      # the old brief with that species' smiles replaced by output_smiles
```

`modify_molecule` returns `output_smiles` and a diff (`delta_formula: -CH2`); check the diff says what you meant. A value of `-a` that starts with `{` or `[` is read as JSON. Without the old brief, write one from what `inspect` printed: the structures with their labels, and the conditions in `scheme.steps`. The compound number and the yield belong to the old compound; ask whether they still hold. `chemdraw_object` edits single atoms and bonds in place, but it takes one new file per operation and you look up the ids yourself, so use it for objects (arrows, text, colours), not for chemistry.

## <a id="checks"></a>✅ Checks

1. Confirm each fragment's `chemistry_validation` is `preserved`.
2. For a balanced-reaction check run `check_reaction_balance` on the same species; it names a missing by-product but never draws one.
3. Render with `cdx.py render FILE.cdxml` and look at the PNG for clipped labels, arrows running into structures and plus signs touching atoms.

Not available in `render_scheme`: curved arrows (use `draw_figure` with `kind: mechanism`). Neither tool chooses conditions for you. State only the conditions the user gave; a missing one stays missing.

# 🧩 Patent Markush structures

Use a [Markush specification](#spec-format) to preserve variable labels (R^1, X, L^2), attachment points (including `(R^B)_q` drawn into a ring), variable rings (a circle labelled “A”) and repeat counts. For a patent figure with accompanying text, start with the [image and claims workflow](#image--claims-workflow-built-for-small-models). The `markush.json` spec carries information a plain SMILES cannot encode and compiles to the following files.

- `markush.cxsmiles`: CXSMILES with `$...$` atom labels, `m:` variable attachment and `LN:` repeat counts. Code writes this text itself, because RDKit drops `m:` when it writes CXSMILES.
- `markush.mol`: a V3000 molfile with `ENDPTS` bonds.
- `markush.cdxml`: an editable ChemDraw drawing with GenericNickname labels, `MultiAttachment` bonds and ring circles. It is for display only.
- `markush.png` contains the native render when ChemDraw is available. Check `native_render` before sharing the drawing. A failed or disabled render leaves an unrendered draft.

Take the chemistry from the spec or the CXSMILES, never from reading the CDXML back. Readers turn generic labels into carbon and ignore `MultiAttachment`.

## <a id="tools"></a>🧰 Tools

| Tool | Use |
| --- | --- |
| `markush_validate(spec_path)` | Every error names the fix, for example `unknown atom 'ind:C9'; indole has N1, C2, C3, C3a, ...`. `warnings` names any atom with fewer open positions than the groups required on it. |
| `markush_compile(spec_path, output_dir, layout_path=None, render=True)` | Writes the drawing and chemical files into a new folder. Set `render=False` to skip the PNG. `layout_path` makes the drawing follow the source figure. |
| `markush_enumerate(spec_path, count=5, seed=0)` | Samples concrete members from the definition values, as a sanity check. `ok` is false when no member could be built; `failures` names the spec atom and `failed_groups` the groups placed on it. |
| `markush_detect(image_path, output_dir)` | Writes the image geometry (`graph.json`), the numbered marks (`marks.png`) and one row per text box (`labels.png`). |

## <a id="spec-format"></a>🗂️ Spec format

The worked example ships with the Skill: `<skill>/assets/markush/indole-macrocycle.json` and its source layout `indole-macrocycle.layout.json`. Try it with `markush_compile(spec_path="<skill>/assets/markush/indole-macrocycle.json", output_dir="NEW_DIR", layout_path="<skill>/assets/markush/indole-macrocycle.layout.json")`.

<!-- example: fragment -->
```json
{"version": 1,
 "fragments": [{"id": "ind", "template": "indole", "double": [["C2","C3"], ["C3a","C7a"], ["C4","C5"], ["C6","C7"]]}],
 "atoms": [{"id": "Z", "label": "Z"}, {"id": "nh", "element": "N", "h": 1}, {"id": "ca", "element": "C"},
           {"id": "ringA", "label": "A", "kind": "variable_ring"}],
 "bonds": [["ind:N1", "Z"], ["ind:C3", "nh"], {"a": "ca", "b": "nh", "display": "arc"}],
 "variable_position": [{"group": "RB", "label": "(R^{B})_{q}", "count": "q", "on": ["ind:C4", "ind:C6", "ind:C7"]}],
 "definitions": {"Z": {"text": "C1-3 alkyl", "values": ["[*:1]C", "[*:1]CC"]}}}
```

- Fragment atoms are addressed by locant (`ind:C3`), never by index. Give an atom exactly one of `element` and `label`. An element can have an explicit hydrogen count `h` and integer formal `charge`. For example, a nitrogen with one single bond and three hydrogens has `"element": "N", "h": 3, "charge": 1`.
- Labels use `^{...}` for superscripts and `_{...}` for subscripts.
- Give a variable ring a `label` and `"kind": "variable_ring"`. For a fused ring, list the shared atoms in order in `members`. The compiler adds the closure through the variable part. Leave those two closure bonds out of `bonds`.
- A concrete definition value is one connected SMILES fragment. It has one terminal `[*:n]` for each bond of its label. A variable atom within a ring can also use element symbols such as `["C", "N"]`. The `[*:1]`, `[*:2]` order follows the order of that label's bonds in `bonds`. Check the order for linkers such as L^1 and L^2, because a drafted spec cannot know which end the claim means.
- In `variable_position`, list distinct candidate atom ids in `on`. The group's definition can set `"count_range": [0, 2]`. Each occurrence uses a different site and replaces a hydrogen. A group on a variable circle has no specified sites. Enumeration lists it in `not_enumerated` and cannot build a member if that group is mandatory.
- Use `"link_nodes": [{"atom": "ch", "min": 2, "max": 4}]` for a repeated chain atom with two single bonds. Each entry describes a separate atom. Expand nested repeats explicitly before export. Enumeration limits expanded chains to 10,000 atoms per molecule.

## <a id="image--claims-workflow-built-for-small-models"></a>🧭 Image + claims workflow (built for small models)

A small, low-cost model can run the whole workflow, because code does everything that has to be exact: geometry, ids, the CXSMILES, the XML and validation. The model only reads text and answers small checklists. Each answer is JSON on a fixed schema, and code validates it.

<!-- example: commands -->
```bash
cdx.py markush init WORK --image figure.png --text claims.pdf   # --crop X0 Y0 X1 Y1 for a full page
cdx.py markush next WORK                                        # prints one task
cdx.py markush submit WORK TASK answer.json                     # validates, then advances
cdx.py markush status WORK
```

Run `next`, answer, `submit` in a loop until `next` reports `done`. Each task prints `look_at` (images to open), `question`, `answer_shape` and an `example`. Answer with exactly that shape; a fenced JSON block is accepted.

| Task | What the model does |
| --- | --- |
| `labels` | Types the text of each numbered box in `labels.png`, for example `(R^{A})_{n}` or `NH`. |
| `labels_check` | Looks at the readback image and lists wrong or unboxed text. |
| `review:N` | Compares the source with marks against the native redraw (and `diff.png`), and reports `missing_bonds`, `extra_bonds`, `bond_orders` and `text` by mark id. Empty lists accept. At most 3 rounds. |
| `definitions:NAME` | Turns one claim clause (already cut out by code) into `values` and `count_range`. |

Between tasks the tool drafts the spec from the image graph and the typed labels. With ChemDraw available it renders the compiled spec in the source layout. The `fidelity.match` score measures the fraction of ink pixels in both images that have ink nearby in the other image after alignment. Check the overlay for local errors even when the score is high. A rejected answer comes back with `fix_these`. After 3 failed attempts the task becomes `needs_review` and the run continues. Never switch to a larger model automatically. Rerun with `init NEW --reuse OLD` to keep the answers whose input has not changed.

`WORK/final/` holds `markush.json`, `layout.json`, the CXSMILES, the molfile, the CDXML, the PNG and `report.json`. If native rendering fails, review and the PNG are unavailable. Check the report for draft notes or compilation errors. Report `needs_review`, `undefined` and the fidelity score when available.

### Rules for the answering model

- Type labels exactly. Do not expand abbreviations or guess hidden text.
- Cite only mark ids that appear in the image (`T#`, `v#`). Never give coordinates or atom indices.
- In review, a bond drawn as a curve along a ring circle is still a bond. Check short dashes between labels.
- Leave `values` empty when the claim only names a class (for example "C1-6 alkyl"), and keep the wording in `text`.

## <a id="layout-fidelity"></a>🎯 Layout fidelity

The drawing follows the source: bond length, font size and line width come from the image, ring circles keep their centre and radius, and labels keep their side. ChemDraw places a one-bond label by its bond angle:

- Left display, bond within about 45 degrees of horizontal: ChemDraw centres the first character on the node. For `(R^C)_p` that character is the parenthesis.
- Right display, bond under about 25 degrees: ChemDraw centres the last character on the node.
- Steeper bonds, and labels with several bonds: ChemDraw keeps the stored text position.

The writer corrects for these rules. Without a layout the tool uses RDKit coordinates, which give a correct structure but look nothing like the source.

Common failures are in [lessons](lessons.md#markush).

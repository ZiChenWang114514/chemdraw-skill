# 📄 Editable publication figures and reference replication

Use the [figure manifest](#manifest-v1) when a figure needs exact coordinates, drawing objects or a preserved native template. For a paper screenshot, start with [image reconstruction](image-visual-review.md) and complete segmentation and recognition before looking up placement fields here. For lecture or exam material, see [ACS 1996 drawings](acs1996-drawings.md).

Use `compose_chemical_figure(manifest_path, output_path)` for exact placement, mechanism graphics, compound grids, and preservation of a native template. Use `draw_figure` for automatic reaction layout and `render_scheme` for compact text (routing table: [scheme drawing](scheme-drawing.md#which-tool)). Use `compare_figure_images` after native rendering to quantify reference differences.

## <a id="reference-first-workflow"></a>🧭 Reference-first workflow

1. Inspect the reference and identify the required chemical content, font, bond length, line width, wedge style, labels and arrow types. Prefer original CDX/CDXML/Office OLE over raster reconstruction. PDF/SVG line art can guide geometry, but is not automatically an editable chemical graph.
2. Use supplied structures, resolved names or a checked transcription of the source image. Follow the [recognition route](image-visual-review.md) before using OCSR. Verify the attachment atoms and stereochemistry separately from the layout. Record any detail the source cannot resolve.
3. Choose native-template mode when the source CDXML exists. It preserves objects, including uncommon native symbols. Choose fixed-coordinate mode when reconstructing from a figure, with one coordinate per source atom. Use MCS/template alignment for related compounds, not when it would overwrite the reference conformation.
4. Native-render the result, inspect every panel and compare at the same canvas, scale, DPI and font environment. Fix substantive differences and repeat. Do not stretch or warp an image to disguise errors.
5. Deliver editable CDXML, native PNG/SVG, source/roundtrip chemistry evidence and reference-comparison JSON. A byte-identical native-template copy can preserve all source objects; arbitrary journal screenshots have no universal automatic 1:1 guarantee.

## <a id="manifest-v1"></a>🗂️ Manifest v1

Top-level keys: `version: 1`, `objects`, optional `steps`, `style`, `grid`, `template_path`, `edits`, `crossings`. File paths are relative to the manifest unless absolute. All positions are **points, x right, y down**. Output path is a separate tool argument. Existing output files are rejected.

`style` accepts `font`, `font_size`, `bond_length`, `line_width`, `bold_width`, `hash_spacing`, `margin_width`, and an optional `preset`; `style` may also be just a preset name such as `"nature"`. The base is Arial 10 pt, 14.4 pt bonds. A preset is one of ChemDraw's own stock style sheets (ACS Document 1996, Wiley, RSC, Nature Research, Thieme, and others; `cdx.py styles` lists them with their bond lengths and fonts, and `chemdraw://style-guide/{preset}` returns one as JSON); fields given next to `preset` override it. Use a preset for a new figure in a journal's style. When reconstructing an existing figure, set the measurements from the target figure instead: a published figure often departs from the stock sheet. Template style overrides affect document defaults and newly added objects; existing explicit text/bond styles remain intact.

House styles (a journal's or research group's drawing conventions, such as bold compound numbers, yield placement, stacked substrates, abbreviated groups and colour-coded new bonds) apply to reaction schemes drawn from a brief (`cdx.py draw`, see [Scheme drawing](scheme-drawing.md)). A manifest takes only measurement presets; to match a house style here, use its base preset (`cdx.py styles NAME`) and set the conventions by hand.

Every object may have a unique string `id`, which `steps` can reference.

### Molecule

<!-- example: fragment -->
```json
{
  "type": "molecule", "id": "A",
  "file": "verified_structure.mol",
  "position": [110, 100], "rotation": 0,
  "label": "1", "cip_labels": true
}
```

Sources: tool-produced `smiles`/CXSMILES, `molblock`, or `file` ending CDXML/MOL/SDF. `fragment_index` is zero-based for multi-structure files. Additional controls:

- `coordinates`: exactly one `[x,y]` per input atom, in final CDXML points. This overrides automatic position/rotation; final-coordinate wedging preserves specified configuration. Use `rdkit_workbench inspect` to obtain input indices.
- `preserve_coordinates: true`: use source MOL/CDXML coordinates, normalized to the requested bond length and position. For exact preservation of all native objects/styles, use `template_path` instead.
- `align_to`: a source record for a reference molecule; `alignment_mode: substructure` (default) or `mcs`. Failures do not silently fall back to an unrelated orientation.
- `bond_length`: per-molecule point override; `rotation`: degrees in the mathematical y-up frame before conversion to CDXML.
- `atom_numbers: true`: display zero-based input indices; `cip_labels: true`: labels computed with RDKit CIPLabeler. These labels supplement, never replace, wedge bonds.
- `annotation_offsets`: object keyed by atom index string, e.g. `{"1":[12,-8]}`, to place crowded index/CIP labels precisely.
- `highlight_atoms`, `highlight_bonds`: zero-based index lists; `highlight_color` RGB hex. Atoms receive a pale halo of that colour behind the label, including unlabeled carbon atoms. `color` colors a whole molecule.
- `bond_displays`: zero-based bond index to `None`, `WedgeBegin`, `WedgeEnd`, `WedgedHashBegin`, `WedgedHashEnd`, `Wavy`, `Bold`, or `Dash`. Used to match a reference's specific bond depiction; final semantic readback rejects changes that remove/invert specified chirality. These are presentation attributes, not a way to invent missing chemistry. Plain `Hash` (a non-directional hashed bond) is not in this list: the toolkit's fresh-generation validator rejects it, while native template edits (below) accept it, because RDKit readback of a fresh figure cannot tell a plain hashed bond from stereo hashing, whereas a template edit is checked by comparing readback before and after. Use `Dash` for partial or forming bonds in new figures, or apply `Hash` as a template edit.

Stereo AND/OR/ABS attributes are retained and round-trip checked. Native ChemDraw may place stereo-group labels close together; inspect and use longer bonds or a native template when the target requires different label placement.

### Text, arrows and graphics

- `text`: `position`, `text` or `runs`, optional `size`, `align` (`Left`, `Center`, `Right`), `color`. Runs accept `text`, `bold`, `italic`, `underline`, `subscript`, `superscript`, `color`. Subscript and superscript are mutually exclusive per run. Unicode text is preserved, but local font glyph availability requires native inspection.
- `arrow`: `start`, `end`, `style`: `forward`, `dashed`, `failed`, `resonance`, `equilibrium`, `retro`. Arbitrary direction is allowed.
- `line`: `start`, `end`, `style` `line` or `dashed`; it never has an arrowhead. The levels of an energy profile are plain lines and the connectors dashed ones: `{"type":"line","start":[40,200],"end":[80,200]}`, `{"type":"line","style":"dashed","start":[80,200],"end":[120,120]}`.
- `interaction`: `start`, `end`, optional `label` such as `2.8 Å`, `style` (`dashed` or `solid`), `clip_margin` (white space left at both ends). For a hydrogen bond or stacking contact between atoms.
- `ts_bracket`: `start` and `end` corners, optional `charge`, `label`, `superscript`, `bracket_type`, `lip_size`. `orbital`: `at`, `kind`, `angle`, `size`, `shaded`. Both take the values listed in [ACS drawings](acs1996-drawings.md).
- `electron_arrow`: four cubic Bezier `points` in start/control/control/end order; `electrons: 1` gives a fishhook, `2` a full head. These are editable graphic arrows, not inferred mechanistic correctness.
- `curve`: the same four Bezier points without an arrowhead.
- `symbol`: native ChemDraw electron/charge symbol, with native bounding coordinates `start` and `end`, optional `color`, and `symbol` chosen from `LonePair`, `Electron`, `RadicalCation`, `RadicalAnion`, `CirclePlus`, `CircleMinus`, `Dagger`, `DoubleDagger`, `Plus`, or `Minus`. Prefer these native objects to text dots or a drawn circle. They annotate the figure; a molecular formal charge must also be present in the grounded molecule graph. Symbol anchors vary with native type; inspect the native preview for placement, size and arrow clearance. For circled charges, follow the native save-cycle verification in [scientific workflows](scientific-workflows.md).
- `rectangle`, `ellipse`, `bracket`: upper-left `start`, lower-right `end`, optional `color`; rectangle and ellipse also take `dashed` and `"fill_type": "solid"`, rectangle `round_edge`; bracket may include a `label` such as `n`. This is a **visual bracket**, not a machine-readable polymer SRU graph. `build_acs_figure` and `draw_figure` place brackets on the chain bonds with `repeat_unit`. Preserve a native polymer template when SRU semantics matter.

Place rich chemical conditions with explicit runs when typography matters:

<!-- example: fragment -->
```json
{"type":"text","position":[180,75],"runs":[
  {"text":"H"},{"text":"2","subscript":true},{"text":"O"}
]}
```

For a grid of compound structures, add `grid: {"columns":3,"cell_width":160,"row_height":140,"origin":[90,90]}`. Molecules without explicit positions are placed in cells. Choose larger cells for large structures/long labels and inspect reported overlap candidates.

### Reaction graph

`steps` is a list of objects with ID lists `reactants`, `products`, `arrows`, optional `above`, `below`. These write native `<scheme>/<step>` object references. Position and role are separate: preserve atom-contributing reactants even when the figure draws one above an arrow. Do not include unrelated annotations as reagents merely because they are nearby.

### Native template preservation

<!-- example: call compose_chemical_figure file=manifest_path output_path=copy.cdxml -->
```json
{"version":1,"template_path":"original.cdxml"}
```

With no other changes this copies the exact original bytes to a new output. To move an existing object or change a nonchemical label:

<!-- example: fragment -->
```json
{"template_path":"original.cdxml","edits":[
  {"id":"123","translate":[10,0]},
  {"id":"456","text":"New caption"}
]}
```

IDs are actual native IDs. Edits support translation of whole fragments/groups/text/arrows/curves/graphics/brackets and replacement of non-atom annotation runs. Individual atom-label replacement is rejected because it could change chemistry. Editing currently requires a single-page template. No-op copying preserves multiple pages. Source molecules must remain present with their original semantics after edits. Opaque objects are preserved; unsupported source chemistry may prevent semantic verification of edited templates.

## <a id="comparison-and-acceptance"></a>✅ Comparison and acceptance

`compare_figure_images(reference_path, candidate_path, output_path)` writes dimensions, exact pixel equality, normalized MAE and ink IoU. Images must already be aligned and the same size; transparent backgrounds count as white. Use the numbers to find differences, then look.

`component_overlap_candidates` is a rough geometry warning; check flagged spots in the native PNG.

## <a id="running-it"></a>▶️ Running it

Write the keyword arguments to a JSON file and run:

<!-- example: commands -->
```bash
cdx.py call compose_chemical_figure --args arguments.json --evidence new-result.json
```

The same applies to `rdkit_workbench` and `compare_figure_images`. Native rendering goes through `cdx.py render` or `render_cdxml_files`, which use the locked native worker.

## <a id="sources-and-limits"></a>📚 Sources and limits

- [RDKit depiction](https://www.rdkit.org/docs/source/rdkit.Chem.rdDepictor.html): constrained depictions and wedging after coordinate changes.
- [RDKit CDXML support](https://www.rdkit.org/docs/cppapi/namespaceRDKit_1_1v2_1_1CDXMLParser.html): CDXML coverage is partial, not a full native-format implementation.
- [CDX SDK archive maintained by IUPAC FAIRSpec](https://iupac.github.io/IUPAC-FAIRSpec/cdx_sdk/TableOfProperties.htm): native curve, arrow, color and graphic properties.

Fresh generation rejects non-tetrahedral stereo encodings; use a native template for those. Fischer/Newman/Haworth/chair layouts need explicit coordinates or a native template; there is no automatic projection conversion.

## <a id="native-bond-display-and-crossing-edits"></a>✏️ Native bond display and crossing edits

In template mode, an edit `{ "id": "BOND_ID", "display": "None" }` removes the display override while preserving bond order and atom references. Other supported native displays are Dash, Hash, Bold, WedgeBegin, WedgeEnd, WedgedHashBegin, WedgedHashEnd and Wavy. Display edits accept only id/display and cannot silently change the semantic molecular inventory.

Top-level `crossings` accepts a list of `{ "front": "BOND_ID", "back": "BOND_ID" }` records using actual native IDs. Bonds must be distinct, in the same fragment, and must not share an atom. Cyclic depth constraints are rejected. The composer establishes consistent object ordering, Z values and mutual CrossingBonds references; it does not guess depth, split bonds, add crossing atoms or draw cover lines. Native-render every changed crossing. A display edit affecting stereochemical readback fails layout-only validation.

Use [saved-file validation](figure-validation.md) for native save-cycle and direct cross-reader checks. Template-copy preservation alone does not validate the chemistry of an unreviewed template.

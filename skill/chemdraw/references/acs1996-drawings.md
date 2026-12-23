# 🎓 ACS Document 1996 drawings (exams, lectures, papers)

Build an editable ACS Document 1996 figure from a [JSON specification](#from-a-json-spec) with `scripts/acs_builder.py`. It supports subscripted abbreviation nodes such as C10H21 or C6H13, Chinese annotations, boxed compound codes, reaction arrows and conditions, resonance pairs, charges, radicals and lone pairs.

[Example specification](../assets/acs1996/example.json) / [Editable CDXML](../assets/acs1996/example.cdxml) / [Native PNG](../assets/acs1996/example.png)

For a single unlabeled molecule, use `cdx.py draw --name` ([molecules](molecules.md)). For a fixed-layout paper figure, use the [figure manifest](publication-figures.md).

The default style is ACS Document 1996: bond 14.4 pt, line 0.6, bold 2.0, hash spacing 2.5, margin 1.6, Arial 10 pt labels and captions. A top-level `style` selects another [style preset](figure-styles.md). Coordinates are points, x right, y down.

## <a id="from-a-json-spec"></a>🗂️ From a JSON spec

<!-- example: commands -->
```bash
cdx.py build spec.json out.cdxml --render
```

<!-- example: call build_acs_figure arg=spec output_path=out.cdxml -->
```json
{"objects": [
  {"type": "molecule", "smiles": "[*:1]/C=C/C(=O)OCC", "at": [80, 60], "labels": {"1": "C10H21"}},
  {"type": "label_box", "at": [80, 100], "text": "A"},
  {"type": "arrow", "from": [175, 60], "to": [245, 60]},
  {"type": "text", "at": [210, 50], "text": "H{sub:2}, Pd/C"},
  {"type": "text", "at": [210, 76], "text": "EtOH，25 °C"},
  {"type": "molecule", "smiles": "[*:1]CCC(=O)OCC", "at": [325, 60], "labels": {"1": "C10H21"}},
  {"type": "label_box", "at": [325, 100], "text": "B"}
]}
```

This is [assets/acs1996/example.json](../assets/acs1996/example.json); its native PNG is `assets/acs1996/example.png`.

This build spec is not the figure manifest of [publication figures](publication-figures.md), although both list typed objects: the build spec places objects with `at` and rich text with `{sub:...}` markup, while the manifest uses `position`, `runs` and a `version` field. Do not mix fields between them.

| Object | Fields |
| --- | --- |
| `molecule` | `smiles`; `at` (centre); `labels` map from dummy-atom map number to abbreviation (`CO2-`, `NMe3+`, `R1` get their sub- and superscripts); optional `rotate` (degrees), `flip`, `displays` (bond index → `WedgeBegin`/`WedgedHashBegin`/`Bold`/…), `radicals` (indices of atoms that give up one hydrogen for an unpaired electron; radicals in the SMILES get their dot without it), `lone_pairs` (`[atom, "left"|"right"|"up"|"down"]`), `hide_charge_label`, `ring_fills`, `atom_halos`, `multi_attachments` |
| `conformer` | `"type": "conformer"`, `kind` (`"chair"`, `"newman"`, `"haworth"`, `"fischer"`, `"norbornane"`), `at`, plus template parameters (`substituents`, `flip`, `front`, `back`, `dihedral_deg`, `anomer`, `top`, `bottom`, `centers`, `scaffold`) |
| `ts_bracket` | `from`, `to` corners (or `bbox`), optional `charge` / `label` (renders square brackets `[...]‡` with superscript double-dagger `\u2021`) |
| `orbital` | `at`, `kind` (`"p"`, `"sp3"`, `"s"`, `"dz2"`, `"lobe"`), `angle`, `size`, `shaded` (`"filled"`/`"shaded"`/`"unfilled"`), `color` |
| `interaction` | `from`, `to`, optional `label` (e.g. `"2.8 Å"`), `color`, `style` (dashed non-covalent H-bond / $\pi$-stacking line) |
| `text` | `at`, `text` (markup), optional `size`, `align` (`Left`/`Center`/`Right`), `bold` |
| `arrow` | `from`, `to`, optional `kind`: `forward` or `resonance` (double-headed) |
| `box` | `from`, `to` corners, optional `round` |
| `label_box` | `at`, `text`, optional `width`: bold Arial code in a rounded box |

## <a id="jacs--angew-palette-organometallics--3d-conformers"></a>🎨 JACS / Angew palette, organometallics & 3D conformers

`build_acs_figure` takes the same `JACS_PALETTE`, `ring_fills`, `atom_halos`, `ts_bracket`, `orbital`, `interaction` and conformer primitives as `draw_figure`, and also `multi_attachments` for eta-n ligands; see [scheme drawing](scheme-drawing.md#jacs--angew-publication-styling--3d-conformers).

For a Fischer projection, list `centers` from top to bottom with `left` and `right` substituents as viewed. For Haworth D-glucopyranose, choose `"anomer": "alpha"` or `"beta"`. For Newman, list three substituents on each carbon in the template's front and rear order and use `dihedral_deg` for rotation about the C–C axis. Check a saved projection against the intended stereoisomer using the [SMILES readback procedure](figure-validation.md#verify-the-smiles-from-a-drawing).

## <a id="rules-that-matter"></a>📝 Rules that matter

- **Abbreviations.** Map a dummy atom `[*:n]` to its editable nickname. A condensed alkyl label such as C₁₀H₂₁ displays as H₂₁C₁₀– on the left and –C₁₀H₂₁ on the right. Give custom identifiers such as `C12-linker` as written. Draw a hydroxyl as oxygen with its hydrogen count, then [check the attached element in the native PNG](figure-validation.md#check-which-atom-the-bond-reaches).
- **Markup.** `{i:x}` italic, `{b:x}` bold, `{bi:x}` bold italic, `{sub:x}`, `{sup:x}`. Use the true minus sign `−` in charges.
- **Chinese text.** CJK characters and full-width punctuation are written in SimSun (font 5); Latin text, digits and symbols in the same string stay in Arial. Without the separate font entry ChemDraw renders boxes. In JSON specs, CJK text may be written directly or as `\uXXXX` escapes.
- **Unknown-species codes.** Exam convention: codes such as A, B, X, L in bold Arial. Use `label_box` or `{b:...}`.
- **Stereo.** Wedges come from the SMILES via RDKit; pass `displays` only to match a required depiction, then check readback.
- **Special bonding.** For ylides or resonance forms that RDKit would normalize, use the library API with explicit `coords` and `label_text`, or write the fragment nodes directly, for example a phosphonium ylide drawn as the P⁺–CH⁻ ↔ P=CH resonance pair.
- **Layout.** Leave at least about 25 pt between a molecule's bounding box and condition text. Long abbreviations widen the box. Check the PNG.

## <a id="library-use"></a>🧰 Library use

```python
import sys; sys.path.insert(0, '<skill>/scripts')
from acs_builder import Fig
fig = Fig()
pts = fig.mol('[*:1]C(=O)[O-]', at=(100, 80), labels={1: 'C17H35'})
fig.text(100, 120, '{b:K} (tetraene)')
fig.write('k.cdxml')
```

Run it with `cdx.py py k_figure.py`, then `cdx.py render k.cdxml`.

## <a id="putting-figures-into-word"></a>📎 Putting figures into Word

Insert the 300 dpi PNG at its native size (width in cm = pixel width / 300 × 2.54). Every figure then shares the same 14.4 pt bond length and 10 pt font, which reads consistently in a printed paper. Keep the CDXML beside the document as the editable source. Re-export the PDF after replacing images and inspect the pages.

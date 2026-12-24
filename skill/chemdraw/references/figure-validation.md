# ✅ Saved-file figure validation

Validate the **saved CDXML** before delivery, especially after edits involving [bridge bonds](#check-which-atom-the-bond-reaches), charges or [stereochemistry](#stereo-disagreement-and-native-save-hydrogen-loss). Use [structure readback](#verify-the-smiles-from-a-drawing) to check the chemical identity. The locked worker handles native saving.

| Question | Evidence | What still needs review |
| --- | --- | --- |
| Is the intended compound present? | Compare the saved graph with the source structure. | A consistent readback can preserve an earlier transcription error. |
| Did the readers agree? | Check the cross-reader result and any unresolved fragments. | A skipped reader provides no independent result. |
| Can ChemDraw save the file? | Inspect the native save result and reopen the output. | Compare the molecular inventory before and after the save. |
| Does the figure match the reference? | Inspect the native PNG beside the original at the same scale. | Check orientation, label placement, colour, crossings and arrows. |

<!-- example: commands -->
```bash
cdx.py py -m cdxml_toolkit.mcp_runtime.figure_tools validate_figure --arguments check.json
```

Pass absolute paths for `input_path` and a new `output_dir`. Set `native=true` for native saving and `cross_reader=true` for a two-reader comparison. Both default to false, and `cross_reader` requires `native`.

The output folder contains `report.json` and any files saved by ChemDraw. Set `render_png=true` to request a native PNG. The `render` record gives its path, SHA-256 and status. `visual_review=pending` remains until someone inspects the image.

- **Basic:** XML references (including reaction step participants, arrows, annotations and atom maps), molecule inventory, connectivity, formal charge, specified stereo.
- **Native:** CDXML → CDX → CDXML, then the inventories are compared. The source is untouched.
- **Cross-reader:** saved fragments read directly by ChemScript and RDKit (no MOL step).

`ok=true` only means the report was written. Read `native.status`, `cross_reader.status` and `source_identity`; the values `not_run`, `failed`, `unavailable`, `unresolved`, `changed` and `preserved` mean different things. The report does not cover appearance: render with `cdx.py render` and look at the PNG.

For structural corrections, `modify_molecule.diff` gives `status`, `atom_changes`, `bond_changes` and `stereo_changes` (R/S, E/Z, AND/OR groups and stereo axes). Only `completed` supports a "no change" statement; `partial`, `not_completed` or a null mapping do not.

## <a id="check-which-atom-the-bond-reaches"></a>✅ Check which atom the bond reaches

Run `cdx.py terminal-labels drawing.cdxml` to list singly connected OH, OH₂, NH₂ and OMe labels in either order. Compare each node's `expected` text with the native PNG. A null target means near-vertical, coincident or missing coordinates. The command skips external connection points and leaves the file untouched. A difference between `stored` and `expected` alone does not justify reversing the text.

On the native PNG, follow the bond into each terminal label. An alcohol on the left reads **HO–** and an alcohol on the right **–OH**. The oxygen faces the bond in both drawings. The same check applies to H₂N–/–NH₂ and MeO–/–OMe. For a vertical or crowded bond, inspect the attached element and the positions of the surrounding text. Subscripts count the preceding element and isotope masses stay with their element.

ChemDraw can rearrange the tokens of an automatic atom label when opening the file. Its stored formula starts with the attachment element. Rebuild older generated figures from their source brief, then inspect the native PNG. Preserve the spelling of custom nicknames and captions. [IUPAC graphical recommendations](https://iupac.qmul.ac.uk/drawing/drawing.html#GR21) / [CDXML label justification](https://iupac.github.io/IUPAC-FAIRSpec/cdx_sdk/properties/LabelJustification.htm)

For a custom abbreviation with two or more bonds, supply an expansion with numbered connection points. In the Python CDXML builder, `abbrev_smiles="[*:2]OC[*:1]"` and `abbrev_attachments=[f_index, cl_index]` connect F to the carbon at port 1 and Cl to the oxygen at port 2. Swapping the indices changes the connectivity. Check it again after expanding the label or reopening the CDX.

For a layout-only mirror, select the complete molecule in Drawing Studio. Its horizontal and vertical flip commands preserve the depicted stereochemistry. In desktop ChemDraw, hold Alt (Option on macOS) while opening the Object menu and choose Flip Horizontal or Flip Vertical. Save the result and compare the specified stereocenters and double-bond geometry with the source. [ChemDraw flip behavior](https://support.revvitysignals.com/hc/en-us/articles/4492303691412-ChemDraw-When-the-structure-flips-horizontal-and-vertical-the-stereochemistry-of-structure-also-changes-from-S-to-R-and-vice-versa)

## <a id="verify-the-smiles-from-a-drawing"></a>✅ Verify the SMILES from a drawing

Export the saved drawing using `cdx.py call export_structures -a source=figure.cdxml -a output_path=figure.smi`. Read the resulting isomeric SMILES or CXSMILES back with a chemistry reader. In the figure validation report each molecule records `smiles_roundtrip` and `tetrahedral_centers`. Atom indices refer to the CDXML reader's zero-based order. Atom maps, where present, identify atoms across files. Compare the recovered graph with the intended molecule including isotopes, bond geometry and stereo groups. A round trip checks faithful encoding of the drawing. A known target or a checked projection supplies the independent reference.

Use the per-center `cip` field for absolute tetrahedral descriptors (including lowercase pseudoasymmetric descriptors). An AND or OR group carries `representative_cip` and its group ID, and an unspecified center has no assigned descriptor. Preserve the CXSMILES group suffix. Reordering branches or changing the start atom of a SMILES can exchange `@` and `@@` for the same configuration. For example, `N[C@@H](C)C(=O)O` and `C[C@H](N)C(=O)O` both describe L-alanine. [Daylight SMILES stereochemistry](https://www.daylight.com/dayhtml/doc/theory/theory.smiles.html)

## <a id="stereo-disagreement-and-native-save-hydrogen-loss"></a>🆘 Stereo disagreement and native-save hydrogen loss

Use when perspective bonds, collapsed labels or bridged cages give different stereo in different readers. Nothing here fixes a file automatically.

### First decide the target

Decide what the source shows before repairing how it is drawn. Reader agreement cannot resolve an ambiguous source. Keep the source-oriented drawing; if an explicit-wedge variant is needed for interoperability, deliver both and name the changed compounds.

On a large figure, test the hard fragments early: a bridged stereocenter next to a collapsed group, an N-H or acid O-H abbreviation, a charged stereogenic nitrogen. Render and native-save them before reusing a template.

### Diagnose in this order

1. Reproduce one failing saved fragment before any batch change. Note ChemDraw, ChemScript and RDKit versions; `Chem.HasChemDrawCDXSupport()` tells which RDKit reader is used.
2. Check graph, bond orders, charges, isotopes, hydrogens and radicals first. Expand collapsed groups for analysis. `LabelDisplay` controls abbreviation direction; moving text alone may not. Turning off chemical label interpretation can drop inferred N-H/O-H on native save. Set an explicit hydrogen only on the atom the source supports.
3. Map atoms by the full graph, not by index or record order. Where symmetry gives several mappings, continue only if the stereo target is the same in all.
4. Classify each mapped center: same, missing, opposite, unspecified or unresolved. A changed CIP letter after a connectivity change is not by itself an inversion.
5. Check the depiction: uniform `Bold`, uniform `Hash`, `WedgeBegin` and `WedgedHashBegin` mean different things. Check the narrow end, explicit H, bridge depth and neighbouring centers. Native `CrossingBonds` handle occlusion; `Dash` is not a substitute.
6. Correct through `modify_molecule` / `rdkit_workbench` and read the diff. CDXML `AS` is a cached CIP label, not evidence. Workarounds found for one reader version are version-specific; do not hard-code them.
7. Save CDXML → CDX → CDXML and read the saved file with both readers (`cdx.py chemscript-info` for ChemScript). Native save may rewrite `BondOrdering` or geometry. Compare both readers with the target, not only with each other. Never erase stereo or flip wedges to get agreement.
8. Render the final file and look at the whole figure and the changed details. Report what stays unresolved.

### Drawing pitfalls

Shared topology does not mean shared coordinates; trace a local outlier instead of re-tuning a wrong template. Double-bond placement and Kekulé choice can differ visually with no change in identity. Charge symbols and electron-arrow heads render larger than their stored bounds; check them in the PNG. An X-ray panel requested as an image is cropped and embedded, never redrawn.

### Practice material

This procedure has brought a set of 20 bridged structures to RDKit/ChemScript agreement with ChemDraw 22.2, ChemScript 22.0 and RDKit 2026.03. The bundled example ([assets/paper-reconstructions](../assets/paper-reconstructions/README.md)) was not taken through it: its 18 components were assembled for layout only, and 12 of them (105–109 and 115–121) still have opposing RDKit/ChemScript assignments (`stereochemistry-check.json`). It is useful practice material for this guide.

References: [CDXML cached CIP](https://iupac.github.io/IUPAC-FAIRSpec/cdx_sdk/properties/Atom_CIPStereochemistry.htm), [node label direction](https://iupac.github.io/IUPAC-FAIRSpec/cdx_sdk/properties/Node_LabelDisplay.htm), [bond display](https://iupac.github.io/IUPAC-FAIRSpec/cdx_sdk/properties/Bond_Display.htm), [RDKit ChemDraw reader](https://github.com/rdkit/rdkit/blob/master/External/ChemDraw/utils.cpp).

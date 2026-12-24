# ✏️ Molecules: resolve, draw, modify, compare

[Draw or modify](#draw-or-modify-a-molecule) a single molecule or small panel from a resolved name or supplied structure. To check how two structures differ, use [molecule comparison](#compare-molecules-or-use-chemscript). For exact parameters, run `cdx.py sig TOOL`.

## <a id="draw-or-modify-a-molecule"></a>⚛️ Draw or modify a molecule

For a quick checked single molecule or small multi-structure panel with any style preset, house style, abbreviations or highlights, you can run `cdx.py draw --name "aspirin" out.cdxml --render` or `cdx.py draw --smiles "CCO" out.cdxml --style acs_jacs --render` directly (`draw_figure` with `kind: "molecule"`). Use `cdx.py resolve QUERY...` when you only need verified SMILES/MW/formula first. For exam or lecture figures with abbreviated R-groups (C10H21), Chinese notes or compound codes, use [ACS 1996 drawings](acs1996-drawings.md) instead.

When using explicit lower-level steps:

1. Resolve a name with `resolve_name`, or accept user-supplied trusted SMILES. Names must be in English: translate a name in another language, resolve it, then compare the formula and structure with the source. After a failed lookup try the IUPAC name or the CAS number; `suggestions` lists known names spelled alike. Capitals matter in a formula (`CO` is carbon monoxide, `Co` cobalt). Hydrates and adducts (`CeCl3·7H2O`, `TBAF trihydrate`) are resolved part by part. A polymer, a ligand family such as Josiphos and a list of several names are refused with the reason: give the repeat unit as SMILES with `*` at both ends, the member, or one name at a time.
2. Verify identity, formula, molecular weight, and ambiguity. A figure grounded by name includes the resolver tier, confidence and count of unspecified stereocentres under the species’ `resolution`. `stereo_check` there (and in the `resolve_name` result) says how far the stereochemistry was checked: ChemDraw's own dictionary leaves out or misstates it for some trivial names, so with network access such a name is compared with PubChem. `confirmed` needs nothing; `completed` (PubChem filled in open centres) and `unverified` (one source only, as when offline) need a look at the source; `conflict` and `missing` fail `checks_passed` until you give the confirmed SMILES. A racemate (`rac-`, `racemic`, `DL-`, `(±)-`) is drawn with open stereocentres, and a sugar in its ring form. A SMILES given together with a name is held against it: a contradiction stops the drawing, and stereochemistry that the name lookup leaves open is reported as not checked. A name such as `(R)-BINAP` is drawn with that axis; a SMILES given with such a name or label has to state the axis (see [Axial chirality](#axial-chirality)), and a flat one is refused or fails the checks. `confidence: "low"` marks an unconfirmed candidate: an abbreviation shared by several compounds (`CSA`, `PMP`) or known to one source only, a substituent (`Boc`), or an entry of the unreviewed table. `warnings` says why and `alternatives` lists the other structures. It fails `checks_passed` and needs the full name, a trusted source or a confirmed SMILES before its identity can be accepted.
3. If no structural change is requested, do not call `modify_molecule(operation="analyze")` merely to authorize drawing; complex naming analysis may be expensive and is limited to 90 seconds.
4. For actual changes, call `modify_molecule` and inspect the MCS diff (`mw` and `delta_mw` are average molecular weights, `exact_mass` and `delta_exact_mass` monoisotopic). For an explicit R/S assignment, `rdkit_workbench(operation="set_stereo")` provides a connectivity-preserving CIP diff; inspect it before drawing.
5. Call `draw_molecule` and require `metadata.chemistry_validation.status=preserved`. A fresh drawing uses the clearest of several layouts, judged by even bonds and rings, crossings and atoms that come too close, and is turned, mirrored or has a side chain flipped until no atom label runs into another label or a bond. A macrocycle of equal units keeps its symmetry; a cage that no flat layout shows evenly is drawn as a view of its 3D model, with `CrossingBonds` that interrupt the rear bond. Such a drawing takes a few seconds. To redraw a changed structure in the orientation of an earlier drawing, pass that file as `layout_from`: shared atoms keep their places and only the changed part is laid out anew (`layout_atom_map` settles a core that maps more than one way). Compare source/roundtrip structure signatures and enhanced stereo groups, in addition to E/Z, isotopes and charges.
6. Render with `cdx.py render FILE.cdxml`; a PNG does not prove identity.

### Structure edits

Use `set_name` for a display label. It keeps the structure even when the label is a sample code. Use `set_smiles` to replace a structure. Check `warnings` for lost tetrahedral configurations, E/Z geometry, stereo groups or axes.

In `rdkit_workbench(operation="edit_structure")`, count atoms from zero in the input. Graph edits run before stereo assignments. For `set_atom`, supply `atom` and `element`. Optional `charge`, `isotope` (mass number, zero to clear) and `h` specify the final atom. Changing the element resets its isotope unless supplied.

Use `set_stereo: [{"atom": "all", "stereo": "invert"}]` to invert every specified tetrahedral centre. Open centres and E/Z geometry stay as drawn. Use an atom index for a single inversion, R, S or clear. Clearing all also removes bond geometry. To clear one double bond, use `set_ez: [{"atoms": [1, 2], "geometry": "clear"}]`.

Both `modify_molecule` and `rdkit_workbench` report distinct SMARTS outcomes in `product_count` and `alternative_products`. Each outcome keeps the first product as its structure. Other fragments formed in that same match appear in `coproducts`, including repeated fragments. Named halide couplings use I, Br, Cl as a default preference and the aromatic nucleophilic substitution template prefers F over Cl. Check the alternatives against the actual reaction conditions. Template order alone cannot establish selectivity.

### Axial chirality

An ordinary SMILES cannot state the configuration of a biaryl axis. Write it as CXSMILES with a wedge mark `|wU:atom.bond|` or `|wD:atom.bond|` (counted from 0) on a ring bond next to the axis:

| Compound | CXSMILES |
| --- | --- |
| (R)-BINOL, axis M | `Oc1ccc2ccccc2c1-c1c(O)ccc2ccccc12 \|wD:10.10\|` |
| (S)-BINOL, axis P | `Oc1ccc2ccccc2c1-c1c(O)ccc2ccccc12 \|wU:10.10\|` |

Check a new one with `rdkit_workbench(operation="inspect")`: `stereo_axes` gives M (Ra) or P (Sa) for each axis. The standard InChI has no place for the axis, so reports and exports leave InChI and InChIKey out and say so.
A wedge also fixes the axis of a biaryl whose rings are tied together, such as a binaphthyl phosphate or phosphoramidite: `O=P1(O)Oc2ccc3ccccc3c2-c2c(ccc3ccccc23)O1 |wD:13.13|` is (R).

Other elements that depend on the arrangement of four groups are written in ordinary SMILES:

| Structure | How to write it | Drawn as |
|---|---|---|
| Allene, and a longer chain with an even number of double bonds | `@` on the middle carbon: (R)-penta-2,3-diene is `CC=[C@]=CC` | wedge or hash at one end; the inner carbons are written C |
| Chain with an odd number (butatriene) | `/` and `\` at both ends: `C/C=C=C=C/C` is E, `C/C=C=C=C\C` is Z | the groups on the same or on opposite sides |
| Spiro atom, also with two equal rings | `@` on the spiro atom: (S)-SPINOL is `Oc1cccc2CC[C@]3(CCc4cccc(O)c34)c12` | wedge and hash in one ring |
| 4-Substituted alkylidenecyclohexane | `/` beside the exocyclic bond and `@` on C4: `C/C=C1/CC[C@H](C)CC1` | wedge on C4 |

`inspect` lists them under `ligand_stereo` with R, S, E or Z, `compare_molecules` tells the enantiomers apart, and the edit operations `set_rs`, `invert` and `clear_stereo` accept the atom that carries the mark; `set_ez` takes the two middle atoms of a butatriene. Marks that only have a meaning together, as in `CC=[C@]=C1CC[C@H](C)CC1`, are kept together; write both. An AND/OR group (`|&1:2|`) on one of these elements is refused: for a racemate leave the mark out and write rac beside the structure.

A name with its descriptor is enough where the structure without it is known: `(R)-BINAP`, `(S)-SEGPHOS`, `(R)-H8-BINOL`, `(S)-SPINOL`, `(R)-MonoPhos`, `(R)-TRIP`, `(S)-Tol-BINAP`, `(R)-VANOL`, `(R)-penta-2,3-diene`; Ra, aR and M mean the same as R for an axis. The descriptor sets the axis by the CIP rules. A sign of rotation alone, `(+)-BINOL`, does not say which enantiomer is meant and is not resolved. rac- and (+/-) give the structure without its axis.

## <a id="compare-molecules-or-use-chemscript"></a>✅ Compare molecules or use ChemScript

1. Use `compare_molecules` for one pair or `batch_compare_molecules` for up to 256 pairs. `exact_match` compares the structures as drawn, with stereo, isotopes, hydrogens and charges. `same_inchi` is a separate field: standard InChI is the same for many tautomers and for an acid with its base drawn neutral or as a salt, and a warning says so when only the InChI agrees. Inspect both chirality-aware and connectivity-only Tanimoto values.
2. Use `inspect_chemscript_sdk` before any lower-level SDK work. Filter by type or member name; request a JSON output only for a complete audit.
3. Use `execute_chemscript_sdk` with a declarative sequence of SDK operations. Keep file access and replacement disabled unless the task explicitly requires them.
4. Native SWIG pointer/handle calls require a separate explicit option and run only in the isolated SDK process. Prefer the ordinary SDK classes for chemistry work.

### ChemScript SDK coverage

`inspect_chemscript_sdk` reflects the managed assembly selected by the local ChemScript configuration. The result distinguishes two measurements:

- `catalog_percent`: every SDK-declared public type, constructor, method overload, property, field, and event has a record.
- `execution_path_percent`: every ordinary public SDK member has a matching declarative operation.

The current local ChemScript 22.0 assembly reports 85 public types and 3029 public members; these values are runtime evidence and may differ with another ChemDraw release. Do not hard-code them in callers. Generated SWIG pointer, `HandleRef`, and `IntPtr` members remain in the catalog as `interop_infrastructure`. Their explicit isolated-process option is for SDK auditing only and may terminate the worker if the caller supplies an invalid native address.

`execute_chemscript_sdk` accepts only `construct`, `call_static`, `call`, `get`, `set`, `get_index`, `set_index`, `iterate`, `dispose`, and `release`. A step names its result with `as`. A later step acts on it with `"target": "name"` and passes it as an argument with `{"$ref": "name"}`; [verified programs](recipes-chemdraw.md) show both. Typed arguments support enums, byte arrays, arrays, default values, and, when separately enabled, `IntPtr`/`HandleRef`. There is no Python expression evaluation.

File readers/writers and `LoadFile`/`ReadFile`/`WriteFile` require `allow_file_io=true`. Existing file replacement additionally requires `allow_overwrite=true`. The runtime loads the configured assembly name dynamically, so APIs such as `LargestCommonSubstructure.Compute` do not depend on a version-specific `CambridgeSoft.ChemScript16` import.

## <a id="entry-points"></a>🧰 Entry points

- Resolve a molecule: tool `resolve_name`.
- Modify a validated molecule: tool `modify_molecule`.
- Draw grounded SMILES: tool `draw_molecule`.
- Search collections: tool `search_compound`.
- Compare molecular identity and similarity: tool `compare_molecules` or `batch_compare_molecules`.
- Python CAS resolution: `resolve.cas_resolver` high-level resolvers.
- Python naming support: curated reagent database and name decomposition modules.

## <a id="inputs-and-outputs"></a>🔌 Inputs and outputs

Accept a user-provided trusted SMILES or a resolver result. Verify canonical identity, formula, molecular weight, and source before drawing. Molecular modification must include an MCS-based before/after diff. `draw_molecule` repairs missing RDKit wedge annotations, validates connectivity, Kekule bond orders, isotopes, charges, specified tetrahedral centers, and E/Z geometry, then returns the result in `metadata.chemistry_validation`.

Comparison first resolves each representation or supported structure file through `ChemScriptBridge.get_info`. Exact identity uses the canonical isomeric SMILES (with enhanced stereo groups when present); ChemScript InChI equality is reported as `same_inchi`. RDKit calculates a chirality-aware fingerprint similarity and a connectivity-only value; a connectivity value of 1.0 with unequal identity is a prompt to inspect stereo, isotopes, charge, or tautomer state. Batch results omit the original representations and continue after a per-pair parsing failure.

## <a id="failure-modes"></a>🆘 Failure modes

Names may be ambiguous, network resolvers may disagree, and abbreviations may be context dependent. A condensed formula is read with normal valences only (`PhSOMe` is the sulfoxide, `Me3SOI` a salt, `Au(PPh3)Cl` a P→Au complex); one that needs an unusual valence is not resolved. Return alternatives and provenance rather than selecting silently. Reject direct string edits that bypass molecular graph validation. Treat `stereochemistry_not_preserved` and `structure_fidelity_mismatch` as hard failures; do not publish or render the rejected CDXML.

## <a id="do-not-use-directly"></a>⛔ Do not use directly

Do not construct chemistry from raw atom/bond JSON or treat a generated systematic name as stronger evidence than the validated molecular graph and source record.

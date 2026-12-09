# 📄 Editable paper-figure reconstructions

Rebuild two complete synthesis layouts from native ChemDraw fragments, abbreviations, text, brackets and electron arrows. The second layout uses a shared OR representation for compounds 113/114. The source artwork belongs to the original paper and carries separate rights.

| Layout | Editable components | Output |
| --- | --- | --- |
| Compounds 101–112 | [Structures, side chains and conditions](components/101-112/) | `synthesis-101-112.cdxml` |
| Compounds 113–122 | [Structures and conditions](components/113-122/) | `synthesis-113-122.cdxml` |

## <a id="rebuild-the-layouts"></a>▶️ Rebuild the layouts

The [assembly script](rebuild.py) uses the [component list and page sizes](cases.json) in the skill runtime, which includes `cdxml-toolkit` and `lxml`. It runs offline from the saved components. The coordinates belong to these examples. The script checks that assembly preserves each component's molecular inventory.

```bash
cdx.py py <skill>/assets/paper-reconstructions/rebuild.py NEW_DIR
```

Replace `<skill>` with the installed skill folder and `NEW_DIR` with a new output directory. Open the CDXML in ChemDraw or render it through desktop ChemDraw for a native preview. The accompanying `assembly.json` records the component and inventory checks.

## <a id="stereochemistry-review"></a>✅ Stereochemistry review

[Reader comparison](stereochemistry-check.json) covers the 18 components with connectivity-matched atom indices. Twelve compounds — 105–109 and 115–121 — contain opposing assignments between RDKit and direct ChemScript output. The [stereo repair procedure](../../references/figure-validation.md#stereo-disagreement-and-native-save-hydrogen-loss) describes how to bring such components to agreement. Other differences are specified versus unspecified centers. Atom indices refer to the recorded RDKit readback, not paper atom numbering.

Upgrading RDKit (2026.03.3 to 2026.03.6) does not change compound 120. Do not flip wedges to make readers agree: first establish the source configuration, then validate both the resulting chemistry and native rendering.

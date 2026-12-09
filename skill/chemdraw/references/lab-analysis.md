# 🧫 LCMS, NMR and lab-book files

Turn instrument reports, experiment folders and reaction exports (ELN or SciFinder RDF) into structured lab-book entries. Check the [supported inputs and outputs](#inputs-and-outputs) or [choose a parser](#entry-points). For spectral processing and plotting, see [scientific workflows](scientific-workflows.md). Run `cdx.py sig TOOL` for a signature.

## <a id="steps"></a>🧭 Steps

1. Use `discover_experiment_files` before composing a multi-file workflow.
2. Parse individual LCMS/NMR files with `parse_analysis_file` (LCMS: Waters or manual PDF, OpenLynx `.rpt`, Shimadzu `.daml`, Agilent ChemStation `report.txt`, `.mzML`/`.mzXML`, or a Waters `.raw` folder; an mzML or `.raw` result reports its traces by size, not point by point).
3. Use `analyze_lcms_series` for at least two supported LCMS inputs (any of those formats, one timepoint each), or one multi-sample OpenLynx `.rpt` (each sample is a timepoint). Pass `internal_standard_mw` (exact mass) or `internal_standard_rt` (minutes) to report every species relative to an internal standard (`internal_standard_rt` matches within plus or minus 0.08 min). For a target with Cl or Br, the MS1 cluster is checked for M/M+2 spacing of about 1.997 Da and an M+2 intensity of about 32 % per Cl or 97.3 % per Br; a fit fills the peak's `isotope_verified` note.
4. Parse ELN/reaction files with `parse_reaction`; parse SciFinder exports with `parse_scifinder_rdf`. CAS enrichment requires explicit PubChem confirmation and counts a resolution only when a valid field was actually added; inspect `metadata.cas_resolutions` for per-CAS outcomes.
5. Build a lab entry with `format_lab_entry` or a complete experiment entry with `assemble_lab_book`.

## <a id="entry-points"></a>🧰 Entry points

- One analytical file (any LCMS format in step 2, or an NMR PDF): tool `parse_analysis_file`.
- Discover an experiment: tool `discover_experiment_files`.
- Multi-LCMS tracking: tool `analyze_lcms_series`.
- Format structured entries: tool `format_lab_entry`.
- Complete experiment entry: tool `assemble_lab_book`.
- Python series engine: `analysis.deterministic.multi_lcms_analyzer.analyze`.
- Python expected species: `mass_resolver.extract_expected_masses`.

## <a id="inputs-and-outputs"></a>🔌 Inputs and outputs

**File formats.** Single-file parsing supports every LCMS format in step 2 and MestReNova NMR reports.

**OpenLynx samples.** An `.rpt` is a text batch export with one `[SAMPLE]` per injection: `parse_analysis_file` returns the same report dict as for a PDF when it holds one sample, otherwise `{source_format, sample_count, samples: [...]}`. Each sample carries `sample_name`, `sample_id`, `well`, peaks with RT, area and area %, ESI+/ESI- ions (up to five, at least 20 % of the base peak, with `intensities`; empty on UV-only Agilent `report.txt`) and UV maxima; when the file has no DAD total-absorbance trace the MS TIC areas are used and `detector` says `MS TIC`.

**Series and experiment folders.** Series analysis requires at least two supported LCMS inputs from step 2, or one `.rpt` with at least two samples (each sample is a timepoint), and emits one validated JSON object or list of result groups with warnings. Discovery returns classified CSV/CDX/RXN/LCMS/NMR paths (including `report.txt` inside `.D` directories). Lab-book assembly writes source-grounded text.

## <a id="failure-modes"></a>🆘 Failure modes

Reject unsupported PDFs, XML that is not a Shimadzu `.daml`, and text that is neither an OpenLynx `.rpt` nor an Agilent ChemStation `report.txt`, missing experiment identity, nonpositive tolerances, ambiguous acquisition order presented as certain, and inferred peaks or integrations. Expected-mass matches are not confirmed identities. Byproducts from FlowER (a reaction-outcome prediction model) are predictions: label them so. Enable them only in Python with `mass_resolver.extract_expected_masses(..., predict_byproducts=True)` or with the procedure_writer `--predict-byproducts` flag; no MCP tool sets this, and never enable them silently.

## <a id="do-not-use-directly"></a>⛔ Do not use directly

Do not expose per-peak matching, ion clustering, or trend internals as standalone MCP tools. Do not infer absent analytical values or suppress source and exclusion warnings.

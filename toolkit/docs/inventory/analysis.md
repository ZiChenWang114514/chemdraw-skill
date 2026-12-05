# Analysis Public Symbols

> Generated from cdxml-toolkit 0.8.0. Curated guidance: [lab-analysis.md](../../../skill/chemdraw/references/lab-analysis.md).

## `analysis.agilent_txt`

- **function**, line 89: `decode_agilent_txt(data: bytes) -> str` - Decode raw bytes of an Agilent ``report.txt`` and normalize newlines.
- **function**, line 112: `is_agilent_report_txt(path: str) -> bool` - True when *path* is a regular ``.txt`` file with Agilent report markers.
- **function**, line 511: `parse_agilent_txt(path: str) -> LCMSReport` - Parse an Agilent ChemStation ``report.txt`` file into an ``LCMSReport``.
- **function**, line 523: `parse_agilent_txt_text(text: str, filename: str = '<memory>') -> LCMSReport` - Parse decoded text of an Agilent ChemStation ``report.txt``.
- **function**, line 640: `report_datetime(report: LCMSReport) -> Optional[str]` - Acquisition timestamp of an Agilent report.txt as 'YYYY-MM-DD HH:MM:SS'.

## `analysis.deterministic.discover_experiment_files`

- **function**, line 173: `discover_experiment_files(input_dir: str, experiment_name: Optional[str] = None) -> DiscoveryResult` - Discover all files for an experiment.
- **class**, line 52: `DiscoveryResult` - All discovered files for an experiment.
- **method**, line 63: `DiscoveryResult.to_dict() -> dict` - Convert to JSON-serializable dict.
- **function**, line 408: `format_text_report(result: DiscoveryResult) -> str` - Format discovery result as human-readable text.
- **class**, line 38: `LCMSFileRecord` - An LCMS PDF with its classification.
- **property**, line 47: `LCMSFileRecord.filename` - Basename of the file path.

## `analysis.deterministic.lab_book_formatter`

- **function**, line 671: `assemble_output(procedure: str, characterization: str, notes: str) -> str` - Assemble the three sections into final output.
- **function**, line 421: `build_characterization_section(exp, expected: List[ExpectedSpecies], tracking: TrackingAnalysis, purified: PurifiedAnalysis) -> str` - Build the CHARACTERIZATION section with LCMS and NMR data.
- **function**, line 546: `build_notes_section(exp, expected: List[ExpectedSpecies], tracking: TrackingAnalysis, purified: PurifiedAnalysis) -> str` - Build the NOTES section with observations and inferences.
- **function**, line 345: `build_procedure_section(exp, tracking: TrackingAnalysis) -> str` - Build the complete PROCEDURE section.
- **function**, line 136: `build_tracking_narrative(exp, tracking: TrackingAnalysis) -> str` - Build a concise reaction monitoring narrative from multi-LCMS data.
- **function**, line 43: `format_method_name(method_path: str) -> str` - Extract short method name like 'AmF 2 min' from method path.

## `analysis.deterministic.lcms_file_categorizer`

- **class**, line 91: `BatchResult` - Result of batch categorization for one experiment.
- **function**, line 837: `calibrate_sort_keys_hybrid(sorted_groups: List['TrackingGroup'], result: 'BatchResult', run_datetimes: Optional[Dict[str, str]] = None) -> None` - Assign sort keys to tracking files across multiple tracking groups.
- **function**, line 29: `categorize_lcms_file(filename: str) -> Tuple[str, float]` - Categorize an LCMS file and return (category, sort_key).
- **function**, line 707: `categorize_lcms_files_batch(filenames: List[str], experiment_id: Optional[str] = None) -> BatchResult` - Batch-categorize all LCMS files for one experiment.
- **class**, line 81: `FileClassification` - Classification result for one LCMS file.
- **class**, line 61: `FileModifiers` - Metadata stripped from a filename before categorization.
- **class**, line 73: `TrackingGroup` - A group of tracking files sharing a common prefix.

## `analysis.deterministic.lcms_file_parser`

- **function**, line 93: `parse_lcms_file(path: Union[str, Path], *, sample: Optional[Union[int, str]] = None) -> LCMSAnalysis` - Parse an LCMS file or directory into an ``LCMSAnalysis`` instance.

## `analysis.deterministic.lcms_identifier`

- **class**, line 63: `IdentifiedCompound` - A multi-LCMS compound matched to an expected species.
- **class**, line 80: `IdentifiedPeak` - A single-report chromatographic peak matched to an expected species.
- **function**, line 105: `match_ions_to_species(ions: List[Tuple[str, float, int]], expected: List[ExpectedSpecies], tolerance: float = MASS_TOLERANCE) -> Optional[Tuple[ExpectedSpecies, str, float]]` - Match observed ions against expected species adducts.
- **class**, line 89: `PurifiedAnalysis` - Results of purified product LCMS analysis.
- **function**, line 562: `run_purified_analysis(exp, expected: List[ExpectedSpecies]) -> PurifiedAnalysis` - Parse and analyze the purified product LCMS file.
- **function**, line 371: `run_tracking_analysis(exp, expected: List[ExpectedSpecies]) -> TrackingAnalysis` - Analyze tracking LCMS files and identify compounds.
- **function**, line 512: `run_tracking_from_result(analysis: AnalysisResult, expected: List[ExpectedSpecies]) -> TrackingAnalysis` - Identify compounds in a pre-computed AnalysisResult.
- **class**, line 72: `TrackingAnalysis` - Results of multi-LCMS tracking analysis with species identification.
- **function**, line 166: `verify_halogen_isotope_pattern(ms_spectra, species: ExpectedSpecies, adduct: str, matched_mz: float, tolerance: float = MASS_TOLERANCE) -> Optional[str]` - Check ``MassSpectrum.intensities`` for M / M+2 halogen isotope cluster when available.

## `analysis.deterministic.mass_resolver`

- **function**, line 88: `adduct_definition(name: str)` - ESI mode, molecule count, offset from neutral atom mass and absolute charge.
- **function**, line 100: `adduct_mz(name: str, exact_mass: float) -> float` - m/z of adduct ``name`` for a neutral monoisotopic mass.
- **function**, line 231: `build_adducts(exact_mass: float, smiles: str = '', include_isotopologues: Optional[bool] = None) -> Dict[str, float]` - Build expected adduct m/z dict from the neutral exact mass of the organic component.
- **function**, line 196: `component_charge(smiles: str) -> int` - Charge the organic component keeps after neutralisation (0 for ordinary salts).
- **function**, line 168: `compute_masses(smiles: str) -> Optional[Tuple[float, float]]` - Compute monoisotopic masses from SMILES.
- **class**, line 143: `ExpectedSpecies` - A chemical species with predicted LCMS adduct masses.
- **function**, line 674: `extract_expected_masses(exp, predict_byproducts = False) -> List[ExpectedSpecies]` - Extract expected species masses from CDX/RXN structure files.
- **function**, line 765: `get_last_flower_predictions() -> List[ExpectedSpecies]` - Return the full FlowER prediction list from the last call to ``extract_expected_masses(predict_byproducts=True)``.
- **function**, line 210: `has_heavy_halogens(smiles: str) -> Tuple[int, int]` - Return (n_br, n_cl) in the largest fragment of ``smiles``.
- **function**, line 162: `main_component(mol)` - The organic component of a salt (one rule, in ``characterization.organic_component``).
- **function**, line 225: `needs_m_plus_2(smiles: str) -> bool` - True when the species contains >= 1 Br or >= 2 Cl (strong M+2 isotopologue peak).

## `analysis.deterministic.multi_lcms_analyzer`

- **class**, line 183: `AnalysisResult` - Complete result of the multi-file LCMS analysis.
- **function**, line 1307: `analyze(files: List[FileEntry], rt_tol: float = LCMS_RT_TOLERANCE, mz_tol: float = LCMS_MZ_TOLERANCE, trend_threshold: float = LCMS_TREND_THRESHOLD, ignore_instrument: bool = False, use_run_time: bool = True, max_ion_rank: Optional[int] = None, pick_biggest_group: bool = False, internal_standard_mw: Optional[float] = None, internal_standard_rt: Optional[float] = None, internal_standard_name: str = 'IS', internal_standard_rt_tol: float = 0.15, internal_standard_mz_tol: float = 1.0) -> List[AnalysisResult]` - Top-level analysis.  Groups files by (instrument, method) and runs peak matching within each group.
- **function**, line 1543: `analyze_multi_lcms(files: Optional[Sequence[Any]] = None, *, analyses: Optional[Sequence[Any]] = None, reports: Optional[Sequence[Any]] = None, internal_standard_mw: Optional[float] = None, internal_standard_rt: Optional[float] = None, internal_standard_name: str = 'IS', internal_standard_rt_tol: float = 0.15, internal_standard_mz_tol: float = 1.0, rt_tol: float = 0.15, mz_tol: float = LCMS_MZ_TOLERANCE, trend_threshold: float = LCMS_TREND_THRESHOLD, ignore_instrument: bool = True, use_run_time: bool = False, max_ion_rank: Optional[int] = None, pick_biggest_group: bool = False) -> Dict[str, Any]` - Collate multiple LCMS chromatograms/reports with optional internal standard (IS) normalization.
- **function**, line 318: `attach_peak_to_compound(compound: Compound, peak: ChromPeak, file_idx: int)` - Add a peak's data to an existing compound.
- **function**, line 262: `check_uv_compatibility(ratio_a: Optional[float], ratio_b: Optional[float]) -> Optional[bool]` - Check if two UV ratios are compatible. Returns True (compatible), False (incompatible), or None (inconclusive).
- **function**, line 438: `cluster_ions(compound: Compound, mz_tol: float, total_files: int, max_ion_rank: Optional[int] = None)` - Group ions within mz_tol, split into recurring vs other.
- **class**, line 148: `Compound` - A matched compound tracked across multiple LCMS files.
- **function**, line 425: `compute_canonical_rt(compound: Compound)` - Set canonical RT by majority vote (mode of rounded values).
- **function**, line 529: `compute_trend(compound: Compound, total_files: int, threshold: float, excluded_files: set = None)` - Determine area% trend: increasing / decreasing / stable.
- **function**, line 637: `compute_uv_consensus(compound: Compound)` - Deduplicate UV lambda-max across all observations.
- **function**, line 247: `compute_uv_ratio(peak: ChromPeak) -> Optional[float]` - Compute area_220nm / area_254nm for a peak. Returns None if either area is missing or zero (inconclusive data). Only returns a meaningful ratio when both areas are present and non-zero.
- **function**, line 299: `create_compound(cid: int, peak: ChromPeak, ratio: Optional[float], file_idx: int) -> Compound` - Create a new Compound from a seed peak.
- **function**, line 642: `detect_outlier_files(files: List[FileEntry]) -> Tuple[set, set]` - Flag files that look like blanks/outliers or have ambiguous timing.
- **function**, line 696: `detect_outlier_files_conservative(files: List[FileEntry], compounds: List[Compound], excluded_files: set, significance_floor: float = 5.0, threshold: float = 0.5) -> set` - Second-pass outlier detection based on multi-species behaviour.
- **function**, line 201: `extract_run_datetime(pdf_path: str, report: Optional[LCMSReport] = None) -> Optional[str]` - Extract the acquisition date+time from a supported LCMS report. Returns ISO-format string 'YYYY-MM-DD HH:MM:SS' or None.
- **class**, line 126: `FileEntry` - Metadata for one LCMS file in the analysis.
- **function**, line 336: `find_and_match(peak: ChromPeak, ratio: Optional[float], compounds: List[Compound], rt_tol: float, used_ids: set) -> Optional[Compound]` - Find the best matching compound for a peak. Returns the compound or None if no match found.
- **function**, line 994: `format_json_report(result: AnalysisResult) -> str` - Render structured JSON output.
- **function**, line 796: `format_text_report(result: AnalysisResult, min_summary_area: float = 2.0, hide_other_ions: bool = False) -> str` - Render the full text report.
- **class**, line 139: `IonCluster` - A group of m/z values across files that represent the same ion.
- **function**, line 1074: `load_analysis_from_json(json_path: str) -> AnalysisResult` - Reconstruct an AnalysisResult from a JSON file produced by format_json_report().
- **class**, line 82: `MassResolver` - Helper to match chromatographic peaks against a target molecular weight.
- **method**, line 89: `MassResolver.expected_adduct_mzs(mw: float) -> Dict[str, List[float]]` - Expected m/z per polarity, from the one adduct table in ``mass_resolver``.
- **method**, line 97: `MassResolver.match_peak(peak: Any, target_mw: float, mz_tol: float = 1.0) -> bool` - True when an ion of ``peak`` matches an adduct of ``target_mw`` of the same polarity.
- **function**, line 371: `match_peaks_across_files(files: List[FileEntry], rt_tol: float) -> List[Compound]` - Match peaks across all files and return a list of Compounds. Files must be pre-sorted chronologically.
- **class**, line 48: `NormalizedRatio` - A float (primary/latest IS-normalized ratio) that also indexes per-timepoint ratios.
- **property**, line 59: `NormalizedRatio.values` - No public docstring in the audited version.

## `analysis.deterministic.mzml_parser`

- **class**, line 133: `Chromatogram` - Chromatographic trace (TIC, BPC, or UV/DAD).
- **property**, line 151: `Chromatogram.name` - No public docstring in the audited version.
- **property**, line 143: `Chromatogram.retention_times` - No public docstring in the audited version.
- **property**, line 147: `Chromatogram.rt` - No public docstring in the audited version.
- **function**, line 330: `decode_binary_array(b64_text: Optional[str], *, precision: int = 64, compressed: bool = False, byte_order: str = '<') -> List[float]` - Decode base64-encoded (optionally zlib-compressed) 32/64-bit float array.
- **class**, line 206: `LCMSAnalysis` - Complete parsed open-format or raw LCMS dataset.
- **method**, line 256: `LCMSAnalysis.get_chromatogram(trace_type: str = 'TIC') -> Optional[Chromatogram]` - No public docstring in the audited version.
- **property**, line 242: `LCMSAnalysis.run_time` - Acquisition clock time, as the report formatters expect it (``None`` when the file has none).
- **property**, line 247: `LCMSAnalysis.source_format` - Key of the LCMS format registry (``lcms_analyzer.LCMS_FORMATS``) that reads this dataset.
- **property**, line 253: `LCMSAnalysis.tac_peaks` - No public docstring in the audited version.
- **method**, line 263: `LCMSAnalysis.to_dict() -> Dict[str, Any]` - No public docstring in the audited version.
- **class**, line 156: `LCMSPeak` - An integrated chromatographic peak with associated mass spectra.
- **property**, line 189: `LCMSPeak.mz_values` - No public docstring in the audited version.
- **property**, line 182: `LCMSPeak.peak_num` - The peak label the report formatters use (same as ``ChromPeak.peak_num``).
- **property**, line 197: `LCMSPeak.top_ions` - No public docstring in the audited version.
- **class**, line 45: `MassSpectrum` - Mass spectrum for a single scan or chromatographic peak (ES+ or ES-).
- **function**, line 833: `parse_mzml(path: Union[str, Path]) -> LCMSAnalysis` - Parse an ``.mzML`` or ``.mzXML`` file into an ``LCMSAnalysis`` object.
- **class**, line 25: `SampleInfoDict` - Dictionary of sample metadata that also compares equal to Sample Description string.

## `analysis.deterministic.procedure_writer`

- **function**, line 77: `discover_files(input_dir: str, experiment_name: Optional[str] = None) -> ExperimentData` - Discover all files for an experiment.
- **function**, line 126: `extract_nmr_data(pdf_path: str) -> List[str]` - Extract reported NMR data strings from an NMR PDF.
- **function**, line 151: `nmr_lines(text: str) -> List[str]` - Reported NMR lines in ``text``, one per nucleus, each ending with a period.
- **function**, line 190: `parse_all_nmr(exp: ExperimentData) -> None` - Extract NMR data from all NMR PDFs (with cross-file deduplication).

## `analysis.deterministic.waters_raw`

- **function**, line 65: `parse_waters_header(raw_dir: Union[str, Path]) -> Dict[str, str]` - Read ``_HEADER.TXT`` (or ``_header.txt``) inside a Waters ``.raw`` directory.
- **function**, line 139: `parse_waters_raw(raw_dir: Union[str, Path], *, require_spectra: bool = True) -> LCMSAnalysis` - Parse a Waters ``.raw`` directory and attach ``_HEADER.TXT`` metadata onto ``LCMSAnalysis``.

## `analysis.format_procedure_entry`

- **function**, line 484: `process_entries(entries: List[dict]) -> str` - Process all entries in order, return the formatted lab book entry.

## `analysis.lcms_analyzer`

- **function**, line 1192: `analyze_reaction_progress(reports: List[LCMSReport], sm_mass: float, product_mass: float) -> str` - Analyze reaction progress across multiple timepoints. Returns notes section.
- **class**, line 61: `ChromPeak` - A single integrated peak from the UV chromatogram.
- **function**, line 101: `extract_all_text(pdf_path: str) -> str` - Extract all text from all pages of a PDF.
- **function**, line 1118: `format_annotation(report: LCMSReport, sm_mass: float, product_mass: float) -> str` - Format section (1): LCMS annotation line. Template: [Instrument], [Method short], SM RT = X.XX min, ESI+/- XXX.X; DP RT = X.XX min, ESI+/- XXX.X
- **function**, line 1263: `format_basic_report(report: LCMSReport) -> str` - Format a single LCMS file report without species identification.
- **function**, line 992: `format_manual_table(report: ManualLCMSReport) -> str` - Format a manual integration report as markdown for LLM consumption.
- **function**, line 1173: `format_peak_summary(report: LCMSReport, sm_mass: float, product_mass: float) -> str` - Format a summary of all peaks with identification.
- **function**, line 1330: `format_table(report: LCMSReport) -> str` - Format an LCMS report as a markdown table for LLM consumption.
- **function**, line 1030: `identify_peak(peak: ChromPeak, sm_mass: float, product_mass: float, tolerance: float = 1.5) -> Optional[str]` - Try to identify a peak as SM, product, or unknown based on ESI mass data.
- **function**, line 720: `is_agilent_txt_path(path: str) -> bool` - True when the file name has a ``.txt`` extension (content checked later).
- **function**, line 714: `is_daml_path(path: str) -> bool` - True when the file name has a Shimadzu ``.daml`` extension.
- **function**, line 839: `is_manual_integration(pdf_path: str) -> bool` - Check if this PDF is a MassLynx manual integration export.
- **function**, line 708: `is_rpt_path(path: str) -> bool` - True when the file name says OpenLynx RPT (content is checked later).
- **function**, line 672: `is_waters_report(pdf_path: str) -> bool` - Quick content-based check: is this a supported standard LCMS report?
- **function**, line 654: `lcms_format(path) -> Optional[LcmsFormat]` - The registered format of ``path`` by its name, or None (a MassLynx PDF, or not an LCMS file).
- **class**, line 575: `LcmsFormat` - One supported LCMS input format.
- **class**, line 78: `LCMSReport` - Parsed contents of one MassLynx PDF report.
- **class**, line 830: `ManualLCMSReport` - Parsed contents of a manually integrated MassLynx PDF.
- **class**, line 821: `ManualLCMSSample` - One chromatogram section from a manual integration PDF.
- **class**, line 811: `ManualPeak` - A peak from a manually integrated chromatogram.
- **class**, line 52: `MassSpectrum` - ESI+ or ESI- spectrum for a single chromatographic peak.
- **function**, line 174: `method_basename(method_path: str) -> str` - Return the method filename without directory and extension, lowercased.
- **function**, line 290: `parse_all_peak_tables(text: str) -> Tuple[List[ChromPeak], Dict[Tuple[int, float], str]]` - Parse all UV peak integration tables (TAC, 220nm, 254nm). Returns (peaks, id_map) where id_map maps (raw_num, rt) -> string peak_id.
- **function**, line 184: `parse_header(text: str) -> dict` - Extract header fields from the report text.
- **function**, line 860: `parse_manual_report(pdf_path: str) -> ManualLCMSReport` - Parse a manually integrated MassLynx PDF.
- **function**, line 127: `parse_method_short(method_path: str) -> str` - Extract a short method description from the full MassLynx method path.
- **function**, line 741: `parse_report(pdf_path: str, sample = None) -> LCMSReport` - Parse one LCMS report: MassLynx PDF, OpenLynx .rpt, Shimadzu .daml, Agilent report.txt, mzML / mzXML or Waters .raw.
- **function**, line 726: `parse_reports(path: str) -> List[LCMSReport]` - Parse a standard LCMS report file into a list of sample reports.
- **function**, line 666: `report_datetime(report) -> Optional[str]` - Acquisition time of a parsed report as ``YYYY-MM-DD HH:MM:SS``, or None when its format has none.
- **function**, line 660: `report_format(report) -> Optional[LcmsFormat]` - The registered format that produced ``report`` (an LCMSReport or an LCMSAnalysis).

## `analysis.openlynx_rpt`

- **function**, line 206: `count_rpt_samples(path: str) -> int` - Number of [SAMPLE] blocks in an .rpt file (cheap line scan).
- **function**, line 103: `decode_rpt(data: bytes) -> str` - Decode the bytes of an .rpt file (UTF-16 with BOM, UTF-8, else cp1252).
- **function**, line 193: `is_openlynx_rpt(path: str) -> bool` - True when *path* looks like an OpenLynx RPT export (content based).
- **function**, line 440: `parse_rpt(path: str) -> List[LCMSReport]` - Parse an OpenLynx .rpt file; returns one LCMSReport per [SAMPLE].
- **function**, line 432: `parse_rpt_text(text: str, filename: str = 'report.rpt') -> List[LCMSReport]` - Parse the text of an OpenLynx .rpt export into one report per sample.
- **function**, line 474: `report_datetime(report: LCMSReport) -> Optional[str]` - Acquisition time of an .rpt sample as 'YYYY-MM-DD HH:MM:SS'.
- **function**, line 450: `select_sample(reports: List[LCMSReport], sample) -> LCMSReport` - Pick one sample of a multi-sample export.

## `analysis.parse_analysis_file`

- **function**, line 49: `parse_analysis_file(pdf_path: str) -> Dict[str, Any]` - Detect and parse an LCMS report (PDF, .rpt, .daml, report.txt, mzML/mzXML, Waters .raw) or an NMR PDF.

## `analysis.shimadzu_daml`

- **function**, line 303: `is_shimadzu_daml(path: str) -> bool` - True when *path* is a regular ``.daml`` file starting with a ``<DAML`` tag.
- **function**, line 322: `parse_daml(path: str) -> LCMSReport` - Parse a Shimadzu LabSolutions ``.daml`` file into an ``LCMSReport``.
- **function**, line 329: `parse_daml_text(text: str, filename: str = '<memory>') -> LCMSReport` - Parse the XML text of a Shimadzu ``.daml`` report into an ``LCMSReport``.
- **function**, line 578: `report_datetime(report: LCMSReport) -> Optional[str]` - Acquisition timestamp of a Shimadzu .daml report as 'YYYY-MM-DD HH:MM:SS'.

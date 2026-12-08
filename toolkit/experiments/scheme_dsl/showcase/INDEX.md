# 🖼️ Reaction scheme examples

Compare thirty editable reaction schemes by layout. Each row includes the source, editable CDXML and a ChemDraw preview. Open the [YAML reference](../YAML_SYNTAX.md) or the [compact syntax reference](../COMPACT_SYNTAX.md) to change a scheme.

![Four reaction steps arranged over two rows, with the reagent drawn above the first arrow](08_wrap_repeat_4step.png)

[Open this two-row drawing](08_wrap_repeat_4step.cdxml) / [Read its YAML](08_wrap_repeat_4step.yaml)

## <a id="linear-layouts-single-step"></a>📐 Linear Layouts (single step)

| Example | Files |
| --- | --- |
| **01** / Buchwald coupling, above-arrow structure + equiv text | [YAML](01_buchwald_linear.yaml) / [CDXML](01_buchwald_linear.cdxml) / [PNG](01_buchwald_linear.png) |
| **02** / Suzuki coupling, above-arrow boronic acid | [YAML](02_suzuki_linear.yaml) / [CDXML](02_suzuki_linear.cdxml) / [PNG](02_suzuki_linear.png) |
| **03** / SNAr, text-only conditions (no above structure) | [YAML](03_snar_linear.yaml) / [CDXML](03_snar_linear.cdxml) / [PNG](03_snar_linear.png) |
| **04** / Amide coupling, above-arrow amine | [YAML](04_amide_coupling_linear.yaml) / [CDXML](04_amide_coupling_linear.cdxml) / [PNG](04_amide_coupling_linear.png) |
| **05** / Boc removal, simple 2-line conditions | [YAML](05_boc_deprotection_linear.yaml) / [CDXML](05_boc_deprotection_linear.cdxml) / [PNG](05_boc_deprotection_linear.png) |
| **22** / Reductive amination, above-arrow aldehyde | [YAML](22_reductive_amination.yaml) / [CDXML](22_reductive_amination.cdxml) / [PNG](22_reductive_amination.png) |
| **23** / Mitsunobu, above-arrow alcohol | [YAML](23_mitsunobu.yaml) / [CDXML](23_mitsunobu.cdxml) / [PNG](23_mitsunobu.png) |
| **24** / Grignard, text-only conditions | [YAML](24_grignard_addition.yaml) / [CDXML](24_grignard_addition.cdxml) / [PNG](24_grignard_addition.png) |
| **21** / Name resolution: `name: "morpholine"` using the reagent database | [YAML](21_name_resolution.yaml) / [CDXML](21_name_resolution.cdxml) / [PNG](21_name_resolution.png) |

## <a id="sequential-layouts-multi-step-single-row"></a>📐 Sequential Layouts (multi-step, single row)

| Example | Files |
| --- | --- |
| **06** / 2 steps, SNAr + Boc removal | [YAML](06_two_step_sequential.yaml) / [CDXML](06_two_step_sequential.cdxml) / [PNG](06_two_step_sequential.png) |
| **07** / 3 steps, Buchwald + NBS + Suzuki | [YAML](07_three_step_sequential.yaml) / [CDXML](07_three_step_sequential.cdxml) / [PNG](07_three_step_sequential.png) |
| **25** / 2 steps, above-arrow structures on BOTH steps | [YAML](25_two_step_with_above_structures.yaml) / [CDXML](25_two_step_with_above_structures.cdxml) / [PNG](25_two_step_with_above_structures.png) |
| **27** / 2 steps + run arrows (mass/yield below scheme) | [YAML](27_sequential_run_arrows_no_wrap.yaml) / [CDXML](27_sequential_run_arrows_no_wrap.cdxml) / [PNG](27_sequential_run_arrows_no_wrap.png) |

## <a id="wraprepeat-multi-row-lr-most-common-pattern"></a>📐 Wrap:Repeat (multi-row L→R, most common pattern)

| Example | Files |
| --- | --- |
| **08** / 4 steps in 2 rows (2+2), above-arrow structure | [YAML](08_wrap_repeat_4step.yaml) / [CDXML](08_wrap_repeat_4step.cdxml) / [PNG](08_wrap_repeat_4step.png) |
| **09** / 5 steps in 2 rows (3+2) | [YAML](09_wrap_repeat_5step.yaml) / [CDXML](09_wrap_repeat_5step.cdxml) / [PNG](09_wrap_repeat_5step.png) |
| **10** / 3 steps in 2 rows (2+1) + run arrows per step | [YAML](10_wrap_repeat_with_run_arrows.yaml) / [CDXML](10_wrap_repeat_with_run_arrows.cdxml) / [PNG](10_wrap_repeat_with_run_arrows.png) |
| **11** / 3 steps in 2 rows, last step is dashed (planned) | [YAML](11_wrap_repeat_with_dashed.yaml) / [CDXML](11_wrap_repeat_with_dashed.cdxml) / [PNG](11_wrap_repeat_with_dashed.png) |

## <a id="wrapserpentine-zigzag-lr--rl-thesispaper-style"></a>📐 Wrap:Serpentine (zigzag L→R / R→L, thesis/paper style)

| Example | Files |
| --- | --- |
| **12** / 5 steps: Row 1 L→R (3), vert arrow, Row 2 R→L (1) | [YAML](12_serpentine_5step.yaml) / [CDXML](12_serpentine_5step.cdxml) / [PNG](12_serpentine_5step.png) |
| **13** / 7 steps: Row 1 L→R, vert, Row 2 R→L, vert, Row 3 L→R | [YAML](13_serpentine_7step.yaml) / [CDXML](13_serpentine_7step.cdxml) / [PNG](13_serpentine_7step.png) |

## <a id="letter-conditions-thesis-style-a-b-c-keys"></a>⚗️ Letter Conditions (thesis-style a, b, c keys)

| Example | Files |
| --- | --- |
| **14** / 3-step sequential + condition key block below | [YAML](14_letter_conditions_3step.yaml) / [CDXML](14_letter_conditions_3step.cdxml) / [PNG](14_letter_conditions_3step.png) |
| **15** / 5-step serpentine + letter conditions + key block | [YAML](15_letter_conditions_serpentine.yaml) / [CDXML](15_letter_conditions_serpentine.cdxml) / [PNG](15_letter_conditions_serpentine.png) |

## <a id="arrow-styles"></a>📐 Arrow Styles

| Example | Files |
| --- | --- |
| **11** / Dashed arrow (planned step) | [YAML](11_wrap_repeat_with_dashed.yaml) / [CDXML](11_wrap_repeat_with_dashed.cdxml) / [PNG](11_wrap_repeat_with_dashed.png) |
| **16** / Failed arrow (bold X overlay) | [YAML](16_failed_arrow.yaml) / [CDXML](16_failed_arrow.cdxml) / [PNG](16_failed_arrow.png) |

## <a id="divergent-one-starting-material--multiple-products"></a>🧭 Divergent (one starting material → multiple products)

| Example | Files |
| --- | --- |
| **17** / 3 products (morpholine, piperidine, aniline), last one failed | [YAML](17_divergent_buchwald_sar.yaml) / [CDXML](17_divergent_buchwald_sar.cdxml) / [PNG](17_divergent_buchwald_sar.png) |
| **18** / 4 Suzuki products from same bromide | [YAML](18_divergent_4products.yaml) / [CDXML](18_divergent_4products.cdxml) / [PNG](18_divergent_4products.png) |
| **26** / 2 products: SNAr success + Buchwald failure | [YAML](26_divergent_success_vs_failure.yaml) / [CDXML](26_divergent_success_vs_failure.cdxml) / [PNG](26_divergent_success_vs_failure.png) |

## <a id="stacked-rows-independent-sub-schemes-with-section-labels"></a>📐 Stacked Rows (independent sub-schemes with section labels)

| Example | Files |
| --- | --- |
| **19** / 3 sections: same reaction, different conditions | [YAML](19_stacked_rows_comparison.yaml) / [CDXML](19_stacked_rows_comparison.cdxml) / [PNG](19_stacked_rows_comparison.png) |
| **20** / 3 sections: different scaffolds, section (iii) is 2-step | [YAML](20_stacked_rows_different_routes.yaml) / [CDXML](20_stacked_rows_different_routes.cdxml) / [PNG](20_stacked_rows_different_routes.png) |
| **28** / 2 sections with 2 steps each | [YAML](28_stacked_multi_step_sections.yaml) / [CDXML](28_stacked_multi_step_sections.cdxml) / [PNG](28_stacked_multi_step_sections.png) |

## <a id="compact-syntax"></a>🗂️ Compact Syntax

| Example | Files |
| --- | --- |
| **29** / Single-step via compact .txt format | [TXT](29_compact_syntax_linear.txt) / [CDXML](29_compact_syntax_linear.cdxml) / [PNG](29_compact_syntax_linear.png) |
| **30** / 3-step sequential via compact .txt format | [TXT](30_compact_syntax_multistep.txt) / [CDXML](30_compact_syntax_multistep.cdxml) / [PNG](30_compact_syntax_multistep.png) |

## <a id="what-to-look-for-during-visual-inspection"></a>✅ What to look for during visual inspection

- [ ] Structure orientations — do rings look normal or rotated oddly?
- [ ] Spacing — is there enough gap between structures, arrows, and text?
- [ ] Arrow lengths — do they accommodate the conditions text?
- [ ] Above-arrow structures — properly centered, equiv text visible?
- [ ] Text readability — font sizes, subscripts rendered?
- [ ] Multi-row alignment — rows lined up at left margin?
- [ ] Serpentine — R→L rows correctly mirrored?
- [ ] Vertical arrows — positioned at correct edge with conditions beside?
- [ ] Run arrows — aligned with parent step arrows?
- [ ] Dashed arrows — clearly distinguishable from solid?
- [ ] Failed X — visible and centered on arrow?
- [ ] Letter conditions — small italic letters visible on arrows?
- [ ] Condition key — legible text block below the scheme?
- [ ] Section labels — "(i)", "(ii)" visible at left margin?
- [ ] Compound labels — bold numbers below structures?
- [ ] Divergent branching — products vertically separated with clear arrows?

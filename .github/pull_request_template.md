## <a id="summary"></a>📊 Summary

<!-- What changes for someone using the Skill? Link the issue or a shareable example when relevant. -->

## <a id="validation"></a>✅ Validation

<!-- Mark the checks you ran. For a skipped check, give the reason and the environment you did verify. -->

- [ ] `python scripts/ci_local.py` passes, or each skipped stage is named with its reason
- [ ] Distribution passes with `python scripts/validate_distribution.py`
- [ ] Skill tests pass with `python skill/chemdraw/scripts/cdx.py py -m pytest skill/chemdraw/tests -q`
- [ ] Toolkit changes pass `python -m pytest -m "not network" -q` in `toolkit/`
- [ ] Focused tests cover new or changed behaviour
- [ ] Chemistry semantics were checked
- [ ] Native ChemDraw, ChemScript and Office results or skips are reported where applicable
- [ ] The diff is free of credentials, private chemistry, licensed binaries and generated caches

# Candidate Evidence, Publication Status, and Blocking Study

- **Development version** 2026.12.30. The 0.8.0 candidate remains unpublished.
- **Location:** `docs/manuscript/`; no sibling-template or top-level fallback.
- **Native full-suite epoch:** 2026-11-09, before the final precision refutation:
  1,084 passed, 12 skipped, combined coverage 92.37%. Original production hashes,
  skip reasons and real consumers are in `data/deep-audit-2026-11-09.json`.
  The later scorer correction has separate source-bound test/CLI/static proof in
  `data/annotation-precision-2026-11-09.json`; neither receipt proves future edits.
- **Blocking research criterion:** `docs/engineering-gates.yaml` `sync_accuracy` remains
  pending/unmet. The independently annotated ≥30-demo voiced corpus (≥10/mode)
  and measured result establishing both required medians ≤120 ms are absent.
  Supplied-annotation arithmetic and missing-data diagnostics now exist, but
  cannot verify independent measurements or replace that study. Engineering
  checks do not establish release/manuscript readiness; `docs/experiment-plan.yaml`
  remains prospective.
- **Identified media epoch:** the 2026-11-09 Kokoro `af_heart` 2160p candidate
  passed structural/content-presence and cue-window checks. Six montage samples,
  an additional opening-title sample and decoded audio signal were inspected;
  the encoded graphical abstract was checked explicitly. No listening/onset
  claim. This local/unpublished MP4 binds its recorded source/inputs, not future
  edits; see `data/showcase-2026-11-09.json`. Earlier media epochs stay preserved.

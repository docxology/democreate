# Examples

Demo JSON artifacts use schema **1.1**; the annotation example below uses its
separate format **1**. Background images are relative to the Demo file directory;
generators stage assets under sibling `assets/`. Do not replace those paths with
author-machine or sibling-project paths.

## Canonical package showcase

`make_showcase.py` writes `democreate_showcase.json` and copies committed figure
inputs into `examples/assets/`. Fifteen scenes demonstrate slides, illustrative
code views and terminal commands—not captured repository source, a website
capture or all SceneKinds. Code panels use `illustrative_*.py` labels rather than
impersonating current source files. Stat cards describe gates, not a test total.

The canonical render is **Kokoro `af_heart`, 2160p**, requiring the `tts` extra,
model/voice files and ffmpeg. Source-bound runs, exact inputs and limitations
are recorded in [`data/showcase-2026-11-09.json`](../data/showcase-2026-11-09.json);
this is engineering media proof, not listening or acoustic accuracy.

```bash
.venv/bin/python examples/make_showcase.py
democreate render examples/democreate_showcase.json -o output \
  --tts kokoro --voice af_heart --resolution 2160p \
  --author "Daniel Ari Friedman"
democreate verify output/video/demo.mp4 --width 3840 --height 2160
```

The earlier 155.6-second record is historical; a regenerated narration has its own
duration. PNG provenance payloads are unsigned consistency records, not signatures.

## Earlier introduction

Nine scenes introduce the architecture, spine, backends, clip timing, player and
CLI. Committed architecture/dashboard inputs are available under `assets/`.

```bash
.venv/bin/python examples/make_intro_demo.py
democreate build examples/democreate_intro.json -o output/intro
democreate render examples/democreate_intro.json -o output/intro --tts system --voice Samantha
```

System rendering requires a successful `say`/`espeak` probe plus ffmpeg. Default
`build` is silent; it is not evidence of a successful voiced render.

## Optional curated paper

The curated paper's PDF/source/figure outputs are external prerequisites, not
bundled inputs. Obtain the intended *Policy Entanglement* project explicitly:

```bash
.venv/bin/python examples/make_paper_showcase.py --paper-root /path/to/paper
democreate render examples/democreate_paper_showcase.json -o output/paper_showcase \
  --tts system --voice Daniel
```

The builder requires `output/pdf/actinf_policy_entanglement_lean_combined.pdf`,
`src/` and its named `output/figures/*.png` inputs. Before staging any bytes, it
resolves the PDF, figures and source tree and rejects links escaping the selected
`--paper-root` (including source descendants). The explicitly selected root is
the authority, even if it is itself a link. Missing inputs fail; there is no
fallback project. It never writes into the supplied project.
See [video recipes](../docs/videos.md) for curated versus template identities.

## Missing onset annotations: an executable negative control

`sync_annotations_missing.json` declares one intended event with no supplied media
or measurements. `democreate score-sync examples/sync_annotations_missing.json`
returns diagnostic JSON and exits **1**, with undefined medians rather than fake
zero errors. It is neither a Demo nor an empirical corpus. See
[annotation scoring](../docs/evaluation.md) for identities, nulls and eligibility.

## Moving FourCast demos

Use [the FourCast editing guide](../docs/fourcast.md) with
[`fourcast-browser.json`](fourcast-browser.json),
[`fourcast-edit.json`](fourcast-edit.json) and
[`fourcast-full.json`](fourcast-full.json). The JSON templates use local media
paths supplied through the CLI. The browser example opens a public test page.

[The nine-second panel exercise](../docs/narrated-edits.md) uses
[`fourcast-panels.json`](fourcast-panels.json) and a synthetic grid. Build it
locally to see caption-linked measurements and focus rings. The moving edit
recipes use version 1 independently of the Demo schema.

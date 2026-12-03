# Offline preview and manuscript reproduction

Use a clean checkout with the locked development dependencies. The package
works with Python 3.11.5 and later. The checkout defaults to Python 3.15, and
the local Template verification uses Python 3.14.

## Build a silent preview

From the project root, use an unused path under `output/`.

```bash
uv sync --locked
mkdir -p output/offline-smoke
uv run --locked democreate init output/offline-smoke/demo.json
uv run --locked democreate inspect output/offline-smoke/demo.json
uv run --locked democreate build output/offline-smoke/demo.json --tts silent -o output/offline-smoke/run-a
uv run --locked democreate build output/offline-smoke/demo.json --tts silent -o output/offline-smoke/run-b
cmp output/offline-smoke/run-a/manifests/render_manifest.json output/offline-smoke/run-b/manifests/render_manifest.json
```

The run writes silent WAVs, synthetic PNGs, captions, and a timed preview at
`web/player.html` within each run. This comparison binds the input, assets,
settings, and runtime used by both runs. See the [quickstart](quickstart.md)
for output navigation and [engineering gates](engineering-gates.yaml) for
receipt requirements. The independent voiced synchronization study remains open.

## Render the canonical manuscript

The authored paper and figures live under [`docs/manuscript/`](manuscript/README.md).
Set up a separate Template checkout using the
[pinned runtime guide](https://github.com/docxology/template/blob/87704feae0a4490ef7dad9c931d268e8c30273c2/docs/RUN_GUIDE.md).
Use matching Pandoc and pandoc-crossref versions and a XeLaTeX installation
with the packages declared in [the preamble](manuscript/preamble.md).

From the DemoCreate root, run the citation and figure checks and stage the
render inputs. This copies the retained PNGs byte for byte into
`output/figures/` and rewrites their paths in `output/manuscript/`.

```bash
uv run --locked python scripts/build_manuscript.py --stage-template
```

From the separate Template root:

```bash
git switch --detach 87704feae0a4490ef7dad9c931d268e8c30273c2
uv sync --locked
mkdir -p projects/working
ln -s /absolute/path/to/democreate projects/working/democreate
uv run --locked python scripts/pipeline/stage_03_render.py --project working/democreate --skip-manuscript-hydration
uv run --locked python scripts/pipeline/stage_04_validate.py --project working/democreate
```

A detached worktree at that slot also works. In DemoCreate, open
`output/pdf/democreate_combined.pdf` or `output/web/index.html`. When moving
the HTML reader, keep `output/web/` and `output/figures/` together as sibling
directories. Check `output/figures/figure_registry.json` and
`output/reports/validation_report.json` for the figure and validation records.

For a standalone PDF built directly from the authored tree, run
`uv run --locked python scripts/build_manuscript.py` from the DemoCreate root.
It writes `output/pdf/democreate_manuscript.pdf`.

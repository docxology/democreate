# AGENTS.md — DemoCreate

Operating rules for any agent working in this repository. This root file is the
canonical, project-wide contract. The detailed agent guidance lives in
[`docs/AGENTS.md`](docs/AGENTS.md), and **every subsystem directory** under
`src/democreate/` carries its own `AGENTS.md` (scope + backend map) and
`README.md` (what it does). Before touching a subsystem, read its local
`AGENTS.md` + `README.md` pair.

## What this package is

`democreate` generates previews and optional voiced videos from declarative
`Demo` content. Core output is silent WAVs, synthetic frames, captions and timed
HTML image navigation (not speech playback). Reproduction closes over authored
input, assets, config and runtime. See [README](README.md) and
[architecture](docs/architecture.md).

## Current state & where to look next (orientation ladder)

- **What this is:** the two sections below, plus [`README.md`](README.md).
- **Current status:** `tasks.yaml` (task/Gantt source of truth — statuses and
  dated evidence notes) and the `## [Unreleased]` section of
  [`CHANGELOG.md`](CHANGELOG.md). Do not trust memory or prose tables; check
  those two files.
- **What to do next:** [backlog](docs/backlog.md) — the backlog file (Minor/Medium/
  Major, one line + paths each). Add new findings there as entries; mark
  closed items `[x]` with a date rather than deleting them.
- **How to verify:** run `.venv/bin/python -m pytest -q` (full suite),
  `ruff check . && mypy src`, and `python -c "import democreate"` — details in
  "Verification before claiming done" below. Collect-only head-count:
  `.venv/bin/python -m pytest --collect-only -q | tail -1`.

## The non-negotiables

Keep secrets out of tracked files. Never force-push, move tags, bypass
failing gates, or hand-edit generated artifacts.

1. **Thin orchestrators.** `cli.py` and `pipeline.py` carry no business logic —
   each command and pipeline stage is a few calls into the subsystems and the
   spine. Domain logic belongs in a subsystem module.
2. **No mocking framework in tests.** Real temp files (`tmp_path`), real
   deterministic backends, real round-trips — no `unittest.mock`/`MagicMock`. The
   only sanctioned patching is `monkeypatch` to simulate an absent binary or force
   the core-only fallback path; never to fake a deterministic backend's output.
3. **≥90% coverage on the pure core.** Enforced by `fail_under = 90` in
   `pyproject.toml`. Heavy adapters are excluded with `# pragma: no cover`.
4. **Deterministic defaults.** Fixed input, assets, configuration and runtime
   (including Pillow/FreeType) yield stable core output: no RNG, wall-clock,
   network or host-font selection. Fonts use Pillow's bundled
   `ImageFont.load_default(size=...)`; do not claim cross-build byte identity.
5. **Never import a heavy/optional dependency at module top level.** Heavy deps
   (`kokoro`, `chatterbox`, `whisper`, `mss`, `playwright`, `manim`, `moviepy`,
   `pynput`, `pyautogui`, `tree_sitter`, `numpy`, `soundfile`) are imported
   lazily inside the function that needs them, gated by
   `importlib.util.find_spec`. The package must `import democreate` cleanly on
   core deps alone.

## Backend contract

- Invoking a real backend without its dependency raises
  `BackendUnavailableError(backend, extra=...)`, carrying the pyproject extra so
  the message tells the user exactly what to install. Verify in the constructor so
  the failure is early.
- Real-backend / heavy code paths carry `# pragma: no cover`.

## Code style (matches the spine)

- `from __future__ import annotations` atop every module.
- Full type hints + Google-style docstrings on every public symbol; module
  docstrings everywhere; `__all__` per module.
- `pathlib.Path` only; never hardcode machine paths — route output through a
  `Workspace`. No bare `except`; chain with `from`.
- ruff-clean at line length 88; mypy-clean.
- Import the spine value types from `..schema` / `..media`; never copy or
  redefine `Demo`, `Scene`, `Chunk`, `Action`, `ActionType`, `SceneKind`,
  `WordTimestamp`, `AudioClip`, `FrameState`.

## Scope discipline

- The spine (`schema.py`, `media.py`, `errors.py`, `project_paths.py`,
  `_logging.py`) is load-bearing for every subsystem. Change it only when the
  contract must evolve; bump `SCHEMA_VERSION` if the on-disk representation
  changes.
- This is a Python package: run tooling through the project venv. Use
  `.venv/bin/python -m pytest …` — a bare `python` may be a shim that fakes a
  green suite.
- Run subsystem tests scoped (`-q`, no `--cov`) to avoid `.coverage` races with
  parallel agents; run the full coverage gate as a final step.
- **Tests mirror the source tree:** a subsystem `src/democreate/<x>/` is tested by
  `tests/<x>/test_*.py`; root spine modules (`schema`, `pipeline`, `portfolio`, …)
  by `tests/test_<x>.py`; integration/meta tests stay at the `tests/` root. Scope a
  subsystem run with `tests/<x>/`. See [`docs/testing_philosophy.md`](docs/testing_philosophy.md).

## Verification before claiming done

- `ruff check` clean, `mypy` clean.
- `.venv/bin/python -m pytest -q` green.
- `.venv/bin/python -m pytest --cov` reports ≥90% on the core.
- The package imports with only core deps: `python -c "import democreate"`.

**Subsystem test ownership.** A subsystem `src/democreate/<x>/` is owned by
its matching `tests/<x>/test_*.py` files; changes to a subsystem must
scope the run to `tests/<x>/`. Do not import `democreate` (or anything
that triggers registration) at the top level of a subsystem test file
unless the test explicitly needs the live registry. This keeps each
subsystem test suite fast, side-effect tolerant, and runnable in
isolation under `--import-mode=importlib` (configured in
`pyproject.toml`). See
[`docs/testing_philosophy.md`](docs/testing_philosophy.md).

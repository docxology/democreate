"""Typer adapters for composing and recording moving-picture demos."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from .errors import DemoCreateError
from .export.edit import render_edit, verify_edit

__all__: list[str] = []

edit_app = typer.Typer(no_args_is_help=True, help="Record and edit moving demos.")


@edit_app.command("render")
def _render(
    recipe: Path,
    output: Path = typer.Option(..., help="New directory for the verified master and sidecars"),
    desk: Path | None = typer.Option(None, help="Desk capture or Playwright viewport WebM"),
    program: Path | None = typer.Option(None, help="Synchronized Program capture"),
    lesson: Path | None = typer.Option(None, help="FourCast lesson pack directory"),
    agenda: Path | None = typer.Option(None, help="Original public agenda JSON for the pack"),
    narration: Path | None = typer.Option(None, help="Output-timeline narration WAV"),
    captions: Path | None = typer.Option(None, help="Output-timeline VTT or SRT"),
    preset: str = typer.Option("veryfast", help="libx264 preset"),
) -> None:
    """Render a millisecond edit list to an MP4 with chapters and captions."""
    try:
        report = render_edit(
            recipe, output, desk=desk, program=program, lesson=lesson, agenda=agenda,
            narration=narration, captions=captions, preset=preset,
        )
    except DemoCreateError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(json.dumps(report, ensure_ascii=False, indent=2))


@edit_app.command("verify")
def _verify(
    output: Path,
    recipe: Path | None = typer.Option(None, help="Original edit JSON to compare with the report"),
    lesson: Path | None = typer.Option(None, help="FourCast pack used by the edit"),
    agenda: Path | None = typer.Option(None, help="Matching public agenda JSON for the pack"),
    captions: Path | None = typer.Option(None, help="Original external VTT or SRT used with the recipe"),
) -> None:
    """Verify a delivery and optionally compare it with the original inputs."""
    try:
        report = verify_edit(output, recipe=recipe, lesson=lesson, agenda=agenda, captions=captions)
    except DemoCreateError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(json.dumps(report, ensure_ascii=False, indent=2))


@edit_app.command("record")
def _record(
    recipe: Path,
    output: Path = typer.Option(..., help="New directory for the viewport and redacted events"),
) -> None:
    """Record a Playwright viewport while executing and asserting a recipe."""
    from .capture.recording import record_viewport

    try:
        report = record_viewport(recipe, output)
    except DemoCreateError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(json.dumps(report, ensure_ascii=False, indent=2))

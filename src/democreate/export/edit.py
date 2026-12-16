"""Compose and verify synchronized public demo footage."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from PIL import Image

from ..errors import RenderError
from ._edit_recipe import (
    _PACK_FILES,
    Source,
    _digest,
    _integer,
    _load_edit,
    _load_lesson,
    _object,
    _ordered,
    _read_captions,
    _read_json,
    _subtitles,
    _text,
    _timeline,
)
from ._edit_render import _assemble, _encode_cut, _probe, _profile, _quality

__all__ = ["render_edit", "verify_edit"]

_DELIVERY = ("video.mp4", "poster.jpg", "captions.vtt", "captions.srt", "transcript.txt")
_PRESETS = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow")


def _file_versions(paths: list[Path]) -> list[tuple[int, ...]]:
    versions: list[tuple[int, ...]] = []
    for path in paths:
        stat = path.stat()
        versions.append((stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    return versions


def render_edit(
    recipe: Path, output: Path, *, desk: Path | None = None, program: Path | None = None,
    lesson: Path | None = None, agenda: Path | None = None, narration: Path | None = None,
    captions: Path | None = None, preset: str = "veryfast",
) -> dict[str, Any]:  # pragma: no cover - native
    """Render a v1 edit recipe into a new verified MP4 and sidecar directory.

    Args:
        recipe: JSON edit list with millisecond source intervals.
        output: Fresh directory to publish on success.
        desk: Optional Desk capture or Playwright WebM.
        program: Optional synchronized Program capture.
        lesson: Optional flat FourCast pack directory.
        agenda: Original FourCast agenda JSON for the pack.
        narration: Optional output-timeline WAV, with per-recipe delay.
        captions: Optional output-timeline VTT or SRT in place of inline cues.
        preset: libx264 preset for individual cuts.

    Returns:
        JSON-serializable delivery report using output-relative asset names.
    """
    try:
        if output.exists() or output.is_symlink():
            raise ValueError("output directory already exists")
        if preset not in _PRESETS:
            raise ValueError(f"preset must be one of {', '.join(_PRESETS)}")
        if (lesson is None) != (agenda is None):
            raise ValueError("pass both --lesson and --agenda")
        paths = [recipe, *(p for p in (desk, program, lesson, agenda, narration, captions) if p is not None)]
        if lesson is not None:
            paths.extend(lesson / name for name in sorted(_PACK_FILES))
        source_versions = _file_versions(paths)
        edit = _load_edit(recipe)
        pack = _load_lesson(lesson, agenda) if lesson is not None and agenda is not None else None
        if captions is not None and edit.captions:
            raise ValueError("choose inline captions or --captions")
        if captions is not None and captions.suffix.lower() not in (".vtt", ".srt"):
            raise ValueError("--captions requires VTT or SRT")
        authored = _ordered(_read_captions(captions), edit.duration) if captions else edit.captions
        cues, chapters = _timeline(edit, pack, authored)
        source_paths: dict[Source, Path | None] = {
            "desk": desk, "program": program, "lesson": pack.path if pack else None,
        }
        wanted: set[Source] = set()
        for cut in edit.clips:
            wanted.add(cut.source)
            if cut.audio:
                wanted.add(cut.audio)
            if cut.inset:
                wanted.add("program")
            if cut.source == "lesson" and pack and cut.end > pack.duration:
                raise ValueError("lesson cut exceeds the pack duration_ms")
        inputs = {}
        for name in sorted(wanted):
            source_path = source_paths[name]
            if source_path is None:
                raise ValueError(f"edit requires --{name} media")
            inputs[name] = _probe(source_path)
        if pack and "lesson" in inputs:
            media = inputs["lesson"]
            if not _profile(media) or abs(media.length(media.video) * 1000 - pack.duration) > 40:
                raise ValueError("lesson.mp4 profile or duration differs from the pack contract")
        voice = _probe(narration, "wav") if narration is not None else None
        if voice and (not voice.audio or voice.duration * 1000 + edit.narration_delay > edit.duration + 34):
            raise ValueError("narration WAV exceeds the edit or contains no audio stream")
        expect_audio = voice is not None or any(cut.audio is not None for cut in edit.clips)
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".democreate-edit-", dir=output.parent) as work:
            root = Path(work)
            stage = root / "delivery"
            stage.mkdir()
            for index, cut in enumerate(edit.clips):
                _encode_cut(cut, edit.offsets, inputs, root, f"cut-{index:04}", preset)
            (stage / "captions.vtt").write_text(_subtitles(cues, vtt=True), encoding="utf-8")
            (stage / "captions.srt").write_text(_subtitles(cues, vtt=False), encoding="utf-8")
            (stage / "transcript.txt").write_text(
                "".join(f"{cue.text}\n\n" for cue in cues), encoding="utf-8",
            )
            _assemble(root, stage, edit, chapters, voice, bool(cues))
            report = {
                "version": 1, "title": edit.title, "duration_ms": edit.duration,
                "frames": edit.frames, "expects_audio": expect_audio,
                "captions": len(cues),
                "chapters": [{"start_ms": time, "title": title} for time, title in chapters.items()],
                "lesson": {"bundle": pack.bundle, "agenda_sha256": pack.agenda_sha256,
                           "segment": pack.segment, "credits": list(pack.credits),
                           "rights": pack.rights} if pack else None,
                "cuts": [
                    {"source": cut.source, "source_start_ms": cut.at(cut.source, edit.offsets),
                     "source_end_ms": cut.at(cut.source, edit.offsets) + cut.end - cut.start,
                     "first_frame": cut.first_frame, "frames": cut.frames}
                    for cut in edit.clips
                ],
                "sha256": {name: _digest(stage / name) for name in _DELIVERY},
            }
            report["quality"] = _verify_assets(stage, report)
            if _file_versions(paths) != source_versions:
                raise ValueError("edit inputs changed while rendering")
            (stage / "report.json").write_text(
                json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
            )
            if output.exists() or output.is_symlink():
                raise ValueError("output directory already exists")
            stage.rename(output)
            return report
    except (OSError, ValueError) as exc:
        raise RenderError(str(exc)) from exc


def _verify_assets(output: Path, report: dict[str, Any]) -> dict[str, Any]:
    _integer(report.get("version"), "report version", 1, 1)
    frames = _integer(report.get("frames"), "frames", 1)
    duration = _integer(report.get("duration_ms"), "duration_ms", 1)
    if abs(duration - frames * 1000 / 30) > 0.5:
        raise ValueError("report duration differs from its frame count")
    audio = report.get("expects_audio")
    if type(audio) is not bool:
        raise ValueError("report expects_audio must be a boolean")
    hashes = _object(report.get("sha256"), " ".join(_DELIVERY))
    for name in _DELIVERY:
        file = output / name
        if file.is_symlink() or not file.is_file() or hashes[name] != _digest(file):
            raise ValueError(f"delivery SHA-256 mismatch: {name}")
    expected = _integer(report.get("captions"), "caption count", 0, 20_000)
    vtt = _ordered(_read_captions(output / "captions.vtt"), duration)
    srt = _ordered(_read_captions(output / "captions.srt"), duration)
    transcript = "".join(f"{cue.text}\n\n" for cue in vtt)
    if len(vtt) != expected or vtt != srt or transcript != (output / "transcript.txt").read_text(encoding="utf-8"):
        raise ValueError("delivery captions and transcript differ")
    with Image.open(output / "poster.jpg") as poster:
        if poster.format != "JPEG" or poster.size != (1920, 1080):
            raise ValueError("delivery poster must be a 1920 × 1080 JPEG")
        poster.verify()
    chapters = report.get("chapters")
    if not isinstance(chapters, list):
        raise ValueError("report chapters must be a list")
    for item in chapters:
        chapter = _object(item, "start_ms title")
        _integer(chapter["start_ms"], "chapter start_ms", 0, duration - 1)
        _text(chapter["title"], "chapter title", 500)
    return _quality(output / "video.mp4", frames, expect_audio=audio, chapters=chapters)


def verify_edit(output: Path) -> dict[str, Any]:
    """Recheck an edit delivery's SHA-256 hashes, sidecars and encoded media.

    Args:
        output: Delivery directory containing the generated report and assets.

    Returns:
        JSON-serializable measurements from the current media.
    """
    try:
        report = _read_json(output / "report.json")
        return _verify_assets(output, report)
    except (OSError, ValueError) as exc:
        raise RenderError(str(exc)) from exc

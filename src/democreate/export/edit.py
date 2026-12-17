"""Compose and verify synchronized public demo footage."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from PIL import Image

from ..errors import RenderError
from ._edit_panel import _Panel, _plan_panels
from ._edit_recipe import (
    _PACK_FILES,
    _SHA,
    _TRACK_NAMES,
    Source,
    _Caption,
    _digest,
    _Edit,
    _integer,
    _Lesson,
    _load_edit,
    _load_lesson,
    _metadata,
    _object,
    _ordered,
    _read_captions,
    _read_json,
    _subtitles,
    _text,
    _timeline,
)
from ._edit_render import (
    _assemble,
    _check_window,
    _encode_cut,
    _Input,
    _probe,
    _profile,
    _quality,
)

__all__ = ["render_edit", "verify_edit"]

_DELIVERY = ("video.mp4", "poster.jpg", "captions.vtt", "captions.srt", "transcript.txt")
_PRESETS = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow")


def _file_versions(paths: list[Path]) -> list[tuple[int, ...]]:
    versions: list[tuple[int, ...]] = []
    for path in paths:
        stat = path.stat()
        versions.append((stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    return versions


def _inputs(
    recipe: Path | None, lesson: Path | None, agenda: Path | None, captions: Path | None,
) -> list[Path]:
    if (lesson is None) != (agenda is None):
        raise ValueError("pass both --lesson and --agenda")
    if captions is not None and recipe is None:
        raise ValueError("--captions requires --recipe")
    files = [p for p in (recipe, agenda, captions) if p is not None]
    if lesson is not None:
        if not lesson.is_dir():
            raise ValueError("--lesson must name a pack directory")
        files.extend(lesson / name for name in sorted(_PACK_FILES))
    if any(not p.is_file() for p in files):
        raise ValueError("missing or non-regular edit input")
    return [*files, lesson] if lesson is not None else files


def _input_hashes(
    recipe: Path | None, pack: _Lesson | None, captions: Path | None,
) -> dict[str, str]:
    hashes = {"recipe": _digest(recipe)} if recipe is not None else {}
    if pack is not None:
        hashes["lesson.json"] = _digest(pack.path.with_name("lesson.json"))
        hashes["lesson.mp4"] = pack.video_sha256
    if captions is not None:
        hashes["captions"] = _digest(captions)
    return hashes


def _lesson_identity(pack: _Lesson) -> dict[str, Any]:
    return {
        "bundle": pack.bundle, "agenda_sha256": pack.agenda_sha256,
        "segment": pack.segment, "credits": list(pack.credits), "rights": pack.rights,
    }


def _lesson_media(pack: _Lesson, edit: _Edit | None) -> _Input:
    media = _probe(pack.path, stage="lesson probe")
    if not _profile(media) or abs(media.length(media.video) * 1000 - pack.duration) > 40:
        raise ValueError("lesson.mp4 profile or duration differs from the pack contract")
    if edit is not None:
        for cut in edit.clips:
            if cut.source == "lesson":
                _check_window(media, media.video, "lesson", cut.start, cut.end - cut.start)
                if cut.audio == "lesson":
                    _check_window(media, media.audio, "lesson", cut.start, cut.end - cut.start)
    return media


def _resolve(
    edit: _Edit, pack: _Lesson | None, captions: Path | None,
) -> tuple[tuple[_Caption, ...], dict[int, str]]:
    if captions is not None and edit.captions:
        raise ValueError("choose inline captions or --captions")
    if captions is not None and captions.suffix.lower() not in (".vtt", ".srt"):
        raise ValueError("--captions requires VTT or SRT")
    for cut in edit.clips:
        if cut.source == "lesson":
            if pack is None:
                raise ValueError("lesson cuts require --lesson and --agenda")
            if cut.end > pack.duration:
                raise ValueError("lesson cut exceeds the pack duration_ms")
        for source in (cut.source, cut.audio, "program" if cut.inset else None):
            if source is not None and cut.at(source, edit.offsets) < 0:
                raise ValueError("cut precedes the start of its recording")
    authored = _ordered(_read_captions(captions), edit.duration) if captions else edit.captions
    return _timeline(edit, pack, authored)


def _edit_fields(
    edit: _Edit, chapters: dict[int, str], panels: dict[int, _Panel],
) -> dict[str, Any]:
    return {
        **({"audio_tracks": list(_TRACK_NAMES)} if edit.stems else {}),
        **({"metadata": edit.metadata} if edit.metadata else {}),
        **({"panels": [asdict(panel) for panel in panels.values()]} if panels else {}),
        "title": edit.title, "duration_ms": edit.duration, "frames": edit.frames,
        "chapters": [{"start_ms": time, "title": title} for time, title in chapters.items()],
        "cuts": [
            {"source": cut.source, "source_start_ms": cut.at(cut.source, edit.offsets),
             "source_end_ms": cut.at(cut.source, edit.offsets) + cut.end - cut.start,
             "first_frame": cut.first_frame, "frames": cut.frames}
            for cut in edit.clips
        ],
    }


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
        paths = _inputs(recipe, lesson, agenda, captions)
        paths.extend(p for p in (desk, program, narration) if p is not None)
        source_versions = _file_versions(paths)
        edit = _load_edit(recipe)
        pack = _load_lesson(lesson, agenda) if lesson is not None and agenda is not None else None
        cues, chapters = _resolve(edit, pack, captions)
        panels = _plan_panels(edit, cues)
        if edit.stems and narration is None:
            raise ValueError("stems requires --narration")
        source_paths: dict[Source, Path | None] = {"desk": desk, "program": program}
        wanted: set[Source] = set()
        for cut in edit.clips:
            wanted.add(cut.source)
            if cut.audio:
                wanted.add(cut.audio)
            if cut.inset:
                wanted.add("program")
        inputs: dict[Source, _Input] = {}
        if pack is not None:
            # A Program-only edit may still credit a supplied pack.
            inputs["lesson"] = _lesson_media(pack, edit)
        for name in sorted(wanted):
            if name in inputs:
                continue
            source_path = source_paths[name]
            if source_path is None:
                raise ValueError(f"edit requires --{name} media")
            inputs[name] = _probe(source_path)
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
                _encode_cut(
                    cut, edit.offsets, inputs, root, f"cut-{index:04}", preset,
                    panels.get(cut.first_frame),
                )
            (stage / "captions.vtt").write_text(_subtitles(cues, vtt=True), encoding="utf-8")
            (stage / "captions.srt").write_text(_subtitles(cues, vtt=False), encoding="utf-8")
            (stage / "transcript.txt").write_text(
                "".join(f"{cue.text}\n\n" for cue in cues), encoding="utf-8",
            )
            _assemble(root, stage, edit, chapters, voice, bool(cues))
            report = {
                "version": 1, **_edit_fields(edit, chapters, panels), "expects_audio": expect_audio,
                "captions": len(cues),
                "lesson": _lesson_identity(pack) if pack else None,
                "input_sha256": _input_hashes(recipe, pack, captions),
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


def _verify_assets(
    output: Path, report: dict[str, Any], *,
    cues: tuple[_Caption, ...] | None = None, partial: bool = False,
) -> dict[str, Any]:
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
    srt = _ordered(_read_captions(output / "captions.srt"), duration)
    try:
        decoded_vtt = _ordered(_read_captions(output / "captions.vtt"), duration)
    except ValueError:
        if "input_sha256" in report:
            raise
        decoded_vtt = None
    if decoded_vtt is None or (decoded_vtt != srt and "input_sha256" not in report):
        # Older edits copied literal text to both files. Keep that interpretation
        # only when the complete literal track agrees with the SRT and transcript.
        vtt = _ordered(_read_captions(output / "captions.vtt", literal_vtt=True), duration)
    else:
        vtt = decoded_vtt
    transcript = "".join(f"{cue.text}\n\n" for cue in vtt)
    if len(vtt) != expected or vtt != srt or transcript != (output / "transcript.txt").read_text(encoding="utf-8"):
        raise ValueError("delivery captions and transcript differ")
    if cues is not None:
        # Historical reports cannot tell us which host cues came from an
        # external caption file. Still require every remapped lesson cue.
        matches = set(cues).issubset(vtt) if partial else cues == vtt
        if not matches and cues != decoded_vtt:
            raise ValueError("delivery captions differ from the edit timeline")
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
    tags = _metadata(report.get("metadata", {}))
    if tags:
        tags["title"] = _text(report.get("title"), "title")
    stems = "audio_tracks" in report
    if stems:
        _agree(report, "audio_tracks", list(_TRACK_NAMES))
        _agree(report, "expects_audio", True)
    return _quality(
        output / "video.mp4", frames, expect_audio=audio, chapters=chapters,
        tags=tags, stems=stems,
    )


def _agree(report: dict[str, Any], field: str, expected: Any) -> None:
    # JSON booleans and floats must not compare equal to frame or row numbers.
    if json.dumps(report.get(field), sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError(f"report {field} differs from the supplied inputs")


def _verify_inputs(
    report: dict[str, Any], recipe: Path | None, lesson: Path | None,
    agenda: Path | None, captions: Path | None,
) -> tuple[dict[str, str], tuple[_Caption, ...] | None, bool]:
    pack = _load_lesson(lesson, agenda) if lesson is not None and agenda is not None else None
    edit = _load_edit(recipe) if recipe is not None else None
    hashes = None
    if "input_sha256" in report:
        hashes = _object(report["input_sha256"], "recipe", "lesson.mp4 lesson.json captions")
        if any(not isinstance(v, str) or not _SHA.fullmatch(v) for v in hashes.values()):
            raise ValueError("invalid input SHA-256")
        if ("lesson.json" in hashes) != ("lesson.mp4" in hashes) or (
            ("lesson.mp4" in hashes) != (report.get("lesson") is not None)
        ):
            raise ValueError("report lesson and input hashes disagree")
        for key, value in _input_hashes(recipe, pack, captions).items():
            if hashes.get(key) != value:
                raise ValueError(f"input SHA-256 mismatch: {key}")
    proof: dict[str, str] = {}
    if pack is not None:
        _agree(report, "lesson", _lesson_identity(pack))
        proof["lesson"] = "identity_and_sha256" if hashes else "identity"
    cues = None
    partial = False
    if edit is not None:
        cues, chapters = _resolve(edit, pack, captions)
        panels = _plan_panels(edit, cues)
        fields = _edit_fields(edit, chapters, panels)
        for key in ("metadata", "panels", "audio_tracks"):
            if key in report and key not in fields:
                raise ValueError(f"unexpected report {key}")
        for key, value in fields.items():
            _agree(report, key, value)
        if any(cut.audio is not None for cut in edit.clips):
            _agree(report, "expects_audio", True)
        proof["recipe"] = "timeline_and_sha256" if hashes else "timeline"
        partial = (not edit.captions and captions is None
                   and (hashes is None or "captions" in hashes))
        if partial:
            proof["captions"] = "lesson_cues_only" if cues else "sidecars_only"
        else:
            proof["captions"] = "timeline_and_sha256" if hashes and captions else "timeline"
    if pack is not None:
        _lesson_media(pack, edit)
    return proof, cues, partial


def verify_edit(
    output: Path, *, recipe: Path | None = None, lesson: Path | None = None,
    agenda: Path | None = None, captions: Path | None = None,
) -> dict[str, Any]:
    """Recheck a delivery and optionally compare the original edit and lesson inputs.

    Args:
        output: Delivery directory containing the generated report and assets.
        recipe: Original edit JSON. Lesson cuts require the pack and agenda.
        lesson: Original FourCast lesson pack, paired with the agenda.
        agenda: Original public agenda JSON, paired with the lesson.
        captions: Original external VTT or SRT, paired with the recipe.

    Returns:
        Media measurements and, when inputs are supplied, the provenance
        checks performed. Historical reports allow semantic comparisons only.
    """
    try:
        paths = _inputs(recipe, lesson, agenda, captions)
        if not paths:
            return _verify_assets(output, _read_json(output / "report.json"))
        paths.extend(output / name for name in ("report.json", *_DELIVERY))
        versions = _file_versions(paths)
        report = _read_json(output / "report.json")
        proof, cues, partial = _verify_inputs(report, recipe, lesson, agenda, captions)
        quality = _verify_assets(output, report, cues=cues, partial=partial)
        if versions != _file_versions(paths):
            raise ValueError("inputs or delivery changed during verification")
        return {**quality, "provenance": proof}
    except OSError as exc:
        raise RenderError("cannot read an edit input or delivery file") from exc
    except (ValueError, RecursionError) as exc:
        raise RenderError(str(exc)) from exc

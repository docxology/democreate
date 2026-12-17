"""Pure timeline parsing and FourCast lesson pack ingestion."""

from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

from ..assembly.captions import _fmt_ts

__all__: list[str] = []

Source = Literal["desk", "program", "lesson"]
_SOURCES = ("desk", "program", "lesson")
_TRACK_NAMES = ("Narrated mix", "Source audio", "Narration only")
_FPS = 30
_LIMIT_MS = 21_600_000
_CLOCK = r"(?:[0-9]{2,}:)?[0-5][0-9]:[0-5][0-9][.,][0-9]{3}"
_TIMING = re.compile(rf"({_CLOCK})[ \t]+-->[ \t]+({_CLOCK})(?:[ \t]+.*)?")
_SHA = re.compile(r"[0-9a-f]{64}")
_ENTITY = re.compile(r"&(?:amp|lt|gt|quot|apos|nbsp|#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6});")
_ASSETS = {"lesson.mp4", "poster.jpg", "captions.vtt", "captions.srt", "transcript.txt"}
_PACK_FILES = _ASSETS | {"lesson.json"}


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _read_json(path: Path) -> dict[str, Any]:
    return _object(json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique))


def _object(
    value: Any, required: str = "", optional: str = "",
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    if required and (set(required.split()) - value.keys()):
        raise ValueError(f"required keys: {required}")
    if required or optional:
        unknown = value.keys() - set((required + " " + optional).split())
        if unknown:
            raise ValueError(f"unknown keys: {', '.join(sorted(unknown))}")
    return value


def _integer(value: Any, name: str, low: int = 0, high: int = _LIMIT_MS) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in [{low}, {high}]")
    return value


def _text(value: Any, name: str, size: int = 140, *, multiline: bool = False) -> str:
    if (
        not isinstance(value, str) or not value.strip() or len(value) > size
        or any(not char.isprintable() and not (multiline and char == "\n")
               for char in value)
    ):
        raise ValueError(f"{name} must contain 1 to {size} printable characters")
    result = value.strip()
    if multiline:
        if any(not line.strip() for line in result.splitlines()) or "-->" in result:
            raise ValueError(f"{name} contains an empty line or timing separator")
    return result


def _list(value: Any, name: str, maximum: int) -> list[Any]:
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError(f"{name} must be a list with at most {maximum} items")
    return value


def _frame(ms: int) -> int:
    return (ms * _FPS + 500) // 1000


def _ms(frame: int) -> int:
    return (frame * 1000 + _FPS // 2) // _FPS


@dataclass(frozen=True)
class _Caption:
    start: int
    end: int
    text: str


def _ordered(cues: list[_Caption], length: int) -> tuple[_Caption, ...]:
    end = 0
    for cue in cues:
        if not end <= cue.start < cue.end <= length:
            raise ValueError("caption intervals must be ordered, disjoint and in range")
        end = cue.end
    return tuple(cues)


def _clock_ms(value: str) -> int:
    clock, millis = re.split(r"[.,]", value)
    total = 0
    for unit in clock.split(":"):
        total = total * 60 + int(unit)
    return total * 1000 + int(millis)


def _read_captions(path: Path, *, literal_vtt: bool = False) -> list[_Caption]:
    blocks = re.split(r"\n[ \t]*\n", path.read_text(encoding="utf-8-sig").strip())
    vtt = path.suffix.lower() == ".vtt"
    if vtt:
        if not re.fullmatch(r"WEBVTT(?:[ \t].*)?", blocks[0].split("\n", 1)[0]):
            raise ValueError("WebVTT captions need a WEBVTT header")
        blocks = blocks[1:]
    cues: list[_Caption] = []
    for block in blocks:
        if not block or re.match(r"NOTE(?:[ \t\n]|$)", block):
            continue
        lines = block.splitlines()
        timing = next(
            ((index, m) for index, line in enumerate(lines[:2])
             if (m := _TIMING.fullmatch(line.strip()))),
            None,
        )
        if timing is None:
            raise ValueError("caption block needs a valid cue interval")
        index, match = timing
        payload = "\n".join(lines[index + 1:])
        if vtt and not literal_vtt:
            # Decode complete entities once. Leave literal ampersands in names
            # and partial entity prefixes alone.
            payload = _ENTITY.sub(lambda m: html.unescape(m[0]), payload)
        cues.append(_Caption(
            _clock_ms(match[1]), _clock_ms(match[2]),
            _text(payload, "caption", 3000, multiline=True),
        ))
    return cues


def _subtitles(cues: tuple[_Caption, ...], *, vtt: bool) -> str:
    sep = "." if vtt else ","
    blocks = ["WEBVTT"] if vtt else []
    for index, cue in enumerate(cues, start=1):
        timing = f"{_fmt_ts(cue.start, sep=sep)} --> {_fmt_ts(cue.end, sep=sep)}"
        payload = html.escape(cue.text, quote=False) if vtt else cue.text
        blocks.append(f"{timing}\n{payload}" if vtt else f"{index}\n{timing}\n{payload}")
    return "\n\n".join(blocks) + ("\n" if blocks else "") + ("\n" if vtt else "")


def _source(value: Any) -> Source:
    if value not in _SOURCES:
        raise ValueError("source must be desk, program or lesson")
    return cast(Source, value)


@dataclass(frozen=True)
class _Emphasis:
    x: int
    y: int
    zoom: int
    cursor: bool
    callout: str
    start: int
    end: int


def _emphasis(value: Any, duration: int) -> _Emphasis:
    item = _object(value, "x y", "zoom cursor callout start_ms end_ms")
    start = _integer(item.get("start_ms", 0), "emphasis start_ms", 0, duration - 1)
    end = _integer(item.get("end_ms", duration), "emphasis end_ms", start + 1, duration)
    cursor = item.get("cursor", True)
    if type(cursor) is not bool:
        raise ValueError("cursor must be a boolean")
    return _Emphasis(
        _integer(item["x"], "x", 0, 1000), _integer(item["y"], "y", 0, 1000),
        _integer(item.get("zoom", 100), "zoom", 100, 250), cursor,
        _text(item["callout"], "callout", 80) if "callout" in item else "",
        start, end,
    )


@dataclass(frozen=True)
class _Clip:
    source: Source
    start: int
    end: int
    first_frame: int
    frames: int
    capture_start: int
    inset: bool
    audio: Source | None
    chapter: str
    card_ms: int
    emphasis: _Emphasis | None
    panel: dict[str, Any] | None

    def at(self, source: Source, offsets: dict[Source, int]) -> int:
        """Get input time zero relative to this cut."""
        return self.start if source == "lesson" else self.capture_start + offsets[source]


def _clip(value: Any, elapsed: int) -> _Clip:
    item = _object(
        value, "source start_ms end_ms",
        "capture_start_ms inset audio chapter card_ms emphasis panel",
    )
    source = _source(item["source"])
    start = _integer(item["start_ms"], "start_ms")
    end = _integer(item["end_ms"], "end_ms", start + 34)
    frames = _frame(elapsed + end - start) - _frame(elapsed)
    inset = item.get("inset")
    if inset is not None and (inset != "program" or source == "program"):
        raise ValueError("inset must be program over desk or lesson")
    raw_audio = item.get("audio", "mute" if source == "desk" else source)
    audio = None if raw_audio == "mute" else _source(raw_audio)
    if audio == "lesson" and source != "lesson":
        raise ValueError("lesson audio requires a lesson picture")
    simultaneous = inset == "program" or audio in ("desk", "program")
    capture_start = start
    if source == "lesson" and simultaneous:
        capture_start = _integer(item.get("capture_start_ms"), "capture_start_ms")
    elif "capture_start_ms" in item:
        raise ValueError("capture_start_ms is only used with lesson and live tracks")
    chapter = _text(item["chapter"], "chapter", 80) if "chapter" in item else ""
    card = _integer(item.get("card_ms", 1200 if chapter else 0), "card_ms", 0, 5000)
    if card and not chapter:
        raise ValueError("card_ms requires a chapter title")
    return _Clip(
        source, start, end, _frame(elapsed), frames, capture_start,
        inset == "program", audio, chapter, min(card, _ms(frames)),
        _emphasis(item["emphasis"], end - start) if "emphasis" in item else None,
        _object(item["panel"]) if "panel" in item else None,
    )


@dataclass(frozen=True)
class _Edit:
    title: str
    clips: tuple[_Clip, ...]
    offsets: dict[Source, int]
    narration_delay: int
    poster: int
    captions: tuple[_Caption, ...]
    metadata: dict[str, str]
    stems: bool

    @property
    def frames(self) -> int:
        tail = self.clips[-1]
        return tail.first_frame + tail.frames

    @property
    def duration(self) -> int:
        return _ms(self.frames)


def _metadata(value: Any) -> dict[str, str]:
    tags = _object(value, optional="artist album date genre copyright description comment")
    return {key: _text(text, key, 500) for key, text in tags.items()}


def _load_edit(path: Path) -> _Edit:
    item = _object(
        _read_json(path), "version title clips", "offsets_ms narration_delay_ms poster_ms captions metadata stems",
    )
    _integer(item["version"], "version", 1, 1)
    clips = []
    elapsed = 0
    for value in _list(item["clips"], "clips", 500):
        cut = _clip(value, elapsed)
        elapsed += cut.end - cut.start
        clips.append(cut)
    if not clips or elapsed > _LIMIT_MS:
        raise ValueError("an edit needs at least one clip and at most six hours")
    duration = _ms(_frame(elapsed))
    raw_offsets = _object(item.get("offsets_ms", {}), optional="desk program")
    offsets = {
        source: _integer(raw_offsets.get(source, 0), f"{source} offset_ms", -_LIMIT_MS)
        for source in (_source("desk"), _source("program"))
    }
    captions = []
    for value in _list(item.get("captions", []), "captions", 10_000):
        cue = _object(value, "start_ms end_ms text")
        captions.append(_Caption(
            _integer(cue["start_ms"], "caption start_ms"),
            _integer(cue["end_ms"], "caption end_ms"),
            _text(cue["text"], "caption", 3000, multiline=True),
        ))
    stems = item.get("stems", False)
    if type(stems) is not bool:
        raise ValueError("stems must be a boolean")
    if stems and not any(clip.audio is not None for clip in clips):
        raise ValueError("stems requires at least one cut with source audio")
    return _Edit(
        _text(item["title"], "title"), tuple(clips), offsets,
        _integer(item.get("narration_delay_ms", 0), "narration_delay_ms", 0, duration - 1),
        _integer(item.get("poster_ms", min(1000, duration // 2)), "poster_ms", 0, duration - 1),
        _ordered(captions, duration), _metadata(item.get("metadata", {})), stems,
    )


@dataclass(frozen=True)
class _Lesson:
    path: Path
    bundle: str
    agenda_sha256: str
    segment: int
    duration: int
    chapters: tuple[tuple[int, str], ...]
    captions: tuple[_Caption, ...]
    credits: tuple[str, ...]
    rights: str
    video_sha256: str


def _expected_segment(slug: str, agenda: dict[str, Any]) -> int:
    segments = _list(agenda.get("segments"), "agenda segments", 500)
    if slug == "interview":
        slides = [index for index, row in enumerate(segments, 1) if _object(row).get("role") == "Slides"]
        if not slides:
            raise ValueError("interview agenda has no Slides segment")
        return 3 if 3 in slides else slides[0]
    number = 3 if slug == "synthobs" else 2
    if len(segments) < number:
        raise ValueError("agenda is missing the expected segment")
    return number


def _load_lesson(path: Path, agenda: Path) -> _Lesson:
    files = {p.name: p for p in path.iterdir()}
    if set(files) != _PACK_FILES or any(
        p.is_symlink() or not p.is_file() for p in files.values()
    ):
        raise ValueError("lesson pack needs exactly the six regular FourCast files")
    item = _object(
        _read_json(files["lesson.json"]),
        "version title bundle agenda_sha256 segment duration_ms chapters credits rights sha256",
    )
    _integer(item["version"], "lesson version", 1, 1)
    _text(item["title"], "lesson title", 500)
    rights = _text(item["rights"], "lesson rights", 4000, multiline=True)
    _text(item["bundle"], "lesson bundle")
    if item["bundle"] != path.name or item["bundle"] != agenda.stem:
        raise ValueError("lesson bundle, directory and agenda filenames must share the slug")
    # Decode and hash the same immutable byte snapshot.
    agenda_bytes = agenda.read_bytes()
    agenda_hash = hashlib.sha256(agenda_bytes).hexdigest()
    if item["agenda_sha256"] != agenda_hash:
        raise ValueError("lesson agenda_sha256 differs from the supplied agenda bytes")
    number = _integer(item["segment"], "lesson segment", 1, 500)
    if number != _expected_segment(agenda.stem, _object(json.loads(agenda_bytes, object_pairs_hook=_unique))):
        raise ValueError("lesson segment differs from the FourCast agenda mapping")
    duration = _integer(item["duration_ms"], "lesson duration_ms", 34)
    credits = tuple(
        _text(value, "credit", 2000, multiline=True)
        for value in _list(item["credits"], "credits", 500)
    )
    chapters: list[tuple[int, str]] = []
    for value in _list(item["chapters"], "lesson chapters", 500):
        chapter = _object(value, "start_ms title")
        start = _integer(chapter["start_ms"], "chapter start_ms", 0, duration - 1)
        if chapters and start <= chapters[-1][0]:
            raise ValueError("lesson chapter starts must increase")
        chapters.append((start, _text(chapter["title"], "lesson chapter", 500)))
    hashes = _object(item["sha256"], " ".join(sorted(_ASSETS)))
    for name in sorted(_ASSETS):
        digest = hashes[name]
        if not isinstance(digest, str) or not _SHA.fullmatch(digest) or _digest(files[name]) != digest:
            raise ValueError(f"lesson asset SHA-256 mismatch: {name}")
    captions = _ordered(_read_captions(files["captions.vtt"]), duration)
    if captions != _ordered(_read_captions(files["captions.srt"]), duration):
        raise ValueError("lesson VTT and SRT cues differ")
    return _Lesson(
        files["lesson.mp4"], path.name, agenda_hash, number, duration,
        tuple(chapters), captions, credits, rights, hashes["lesson.mp4"],
    )


def _timeline(
    edit: _Edit, lesson: _Lesson | None, authored: tuple[_Caption, ...],
) -> tuple[tuple[_Caption, ...], dict[int, str]]:
    chapters: dict[int, str] = {}
    captions = list(authored)
    for clip in edit.clips:
        start = _ms(clip.first_frame)
        limit = _ms(clip.first_frame + clip.frames)
        if clip.chapter:
            chapters[start] = clip.chapter
        if lesson is None or clip.source != "lesson":
            continue
        for instant, title in lesson.chapters:
            if clip.start <= instant < clip.end and start + instant - clip.start < limit:
                chapters.setdefault(start + instant - clip.start, title)
        if clip.audio != "lesson":
            continue
        for cue in lesson.captions:
            left = start + max(cue.start - clip.start, 0)
            right = min(start + min(cue.end, clip.end) - clip.start, limit)
            if left < right:
                captions.append(_Caption(left, right, cue.text))
    # QuickTime starts its first chapter at zero. Preserve a later first
    # marker by naming the opening interval after the edit.
    if chapters:
        chapters.setdefault(0, edit.title)
    return _ordered(sorted(captions, key=lambda cue: cue.start), edit.duration), dict(sorted(chapters.items()))

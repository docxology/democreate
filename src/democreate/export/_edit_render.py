"""Native media operations for the moving-picture edit pipeline."""

from __future__ import annotations

import json
import math
import shutil
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from ..errors import BackendUnavailableError, RenderError
from ._edit_panel import _enable, _layers, _onset, _Panel
from ._edit_recipe import _FPS, _TRACK_NAMES, Source, _Clip, _Edit, _ms
from .chapters import _escape_ffmetadata
from .metadata import ffmpeg_metadata_args
from .verify import SILENCE_FLOOR_DB, _measure_mean_volume_db, verify_video

__all__: list[str] = []

_WIDTH = 1920
_HEIGHT = 1080
_RATE = 48000
_SAMPLES_PER_FRAME = _RATE // _FPS
_VIDEO_FORMATS = "mov,matroska,webm"
_RED = (202, 55, 60, 255)


@dataclass(frozen=True)
class _Input:
    path: Path
    video: dict[str, Any]
    audio: dict[str, Any]
    duration: float
    start: float

    def length(self, stream: dict[str, Any]) -> float:
        try:
            end = float(stream["duration"]) + float(stream.get("start_time", self.start))
            length = end - self.start
        except (KeyError, ValueError, TypeError):
            return self.duration
        return length if math.isfinite(length) else self.duration


def _run(binary: str, *args: str, stage: str, timeout: int = 1800) -> bytes:  # pragma: no cover - native
    executable = shutil.which(binary)
    if executable is None:
        raise BackendUnavailableError(binary)
    command = [executable, "-v", "error"]
    if binary == "ffmpeg":
        command.extend(["-nostdin", "-xerror", "-filter_complex_threads", "2"])
    try:
        result = subprocess.run(
            [*command, *args], capture_output=True, timeout=timeout, check=False,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise RenderError(f"{stage} exceeded {timeout} seconds") from exc
    if result.returncode:
        # Native diagnostics echo resolved file paths and container metadata.
        raise RenderError(f"{stage} failed (exit {result.returncode})")
    return result.stdout


def _probe(
    path: Path, formats: str = _VIDEO_FORMATS, *,
    chapters: list[dict[str, Any]] | None = None,
    stage: str = "media probe", tags: dict[str, str] | None = None,
    stems: bool | None = None,
) -> _Input:  # pragma: no cover - native
    if not path.is_file():
        raise RenderError(f"{stage} failed (missing media)")
    data = json.loads(_run(
        "ffprobe", "-protocol_whitelist", "file", "-format_whitelist", formats,
        "-show_streams", "-show_format", *(["-show_chapters"] if chapters is not None else []),
        "-of", "json", str(path.resolve()),
        stage=stage, timeout=60,
    ))
    container = data.get("format", {})
    if tags and any(container.get("tags", {}).get(k) != v for k, v in tags.items()):
        raise RenderError("master metadata differs from the report")
    try:
        duration = float(container.get("duration", 0))
    except (TypeError, ValueError) as exc:
        raise RenderError("media duration is unavailable") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise RenderError("media has no finite positive duration")
    try:
        start = float(container.get("start_time", 0))
    except (TypeError, ValueError) as exc:
        raise RenderError("media start time is unavailable") from exc
    if not math.isfinite(start):
        raise RenderError("media has no finite start time")
    streams: list[dict[str, Any]] = data.get("streams", [])
    if stems is not None:
        audio_tracks = [stream for stream in streams if stream.get("codec_type") == "audio"]
        if len(audio_tracks) != (3 if stems else 1):
            raise RenderError("master audio track count differs from the report")
        if stems:
            _check_tracks(audio_tracks, duration)
    if chapters is not None:
        # A Nero chapter list alone can mask a missing QuickTime text track.
        if chapters and not any(s.get("codec_tag_string") == "text" for s in streams):
            raise RenderError("master is missing its QuickTime chapter track")
        actual = [
            {"start_ms": round(float(c["start_time"]) * 1000),
             "title": c.get("tags", {}).get("title", "")}
            for c in data.get("chapters", [])
        ]
        if actual != chapters:
            raise RenderError("master chapter titles or start times differ from the report")
    video: dict[str, Any] = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), {})
    audio: dict[str, Any] = next((s for s in streams if s["codec_type"] == "audio"), {})
    return _Input(path.resolve(), video, audio, duration, start)


def _check_tracks(tracks: list[dict[str, Any]], duration: float) -> None:
    for index, (audio, label) in enumerate(zip(tracks, _TRACK_NAMES, strict=True)):
        length = float(audio.get("duration", 0))
        if (
            audio.get("codec_name") != "aac"
            or audio.get("channels") != 2
            or audio.get("sample_rate") != "48000"
            or audio.get("tags", {}).get("handler_name") != label
            or audio.get("disposition", {}).get("default") != int(index == 0)
            or not abs(float(audio.get("start_time", "-1"))) <= 0.040
            or not abs(length - duration) <= 0.040
        ):
            raise RenderError(f"invalid master audio profile or timing for {label}")


def _faststart(path: Path) -> bool:
    # Walk top-level ISO BMFF boxes without reading their payloads.
    length = path.stat().st_size
    with path.open("rb") as stream:
        while stream.tell() + 8 <= length:
            start = stream.tell()
            size, name = struct.unpack(">I4s", stream.read(8))
            header = 8
            if size == 1:
                if start + 16 > length:
                    return False
                size = struct.unpack(">Q", stream.read(8))[0]
                header = 16
            if not size:
                size = length - start
            if size < header or start + size > length:
                return False
            if name in (b"moov", b"mdat"):
                return name == b"moov"
            stream.seek(start + size)
    return False


def _profile(media: _Input) -> bool:
    v, a = media.video, media.audio
    return (
        v.get("codec_name") == "h264"
        and (v.get("width"), v.get("height")) == (_WIDTH, _HEIGHT)
        and v.get("pix_fmt") == "yuv420p"
        and v.get("avg_frame_rate") == "30/1"
        and a.get("codec_name") == "aac"
        and a.get("sample_rate") == "48000"
        and a.get("channels") == 2
        and _faststart(media.path)
    )


def _seconds(ms: int) -> str:
    return f"{ms / 1000:.3f}"


def _timed_input(path: Path, start: int, *, formats: str = _VIDEO_FORMATS) -> list[str]:
    return [
        "-ss", _seconds(start), "-protocol_whitelist", "file", "-format_whitelist",
        formats, "-threads", "2", "-i", str(path),
    ]


def _fit(width: int, height: int) -> str:
    return (
        "scale=trunc(iw*sar/2)*2:ih,setsar=1,"
        f"scale={width}:{height}:force_original_aspect_ratio=decrease:"
        "force_divisible_by=2,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x101114,setsar=1"
    )


def _camera(clip: _Clip) -> tuple[str, int, int]:
    emphasis = clip.emphasis
    if emphasis is None:
        return "", 0, 0
    x, y = round((_WIDTH - 1) * emphasis.x / 1000), round((_HEIGHT - 1) * emphasis.y / 1000)
    if emphasis.zoom == 100:
        return "", x, y
    w, h = (_WIDTH * 50 // emphasis.zoom) * 2, (_HEIGHT * 50 // emphasis.zoom) * 2
    left = min(max(x - w // 2, 0), _WIDTH - w) // 2 * 2
    top = min(max(y - h // 2, 0), _HEIGHT - h) // 2 * 2
    return (
        f",crop={w}:{h}:{left}:{top},scale={_WIDTH}:{_HEIGHT},setsar=1",
        round((x - left) * (_WIDTH - 1) / (w - 1)),
        round((y - top) * (_HEIGHT - 1) / (h - 1)),
    )


def _label(draw: ImageDraw.ImageDraw, text: str, box: tuple[int, int], size: int) -> None:
    x, y = box
    font = ImageFont.load_default(size=size)
    while font.getlength(text) > 1690:
        size -= 2
        font = ImageFont.load_default(size=size)
    draw.text((x, y), text, font=font, fill="white", anchor="lm")


def _graphics(clip: _Clip, root: Path) -> list[tuple[Path, int, int]]:
    _, x, y = _camera(clip)
    images = []
    if (focus := clip.emphasis) and (focus.cursor or focus.callout):
        image = Image.new("RGBA", (_WIDTH, _HEIGHT))
        draw = ImageDraw.Draw(image)
        if focus.cursor:
            draw.ellipse((x - 20, y - 20, x + 20, y + 20), outline=_RED, width=5)
            draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill="white")
        if focus.callout:
            draw.rounded_rectangle((76, 909, 1844, 999), 12, fill=(16, 17, 20, 236))
            draw.rectangle((76, 925, 82, 983), fill=_RED)
            _label(draw, focus.callout, (107, 953), 42)
        path = root / "focus.png"
        image.save(path)
        images.append((path, focus.start, focus.end))
    if clip.card_ms:
        image = Image.new("RGBA", (_WIDTH, _HEIGHT), (9, 10, 13, 150))
        draw = ImageDraw.Draw(image)
        draw.rectangle((96, 397, 178, 403), fill=_RED)
        _label(draw, clip.chapter, (96, 519), 78)
        path = root / "chapter.png"
        image.save(path)
        images.append((path, 0, clip.card_ms))
    return images


def _check_window(media: _Input, stream: dict[str, Any], source: Source, start: int, length: int) -> None:
    if not stream:
        raise RenderError(f"selected {source} input lacks the required media stream")
    if start < 0 or start / 1000 >= media.length(stream) or (start + length) / 1000 > media.length(stream) + 0.034:
        raise RenderError(f"{source} cut {start}–{start + length} ms exceeds the available stream")


def _encode_cut(
    clip: _Clip, offsets: dict[Source, int], inputs: dict[Source, _Input],
    root: Path, name: str, preset: str, panel: _Panel | None = None,
) -> None:  # pragma: no cover - native
    view = inputs[clip.source]
    start = clip.at(clip.source, offsets)
    length = clip.end - clip.start
    _check_window(view, view.video, clip.source, start, length)
    ingest = _timed_input(view.path, start)
    zoom, _, _ = _camera(clip)
    # A fractional seek can leave the first decoded picture at PTS 1.
    # Fill that gap before overlay evaluation, never by duplicating an
    # already annotated frame at the final CFR encode.
    normalize = "fps=30:start_time=0,tpad=stop_mode=clone:stop_duration=0.067"
    graph = [f"[0:{view.video['index']}]{normalize},{_fit(_WIDTH, _HEIGHT)}{zoom}[base]"]
    index = 1
    current = "base"
    if clip.inset:
        program = inputs["program"]
        inset_start = clip.at("program", offsets)
        _check_window(program, program.video, "program", inset_start, length)
        ingest += _timed_input(program.path, inset_start)
        graph += [
            f"[1:{program.video['index']}]{normalize},{_fit(576, 324)},"
            "pad=584:332:4:4:color=0x474950[inset]",
            "[base][inset]overlay=W-w-48:48:shortest=1[composite]",
        ]
        current = "composite"
        index += 1
    graphics = [
        (path, f"overlay=0:0:{_enable(_onset(left), _onset(right))}")
        for path, left, right in _graphics(clip, root)
    ]
    if panel is not None:
        graphics.extend(_layers(panel, root))
    for path, overlay in graphics:
        ingest += ["-f", "image2", "-pattern_type", "none", "-i", str(path)]
        output = f"overlay{index}"
        graph.append(f"[{current}][{index}:v]{overlay}[{output}]")
        current = output
        index += 1
    _run(
        "ffmpeg", *ingest, "-filter_complex", ";".join(graph),
        "-map", f"[{current}]", "-map_metadata", "-1", "-frames:v", str(clip.frames),
        "-fps_mode", "cfr", "-c:v", "libx264", "-preset", preset, "-crf", "18",
        "-pix_fmt", "yuv420p", "-threads", "3", "-video_track_timescale", "90000",
        "-bf", "0", "-an", str(root / f"{name}.mp4"), stage=f"{name} video",
    )

    if clip.audio is None:
        audio_args = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        audio_map = "0:a:0"
    else:
        source = inputs[clip.audio]
        when = clip.at(clip.audio, offsets)
        _check_window(source, source.audio, clip.audio, when, length)
        audio_args = _timed_input(source.path, when)
        audio_map = f"0:{source.audio['index']}"
    samples = _SAMPLES_PER_FRAME * clip.frames
    _run(
        "ffmpeg", *audio_args, "-map", audio_map, "-map_metadata", "-1",
        # Trim the requested source interval before resampling. A cut
        # rounded up to a full frame must grow only by adding silence.
        "-af", f"atrim=end={_seconds(length)},aresample=48000:async=1:first_pts=0,"
        f"aformat=channel_layouts=stereo,atrim=end_sample={length * _RATE // 1000},"
        f"apad,atrim=end_sample={samples}",
        "-c:a", "pcm_s16le", str(root / f"{name}.wav"), stage=f"{name} audio",
    )


def _chapter_file(path: Path, chapters: dict[int, str], duration: int) -> None:
    blocks = [";FFMETADATA1"]
    ends = [*chapters, duration][1:]
    for (start, title), end in zip(chapters.items(), ends, strict=True):
        blocks.append(
            f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={end}\ntitle={_escape_ffmetadata(title)}"
        )
    path.write_text("\n".join(blocks) + "\n", encoding="utf-8")


def _concat_script(edit: _Edit, suffix: str) -> str:
    lines = []
    for index, cut in enumerate(edit.clips):
        # The concat demuxer parses durations as whole microseconds. Quantize
        # each absolute frame boundary once, then subtract, to avoid drift.
        start = (cut.first_frame * 1_000_000 + _FPS // 2) // _FPS
        end = ((cut.first_frame + cut.frames) * 1_000_000 + _FPS // 2) // _FPS
        whole, micros = divmod(end - start, 1_000_000)
        lines.append(f"file cut-{index:04}.{suffix}\nduration {whole}.{micros:06d}\n")
    return "".join(lines)


def _assemble(
    root: Path, destination: Path, edit: _Edit, chapters: dict[int, str],
    narration: _Input | None, with_captions: bool,
) -> None:  # pragma: no cover - native
    for suffix in ("mp4", "wav"):
        (root / f"{suffix}.ffconcat").write_text(
            _concat_script(edit, suffix), encoding="utf-8",
        )
    args = [
        "-f", "concat", "-safe", "1", "-i", str(root / "mp4.ffconcat"),
        "-f", "concat", "-safe", "1", "-i", str(root / "wav.ffconcat"),
    ]
    audio = ["-map", "1:a:0"]
    number = 2
    if narration is not None:
        args += _timed_input(narration.path, 0, formats="wav")
        samples = _SAMPLES_PER_FRAME * edit.frames
        # FFmpeg 9.1 can drop the bed's tail when sidechaincompress receives
        # different block sizes. Keep the final partial block on both paths.
        block = "asetnsamples=n=1024:p=0"
        split = "asplit=3[control][voice][dry]" if edit.stems else "asplit[control][voice]"
        voice = (
            f"[2:{narration.audio['index']}]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"adelay={edit.narration_delay}:all=1,apad,atrim=end_sample={samples},"
            f"{block},{split}"
        )
        mix = (
            f"[1:a:0]{block}[source];"
            "[source][control]sidechaincompress=threshold=0.025:ratio=8:attack=12:"
            "release=200[bed];[bed][voice]amix=inputs=2:duration=first:normalize=0,"
            "alimiter=limit=0.95:level=0:latency=1[mix]"
        )
        audio = ["-filter_complex", f"{voice};{mix}", "-map", "[mix]"]
        if edit.stems:
            # Explicit opt-in. Keep the source before ducking and the voice
            # after delay/padding so every track shares the exact edit clock.
            audio += ["-map", "1:a:0", "-map", "[dry]"]
            for i, label in enumerate(_TRACK_NAMES):
                audio += [
                    f"-metadata:s:a:{i}", f"handler_name={label}",
                    f"-disposition:a:{i}", "default" if i == 0 else "0",
                ]
        number += 1
    subtitle = []
    if with_captions:
        args += ["-f", "srt", "-i", str(destination / "captions.srt")]
        subtitle = ["-map", f"{number}:s:0", "-c:s", "mov_text", "-disposition:s:0", "0"]
        number += 1
    metadata = root / "chapters.ffmeta"
    _chapter_file(metadata, chapters, edit.duration)
    args += ["-f", "ffmetadata", "-i", str(metadata)]
    _run(
        "ffmpeg", *args, "-map", "0:v:0", *audio, *subtitle,
        # Disable source tags by scope. A blanket -map_metadata -1 also
        # discards chapter titles and breaks the QuickTime chapter track.
        "-map_metadata:g", "-1", "-map_metadata:s", "-1", "-map_chapters", str(number),
        *ffmpeg_metadata_args({"title": edit.title, **edit.metadata}), "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        # Keep the movie clock in chapter milliseconds. FFmpeg 9.1 can
        # otherwise select 18 MHz and overflow long QuickTime chapter spans.
        "-movie_timescale", "1000", "-t", f"{edit.frames / _FPS:.9f}",
        "-movflags", "+faststart",
        str(destination / "video.mp4"), stage="master assembly",
    )
    # Use the frame containing the requested instant, including the final frame.
    poster_frame = edit.poster * _FPS // 1000
    _run(
        "ffmpeg", "-ss", f"{poster_frame / _FPS:.9f}",
        "-i", str(destination / "video.mp4"), "-frames:v", "1", "-q:v", "2",
        str(destination / "poster.jpg"), stage="poster extraction",
    )


def _quality(
    video: Path, frames: int, *, expect_audio: bool, chapters: list[dict[str, Any]],
    tags: dict[str, str] | None = None, stems: bool = False,
) -> dict[str, Any]:  # pragma: no cover - native
    media = _probe(video, chapters=chapters, stage="master probe", tags=tags, stems=stems)
    if not _profile(media) or int(media.video.get("nb_frames", 0)) != frames:
        raise RenderError("master must contain the exact 1080p30 H.264 frames and faststart stereo AAC")
    duration = frames / _FPS
    if any(abs(media.length(track) - duration) > 0.040 for track in (media.video, media.audio)):
        raise RenderError("master streams differ from the resolved timeline length")
    evidence = verify_video(
        video, expected_width=_WIDTH, expected_height=_HEIGHT,
        min_duration_s=max(0.001, (_ms(frames) - 34) / 1000),
        sample_time_s=0.0 if frames == 1 else None,
    )
    problems = evidence.problems
    if not expect_audio and evidence.is_silent:
        problems = [p for p in problems if not p.startswith("audio is effectively silent")]
    if problems:
        raise RenderError("master quality check failed: " + ", ".join(problems))
    levels = {}
    if stems:
        for index, label in enumerate(_TRACK_NAMES[1:], 1):
            level = _measure_mean_volume_db(video, audio_track=index)
            if level is None or level <= SILENCE_FLOOR_DB:
                raise RenderError(f"silent or unreadable master track: {label}")
            levels[label] = level
    return {
        **({"stem_volume_db": levels} if levels else {}),
        "decode": "passed", "frames": frames, "mean_volume_db": evidence.mean_volume_db,
        "frame_variance": evidence.frame_variance, "silent": evidence.is_silent,
    }

"""Real round trips through timeline parsing, clip composition and verification."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import wave
from pathlib import Path

import pytest


def _json(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _recipe(path: Path, *clips: dict, **options: object) -> Path:
    return _json(path, {"version": 1, "title": "Night studio", "clips": clips, **options})


def test_edit_uses_cumulative_frame_rounding(tmp_path: Path) -> None:
    from democreate.export._edit_recipe import _load_edit

    source = {"source": "desk", "start_ms": 105, "end_ms": 156}
    recipe = _recipe(
        tmp_path / "cuts.json", source, {**source, "audio": "program", "inset": "program"},
        source, offsets_ms={"desk": -10, "program": 20},
    )
    edit = _load_edit(recipe)
    assert edit.frames == 5
    assert [clip.first_frame for clip in edit.clips] == [0, 2, 3]
    assert [clip.frames for clip in edit.clips] == [2, 1, 2]
    assert edit.clips[1].at("desk", edit.offsets) == 95
    assert edit.clips[1].at("program", edit.offsets) == 125


@pytest.mark.parametrize(
    ("clip", "error"),
    [
        ({"start_ms": False}, "start_ms"),
        ({"start_ms": 95}, "end_ms"),
        ({"unrecognized": 0}, "unknown keys"),
        ({"source": "website"}, "source must"),
        ({"source": "program", "inset": "program"}, "inset"),
        ({"audio": "lesson"}, "lesson audio"),
        ({"source": "lesson", "inset": "program"}, "capture_start_ms"),
        ({"capture_start_ms": 0}, "capture_start_ms"),
        ({"card_ms": 50}, "requires a chapter"),
        ({"emphasis": {"x": 40, "y": 50, "cursor": 1}}, "boolean"),
    ],
)
def test_invalid_edit_clips(tmp_path: Path, clip: dict, error: str) -> None:
    from democreate.export._edit_recipe import _load_edit

    row = {"source": "desk", "start_ms": 0, "end_ms": 100, **clip}
    with pytest.raises(ValueError, match=error):
        _load_edit(_recipe(tmp_path / "bad.json", row))


def test_caption_formats_and_overlap(tmp_path: Path) -> None:
    from democreate.export._edit_recipe import (
        _Caption,
        _ordered,
        _read_captions,
        _subtitles,
    )

    expected = (_Caption(210, 900, "Desk\nProgram"), _Caption(1000, 1500, "Lesson"))
    for kind in ("vtt", "srt"):
        file = tmp_path / f"text.{kind}"
        file.write_text(_subtitles(expected, vtt=kind == "vtt"), encoding="utf-8")
        assert _ordered(_read_captions(file), 1500) == expected
    with pytest.raises(ValueError, match="disjoint"):
        _ordered([*expected, _Caption(1399, 1600, "Overlap")], 1700)
    with pytest.raises(ValueError, match="interval"):
        _read_captions(_write(tmp_path / "bad.srt", "oops\n"))
    with pytest.raises(ValueError, match="header"):
        _read_captions(_write(tmp_path / "bad.vtt", "oops\n"))


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _pack(path: Path, agenda: Path, *, fill: bool = True) -> Path:
    path.mkdir()
    for name in ("lesson.mp4", "poster.jpg"):
        if fill:
            (path / name).write_bytes(b"structural fixture")
    _write(path / "captions.vtt", "WEBVTT\n\n00:00.140 --> 00:00.480\nAn instrument.\n")
    _write(path / "captions.srt", "1\n00:00:00,140 --> 00:00:00,480\nAn instrument.\n")
    _write(path / "transcript.txt", "An instrument.\n")
    return _json(path / "lesson.json", {
        "version": 1, "title": "Public lesson", "bundle": path.name,
        "agenda_sha256": hashlib.sha256(agenda.read_bytes()).hexdigest(),
        "segment": 3 if path.name == "synthobs" else 2, "duration_ms": 700,
        "chapters": [{"start_ms": 240, "title": "Instrument"}],
        "credits": ["DemoCreate"], "rights": "CC0",
        "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in path.iterdir()},
    })


def test_lesson_pack_binds_agenda_and_retimes_captions(tmp_path: Path) -> None:
    from democreate.export._edit_recipe import (
        _Caption,
        _expected_segment,
        _load_edit,
        _load_lesson,
        _timeline,
    )

    agenda = _json(tmp_path / "synthobs.json", {"segments": [{}, {}, {}]})
    pack = tmp_path / "synthobs"
    _pack(pack, agenda)
    lesson = _load_lesson(pack, agenda)
    edit = _load_edit(_recipe(
        tmp_path / "edl.json",
        {"source": "desk", "start_ms": 0, "end_ms": 500, "chapter": "Start"},
        {"source": "lesson", "start_ms": 200, "end_ms": 400},
    ))
    captions, chapters = _timeline(edit, lesson, ())
    assert captions == (_Caption(500, 700, "An instrument."),)
    assert chapters == {0: "Start", 540: "Instrument"}
    assert _expected_segment("interview", {"segments": [{}, {"role": "Slides"}, {}]}) == 2
    assert _expected_segment("interview", {"segments": [{"role": "Slides"}, {}, {"role": "Slides"}]}) == 3
    with pytest.raises(ValueError, match="no Slides"):
        _expected_segment("interview", {"segments": [{}]})
    (pack / "lesson.mp4").write_bytes(b"changed")
    with pytest.raises(ValueError, match="asset SHA-256 mismatch"):
        _load_lesson(pack, agenda)
    agenda.write_bytes(agenda.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="agenda_sha256"):
        _load_lesson(pack, agenda)
    (pack / "extra.txt").touch()
    with pytest.raises(ValueError, match="exactly the six"):
        _load_lesson(pack, agenda)


def test_lesson_vtt_entities_round_trip_once_as_plain_text(tmp_path: Path) -> None:
    from democreate.export._edit_recipe import _load_lesson, _read_captions, _subtitles

    agenda = _json(tmp_path / "demo.json", {"segments": [{}, {}]})
    pack = tmp_path / "demo"
    manifest = _pack(pack, agenda)
    data = json.loads(manifest.read_bytes())
    text = "Collect & compare. <b>Literal</b> &amp; AT&T"
    encoded = "Collect &amp; compare. &lt;b&gt;Literal&lt;/b&gt; &amp;amp; AT&amp;T"
    for name, caption in (("captions.vtt", encoded), ("captions.srt", text)):
        path = pack / name
        _write(path, path.read_text().replace("An instrument.", caption))
        data["sha256"][name] = hashlib.sha256(path.read_bytes()).hexdigest()
    _json(manifest, data)
    cues = _load_lesson(pack, agenda).captions
    assert cues[0].text == text
    assert text in _subtitles(cues, vtt=False)
    emitted = _subtitles(cues, vtt=True)
    assert encoded in emitted and "<b>" not in emitted
    assert tuple(_read_captions(_write(tmp_path / "again.vtt", emitted))) == cues


def test_graphics_and_file_structure(tmp_path: Path) -> None:
    from PIL import Image

    from democreate.export._edit_recipe import _load_edit
    from democreate.export._edit_render import _faststart, _graphics

    cut = {"source": "desk", "start_ms": 0, "end_ms": 700, "chapter": "Desk",
           "emphasis": {"x": 999, "y": 1000, "zoom": 150, "callout": "Focus"}}
    edit = _load_edit(_recipe(tmp_path / "graph.json", cut))
    layers = _graphics(edit.clips[0], tmp_path)
    assert [(path.name, start, end) for path, start, end in layers] == [
        ("focus.png", 0, 700), ("chapter.png", 0, 700),
    ]
    with Image.open(layers[0][0]) as frame:
        assert frame.getpixel((12, 15))[3] == 0
        assert frame.getpixel((150, 930))[3] == 236
    box = tmp_path / "test.mp4"
    box.write_bytes(b"\0\0\0\x08ftyp\0\0\0\x08moov\0\0\0\x08mdat")
    assert _faststart(box)
    box.write_bytes(b"\0\0\0\x08ftyp\0\0\0\x08mdat\0\0\0\x08moov")
    assert not _faststart(box)


def _ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", *args],
        check=True, stdin=subprocess.DEVNULL, timeout=60,
    )


def _motion(path: Path, *, tone: int, master: bool = False) -> None:
    _ffmpeg(
        "-f", "lavfi", "-i", f"testsrc2=s={'1920x1080' if master else '320x180'}:rate=30",
        "-f", "lavfi", "-i", f"sine=f={tone}:r=48000",
        "-t", "0.7" if master else "1.4", "-c:v", "libx264", "-preset", "ultrafast",
        "-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "2",
        "-movflags", "+faststart", str(path),
    )


@pytest.mark.backend
@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="native media tools absent")
def test_cli_moving_edit_roundtrip(tmp_path: Path) -> None:
    from PIL import Image, ImageChops
    from typer.testing import CliRunner

    from democreate.cli import app

    desk, program, voice = (tmp_path / name for name in ("desk.mkv", "program.mp4", "voice.wav"))
    _motion(desk, tone=340)
    _motion(program, tone=630)
    # Real PCM voice-shaped fixture. The wave header also exercises .wav ingestion.
    _ffmpeg("-f", "lavfi", "-i", "sine=f=880:r=48000", "-t", "0.4", str(voice))
    with wave.open(str(voice), "rb") as wav:
        assert wav.getnframes() > 0
    agenda = _json(tmp_path / "synthobs.json", {"segments": [{}, {}, {}]})
    pack = tmp_path / "synthobs"
    pack_file = _pack(pack, agenda, fill=False)
    _motion(pack / "lesson.mp4", tone=1100, master=True)
    Image.new("RGB", (1920, 1080), "white").save(pack / "poster.jpg")
    manifest = json.loads(pack_file.read_text(encoding="utf-8"))
    for name in ("lesson.mp4", "poster.jpg"):
        manifest["sha256"][name] = hashlib.sha256((pack / name).read_bytes()).hexdigest()
    _json(pack_file, manifest)
    recipe = _recipe(
        tmp_path / "compose.json",
        {"source": "desk", "start_ms": 51, "end_ms": 653, "inset": "program",
         "audio": "program", "chapter": "Desk", "card_ms": 150,
         "emphasis": {"x": 520, "y": 476, "zoom": 125, "callout": "Control",
                      "start_ms": 200, "end_ms": 500}},
        {"source": "program", "start_ms": 659, "end_ms": 1012, "chapter": "On air"},
        {"source": "lesson", "start_ms": 100, "end_ms": 620, "chapter": "Lesson"},
        offsets_ms={"desk": 15, "program": -15}, narration_delay_ms=30, poster_ms=1455,
        captions=[{"start_ms": 25, "end_ms": 480, "text": "A desk control."}],
    )
    runner = CliRunner()
    output = tmp_path / "master"
    rendered = runner.invoke(app, [
        "edit", "render", str(recipe), "--desk", str(desk), "--program", str(program),
        "--lesson", str(pack), "--agenda", str(agenda), "--narration", str(voice),
        "--output", str(output), "--preset", "ultrafast",
    ])
    assert rendered.exit_code == 0, rendered.output
    result = json.loads(rendered.stdout)
    assert result["frames"] == 44
    assert result["captions"] == 2
    assert result["quality"]["silent"] is False
    assert [row["first_frame"] for row in result["cuts"]] == [0, 18, 29]
    checked = runner.invoke(app, ["edit", "verify", str(output)])
    assert checked.exit_code == 0, checked.output
    assert "provenance" not in json.loads(checked.stdout)
    audit = ["edit", "verify", str(output), "--recipe", str(recipe),
             "--lesson", str(pack), "--agenda", str(agenda)]
    assert result["input_sha256"] == {
        key: hashlib.sha256(path.read_bytes()).hexdigest()
        for key, path in (("recipe", recipe), ("lesson.mp4", pack / "lesson.mp4"),
                          ("lesson.json", pack_file))
    }
    bound = runner.invoke(app, audit)
    assert bound.exit_code == 0, bound.output
    assert json.loads(bound.stdout)["provenance"] == {
        "recipe": "timeline_and_sha256", "lesson": "identity_and_sha256", "captions": "timeline",
    }
    assert str(tmp_path) not in bound.stdout
    assert runner.invoke(app, audit[:-2]).exit_code == 1
    assert runner.invoke(app, audit[:-4]).exit_code == 1
    original_report = output / "report.json"
    for name in ("lesson.mp4", "lesson.json"):
        hashes = {**result["input_sha256"], name: "0" * 64}
        _json(original_report, {**result, "input_sha256": hashes})
        assert f"input SHA-256 mismatch: {name}" in runner.invoke(app, audit).output
    _json(original_report, result)
    # Changing an input without changing its interpreted values must still
    # invalidate the byte binding on a new render.
    recipe.write_bytes(recipe.read_bytes() + b"\n")
    assert "input SHA-256 mismatch: recipe" in runner.invoke(app, audit).output
    legacy = {k: v for k, v in result.items() if k != "input_sha256"}
    _json(original_report, legacy)
    historical = runner.invoke(app, audit)
    assert historical.exit_code == 0, historical.output
    assert json.loads(historical.stdout)["provenance"] == {
        "lesson": "identity", "recipe": "timeline", "captions": "timeline",
    }
    _json(original_report, {**legacy, "chapters": legacy["chapters"][:-1]})
    assert "report chapters" in runner.invoke(app, audit).output
    _json(original_report, {**legacy, "lesson": {**legacy["lesson"], "segment": 3.0}})
    assert "report lesson" in runner.invoke(app, audit).output
    _json(original_report, result)
    for time, name in (("0.2", "a.png"), ("0.4", "b.png")):
        _ffmpeg("-ss", time, "-i", str(output / "video.mp4"), "-frames:v", "1", str(tmp_path / name))
    with Image.open(tmp_path / "a.png") as first, Image.open(tmp_path / "b.png") as second:
        # Both the large Desk view and Program inset advance.
        assert ImageChops.difference(first, second).crop((400, 220, 1100, 700)).getbbox()
        assert ImageChops.difference(first, second).crop((1350, 80, 1800, 340)).getbbox()
    (output / "captions.vtt").write_text("changed", encoding="utf-8")
    rejected = runner.invoke(app, ["edit", "verify", str(output)])
    assert rejected.exit_code == 1
    assert "SHA-256 mismatch" in rejected.output


def test_verify_rejects_incomplete_inputs_before_media_work(tmp_path: Path) -> None:
    from democreate.errors import RenderError
    from democreate.export.edit import verify_edit

    for name in ("lesson", "agenda", "captions", "recipe"):
        with pytest.raises(RenderError):
            verify_edit(tmp_path, **{name: tmp_path / "absent"})


@pytest.mark.backend
@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="native media tools absent",
)
def test_verification_redacts_native_failures_for_resealed_inputs(tmp_path: Path) -> None:
    from PIL import Image
    from typer.testing import CliRunner

    from democreate.cli import app

    root = tmp_path / "private-studio-fixture"
    output = root / "delivery"
    output.mkdir(parents=True)
    agenda = _json(root / "demo.json", {"segments": [{}, {}]})
    pack = root / "demo"
    manifest = json.loads(_pack(pack, agenda).read_bytes())
    (output / "video.mp4").write_bytes(b"broken")
    Image.new("RGB", (1920, 1080), "white").save(output / "poster.jpg")
    _write(output / "captions.vtt", "WEBVTT\n\n")
    _write(output / "captions.srt", "")
    _write(output / "transcript.txt", "")
    _json(output / "report.json", dict(
        version=1, frames=30, duration_ms=1000, expects_audio=False, captions=0, chapters=[],
        lesson={k: manifest[k] for k in ("bundle", "segment", "agenda_sha256", "credits", "rights")},
        sha256={f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in output.iterdir()},
    ))
    args = ["--lesson", str(pack), "--agenda", str(agenda)]
    runner = CliRunner()
    for stage, options in (("master", []), ("lesson", args)):
        result = runner.invoke(app, ["edit", "verify", str(output), *options])
        assert result.exit_code == 1
        assert result.output.strip().startswith(f"{stage} probe failed (exit ")
        assert result.output.strip().endswith(")")
        assert "private-studio-fixture" not in result.output
        assert ".mp4" not in result.output

    # A Program-only render must reject the same unusable supplied pack.
    program = tmp_path / "program.mp4"
    _motion(program, tone=320)
    recipe = _recipe(
        root / "program.json", {"source": "program", "start_ms": 0, "end_ms": 300},
    )
    target = root / "new"
    result = runner.invoke(app, [
        "edit", "render", str(recipe), "--output", str(target), "--program", str(program), *args,
    ])
    assert result.exit_code == 1 and "lesson probe failed" in result.output
    assert not target.exists()


def test_semantic_comparison_reconstructs_cuts_and_rejects_stale_reports(tmp_path: Path) -> None:
    from democreate.export.edit import _verify_inputs

    recipe = _recipe(
        tmp_path / "recipe.json",
        {"source": "desk", "start_ms": 8, "end_ms": 59, "chapter": "Welcome"},
        {"source": "program", "start_ms": 10, "end_ms": 61},
        offsets_ms={"desk": -5, "program": 12},
    )
    report = dict(
        title="Night studio", duration_ms=100, frames=3, expects_audio=True,
        chapters=[{"start_ms": 0, "title": "Welcome"}],
        cuts=[
            dict(source="desk", source_start_ms=3, source_end_ms=54, first_frame=0, frames=2),
            dict(source="program", source_start_ms=22, source_end_ms=73, first_frame=2, frames=1),
        ],
    )
    checks, cues, partial = _verify_inputs(report, recipe, None, None, None)
    assert checks == {"recipe": "timeline", "captions": "sidecars_only"}
    assert partial and cues == ()
    for change in (
        dict(title="Stale"), dict(duration_ms=101), dict(frames=3.0), dict(expects_audio=False),
        dict(chapters=[]), dict(input_sha256={}), dict(input_sha256={"recipe": "invalid"}),
    ):
        with pytest.raises(ValueError):
            _verify_inputs({**report, **change}, recipe, None, None, None)
    first, second = report["cuts"]
    for change in (dict(source="desk"), dict(first_frame=1), dict(frames=True),
                   dict(source_start_ms=23), dict(source_end_ms=74)):
        changed = dict(report, cuts=[first, {**second, **change}])
        with pytest.raises(ValueError, match="report cuts"):
            _verify_inputs(changed, recipe, None, None, None)


@pytest.mark.backend
@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="native media tools absent",
)
def test_verify_external_captions_and_legacy_timeline(tmp_path: Path) -> None:
    from democreate.errors import RenderError
    from democreate.export.edit import render_edit, verify_edit

    desk, output = tmp_path / "desk.mp4", tmp_path / "output"
    _motion(desk, tone=300)
    recipe = _recipe(
        tmp_path / "input.json", {"source": "desk", "start_ms": 0, "end_ms": 300},
    )
    captions = _write(
        tmp_path / "host.vtt",
        "WEBVTT\n\n00:00:00.050 --> 00:00:00.200\nCollect &amp; compare.\n",
    )
    report = render_edit(recipe, output, desk=desk, captions=captions, preset="ultrafast")
    checked = verify_edit(output, recipe=recipe, captions=captions)
    assert checked["provenance"]["captions"] == "timeline_and_sha256"
    assert verify_edit(output, recipe=recipe)["provenance"]["captions"] == "sidecars_only"
    assert "Collect &amp; compare." in (output / "captions.vtt").read_text()
    assert "Collect & compare." in (output / "captions.srt").read_text()
    assert (output / "transcript.txt").read_text() == "Collect & compare.\n\n"
    original = captions.read_bytes()
    captions.write_text(captions.read_text().replace("Collect", "Changed"))
    with pytest.raises(RenderError, match="SHA-256 mismatch: captions"):
        verify_edit(output, recipe=recipe, captions=captions)
    del report["input_sha256"]
    _json(output / "report.json", report)
    with pytest.raises(RenderError, match="captions differ"):
        verify_edit(output, recipe=recipe, captions=captions)
    # Pre-digest deliveries copied the literal VTT payload into SRT and transcript.
    captions.write_bytes(original)
    for name in ("captions.srt", "transcript.txt"):
        path = output / name
        _write(path, path.read_text().replace("&", "&amp;"))
        report["sha256"][name] = hashlib.sha256(path.read_bytes()).hexdigest()
    _json(output / "report.json", report)
    assert verify_edit(output)["decode"] == "passed"
    assert verify_edit(output, recipe=recipe, captions=captions)["provenance"]["captions"] == "timeline"
    # A literal entity in an older delivery may decode to a forbidden code point.
    for name in ("captions.vtt", "captions.srt", "transcript.txt"):
        path = output / name
        _write(path, path.read_text().replace("Collect &amp; compare.", "A&nbsp;B"))
        report["sha256"][name] = hashlib.sha256(path.read_bytes()).hexdigest()
    _json(output / "report.json", report)
    assert verify_edit(output)["decode"] == "passed"
    transcript = _write(output / "transcript.txt", "A B\n\n")
    report["sha256"][transcript.name] = hashlib.sha256(transcript.read_bytes()).hexdigest()
    _json(output / "report.json", report)
    with pytest.raises(RenderError, match="captions and transcript differ"):
        verify_edit(output)


def test_concat_boundaries_use_one_absolute_clock(tmp_path: Path) -> None:
    from decimal import Decimal

    from democreate.export._edit_recipe import _load_edit
    from democreate.export._edit_render import _concat_script

    clip = {"source": "desk", "start_ms": 0, "end_ms": 34}
    edit = _load_edit(_recipe(tmp_path / "short-cuts.json", *([clip] * 24)))
    assert edit.frames == 24
    durations = [
        Decimal(line.removeprefix("duration "))
        for line in _concat_script(edit, "mp4").splitlines()
        if line.startswith("duration ")
    ]
    assert len(durations) == 24
    assert sum(durations) == Decimal("0.800000")


@pytest.mark.backend
@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="native media tools absent",
)
def test_titled_quicktime_chapters_match_the_report(tmp_path: Path) -> None:
    from democreate.errors import RenderError
    from democreate.export.edit import render_edit, verify_edit

    desk, output = tmp_path / "desk.mp4", tmp_path / "master"
    _motion(desk, tone=340)
    recipe = _recipe(
        tmp_path / "edits.json",
        {"source": "desk", "start_ms": 0, "end_ms": 267},
        {"source": "desk", "start_ms": 355, "end_ms": 789,
         "chapter": "Cut #2 · 3=3", "card_ms": 0},
    )
    result = render_edit(recipe, output, desk=desk, preset="ultrafast")
    actual = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_chapters", "-show_streams",
        "-of", "json", str(output / "video.mp4"),
    ], timeout=30))
    assert any(s["codec_tag_string"] == "text" for s in actual["streams"])
    assert [
        (c["start_time"], c["tags"]["title"]) for c in actual["chapters"]
    ] == [("0.000000", "Night studio"), ("0.267000", "Cut #2 · 3=3")]
    verify_edit(output)
    for change in ({"title": "Different"}, {"start_ms": 268}):
        altered = [result["chapters"][0], {**result["chapters"][1], **change}]
        _json(output / "report.json", {**result, "chapters": altered})
        with pytest.raises(RenderError, match="chapter"):
            verify_edit(output)


@pytest.mark.backend
@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="native media tools absent",
)
def test_chapter_clock_survives_long_captioned_edits(tmp_path: Path) -> None:
    from democreate.export._edit_recipe import _load_edit
    from democreate.export._edit_render import _assemble

    # Exercise the muxer cheaply with one small frame per second. A 90 kHz
    # video track plus timed text can select an 18 MHz movie clock on FFmpeg 9.1.
    edit = _load_edit(_recipe(
        tmp_path / "cuts.json", {"source": "desk", "start_ms": 0, "end_ms": 420_000},
    ))
    _ffmpeg(
        "-f", "lavfi", "-i", "color=s=32x32:r=1:d=420", "-video_track_timescale",
        "90000", "-c:v", "libx264", "-threads", "1", str(tmp_path / "cut-0000.mp4"),
    )
    with wave.open(str(tmp_path / "cut-0000.wav"), "wb") as wav:
        wav.setparams((2, 2, 48_000, 0, "NONE", "NONE"))
        wav.writeframes(bytes(48_000 * 4))
    _write(tmp_path / "captions.srt", "1\n00:00:00,100 --> 00:00:00,700\nWords.\n")
    markers = {0: "Opening", 60_000: "Rehearsal", 185_000: "Deploy", 300_000: "Lesson"}
    _assemble(tmp_path, tmp_path, edit, markers, None, True)
    actual = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_chapters", "-of", "json",
        str(tmp_path / "video.mp4"),
    ], timeout=30))
    assert [
        (round(float(c["start_time"]) * 1000), c["tags"]["title"])
        for c in actual["chapters"]
    ] == list(markers.items())


@pytest.mark.backend
@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="native media tools absent",
)
def test_narration_keeps_the_last_partial_block_across_cuts(tmp_path: Path) -> None:
    import struct

    from democreate.export._edit_render import _probe
    from democreate.export.edit import render_edit

    desk, voice = tmp_path / "desk.mp4", tmp_path / "voice.wav"
    _motion(desk, tone=340)
    # The silent bed joins 17 and 13 frames. Neither cut aligns with a
    # 1,024-sample block. Only the last 896 samples of narration are audible.
    recipe = _recipe(
        tmp_path / "cuts.json",
        {"source": "desk", "start_ms": 0, "end_ms": 567},
        {"source": "desk", "start_ms": 700, "end_ms": 1133},
    )
    samples = 48_000
    tail = samples % 1024
    with wave.open(str(voice), "wb") as wav:
        wav.setparams((1, 2, samples, 0, "NONE", "NONE"))
        wav.writeframes(bytes(2 * (samples - tail)))
        cycle = struct.pack("<32h", *([8000] * 16 + [-8000] * 16))
        wav.writeframes(cycle * (tail // 32))

    output = tmp_path / "master"
    result = render_edit(recipe, output, desk=desk, narration=voice, preset="ultrafast")
    assert [cut["frames"] for cut in result["cuts"]] == [17, 13]
    movie = output / "video.mp4"
    audio = _probe(movie).audio
    assert audio["time_base"] == "1/48000"
    assert int(audio["duration_ts"]) == samples

    decoded = tmp_path / "decoded.wav"
    _ffmpeg("-i", str(movie), "-map", "0:a:0", "-ac", "1", str(decoded))
    with wave.open(str(decoded), "rb") as wav:
        wav.setpos(samples - 240)
        last = struct.unpack("<240h", wav.readframes(240))
    assert max(map(abs, last)) > 1000


@pytest.mark.backend
@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="native media tools absent")
def test_preserve_delayed_audio_and_verify_single_frame(tmp_path: Path) -> None:
    from democreate.export._edit_recipe import _load_edit
    from democreate.export._edit_render import _encode_cut, _probe
    from democreate.export.edit import render_edit

    delayed = tmp_path / "delayed.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=0.7",
        "-itsoffset", "0.2", "-f", "lavfi", "-i", "sine=f=500:r=48000:d=0.5",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(delayed),
    )
    edit = _load_edit(_recipe(
        tmp_path / "delayed-cut.json", {"source": "program", "start_ms": 50, "end_ms": 600},
    ))
    _encode_cut(edit.clips[0], edit.offsets, {"program": _probe(delayed)}, tmp_path, "delay", "ultrafast")
    with wave.open(str(tmp_path / "delay.wav"), "rb") as wav:
        assert wav.readframes(4800) == bytes(4800 * 4)
        wav.setpos(12000)
        assert wav.readframes(1200) != bytes(1200 * 4)

    still = _recipe(tmp_path / "still.json", {"source": "desk", "start_ms": 0, "end_ms": 34})
    result = render_edit(still, tmp_path / "still", desk=delayed, preset="ultrafast")
    assert result["frames"] == 1
    assert result["quality"]["silent"] is True

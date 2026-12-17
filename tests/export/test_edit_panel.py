"""Exercise the edit clock, actual pixels, muxed credit tags and separate audio."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

EXAMPLE = Path(__file__).resolve().parents[2] / "examples/fourcast-panels.json"


def _example() -> dict[str, Any]:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def _write(path: Path, data: dict[str, Any]) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_panel_example_and_native_filters(tmp_path: Path) -> None:
    from PIL import Image

    from democreate.export._edit_panel import _layers, _plan_panels
    from democreate.export._edit_recipe import _load_edit
    from democreate.export.edit import _resolve

    edit = _load_edit(EXAMPLE)
    cues, chapters = _resolve(edit, None, None)
    panel = _plan_panels(edit, cues)[0]
    assert chapters == {0: edit.title}
    assert edit.frames == 270
    assert [row.first_frame for row in panel.rows] == [21, 93, 176]
    assert panel.end_frame == 264
    layers = _layers(panel, tmp_path)
    assert len(layers) == 7
    back, stripe, ring = layers[:3]
    assert "pow(" in stripe[1] and "pow(" not in back[1]
    assert "lt(round(t*30),93)" in ring[1]
    with Image.open(back[0]) as image:
        assert image.size == (664, 580)
    with Image.open(ring[0]) as image:
        assert image.getpixel((40, 40))[3] == 0  # target remains visible


def test_second_cut_rounding_and_reduced_motion(tmp_path: Path) -> None:
    from democreate.export._edit_panel import _layers, _plan_panels
    from democreate.export._edit_recipe import _load_edit

    data = _example()
    clip = data["clips"][0]
    clip["card_ms"] = 0
    data["clips"].insert(0, {"source": "desk", "start_ms": 10, "end_ms": 61})
    panel = clip["panel"]
    panel.update(side="right", motion="cut")
    del panel["end_ms"]
    del panel["rows"][1]["focus"]
    del panel["rows"][1]["caption"]
    panel["rows"][1]["at_ms"] = 125
    data["captions"][0]["start_ms"] = 67
    edit = _load_edit(_write(tmp_path / "card.json", data))
    resolved = _plan_panels(edit, edit.captions)[2]
    assert [row.first_frame for row in resolved.rows] == [2, 6, 176]
    assert resolved.end_frame == edit.frames
    layers = _layers(resolved, tmp_path)
    assert len(layers) == 6
    assert "x=1192" in layers[0][1]
    assert all("pow(" not in graph for _, graph in layers)
    assert "gte(round(t*30),4)" in layers[3][1]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"rows": []}, "at least one"),
        ({"rows": [{}] * 5}, "at most 4"),
        ({"side": "center"}, "side"),
        ({"motion": "zoom"}, "motion"),
        ({"end_ms": 700}, "reveals"),
        ({"heading": " "}, "heading"),
        ({"filter": "debug"}, "unknown keys"),
    ],
)
def test_invalid_panel(tmp_path: Path, change: dict, message: str) -> None:
    from democreate.export._edit_panel import _plan_panels
    from democreate.export._edit_recipe import _load_edit

    data = _example()
    data["clips"][0]["panel"].update(change)
    edit = _load_edit(_write(tmp_path / "edit.json", data))
    with pytest.raises(ValueError, match=message):
        _plan_panels(edit, edit.captions)


@pytest.mark.parametrize(
    ("timing", "message"),
    [
        ({}, "exactly one"),
        ({"at_ms": 700, "caption": 1}, "exactly one"),
        ({"caption": 6}, "final cues"),
        ({"caption": True}, "panel caption"),
        ({"caption": 2}, "reveals"),
        ({"at_ms": 10}, "reveals"),
        ({"at_ms": 3099}, "reveals"),
        ({"at_ms": 720, "focus": {"x": 1001, "y": 10}}, "integer"),
    ],
)
def test_invalid_row(tmp_path: Path, timing: dict, message: str) -> None:
    from democreate.export._edit_panel import _plan_panels
    from democreate.export._edit_recipe import _load_edit

    data = _example()
    first = data["clips"][0]["panel"]["rows"][0]
    del first["caption"]
    first.update(timing)
    edit = _load_edit(_write(tmp_path / "edit.json", data))
    with pytest.raises(ValueError, match=message):
        _plan_panels(edit, edit.captions)


def test_collision_and_text_fit(tmp_path: Path) -> None:
    from democreate.export._edit_panel import _layers, _plan_panels
    from democreate.export._edit_recipe import _load_edit

    data = _example()
    clip = data["clips"][0]
    clip["emphasis"] = {"x": 50, "y": 50}
    recipe = tmp_path / "edit.json"
    edit = _load_edit(_write(recipe, data))
    with pytest.raises(ValueError, match="cursor"):
        _plan_panels(edit, edit.captions)
    clip["emphasis"]["cursor"] = False
    clip["panel"]["side"] = "right"
    clip["inset"] = "program"
    edit = _load_edit(_write(recipe, data))
    with pytest.raises(ValueError, match="side"):
        _plan_panels(edit, edit.captions)
    clip["panel"]["side"] = "left"
    clip["panel"]["source"] = "W" * 54
    edit = _load_edit(_write(recipe, data))
    with pytest.raises(ValueError, match="too wide"):
        _layers(_plan_panels(edit, edit.captions)[0], tmp_path)


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"stems": 1}, "boolean"),
        ({"stems": True}, "source audio"),
        ({"metadata": {"title": "Duplicate"}}, "unknown keys"),
        ({"metadata": {"copyright": "one\ntwo"}}, "copyright"),
    ],
)
def test_delivery_options(tmp_path: Path, options: dict, message: str) -> None:
    from democreate.export._edit_recipe import _load_edit

    with pytest.raises(ValueError, match=message):
        _load_edit(_write(tmp_path / "recipe.json", {**_example(), **options}))


def test_undisclosed_stems_and_missing_voice(tmp_path: Path) -> None:
    from democreate.errors import RenderError
    from democreate.export.edit import _verify_inputs, render_edit

    with pytest.raises(ValueError, match="unexpected report audio_tracks"):
        _verify_inputs({"audio_tracks": []}, EXAMPLE, None, None, None)
    data = _example()
    data["stems"] = True
    data["clips"][0]["audio"] = "desk"
    with pytest.raises(RenderError, match="--narration"):
        render_edit(_write(tmp_path / "stems.json", data), tmp_path / "new")


def test_stream_contract() -> None:
    from democreate.errors import RenderError
    from democreate.export._edit_recipe import _TRACK_NAMES
    from democreate.export._edit_render import _check_tracks

    streams: list[dict[str, Any]] = [
        {
            "codec_name": "aac", "channels": 2, "sample_rate": "48000",
            "tags": {"handler_name": name}, "disposition": {"default": int(i == 0)},
            "start_time": "0", "duration": "1",
        }
        for i, name in enumerate(_TRACK_NAMES)
    ]
    _check_tracks(streams, 1.0)
    for change in [
        {"tags": {}}, {"duration": "0.8"}, {"duration": "nan"}, {"start_time": "0.1"},
        {"codec_name": "mp3"}, {"channels": 1}, {"disposition": {"default": 1}},
        {"sample_rate": "24000"},
    ]:
        with pytest.raises(RenderError, match="Narration only"):
            _check_tracks([*streams[:2], {**streams[2], **change}], 1.0)


def _ffmpeg(*args: str) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", *args], check=True, timeout=60,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
    ).stdout


@pytest.mark.backend
@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="media tools absent",
)
def test_native_panel_and_separate_audio(tmp_path: Path) -> None:
    from democreate.errors import RenderError
    from democreate.export.edit import render_edit, verify_edit

    program = tmp_path / "program.mp4"
    voice = tmp_path / "voice.wav"
    _ffmpeg(
        "-f", "lavfi", "-i", "color=c=0x24272d:s=320x180:r=30:d=1",
        "-f", "lavfi", "-i", "sine=f=320:r=48000:d=1",
        "-c:v", "libx264", "-threads", "2", "-c:a", "aac", str(program),
    )
    _ffmpeg("-f", "lavfi", "-i", "sine=f=580:r=24000:d=0.6", str(voice))
    data = _example()
    data.update(stems=True, narration_delay_ms=80, poster_ms=600)
    data["metadata"].update(date="2026-12-16", copyright="Demo authors")
    clip = data["clips"][0]
    clip.update(source="program", end_ms=1000, card_ms=0)
    clip["panel"]["end_ms"] = 900
    for i, cue in enumerate(data["captions"]):
        cue.update(start_ms=80 + i * 300, end_ms=340 + i * 300)
    recipe = _write(tmp_path / "recipe.json", data)
    output = tmp_path / "master"
    report = render_edit(recipe, output, program=program, narration=voice, preset="ultrafast")
    result = verify_edit(output, recipe=recipe)
    assert result["provenance"]["recipe"] == "timeline_and_sha256"
    assert report["audio_tracks"] == ["Narrated mix", "Source audio", "Narration only"]
    assert set(result["stem_volume_db"]) == {"Source audio", "Narration only"}
    assert report["metadata"] == data["metadata"]
    # Decode a region around the first focus. Its ring appears only for
    # frames 3..11, disappearing on the next row's exact reveal frame.
    video = str(output / "video.mp4")
    pixels = _ffmpeg(
        "-i", video, "-vf", "crop=80:80:1208:230", "-pix_fmt", "rgb24",
        "-f", "rawvideo", "pipe:1",
    )
    size = 80 * 80 * 3
    assert len(pixels) == 30 * size
    red = [max(pixels[i * size:(i + 1) * size:3]) for i in range(30)]
    assert [i for i, peak in enumerate(red) if peak > 160] == list(range(3, 12))
    # The raw voice track starts with the authored delay, unlike the bed.
    pcm = [
        _ffmpeg("-i", video, "-map", f"0:a:{i}", "-ac", "1", "-f", "s16le", "pipe:1")
        for i in range(3)
    ]
    assert len(set(pcm)) == 3
    assert not any(pcm[2][:4000]) and any(pcm[1][:4000])
    path = output / "report.json"
    _write(path, {**report, "panels": []})
    with pytest.raises(RenderError, match="report panels"):
        verify_edit(output, recipe=recipe)
    _write(path, {**report, "metadata": {"artist": "Different"}})
    with pytest.raises(RenderError, match="metadata differs"):
        verify_edit(output)
    _write(path, {k: v for k, v in report.items() if k != "audio_tracks"})
    with pytest.raises(RenderError, match="audio track count"):
        verify_edit(output)


@pytest.mark.backend
@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="media tools absent",
)
def test_fractional_seek_and_card_end_share_the_display_clock(tmp_path: Path) -> None:
    from democreate.export.edit import render_edit

    desk = tmp_path / "desk.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "color=c=0x808080:s=320x180:r=30:d=1",
        "-c:v", "libx264", "-threads", "2", str(desk),
    )
    clips = []
    for start, onset, card in ((10, 33, 0), (510, 67, 67)):
        clips.append({
            "source": "desk", "start_ms": start, "end_ms": start + 400,
            "chapter": "Clock", "card_ms": card,
            "panel": {
                "heading": "Cut clock", "source": "Rendered output",
                "rows": [{
                    "at_ms": onset, "label": "Delay", "value": f"{onset} ms",
                    "detail": "Starts on a rounded frame boundary.",
                    "focus": {"x": 750, "y": 450},
                }],
            },
        })
    recipe = _write(tmp_path / "cut.json", dict(version=1, title="Two cuts", clips=clips))
    output = tmp_path / "delivery"
    report = render_edit(recipe, output, desk=desk, preset="ultrafast")
    assert [p["rows"][0]["first_frame"] for p in report["panels"]] == [1, 14]
    pixels = _ffmpeg(
        "-i", str(output / "video.mp4"), "-vf", "crop=100:100:1390:436",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
    )
    size = 100 * 100 * 3
    assert len(pixels) == 24 * size
    # The ring lives in the center of the crop and the chapter shade
    # covers every corner. Both cuts begin 10 ms after a source frame.
    rings = [i for i in range(24) if max(pixels[i * size:(i + 1) * size:3]) > 180]
    shaded = [i for i in range(24) if pixels[i * size] < 95]
    assert rings == [*range(1, 12), *range(14, 24)]
    assert shaded == [12, 13]


@pytest.mark.backend
@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="media tools absent",
)
def test_rounding_up_a_cut_cannot_unmute_later_audio(tmp_path: Path) -> None:
    import wave

    from democreate.export._edit_recipe import _load_edit
    from democreate.export._edit_render import _encode_cut, _probe

    program = tmp_path / "program.mkv"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=0.4",
        "-f", "lavfi", "-i", "sine=f=640:r=48000:d=0.3,adelay=60:all=1",
        "-c:v", "libx264", "-threads", "2", "-c:a", "pcm_s16le", str(program),
    )
    data = {"version": 1, "title": "Isolated source", "stems": True, "clips": [
        {"source": "program", "start_ms": 0, "end_ms": 51},
        {"source": "program", "start_ms": 51, "end_ms": 200, "audio": "mute"},
        {"source": "program", "start_ms": 200, "end_ms": 300},
    ]}
    edit = _load_edit(_write(tmp_path / "audio.json", data))
    media = _probe(program)
    for index, cut in enumerate(edit.clips):
        _encode_cut(
            cut, edit.offsets, {"program": media}, tmp_path, str(index), "ultrafast",
        )
        with wave.open(str(tmp_path / f"{index}.wav"), "rb") as wav:
            assert wav.getnframes() == 1600 * cut.frames
            # 51 ms resolves to 66.67 ms. The tone at 60 ms must never
            # appear in the first cut's padded tail or the muted cut.
            assert any(wav.readframes(wav.getnframes())) == (index == 2)

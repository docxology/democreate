"""Exercise browser recipe validation and optional, real viewport recordings."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest


def _recipe(tmp_path: Path, **overrides: Any) -> Path:
    path = tmp_path / "steps.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "steps": [{"action": "navigate", "url": "https://example.com"}],
                **overrides,
            }
        ),
        encoding="utf-8",
    )
    return path


def test_example_and_redacted_event() -> None:
    from democreate.capture.recording import _load_recipe, _redacted_event

    example = Path(__file__).resolve().parents[2] / "examples/fourcast-browser.json"
    recipe = _load_recipe(example)
    assert recipe.viewport == {"width": 1280, "height": 720}
    assert [step["action"] for step in recipe.steps][:3] == [
        "navigate",
        "assert_visible",
        "assert_text",
    ]
    assert _redacted_event(recipe.steps[2], 3, 240, 260) == {
        "step": 3,
        "action": "assert_text",
        "start_ms": 240,
        "end_ms": 260,
        "status": "passed",
    }
    event = _redacted_event({"action": "click_xy", "x": 15, "y": 30}, 4, 300, 310)
    assert (event["x"], event["y"]) == (15, 30)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"version": True}, "version-1"),
        ({"viewport": {"width": 1279, "height": 720}}, "even dimensions"),
        ({"viewport": []}, "even dimensions"),
        ({"timeout_ms": 30_001}, "timeout_ms"),
        ({"tail_ms": True}, "tail_ms"),
        ({"steps": []}, "1–500 steps"),
        ({"steps": [{"action": "wait", "ms": 100}]}, "must navigate"),
        ({"notes": "SYNTHETIC_PRIVATE_VALUE"}, "version-1"),
    ],
)
def test_recipe_rejects_invalid_envelope(
    tmp_path: Path, overrides: dict[str, Any], message: str
) -> None:
    from democreate.capture.recording import _load_recipe
    from democreate.errors import CaptureError

    with pytest.raises(CaptureError, match=message) as failure:
        _load_recipe(_recipe(tmp_path, **overrides))
    assert "SYNTHETIC_PRIVATE_VALUE" not in str(failure.value)


@pytest.mark.parametrize(
    "step",
    [
        42,
        {"action": []},
        {"action": "SYNTHETIC_PRIVATE_VALUE"},
        {"action": "navigate", "url": "javascript:alert('SYNTHETIC_PRIVATE_VALUE')"},
        {"action": "navigate", "url": "http://SYNTHETIC_PRIVATE_VALUE@example.test"},
        {"action": "navigate", "url": "https://[SYNTHETIC_PRIVATE_VALUE"},
        {"action": "navigate", "url": "https://example.test/SYNTHETIC PRIVATE VALUE"},
        {"action": "navigate", "url": "file://SYNTHETIC_PRIVATE_VALUE/path"},
        {"action": "navigate", "url": True},
        {"action": "click", "selector": " "},
        {"action": "click", "selector": "#button", "extra": "SYNTHETIC_PRIVATE_VALUE"},
        {"action": "click_xy", "x": 1280, "y": 54},
        {"action": "click_xy", "x": 60, "y": True},
        {"action": "scroll", "dx": -10001, "dy": 500},
        {"action": "scroll", "dx": 200, "dy": 10001},
        {"action": "wait", "ms": -1},
        {"action": "fill", "selector": "#input", "value": {"SYNTHETIC_PRIVATE_VALUE": 1}},
        {"action": "fill", "selector": "#input", "value": "\ud800"},
        {"action": "assert_text", "selector": "h1", "text": False},
    ],
)
def test_recipe_rejects_bad_steps_without_echoing_input(tmp_path: Path, step: Any) -> None:
    from democreate.capture.recording import _load_recipe
    from democreate.errors import CaptureError

    with pytest.raises(CaptureError, match="step 2") as failure:
        _load_recipe(
            _recipe(
                tmp_path,
                steps=[{"action": "navigate", "url": "https://example.test"}, step],
            )
        )
    assert "SYNTHETIC_PRIVATE_VALUE" not in str(failure.value)


def test_recipe_rejects_duplicate_malformed_or_oversized_json(tmp_path: Path) -> None:
    from democreate.capture.recording import _load_recipe
    from democreate.errors import CaptureError

    path = tmp_path / "steps.json"
    with pytest.raises(CaptureError, match="readable"):
        _load_recipe(path)
    path.write_bytes(b'{"version":1,"version":1}')
    with pytest.raises(CaptureError, match="duplicate"):
        _load_recipe(path)
    path.write_bytes(b"{\xff")
    with pytest.raises(CaptureError, match="UTF-8 JSON"):
        _load_recipe(path)
    path.write_bytes(b" " * (256 * 1024 + 1))
    with pytest.raises(CaptureError, match="256 KiB"):
        _load_recipe(path)


def test_record_refuses_existing_and_dangling_output(tmp_path: Path) -> None:
    from democreate.capture.recording import record_viewport
    from democreate.errors import CaptureError

    output = tmp_path / "output"
    output.mkdir()
    with pytest.raises(CaptureError, match="fresh directory"):
        record_viewport(_recipe(tmp_path), output)
    output.rmdir()
    output.symlink_to(tmp_path / "absent")
    with pytest.raises(CaptureError, match="fresh directory"):
        record_viewport(_recipe(tmp_path), output)


def test_missing_optional_backend_keeps_destination_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from democreate.capture import recording
    from democreate.errors import BackendUnavailableError

    monkeypatch.setattr(recording, "_have", lambda dep: False)
    output = tmp_path / "fresh"
    with pytest.raises(BackendUnavailableError, match="browser"):
        recording.record_viewport(_recipe(tmp_path), output)
    assert not output.exists()


@pytest.mark.backend
def test_real_viewport_has_motion_and_safe_timestamped_events(tmp_path: Path) -> None:
    from democreate.capture.recording import record_viewport
    from democreate.errors import BackendUnavailableError

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg is required to decode the captured motion")
    fixture = tmp_path / "SYNTHETIC_REDACTED_URL.html"
    fixture.write_text(
        """
        <style>body { background: white; min-height: 300px }</style>
        <label>Demo input <input id="SYNTHETIC_REDACTED_SELECTOR"></label>
        <button id="run" onclick="
            document.body.style.background = 'black';
            document.body.style.color = 'white';
            document.querySelector('#message').textContent =
                document.querySelector('input').value + '  confirmed';
        ">Run</button>
        <p id="message">Ready</p>
        """,
        encoding="utf-8",
    )
    steps = [
        {"action": "navigate", "url": fixture.as_uri()},
        {"action": "assert_visible", "selector": "#message"},
        {"action": "wait", "ms": 240},
        {
            "action": "fill",
            "selector": "#SYNTHETIC_REDACTED_SELECTOR",
            "value": "SYNTHETIC_REDACTED_VALUE",
        },
        {"action": "click", "selector": "#run"},
        {"action": "assert_text", "selector": "#message", "text": "SYNTHETIC_REDACTED_VALUE confirmed"},
        {"action": "click_xy", "x": 305, "y": 165},
        {"action": "scroll", "dx": 0, "dy": 40},
    ]
    settings = {
        "viewport": {"width": 320, "height": 180},
        "timeout_ms": 1200,
        "tail_ms": 240,
        "steps": steps,
    }
    output = tmp_path / "capture"
    try:
        report = record_viewport(_recipe(tmp_path, **settings), output)
    except BackendUnavailableError as exc:
        pytest.skip(str(exc))
    assert {path.name for path in output.iterdir()} == {"viewport.webm", "events.json"}
    logged = (output / "events.json").read_text(encoding="utf-8")
    assert report == json.loads(logged)
    assert report["clock"] == "monotonic_since_page_ready"
    assert "SYNTHETIC_REDACTED" not in logged
    assert report["viewport"] == settings["viewport"]
    events = report["events"]
    assert [event["action"] for event in events] == [step["action"] for step in steps]
    assert [event["step"] for event in events] == list(range(1, len(steps) + 1))
    bounds = [time for event in events for time in (event["start_ms"], event["end_ms"])]
    assert bounds == sorted(bounds)
    assert events[2]["end_ms"] - events[2]["start_ms"] >= 200
    assert report["duration_ms"] - events[-1]["end_ms"] >= 200
    assert all(event["status"] == "passed" for event in events)
    decoded = subprocess.run(
        [
            ffmpeg,
            "-v", "error", "-nostdin", "-i", str(output / "viewport.webm"),
            "-vf", "scale=1:1,format=gray", "-f", "rawvideo", "-",
        ],
        capture_output=True,
        check=True,
        stdin=subprocess.DEVNULL,
        timeout=10,
    ).stdout
    assert len(decoded) >= 8
    assert max(decoded) > 180
    assert min(decoded) < 80


@pytest.mark.backend
def test_failed_assertion_leaves_no_output_or_sensitive_error(tmp_path: Path) -> None:
    from democreate.capture.recording import record_viewport
    from democreate.errors import BackendUnavailableError, CaptureError

    fixture = tmp_path / "safe.html"
    fixture.write_text("<p hidden>SYNTHETIC_REDACTED_TEXT</p>", encoding="utf-8")
    recipe = _recipe(
        tmp_path,
        timeout_ms=200,
        steps=[
            {"action": "navigate", "url": fixture.as_uri()},
            {"action": "assert_text", "selector": "p", "text": "SYNTHETIC_REDACTED_TEXT"},
        ],
    )
    output = tmp_path / "failed"
    try:
        with pytest.raises(CaptureError, match=r"^browser step 2 \(assert_text\) failed$"):
            record_viewport(recipe, output)
    except BackendUnavailableError as exc:
        pytest.skip(str(exc))
    assert not output.exists()
    assert not list(tmp_path.glob(".democreate-browser-*"))


def test_record_cli_refuses_protocol_debug_without_echoing_recipe(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from democreate.cli import app

    path = tmp_path / "capture.json"
    marker = "sensitive-local-fixture"
    path.write_text(json.dumps({
        "version": 1,
        "steps": [{"action": "navigate", "url": f"https://example.test/?query={marker}"}],
    }), encoding="utf-8")
    output = tmp_path / "recording"
    result = CliRunner().invoke(
        app, ["edit", "record", str(path), "--output", str(output)], env={"DEBUGP": ""},
    )
    assert result.exit_code == 1
    assert marker not in result.output
    assert "clear DEBUG" in result.output
    assert not output.exists()

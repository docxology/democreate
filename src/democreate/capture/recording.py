"""Record one Playwright viewport and a data-minimized interaction timeline."""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from ..errors import BackendUnavailableError, CaptureError
from .browser import _have

if TYPE_CHECKING:
    from playwright.async_api import Page

__all__ = ["record_viewport"]

_MAX_RECIPE_BYTES = 256 * 1024
_STEP_FIELDS = {
    "navigate": {"url"},
    "click": {"selector"},
    "click_xy": {"x", "y"},
    "fill": {"selector", "value"},
    "scroll": {"dx", "dy"},
    "wait": {"ms"},
    "assert_visible": {"selector"},
    "assert_text": {"selector", "text"},
}


@dataclass(frozen=True)
class _Recipe:
    viewport: dict[str, int]
    timeout_ms: int
    tail_ms: int
    steps: list[dict[str, Any]]


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise CaptureError("browser recipe contains a duplicate JSON field")
    return result


def _integer(value: Any, lower: int, upper: int) -> bool:
    return type(value) is int and lower <= value <= upper


def _url(value: str) -> bool:
    if not value or any(char.isspace() or ord(char) < 32 for char in value):
        return False
    try:
        url = urlsplit(value)
        if url.scheme in {"http", "https"}:
            return bool(url.hostname) and url.username is None and url.password is None
        return (
            url.scheme == "file"
            and url.netloc in {"", "localhost"}
            and url.path.startswith("/")
        )
    except ValueError:
        return False


def _validate_step(step: Any, index: int, viewport: dict[str, int]) -> None:
    failure = f"invalid browser recipe step {index}"
    if not isinstance(step, dict) or not isinstance(step.get("action"), str):
        raise CaptureError(failure)
    action = step["action"]
    fields = _STEP_FIELDS.get(action)
    if fields is None or set(step) != fields | {"action"}:
        raise CaptureError(failure)
    if "selector" in fields and (
        not isinstance(step["selector"], str) or not step["selector"].strip()
    ):
        raise CaptureError(f"{failure}: a nonempty selector is required")
    if action == "navigate" and (
        not isinstance(step["url"], str) or not _url(step["url"])
    ):
        raise CaptureError(f"{failure}: a local file or HTTP(S) URL is required")
    if action == "click_xy" and not (
        _integer(step["x"], 0, viewport["width"] - 1)
        and _integer(step["y"], 0, viewport["height"] - 1)
    ):
        raise CaptureError(f"{failure}: click is outside the viewport")
    if action == "scroll" and not (
        _integer(step["dx"], -10_000, 10_000)
        and _integer(step["dy"], -10_000, 10_000)
    ):
        raise CaptureError(f"{failure}: scroll offsets must be integers within ±10000")
    if action == "wait" and not _integer(step["ms"], 0, 30_000):
        raise CaptureError(f"{failure}: wait must be 0–30000 ms")
    if action == "fill" and not isinstance(step["value"], str):
        raise CaptureError(f"{failure}: fill value must be a string")
    if action == "assert_text" and not isinstance(step["text"], str):
        raise CaptureError(f"{failure}: expected text must be a string")
    try:
        for field in fields:
            if isinstance(step[field], str):
                step[field].encode("utf-8")
    except UnicodeError:
        raise CaptureError(f"{failure}: text must be valid Unicode") from None


def _load_recipe(path: Path) -> _Recipe:
    try:
        with path.open("rb") as raw:
            contents = raw.read(_MAX_RECIPE_BYTES + 1)
        if len(contents) > _MAX_RECIPE_BYTES:
            raise CaptureError("browser recipe exceeds 256 KiB")
        data = json.loads(contents.decode("utf-8"), object_pairs_hook=_object)
    except (OSError, ValueError, RecursionError):
        raise CaptureError("browser recipe must be readable UTF-8 JSON") from None
    if (
        not isinstance(data, dict)
        or not _integer(data.get("version"), 1, 1)
        or set(data) - {"version", "viewport", "timeout_ms", "tail_ms", "steps"}
    ):
        raise CaptureError("expected a version-1 browser recipe")
    viewport = data.get("viewport", {"width": 1280, "height": 720})
    if (
        not isinstance(viewport, dict)
        or set(viewport) != {"width", "height"}
        or not _integer(viewport["width"], 160, 1920)
        or not _integer(viewport["height"], 90, 1080)
        or viewport["width"] % 2
        or viewport["height"] % 2
    ):
        raise CaptureError("viewport must use even dimensions within 160×90–1920×1080")
    timeout_ms = data.get("timeout_ms", 5000)
    tail_ms = data.get("tail_ms", 750)
    if not _integer(timeout_ms, 100, 30_000) or not _integer(tail_ms, 100, 10_000):
        raise CaptureError("timeout_ms must be 100–30000 and tail_ms must be 100–10000")
    steps = data.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= 500:
        raise CaptureError("browser recipe must contain 1–500 steps")
    for index, step in enumerate(steps, 1):
        _validate_step(step, index, viewport)
    if steps[0]["action"] != "navigate":
        raise CaptureError("first browser recipe step must navigate")
    return _Recipe(viewport, timeout_ms, tail_ms, steps)


async def _perform(page: Page, step: dict[str, Any], timeout: int) -> None:  # pragma: no cover - native adapter
    from playwright.async_api import expect

    match step["action"]:
        case "navigate":
            response = await page.goto(step["url"], wait_until="domcontentloaded")
            if response is not None and response.status >= 400:
                raise AssertionError("navigation received an HTTP error")
        case "click":
            await page.locator(step["selector"]).click()
        case "click_xy":
            await page.mouse.click(step["x"], step["y"])
        case "fill":
            await page.locator(step["selector"]).fill(step["value"])
        case "scroll":
            await page.mouse.wheel(step["dx"], step["dy"])
        case "wait":
            await page.wait_for_timeout(step["ms"])
        case "assert_visible":
            await expect(page.locator(step["selector"])).to_be_visible(timeout=timeout)
        case "assert_text":
            visible = page.locator(step["selector"]).and_(page.locator("css=:visible"))
            await expect(visible).to_have_text(step["text"], timeout=timeout)


def _redacted_event(
    step: dict[str, Any], index: int, start_ms: int, end_ms: int
) -> dict[str, Any]:
    event = {
        "step": index,
        "action": step["action"],
        "start_ms": start_ms,
        "end_ms": end_ms,
        "status": "passed",
    }
    if step["action"] == "click_xy":
        event.update(x=step["x"], y=step["y"])
    return event


async def _record(recipe: _Recipe, directory: Path) -> dict[str, Any]:  # pragma: no cover - native adapter
    from playwright.async_api import Error, ViewportSize, async_playwright

    viewport: ViewportSize = {"width": recipe.viewport["width"], "height": recipe.viewport["height"]}
    events = []
    try:
        async with async_playwright() as playwright, AsyncExitStack() as stack:
            browser = await playwright.chromium.launch(headless=True)
            stack.push_async_callback(browser.close)
            context = await browser.new_context(
                viewport=viewport,
                device_scale_factor=1,
                record_video_dir=directory / "raw",
                record_video_size=viewport,
                accept_downloads=False,
            )
            try:
                context.set_default_timeout(recipe.timeout_ms)
                page = await context.new_page()
                video = page.video
                origin = monotonic_ns()

                def elapsed() -> int:
                    return (monotonic_ns() - origin) // 1_000_000

                for index, step in enumerate(recipe.steps, 1):
                    start_ms = elapsed()
                    try:
                        await _perform(page, step, recipe.timeout_ms)
                    except (Error, AssertionError):
                        raise CaptureError(
                            f"browser step {index} ({step['action']}) failed"
                        ) from None
                    events.append(_redacted_event(step, index, start_ms, elapsed()))
                await page.wait_for_timeout(recipe.tail_ms)
                duration_ms = elapsed()
            finally:
                await context.close()
            if video is None:
                raise CaptureError("browser did not produce a viewport recording")
            raw_video = Path(await video.path())
    except Error as exc:
        message = str(exc).lower()
        if "executable doesn't exist" in message or "playwright install" in message:
            raise BackendUnavailableError(
                "playwright Chromium and FFmpeg (run `playwright install chromium`)",
                extra="browser",
            ) from None
        raise CaptureError("browser failed to start or finalize recording") from None

    staged_video = directory / "out" / "viewport.webm"
    with raw_video.open("rb") as stream:
        if stream.read(4) != b"\x1a\x45\xdf\xa3":
            raise CaptureError("browser did not produce a WebM viewport recording")
    raw_video.rename(staged_video)
    return {
        "version": 1,
        "viewport": viewport,
        "clock": "monotonic_since_page_ready",
        "duration_ms": duration_ms,
        "events": events,
    }


def _check_output_environment() -> None:
    # Both native driver traces and Python protocol tracing can print the
    # original arguments, bypassing the command's redacted event writer.
    if "DEBUGP" in os.environ or os.environ.get("DEBUG", "").strip() or os.environ.get("PWDEBUG", "").strip():
        raise CaptureError("clear DEBUG, DEBUGP and PWDEBUG to record redacted events")


def _fresh_output(path: Path) -> None:
    if path.exists() or path.is_symlink():
        raise CaptureError("browser capture output must be a fresh directory")


def record_viewport(recipe: Path, output: Path) -> dict[str, Any]:
    """Record a continuous viewport WebM and a redacted step timeline.

    Args:
        recipe: UTF-8 JSON instructions that act on a fresh Chromium page.
        output: A fresh directory for viewport.webm and events.json.

    Returns:
        The timeline written to events.json. Its monotonic timestamps describe
        action intervals since page readiness, an approximate video timebase.

    Raises:
        BackendUnavailableError: Playwright or its capture tools are missing.
        CaptureError: The recipe, browser session, or output could not complete.
    """
    instructions = _load_recipe(recipe)
    _fresh_output(output)
    _check_output_environment()
    if not _have("playwright"):
        raise BackendUnavailableError("playwright", extra="browser")
    try:  # pragma: no cover - native adapter
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".democreate-browser-", dir=output.parent) as tmp:
            directory = Path(tmp)
            stage = directory / "out"
            stage.mkdir()
            # The async transport avoids the sync API's native greenlet stack.
            timeline = asyncio.run(_record(instructions, directory))
            (stage / "events.json").write_text(
                json.dumps(timeline, indent=2) + "\n", encoding="utf-8"
            )
            _fresh_output(output)
            stage.rename(output)
    except OSError:  # pragma: no cover - native adapter
        raise CaptureError("browser recording could not be written") from None
    return timeline

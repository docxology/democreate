"""Resolve edit panels on the final caption clock and draw compact overlay layers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from ._edit_recipe import (
    _FPS,
    _Caption,
    _Clip,
    _Edit,
    _frame,
    _integer,
    _list,
    _ms,
    _object,
    _text,
)

__all__: list[str] = []

_WIDTH = 664
_HEADER = 112
_ROW = 132
_MARGIN = 64
_RED = "#ff7373"
_GRAY = "#c1c5cb"
_WHITE = "#f5f6f8"


@dataclass(frozen=True)
class _Row:
    first_frame: int
    label: str
    value: str
    detail: str
    focus: dict[str, int] | None


@dataclass(frozen=True)
class _Panel:
    clip_frame: int
    end_frame: int
    heading: str
    source: str
    side: str
    motion: str
    rows: list[_Row]


def _onset(ms: int) -> int:
    # Select the first *displayed millisecond* on or after the requested
    # instant. A rounded 67 ms chapter boundary still belongs to frame two.
    frame = _frame(ms)
    return frame + int(_ms(frame) < ms)


def _enable(first: int, end: int) -> str:
    """Evaluate half-open frame intervals on the composite output clock."""
    clock = f"round(t*{_FPS})"
    return f"enable='gte({clock},{first})*lt({clock},{end})'"


def _row(
    value: Any, clip: _Clip, cues: tuple[_Caption, ...],
) -> _Row:
    item = _object(value, "label value detail", "at_ms caption focus")
    if ("caption" in item) == ("at_ms" in item):
        raise ValueError("each panel row needs exactly one of caption or at_ms")
    if "caption" in item:
        number = _integer(item["caption"], "panel caption", 1, 20_000)
        if number > len(cues):
            raise ValueError("panel caption is missing from the final cues, check --captions")
        frame = _onset(cues[number - 1].start)
    else:
        frame = clip.first_frame + _onset(_integer(item["at_ms"], "panel at_ms"))
    focus = None
    if "focus" in item:
        point = _object(item["focus"], "x y")
        focus = {axis: _integer(point[axis], axis, 0, 1000) for axis in ("x", "y")}
        if clip.emphasis and clip.emphasis.cursor:
            raise ValueError("use either panel focus or the emphasis cursor")
    return _Row(
        frame, _text(item["label"], "label", 24),
        _text(item["value"], "value", 18), _text(item["detail"], "detail", 54),
        focus,
    )


def _plan_panels(edit: _Edit, cues: tuple[_Caption, ...]) -> dict[int, _Panel]:
    """Resolve one optional panel per cut after lesson and host cues have merged."""
    panels: dict[int, _Panel] = {}
    for clip in edit.clips:
        if clip.panel is None:
            continue
        item = _object(clip.panel, "heading source rows", "motion side end_ms")
        side = item.get("side", "left")
        if side not in ("left", "right") or (side == "right" and clip.inset):
            raise ValueError("panel side must be left or right, use left with an inset")
        motion = item.get("motion", "rise")
        if motion not in ("rise", "cut"):
            raise ValueError("panel motion must be rise or cut")
        rows = [_row(raw, clip, cues) for raw in _list(item["rows"], "panel rows", 4)]
        end = clip.first_frame + clip.frames
        if "end_ms" in item:
            end = clip.first_frame + _onset(
                _integer(item["end_ms"], "panel end_ms", 1, _ms(clip.frames))
            )
        if not rows:
            raise ValueError("a panel needs at least one row")
        minimum = clip.first_frame + _onset(clip.card_ms)
        for row in rows:
            if not minimum <= row.first_frame < end:
                raise ValueError(
                    "panel reveals must follow the card, increase by at least "
                    "one frame and fall inside the cut before the panel ends"
                )
            minimum = row.first_frame + 1
        panels[clip.first_frame] = _Panel(
            clip.first_frame, end, _text(item["heading"], "heading", 36),
            _text(item["source"], "source", 54), side, motion, rows,
        )
    return panels


def _line(
    draw: ImageDraw.ImageDraw, text: str, x: int, y: int, width: int,
    size: int, color: str, *, right: bool = False,
) -> None:
    """Fit with a readable floor. Never silently truncate a measured value."""
    while size >= 20:
        font = ImageFont.load_default(size=size)
        if font.getlength(text) <= width:
            draw.text((x, y), text, fill=color, font=font, anchor="rm" if right else "lm")
            return
        size -= 1
    raise ValueError("panel text too wide at 20 px, shorten the heading, row or source")


def _backplate(panel: _Panel) -> Image.Image:
    height = _HEADER + _ROW * len(panel.rows) + 72
    image = Image.new("RGBA", (_WIDTH, height))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, _WIDTH - 1, height - 1), radius=20,
                           fill=(15, 17, 21, 244), outline="#656870", width=2)
    draw.rectangle((32, 28, 112, 33), fill=_RED)
    _line(draw, panel.heading, 32, 72, 600, 42, _WHITE)
    for i in range(len(panel.rows) + 1):
        y = _HEADER + i * _ROW
        draw.line((32, y, _WIDTH - 32, y), fill="#484b51", width=2)
    _line(draw, panel.source, 32, height - 36, 600, 24, _GRAY)
    return image


def _stripe(row: _Row) -> Image.Image:
    image = Image.new("RGBA", (_WIDTH, _ROW))
    draw = ImageDraw.Draw(image)
    _line(draw, row.label, 32, 42, 296, 30, _WHITE)
    _line(draw, row.value, _WIDTH - 32, 42, 280, 40, _RED, right=True)
    _line(draw, row.detail, 32, 92, 600, 26, _GRAY)
    return image


def _ring() -> Image.Image:
    image = Image.new("RGBA", (80, 80))
    draw = ImageDraw.Draw(image)
    for pad, width, color in [(3, 10, "#15171b"), (5, 6, _RED), (9, 2, _WHITE)]:
        draw.ellipse((pad, pad, 79 - pad, 79 - pad), outline=color, width=width)
    return image


def _layers(panel: _Panel, root: Path) -> list[tuple[Path, str]]:
    """Write still sprites once per cut. Animate their placement on the video clock."""
    layers: list[tuple[Path, str]] = []

    def place(
        sprite: Image.Image, x: int, y: int, first: int, end: int, *, rise: bool = False,
    ) -> None:
        path = root / f"panel-{len(layers)}.png"
        sprite.save(path)
        begin, stop = first - panel.clip_frame, end - panel.clip_frame
        # Use the main video time, not the image demuxer's frame counter.
        clock = f"round(t*{_FPS})"
        offset = ""
        if rise and panel.motion == "rise":
            offset = f"+16*pow(max(0,1-({clock}-{begin})/7),2)"
        layers.append((
            path, f"overlay=x={x}:y='{y}{offset}':"
            f"{_enable(begin, stop)}",
        ))

    x = _MARGIN if panel.side == "left" else 1920 - _MARGIN - _WIDTH
    place(_backplate(panel), x, _MARGIN, panel.rows[0].first_frame, panel.end_frame)
    for i, row in enumerate(panel.rows):
        place(_stripe(row), x, _MARGIN + _HEADER + i * _ROW,
              row.first_frame, panel.end_frame, rise=True)
        if row.focus is not None:
            end = panel.rows[i + 1].first_frame if i + 1 < len(panel.rows) else panel.end_frame
            place(_ring(), round(row.focus["x"] * 1919 / 1000) - 40,
                  round(row.focus["y"] * 1079 / 1000) - 40, row.first_frame, end)
    return layers

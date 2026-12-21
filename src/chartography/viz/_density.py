"""Painting notes per second over time."""

from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageFont

from chartography.viz.theme import Theme

_WIDTH, _HEIGHT = 1200, 360
_LEFT, _RIGHT, _TOP, _BOTTOM = 56, 32, 72, 44
_SCALE = 3


def _step(highest: float, most: int, choices: tuple[int, ...]) -> int:
    """Pick the smallest round step that needs no more than so many lines."""
    return next((step for step in choices if highest / step <= most), choices[-1])


def paint_density(
    curve: list[tuple[float, float]], title: str, window: float, theme: Theme
) -> Image.Image:
    """Paint a density curve."""
    duration = max((time for time, _ in curve), default=0.0) or 1.0
    peak_time, peak = max(curve, key=lambda point: point[1], default=(0.0, 0.0))
    step = _step(peak, 5, (1, 2, 5, 10, 20, 50, 100))
    highest = max(math.ceil(peak / step), 1) * step
    bottom = _HEIGHT - _BOTTOM

    def x_at(time: float) -> float:
        return _LEFT + time / duration * (_WIDTH - _LEFT - _RIGHT)

    def y_at(nps: float) -> float:
        return bottom - nps / highest * (bottom - _TOP)

    image = Image.new("RGB", (_WIDTH, _HEIGHT), theme.background)
    draw = ImageDraw.Draw(image)
    small = ImageFont.load_default(12)
    draw.text((_LEFT, 14), title, fill=theme.text, font=ImageFont.load_default(18))
    note = f"Notes per second, averaged over {window:g} s"
    draw.text((_LEFT, 42), note, fill=theme.text, font=small)
    for value in range(0, highest + 1, step):
        y = y_at(value)
        draw.line((_LEFT, y, _WIDTH - _RIGHT, y), fill=theme.beat_line)
        draw.text((_LEFT - 8, y), str(value), fill=theme.text, font=small, anchor="rm")
    every = _step(duration, 12, (5, 10, 15, 30, 60, 120, 300, 600, 1800))
    for seconds in range(0, int(duration) + 1, every):
        label = f"{seconds // 60}:{seconds % 60:02}"
        draw.text((x_at(seconds), bottom + 10), label, fill=theme.text, font=small, anchor="mt")

    if curve:
        # Draw the curve larger and shrink it, so that its edges are smooth.
        size = (_WIDTH * _SCALE, _HEIGHT * _SCALE)
        line = [(x_at(time) * _SCALE, y_at(nps) * _SCALE) for time, nps in curve]
        mask = Image.new("L", size, 0)
        painter = ImageDraw.Draw(mask)
        base = bottom * _SCALE
        painter.polygon([(line[0][0], base), *line, (line[-1][0], base)], fill=40)
        painter.line(line, fill=255, width=2 * _SCALE, joint="curve")
        small_mask = mask.resize((_WIDTH, _HEIGHT), Image.Resampling.LANCZOS)
        image.paste(Image.new("RGB", image.size, theme.blue), mask=small_mask)

        x, y = x_at(peak_time), y_at(peak)
        draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=theme.blue, outline=theme.background)
        label = f"Peak {peak:.1f}"
        anchor = "rb" if x > _WIDTH - 120 else "lb"
        draw.text((x, y - 6), label, fill=theme.text, font=small, anchor=anchor)
    return image

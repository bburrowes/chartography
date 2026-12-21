"""Painting a highway row by row.

Notes and shading are painted larger than needed and shrunk, which makes their
edges smooth. Only one row is held at that size at a time. Text is added after.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from functools import partial
from typing import Final, cast

from PIL import Image, ImageColor, ImageDraw, ImageFont

from chartography.analysis.hopo import resolve
from chartography.analysis.starpower import StarPowerPath
from chartography.model import (
    AnyTrack,
    DrumFlag,
    DrumKit,
    DrumNote,
    DrumPad,
    Fret,
    FretNote,
    GHLFret,
    InstrumentFamily,
    NoteKind,
    PhraseKind,
    Song,
    TempoMap,
    Track,
)
from chartography.viz._running_score import RunningScore
from chartography.viz.layout import BELOW_ROW, Row, build_layout, grid_lines, lane_count
from chartography.viz.theme import Theme

_SCALE: Final = 3
_PAD: Final = 12  # Space painted around the lanes of a row.
_FRET_LANES: Final = {
    Fret.GREEN: 0,
    Fret.RED: 1,
    Fret.YELLOW: 2,
    Fret.BLUE: 3,
    Fret.ORANGE: 4,
}
_GHL_LANES: Final = {
    GHLFret.BLACK_1: 0,
    GHLFret.WHITE_1: 0,
    GHLFret.BLACK_2: 1,
    GHLFret.WHITE_2: 1,
    GHLFret.BLACK_3: 2,
    GHLFret.WHITE_3: 2,
}
_DARK: Final = "#1c1c1c"
_LIGHT: Final = "#ffffff"

_Span = tuple[int, int]
_Paint = Callable[[ImageDraw.ImageDraw], None]


class _Labels:
    """Text on one line that never overlaps."""

    def __init__(self, draw: ImageDraw.ImageDraw, y: int, limit: int) -> None:
        self._draw = draw
        self._y = y
        self._limit = limit
        self._used = -1.0

    def add(
        self, x: float, text: str, font: ImageFont.ImageFont | ImageFont.FreeTypeFont, fill: str
    ) -> None:
        """Write a label if there is room for it."""
        width = self._draw.textlength(text, font=font)
        if x < self._used or x + width > self._limit:
            return
        self._draw.text((x, self._y), text, fill=fill, font=font)
        self._used = x + width + 6


class HighwayPainter:
    """Paints one track."""

    def __init__(
        self,
        track: AnyTrack,
        tempo_map: TempoMap,
        song: Song | None,
        theme: Theme,
        start: int | None,
        end: int | None,
        path: StarPowerPath | None = None,
        score: RunningScore | None = None,
    ) -> None:
        self._track = track
        self._tempo_map = tempo_map
        self._song = song
        self._theme = theme
        self._path = path
        self._score = score
        self._layout = build_layout(track, tempo_map, theme=theme, start=start, end=end)
        self._height = theme.lane_height * (lane_count(track) - 1)
        self._width = self._layout.page_sizes[0][0]
        self._is_drums = track.key.instrument.family is InstrumentFamily.DRUMS
        self._kinds = [] if self._is_drums else resolve(cast(Track[FretNote], track), tempo_map)
        self._small = ImageFont.load_default(11)
        self._colours: dict[object, str] = {
            Fret.GREEN: theme.green,
            Fret.RED: theme.red,
            Fret.YELLOW: theme.yellow,
            Fret.BLUE: theme.blue,
            Fret.ORANGE: theme.orange,
            DrumPad.RED: theme.red,
            DrumPad.YELLOW: theme.yellow,
            DrumPad.BLUE: theme.blue,
            DrumPad.ORANGE: theme.orange,
            DrumPad.GREEN: theme.green,
        }

    # --- Pages

    def paint(self, title: str, summary: str) -> list[Image.Image]:
        """Paint every page."""
        theme = self._theme
        pages = [Image.new("RGB", size, theme.background) for size in self._layout.page_sizes]
        self._paint_header(pages[0], title, summary)
        held: list[int] = []  # Notes from earlier rows that are still sustained.
        index = 0
        notes = self._track.notes
        for row in self._layout.rows:
            shown = [item for item in held if self._end(item) > row.start_tick]
            while index < len(notes) and notes[index].tick < row.end_tick:
                if notes[index].tick >= row.start_tick or self._end(index) > row.start_tick:
                    shown.append(index)
                index += 1
            strip = self._paint_strip(row, shown)
            pages[row.page].paste(strip, (0, row.y - _PAD))
            self._paint_labels(pages[row.page], row)
            held = [item for item in shown if self._end(item) > row.end_tick]
        return pages

    def _end(self, index: int) -> int:
        note = self._track.notes[index]
        if isinstance(note, DrumNote):
            return note.tick + max(length for _, length, _ in note.pads)
        return note.tick + max(length for _, length in note.lanes)

    def _x(self, row: Row, tick: float) -> float:
        inside = min(max(tick, row.start_tick), row.end_tick) - row.start_tick
        return self._layout.left + inside / self._layout.ticks_per_pixel

    # --- Strips

    def _paint_strip(self, row: Row, shown: Sequence[int]) -> Image.Image:
        size = (self._width * _SCALE, (self._height + 2 * _PAD) * _SCALE)
        strip = Image.new("RGB", size, self._theme.background)
        self._shade(strip, row)
        draw = ImageDraw.Draw(strip)
        self._paint_grid(draw, row)
        for index in shown:
            self._paint_sustains(draw, row, index)
        # Kicks and open notes go underneath, since they cross every lane.
        for index in shown:
            if self._track.notes[index].tick >= row.start_tick:
                self._paint_bars(draw, row, index)
        for index in shown:
            if self._track.notes[index].tick >= row.start_tick:
                self._paint_gems(draw, row, index)
        small = (self._width, self._height + 2 * _PAD)
        return strip.resize(small, Image.Resampling.LANCZOS)

    def _shade(self, strip: Image.Image, row: Row) -> None:
        theme = self._theme
        phrases = self._track.phrases

        def spans(kind: PhraseKind) -> Iterable[_Span]:
            return ((p.tick, p.end) for p in phrases if p.kind is kind)

        self._shade_spans(strip, row, spans(PhraseKind.SOLO), theme.solo, 0)
        self._shade_spans(strip, row, spans(PhraseKind.STAR_POWER), theme.star_power_phrase, 4)
        if self._path is not None:
            active = ((a.start_tick, a.end_tick) for a in self._path.activations)
            self._shade_spans(strip, row, active, theme.activation, 2, alpha=0.8)
        draw = ImageDraw.Draw(strip)
        for start, end in spans(PhraseKind.DRUM_ACTIVATION):
            if start < row.end_tick and end > row.start_tick:
                y = (_PAD + self._height + 8) * _SCALE
                edges = (self._x(row, start) * _SCALE, y, self._x(row, end) * _SCALE, y)
                draw.line(edges, fill=theme.blue, width=2 * _SCALE)

    def _shade_spans(
        self,
        strip: Image.Image,
        row: Row,
        spans: Iterable[_Span],
        colour: str,
        inset: int,
        alpha: float = 1.0,
    ) -> None:
        for start, end in spans:
            if start >= row.end_tick or end <= row.start_tick:
                continue
            left = round(self._x(row, start) * _SCALE)
            right = max(round(self._x(row, end) * _SCALE), left + _SCALE)
            box = (left, inset * _SCALE, right, strip.height - inset * _SCALE)
            if alpha < 1:
                area = strip.crop(box)
                fill = Image.new("RGB", area.size, colour)
                strip.paste(Image.blend(area, fill, alpha), box)
            else:
                strip.paste(ImageColor.getrgb(colour), box)

    def _paint_grid(self, draw: ImageDraw.ImageDraw, row: Row) -> None:
        theme = self._theme
        top, bottom = _PAD * _SCALE, (_PAD + self._height) * _SCALE
        measures, beats = grid_lines(self._tempo_map, row.start_tick, row.end_tick)
        for ticks, colour in ((beats, theme.beat_line), (measures, theme.measure_line)):
            for tick in ticks:
                x = self._x(row, tick) * _SCALE
                draw.line((x, top, x, bottom), fill=colour, width=_SCALE)
        left, right = self._x(row, row.start_tick), self._x(row, row.end_tick)
        for lane in range(lane_count(self._track)):
            y = self._y(lane)
            draw.line((left * _SCALE, y, right * _SCALE, y), fill=theme.lane_line, width=_SCALE)

    def _y(self, lane: int) -> int:
        return (_PAD + lane * self._theme.lane_height) * _SCALE

    # --- Notes

    def _paint_sustains(self, draw: ImageDraw.ImageDraw, row: Row, index: int) -> None:
        note = self._track.notes[index]
        parts: list[tuple[object, int]]
        if isinstance(note, DrumNote):
            parts = [(pad, length) for pad, length, _ in note.pads]
        else:
            parts = list(note.lanes)
        half = self._theme.lane_height * _SCALE // 6
        for lane, length in parts:
            if not length or note.tick + length <= row.start_tick:
                continue
            left = self._x(row, note.tick) * _SCALE
            right = self._x(row, note.tick + length) * _SCALE
            if self._crosses_lanes(lane):
                colour = self._theme.orange if self._is_drums else self._theme.open_note
                middle = (_PAD + self._height / 2) * _SCALE
                draw.rectangle((left, middle - half, right, middle + half), fill=colour)
                continue
            y = self._y(self._lane(lane))
            if isinstance(lane, GHLFret):
                y += half if lane.value.startswith("white") else -half
            draw.rectangle((left, y - half, right, y + half), fill=self._colour(lane))

    def _crosses_lanes(self, lane: object) -> bool:
        return lane in (Fret.OPEN, GHLFret.OPEN, DrumPad.KICK)

    def _lane(self, lane: object) -> int:
        if isinstance(lane, Fret):
            return _FRET_LANES[lane]
        if isinstance(lane, GHLFret):
            return _GHL_LANES[lane]
        order = [DrumPad.RED, DrumPad.YELLOW, DrumPad.BLUE]
        if self._track.drum_kit is DrumKit.FIVE_LANE:
            order.append(DrumPad.ORANGE)
        return [*order, DrumPad.GREEN].index(cast(DrumPad, lane))

    def _colour(self, lane: object) -> str:
        if isinstance(lane, GHLFret):
            black = lane.value.startswith("black")
            return self._theme.black_fret if black else self._theme.white_fret
        return self._colours[lane]

    def _paint_bars(self, draw: ImageDraw.ImageDraw, row: Row, index: int) -> None:
        note = self._track.notes[index]
        x = self._x(row, note.tick)
        if isinstance(note, DrumNote):
            kicks = [flags for pad, _, flags in note.pads if pad is DrumPad.KICK]
            for flags in kicks:
                self._bar(draw, x, self._theme.orange, DrumFlag.DOUBLE_KICK in flags)
        elif any(self._crosses_lanes(lane) for lane, _ in note.lanes):
            hollow = self._kinds[index] is not NoteKind.STRUM
            self._bar(draw, x, self._theme.open_note, hollow)

    def _bar(self, draw: ImageDraw.ImageDraw, x: float, colour: str, hollow: bool) -> None:
        self._bar_at(draw, x, _PAD - 5, _PAD + self._height + 5, colour, hollow)

    @staticmethod
    def _bar_at(
        draw: ImageDraw.ImageDraw, x: float, top: float, bottom: float, colour: str, hollow: bool
    ) -> None:
        box = ((x - 2.5) * _SCALE, top * _SCALE, (x + 2.5) * _SCALE, bottom * _SCALE)
        fill = _LIGHT if hollow else colour
        draw.rounded_rectangle(box, 2 * _SCALE, fill=fill, outline=colour, width=int(1.5 * _SCALE))

    def _paint_gems(self, draw: ImageDraw.ImageDraw, row: Row, index: int) -> None:
        note = self._track.notes[index]
        x = self._x(row, note.tick) * _SCALE
        radius = self._theme.lane_height * _SCALE * 0.46
        if isinstance(note, DrumNote):
            for pad, _, flags in note.played:
                if pad is not DrumPad.KICK:
                    y = self._y(self._lane(pad))
                    self._drum(draw, x, y, radius, self._colours[pad], flags)
            return
        for lane, _ in note.lanes:
            if self._crosses_lanes(lane):
                continue
            y = self._y(self._lane(lane))
            if isinstance(lane, GHLFret):
                self._half(draw, x, y, radius, lane, self._kinds[index])
            else:
                self._fret(draw, x, y, radius, self._colours[lane], self._kinds[index])

    @staticmethod
    def _circle(
        draw: ImageDraw.ImageDraw, x: float, y: float, r: float, fill: str, outline: str | None
    ) -> None:
        draw.ellipse((x - r, y - r, x + r, y + r), fill=fill, outline=outline, width=_SCALE)

    def _fret(
        self, draw: ImageDraw.ImageDraw, x: float, y: float, r: float, colour: str, kind: NoteKind
    ) -> None:
        if kind is NoteKind.TAP:
            self._circle(draw, x, y, r, _DARK, _DARK)
            self._circle(draw, x, y, r * 0.55, colour, None)
            return
        self._circle(draw, x, y, r, colour, _DARK)
        if kind is NoteKind.HOPO:
            self._circle(draw, x, y, r * 0.45, _LIGHT, None)

    def _half(
        self,
        draw: ImageDraw.ImageDraw,
        x: float,
        y: float,
        r: float,
        lane: GHLFret,
        kind: NoteKind,
    ) -> None:
        """A 6-fret note: the upper half is the black fret, the lower the white."""
        black = lane.value.startswith("black")
        box = (x - r, y - r, x + r, y + r)
        angles = (180, 360) if black else (0, 180)
        draw.pieslice(box, *angles, fill=self._colour(lane), outline=_DARK, width=_SCALE)
        if kind is not NoteKind.STRUM:
            inner = r * 0.45
            dot = self._theme.blue if kind is NoteKind.TAP else (_LIGHT if black else _DARK)
            draw.pieslice((x - inner, y - inner, x + inner, y + inner), *angles, fill=dot)

    def _drum(
        self,
        draw: ImageDraw.ImageDraw,
        x: float,
        y: float,
        r: float,
        colour: str,
        flags: DrumFlag,
    ) -> None:
        if DrumFlag.GHOST in flags:
            r *= 0.7
        outline = _DARK
        if DrumFlag.CYMBAL in flags:
            points = [(x, y - r), (x + r, y + r * 0.8), (x - r, y + r * 0.8)]
            draw.polygon(points, fill=colour, outline=outline, width=_SCALE)
        else:
            self._circle(draw, x, y, r, colour, outline)
        if DrumFlag.GHOST in flags:
            self._circle(draw, x, y + r * 0.1, r * 0.4, _LIGHT, None)
        if DrumFlag.ACCENT in flags:
            self._circle(draw, x, y + r * 0.1, r * 0.4, _DARK, None)
        if DrumFlag.FLAM in flags:
            draw.line((x - r * 1.4, y - r, x - r * 1.4, y + r), fill=_DARK, width=_SCALE)

    # --- Text

    def _paint_labels(self, page: Image.Image, row: Row) -> None:
        theme = self._theme
        draw = ImageDraw.Draw(page)

        def inside(tick: int) -> bool:
            return row.start_tick <= tick < row.end_tick

        sections = _Labels(draw, row.y - 46, self._width)
        if self._song is not None:
            for section in self._song.sections:
                if inside(section.tick):
                    name = section.name.replace("_", " ")
                    sections.add(self._x(row, section.tick), name, self._bold, theme.text)

        changes = [
            (item.tick, 0, f"{item.numerator}/{item.denominator}")
            for item in self._tempo_map.time_signatures
        ]
        changes += [(item.tick, 1, f"{item.bpm:g} BPM") for item in self._tempo_map.tempos]
        timing = _Labels(draw, row.y - 31, self._width)
        offset: dict[int, float] = {}
        for tick, _, text in sorted(changes):
            if inside(tick):
                x = offset.get(tick, self._x(row, tick))
                timing.add(x, text, self._small, theme.text)
                offset[tick] = x + draw.textlength(text, font=self._small) + 8

        below = row.y + self._height + 13
        if self._score is not None:
            scores = _Labels(draw, below, self._width)
            measures, _ = grid_lines(self._tempo_map, row.start_tick + 1, row.end_tick)
            for tick in measures:
                text = f"{self._score.before(tick):,}"
                x = self._x(row, tick) - draw.textlength(text, font=self._small)
                scores.add(x, text, self._small, theme.text)
        if self._path is not None:
            names = _Labels(draw, below + 13, self._width)
            for number, item in enumerate(self._path.activations, start=1):
                if inside(item.start_tick):
                    text = f"Activation {number}: +{item.gain:,}"
                    names.add(self._x(row, item.start_tick), text, self._small, theme.text)
        assert BELOW_ROW >= 13 + 13 + 10

    @property
    def _bold(self) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
        return ImageFont.load_default(13)

    def _paint_header(self, page: Image.Image, title: str, summary: str) -> None:
        theme = self._theme
        draw = ImageDraw.Draw(page)
        left, top = theme.margin, theme.margin
        draw.text((left, top - 8), title, fill=theme.text, font=ImageFont.load_default(20))
        draw.text((left, top + 20), summary, fill=theme.text, font=ImageFont.load_default(14))
        self._paint_legend(page, left, top + 52)

    def _paint_legend(self, page: Image.Image, x: float, y: int) -> None:
        """Explain the shapes and shading that this chart uses."""
        theme = self._theme
        draw = ImageDraw.Draw(page)
        kinds = {phrase.kind for phrase in self._track.phrases}
        areas = [
            ("Star power phrase", theme.star_power_phrase, PhraseKind.STAR_POWER in kinds),
            ("Solo", theme.solo, PhraseKind.SOLO in kinds),
            ("Activation", theme.activation, bool(self._path and self._path.activations)),
            ("Drum fill", theme.blue, PhraseKind.DRUM_ACTIVATION in kinds),
        ]
        size = 18
        middle = size * _SCALE / 2
        radius = theme.lane_height * _SCALE * 0.46
        for name, paint in self._shapes(middle, radius):
            icon = Image.new("RGB", (size * _SCALE, size * _SCALE), theme.background)
            paint(ImageDraw.Draw(icon))
            page.paste(icon.resize((size, size), Image.Resampling.LANCZOS), (round(x), y - 9))
            x = self._legend_text(draw, x + size + 3, y, name)
        for name, colour, used in areas:
            if used:
                line = name == "Drum fill"
                draw.rectangle((x, y - (1 if line else 6), x + 16, y + (1 if line else 6)), colour)
                x = self._legend_text(draw, x + 21, y, name)

    def _legend_text(self, draw: ImageDraw.ImageDraw, x: float, y: int, text: str) -> float:
        draw.text((x, y), text, fill=self._theme.text, font=self._small, anchor="lm")
        return x + draw.textlength(text, font=self._small) + 14

    def _shapes(self, middle: float, r: float) -> Iterable[tuple[str, _Paint]]:
        """List the note shapes this chart uses, and how to paint each one."""
        theme = self._theme
        if self._is_drums:
            used = DrumFlag.NONE
            for note in self._track.notes:
                for _, _, flags in cast(DrumNote, note).pads:
                    used |= flags
            shapes = {
                "Tom": DrumFlag.NONE,
                "Cymbal": DrumFlag.CYMBAL,
                "Ghost": DrumFlag.GHOST,
                "Accent": DrumFlag.ACCENT,
                "Flam": DrumFlag.FLAM,
            }
            for name, flag in shapes.items():
                if flag in used:
                    yield (
                        name,
                        partial(self._drum, x=middle, y=middle, r=r, colour=theme.blue, flags=flag),
                    )
            yield "Kick", partial(self._legend_bar, colour=theme.orange, hollow=False)
            if DrumFlag.DOUBLE_KICK in used:
                yield "Double kick", partial(self._legend_bar, colour=theme.orange, hollow=True)
            return
        names = {NoteKind.STRUM: "Strum", NoteKind.HOPO: "HOPO", NoteKind.TAP: "Tap"}
        for kind, name in names.items():
            if kind not in self._kinds:
                continue
            if self._track.key.instrument.family is InstrumentFamily.SIX_FRET:
                yield (
                    name,
                    partial(self._half, x=middle, y=middle, r=r, lane=GHLFret.BLACK_1, kind=kind),
                )
            else:
                yield (
                    name,
                    partial(self._fret, x=middle, y=middle, r=r, colour=theme.blue, kind=kind),
                )
        opens = {
            kind is NoteKind.STRUM
            for note, kind in zip(self._track.notes, self._kinds, strict=True)
            if any(self._crosses_lanes(lane) for lane, _ in cast(FretNote, note).lanes)
        }
        if True in opens:
            yield "Open", partial(self._legend_bar, colour=theme.open_note, hollow=False)
        if False in opens:
            yield "Open HOPO/tap", partial(self._legend_bar, colour=theme.open_note, hollow=True)

    def _legend_bar(self, draw: ImageDraw.ImageDraw, colour: str, hollow: bool) -> None:
        self._bar_at(draw, 9, 1, 17, colour, hollow)

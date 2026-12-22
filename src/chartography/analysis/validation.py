"""Finding charting mistakes.

Most of these checks, and the limits they use, are ported from scan-chart by
Geomitron (https://github.com/Geomitron/scan-chart, MIT licence). It is the
library behind the chart checker in Bridge. Its issues keep the same names here,
written with hyphens: ``brokenNote`` is ``broken-note``.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Final, cast

from chartography.analysis.hopo import resolve
from chartography.errors import Diagnostic, Severity
from chartography.model import (
    AnyTrack,
    Difficulty,
    DrumFlag,
    DrumNote,
    DrumPad,
    Fret,
    FretNote,
    GHLFret,
    Instrument,
    InstrumentFamily,
    NoteKind,
    Phrase,
    PhraseKind,
    Song,
    TempoMap,
    Track,
)

_ERROR, _WARNING, _INFO = Severity.ERROR, Severity.WARNING, Severity.INFO

# How serious each problem is, and what to say about it.
_PROBLEMS: Final = {
    # From scan-chart. Bridge only insists on the first being fixed.
    "no-notes": (_ERROR, "Song has no notes"),
    "misaligned-time-signature": (_WARNING, "Time signature is not at the start of a measure"),
    "bad-end-event": (_WARNING, "End event is before the last note, or is a repeat"),
    "empty-star-power": (_WARNING, "Star power phrase contains no notes"),
    "empty-solo-section": (_WARNING, "Solo contains no notes"),
    "empty-flex-lane": (_WARNING, "Roll, tremolo or trill lane contains no notes"),
    "broken-note": (_WARNING, "Note is so close to the last one that it is probably a mistake"),
    "invalid-chord": (_WARNING, "This type of chord is strongly discouraged"),
    "invalid-lyric": (_WARNING, "Lyric is in the EVENTS track, so it will not be shown"),
    "no-expert": (_INFO, "Instrument has easier difficulties, but not Expert"),
    "difficulty-not-reduced": (_INFO, "Notes are the same as on Expert"),
    "is-default-b-p-m": (_INFO, "Tempo is a constant 120 BPM, so it may not have been mapped"),
    "no-sections": (_INFO, "Song has no practice sections"),
    "small-leading-silence": (_INFO, "First note is less than a second into the song"),
    "no-star-power": (_INFO, "Track has no star power"),
    "no-drum-activation-lanes": (_INFO, "Drum track has no fills for activating star power"),
    "difficulty-forbidden-note": (_INFO, "Note is not normally used on this difficulty"),
    "bad-sustain-gap": (_INFO, "Note is too close to the end of the last sustain"),
    "baby-sustain": (_INFO, "Sustain is very short"),
    # Our own.
    "missing-metadata": (_ERROR, "Song has no name, artist or charter"),
    "uneven-star-power": (_INFO, "Star power differs from the hardest difficulty"),
}
_EXTRA_CODES: Final = frozenset({"missing-metadata", "uneven-star-power"})

_LEADING_SILENCE: Final = 1.0
SUSTAIN_GAP: Final = 0.040
"""Seconds between the end of a sustain and the next note, at least."""
_SHORT_SUSTAIN: Final = 0.100
_BROKEN: Final = 0.015
_ROUNDING: Final = 1e-9
_LANES: Final = (
    PhraseKind.ROLL_SINGLE,
    PhraseKind.ROLL_DOUBLE,
    PhraseKind.TREMOLO,
    PhraseKind.TRILL,
)


def validate(song: Song) -> list[Diagnostic]:
    """Check a song for charting mistakes.

    Uses the same rules as Bridge's chart checker, plus a few more. The severity
    says how much a problem matters:

    - ``ERROR``: Bridge says this must be fixed.
    - ``WARNING``: almost certainly a mistake.
    - ``INFO``: breaks a modern charting standard. Standards have changed over
      time, so older and official charts have many of these.

    To check audio, images and ``song.ini`` as well, use
    ``chartography.analysis.files.validate_folder``.

    Args:
        song: Song to check.

    Returns:
        New problems in tick order, with those that have no position first.
        Problems found while loading, such as phrases that overlap, are in
        ``song.diagnostics`` instead.

    Example:
        >>> from chartography import Severity
        >>> for problem in validate(song):  # doctest: +SKIP
        ...     if problem.severity is not Severity.INFO:
        ...         print(problem.source, problem.tick, problem.message)
        EXPERT GUITAR 15360 Star power phrase contains no notes
    """
    found = list(_check_song(song))
    for track in song.tracks.values():
        found += _check_phrases(track)
        if track.notes:
            found += _check_track(track, song.tempo_map)
    found += _check_difficulties(song)
    return sorted(found, key=lambda item: -1 if item.tick is None else item.tick)


def has_vocals(song: Song) -> bool:
    """Whether there are vocal notes, and not only lyrics.

    Args:
        song: Song to check.

    Returns:
        ``True`` if a vocal track has at least one note.

    Example:
        >>> from chartography.model import Lyric, Metadata, TempoMap
        >>> has_vocals(Song(Metadata(), TempoMap(192), lyric_events=[Lyric(0, "Oh")]))
        False
    """
    # Lyrics without a note have no length.
    return any(note.length for part in song.vocals.values() for note in part.notes)


def _problem(code: str, tick: int | None = None, source: str | None = None) -> Diagnostic:
    severity, message = _PROBLEMS[code]
    return Diagnostic(severity, code, message, tick, source)


def _name(track: AnyTrack) -> str:
    return f"{track.key.difficulty.name} {track.key.instrument.name}"


# --- Whole song


def _check_song(song: Song) -> Iterator[Diagnostic]:
    metadata, tempo_map = song.metadata, song.tempo_map
    if not (metadata.name and metadata.artist and metadata.charter):
        yield _problem("missing-metadata")
    last = max((track.notes[-1].tick for track in song.tracks.values() if track.notes), default=0)
    played = any(track.notes for track in song.tracks.values())
    if not played and not has_vocals(song):
        yield _problem("no-notes")
    if not song.sections:
        yield _problem("no-sections")

    ends = [event.tick for event in song.events if event.text == "end"]
    for repeat in ends[1:]:
        yield _problem("bad-end-event", repeat)
    if ends and ends[0] < last:
        yield _problem("bad-end-event", ends[0])
    # Only MIDI charts keep these as plain text. In .chart files they are lyrics.
    for event in song.events:
        if event.text.startswith("lyric "):
            yield _problem("invalid-lyric", event.tick)

    signatures = sorted(tempo_map.time_signatures, key=lambda item: item.tick)
    plain = [(item.numerator, item.denominator) for item in signatures] in ([], [(4, 4)])
    tempos = [round(item.bpm, 12) for item in tempo_map.tempos]
    if plain and tempos in ([], [120]):
        yield _problem("is-default-b-p-m")
    start, length = 0, 4 * tempo_map.resolution
    for signature in signatures:
        # A misplaced one is ignored when looking for others.
        if signature.tick != start and (
            signature.tick < start or (signature.tick - start) % length
        ):
            yield _problem("misaligned-time-signature", signature.tick)
            continue
        start = signature.tick
        length = max(4 * tempo_map.resolution * signature.numerator // signature.denominator, 1)


def _check_difficulties(song: Song) -> Iterator[Diagnostic]:
    """Compare the difficulties of each instrument."""
    by_instrument: dict[Instrument, dict[Difficulty, AnyTrack]] = {}
    for key, track in song.tracks.items():
        if track.notes:
            by_instrument.setdefault(key.instrument, {})[key.difficulty] = track
    for instrument, tracks in by_instrument.items():
        expert = tracks.get(Difficulty.EXPERT)
        if expert is None:
            yield _problem("no-expert", source=instrument.name)
        hardest = tracks[max(tracks)]
        model = [phrase.tick for phrase in _of_kind(hardest, PhraseKind.STAR_POWER)]
        for track in tracks.values():
            if track is not expert and expert is not None and len(track.notes) > 20:
                # scan-chart also compares phrases, so it misses copies without Expert's roll lanes.
                if track.notes == expert.notes:
                    yield _problem("difficulty-not-reduced", source=_name(track))
            starts = [phrase.tick for phrase in _of_kind(track, PhraseKind.STAR_POWER)]
            if starts and starts != model:
                first = min(set(starts) ^ set(model), default=None)
                yield _problem("uneven-star-power", first, _name(track))


# --- One track


def _of_kind(track: AnyTrack, *kinds: PhraseKind) -> list[Phrase]:
    found = [phrase for phrase in track.phrases if phrase.kind in kinds]
    return sorted(found, key=lambda item: item.tick)


def _check_phrases(track: AnyTrack) -> Iterator[Diagnostic]:
    for code, found in (
        ("empty-star-power", _of_kind(track, PhraseKind.STAR_POWER)),
        ("empty-solo-section", _of_kind(track, PhraseKind.SOLO)),
        ("empty-flex-lane", _of_kind(track, *_LANES)),
    ):
        for phrase in found:
            if not track.between(phrase.tick, phrase.end):
                yield _problem(code, phrase.tick, _name(track))


def _check_track(track: AnyTrack, tempo_map: TempoMap) -> Iterator[Diagnostic]:
    source = _name(track)
    is_drums = track.key.instrument is Instrument.DRUMS
    times = [tempo_map.tick_to_seconds(note.tick) for note in track.notes]
    if times[0] < _LEADING_SILENCE:
        yield _problem("small-leading-silence", source=source)

    star_power = _of_kind(track, PhraseKind.STAR_POWER)
    if len(times) > 50 and times[-1] - times[0] > 60:
        if not star_power and not is_drums:
            yield _problem("no-star-power", source=source)
        fills = _of_kind(track, PhraseKind.DRUM_ACTIVATION, PhraseKind.BIG_ROCK_ENDING)
        if is_drums and star_power and not fills:
            yield _problem("no-drum-activation-lanes", source=source)
    checked: Iterable[tuple[str, int]]
    if is_drums:
        checked = _check_drums(cast(Track[DrumNote], track), times)
    else:
        checked = _check_frets(cast(Track[FretNote], track), times, tempo_map)
    for code, tick in checked:
        yield _problem(code, tick, source)


def _check_drums(track: Track[DrumNote], times: list[float]) -> Iterator[tuple[str, int]]:
    difficulty = track.key.difficulty
    for index, note in enumerate(track.notes):
        hands = sum(pad is not DrumPad.KICK for pad, _, _ in note.pads)
        for _, _, flags in note.pads:
            if DrumFlag.DOUBLE_KICK in flags and difficulty is not Difficulty.EXPERT:
                yield "difficulty-forbidden-note", note.tick
        if difficulty is Difficulty.EASY and hands == 2 and len(note.pads) > 2:
            yield "difficulty-forbidden-note", note.tick
        if hands >= 3:
            yield "invalid-chord", note.tick
        if index and times[index] - times[index - 1] <= _BROKEN + _ROUNDING:
            yield "broken-note", note.tick


def _check_frets(
    track: Track[FretNote], times: list[float], tempo_map: TempoMap
) -> Iterator[tuple[str, int]]:
    six_fret = track.key.instrument.family is InstrumentFamily.SIX_FRET
    kinds = resolve(track, tempo_map)
    releases: list[float] = []  # When sustains have recently ended.
    for index, note in enumerate(track.notes):
        lanes = {lane for lane, _ in note.lanes}
        has_open = bool(lanes & {Fret.OPEN, GHLFret.OPEN})
        rules = _ghl_chords if six_fret else _fret_chords
        for code in rules(lanes, track.key.difficulty):
            yield code, note.tick

        if index and times[index] - times[index - 1] <= _BROKEN + _ROUNDING:
            before = {lane for lane, _ in track.notes[index - 1].lanes}
            # An open note beside a fretted one is deliberate.
            if has_open == bool(before & {Fret.OPEN, GHLFret.OPEN}):
                yield "broken-note", note.tick

        now = times[index]
        releases = [end for end in releases if end + SUSTAIN_GAP - _ROUNDING > now]
        if any(end <= now + _ROUNDING for end in releases):
            yield "bad-sustain-gap", note.tick

        following = track.notes[index + 1] if index + 1 < len(track.notes) else None
        for lane, length in note.lanes:
            if not length:
                continue
            end = tempo_map.tick_to_seconds(note.tick + length)
            if lane not in (Fret.OPEN, GHLFret.OPEN):
                releases.append(end)
            if end - now < _SHORT_SUSTAIN - _ROUNDING:
                # A short sustain held into a HOPO or tap open is deliberate.
                deliberate = (
                    following is not None
                    and following.tick < note.tick + length
                    and any(item in (Fret.OPEN, GHLFret.OPEN) for item, _ in following.lanes)
                    and kinds[index + 1] is not NoteKind.STRUM
                )
                if not deliberate:
                    yield "baby-sustain", note.tick


def _fret_chords(lanes: set[Fret | GHLFret], difficulty: Difficulty) -> Iterator[str]:
    """Check a 5-fret chord."""
    green, blue, orange = Fret.GREEN in lanes, Fret.BLUE in lanes, Fret.ORANGE in lanes
    forbidden = {
        Difficulty.HARD: green and orange,
        Difficulty.MEDIUM: orange or (green and blue),
        Difficulty.EASY: orange or blue,
    }
    if forbidden.get(difficulty, False):
        yield "difficulty-forbidden-note"
    if len(lanes - {Fret.OPEN}) == 5:
        yield "invalid-chord"


def _ghl_chords(lanes: set[Fret | GHLFret], difficulty: Difficulty) -> Iterator[str]:
    """Check a 6-fret chord."""
    black = {int(lane.value[-1]) for lane in lanes if lane.value.startswith("black")}
    white = {int(lane.value[-1]) for lane in lanes if lane.value.startswith("white")}
    size = len(lanes)
    barres = black & white
    forbidden = {
        # Three-note chords must be all black or all white.
        Difficulty.HARD: size == 3 and max(len(black), len(white)) < 3,
        # Two-note chords can only mix black and white as a barre chord.
        Difficulty.MEDIUM: size == 3 or (size == 2 and bool(black and white) and not barres),
        # Only two white notes side by side.
        Difficulty.EASY: size == 3 or (size == 2 and white not in ({1, 2}, {2, 3})),
    }
    if forbidden.get(difficulty, False):
        yield "difficulty-forbidden-note"
    second_barre = 2 in barres and 1 in black | white
    third_barre = 3 in barres and bool({1, 2} & (black | white))
    if size > 3 or second_barre or third_barre:
        yield "invalid-chord"

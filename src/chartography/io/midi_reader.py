"""Reader for MIDI (``.mid``) charts."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TypeVar

from chartography.errors import Severity
from chartography.io import _midi_codes as codes
from chartography.io._common import (
    Problems,
    add_disco_flip,
    add_global_text,
    fix_held_lanes,
    fix_held_pads,
    fix_overlaps,
    hopo_threshold,
    without_brackets,
)
from chartography.io._midi_file import MidiFile, MidiNote, MidiTrack, parse_midi
from chartography.model import (
    Difficulty,
    DrumFlag,
    DrumKit,
    DrumNote,
    DrumPad,
    Fret,
    FretNote,
    GHLFret,
    Instrument,
    InstrumentFamily,
    Metadata,
    NoteFlag,
    Phrase,
    PhraseKind,
    RawEvent,
    Song,
    TempoChange,
    TempoMap,
    TextEvent,
    TimeSignature,
    Track,
    TrackKey,
    VocalNote,
    VocalTrack,
)

_K = TypeVar("_K")
_V = TypeVar("_V")


class _Spans:
    """Spans of ticks that can be searched quickly. Ends are not included."""

    def __init__(self, spans: Iterable[tuple[int, int]]) -> None:
        self._starts: list[int] = []
        self._ends: list[int] = []
        for start, end in sorted(spans):
            end = max(end, start + 1)  # An empty span still covers its own tick.
            if self._ends and start <= self._ends[-1]:
                self._ends[-1] = max(end, self._ends[-1])
            else:
                self._starts.append(start)
                self._ends.append(end)

    def __contains__(self, tick: int) -> bool:
        index = bisect_right(self._starts, tick) - 1
        return index >= 0 and tick < self._ends[index]


@dataclass(slots=True)
class _Part:
    """The MIDI track for one instrument, prepared for reading."""

    name: str
    notes: dict[int, list[MidiNote]]  # By pitch.
    bracketed: list[TextEvent]  # Without the brackets.
    plain: list[TextEvent]
    sysex: list[tuple[int, bytes]]
    used: set[int] = field(default_factory=set)

    @property
    def texts(self) -> list[TextEvent]:
        """All text events in order."""
        return sorted(self.bracketed + self.plain, key=lambda item: item.tick)

    def take(self, pitch: int) -> list[MidiNote]:
        """Get the notes at a pitch, and remember that the pitch has a meaning."""
        self.used.add(pitch)
        return self.notes.get(pitch, [])

    def spans(self, pitch: int) -> _Spans:
        """Get the spans of ticks covered by a marker."""
        return _Spans((note.tick, note.tick + note.length) for note in self.take(pitch))

    def has_text(self, text: str) -> bool:
        """Whether a setting is turned on by a text event."""
        return any(event.text == text for event in self.texts)

    def unused(self) -> list[RawEvent]:
        """Notes at pitches that nothing has asked for."""
        return [
            _raw(self.name, n) for p, ns in self.notes.items() if p not in self.used for n in ns
        ]


@dataclass(frozen=True, slots=True)
class _Settings:
    """Values that apply to the whole file."""

    metadata: Metadata
    resolution: int
    sustain_cutoff: int
    coda_tick: int | None

    def sustain(self, note: MidiNote) -> int:
        """Length of a note, or zero if it is too short to be a sustain."""
        return note.length if note.length > self.sustain_cutoff else 0


def read_midi(
    data: bytes,
    *,
    metadata: Metadata | None = None,
    tracks: Collection[TrackKey] | None = None,
) -> Song:
    """Read the contents of a ``.mid`` file.

    Solo and star power markers in MIDI cover every difficulty of an
    instrument, so they are copied to each of its tracks. Most callers should
    use ``chartography.load``, which also finds and reads ``song.ini``.

    Args:
        data: Complete contents of the file.
        metadata: Metadata from ``song.ini``. It can change how notes are read,
            for example through ``multiplier_note``.
        tracks: Only read these instrument tracks. Vocals are always read.
            Reads all of them by default.

    Returns:
        The loaded song. Unrecognised notes, such as character animations, are
        in ``extras`` with the name of their MIDI track.

    Raises:
        ChartParseError: If the MIDI structure is damaged or unsupported.

    Example:
        >>> from pathlib import Path
        >>> song = read_midi(Path("notes.mid").read_bytes())  # doctest: +SKIP
    """
    problems = Problems()
    midi = parse_midi(data, problems)
    metadata = metadata or Metadata()
    song = Song(metadata, _tempo_map(midi, problems))
    parts = _find_parts(midi, song, problems, keep_unknown=tracks is None)

    if events := parts.pop(codes.EVENTS_TRACK, None):
        for event in events.texts:
            add_global_text(song, event.tick, event.text)
        song.extras += events.unused()
    cutoff = metadata.sustain_cutoff
    settings = _Settings(
        metadata=metadata,
        resolution=midi.resolution,
        sustain_cutoff=midi.resolution // 3 + 1 if cutoff is None else cutoff,
        coda_tick=min((e.tick for e in song.events if e.text == codes.CODA_EVENT), default=None),
    )

    for name, part in parts.items():
        if instrument := codes.VOCAL_TRACKS.get(name):
            _add_once(song.vocals, instrument, _read_vocals(instrument, part), name, problems)
            continue
        instrument = codes.INSTRUMENT_TRACKS[name]
        wanted = [
            key
            for key in (TrackKey(instrument, difficulty) for difficulty in Difficulty)
            if tracks is None or key in tracks
        ]
        if not wanted:
            continue
        read = _read_drums if instrument is Instrument.DRUMS else _read_frets
        for track in read(part, wanted, settings, problems):
            _add_once(song.tracks, track.key, track, name, problems)
        song.extras += part.unused()
    _share_harmony_phrases(song.vocals)
    song.diagnostics += problems.diagnostics()
    return song


def _add_once(found: dict[_K, _V], key: _K, value: _V, name: str, problems: Problems) -> None:
    """Add a track, unless an earlier MIDI track already supplied it."""
    if key in found:
        problems.add("duplicate-section", "Instrument has more than one track", source=name)
    else:
        found[key] = value


def _raw(name: str, note: MidiNote) -> RawEvent:
    return RawEvent(note.tick, name, "note", (note.pitch, note.velocity, note.length, note.channel))


def _tempo_map(midi: MidiFile, problems: Problems) -> TempoMap:
    tempos, signatures = [], []
    for track in midi.tracks:
        for tick, microseconds in track.tempos:
            if microseconds > 0:
                tempos.append(TempoChange(tick, 60_000_000 / microseconds))
            else:
                problems.add("unknown-event", "Unusable tempo", source="tempo", tick=tick)
        for tick, numerator, exponent in track.signatures:
            if numerator > 0 and exponent <= 16:
                signatures.append(TimeSignature(tick, numerator, 2**exponent))
            else:
                problems.add("unknown-event", "Unusable time signature", source="tempo", tick=tick)
    return TempoMap(
        midi.resolution,
        tuple(sorted(tempos, key=lambda item: item.tick)),
        tuple(sorted(signatures, key=lambda item: item.tick)),
    )


def _find_parts(
    midi: MidiFile, song: Song, problems: Problems, *, keep_unknown: bool
) -> dict[str, _Part]:
    """Sort the MIDI tracks by name. Unsupported tracks go to ``extras``."""
    known = {codes.EVENTS_TRACK, *codes.INSTRUMENT_TRACKS, *codes.VOCAL_TRACKS}
    parts: dict[str, _Part] = {}
    for track in midi.tracks:
        names = [name for _, name in track.names]
        # Some exporters store a text event such as "[ENHANCED_OPENS]" as a
        # second name, in front of the real one.
        name = next((name for name in names if name in known), names[0] if names else "")
        part = _prepare(name, track)
        if name in known and name not in parts:
            parts[name] = part
            continue
        if name in known:
            problems.add("duplicate-section", "MIDI track appears more than once", source=name)
        elif keep_unknown and (part.notes or part.texts or part.sysex):
            problems.add(
                "unknown-section", "Track is not supported", source=name, severity=Severity.INFO
            )
        if keep_unknown:
            song.extras += part.unused()
            song.extras += (RawEvent(e.tick, name, "text", (e.text,)) for e in part.texts)
            song.extras += (RawEvent(tick, name, "sysex", (x.hex(),)) for tick, x in part.sysex)
    return parts


def _prepare(name: str, track: MidiTrack) -> _Part:
    notes: dict[int, list[MidiNote]] = defaultdict(list)
    for note in track.notes:
        notes[note.pitch].append(note)
    texts = track.texts + [item for item in track.names if item[1] != name]
    bracketed, plain = [], []
    for tick, text in texts:
        if text.startswith("["):
            bracketed.append(TextEvent(tick, without_brackets(text)))
        elif text != name:
            plain.append(TextEvent(tick, text))
    return _Part(name, dict(notes), bracketed, plain, track.sysex)


# --- Phrases


def _phrases(notes: Iterable[MidiNote], kind: PhraseKind, *, extend: int = 0) -> list[Phrase]:
    """Make phrases from markers, dropping exact copies."""
    spans = sorted({(note.tick, note.length + extend) for note in notes})
    return [Phrase(tick, max(length, 1), kind) for tick, length in spans]


def _versus_phrases(part: _Part) -> list[Phrase]:
    return [
        phrase
        for pitch, kind in codes.VERSUS_PITCHES.items()
        for phrase in _phrases(part.take(pitch), kind)
    ]


def _lane_phrases(
    part: _Part, kinds: Mapping[int, PhraseKind], difficulty: Difficulty
) -> list[Phrase]:
    """Roll, tremolo and trill lanes, which do not apply to every difficulty."""
    phrases = []
    for pitch, kind in kinds.items():
        velocities = codes.LANE_VELOCITIES[difficulty]
        notes = [note for note in part.take(pitch) if note.velocity in velocities]
        phrases += _phrases(notes, kind)
    return phrases


def _fills(part: _Part, coda_tick: int | None) -> tuple[list[MidiNote], list[MidiNote]]:
    """Split fill markers into ordinary fills and big rock endings."""
    # There should be five markers, but games only look at the first.
    markers = [part.take(pitch) for pitch in codes.FILL_PITCHES][0]
    ordinary = [note for note in markers if coda_tick is None or note.tick < coda_tick]
    endings = [note for note in markers if coda_tick is not None and note.tick >= coda_tick]
    return ordinary, endings


# --- Fretted instruments


def _sysex_spans(part: _Part, modifier: int, difficulty: Difficulty) -> _Spans:
    """Spans of a Phase Shift modifier that apply to a difficulty."""
    spans = []
    starts: list[int] = []
    for tick, content in part.sysex:
        if content[:3] != codes.SYSEX_HEADER or len(content) < 7:
            continue
        _, target, kind, value = content[3:7]
        if kind != modifier or target not in (difficulty, codes.SYSEX_ALL_DIFFICULTIES):
            continue
        if value == 1:
            starts.append(tick)
        elif starts:
            # An end belongs to the most recent start.
            spans.append((starts.pop(), tick))
    return _Spans(spans)


def _read_frets(
    part: _Part, keys: list[TrackKey], settings: _Settings, problems: Problems
) -> Iterable[Track[FretNote]]:
    six_fret = keys[0].instrument.family is InstrumentFamily.SIX_FRET
    open_lane = GHLFret.OPEN if six_fret else Fret.OPEN
    lanes: dict[int, Fret | GHLFret] = dict(codes.GHL_OFFSETS if six_fret else codes.FRET_OFFSETS)
    if not six_fret and not part.has_text(codes.ENHANCED_OPENS_EVENT):
        lanes = {offset: lane for offset, lane in lanes.items() if lane is not open_lane}

    solos = part.take(codes.SOLO_PITCH)
    star_power = part.take(codes.STAR_POWER_PITCH)
    setting = settings.metadata.multiplier_note
    old_style = setting is None and not star_power and len(solos) > 1
    if setting == codes.SOLO_PITCH or old_style:
        # Guitar Hero 1 and 2 charts mark star power where solos are now.
        for note in star_power:
            problems.add(
                "bad-star-power",
                "Star power is ignored because of the multiplier_note setting",
                source=part.name,
                tick=note.tick,
            )
        solos, star_power = [], solos
    _, endings = _fills(part, settings.coda_tick)
    shared = [
        *_phrases(star_power, PhraseKind.STAR_POWER),
        *_phrases(solos, PhraseKind.SOLO),
        *_phrases(endings, PhraseKind.BIG_ROCK_ENDING),
        *_versus_phrases(part),
    ]
    tap_marker = part.spans(codes.TAP_PITCH)
    threshold = hopo_threshold(
        settings.metadata, settings.resolution, default=settings.resolution // 3 + 1
    )

    for key in keys:
        base = codes.DIFFICULTY_BASES[key.difficulty]
        chords: dict[int, dict[Fret | GHLFret, int]] = defaultdict(dict)
        opens = _sysex_spans(part, codes.SYSEX_OPEN, key.difficulty)
        for offset, lane in lanes.items():
            for note in part.take(base + offset):
                played = open_lane if note.tick in opens else lane
                length = max(settings.sustain(note), chords[note.tick].get(played, 0))
                chords[note.tick][played] = length
        if not chords:
            continue
        taps = _sysex_spans(part, codes.SYSEX_TAP, key.difficulty)
        forced = [
            (part.spans(base + offset), flag)
            for offset, flag in codes.FRET_MODIFIER_OFFSETS.items()
        ]
        notes: list[FretNote] = []
        for tick, chord in sorted(chords.items()):
            flags = NoteFlag.TAP if tick in taps or tick in tap_marker else NoteFlag.NONE
            for spans, flag in forced:
                if tick in spans:
                    flags |= flag
            notes.append(FretNote(tick, tuple(chord.items()), flags))
        # Normal in MIDI, where one note often ends just after the next starts.
        notes, _ = fix_held_lanes(notes)
        phrases = shared + _lane_phrases(part, codes.FRET_LANE_PITCHES, key.difficulty)
        phrases = fix_overlaps(phrases, part.name, problems)
        yield Track(
            key,
            notes,
            phrases,
            list(part.texts),
            hopo_threshold=threshold,
            hopo_from_chord=False,
            base_score_sustain=settings.resolution // 3,
        )


# --- Drums


def _drum_kit(part: _Part, settings: _Settings) -> DrumKit:
    """Work out the kit from ``song.ini``, or from the notes of all difficulties."""
    if settings.metadata.five_lane_drums:
        return DrumKit.FIVE_LANE
    if settings.metadata.pro_drums:
        return DrumKit.FOUR_LANE_PRO
    if any(pitch in part.notes for pitch in codes.TOM_MARKERS):
        return DrumKit.FOUR_LANE_PRO
    if any(base + 5 in part.notes for base in codes.DIFFICULTY_BASES.values()):
        return DrumKit.FIVE_LANE
    return DrumKit.FOUR_LANE


def _read_drums(
    part: _Part, keys: list[TrackKey], settings: _Settings, problems: Problems
) -> Iterable[Track[DrumNote]]:
    kit = _drum_kit(part, settings)
    fills, endings = _fills(part, settings.coda_tick)
    shared = [
        *_phrases(part.take(codes.STAR_POWER_PITCH), PhraseKind.STAR_POWER),
        *_phrases(part.take(codes.SOLO_PITCH), PhraseKind.SOLO),
        # The activation note can be on the last tick of the fill.
        *_phrases(fills, PhraseKind.DRUM_ACTIVATION, extend=1),
        *_phrases(endings, PhraseKind.BIG_ROCK_ENDING),
        *_versus_phrases(part),
    ]
    toms = {pad: part.spans(pitch) for pitch, pad in codes.TOM_MARKERS.items()}
    flams = part.spans(codes.FLAM_PITCH)
    dynamics = part.has_text(codes.CHART_DYNAMICS_EVENT)

    def flags_for(note: MidiNote, pad: DrumPad) -> DrumFlag:
        flags = DrumFlag.NONE
        if kit is DrumKit.FOUR_LANE_PRO and pad in toms and note.tick not in toms[pad]:
            flags |= DrumFlag.CYMBAL
        if kit is DrumKit.FIVE_LANE and pad in codes.FIVE_LANE_CYMBALS:
            flags |= DrumFlag.CYMBAL
        if dynamics and note.velocity == codes.GHOST_VELOCITY:
            flags |= DrumFlag.GHOST
        if dynamics and note.velocity == codes.ACCENT_VELOCITY:
            flags |= DrumFlag.ACCENT
        if note.tick in flams:
            flags |= DrumFlag.FLAM
        return flags

    for key in keys:
        base = codes.DIFFICULTY_BASES[key.difficulty]
        lanes = codes.FIVE_LANE_OFFSETS if kit is DrumKit.FIVE_LANE else codes.FOUR_LANE_OFFSETS
        hits: dict[int, dict[tuple[DrumPad, bool], tuple[int, DrumFlag]]] = defaultdict(dict)
        for offset, pad in lanes.items():
            for note in part.take(base + offset):
                hits[note.tick][pad, False] = (settings.sustain(note), flags_for(note, pad))
        if key.difficulty is Difficulty.EXPERT:
            for note in part.take(codes.DOUBLE_KICK_PITCH):
                flags = DrumFlag.DOUBLE_KICK | flags_for(note, DrumPad.KICK)
                hits[note.tick][DrumPad.KICK, True] = (settings.sustain(note), flags)
        if kit is not DrumKit.FIVE_LANE:
            for note in part.take(base + 5):
                here = hits[note.tick]
                free = [p for p in (DrumPad.GREEN, DrumPad.BLUE) if (p, False) not in here]
                if free:
                    # The fifth lane is a tom, whatever the markers say.
                    flags = flags_for(note, free[0]) & ~DrumFlag.CYMBAL
                    here[free[0], False] = (settings.sustain(note), flags)
                problems.add(
                    "five-lane-note",
                    "5-lane note on a 4-lane kit was " + ("moved" if free else "dropped"),
                    source=part.name,
                    tick=note.tick,
                )
        notes = [
            DrumNote(
                tick, tuple((pad, length, flags) for (pad, _), (length, flags) in pads.items())
            )
            for tick, pads in sorted(hits.items())
            if pads
        ]
        notes = fix_held_pads(notes)
        if kit is DrumKit.FOUR_LANE_PRO:
            notes = add_disco_flip(notes, part.texts, key.difficulty)
        if notes:
            phrases = shared + _lane_phrases(part, codes.DRUM_LANE_PITCHES, key.difficulty)
            phrases = fix_overlaps(phrases, part.name, problems)
            yield Track(key, notes, phrases, list(part.texts), drum_kit=kit)


# --- Vocals


def _read_vocals(instrument: Instrument, part: _Part) -> VocalTrack:
    # Only brackets tell events from lyrics: "play" can be either.
    track = VocalTrack(instrument, events=part.bracketed)
    lyrics: dict[int, str] = {}
    for event in part.plain:
        if event.tick in lyrics:
            track.extras.append(RawEvent(event.tick, part.name, "text", (event.text,)))
        else:
            lyrics[event.tick] = event.text

    sung = [note for pitch in codes.VOCAL_PITCHES for note in part.take(pitch)]
    for note in sorted(sung, key=lambda item: item.tick):
        lyric = lyrics.pop(note.tick, "")
        unpitched = lyric.rstrip("$%/").endswith(codes.UNPITCHED_MARKS)
        track.notes.append(
            VocalNote(note.tick, note.length, None if unpitched else note.pitch, lyric)
        )
    # Some charts have lyrics without any notes.
    track.notes += (VocalNote(tick, 0, None, lyric) for tick, lyric in lyrics.items())
    track.notes.sort(key=lambda item: item.tick)

    track.percussion = [note.tick for note in part.take(codes.VOCAL_PERCUSSION_PITCH)]
    lines = [note for pitch in codes.VOCAL_PHRASE_PITCHES for note in part.take(pitch)]
    track.phrases = _phrases(lines, PhraseKind.LYRICS)
    track.phrases += _phrases(part.take(codes.STAR_POWER_PITCH), PhraseKind.STAR_POWER)
    track.phrases.sort(key=lambda item: item.tick)
    track.extras += part.unused()
    return track


def _share_harmony_phrases(vocals: dict[Instrument, VocalTrack]) -> None:
    """Give the other harmonies the phrases of the first, which covers all three."""
    first = vocals.get(Instrument.HARMONY_1)
    for instrument in (Instrument.HARMONY_2, Instrument.HARMONY_3):
        if first is None or instrument not in vocals:
            continue
        other = vocals[instrument]
        # Their own phrases only control how the lyrics scroll.
        other.extras += (
            RawEvent(p.tick, instrument.name, p.kind.value, (p.length,)) for p in other.phrases
        )
        other.phrases = list(first.phrases)

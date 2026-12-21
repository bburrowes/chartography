import pytest

from chartography.model import TempoChange, TempoMap, TimeSignature


@pytest.fixture
def tempo_map() -> TempoMap:
    # 120 BPM, then 60 from beat 4, then 240 from beat 8. 4/4, then 7/8 from beat 4.
    return TempoMap(
        192,
        (TempoChange(0, 120), TempoChange(768, 60), TempoChange(1536, 240)),
        (TimeSignature(0, 4), TimeSignature(768, 7, 8)),
    )


@pytest.mark.parametrize(
    ("tick", "seconds"), [(0, 0), (384, 1), (768, 2), (960, 3), (1536, 6), (2304, 7), (-192, -0.5)]
)
def test_ticks_and_seconds(tempo_map: TempoMap, tick: int, seconds: float) -> None:
    assert tempo_map.tick_to_seconds(tick) == pytest.approx(seconds)
    assert tempo_map.seconds_to_tick(seconds) == tick


def test_measures_follow_time_signatures(tempo_map: TempoMap) -> None:
    assert tempo_map.tick_to_measure(384) == pytest.approx(0.5)
    assert tempo_map.tick_to_measure(768) == pytest.approx(1)
    assert tempo_map.tick_to_measure(768 + 672) == pytest.approx(2)


def test_defaults_apply_until_the_first_change() -> None:
    late = TempoMap(480, (TempoChange(960, 60),), (TimeSignature(1920, 3),))
    assert late.tick_to_seconds(960) == pytest.approx(1)
    assert late.tick_to_seconds(1440) == pytest.approx(2)
    assert late.tick_to_measure(1920 + 1440) == pytest.approx(2)
    assert TempoMap(192, (), ()).tick_to_seconds(192) == pytest.approx(0.5)


def test_last_change_at_a_tick_wins_and_order_does_not_matter() -> None:
    changes = (TempoChange(192, 240), TempoChange(0, 60), TempoChange(0, 120))
    assert TempoMap(192, changes).tick_to_seconds(384) == pytest.approx(0.75)


def test_rejects_impossible_tempo_and_signature() -> None:
    with pytest.raises(ValueError, match="tempo"):
        TempoMap(192, (TempoChange(0, 0),))
    with pytest.raises(ValueError, match="time signature"):
        TempoMap(192, time_signatures=(TimeSignature(0, 0),))

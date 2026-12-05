import pytest
from breathlab.pacer import SCHEDULE_28, BreathPattern
from breathlab.phases import Phase


def test_parse_variants():
    assert BreathPattern.parse("4-4") == BreathPattern(4, 0, 4, 0)
    assert BreathPattern.parse("4-7-8") == BreathPattern(4, 7, 8, 0)
    assert BreathPattern.parse("4-4-4-4").cycle == 16
    with pytest.raises(ValueError):
        BreathPattern.parse("4")


def test_phase_timeline_box_breathing():
    p = BreathPattern.parse("4-4-4-4")
    assert p.at(0.1)[:2] == ("inhale", Phase.INHALE)
    assert p.at(5)[:2] == ("hold_in", Phase.NONE)
    assert p.at(9)[:2] == ("exhale", Phase.EXHALE)
    assert p.at(13)[:2] == ("hold_out", Phase.NONE)
    assert p.at(16.5)[:2] == ("inhale", Phase.INHALE)  # wraps


def test_bubble():
    p = BreathPattern.parse("4-2-4")
    assert p.bubble_size(2) == pytest.approx(0.5)
    assert p.bubble_size(5) == 1.0
    assert p.bubble_size(8) == pytest.approx(0.5)


def test_schedule_complete_and_parseable():
    assert [s.day for s in SCHEDULE_28] == list(range(1, 29))
    assert {s.day for s in SCHEDULE_28 if s.in_7day_playtest} == {1, 3, 4, 6, 8, 22, 26}
    for s in SCHEDULE_28:
        BreathPattern.parse(s.pattern)

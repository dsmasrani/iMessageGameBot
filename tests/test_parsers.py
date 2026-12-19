from datetime import date

import pytest

from gcbot.games import BY_ID, find_game, maptap, parse_share
from tests.samples import SAMPLES


@pytest.fixture(autouse=True)
def maptap_today(monkeypatch):
    # MapTap shares carry a date without a year; pin "today" so the samples stay valid.
    monkeypatch.setattr(maptap, "_today", lambda: date(2026, 12, 15))


@pytest.mark.parametrize("label,text,expected", SAMPLES, ids=[s[0] for s in SAMPLES])
def test_samples(label, text, expected):
    r = parse_share(text)
    if expected is None:
        assert r is None, f"{label}: should be ignored, got {r}"
        return
    assert r is not None, f"{label}: not recognised"
    game, puzzle, value, display = expected
    assert (r.game, r.puzzle, r.value, r.display) == (game, puzzle, value, display)


def test_plain_top_percent_kept():
    r = parse_share("Plain #58 ✈️ 4,945 m\n🟨🎯\nTop 7% today")
    assert r.extra["top_pct"] == 7.0


def test_wordle_hard_mode_flag():
    assert parse_share("Wordle 2004 4/6*\n🟩🟩🟩🟩🟩").extra["hard"] is True


def test_perceptle_grade_and_categories_kept():
    r = parse_share("Perceptle #151 - A (87)\n🔢 100  🎯 91  📐 99  🥁 76  ✂️ 70")
    assert r.extra == {"grade": "A", "count": 100, "track": 91, "angle": 99, "tempo": 76, "split": 70}


def test_erstwhile_title():
    r = parse_share("Erstwhile #49\n💼 Hedge Fund Manager\n$10k → $30k (+204%)")
    assert r.extra["title"] == "Hedge Fund Manager"


def test_erstwhile_without_percentage_computes_from_dollars():
    r = parse_share("Erstwhile #51\n$10k -> $15k")
    assert r.value == 50.0


def test_puzzle_days():
    # Wordle 2,004 was the "Archive December 14, 2026" share
    assert BY_ID["wordle"].day_for(2004) == date(2026, 12, 14)
    assert BY_ID["wordle"].puzzle_for(date(2026, 12, 15)) == 2005
    assert BY_ID["geodle"].day_for(1681) == date(2026, 12, 15)
    assert BY_ID["plain"].day_for(58) == date(2026, 12, 14)
    assert BY_ID["krillion"].day_for(152) == date(2026, 12, 14)
    assert BY_ID["erstwhile"].day_for(72) == date(2026, 12, 18)
    assert BY_ID["maptap"].day_for(20261214) == date(2026, 12, 14)
    assert BY_ID["maptap"].puzzle_for(date(2026, 12, 15)) == 20261215
    assert BY_ID["perceptle"].day_for(151) == date(2026, 12, 15)


def test_maptap_year_wraps_around_new_year():
    jan2 = maptap.MapTap(clock=lambda: date(2027, 1, 2))
    assert jan2.parse("www.maptap.gg December 31\n90🏆\nFinal score: 800").puzzle == 20261231
    dec31 = maptap.MapTap(clock=lambda: date(2026, 12, 31))
    assert dec31.parse("www.maptap.gg January 1\n90🏆\nFinal score: 800").puzzle == 20270101


def test_anchor_override():
    anchors = {"plain": [60, "2026-12-14"]}
    assert BY_ID["plain"].day_for(60, anchors) == date(2026, 12, 14)


def test_find_game_aliases():
    assert find_game("Wordle").id == "wordle"
    assert find_game("jetish").id == "plain"
    assert find_game("nope") is None

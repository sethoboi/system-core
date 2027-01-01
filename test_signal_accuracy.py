import pandas as pd

from scanner import (
    TIMEFRAMES,
    get_activity,
    latest_cross,
    find_bos_up_events,
    find_bos_down_events,
    find_special_bos_up_events,
    find_bullish_divergence_events,
)


def create_data(size=260):
    return pd.DataFrame({
        "timestamp": range(size),
        "open": [105.0] * size,
        "high": [106.0] * size,
        "low": [102.0] * size,
        "close": [105.0] * size,
        "volume": [1000.0] * size,
        "EMA50": [99.0] * size,
        "EMA200": [100.0] * size,
        "RSI14": [50.0] * size,
    })


def test_bullish_cross():
    df = create_data()
    df.loc[210:, "EMA50"] = 105.0

    assert latest_cross(df, "BULLISH") == 210
    print("PASS: Latest bullish EMA crossover detected.")


def test_bearish_cross():
    df = create_data()
    df.loc[:209, "EMA50"] = 101.0
    df.loc[210:, "EMA50"] = 95.0

    assert latest_cross(df, "BEARISH") == 210
    print("PASS: Latest bearish EMA crossover detected.")


def test_old_golden_cross():
    df = create_data()

    # EMA50 is already above EMA200 throughout the available history.
    df["EMA50"] = 105.0

    assert latest_cross(df, "BULLISH") == 0
    print("PASS: Older golden-cross alignment is accepted.")


def test_old_death_cross():
    df = create_data()

    # EMA50 is already below EMA200 throughout the available history.
    df["EMA50"] = 95.0

    assert latest_cross(df, "BEARISH") == 0
    print("PASS: Older death-cross alignment is accepted.")


def test_wrong_alignment_rejected():
    df = create_data()

    df["EMA50"] = 95.0

    assert latest_cross(df, "BULLISH") is None
    assert latest_cross(df, "BEARISH") == 0

    print("PASS: Wrong EMA alignment is rejected.")


def test_bos_up():
    df = create_data()

    df.loc[210:, "EMA50"] = 105.0

    df.loc[220, "high"] = 112.0
    df.loc[230, "low"] = 100.0
    df.loc[240, "close"] = 113.0

    events = find_bos_up_events(df)

    assert len(events) == 1
    assert events[0]["index"] == 240
    assert events[0]["resistance"] == 112.0

    print("PASS: BOS UP requires retest and resistance breakout.")


def test_bos_down():
    df = create_data()

    df.loc[:209, "EMA50"] = 101.0
    df.loc[210:, "EMA50"] = 95.0

    df.loc[220, "low"] = 90.0
    df.loc[230, "high"] = 100.0
    df.loc[240, "close"] = 89.0

    events = find_bos_down_events(df)

    assert len(events) == 1
    assert events[0]["index"] == 240
    assert events[0]["support"] == 90.0

    print("PASS: BOS DOWN requires EMA200 retest and support break.")


def test_special_bos_up():
    df = create_data()

    resistance = 110.0

    df.loc[244, "EMA200"] = 109.0
    df.loc[245, "EMA200"] = 111.0

    bullish_events = [{
        "index": 240,
        "resistance": resistance
    }]

    events = find_special_bos_up_events(df, bullish_events)

    assert len(events) == 1
    assert events[0]["index"] == 245

    print("PASS: Special BOS UP waits for EMA200 crossover.")


def test_activity_levels():
    assert get_activity(15_000_000) == "HIGH"
    assert get_activity(5_000_000) == "MODERATE"
    assert get_activity(500_000) == "LOW"

    print("PASS: Market activity levels are classified correctly.")


def test_timeframe_rules():
    assert TIMEFRAMES["BOS UP"] == [
        "15m", "30m", "1h", "2h"
    ]

    assert TIMEFRAMES["SPECIAL BOS UP"] == [
        "15m", "30m", "1h", "2h"
    ]

    assert TIMEFRAMES["BOS DOWN"] == [
        "15m", "30m", "1h"
    ]

    assert TIMEFRAMES["BULLISH RSI DIVERGENCE"] == [
        "15m", "30m", "1h"
    ]

    print("PASS: Each strategy has the correct timeframes.")


def test_divergence_requires_bearish_cross():
    df = create_data()

    events = find_bullish_divergence_events(df)

    assert events == []

    print("PASS: Divergence is rejected without bearish EMA alignment.")


if __name__ == "__main__":

    print("\nSTARTING SIGNAL ACCURACY TESTS\n")

    test_bullish_cross()
    test_bearish_cross()
    test_old_golden_cross()
    test_old_death_cross()
    test_wrong_alignment_rejected()
    test_bos_up()
    test_bos_down()
    test_special_bos_up()
    test_activity_levels()
    test_timeframe_rules()
    test_divergence_requires_bearish_cross()

    print("\nALL SIGNAL ACCURACY TESTS PASSED.")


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


def create_data(size=280):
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


def create_valid_divergence_data():
    df = create_data(280)

    df["EMA50"] = 101.0
    df["EMA200"] = 110.0

    df.loc[220, "low"] = 100.0
    df.loc[230, "low"] = 99.0
    df.loc[230, "RSI14"] = 30.0

    for i in range(236, 240):
        df.loc[i, "open"] = 100.2
        df.loc[i, "high"] = 100.5
        df.loc[i, "low"] = 99.8
        df.loc[i, "close"] = 100.0

    df.loc[240, "high"] = 102.0
    df.loc[240, "low"] = 100.0
    df.loc[240, "close"] = 101.5

    df.loc[250, "low"] = 99.5

    df.loc[265, "low"] = 98.0
    df.loc[265, "close"] = 99.0
    df.loc[265, "RSI14"] = 40.0

    return df


# =====================================
# EMA CROSSOVER TESTS
# =====================================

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
    df["EMA50"] = 105.0

    assert latest_cross(df, "BULLISH") == 0

    print("PASS: Older golden-cross alignment is accepted.")


def test_old_death_cross():
    df = create_data()
    df["EMA50"] = 95.0

    assert latest_cross(df, "BEARISH") == 0

    print("PASS: Older death-cross alignment is accepted.")


def test_wrong_alignment_rejected():
    df = create_data()
    df["EMA50"] = 95.0

    assert latest_cross(df, "BULLISH") is None
    assert latest_cross(df, "BEARISH") == 0

    print("PASS: Wrong EMA alignment is rejected.")


# =====================================
# BOS UP TESTS
# =====================================

def test_bos_up():
    df = create_data()

    df.loc[210:, "EMA50"] = 105.0
    df.loc[220, "high"] = 112.0

    # Actual EMA200 touch.
    df.loc[230, "low"] = 100.0

    # Resistance breakout.
    df.loc[240, "close"] = 113.0

    events = find_bos_up_events(df)

    assert len(events) == 1
    assert events[0]["index"] == 240
    assert events[0]["resistance"] == 112.0

    print("PASS: BOS UP accepts an actual EMA200 touch.")


def test_bos_up_rejects_retest_above_ema200():
    df = create_data()

    df.loc[210:, "EMA50"] = 105.0
    df.loc[220, "high"] = 112.0

    # Price approaches EMA200 but never touches it.
    df.loc[230, "low"] = 100.1

    # Resistance breakout without an actual EMA200 touch.
    df.loc[240, "close"] = 113.0

    events = find_bos_up_events(df)

    assert events == []

    print(
        "PASS: BOS UP rejects retests that remain above EMA200."
    )


def test_bos_up_rejects_excessive_ema200_drop():
    df = create_data()

    df.loc[210:, "EMA50"] = 105.0
    df.loc[220, "high"] = 112.0

    # Valid EMA200 touch.
    df.loc[230, "low"] = 100.0

    # Price falls more than 0.5% below EMA200.
    df.loc[235, "low"] = 98.9

    # Breakout without another valid retest.
    df.loc[240, "close"] = 113.0

    events = find_bos_up_events(df)

    assert events == []

    print(
        "PASS: BOS UP rejects breakout after excessive EMA200 drop."
    )


# =====================================
# BOS DOWN TEST
# =====================================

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


# =====================================
# SPECIAL BOS UP TEST
# =====================================

def test_special_bos_up():
    df = create_data()

    resistance = 110.0

    df.loc[244, "EMA200"] = 109.0
    df.loc[245, "EMA200"] = 111.0

    bullish_events = [
        {"index": 240, "resistance": resistance}
    ]

    events = find_special_bos_up_events(
        df,
        bullish_events
    )

    assert len(events) == 1
    assert events[0]["index"] == 245

    print("PASS: Special BOS UP waits for EMA200 crossover.")


# =====================================
# ACTIVITY TEST
# =====================================

def test_activity_levels():

    assert get_activity(15_000_000) == "HIGH"
    assert get_activity(5_000_000) == "MODERATE"
    assert get_activity(500_000) == "LOW"

    print("PASS: Market activity levels are classified correctly.")


# =====================================
# TIMEFRAME TEST
# =====================================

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


# =====================================
# DIVERGENCE TESTS
# =====================================

def test_divergence_requires_bearish_cross():
    df = create_data()

    events = find_bullish_divergence_events(df)

    assert events == []

    print("PASS: Divergence rejected without bearish EMA alignment.")


def test_valid_bullish_divergence():
    df = create_valid_divergence_data()

    events = find_bullish_divergence_events(df)

    assert len(events) == 1

    event = events[0]

    assert event["signal"] == "BULLISH RSI DIVERGENCE"
    assert event["first_low"] == 99.0
    assert event["second_low"] == 98.0
    assert event["first_rsi"] == 30.0
    assert event["second_rsi"] == 40.0
    assert event["index"] == 270

    print("PASS: Complete bullish RSI divergence sequence detected.")


def test_divergence_rejects_excessive_first_break():
    df = create_valid_divergence_data()

    df.loc[230, "low"] = 98.0

    events = find_bullish_divergence_events(df)

    assert events == []

    print("PASS: Divergence rejects first breaks exceeding 1.5%.")


def test_divergence_rejects_lower_rsi_low():
    df = create_valid_divergence_data()

    df.loc[265, "RSI14"] = 25.0

    events = find_bullish_divergence_events(df)

    assert events == []

    print("PASS: Divergence rejects a lower second RSI low.")


# =====================================
# RUN ALL TESTS
# =====================================

if __name__ == "__main__":

    print("\nSTARTING SIGNAL ACCURACY TESTS\n")

    test_bullish_cross()
    test_bearish_cross()
    test_old_golden_cross()
    test_old_death_cross()
    test_wrong_alignment_rejected()

    test_bos_up()
    test_bos_up_rejects_retest_above_ema200()
    test_bos_up_rejects_excessive_ema200_drop()

    test_bos_down()
    test_special_bos_up()

    test_activity_levels()
    test_timeframe_rules()

    test_divergence_requires_bearish_cross()
    test_valid_bullish_divergence()
    test_divergence_rejects_excessive_first_break()
    test_divergence_rejects_lower_rsi_low()

    print("\nALL SIGNAL ACCURACY TESTS PASSED.")

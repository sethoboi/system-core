from scanner import (
    TIMEFRAMES,
    get_activity,
    latest_cross
)

import pandas as pd


def test_timeframes():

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

    print("PASS: Strategy timeframes configured correctly.")


def test_bullish_cross():

    df = pd.DataFrame({
        "EMA50": [99.0, 99.0, 101.0, 102.0],
        "EMA200": [100.0, 100.0, 100.0, 100.0]
    })

    assert latest_cross(df, "BULLISH") == 2

    print("PASS: Bullish EMA crossover detected.")


def test_bearish_cross():

    df = pd.DataFrame({
        "EMA50": [101.0, 101.0, 99.0, 98.0],
        "EMA200": [100.0, 100.0, 100.0, 100.0]
    })

    assert latest_cross(df, "BEARISH") == 2

    print("PASS: Bearish EMA crossover detected.")


def test_activity():

    assert get_activity(15_000_000) == "HIGH"
    assert get_activity(5_000_000) == "MODERATE"
    assert get_activity(500_000) == "LOW"

    print("PASS: Market activity classification works.")


if __name__ == "__main__":

    print("\nSTARTING STRATEGY TESTS\n")

    test_timeframes()
    test_bullish_cross()
    test_bearish_cross()
    test_activity()

    print("\nALL BASIC STRATEGY TESTS PASSED.")

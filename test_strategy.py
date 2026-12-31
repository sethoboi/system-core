
import pandas as pd

from scanner import (
    TIMEFRAMES,
    find_ema200_retest,
    get_broken_resistance,
    find_special_bos_up_events,
    find_second_bos_down
)


def test_timeframes():

    assert TIMEFRAMES == ["15m", "30m", "1h"]

    print("PASS: All three timeframes configured.")


def test_bullish_retest():

    df = pd.DataFrame({
        "EMA50": [110.0] * 10,
        "EMA200": [100.0] * 10,
        "low": [105.0] * 10,
        "close": [110.0] * 10
    })

    df.loc[8, "low"] = 100.0
    df.loc[8, "close"] = 102.0

    result = find_ema200_retest(df, 9, "BULLISH")

    assert result == 8

    print("PASS: Bullish EMA200 retest detected.")


def test_bearish_retest():

    df = pd.DataFrame({
        "EMA50": [90.0] * 10,
        "EMA200": [100.0] * 10,
        "high": [95.0] * 10,
        "close": [90.0] * 10
    })

    df.loc[8, "high"] = 100.0
    df.loc[8, "close"] = 98.0

    result = find_ema200_retest(df, 9, "BEARISH")

    assert result == 8

    print("PASS: Bearish EMA200 retest detected.")


def test_resistance():

    df = pd.DataFrame({
        "high": [90.0] * 20,
        "Swing_High": [False] * 20
    })

    df.loc[5, "high"] = 120.0
    df.loc[5, "Swing_High"] = True

    result = get_broken_resistance(df, 12)

    assert result == 120.0

    print("PASS: Broken resistance retrieved.")


def test_special_bos_up():

    df = pd.DataFrame({
        "EMA200": [98.0, 99.0, 100.0, 101.0],
        "EMA50": [110.0, 111.0, 112.0, 113.0]
    })

    bullish_bos = [{
        "index": 2,
        "resistance": 100.0
    }]

    result = find_special_bos_up_events(
        df,
        bullish_bos
    )

    assert len(result) == 1
    assert result[0]["index"] == 3

    print("PASS: Special BOS UP crossover detected.")


def test_second_bos_down():

    df = pd.DataFrame({
        "high": [90.0] * 25,
        "low": [85.0] * 25,
        "close": [90.0] * 25,
        "Swing_High": [False] * 25
    })

    # Initial BOS DOWN
    df.loc[2, "close"] = 80.0

    # Small upward pullback
    df.loc[10, "high"] = 100.0
    df.loc[10, "Swing_High"] = True

    # Price breaks below pullback starting low
    df.loc[16, "close"] = 84.0

    initial_bos = {"index": 2}

    result = find_second_bos_down(
        df,
        initial_bos
    )

    assert result is not None
    assert result["index"] == 16

    print("PASS: Second BOS DOWN detected.")


if __name__ == "__main__":

    print("\nSTARTING STRATEGY TESTS\n")

    test_timeframes()
    test_bullish_retest()
    test_bearish_retest()
    test_resistance()
    test_special_bos_up()
    test_second_bos_down()

    print("\nALL BASIC STRATEGY TESTS PASSED.")

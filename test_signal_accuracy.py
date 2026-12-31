
import pandas as pd

from scanner import (
    find_qualifying_bos_events,
    find_special_bos_up_events,
    find_second_bos_down,
    find_bullish_divergence_after_bos
)


def create_test_data(size=40):
    return pd.DataFrame({
        "high": [90.0] * size,
        "low": [85.0] * size,
        "close": [90.0] * size,
        "EMA50": [90.0] * size,
        "EMA200": [100.0] * size,
        "RSI14": [50.0] * size,
        "Swing_High": [False] * size,
        "Structure": ["NONE"] * size
    })


def test_bos_up():
    df = create_test_data(30)

    df["EMA50"] = 110.0
    df.loc[10, "high"] = 120.0
    df.loc[10, "Swing_High"] = True
    df.loc[15, "low"] = 100.0
    df.loc[15, "close"] = 102.0
    df.loc[20, "Structure"] = "BULLISH_BOS"
    df.loc[20, "close"] = 121.0

    bullish, bearish = find_qualifying_bos_events(df)

    assert len(bullish) == 1
    assert bullish[0]["resistance"] == 120.0
    assert len(bearish) == 0

    print("PASS: BOS UP breaks resistance above EMA50.")


def test_bos_up_rejects_low_resistance():
    df = create_test_data(30)

    df["EMA50"] = 110.0
    df.loc[10, "high"] = 105.0
    df.loc[10, "Swing_High"] = True
    df.loc[15, "low"] = 100.0
    df.loc[15, "close"] = 102.0
    df.loc[20, "Structure"] = "BULLISH_BOS"
    df.loc[20, "close"] = 106.0

    bullish, _ = find_qualifying_bos_events(df)

    assert len(bullish) == 0

    print("PASS: BOS UP rejects resistance below EMA50.")


def test_bos_down():
    df = create_test_data(30)

    df["EMA50"] = 90.0
    df.loc[15, "high"] = 100.0
    df.loc[15, "close"] = 98.0
    df.loc[20, "Structure"] = "BEARISH_BOS"

    bullish, bearish = find_qualifying_bos_events(df)

    assert len(bearish) == 1
    assert bearish[0]["signal"] == "BOS DOWN"
    assert len(bullish) == 0

    print("PASS: BOS DOWN requires bearish EMA alignment and rejection.")


def test_special_bos_up():
    df = pd.DataFrame({
        "EMA200": [98.0, 99.0, 100.0, 101.0],
        "EMA50": [110.0, 111.0, 112.0, 113.0]
    })

    bullish_bos = [{
        "index": 2,
        "resistance": 100.0
    }]

    events = find_special_bos_up_events(df, bullish_bos)

    assert len(events) == 1
    assert events[0]["index"] == 3

    print("PASS: Special BOS UP waits for EMA200 crossover.")


def create_divergence_data():
    df = create_test_data(40)

    # Initial BOS DOWN
    df.loc[2, "close"] = 80.0

    # Upward pullback
    df.loc[10, "high"] = 100.0
    df.loc[10, "Swing_High"] = True

    # Second BOS DOWN
    df.loc[16, "close"] = 84.0

    # First divergence low
    df.loc[25, "low"] = 80.0
    df.loc[25, "RSI14"] = 30.0

    # Second divergence low
    df.loc[35, "low"] = 75.0
    df.loc[35, "RSI14"] = 35.0

    return df


def test_second_bos_down():
    df = create_divergence_data()

    result = find_second_bos_down(
        df,
        {"index": 2}
    )

    assert result is not None
    assert result["index"] == 16

    print("PASS: Second BOS DOWN detected after pullback.")


def test_bullish_rsi_divergence():
    df = create_divergence_data()

    bearish_bos = [{"index": 2}]

    events = find_bullish_divergence_after_bos(
        df,
        bearish_bos
    )

    assert len(events) == 1, (
        f"Expected one bullish divergence, got {len(events)}"
    )

    assert events[0]["signal"] == "BULLISH RSI DIVERGENCE"
    assert events[0]["second_bos_index"] == 16
    assert events[0]["index"] == 38

    print("PASS: Bullish RSI divergence confirmed after second BOS DOWN.")


if __name__ == "__main__":
    print("\nSTARTING SIGNAL ACCURACY TESTS\n")

    test_bos_up()
    test_bos_up_rejects_low_resistance()
    test_bos_down()
    test_special_bos_up()
    test_second_bos_down()
    test_bullish_rsi_divergence()

    print("\nALL SIGNAL ACCURACY TESTS PASSED.")

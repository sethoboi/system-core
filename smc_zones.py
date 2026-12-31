
import pandas as pd


def detect_liquidity_sweeps(df, lookback=10):
    df = df.copy()

    previous_high = df["high"].shift(1).rolling(lookback).max()
    previous_low = df["low"].shift(1).rolling(lookback).min()

    df["Liquidity_Sweep"] = "NONE"
    df["Sweep_Level"] = float("nan")

    bullish_trap = (
        (df["high"] > previous_high) &
        (df["close"] < previous_high)
    )

    bearish_trap = (
        (df["low"] < previous_low) &
        (df["close"] > previous_low)
    )

    df.loc[bullish_trap, "Liquidity_Sweep"] = "BUY_SIDE_SWEEP"
    df.loc[bullish_trap, "Sweep_Level"] = previous_high[bullish_trap]

    df.loc[bearish_trap, "Liquidity_Sweep"] = "SELL_SIDE_SWEEP"
    df.loc[bearish_trap, "Sweep_Level"] = previous_low[bearish_trap]

    return df


def detect_fvg(df):
    df = df.copy()

    df["FVG"] = "NONE"
    df["FVG_Lower"] = float("nan")
    df["FVG_Upper"] = float("nan")

    bullish = df["low"] > df["high"].shift(2)
    bearish = df["high"] < df["low"].shift(2)

    df.loc[bullish, "FVG"] = "BULLISH_FVG"
    df.loc[bullish, "FVG_Lower"] = df["high"].shift(2)
    df.loc[bullish, "FVG_Upper"] = df["low"]

    df.loc[bearish, "FVG"] = "BEARISH_FVG"
    df.loc[bearish, "FVG_Lower"] = df["high"]
    df.loc[bearish, "FVG_Upper"] = df["low"].shift(2)

    return df


def detect_order_blocks(df):
    df = df.copy()

    df["Order_Block"] = "NONE"
    df["OB_Lower"] = float("nan")
    df["OB_Upper"] = float("nan")

    body = (df["close"] - df["open"]).abs()
    average_body = body.rolling(20).mean().shift(1)

    for i in range(21, len(df)):

        strong_move = (
            pd.notna(average_body.iloc[i])
            and body.iloc[i] > 1.5 * average_body.iloc[i]
        )

        if not strong_move:
            continue

        previous_candle = i - 1

        # Bullish Order Block
        if (
            df["close"].iloc[i] > df["open"].iloc[i]
            and df["close"].iloc[previous_candle]
            < df["open"].iloc[previous_candle]
        ):
            df.loc[df.index[i], "Order_Block"] = "BULLISH_OB"
            df.loc[df.index[i], "OB_Lower"] = df["low"].iloc[previous_candle]
            df.loc[df.index[i], "OB_Upper"] = df["high"].iloc[previous_candle]

        # Bearish Order Block
        elif (
            df["close"].iloc[i] < df["open"].iloc[i]
            and df["close"].iloc[previous_candle]
            > df["open"].iloc[previous_candle]
        ):
            df.loc[df.index[i], "Order_Block"] = "BEARISH_OB"
            df.loc[df.index[i], "OB_Lower"] = df["low"].iloc[previous_candle]
            df.loc[df.index[i], "OB_Upper"] = df["high"].iloc[previous_candle]

    return df

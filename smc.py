import pandas as pd


def detect_market_structure(df, swing_length=5):

    df = df.copy()

    df["Swing_High"] = False
    df["Swing_Low"] = False

    # Identify swing highs and lows
    for i in range(swing_length, len(df) - swing_length):

        high_range = df["high"].iloc[
            i-swing_length:i+swing_length+1
        ]

        low_range = df["low"].iloc[
            i-swing_length:i+swing_length+1
        ]

        if df["high"].iloc[i] == high_range.max():
            df.loc[df.index[i], "Swing_High"] = True

        if df["low"].iloc[i] == low_range.min():
            df.loc[df.index[i], "Swing_Low"] = True

    # Track confirmed swing levels
    last_high = None
    last_low = None
    previous_trend = "NEUTRAL"

    df["Structure"] = "NONE"

    for i in range(len(df)):

        if df["Swing_High"].iloc[i]:
            last_high = df["high"].iloc[i]

        if df["Swing_Low"].iloc[i]:
            last_low = df["low"].iloc[i]

        close = df["close"].iloc[i]

        if last_high is not None and close > last_high:

            if previous_trend == "BEARISH":
                df.loc[df.index[i], "Structure"] = "BULLISH_CHOCH"
            else:
                df.loc[df.index[i], "Structure"] = "BULLISH_BOS"

            previous_trend = "BULLISH"
            last_high = None

        elif last_low is not None and close < last_low:

            if previous_trend == "BULLISH":
                df.loc[df.index[i], "Structure"] = "BEARISH_CHOCH"
            else:
                df.loc[df.index[i], "Structure"] = "BEARISH_BOS"

            previous_trend = "BEARISH"
            last_low = None

    return df


def latest_structure(df):

    signals = df[df["Structure"] != "NONE"]

    if signals.empty:
        return "NO STRUCTURE BREAK"

    return signals.iloc[-1]["Structure"]
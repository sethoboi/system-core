
import pandas as pd


def calculate_indicators(df):

    df = df.copy()

    # EMA 50
    df["EMA50"] = df["close"].ewm(
        span=50,
        adjust=False
    ).mean()

    # EMA 200
    df["EMA200"] = df["close"].ewm(
        span=200,
        adjust=False
    ).mean()

    # RSI 14
    delta = df["close"].diff()

    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(
        alpha=1 / 14,
        adjust=False,
        min_periods=14
    ).mean()

    avg_loss = loss.ewm(
        alpha=1 / 14,
        adjust=False,
        min_periods=14
    ).mean()

    rs = avg_gain / avg_loss

    df["RSI14"] = 100 - (100 / (1 + rs))

    # Handle zero-loss and zero-gain situations.
    df.loc[
        (avg_loss == 0) & (avg_gain > 0),
        "RSI14"
    ] = 100

    df.loc[
        (avg_gain == 0) & (avg_loss > 0),
        "RSI14"
    ] = 0

    df.loc[
        (avg_gain == 0) & (avg_loss == 0),
        "RSI14"
    ] = 50

    return df


def check_trend(df):

    latest = df.iloc[-1]

    if latest["close"] > latest["EMA50"] > latest["EMA200"]:
        return "BULLISH"

    elif latest["close"] < latest["EMA50"] < latest["EMA200"]:
        return "BEARISH"

    return "NEUTRAL"

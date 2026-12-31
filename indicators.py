
import pandas as pd


# ==========================================
# CALCULATE INDICATORS
# ==========================================

def calculate_indicators(df):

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
        alpha=1/14,
        adjust=False,
        min_periods=14
    ).mean()

    avg_loss = loss.ewm(
        alpha=1/14,
        adjust=False,
        min_periods=14
    ).mean()

    rs = avg_gain / avg_loss

    df["RSI14"] = 100 - (100 / (1 + rs))

    return df


# ==========================================
# CHECK MARKET TREND
# ==========================================

def check_trend(df):

    latest = df.iloc[-1]

    if latest["close"] > latest["EMA50"] > latest["EMA200"]:
        return "BULLISH"

    elif latest["close"] < latest["EMA50"] < latest["EMA200"]:
        return "BEARISH"

    else:
        return "NEUTRAL"


# ==========================================
# BULLISH RSI DIVERGENCE
# ==========================================

def detect_bullish_divergence(
    df,
    lookback=60,
    pivot_strength=3
):

    data = df.copy()

    data["Bullish_Divergence"] = False

    if len(data) < lookback:
        return data

    start = max(0, len(data) - lookback)

    pivot_lows = []

    for i in range(
        start + pivot_strength,
        len(data) - pivot_strength
    ):

        current_low = data["low"].iloc[i]

        left_lows = data["low"].iloc[
            i - pivot_strength:i
        ]

        right_lows = data["low"].iloc[
            i + 1:i + pivot_strength + 1
        ]

        if (
            current_low < left_lows.min()
            and current_low < right_lows.min()
        ):

            pivot_lows.append(i)

    if len(pivot_lows) < 2:
        return data

    previous = pivot_lows[-2]
    current = pivot_lows[-1]

    previous_price = data["low"].iloc[previous]
    current_price = data["low"].iloc[current]

    previous_rsi = data["RSI14"].iloc[previous]
    current_rsi = data["RSI14"].iloc[current]

    if pd.isna(previous_rsi) or pd.isna(current_rsi):
        return data

    # Price lower low + RSI higher low
    if (
        current_price < previous_price
        and current_rsi > previous_rsi
    ):

        # Confirm only after the pivot candles have closed
        confirmation_index = current + pivot_strength

        if confirmation_index < len(data):

            data.loc[
                data.index[confirmation_index],
                "Bullish_Divergence"
            ] = True

    return data

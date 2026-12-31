
import pandas as pd


def detect_market_structure(df, swing_length=5):

    df = df.copy()

    df["Swing_High"] = False
    df["Swing_Low"] = False
    df["Structure"] = "NONE"

    # ======================================
    # IDENTIFY CONFIRMED SWING POINTS
    # ======================================

    for i in range(
        swing_length,
        len(df) - swing_length
    ):

        high_range = df["high"].iloc[
            i - swing_length:i + swing_length + 1
        ]

        low_range = df["low"].iloc[
            i - swing_length:i + swing_length + 1
        ]

        if df["high"].iloc[i] == high_range.max():

            df.loc[
                df.index[i],
                "Swing_High"
            ] = True

        if df["low"].iloc[i] == low_range.min():

            df.loc[
                df.index[i],
                "Swing_Low"
            ] = True

    # ======================================
    # TRACK ONLY CONFIRMED SWING LEVELS
    # ======================================

    last_high = None
    last_low = None

    previous_trend = "NEUTRAL"

    for i in range(len(df)):

        # A swing at position i-swing_length
        # only becomes usable now, after confirmation.

        confirmed_index = i - swing_length

        if confirmed_index >= 0:

            if df["Swing_High"].iloc[confirmed_index]:

                last_high = float(
                    df["high"].iloc[confirmed_index]
                )

            if df["Swing_Low"].iloc[confirmed_index]:

                last_low = float(
                    df["low"].iloc[confirmed_index]
                )

        close = float(df["close"].iloc[i])

        # ==================================
        # BULLISH STRUCTURE BREAK
        # ==================================

        if (
            last_high is not None
            and close > last_high
        ):

            if previous_trend == "BEARISH":

                df.loc[
                    df.index[i],
                    "Structure"
                ] = "BULLISH_CHOCH"

            else:

                df.loc[
                    df.index[i],
                    "Structure"
                ] = "BULLISH_BOS"

            previous_trend = "BULLISH"

            # Prevent repeated breaks of the same level.
            last_high = None

        # ==================================
        # BEARISH STRUCTURE BREAK
        # ==================================

        elif (
            last_low is not None
            and close < last_low
        ):

            if previous_trend == "BULLISH":

                df.loc[
                    df.index[i],
                    "Structure"
                ] = "BEARISH_CHOCH"

            else:

                df.loc[
                    df.index[i],
                    "Structure"
                ] = "BEARISH_BOS"

            previous_trend = "BEARISH"

            # Prevent repeated breaks of the same level.
            last_low = None

    return df


def latest_structure(df):

    signals = df[
        df["Structure"] != "NONE"
    ]

    if signals.empty:
        return "NO STRUCTURE BREAK"

    return signals.iloc[-1]["Structure"]

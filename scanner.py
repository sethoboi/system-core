
def find_bos_up_events(df):

    events = []

    cross_index = latest_cross(df, "BULLISH")

    if cross_index is None:
        return events

    swing_highs, _ = confirmed_swings(df)

    highest_resistance = None
    retest_found = False

    for i in range(cross_index + 1, len(df)):

        candle = df.iloc[i]

        newly_confirmed = [
            swing for swing in swing_highs
            if swing + SWING_LENGTH == i
        ]

        for swing in newly_confirmed:

            level = float(df.iloc[swing]["high"])

            if (
                highest_resistance is None
                or level > highest_resistance
            ):
                highest_resistance = level
                retest_found = False

        if highest_resistance is None:
            continue

        ema200 = float(candle["EMA200"])
        candle_low = float(candle["low"])

        lower_limit = (
            ema200 * (1 - EMA200_RETEST_TOLERANCE)
        )

        upper_limit = (
            ema200 * (1 + EMA200_RETEST_TOLERANCE)
        )

        # CANCEL RETEST IF PRICE FALLS TOO FAR BELOW EMA200
        if candle_low < lower_limit:
            retest_found = False

        # ACCEPT A NEW VALID EMA200 RETEST
        elif lower_limit <= candle_low <= upper_limit:
            retest_found = True

        previous_close = float(df.iloc[i - 1]["close"])

        if (
            retest_found
            and previous_close <= highest_resistance
            and float(candle["close"]) > highest_resistance
            and float(candle["EMA50"]) > float(candle["EMA200"])
            and highest_resistance > float(candle["EMA50"])
        ):

            events.append({
                "index": i,
                "signal": "BOS UP",
                "resistance": highest_resistance
            })

            retest_found = False

    return events

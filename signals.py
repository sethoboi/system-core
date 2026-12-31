def generate_signal(one_hour, fifteen_min):

    long_trend = (
        one_hour["price"] > one_hour["ema50"]
        and one_hour["price"] > one_hour["ema200"]
        and one_hour["ema50"] > one_hour["ema200"]
    )

    short_trend = (
        one_hour["price"] < one_hour["ema50"]
        and one_hour["price"] < one_hour["ema200"]
        and one_hour["ema50"] < one_hour["ema200"]
    )

    bullish_structure = fifteen_min["structure"] in [
        "BULLISH_BOS",
        "BULLISH_CHOCH"
    ]

    bearish_structure = fifteen_min["structure"] in [
        "BEARISH_BOS",
        "BEARISH_CHOCH"
    ]

    bullish_confirmation = (
        fifteen_min["liquidity"] == "SELL_SIDE_SWEEP"
        or fifteen_min["fvg"] == "BULLISH_FVG"
        or fifteen_min["order_block"] == "BULLISH_OB"
    )

    bearish_confirmation = (
        fifteen_min["liquidity"] == "BUY_SIDE_SWEEP"
        or fifteen_min["fvg"] == "BEARISH_FVG"
        or fifteen_min["order_block"] == "BEARISH_OB"
    )

    rsi = fifteen_min["rsi"]

    if (
        long_trend
        and bullish_structure
        and bullish_confirmation
        and 40 <= rsi <= 70
    ):
        return "LONG"

    elif (
        short_trend
        and bearish_structure
        and bearish_confirmation
        and 30 <= rsi <= 60
    ):
        return "SHORT"

    return "WAIT"
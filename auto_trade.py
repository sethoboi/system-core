
import pandas as pd


# ==========================================
# SWING HIGH AND LOW DETECTION
# ==========================================

def find_swing_points(data, strength=3):

    highs = []
    lows = []

    for i in range(strength, len(data) - strength):

        high = data["high"].iloc[i]
        low = data["low"].iloc[i]

        window_high = data["high"].iloc[
            i-strength:i+strength+1
        ].max()

        window_low = data["low"].iloc[
            i-strength:i+strength+1
        ].min()

        if high == window_high:
            highs.append((i, high))

        if low == window_low:
            lows.append((i, low))

    return highs, lows


# ==========================================
# 15M BOS / CHoCH DETECTION
# ==========================================

def find_structure_break(data, direction):

    if len(data) < 40:
        return None

    highs, lows = find_swing_points(data, strength=3)

    recent_start = max(1, len(data) - 20)

    if direction == "LONG":

        for swing_index, swing_price in reversed(highs):

            if swing_index < len(data) - 60:
                continue

            for i in range(len(data) - 1, recent_start - 1, -1):

                if i <= swing_index + 3:
                    continue

                previous_close = data["close"].iloc[i - 1]
                current_close = data["close"].iloc[i]

                if (
                    previous_close <= swing_price
                    and current_close > swing_price
                ):

                    return {
                        "type": "Bullish BOS / CHoCH",
                        "level": swing_price,
                        "close": current_close,
                        "swing_index": swing_index
                    }

    elif direction == "SHORT":

        for swing_index, swing_price in reversed(lows):

            if swing_index < len(data) - 60:
                continue

            for i in range(len(data) - 1, recent_start - 1, -1):

                if i <= swing_index + 3:
                    continue

                previous_close = data["close"].iloc[i - 1]
                current_close = data["close"].iloc[i]

                if (
                    previous_close >= swing_price
                    and current_close < swing_price
                ):

                    return {
                        "type": "Bearish BOS / CHoCH",
                        "level": swing_price,
                        "close": current_close,
                        "swing_index": swing_index
                    }

    return None


# ==========================================
# COMPLETE TRADE ANALYSIS
# ==========================================

def analyze_trade_setup(one_hour, fifteen_min, direction):

    checks = []

    def add_check(name, passed, details):

        checks.append({
            "Condition": name,
            "Result": "PASS" if passed else "FAIL",
            "Details": str(details)
        })

    if one_hour is None or fifteen_min is None:

        add_check("Chart data", False, "Missing chart data")

        return {"checks": checks, "setup": None}

    one_hour = one_hour.copy()
    fifteen_min = fifteen_min.copy()

    required = ["open", "high", "low", "close"]

    if not all(c in one_hour.columns for c in required):

        add_check("1H data", False, "Required OHLC columns missing")

        return {"checks": checks, "setup": None}

    if not all(c in fifteen_min.columns for c in required):

        add_check("15M data", False, "Required OHLC columns missing")

        return {"checks": checks, "setup": None}

    if len(one_hour) < 210 or len(fifteen_min) < 60:

        add_check(
            "Candle history",
            False,
            f"1H: {len(one_hour)} candles; 15M: {len(fifteen_min)} candles"
        )

        return {"checks": checks, "setup": None}

    if direction not in ["LONG", "SHORT"]:

        add_check("Direction", False, "Choose LONG or SHORT")

        return {"checks": checks, "setup": None}

    # ======================================
    # 1H EMA TREND
    # ======================================

    one_hour["ema50"] = one_hour["close"].ewm(
        span=50,
        adjust=False
    ).mean()

    one_hour["ema200"] = one_hour["close"].ewm(
        span=200,
        adjust=False
    ).mean()

    h1 = one_hour.iloc[-1]

    if direction == "LONG":

        trend_confirmed = (
            h1["close"] > h1["ema50"]
            and h1["ema50"] > h1["ema200"]
        )

    else:

        trend_confirmed = (
            h1["close"] < h1["ema50"]
            and h1["ema50"] < h1["ema200"]
        )

    add_check(
        "1H EMA trend",
        trend_confirmed,
        (
            f"Price: {h1['close']:.8g}; "
            f"EMA50: {h1['ema50']:.8g}; "
            f"EMA200: {h1['ema200']:.8g}"
        )
    )

    # ======================================
    # 15M BOS / CHoCH
    # ======================================

    structure = find_structure_break(
        fifteen_min,
        direction
    )

    structure_confirmed = structure is not None

    if structure_confirmed:

        structure_details = (
            f"{structure['type']}; "
            f"broken level: {structure['level']:.8g}; "
            f"break close: {structure['close']:.8g}"
        )

    else:

        structure_details = (
            "No qualifying recent 15M swing-level break."
        )

    add_check(
        "15M BOS / CHoCH",
        structure_confirmed,
        structure_details
    )

    # ======================================
    # CHECK CONDITIONS
    # ======================================

    if not trend_confirmed or not structure_confirmed:

        return {
            "checks": checks,
            "setup": None
        }

    # ======================================
    # ENTRY AND STOP LOSS
    # ======================================

    entry = float(fifteen_min.iloc[-1]["close"])

    recent = fifteen_min.iloc[-12:]

    if direction == "LONG":

        stop_loss = float(recent["low"].min())

        if stop_loss >= entry:

            add_check(
                "Stop loss",
                False,
                "Stop loss is not below entry."
            )

            return {"checks": checks, "setup": None}

        risk = entry - stop_loss

        tp1 = entry + risk
        tp2 = entry + (risk * 2)
        tp3 = entry + (risk * 3)

    else:

        stop_loss = float(recent["high"].max())

        if stop_loss <= entry:

            add_check(
                "Stop loss",
                False,
                "Stop loss is not above entry."
            )

            return {"checks": checks, "setup": None}

        risk = stop_loss - entry

        tp1 = entry - risk
        tp2 = entry - (risk * 2)
        tp3 = entry - (risk * 3)

    add_check(
        "Stop loss",
        True,
        f"{stop_loss:.8g}"
    )

    # ======================================
    # FINAL SETUP
    # ======================================

    setup = {
        "direction": direction,
        "entry_type": structure["type"],
        "entry": entry,
        "stop_loss": stop_loss,
        "risk": risk,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "rr": "1:1, 1:2, 1:3",
        "confirmations": [
            "1H EMA50/EMA200 trend confirmed",
            structure["type"]
        ]
    }

    return {
        "checks": checks,
        "setup": setup
    }


# ==========================================
# COMPATIBILITY FUNCTION
# ==========================================

def detect_trade_setup(one_hour, fifteen_min, direction):

    result = analyze_trade_setup(
        one_hour,
        fifteen_min,
        direction
    )

    return result["setup"]

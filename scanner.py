
import os
import json
import time
import traceback
from pathlib import Path

import ccxt
import pandas as pd

from indicators import calculate_indicators
from smc import detect_market_structure
from telegram_alerts import send_telegram_alert


# =========================================================
# CONFIGURATION
# =========================================================

TIMEFRAMES = {
    "BOS UP": ["15m", "30m", "1h", "2h"],
    "SPECIAL BOS UP": ["15m", "30m", "1h", "2h"],
    "BOS DOWN": ["15m", "30m", "1h"],
    "BULLISH RSI DIVERGENCE": ["15m", "30m", "1h"],
}

CANDLE_LIMIT = 500
SWING_LENGTH = 5

EMA200_RETEST_TOLERANCE = 0.005
DIVERGENCE_FIRST_BREAK_LIMIT = 0.015

SCAN_DELAY = 0.05
PRODUCT_TYPE = "USDT-FUTURES"

STATE_FILE = Path("scanner_state.json")


# =========================================================
# BITGET CONNECTION
# =========================================================

exchange = ccxt.bitget({
    "enableRateLimit": True,
    "timeout": 30000,
    "options": {
        "defaultType": "swap",
        "defaultSubType": "linear",
    }
})


# =========================================================
# STATE MANAGEMENT
# =========================================================

def load_state():

    if not STATE_FILE.exists():
        return {"pending_choch": {}}

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            state = json.load(file)

        if not isinstance(state, dict):
            raise ValueError("Invalid state format")

        state.setdefault("pending_choch", {})

        return state

    except Exception as error:
        print("State loading error:", error)
        return {"pending_choch": {}}


def save_state(state):

    temporary_file = STATE_FILE.with_suffix(".tmp")

    with open(temporary_file, "w", encoding="utf-8") as file:
        json.dump(state, file, indent=4)

    temporary_file.replace(STATE_FILE)


# =========================================================
# CRYPTO USDT PERPETUAL MARKET FILTER
# =========================================================

def get_usdt_perpetual_symbols():

    print("Loading Bitget markets...")

    markets = exchange.load_markets(reload=True)

    symbols = []

    excluded_categories = {
        "stock",
        "stocks",
        "forex",
        "commodity",
        "commodities",
        "metal",
        "metals",
        "index",
    }

    for symbol, market in markets.items():

        try:

            if market.get("active") is False:
                continue

            if market.get("swap") is not True:
                continue

            if market.get("future") is True:
                continue

            if market.get("spot") is True:
                continue

            if market.get("contract") is not True:
                continue

            if market.get("linear") is not True:
                continue

            if market.get("quote") != "USDT":
                continue

            if market.get("settle") != "USDT":
                continue

            if market.get("expiry") is not None:
                continue

            info = market.get("info") or {}

            # Exclude instruments explicitly identified
            # as non-crypto by the exchange.
            excluded = False

            for key in (
                "symbolType",
                "assetType",
                "instrumentType",
                "category",
                "underlyingType",
            ):

                value = str(info.get(key, "")).lower()

                if value in excluded_categories:
                    excluded = True
                    break

            if excluded:
                continue

            # Require the Bitget USDT futures product
            # whenever the metadata provides this field.
            product_type = info.get("productType")

            if product_type:
                if str(product_type).upper() != PRODUCT_TYPE:
                    continue

            symbols.append(symbol)

        except Exception:
            continue

    symbols = sorted(set(symbols))

    print("Eligible USDT perpetual markets:", len(symbols))

    return symbols


# =========================================================
# CANDLE DATA
# =========================================================

def prepare_data(symbol, timeframe):

    candles = exchange.fetch_ohlcv(
        symbol,
        timeframe=timeframe,
        limit=CANDLE_LIMIT,
        params={"productType": PRODUCT_TYPE}
    )

    if not candles or len(candles) < 220:
        return None

    df = pd.DataFrame(
        candles,
        columns=[
            "timestamp",
            "open",
            "high",
            "low",
            "close",
            "volume",
        ]
    )

    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        unit="ms"
    )

    # Exclude the currently forming candle for
    # candle-based strategy calculations.
    df = df.iloc[:-1].copy()

    if len(df) < 220:
        return None

    df = calculate_indicators(df)

    df = detect_market_structure(
        df,
        swing_length=SWING_LENGTH
    )

    return df.reset_index(drop=True)


# =========================================================
# CONFIRMED SWINGS
# =========================================================

def confirmed_swings(df):

    highs = []
    lows = []

    for i in range(
        SWING_LENGTH,
        len(df) - SWING_LENGTH
    ):

        high_range = df["high"].iloc[
            i - SWING_LENGTH:i + SWING_LENGTH + 1
        ]

        low_range = df["low"].iloc[
            i - SWING_LENGTH:i + SWING_LENGTH + 1
        ]

        if df["high"].iloc[i] == high_range.max():
            highs.append(
                (i, float(df["high"].iloc[i]))
            )

        if df["low"].iloc[i] == low_range.min():
            lows.append(
                (i, float(df["low"].iloc[i]))
            )

    return highs, lows


# =========================================================
# EMA CROSSOVER
# =========================================================

def latest_cross(df):

    cross_up = (
        (df["EMA50"] > df["EMA200"]) &
        (df["EMA50"].shift(1) <= df["EMA200"].shift(1))
    )

    cross_down = (
        (df["EMA50"] < df["EMA200"]) &
        (df["EMA50"].shift(1) >= df["EMA200"].shift(1))
    )

    up_indices = df.index[cross_up].tolist()
    down_indices = df.index[cross_down].tolist()

    last_up = up_indices[-1] if up_indices else -1
    last_down = down_indices[-1] if down_indices else -1

    if last_up > last_down:
        return "BULLISH", last_up

    if last_down > last_up:
        return "BEARISH", last_down

    return "NONE", -1


# =========================================================
# BOS UP
# =========================================================

def find_bos_up_events(df):

    events = []

    trend, cross_index = latest_cross(df)

    if trend != "BULLISH" or cross_index < 0:
        return events

    highs, _ = confirmed_swings(df)

    resistance_points = [
        price
        for index, price in highs
        if index > cross_index
    ]

    if not resistance_points:
        return events

    resistance = max(resistance_points)

    retest_found = False

    for i in range(cross_index + 1, len(df)):

        row = df.iloc[i]

        ema200 = float(row["EMA200"])

        if (
            abs(float(row["low"]) - ema200) / ema200
            <= EMA200_RETEST_TOLERANCE
        ):
            retest_found = True

        if (
            retest_found
            and float(row["EMA50"]) > float(row["EMA200"])
            and resistance > float(row["EMA50"])
            and float(row["close"]) > resistance
        ):

            events.append({
                "index": i,
                "signal": "BOS UP",
                "resistance": resistance,
            })

            break

    return events


# =========================================================
# SPECIAL BOS UP
# =========================================================

def find_special_bos_up_events(df):

    events = []

    bos_events = find_bos_up_events(df)

    if not bos_events:
        return events

    bos = bos_events[-1]

    resistance = bos["resistance"]
    bos_index = bos["index"]

    for i in range(bos_index + 1, len(df)):

        previous = df.iloc[i - 1]
        current = df.iloc[i]

        crossed = (
            float(previous["EMA200"]) <= resistance
            and float(current["EMA200"]) > resistance
        )

        if crossed:

            events.append({
                "index": i,
                "signal": "SPECIAL BOS UP",
                "resistance": resistance,
            })

            break

    return events


# =========================================================
# BOS DOWN
# BOS DOWN IS SAVED, NOT SENT AS AN ALERT.
# =========================================================

def find_bos_down_events(df):

    events = []

    trend, cross_index = latest_cross(df)

    if trend != "BEARISH" or cross_index < 0:
        return events

    highs, lows = confirmed_swings(df)

    support_points = [
        price
        for index, price in lows
        if index > cross_index
    ]

    resistance_points = [
        price
        for index, price in highs
        if index > cross_index
    ]

    if not support_points or not resistance_points:
        return events

    support = min(support_points)
    resistance = max(resistance_points)

    retest_found = False

    for i in range(cross_index + 1, len(df)):

        row = df.iloc[i]

        ema200 = float(row["EMA200"])

        if (
            abs(float(row["high"]) - ema200) / ema200
            <= EMA200_RETEST_TOLERANCE
        ):
            retest_found = True

        if (
            retest_found
            and float(row["EMA50"]) < float(row["EMA200"])
            and float(row["close"]) < support
        ):

            events.append({
                "index": i,
                "signal": "BOS DOWN",
                "support": support,
                "resistance": resistance,
            })

            break

    return events


# =========================================================
# BULLISH RSI DIVERGENCE
# =========================================================

def find_bullish_divergence_events(df):

    events = []

    trend, cross_index = latest_cross(df)

    if trend != "BEARISH" or cross_index < 0:
        return events

    _, lows = confirmed_swings(df)

    if len(lows) < 2:
        return events

    first_setup = None

    # First BOS DOWN: small break below previous support.
    for i, first_low in lows:

        if i <= cross_index:
            continue

        previous_lows = [
            price
            for index, price in lows
            if index < i
        ]

        if not previous_lows:
            continue

        previous_support = previous_lows[-1]

        first_close = float(df["close"].iloc[i])

        if (
            first_close < previous_support
            and first_close >= (
                previous_support *
                (1 - DIVERGENCE_FIRST_BREAK_LIMIT)
            )
        ):

            first_setup = {
                "index": i,
                "price": first_low,
                "rsi": float(df["RSI14"].iloc[i]),
            }

            break

    if first_setup is None:
        return events

    first_index = first_setup["index"]

    # Wait for price to touch EMA50.
    pullback_index = None

    for i in range(first_index + 1, len(df)):

        row = df.iloc[i]

        if (
            float(row["high"]) >= float(row["EMA50"])
            and float(row["EMA50"]) > first_setup["price"]
        ):

            pullback_index = i
            break

    if pullback_index is None:
        return events

    # Find support established after the EMA50 pullback.
    post_pullback_lows = [
        (i, price)
        for i, price in lows
        if i > pullback_index
    ]

    if not post_pullback_lows:
        return events

    pullback_support = min(
        price for _, price in post_pullback_lows
    )

    # Look for the final breakdown below that support.
    for second_index, second_price in post_pullback_lows:

        if second_index != len(df) - 1:
            continue

        second_rsi = float(
            df["RSI14"].iloc[second_index]
        )

        second_close = float(
            df["close"].iloc[second_index]
        )

        if (
            second_price < first_setup["price"]
            and second_rsi > first_setup["rsi"]
            and second_close < pullback_support
            and float(df["EMA50"].iloc[second_index])
            < float(df["EMA200"].iloc[second_index])
        ):

            events.append({
                "index": second_index,
                "signal": "BULLISH RSI DIVERGENCE",
                "first_price_low": first_setup["price"],
                "second_price_low": second_price,
                "first_rsi": first_setup["rsi"],
                "second_rsi": second_rsi,
            })

            break

    return events


# =========================================================
# TELEGRAM ALERT SENDER
# =========================================================

def send_signal(symbol, timeframe, signal, df, details):

    price = float(df["close"].iloc[-1])

    event_timestamp = df["timestamp"].iloc[-1]

    send_telegram_alert(
        symbol=symbol,
        signal=signal,
        price=price,
        timeframe=timeframe,
        df=df,
        event_id=str(event_timestamp),
        activity="UNKNOWN",
        quote_volume=0,
        details=details
    )


# =========================================================
# ANALYZE ONE MARKET
# =========================================================

def analyze_coin(symbol, timeframe):

    df = prepare_data(symbol, timeframe)

    if df is None:
        return [], [], None

    latest_index = len(df) - 1

    alerts = []
    bos_down_setups = []

    event_functions = [
        find_bos_up_events,
        find_special_bos_up_events,
        find_bullish_divergence_events,
    ]

    for function in event_functions:

        for event in function(df):

            if event["index"] == latest_index:

                alerts.append({
                    "signal": event["signal"],
                    "details": event,
                })

    for event in find_bos_down_events(df):

        if event["index"] == latest_index:

            bos_down_setups.append(event)

    return alerts, bos_down_setups, df


# =========================================================
# CHOCH UP MONITOR
# =========================================================

def monitor_pending_choch(state):

    pending = state["pending_choch"]

    for setup_id in list(pending.keys()):

        setup = pending[setup_id]

        symbol = setup["symbol"]

        try:

            ticker = exchange.fetch_ticker(
                symbol,
                {"productType": PRODUCT_TYPE}
            )

            current_price = ticker.get("last")

            if current_price is None:
                continue

            current_price = float(current_price)

            resistance = float(setup["resistance"])

            previous_price = float(
                setup.get("last_price", current_price)
            )

            # Arm the setup when price is at/below resistance.
            if current_price <= resistance:
                setup["armed"] = True

            # Intrabar breakout above the saved resistance.
            if (
                setup.get("armed", False)
                and previous_price <= resistance
                and current_price > resistance
            ):

                timeframe = setup["timeframe"]

                df = prepare_data(symbol, timeframe)

                if df is not None:

                    send_signal(
                        symbol,
                        timeframe,
                        "CHOCH UP",
                        df,
                        {
                            "resistance": resistance,
                            "breakout_price": current_price,
                            "source": "Previous BOS DOWN",
                        }
                    )

                    del pending[setup_id]
                    save_state(state)

                    print(
                        "CHOCH UP sent:",
                        symbol,
                        timeframe
                    )

                    continue

            setup["last_price"] = current_price

        except Exception as error:

            print(
                f"CHOCH monitoring error for {symbol}: {error}"
            )

    save_state(state)


# =========================================================
# MAIN SCANNER
# =========================================================

def run_scanner():

    print("=" * 55)
    print("BITGET AI SMC TRADER SCANNER")
    print("=" * 55)

    state = load_state()

    symbols = get_usdt_perpetual_symbols()

    if not symbols:
        print("No eligible USDT perpetual markets found.")
        return

    scanned = 0
    errors = 0

    for symbol in symbols:

        for timeframe in (
            "15m",
            "30m",
            "1h",
            "2h",
        ):

            try:

                alerts, bos_down_setups, df = analyze_coin(
                    symbol,
                    timeframe
                )

                if df is None:
                    continue

                scanned += 1

                # Send BOS UP, SPECIAL BOS UP,
                # and BULLISH RSI DIVERGENCE.
                for alert in alerts:

                    send_signal(
                        symbol,
                        timeframe,
                        alert["signal"],
                        df,
                        alert["details"]
                    )

                # Save BOS DOWN without sending it.
                for event in bos_down_setups:

                    setup_id = (
                        f"{symbol}|{timeframe}|"
                        f"{df['timestamp'].iloc[-1]}|BOS_DOWN"
                    )

                    if setup_id not in state["pending_choch"]:

                        ticker = exchange.fetch_ticker(
                            symbol,
                            {"productType": PRODUCT_TYPE}
                        )

                        current_price = float(
                            ticker.get("last")
                            or df["close"].iloc[-1]
                        )

                        resistance = float(
                            event["resistance"]
                        )

                        state["pending_choch"][setup_id] = {
                            "symbol": symbol,
                            "timeframe": timeframe,
                            "support": float(event["support"]),
                            "resistance": resistance,
                            "last_price": current_price,
                            "armed": current_price <= resistance,
                            "created_at": str(
                                df["timestamp"].iloc[-1]
                            ),
                        }

                        print(
                            "Saved BOS DOWN setup:",
                            symbol,
                            timeframe,
                            "Resistance:",
                            resistance
                        )

                        save_state(state)

                time.sleep(SCAN_DELAY)

            except Exception as error:

                errors += 1

                print(
                    f"Scan error: {symbol} {timeframe}: {error}"
                )

                continue

    # Monitor previously saved BOS DOWN setups.
    monitor_pending_choch(state)

    save_state(state)

    print("=" * 55)
    print("SCAN COMPLETED")
    print("Eligible markets:", len(symbols))
    print("Market/timeframe scans:", scanned)
    print("Errors:", errors)
    print(
        "Pending CHOCH setups:",
        len(state["pending_choch"])
    )
    print("=" * 55)


# =========================================================
# GITHUB ACTIONS ENTRY POINT
# =========================================================

if __name__ == "__main__":

    try:
        run_scanner()

    except Exception:
        print("FATAL SCANNER ERROR")
        traceback.print_exc()
        raise

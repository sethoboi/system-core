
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

# Scan the 500 highest-volume eligible markets.
MAX_MARKETS = 500

STATE_FILE = Path("scanner_state.json")


# =========================================================
# BITGET CONNECTION
# =========================================================

exchange = ccxt.bitget({
    "enableRateLimit": True,
    "timeout": 20000,
    "options": {
        "defaultType": "swap",
        "defaultSubType": "linear",
    }
})


# Known tokenized stock / ETF bases to exclude.
NON_CRYPTO_BASES = {
    "DIS", "IBKR", "JOBY", "TBT", "TWTSM",
    "VXUS", "GFS", "EUV", "COTI_STOCK"
}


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
# CRYPTO USDT PERPETUAL FILTER
# =========================================================

def get_usdt_perpetual_symbols():

    print("Loading Bitget markets...")

    markets = exchange.load_markets(reload=True)

    candidates = []

    excluded_metadata = {
        "stock", "stocks",
        "forex", "commodity", "commodities",
        "metal", "metals", "index",
        "etf", "equity", "equities",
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

            base = str(market.get("base", "")).upper()

            if not base or base in NON_CRYPTO_BASES:
                continue

            info = market.get("info") or {}

            excluded = False

            for key in (
                "symbolType",
                "assetType",
                "instrumentType",
                "category",
                "underlyingType",
                "businessType",
            ):

                value = str(info.get(key, "")).lower()

                if value in excluded_metadata:
                    excluded = True
                    break

            if excluded:
                continue

            product_type = info.get("productType")

            if product_type:
                if str(product_type).upper() != PRODUCT_TYPE:
                    continue

            candidates.append(symbol)

        except Exception:
            continue

    print("Markets passing initial filter:", len(candidates))

    # Rank eligible markets by 24-hour quote volume.
    print("Loading ticker volumes...")

    try:
        tickers = exchange.fetch_tickers(candidates)

    except Exception as error:
        print("Bulk ticker request failed:", error)
        tickers = {}

    ranked = []

    for symbol in candidates:

        ticker = tickers.get(symbol, {})
        quote_volume = ticker.get("quoteVolume")

        if quote_volume is None:
            continue

        try:
            quote_volume = float(quote_volume)

            if quote_volume > 0:
                ranked.append((symbol, quote_volume))

        except (ValueError, TypeError):
            continue

    ranked.sort(key=lambda item: item[1], reverse=True)

    selected = [
        symbol for symbol, volume in ranked[:MAX_MARKETS]
    ]

    print("Eligible markets with volume:", len(ranked))
    print("Markets selected for scanning:", len(selected))
    print("Maximum markets:", MAX_MARKETS)

    return selected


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

    # Exclude the currently forming candle.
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
            highs.append((i, float(df["high"].iloc[i])))

        if df["low"].iloc[i] == low_range.min():
            lows.append((i, float(df["low"].iloc[i])))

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
        price for index, price in highs
        if cross_index < index < len(df) - SWING_LENGTH
    ]

    if not resistance_points:
        return events

    resistance = max(resistance_points)
    retest_found = False

    for i in range(cross_index + 1, len(df)):

        row = df.iloc[i]
        ema200 = float(row["EMA200"])

        if ema200 > 0 and (
            abs(float(row["low"]) - ema200) / ema200
            <= EMA200_RETEST_TOLERANCE
        ):
            retest_found = True

        if (
            retest_found
            and row["EMA50"] > row["EMA200"]
            and row["close"] > resistance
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

    for i in range(bos["index"] + 1, len(df)):

        previous = df.iloc[i - 1]
        current = df.iloc[i]

        crossed = (
            previous["EMA200"] <= resistance
            and current["EMA200"] > resistance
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
# =========================================================

def find_bos_down_events(df):

    events = []

    trend, cross_index = latest_cross(df)

    if trend != "BEARISH" or cross_index < 0:
        return events

    highs, lows = confirmed_swings(df)

    support_points = [
        price for index, price in lows
        if index > cross_index
    ]

    resistance_points = [
        price for index, price in highs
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

        if ema200 > 0 and (
            abs(float(row["high"]) - ema200) / ema200
            <= EMA200_RETEST_TOLERANCE
        ):
            retest_found = True

        if (
            retest_found
            and row["EMA50"] < row["EMA200"]
            and row["close"] < support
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

    for i, first_low in lows:

        if i <= cross_index:
            continue

        previous_lows = [
            price for index, price in lows if index < i
        ]

        if not previous_lows:
            continue

        previous_support = previous_lows[-1]
        first_close = float(df["close"].iloc[i])

        if (
            first_close < previous_support
            and first_close >= previous_support *
            (1 - DIVERGENCE_FIRST_BREAK_LIMIT)
        ):

            first_setup = {
                "index": i,
                "price": first_low,
                "rsi": float(df["RSI14"].iloc[i]),
            }

            break

    if first_setup is None:
        return events

    pullback_index = None

    for i in range(first_setup["index"] + 1, len(df)):

        row = df.iloc[i]

        if row["high"] >= row["EMA50"]:
            pullback_index = i
            break

    if pullback_index is None:
        return events

    post_pullback_lows = [
        (i, price) for i, price in lows
        if i > pullback_index
    ]

    if not post_pullback_lows:
        return events

    for second_index, second_price in post_pullback_lows:

        second_rsi = float(df["RSI14"].iloc[second_index])

        if (
            second_price < first_setup["price"]
            and second_rsi > first_setup["rsi"]
            and df["EMA50"].iloc[second_index]
            < df["EMA200"].iloc[second_index]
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
# TELEGRAM ALERT
# =========================================================

def send_signal(symbol, timeframe, signal, df, details):

    send_telegram_alert(
        symbol=symbol,
        signal=signal,
        price=float(df["close"].iloc[-1]),
        timeframe=timeframe,
        df=df,
        event_id=str(df["timestamp"].iloc[-1]),
        activity="UNKNOWN",
        quote_volume=0,
        details=details
    )


# =========================================================
# ANALYZE MARKET
# =========================================================

def analyze_coin(symbol, timeframe):

    df = prepare_data(symbol, timeframe)

    if df is None:
        return [], [], None

    latest_index = len(df) - 1

    alerts = []
    setups = []

    for function in (
        find_bos_up_events,
        find_special_bos_up_events,
        find_bullish_divergence_events,
    ):

        for event in function(df):

            if event["index"] == latest_index:
                alerts.append(event)

    for event in find_bos_down_events(df):

        if event["index"] == latest_index:
            setups.append(event)

    return alerts, setups, df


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

            if current_price <= resistance:
                setup["armed"] = True

            if (
                setup.get("armed", False)
                and previous_price <= resistance
                and current_price > resistance
            ):

                df = prepare_data(symbol, setup["timeframe"])

                if df is not None:

                    send_signal(
                        symbol,
                        setup["timeframe"],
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
                continue

            setup["last_price"] = current_price

        except Exception as error:

            print(
                f"CHOCH monitoring error: {symbol}: {error}"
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
        print("No eligible markets found.")
        return

    scanned = 0
    errors = 0

    for symbol in symbols:

        for timeframe in ("15m", "30m", "1h", "2h"):

            try:

                alerts, setups, df = analyze_coin(
                    symbol,
                    timeframe
                )

                if df is None:
                    continue

                scanned += 1

                for alert in alerts:

                    send_signal(
                        symbol,
                        timeframe,
                        alert["signal"],
                        df,
                        alert
                    )

                for event in setups:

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

                        resistance = float(event["resistance"])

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

    monitor_pending_choch(state)

    save_state(state)

    print("=" * 55)
    print("SCAN COMPLETED")
    print("Eligible markets selected:", len(symbols))
    print("Maximum market selection:", MAX_MARKETS)
    print("Market/timeframe scans:", scanned)
    print("Errors:", errors)
    print(
        "Pending CHOCH setups:",
        len(state["pending_choch"])
    )
    print("=" * 55)


# =========================================================
# ENTRY POINT
# =========================================================

if __name__ == "__main__":

    try:
        run_scanner()

    except Exception:
        print("FATAL SCANNER ERROR")
        traceback.print_exc()
        raise

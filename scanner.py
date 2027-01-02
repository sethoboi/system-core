
import time
import json
import traceback
from pathlib import Path

import ccxt
import pandas as pd

from indicators import calculate_indicators
from smc import detect_market_structure
from telegram_alerts import send_telegram_alert


# =====================================
# CONFIGURATION
# =====================================

TIMEFRAMES = {
    "BOS UP": ["15m", "30m", "1h", "2h"],
    "SPECIAL BOS UP": ["15m", "30m", "1h", "2h"],
    "BOS DOWN": ["15m", "30m", "1h"],
    "BULLISH RSI DIVERGENCE": ["15m", "30m", "1h"],
}

SCAN_TIMEFRAMES = ["15m", "30m", "1h", "2h"]

CANDLE_LIMIT = 500
SWING_LENGTH = 5

EMA200_RETEST_TOLERANCE = 0.005
DIVERGENCE_FIRST_BREAK_LIMIT = 0.015

HIGH_VOLUME = 10_000_000
MODERATE_VOLUME = 1_000_000

SCAN_DELAY = 0.05

STATE_FILE = Path("scanner_state.json")
PRODUCT_TYPE = "USDT-FUTURES"


# =====================================
# BITGET CONNECTION
# =====================================

exchange = ccxt.bitget({
    "enableRateLimit": True,
    "timeout": 30000,
    "options": {
        "defaultType": "swap",
        "defaultSubType": "linear",
    }
})


# =====================================
# PERSISTENT SCANNER STATE
# =====================================

def load_state():

    if not STATE_FILE.exists():
        return {"pending_choch": {}}

    try:
        with open(STATE_FILE, "r") as file:
            state = json.load(file)

        if "pending_choch" not in state:
            state["pending_choch"] = {}

        return state

    except Exception as error:
        print("Could not load scanner state:", error)
        return {"pending_choch": {}}


def save_state(state):

    temporary_file = STATE_FILE.with_suffix(".tmp")

    with open(temporary_file, "w") as file:
        json.dump(state, file, indent=2)

    temporary_file.replace(STATE_FILE)


# =====================================
# MARKET ACTIVITY
# =====================================

def get_activity(quote_volume):

    if quote_volume >= HIGH_VOLUME:
        return "HIGH"

    if quote_volume >= MODERATE_VOLUME:
        return "MODERATE"

    return "LOW"


# =====================================
# CANDLE DATA
# =====================================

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
            "volume"
        ]
    )

    # Exclude currently forming candle.
    df = df.iloc[:-1].copy()

    if len(df) < 220:
        return None

    df = calculate_indicators(df)

    df = detect_market_structure(
        df,
        swing_length=SWING_LENGTH
    )

    return df.reset_index(drop=True)


# =====================================
# CONFIRMED SWINGS
# =====================================

def confirmed_swings(df):

    highs = []
    lows = []

    for i in range(
        SWING_LENGTH,
        len(df) - SWING_LENGTH
    ):

        high_window = df["high"].iloc[
            i - SWING_LENGTH:i + SWING_LENGTH + 1
        ]

        low_window = df["low"].iloc[
            i - SWING_LENGTH:i + SWING_LENGTH + 1
        ]

        if df["high"].iloc[i] == high_window.max():
            highs.append(i)

        if df["low"].iloc[i] == low_window.min():
            lows.append(i)

    return highs, lows


# =====================================
# EMA CROSSOVER HISTORY
# =====================================

def latest_cross(df, direction):

    if len(df) < 2:
        return None

    if direction == "BULLISH":

        aligned = (
            df["EMA50"].iloc[-1] >
            df["EMA200"].iloc[-1]
        )

        condition = (
            (df["EMA50"] > df["EMA200"]) &
            (df["EMA50"].shift(1) <= df["EMA200"].shift(1))
        )

    elif direction == "BEARISH":

        aligned = (
            df["EMA50"].iloc[-1] <
            df["EMA200"].iloc[-1]
        )

        condition = (
            (df["EMA50"] < df["EMA200"]) &
            (df["EMA50"].shift(1) >= df["EMA200"].shift(1))
        )

    else:
        return None

    if not aligned:
        return None

    positions = [
        i for i, value in enumerate(condition.fillna(False))
        if value
    ]

    return positions[-1] if positions else 0


# =====================================
# BOS UP
# =====================================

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

        if candle_low < lower_limit:
            retest_found = False

        elif lower_limit <= candle_low <= ema200:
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


# =====================================
# SPECIAL BOS UP
# =====================================

def find_special_bos_up_events(df, bullish_events):

    events = []

    for bos in bullish_events:

        resistance = float(bos["resistance"])
        start = int(bos["index"])

        for i in range(start + 1, len(df)):

            previous_ema200 = float(
                df.iloc[i - 1]["EMA200"]
            )

            current_ema200 = float(
                df.iloc[i]["EMA200"]
            )

            if (
                previous_ema200 <= resistance
                and current_ema200 > resistance
            ):

                events.append({
                    "index": i,
                    "signal": "SPECIAL BOS UP",
                    "resistance": resistance
                })

                break

    return events


# =====================================
# BOS DOWN
# Track highest resistance too.
# No standalone BOS DOWN alert.
# =====================================

def find_bos_down_events(df):

    events = []

    cross_index = latest_cross(df, "BEARISH")

    if cross_index is None:
        return events

    swing_highs, swing_lows = confirmed_swings(df)

    lowest_support = None
    highest_resistance = None
    retest_found = False

    for i in range(cross_index + 1, len(df)):

        candle = df.iloc[i]

        newly_confirmed_lows = [
            swing for swing in swing_lows
            if swing + SWING_LENGTH == i
        ]

        newly_confirmed_highs = [
            swing for swing in swing_highs
            if swing + SWING_LENGTH == i
        ]

        for swing in newly_confirmed_highs:

            level = float(df.iloc[swing]["high"])

            if (
                highest_resistance is None
                or level > highest_resistance
            ):
                highest_resistance = level

        for swing in newly_confirmed_lows:

            level = float(df.iloc[swing]["low"])

            if (
                lowest_support is None
                or level < lowest_support
            ):
                lowest_support = level
                retest_found = False

        if lowest_support is None:
            continue

        ema200 = float(candle["EMA200"])
        candle_high = float(candle["high"])

        lower_limit = (
            ema200 * (1 - EMA200_RETEST_TOLERANCE)
        )

        upper_limit = (
            ema200 * (1 + EMA200_RETEST_TOLERANCE)
        )

        if lower_limit <= candle_high <= upper_limit:
            retest_found = True

        previous_close = float(df.iloc[i - 1]["close"])

        if (
            retest_found
            and previous_close >= lowest_support
            and float(candle["close"]) < lowest_support
            and float(candle["EMA50"]) < float(candle["EMA200"])
        ):

            # Fallback if no confirmed swing high was found.
            resistance = highest_resistance

            if resistance is None:
                previous_highs = [
                    float(df.iloc[s]["high"])
                    for s in swing_highs
                    if cross_index < s < i
                ]

                if previous_highs:
                    resistance = max(previous_highs)

            if resistance is not None:

                events.append({
                    "index": i,
                    "signal": "BOS DOWN",
                    "support": lowest_support,
                    "resistance": resistance
                })

            retest_found = False

    return events


# =====================================
# BULLISH RSI DIVERGENCE
# Original sequence retained.
# =====================================

def find_bullish_divergence_events(df):

    events = []

    cross_index = latest_cross(df, "BEARISH")

    if cross_index is None:
        return events

    _, swing_lows = confirmed_swings(df)

    first_break = None
    pullback_found = False
    pullback_index = None

    for i in range(cross_index + 1, len(df)):

        candle = df.iloc[i]

        newly_confirmed = [
            swing for swing in swing_lows
            if swing + SWING_LENGTH == i
        ]

        # STAGE 1: FIRST SMALL BOS DOWN

        if first_break is None:

            for swing in newly_confirmed:

                previous_supports = [
                    s for s in swing_lows
                    if cross_index < s < swing
                    and s + SWING_LENGTH < swing
                ]

                if not previous_supports:
                    continue

                previous_support = min(
                    float(df.iloc[s]["low"])
                    for s in previous_supports
                )

                first_low = float(df.iloc[swing]["low"])

                if first_low >= previous_support:
                    continue

                break_size = (
                    previous_support - first_low
                ) / previous_support

                if break_size > DIVERGENCE_FIRST_BREAK_LIMIT:
                    continue

                first_break = {
                    "index": swing,
                    "confirmation_index": i,
                    "support": previous_support,
                    "low": first_low,
                    "rsi": float(df.iloc[swing]["RSI14"])
                }

                break

            continue

        # STAGE 2: PUMP BACK TO EMA50

        if not pullback_found:

            ema50 = float(candle["EMA50"])

            if (
                float(candle["high"]) >= ema50
                and ema50 > first_break["support"]
            ):

                pullback_found = True
                pullback_index = i

            continue

        # STAGE 3: CONFIRMED SECOND LOW

        for swing in newly_confirmed:

            if swing <= pullback_index:
                continue

            previous_supports = [
                s for s in swing_lows
                if pullback_index < s < swing
                and s + SWING_LENGTH <= i
            ]

            if not previous_supports:
                continue

            pullback_support = min(
                float(df.iloc[s]["low"])
                for s in previous_supports
            )

            second_low = float(df.iloc[swing]["low"])
            second_rsi = float(df.iloc[swing]["RSI14"])

            lower_price_low = (
                second_low < first_break["low"]
            )

            higher_rsi_low = (
                second_rsi > first_break["rsi"]
            )

            support_broken = (
                float(df.iloc[swing]["close"])
                < pullback_support
            )

            bearish_alignment = (
                float(candle["EMA50"])
                < float(candle["EMA200"])
            )

            if (
                lower_price_low
                and higher_rsi_low
                and support_broken
                and bearish_alignment
            ):

                events.append({
                    "index": i,
                    "signal": "BULLISH RSI DIVERGENCE",
                    "first_break_index": first_break["index"],
                    "first_low": first_break["low"],
                    "second_low": second_low,
                    "first_rsi": first_break["rsi"],
                    "second_rsi": second_rsi,
                    "first_support": first_break["support"],
                    "second_support": pullback_support
                })

                return events

    return events


# =====================================
# ANALYZE ONE COIN
# =====================================

def analyze_coin(symbol, timeframe, quote_volume=0):

    df = prepare_data(symbol, timeframe)

    if df is None:
        return [], [], None

    activity = get_activity(quote_volume)

    signals = []
    bos_down_events = []

    if timeframe in TIMEFRAMES["BOS UP"]:

        bullish_events = find_bos_up_events(df)

        special_events = find_special_bos_up_events(
            df,
            bullish_events
        )

        signals.extend(bullish_events)
        signals.extend(special_events)

    if timeframe in TIMEFRAMES["BOS DOWN"]:

        bos_down_events = find_bos_down_events(df)

    if timeframe in TIMEFRAMES["BULLISH RSI DIVERGENCE"]:

        signals.extend(find_bullish_divergence_events(df))

    latest_index = len(df) - 1
    latest = df.iloc[-1]

    alerts = []

    for event in signals:

        if event["index"] != latest_index:
            continue

        event_id = (
            f"{symbol}|{timeframe}|"
            f"{event['signal']}|"
            f"{int(latest['timestamp'])}"
        )

        alerts.append({
            "symbol": symbol,
            "timeframe": timeframe,
            "signal": event["signal"],
            "price": float(latest["close"]),
            "event_id": event_id,
            "df": df,
            "activity": activity,
            "quote_volume": quote_volume
        })

    # BOS DOWN is stored internally, not sent as an alert.
    new_bos_down = []

    for event in bos_down_events:

        if event["index"] == latest_index:

            new_bos_down.append({
                "symbol": symbol,
                "timeframe": timeframe,
                "resistance": float(event["resistance"]),
                "support": float(event["support"]),
                "timestamp": int(latest["timestamp"]),
                "event_id": (
                    f"{symbol}|{timeframe}|BOS DOWN|"
                    f"{int(latest['timestamp'])}"
                )
            })

    return alerts, new_bos_down, df


# =====================================
# GET BITGET CRYPTO USDT PERPETUALS
# =====================================

def get_usdt_swap_symbols():

    markets = exchange.load_markets()

    symbols = []

    for symbol, market in markets.items():

        info = market.get("info") or {}

        symbol_type = str(
            info.get("symbolType", "")
        ).lower()

        is_crypto = (
            not market.get("stock", False)
            and symbol_type not in (
                "stock",
                "metal",
                "commodity"
            )
        )

        is_usdt_perpetual = (
            market.get("swap") is True
            and market.get("quote") == "USDT"
            and market.get("settle") == "USDT"
            and market.get("linear") is True
        )

        is_active = market.get("active", True) is not False

        if (
            is_crypto
            and is_usdt_perpetual
            and is_active
        ):

            symbols.append(symbol)

    return sorted(set(symbols))


# =====================================
# GET MARKET VOLUMES
# =====================================

def get_market_volumes():

    volumes = {}

    try:

        tickers = exchange.fetch_tickers(
            params={"productType": PRODUCT_TYPE}
        )

        for symbol, ticker in tickers.items():

            quote_volume = ticker.get("quoteVolume")

            if quote_volume is not None:
                volumes[symbol] = float(quote_volume)

    except Exception as error:

        print(
            "Could not retrieve market volumes:",
            error
        )

    return volumes


# =====================================
# MONITOR BOS DOWN RESISTANCE
# =====================================

def monitor_pending_choch(state, symbol, timeframe, df, activity, quote_volume):

    key = f"{symbol}|{timeframe}"

    pending = state["pending_choch"].get(key)

    if not pending:
        return 0

    resistance = float(pending["resistance"])

    try:

        ticker = exchange.fetch_ticker(
            symbol,
            params={"productType": PRODUCT_TYPE}
        )

        current_price = ticker.get("last")

        if current_price is None:
            return 0

        current_price = float(current_price)

        if current_price <= resistance:
            return 0

        event_id = (
            f"{symbol}|{timeframe}|CHOCH UP|"
            f"{pending['event_id']}|{int(time.time())}"
        )

        print(
            f"CHOCH UP BREAKOUT: {symbol} | "
            f"{timeframe} | Price: {current_price} | "
            f"Resistance: {resistance}"
        )

        sent = send_telegram_alert(
            symbol=symbol,
            signal="CHOCH UP",
            price=current_price,
            timeframe=timeframe.upper(),
            df=df,
            event_id=event_id,
            activity=activity,
            quote_volume=quote_volume
        )

        if sent:
            del state["pending_choch"][key]
            save_state(state)
            return 1

    except Exception as error:

        print(
            f"CHOCH monitoring error: {symbol} | "
            f"{timeframe} | {error}"
        )

    return 0


# =====================================
# MAIN BITGET SCANNER
# =====================================

def run_scanner():

    print("\nSTARTING BITGET AI SMC SCANNER\n")

    state = load_state()

    symbols = get_usdt_swap_symbols()
    volumes = get_market_volumes()

    print(f"Crypto USDT perpetual markets found: {len(symbols)}")

    successful = 0
    failed = 0
    alerts_sent = 0
    pending_added = 0

    for symbol in symbols:

        quote_volume = volumes.get(symbol, 0)
        activity = get_activity(quote_volume)

        for timeframe in SCAN_TIMEFRAMES:

            try:

                alerts, bos_down_events, df = analyze_coin(
                    symbol,
                    timeframe,
                    quote_volume
                )

                successful += 1

                # Save new BOS DOWN resistance levels.
                for setup in bos_down_events:

                    key = f"{symbol}|{timeframe}"

                    existing = state["pending_choch"].get(key)

                    if (
                        existing is None
                        or existing.get("event_id") != setup["event_id"]
                    ):

                        state["pending_choch"][key] = setup
                        pending_added += 1

                        print(
                            f"TRACKING BOS DOWN: {symbol} | "
                            f"{timeframe} | "
                            f"Resistance: {setup['resistance']}"
                        )

                        save_state(state)

                # Monitor previously stored resistance levels.
                if df is not None:

                    alerts_sent += monitor_pending_choch(
                        state,
                        symbol,
                        timeframe,
                        df,
                        activity,
                        quote_volume
                    )

                # Send normal alerts.
                for alert in alerts:

                    print(
                        f"NEW ALERT: {symbol} | "
                        f"{alert['signal']} | "
                        f"{timeframe} | "
                        f"Activity: {alert['activity']}"
                    )

                    sent = send_telegram_alert(
                        symbol=alert["symbol"],
                        signal=alert["signal"],
                        price=alert["price"],
                        timeframe=timeframe.upper(),
                        df=alert["df"],
                        event_id=alert["event_id"],
                        activity=alert["activity"],
                        quote_volume=alert["quote_volume"]
                    )

                    if sent:
                        alerts_sent += 1

            except Exception as error:

                failed += 1

                print(
                    f"ERROR: {symbol} | "
                    f"{timeframe} | {error}"
                )

            time.sleep(SCAN_DELAY)

    save_state(state)

    print("\nBITGET SCAN COMPLETED")
    print(f"Markets: {len(symbols)}")
    print(f"Successful analyses: {successful}")
    print(f"Failed analyses: {failed}")
    print(f"New BOS DOWN setups tracked: {pending_added}")
    print(f"Pending CHOCH setups: {len(state['pending_choch'])}")
    print(f"Telegram alerts sent: {alerts_sent}")

    print("\nSCANNER FINISHED\n")


# =====================================
# RUN ONCE FOR GITHUB ACTIONS
# =====================================

if __name__ == "__main__":

    try:
        run_scanner()

    except Exception:

        print("FATAL SCANNER ERROR")
        traceback.print_exc()
        raise

import os
import time
import traceback
import ccxt
import pandas as pd

from indicators import calculate_indicators
from smc import detect_market_structure
from telegram_alerts import send_telegram_alert


# =========================
# CONFIGURATION
# =========================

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

HIGH_VOLUME = 10_000_000
MODERATE_VOLUME = 1_000_000

SCAN_DELAY = 0.05


# =========================
# EXCHANGE
# =========================

exchange = ccxt.okx({
    "enableRateLimit": True,
    "options": {
        "defaultType": "swap"
    }
})


# =========================
# MARKET ACTIVITY
# =========================

def get_activity(quote_volume):

    if quote_volume >= HIGH_VOLUME:
        return "HIGH"

    if quote_volume >= MODERATE_VOLUME:
        return "MODERATE"

    return "LOW"


# =========================
# CANDLE DATA
# =========================

def prepare_data(symbol, timeframe):

    candles = exchange.fetch_ohlcv(
        symbol,
        timeframe=timeframe,
        limit=CANDLE_LIMIT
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


# =========================
# CONFIRMED SWING POINTS
# =========================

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


# =========================
# TREND CROSSOVER
# =========================

def latest_cross(df, direction):

    if direction == "BULLISH":
        condition = (
            (df["EMA50"] > df["EMA200"]) &
            (df["EMA50"].shift(1) <= df["EMA200"].shift(1))
        )

    else:
        condition = (
            (df["EMA50"] < df["EMA200"]) &
            (df["EMA50"].shift(1) >= df["EMA200"].shift(1))
        )

    positions = [
        i for i, value in enumerate(condition.fillna(False))
        if value
    ]

    return positions[-1] if positions else None


# =========================
# BOS UP
# =========================

def find_bos_up_events(df):

    events = []

    cross_index = latest_cross(df, "BULLISH")

    if cross_index is None:
        return events

    swing_highs, _ = confirmed_swings(df)

    resistance_levels = [
        i for i in swing_highs
        if i > cross_index
    ]

    if not resistance_levels:
        return events

    highest_resistance = None
    retest_found = False

    for i in range(cross_index + 1, len(df)):

        candle = df.iloc[i]

        newly_confirmed = [
            swing for swing in resistance_levels
            if swing + SWING_LENGTH == i
        ]

        for swing in newly_confirmed:

            level = float(df.iloc[swing]["high"])

            if highest_resistance is None or level > highest_resistance:
                highest_resistance = level
                retest_found = False

        ema200 = float(candle["EMA200"])

        # Price must retest EMA200 without falling more
        # than 0.5% below it.
        if (
            highest_resistance is not None
            and float(candle["low"]) <= ema200 * (1 + EMA200_RETEST_TOLERANCE)
            and float(candle["low"]) >= ema200 * (1 - EMA200_RETEST_TOLERANCE)
        ):
            retest_found = True

        if (
            retest_found
            and highest_resistance is not None
            and float(candle["close"]) > highest_resistance
            and float(candle["EMA50"]) > float(candle["EMA200"])
            and highest_resistance > float(candle["EMA50"])
        ):

            events.append({
                "index": i,
                "signal": "BOS UP",
                "resistance": highest_resistance
            })

            break

    return events


# =========================
# SPECIAL BOS UP
# =========================

def find_special_bos_up_events(df, bullish_events):

    events = []

    for bos in bullish_events:

        resistance = float(bos["resistance"])
        start = int(bos["index"])

        for i in range(start + 1, len(df)):

            previous_ema200 = float(df.iloc[i - 1]["EMA200"])
            current_ema200 = float(df.iloc[i]["EMA200"])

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


# =========================
# BOS DOWN
# =========================

def find_bos_down_events(df):

    events = []

    cross_index = latest_cross(df, "BEARISH")

    if cross_index is None:
        return events

    _, swing_lows = confirmed_swings(df)

    support_levels = [
        i for i in swing_lows
        if i > cross_index
    ]

    if not support_levels:
        return events

    lowest_support = None
    retest_found = False

    for i in range(cross_index + 1, len(df)):

        candle = df.iloc[i]

        newly_confirmed = [
            swing for swing in support_levels
            if swing + SWING_LENGTH == i
        ]

        for swing in newly_confirmed:

            level = float(df.iloc[swing]["low"])

            if lowest_support is None or level < lowest_support:
                lowest_support = level
                retest_found = False

        ema200 = float(candle["EMA200"])

        # Price rallies back to EMA200.
        if (
            lowest_support is not None
            and float(candle["high"]) >= ema200 * (1 - EMA200_RETEST_TOLERANCE)
        ):
            retest_found = True

        if (
            retest_found
            and lowest_support is not None
            and float(candle["close"]) < lowest_support
            and float(candle["EMA50"]) < float(candle["EMA200"])
        ):

            events.append({
                "index": i,
                "signal": "BOS DOWN",
                "support": lowest_support
            })

            break

    return events


# =========================
# BULLISH RSI DIVERGENCE
# =========================

def find_bullish_divergence_events(df):

    events = []

    cross_index = latest_cross(df, "BEARISH")

    if cross_index is None:
        return events

    _, swing_lows = confirmed_swings(df)

    first_break = None
    pullback_found = False
    previous_support = None

    for i in range(cross_index + 1, len(df)):

        candle = df.iloc[i]

        confirmed_lows = [
            swing for swing in swing_lows
            if swing + SWING_LENGTH == i
        ]

        if first_break is None:

            earlier_lows = [
                swing for swing in confirmed_lows
                if swing < i
            ]

            if earlier_lows:
                previous_support = min(
                    float(df.iloc[swing]["low"])
                    for swing in swing_lows
                    if cross_index < swing < i
                )

            if previous_support is None:
                continue

            # Initial bearish break must not exceed 1.5%.
            if float(candle["low"]) < previous_support:

                break_size = (
                    previous_support - float(candle["low"])
                ) / previous_support

                if break_size <= DIVERGENCE_FIRST_BREAK_LIMIT:
                    first_break = {
                        "index": i,
                        "support": previous_support,
                        "low": float(candle["low"])
                    }

            continue

        # Wait for price to pump back to EMA50.
        if not pullback_found:

            if (
                float(candle["high"]) >= float(candle["EMA50"])
                and float(candle["EMA50"]) > first_break["support"]
            ):
                pullback_found = True

            continue

        # Find a later lower low with higher RSI.
        first_index = first_break["index"]

        if i <= first_index:
            continue

        first_low = first_break["low"]
        first_rsi = float(df.iloc[first_index]["RSI14"])

        current_low = float(candle["low"])
        current_rsi = float(candle["RSI14"])

        if (
            current_low < first_low
            and current_rsi > first_rsi
            and float(candle["EMA50"]) < float(candle["EMA200"])
        ):

            events.append({
                "index": i,
                "signal": "BULLISH RSI DIVERGENCE",
                "first_break_index": first_index,
                "first_low": first_low,
                "second_low": current_low,
                "first_rsi": first_rsi,
                "second_rsi": current_rsi
            })

            break

    return events


# =========================
# MARKET ANALYSIS
# =========================

def analyze_coin(symbol, timeframe, quote_volume=0):

    df = prepare_data(symbol, timeframe)

    if df is None:
        return []

    activity = get_activity(quote_volume)
    latest = df.iloc[-1]

    signals = []

    if timeframe in TIMEFRAMES["BOS UP"]:

        bullish_events = find_bos_up_events(df)

        special_events = find_special_bos_up_events(
            df,
            bullish_events
        )

        signals.extend(bullish_events)
        signals.extend(special_events)

    if timeframe in TIMEFRAMES["BOS DOWN"]:

        signals.extend(find_bos_down_events(df))

    if timeframe in TIMEFRAMES["BULLISH RSI DIVERGENCE"]:

        signals.extend(find_bullish_divergence_events(df))

    alerts = []

    for event in signals:

        index = event["index"]

        # Alert only when the signal is on the latest
        # closed candle.
        if index != len(df) - 1:
            continue

        event_id = (
            f"{symbol}|{timeframe}|"
            f"{event['signal']}|"
            f"{int(df.iloc[index]['timestamp'])}"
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

    return alerts


# =========================
# SCAN ALL OKX USDT SWAPS
# =========================

def get_usdt_swap_symbols():

    markets = exchange.load_markets()

    symbols = []

    for symbol, market in markets.items():

        if (
            market.get("swap")
            and market.get("active", True)
            and market.get("quote") == "USDT"
        ):
            symbols.append(symbol)

    return sorted(set(symbols))


def get_market_volumes():

    volumes = {}

    try:
        tickers = exchange.fetch_tickers()

        for symbol, ticker in tickers.items():

            quote_volume = ticker.get("quoteVolume")

            if quote_volume is None:
                continue

            volumes[symbol] = float(quote_volume)

    except Exception as error:
        print("Could not retrieve all market volumes:", error)

    return volumes


# =========================
# MAIN SCANNER
# =========================

def run_scanner():

    print("\nSTARTING OKX AI SMC SCANNER\n")

    symbols = get_usdt_swap_symbols()
    volumes = get_market_volumes()

    print(f"USDT swap markets found: {len(symbols)}")

    successful = 0
    failed = 0
    alerts_sent = 0

    for symbol in symbols:

        quote_volume = volumes.get(symbol, 0)
        activity = get_activity(quote_volume)

        for timeframe in ["15m", "30m", "1h", "2h"]:

            if timeframe == "2h":
                allowed_signals = [
                    "BOS UP",
                    "SPECIAL BOS UP"
                ]
            else:
                allowed_signals = [
                    "BOS UP",
                    "SPECIAL BOS UP",
                    "BOS DOWN",
                    "BULLISH RSI DIVERGENCE"
                ]

            try:

                alerts = analyze_coin(
                    symbol,
                    timeframe,
                    quote_volume
                )

                successful += 1

                for alert in alerts:

                    if alert["signal"] not in allowed_signals:
                        continue

                    print(
                        f"NEW ALERT: {symbol} | "
                        f"{alert['signal']} | "
                        f"{timeframe} | "
                        f"Activity: {activity}"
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

    print("\nSCAN COMPLETED")
    print(f"Markets: {len(symbols)}")
    print(f"Successful analyses: {successful}")
    print(f"Failed analyses: {failed}")
    print(f"Telegram alerts sent: {alerts_sent}")
    print("\nSCANNER FINISHED\n")


if __name__ == "__main__":

    try:
        run_scanner()

    except Exception:
        print("FATAL SCANNER ERROR")
        traceback.print_exc()

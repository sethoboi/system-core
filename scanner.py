
import ccxt
import pandas as pd
import time

from indicators import calculate_indicators
from smc import detect_market_structure
from telegram_alerts import send_telegram_alert


# ==========================================
# SETTINGS
# ==========================================

TIMEFRAME = "15m"
CANDLE_LIMIT = 250
MIN_CANDLES = 210

LOOKBACK_CANDLES = 96
PIVOT_STRENGTH = 3

# Retest must occur within 24 candles before BOS.
MAX_RETEST_TO_BOS_CANDLES = 24

# Special BOS UP must complete within 24 candles after BOS.
MAX_BOS_TO_SPECIAL_CROSS_CANDLES = 24

# Only alert on signals confirmed in the latest
# two CLOSED candles.
NEW_EVENT_CANDLES = 2

# Maximum permitted wick distance from EMA200.
EMA200_TOUCH_TOLERANCE = 0.005

RETRY_ATTEMPTS = 3
SCAN_DELAY = 0.1


# ==========================================
# OKX CONNECTION
# ==========================================

exchange = ccxt.okx({
    "enableRateLimit": True,
    "timeout": 30000,
    "options": {
        "defaultType": "swap"
    }
})


# ==========================================
# GET USDT PERPETUAL COINS
# ==========================================

def get_symbols():

    markets = exchange.load_markets()

    symbols = [
        symbol
        for symbol, market in markets.items()
        if market.get("swap")
        and market.get("quote") == "USDT"
        and market.get("settle") == "USDT"
        and market.get("active")
    ]

    return sorted(symbols)


# ==========================================
# FETCH CANDLES
# ==========================================

def fetch_candles(symbol):

    for attempt in range(RETRY_ATTEMPTS):

        try:
            return exchange.fetch_ohlcv(
                symbol,
                timeframe=TIMEFRAME,
                limit=CANDLE_LIMIT
            )

        except (
            ccxt.NetworkError,
            ccxt.ExchangeNotAvailable,
            ccxt.RequestTimeout,
            ccxt.RateLimitExceeded
        ) as error:

            print(
                f"Retry {attempt + 1}/{RETRY_ATTEMPTS} "
                f"for {symbol}: {error}"
            )

            if attempt < RETRY_ATTEMPTS - 1:
                time.sleep(2 * (attempt + 1))
            else:
                raise


# ==========================================
# FIND EMA200 RETEST BEFORE BOS
# ==========================================

def find_bullish_ema200_retest(df, bos_index):

    start = max(
        0,
        bos_index - MAX_RETEST_TO_BOS_CANDLES
    )

    previous = df.iloc[start:bos_index]

    if previous.empty:
        return None

    conditions = (
        (previous["EMA50"] > previous["EMA200"])
        & (
            previous["low"]
            <= previous["EMA200"]
            * (1 + EMA200_TOUCH_TOLERANCE)
        )
        & (previous["close"] >= previous["EMA200"])
    )

    matches = previous[conditions]

    if matches.empty:
        return None

    return previous.index.get_loc(matches.index[-1]) + start


def find_bearish_ema200_retest(df, bos_index):

    start = max(
        0,
        bos_index - MAX_RETEST_TO_BOS_CANDLES
    )

    previous = df.iloc[start:bos_index]

    if previous.empty:
        return None

    conditions = (
        (previous["EMA50"] < previous["EMA200"])
        & (
            previous["high"]
            >= previous["EMA200"]
            * (1 - EMA200_TOUCH_TOLERANCE)
        )
        & (previous["close"] <= previous["EMA200"])
    )

    matches = previous[conditions]

    if matches.empty:
        return None

    return previous.index.get_loc(matches.index[-1]) + start


# ==========================================
# GET RESISTANCE BROKEN BY BOS UP
# ==========================================

def get_broken_resistance(df, bos_index):

    previous = df.iloc[:bos_index]

    swing_highs = previous[
        previous["Swing_High"] == True
    ]

    if swing_highs.empty:
        return None

    return float(swing_highs["high"].iloc[-1])


# ==========================================
# FIND QUALIFYING BOS EVENTS
# ==========================================

def find_qualifying_bos_events(df):

    bullish_bos = []
    bearish_bos = []

    start = max(
        0,
        len(df) - LOOKBACK_CANDLES
    )

    for i in range(start, len(df)):

        structure = df["Structure"].iloc[i]
        ema50 = df["EMA50"].iloc[i]
        ema200 = df["EMA200"].iloc[i]

        # ------------------------------
        # BOS UP
        # ------------------------------

        if (
            structure == "BULLISH_BOS"
            and ema50 > ema200
        ):

            retest_index = find_bullish_ema200_retest(
                df,
                i
            )

            if retest_index is None:
                continue

            resistance = get_broken_resistance(
                df,
                i
            )

            bullish_bos.append({
                "index": i,
                "retest_index": retest_index,
                "signal": "BOS UP",
                "resistance": resistance
            })

        # ------------------------------
        # BOS DOWN
        # ------------------------------

        elif (
            structure == "BEARISH_BOS"
            and ema50 < ema200
        ):

            retest_index = find_bearish_ema200_retest(
                df,
                i
            )

            if retest_index is None:
                continue

            bearish_bos.append({
                "index": i,
                "retest_index": retest_index,
                "signal": "BOS DOWN"
            })

    return bullish_bos, bearish_bos


# ==========================================
# SPECIAL BOS UP
# EMA200 CROSSES ABOVE EXACT BROKEN RESISTANCE
# ==========================================

def find_special_bos_up_events(df, bullish_bos):

    events = []

    newest_allowed = len(df) - NEW_EVENT_CANDLES

    for bos in bullish_bos:

        bos_index = bos["index"]
        resistance = bos["resistance"]

        if resistance is None:
            continue

        end_index = min(
            len(df),
            bos_index + MAX_BOS_TO_SPECIAL_CROSS_CANDLES + 1
        )

        for i in range(bos_index + 1, end_index):

            previous_ema200 = df["EMA200"].iloc[i - 1]
            current_ema200 = df["EMA200"].iloc[i]

            # EMA200 itself must cross above
            # the exact resistance broken by price.

            crossed_resistance = (
                previous_ema200 <= resistance
                and current_ema200 > resistance
            )

            if crossed_resistance and i >= newest_allowed:

                events.append({
                    "index": i,
                    "bos_index": bos_index,
                    "signal": "SPECIAL BOS UP",
                    "resistance": resistance
                })

                break

    return events


# ==========================================
# BULLISH RSI DIVERGENCE AFTER BOS DOWN
# ==========================================

def find_bullish_divergence_after_bos(df, bearish_bos):

    events = []

    if not bearish_bos:
        return events

    # Use the latest qualifying BOS DOWN.
    latest_bos_index = max(
        bos["index"] for bos in bearish_bos
    )

    newest_allowed = len(df) - NEW_EVENT_CANDLES

    start = max(
        latest_bos_index + 1,
        len(df) - LOOKBACK_CANDLES,
        PIVOT_STRENGTH
    )

    end = len(df) - PIVOT_STRENGTH

    pivot_lows = []

    for i in range(start, end):

        current_low = df["low"].iloc[i]

        left = df["low"].iloc[
            i - PIVOT_STRENGTH:i
        ]

        right = df["low"].iloc[
            i + 1:i + PIVOT_STRENGTH + 1
        ]

        if (
            current_low < left.min()
            and current_low < right.min()
        ):

            pivot_lows.append(i)

    if len(pivot_lows) < 2:
        return events

    previous = pivot_lows[-2]
    current = pivot_lows[-1]

    previous_price = df["low"].iloc[previous]
    current_price = df["low"].iloc[current]

    previous_rsi = df["RSI14"].iloc[previous]
    current_rsi = df["RSI14"].iloc[current]

    if pd.isna(previous_rsi) or pd.isna(current_rsi):
        return events

    confirmation_index = current + PIVOT_STRENGTH

    if confirmation_index >= len(df):
        return events

    # Price Lower Low + RSI Higher Low.
    if (
        current_price < previous_price
        and current_rsi > previous_rsi
        and confirmation_index >= newest_allowed
    ):

        events.append({
            "index": confirmation_index,
            "signal": "BULLISH RSI DIVERGENCE"
        })

    return events


# ==========================================
# ANALYSE ONE COIN
# ==========================================

def analyze_coin(symbol):

    candles = fetch_candles(symbol)

    if not candles or len(candles) < MIN_CANDLES:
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

    # Ignore currently forming candle.
    df = df.iloc[:-1].copy()
    df.reset_index(drop=True, inplace=True)

    if len(df) < 200:
        return None

    df = calculate_indicators(df)
    df = detect_market_structure(df)

    bullish_bos, bearish_bos = (
        find_qualifying_bos_events(df)
    )

    newest_allowed = len(df) - NEW_EVENT_CANDLES

    events = []

    # Standard BOS UP.
    for bos in bullish_bos:

        if bos["index"] >= newest_allowed:
            events.append(bos)

    # Standard BOS DOWN.
    for bos in bearish_bos:

        if bos["index"] >= newest_allowed:
            events.append(bos)

    # Special BOS UP.
    events.extend(
        find_special_bos_up_events(
            df,
            bullish_bos
        )
    )

    # Bullish divergence after BOS DOWN.
    events.extend(
        find_bullish_divergence_after_bos(
            df,
            bearish_bos
        )
    )

    # Remove duplicate events within this scan.
    unique_events = {}

    for event in events:

        key = (
            event["signal"],
            int(df["timestamp"].iloc[event["index"]])
        )

        unique_events[key] = event

    events = list(unique_events.values())

    events.sort(
        key=lambda event: event["index"]
    )

    return {
        "symbol": symbol,
        "price": df["close"].iloc[-1],
        "chart_data": df,
        "events": events
    }


# ==========================================
# SEND TELEGRAM ALERTS
# ==========================================

def send_event_alert(coin, event):

    df = coin["chart_data"]
    event_index = event["index"]

    event_candle = df.iloc[event_index]

    event_id = str(
        int(event_candle["timestamp"])
    )

    signal = event["signal"]

    print(
        f"NEW ALERT: {coin['symbol']} | {signal} "
        f"| Price: {event_candle['close']}"
    )

    send_telegram_alert(
        symbol=coin["symbol"],
        signal=signal,
        price=event_candle["close"],
        timeframe="15M",
        df=df,
        event_id=event_id
    )


# ==========================================
# SCAN MARKET
# ==========================================

def scan_market():

    symbols = get_symbols()

    print(
        f"\nFound {len(symbols)} OKX USDT perpetual pairs."
    )

    successful = 0
    failed = 0

    signal_counts = {
        "BOS UP": 0,
        "BOS DOWN": 0,
        "SPECIAL BOS UP": 0,
        "BULLISH RSI DIVERGENCE": 0
    }

    for number, symbol in enumerate(symbols, start=1):

        try:

            print(
                f"\n[{number}/{len(symbols)}] "
                f"Scanning {symbol}"
            )

            coin = analyze_coin(symbol)

            if coin is None:

                failed += 1
                print("Insufficient candle data.")
                continue

            successful += 1

            print(
                f"Price: {coin['price']} "
                f"| New events: {len(coin['events'])}"
            )

            for event in coin["events"]:

                signal_counts[event["signal"]] += 1

                send_event_alert(
                    coin,
                    event
                )

            print(f"Completed: {symbol}")

        except Exception as error:

            failed += 1

            print(
                f"Skipped {symbol}: {error}"
            )

        time.sleep(SCAN_DELAY)

    print("\n================================")
    print("          SCAN SUMMARY")
    print("================================")

    print(f"Total coins: {len(symbols)}")
    print(f"Successfully analyzed: {successful}")
    print(f"Failed or skipped: {failed}")

    for signal, count in signal_counts.items():

        print(f"{signal}: {count}")

    print("\nMARKET SCAN COMPLETED!")


# ==========================================
# MAIN PROGRAM
# ==========================================

if __name__ == "__main__":

    print("================================")
    print("       AI SMC MARKET SCANNER")
    print("       EXCHANGE: OKX")
    print("       TIMEFRAME: 15 MINUTES")
    print("       RETEST WINDOW: 24 CANDLES")
    print("       NEW SIGNAL WINDOW: 2 CANDLES")
    print("================================")

    try:

        scan_market()

    except Exception as error:

        print(
            f"\nScanner failed: {error}"
        )

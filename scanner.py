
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

# A signal must be confirmed within the latest
# two CLOSED candles to qualify as new.
NEW_EVENT_CANDLES = 2

# Allows a small wick through EMA200.
# 0.005 = 0.5% tolerance.
EMA200_TOUCH_TOLERANCE = 0.005

RETRY_ATTEMPTS = 3
SCAN_DELAY = 0.1


# ==========================================
# OKX FUTURES CONNECTION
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
        symbol for symbol, market in markets.items()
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
# EMA200 RETEST CONDITIONS
# ==========================================

def has_bullish_ema200_retest(df, event_index):

    start = max(0, event_index - LOOKBACK_CANDLES)
    previous = df.iloc[start:event_index]

    if previous.empty:
        return False

    retest = (
        (previous["EMA50"] > previous["EMA200"])
        & (
            previous["low"]
            <= previous["EMA200"] * (1 + EMA200_TOUCH_TOLERANCE)
        )
        & (previous["close"] >= previous["EMA200"])
    )

    return bool(retest.any())


def has_bearish_ema200_retest(df, event_index):

    start = max(0, event_index - LOOKBACK_CANDLES)
    previous = df.iloc[start:event_index]

    if previous.empty:
        return False

    retest = (
        (previous["EMA50"] < previous["EMA200"])
        & (
            previous["high"]
            >= previous["EMA200"] * (1 - EMA200_TOUCH_TOLERANCE)
        )
        & (previous["close"] <= previous["EMA200"])
    )

    return bool(retest.any())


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

    start = max(0, len(df) - LOOKBACK_CANDLES)

    for i in range(start, len(df)):

        structure = df["Structure"].iloc[i]
        ema50 = df["EMA50"].iloc[i]
        ema200 = df["EMA200"].iloc[i]

        # BOS UP:
        # EMA50 above EMA200.
        # Price previously retested EMA200.
        if (
            structure == "BULLISH_BOS"
            and ema50 > ema200
            and has_bullish_ema200_retest(df, i)
        ):

            resistance = get_broken_resistance(df, i)

            bullish_bos.append({
                "index": i,
                "signal": "BOS UP",
                "resistance": resistance
            })

        # BOS DOWN:
        # EMA50 below EMA200.
        # Price previously rallied to EMA200.
        elif (
            structure == "BEARISH_BOS"
            and ema50 < ema200
            and has_bearish_ema200_retest(df, i)
        ):

            bearish_bos.append({
                "index": i,
                "signal": "BOS DOWN"
            })

    return bullish_bos, bearish_bos


# ==========================================
# SPECIAL BOS UP
# EMA200 CROSSES ABOVE BROKEN RESISTANCE
# ==========================================

def find_special_bos_up_events(df, bullish_bos):

    events = []

    newest_allowed = len(df) - NEW_EVENT_CANDLES

    for bos in bullish_bos:

        bos_index = bos["index"]
        resistance = bos["resistance"]

        if resistance is None:
            continue

        # The EMA200 crossover must happen AFTER BOS UP.
        for i in range(bos_index + 1, len(df)):

            previous_ema200 = df["EMA200"].iloc[i - 1]
            current_ema200 = df["EMA200"].iloc[i]

            previous_ema50 = df["EMA50"].iloc[i]
            current_ema50 = df["EMA50"].iloc[i]

            crossed_resistance = (
                previous_ema200 <= resistance
                and current_ema200 > resistance
            )

            if (
                crossed_resistance
                and previous_ema50 > previous_ema200
                and current_ema50 > current_ema200
                and i >= newest_allowed
            ):

                events.append({
                    "index": i,
                    "signal": "SPECIAL BOS UP",
                    "resistance": resistance
                })

    return events


# ==========================================
# BULLISH RSI DIVERGENCE
# MUST FOLLOW QUALIFYING BOS DOWN
# ==========================================

def find_bullish_divergence_after_bos(df, bearish_bos):

    events = []

    newest_allowed = len(df) - NEW_EVENT_CANDLES

    for bos in bearish_bos:

        bos_index = bos["index"]

        # Both divergence lows must form AFTER BOS DOWN.
        start = max(
            bos_index + 1,
            len(df) - LOOKBACK_CANDLES
        )

        end = len(df) - PIVOT_STRENGTH

        pivot_lows = []

        for i in range(
            max(start, PIVOT_STRENGTH),
            end
        ):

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
            continue

        previous = pivot_lows[-2]
        current = pivot_lows[-1]

        previous_price = df["low"].iloc[previous]
        current_price = df["low"].iloc[current]

        previous_rsi = df["RSI14"].iloc[previous]
        current_rsi = df["RSI14"].iloc[current]

        if pd.isna(previous_rsi) or pd.isna(current_rsi):
            continue

        confirmation_index = current + PIVOT_STRENGTH

        if confirmation_index >= len(df):
            continue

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

    if len(df) < 200:
        return None

    df = calculate_indicators(df)
    df = detect_market_structure(df)

    bullish_bos, bearish_bos = find_qualifying_bos_events(df)

    newest_allowed = len(df) - NEW_EVENT_CANDLES

    events = []

    # Standard BOS UP: alert only when newly confirmed.
    for bos in bullish_bos:
        if bos["index"] >= newest_allowed:
            events.append(bos)

    # Standard BOS DOWN: alert only when newly confirmed.
    for bos in bearish_bos:
        if bos["index"] >= newest_allowed:
            events.append(bos)

    # Separate special BOS UP strategy.
    events.extend(
        find_special_bos_up_events(df, bullish_bos)
    )

    # Divergence must follow a qualifying BOS DOWN.
    events.extend(
        find_bullish_divergence_after_bos(df, bearish_bos)
    )

    # Remove repeated event entries within this scan.
    unique_events = {}

    for event in events:
        key = (
            event["signal"],
            int(df["timestamp"].iloc[event["index"]])
        )
        unique_events[key] = event

    events = list(unique_events.values())
    events.sort(key=lambda event: event["index"])

    return {
        "symbol": symbol,
        "price": df["close"].iloc[-1],
        "chart_data": df,
        "events": events
    }


# ==========================================
# SEND ALERTS
# ==========================================

def send_event_alert(coin, event):

    df = coin["chart_data"]
    event_index = event["index"]

    event_candle = df.iloc[event_index]

    event_id = str(int(event_candle["timestamp"]))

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
                send_event_alert(coin, event)

            print(f"Completed: {symbol}")

        except Exception as error:

            failed += 1
            print(f"Skipped {symbol}: {error}")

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
    print("       NEW SIGNAL WINDOW: 2 CANDLES")
    print("================================")

    try:
        scan_market()

    except Exception as error:
        print(f"\nScanner failed: {error}")

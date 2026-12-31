
import ccxt
import pandas as pd
import time

from indicators import calculate_indicators, detect_bullish_divergence
from smc import detect_market_structure
from telegram_alerts import send_telegram_alert


# ==========================================
# SETTINGS
# ==========================================

TIMEFRAME = "15m"

CANDLE_LIMIT = 250
MIN_CANDLES = 210
LOOKBACK_CANDLES = 96       # Previous 24 hours
RETRY_ATTEMPTS = 3
SCAN_DELAY = 0.1

PIVOT_STRENGTH = 3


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
# CHECK EMA50 RETEST BEFORE BOS
# ==========================================

def has_bullish_retest(df, event_index):

    start = max(0, event_index - LOOKBACK_CANDLES)

    previous = df.iloc[start:event_index]

    if previous.empty:
        return False

    retest = (
        (previous["low"] <= previous["EMA50"])
        & (previous["close"] >= previous["EMA50"])
        & (previous["EMA50"] > previous["EMA200"])
    )

    return bool(retest.any())


def has_bearish_retest(df, event_index):

    start = max(0, event_index - LOOKBACK_CANDLES)

    previous = df.iloc[start:event_index]

    if previous.empty:
        return False

    retest = (
        (previous["high"] >= previous["EMA50"])
        & (previous["close"] <= previous["EMA50"])
        & (previous["EMA50"] < previous["EMA200"])
    )

    return bool(retest.any())


# ==========================================
# DETECT QUALIFYING BOS AND CHOCH
# ==========================================

def find_structure_events(df):

    events = []

    start = max(0, len(df) - LOOKBACK_CANDLES)

    bearish_bos_indices = []

    # First pass: find qualifying BOS events

    for i in range(start, len(df)):

        structure = df["Structure"].iloc[i]

        ema50 = df["EMA50"].iloc[i]
        ema200 = df["EMA200"].iloc[i]

        if structure == "BULLISH_BOS":

            if (
                ema50 > ema200
                and has_bullish_retest(df, i)
            ):

                events.append({
                    "index": i,
                    "signal": "BOS UP"
                })

        elif structure == "BEARISH_BOS":

            if (
                ema50 < ema200
                and has_bearish_retest(df, i)
            ):

                bearish_bos_indices.append(i)

                events.append({
                    "index": i,
                    "signal": "BOS DOWN"
                })

    # Second pass: CHoCH UP only after qualifying BOS DOWN

    for i in range(start, len(df)):

        structure = df["Structure"].iloc[i]

        if structure != "BULLISH_CHOCH":
            continue

        ema50 = df["EMA50"].iloc[i]
        ema200 = df["EMA200"].iloc[i]

        if ema50 >= ema200:
            continue

        previous_bos_down = any(
            0 < i - bos_index <= LOOKBACK_CANDLES
            for bos_index in bearish_bos_indices
        )

        if previous_bos_down:

            events.append({
                "index": i,
                "signal": "CHoCH UP"
            })

    return events


# ==========================================
# DETECT HISTORICAL BULLISH RSI DIVERGENCE
# ==========================================

def find_divergence_events(df):

    events = []

    pivot_lows = []

    start = max(
        PIVOT_STRENGTH,
        len(df) - LOOKBACK_CANDLES - PIVOT_STRENGTH
    )

    end = len(df) - PIVOT_STRENGTH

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

    # Compare consecutive confirmed price lows

    for previous, current in zip(
        pivot_lows[:-1],
        pivot_lows[1:]
    ):

        previous_price = df["low"].iloc[previous]
        current_price = df["low"].iloc[current]

        previous_rsi = df["RSI14"].iloc[previous]
        current_rsi = df["RSI14"].iloc[current]

        if pd.isna(previous_rsi) or pd.isna(current_rsi):
            continue

        confirmation_index = current + PIVOT_STRENGTH

        if confirmation_index < len(df) - LOOKBACK_CANDLES:
            continue

        if (
            current_price < previous_price
            and current_rsi > previous_rsi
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

    # Ignore currently forming candle

    df = df.iloc[:-1].copy()

    if len(df) < 200:
        return None

    df = calculate_indicators(df)

    # Market structure

    df = detect_market_structure(df)

    # Historical signals

    structure_events = find_structure_events(df)

    divergence_events = find_divergence_events(df)

    all_events = structure_events + divergence_events

    # Sort signals by occurrence time

    all_events.sort(key=lambda event: event["index"])

    return {
        "symbol": symbol,
        "price": df["close"].iloc[-1],
        "chart_data": df,
        "events": all_events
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
        f"ALERT: {coin['symbol']} | {signal} "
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
        "CHoCH UP": 0,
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
                f"| Events: {len(coin['events'])}"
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
    print("       HISTORY: 24 HOURS")
    print("================================")

    try:

        scan_market()

    except Exception as error:

        print(f"\nScanner failed: {error}")

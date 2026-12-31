
import ccxt
import pandas as pd
import time

from indicators import calculate_indicators
from smc import detect_market_structure
from telegram_alerts import send_telegram_alert


# ==========================================
# SETTINGS
# ==========================================

TIMEFRAMES = ["15m", "30m", "1h"]

CANDLE_LIMIT = 250
MIN_CANDLES = 210

LOOKBACK_CANDLES = 96
SWING_LENGTH = 5
PIVOT_STRENGTH = 3

MAX_RETEST_CANDLES = 24
MAX_SPECIAL_CROSS_CANDLES = 24

NEW_EVENT_CANDLES = 2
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

    return sorted([
        symbol
        for symbol, market in markets.items()
        if market.get("swap")
        and market.get("quote") == "USDT"
        and market.get("settle") == "USDT"
        and market.get("active")
    ])


# ==========================================
# FETCH CANDLES
# ==========================================

def fetch_candles(symbol, timeframe):

    for attempt in range(RETRY_ATTEMPTS):

        try:
            return exchange.fetch_ohlcv(
                symbol,
                timeframe=timeframe,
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
                f"{symbol} {timeframe}: {error}"
            )

            if attempt < RETRY_ATTEMPTS - 1:
                time.sleep(2 * (attempt + 1))
            else:
                raise


# ==========================================
# EMA200 RETEST DETECTION
# ==========================================

def find_ema200_retest(df, bos_index, direction):

    start = max(
        0,
        bos_index - MAX_RETEST_CANDLES
    )

    previous = df.iloc[start:bos_index]

    if previous.empty:
        return None

    if direction == "BULLISH":

        conditions = (
            (previous["EMA50"] > previous["EMA200"])
            & (
                previous["low"]
                <= previous["EMA200"]
                * (1 + EMA200_TOUCH_TOLERANCE)
            )
            & (previous["close"] >= previous["EMA200"])
        )

    else:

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

    return int(matches.index[-1])


# ==========================================
# GET RESISTANCE BROKEN BY BOS UP
# ==========================================

def get_broken_resistance(df, bos_index):

    # Only use swing highs confirmed BEFORE the BOS.
    latest_confirmed_swing = bos_index - SWING_LENGTH

    if latest_confirmed_swing < 0:
        return None

    previous = df.iloc[:latest_confirmed_swing + 1]

    swing_highs = previous[
        previous["Swing_High"]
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

        # ----------------------------------
        # BOS UP
        # ----------------------------------

        if (
            structure == "BULLISH_BOS"
            and ema50 > ema200
        ):

            retest_index = find_ema200_retest(
                df, i, "BULLISH"
            )

            if retest_index is None:
                continue

            resistance = get_broken_resistance(
                df, i
            )

            if resistance is None:
                continue

            # Resistance must be above EMA50
            # when price breaks it.

            if resistance <= ema50:
                continue

            # Price must actually close above
            # the resistance being broken.

            if df["close"].iloc[i] <= resistance:
                continue

            bullish_bos.append({
                "index": i,
                "retest_index": retest_index,
                "signal": "BOS UP",
                "resistance": resistance
            })

        # ----------------------------------
        # BOS DOWN
        # ----------------------------------

        elif (
            structure == "BEARISH_BOS"
            and ema50 < ema200
        ):

            retest_index = find_ema200_retest(
                df, i, "BEARISH"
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
# EMA200 CROSSES ABOVE BROKEN RESISTANCE
# ==========================================

def find_special_bos_up_events(df, bullish_bos):

    events = []

    newest_allowed = len(df) - NEW_EVENT_CANDLES

    for bos in bullish_bos:

        bos_index = bos["index"]
        resistance = bos["resistance"]

        end_index = min(
            len(df),
            bos_index + MAX_SPECIAL_CROSS_CANDLES + 1
        )

        for i in range(bos_index + 1, end_index):

            previous_ema200 = df["EMA200"].iloc[i - 1]
            current_ema200 = df["EMA200"].iloc[i]

            crossed_resistance = (
                previous_ema200 <= resistance
                and current_ema200 > resistance
            )

            if (
                crossed_resistance
                and i >= newest_allowed
            ):

                events.append({
                    "index": i,
                    "signal": "SPECIAL BOS UP",
                    "resistance": resistance
                })

                break

    return events


# ==========================================
# FIND SECOND BOS DOWN
# AFTER A SMALL UPWARD PULLBACK
# ==========================================

def find_second_bos_down(df, initial_bos):

    first_bos_index = initial_bos["index"]

    # Find confirmed swing highs after initial BOS.
    for pullback_index in range(
        first_bos_index + SWING_LENGTH + 1,
        len(df) - SWING_LENGTH
    ):

        if not df["Swing_High"].iloc[pullback_index]:
            continue

        # The swing high must already be confirmed.
        confirmation_index = (
            pullback_index + SWING_LENGTH
        )

        if confirmation_index >= len(df):
            continue

        # Pullback must rise above the initial
        # BOS candle's close.
        pullback_high = df["high"].iloc[pullback_index]

        if pullback_high <= df["close"].iloc[first_bos_index]:
            continue

        # Find the lowest price after the first
        # BOS and before the pullback high.
        pullback_start_low = df["low"].iloc[
            first_bos_index + 1:pullback_index
        ].min()

        if pd.isna(pullback_start_low):
            continue

        # Price must subsequently close below
        # the low from which the pullback started.
        for i in range(confirmation_index + 1, len(df)):

            if df["close"].iloc[i] < pullback_start_low:

                return {
                    "index": i,
                    "signal": "SECOND BOS DOWN",
                    "pullback_high_index": pullback_index,
                    "pullback_low": float(pullback_start_low)
                }

    return None


# ==========================================
# BULLISH RSI DIVERGENCE
# AFTER TWO BEARISH BREAKS
# ==========================================

def find_bullish_divergence_after_bos(
    df,
    bearish_bos
):

    events = []

    newest_allowed = len(df) - NEW_EVENT_CANDLES

    qualifying_sequences = []

    # Look for the initial BOS DOWN and
    # the subsequent pullback + second BOS DOWN.

    for initial_bos in bearish_bos:

        second_bos = find_second_bos_down(
            df,
            initial_bos
        )

        if second_bos is not None:

            qualifying_sequences.append(second_bos)

    if not qualifying_sequences:
        return events

    # Use the latest completed second BOS DOWN.
    latest_second_bos = max(
        qualifying_sequences,
        key=lambda item: item["index"]
    )

    second_bos_index = latest_second_bos["index"]

    # Both divergence lows must occur AFTER
    # the second BOS DOWN.

    start = max(
        second_bos_index + 1,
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
            "signal": "BULLISH RSI DIVERGENCE",
            "second_bos_index": second_bos_index
        })

    return events


# ==========================================
# ANALYSE ONE COIN ON ONE TIMEFRAME
# ==========================================

def analyze_coin(symbol, timeframe):

    candles = fetch_candles(symbol, timeframe)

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

    # Remove currently forming candle.
    df = df.iloc[:-1].copy()
    df.reset_index(drop=True, inplace=True)

    if len(df) < 200:
        return None

    df = calculate_indicators(df)

    df = detect_market_structure(
        df,
        swing_length=SWING_LENGTH
    )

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

    # Bullish divergence after two bearish breaks.
    events.extend(
        find_bullish_divergence_after_bos(
            df,
            bearish_bos
        )
    )

    # Remove duplicate events.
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
        "timeframe": timeframe,
        "price": df["close"].iloc[-1],
        "chart_data": df,
        "events": events
    }


# ==========================================
# SEND TELEGRAM ALERT
# ==========================================

def send_event_alert(coin, event):

    df = coin["chart_data"]
    timeframe = coin["timeframe"]

    event_index = event["index"]

    event_candle = df.iloc[event_index]

    event_id = str(
        int(event_candle["timestamp"])
    )

    signal = event["signal"]

    timeframe_label = timeframe.upper()

    print(
        f"NEW ALERT: {coin['symbol']} | "
        f"{signal} | {timeframe_label} | "
        f"Price: {event_candle['close']}"
    )

    send_telegram_alert(
        symbol=coin["symbol"],
        signal=signal,
        price=event_candle["close"],
        timeframe=timeframe_label,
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

    print(
        f"Scanning timeframes: {TIMEFRAMES}"
    )

    successful = 0
    failed = 0

    signal_counts = {
        "BOS UP": 0,
        "BOS DOWN": 0,
        "SPECIAL BOS UP": 0,
        "BULLISH RSI DIVERGENCE": 0
    }

    for timeframe in TIMEFRAMES:

        print("\n================================")
        print(f"SCANNING TIMEFRAME: {timeframe}")
        print("================================")

        for number, symbol in enumerate(symbols, start=1):

            try:

                print(
                    f"\n[{number}/{len(symbols)}] "
                    f"{symbol} | {timeframe}"
                )

                coin = analyze_coin(
                    symbol,
                    timeframe
                )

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

                print(f"Completed: {symbol} | {timeframe}")

            except Exception as error:

                failed += 1

                print(
                    f"Skipped {symbol} {timeframe}: {error}"
                )

            time.sleep(SCAN_DELAY)

    print("\n================================")
    print("          SCAN SUMMARY")
    print("================================")

    print(f"Total coins: {len(symbols)}")
    print(f"Timeframes: {len(TIMEFRAMES)}")
    print(f"Successful analyses: {successful}")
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
    print("       TIMEFRAMES: 15M / 30M / 1H")
    print("       RETEST WINDOW: 24 CANDLES")
    print("       NEW SIGNAL WINDOW: 2 CANDLES")
    print("================================")

    try:
        scan_market()

    except Exception as error:
        print(f"\nScanner failed: {error}")

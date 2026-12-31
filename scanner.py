
import ccxt
import pandas as pd
import time

from indicators import (
    calculate_indicators,
    check_trend,
    detect_bullish_divergence
)
from smc import detect_market_structure, latest_structure
from smc_zones import (
    detect_liquidity_sweeps,
    detect_fvg,
    detect_order_blocks
)
from signals import generate_signal
from telegram_alerts import send_telegram_alert


# ==========================================
# SETTINGS
# ==========================================

TIMEFRAMES = {
    "1H": "1h",
    "15M": "15m"
}

CANDLE_LIMIT = 250
MIN_CANDLES = 210
RETRY_ATTEMPTS = 3
SCAN_DELAY = 0.1

# OKX FUTURES CONNECTION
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
# FETCH CANDLES WITH RETRIES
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
                f"for {symbol} ({timeframe}): {error}"
            )

            if attempt < RETRY_ATTEMPTS - 1:
                time.sleep(2 * (attempt + 1))
            else:
                raise


# ==========================================
# ANALYSE ONE COIN
# ==========================================

def analyze_coin(symbol, timeframe):

    candles = fetch_candles(symbol, timeframe)

    if not candles or len(candles) < MIN_CANDLES:
        return None

    df = pd.DataFrame(candles, columns=[
        "timestamp",
        "open",
        "high",
        "low",
        "close",
        "volume"
    ])

    # Ignore currently forming candle
    df = df.iloc[:-1].copy()

    if len(df) < 200:
        return None

    df = calculate_indicators(df)

    # Bullish RSI divergence on 15M only
    if timeframe == "15m":

        df = detect_bullish_divergence(df)

        divergence_value = df["Bullish_Divergence"].iloc[-1]

        bullish_divergence = (
            bool(divergence_value)
            if pd.notna(divergence_value)
            else False
        )

    else:
        bullish_divergence = False

    df = detect_market_structure(df)
    df = detect_liquidity_sweeps(df)
    df = detect_fvg(df)
    df = detect_order_blocks(df)

    latest = df.iloc[-1]

    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "price": latest["close"],
        "ema50": latest["EMA50"],
        "ema200": latest["EMA200"],
        "rsi": latest["RSI14"],
        "trend": check_trend(df),
        "structure": latest_structure(df),
        "liquidity": latest["Liquidity_Sweep"],
        "fvg": latest["FVG"],
        "order_block": latest["Order_Block"],
        "bullish_divergence": bullish_divergence,
        "chart_data": df.copy()
    }


# ==========================================
# SCAN THE MARKET
# ==========================================

def scan_market():

    symbols = get_symbols()

    print(f"\nFound {len(symbols)} OKX USDT perpetual pairs.")

    results = []
    failed = 0

    for number, symbol in enumerate(symbols, start=1):

        try:

            print(
                f"\n[{number}/{len(symbols)}] "
                f"Scanning {symbol}"
            )

            one_hour = analyze_coin(
                symbol,
                TIMEFRAMES["1H"]
            )

            fifteen_min = analyze_coin(
                symbol,
                TIMEFRAMES["15M"]
            )

            if one_hour and fifteen_min:

                results.append({
                    "symbol": symbol,
                    "1H": one_hour,
                    "15M": fifteen_min
                })

                print(f"Completed: {symbol}")

            else:
                failed += 1
                print(f"Insufficient data: {symbol}")

        except Exception as error:

            failed += 1
            print(f"Skipped {symbol}: {error}")

        time.sleep(SCAN_DELAY)

    print("\n================================")
    print("          SCAN SUMMARY")
    print("================================")

    print(f"Total coins: {len(symbols)}")
    print(f"Successfully analyzed: {len(results)}")
    print(f"Failed or skipped: {failed}")

    return results


# ==========================================
# SEND ALERT WITH CHART
# ==========================================

def send_signal_alert(symbol, signal, coin):

    send_telegram_alert(
        symbol=symbol,
        signal=signal,
        price=coin["15M"]["price"],
        timeframe="15M",
        df=coin["15M"]["chart_data"]
    )


# ==========================================
# PROCESS SIGNALS AND SEND ALERTS
# ==========================================

def process_signals(data):

    long_count = 0
    short_count = 0
    no_signal_count = 0
    divergence_count = 0

    print("\n========== SCAN RESULTS ==========")

    for coin in data:

        signal = generate_signal(
            coin["1H"],
            coin["15M"]
        )

        symbol = coin["symbol"]

        print(
            symbol,
            "| SIGNAL:", signal,
            "| 1H:", coin["1H"]["trend"],
            "| 15M:", coin["15M"]["structure"],
            "| RSI:", round(coin["15M"]["rsi"], 2),
            "| BULLISH DIVERGENCE:",
            coin["15M"]["bullish_divergence"]
        )

        # Independent bullish divergence alert
        if coin["15M"]["bullish_divergence"]:

            divergence_count += 1

            send_signal_alert(
                symbol,
                "BULLISH RSI DIVERGENCE",
                coin
            )

        # Normal LONG or SHORT alerts
        if isinstance(signal, str):

            signal_type = signal.strip().upper()

            if signal_type == "LONG":

                long_count += 1

                send_signal_alert(
                    symbol,
                    "LONG",
                    coin
                )

            elif signal_type == "SHORT":

                short_count += 1

                send_signal_alert(
                    symbol,
                    "SHORT",
                    coin
                )

            else:
                no_signal_count += 1

        else:
            no_signal_count += 1

    print("\n================================")
    print("          SIGNAL SUMMARY")
    print("================================")

    print(f"LONG signals: {long_count}")
    print(f"SHORT signals: {short_count}")
    print(f"Bullish RSI divergences: {divergence_count}")
    print(f"Other results: {no_signal_count}")


# ==========================================
# MAIN PROGRAM
# ==========================================

if __name__ == "__main__":

    print("================================")
    print("       AI SMC MARKET SCANNER")
    print("       EXCHANGE: OKX")
    print("================================")

    try:

        data = scan_market()

        process_signals(data)

        print("\nMARKET SCAN COMPLETED!")

    except Exception as error:

        print(f"\nScanner failed: {error}")

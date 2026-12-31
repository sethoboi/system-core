import ccxt

exchange = ccxt.binanceusdm({
    "enableRateLimit": True
})

try:
    print("Connecting to Binance Futures...")

    exchange.load_markets()

    candles = exchange.fetch_ohlcv(
        "BTC/USDT:USDT",
        timeframe="15m",
        limit=5
    )

    print("SUCCESS: Binance is accessible from GitHub!")
    print("Candles received:", len(candles))

except Exception as e:
    print("BINANCE TEST FAILED:", str(e))

import ccxt

exchange = ccxt.okx({
    "enableRateLimit": True
})

try:
    print("Connecting to OKX...")

    exchange.load_markets()

    candles = exchange.fetch_ohlcv(
        "BTC/USDT:USDT",
        timeframe="15m",
        limit=5
    )

    print("SUCCESS: OKX is accessible from GitHub!")
    print("Candles received:", len(candles))

except Exception as e:
    print("OKX TEST FAILED:", str(e))

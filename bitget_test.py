
import ccxt
import traceback

print("=" * 50)
print("BITGET API CONNECTION TEST")
print("=" * 50)

try:
    exchange = ccxt.bitget({
        "enableRateLimit": True,
        "timeout": 30000,
        "options": {
            "defaultType": "swap"
        }
    })

    print("\nConnecting to Bitget...")
    markets = exchange.load_markets()

    usdt_futures = [
        symbol for symbol, market in markets.items()
        if market.get("swap")
        and market.get("quote") == "USDT"
        and market.get("settle") == "USDT"
        and market.get("active")
    ]

    print("TOTAL MARKETS:", len(markets))
    print("USDT FUTURES MARKETS:", len(usdt_futures))

    print("\nTesting BTC USDT futures ticker...")
    ticker = exchange.fetch_ticker("BTC/USDT:USDT")

    print("BTC LAST PRICE:", ticker["last"])

    print("\nTesting 1-hour candles...")
    candles = exchange.fetch_ohlcv(
        "BTC/USDT:USDT",
        timeframe="1h",
        limit=5
    )

    print("CANDLES RECEIVED:", len(candles))

    print("\n" + "=" * 50)
    print("BITGET CONNECTION TEST SUCCESSFUL")
    print("=" * 50)

except Exception as error:
    print("\nBITGET CONNECTION TEST FAILED")
    print("ERROR:", error)
    traceback.print_exc()

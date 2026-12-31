import ccxt

exchange = ccxt.okx({
    "enableRateLimit": True
})

try:
    print("Loading OKX markets...")

    markets = exchange.load_markets()

    symbols = [
        symbol for symbol, market in markets.items()
        if market.get("swap")
        and market.get("quote") == "USDT"
        and market.get("settle") == "USDT"
        and market.get("active")
    ]

    print("SUCCESS: OKX connected!")
    print("USDT perpetual pairs:", len(symbols))
    print("First 20 pairs:", symbols[:20])

except Exception as e:
    print("TEST FAILED:", str(e))

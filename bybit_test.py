
import requests
import time

BASE_URL = "https://api.bytick.com"

session = requests.Session()
session.headers.update({
    "User-Agent": "Bybit-Market-Data-Test/1.0"
})


def test_endpoint(name, path, params):

    print(f"\nTESTING: {name}")

    try:
        response = session.get(
            BASE_URL + path,
            params=params,
            timeout=20
        )

        print("HTTP Status:", response.status_code)

        response.raise_for_status()

        data = response.json()

        if data.get("retCode") != 0:
            print("API ERROR:", data.get("retMsg"))
            return False

        print("API Status: SUCCESS")
        return data

    except Exception as error:
        print("FAILED:", str(error))
        return False


def main():

    print("=" * 50)
    print("BYBIT API CONNECTION TEST")
    print("=" * 50)

    print("API Domain:", BASE_URL)

    # TEST 1: USDT Futures markets

    markets = test_endpoint(
        "USDT FUTURES MARKETS",
        "/v5/market/instruments-info",
        {
            "category": "linear",
            "limit": 10
        }
    )

    if not markets:
        print("\nBYBIT MARKET TEST FAILED")
        return

    instruments = markets["result"]["list"]

    print("Markets returned:", len(instruments))

    for market in instruments[:5]:
        print(
            market["symbol"],
            "| Status:", market["status"],
            "| Quote:", market["quoteCoin"]
        )

    # TEST 2: BTCUSDT live ticker

    ticker = test_endpoint(
        "BTCUSDT LIVE PRICE",
        "/v5/market/tickers",
        {
            "category": "linear",
            "symbol": "BTCUSDT"
        }
    )

    if ticker:
        prices = ticker["result"]["list"]

        if prices:
            print("BTCUSDT Price:", prices[0]["lastPrice"])

    # TEST 3: BTCUSDT candles

    candles = test_endpoint(
        "BTCUSDT 1H CANDLES",
        "/v5/market/kline",
        {
            "category": "linear",
            "symbol": "BTCUSDT",
            "interval": "60",
            "limit": 10
        }
    )

    if candles:
        print(
            "Candles received:",
            len(candles["result"]["list"])
        )

    print("\n" + "=" * 50)
    print("BYBIT CONNECTION TEST FINISHED")
    print("=" * 50)


if __name__ == "__main__":
    main()

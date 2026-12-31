from scanner import analyze_coin

TEST_SYMBOLS = [
    "BTC/USDT:USDT",
    "ETH/USDT:USDT",
    "SOL/USDT:USDT"
]

TIMEFRAMES = ["15m", "30m", "1h"]


def main():
    print("\nSTARTING OKX LIVE-DATA TEST\n")

    for symbol in TEST_SYMBOLS:
        for timeframe in TIMEFRAMES:

            print(f"\nTesting {symbol} - {timeframe}")

            try:
                result = analyze_coin(symbol, timeframe)
                print("Analysis completed.")
                print("Detected events:", result)

            except Exception as error:
                print("TEST ERROR:", error)

    print("\nLIVE-DATA TEST FINISHED.")


if __name__ == "__main__":
    main()

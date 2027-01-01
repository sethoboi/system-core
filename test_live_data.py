
import math

from scanner import (
    TIMEFRAMES,
    prepare_data,
    find_bos_up_events,
    find_special_bos_up_events,
    find_bos_down_events,
    find_bullish_divergence_events,
)

TEST_SYMBOLS = [
    "BTC/USDT:USDT",
    "ETH/USDT:USDT",
    "SOL/USDT:USDT",
]

TIMEFRAMES_TO_TEST = ["15m", "30m", "1h", "2h"]


def main():

    print("\nSTARTING OKX LIVE-DATA TEST\n")

    successful = 0
    failed = 0

    for symbol in TEST_SYMBOLS:

        for timeframe in TIMEFRAMES_TO_TEST:

            print(f"\nTesting {symbol} - {timeframe}")

            try:

                df = prepare_data(symbol, timeframe)

                assert df is not None, "No candle data received."
                assert len(df) >= 220, "Insufficient candle history."

                for column in ["EMA50", "EMA200", "RSI14"]:

                    assert column in df.columns, (
                        f"Missing indicator: {column}"
                    )

                    value = float(df[column].iloc[-1])

                    assert math.isfinite(value), (
                        f"Invalid indicator value: {column}"
                    )

                bullish_events = find_bos_up_events(df)

                special_events = find_special_bos_up_events(
                    df,
                    bullish_events
                )

                bearish_events = find_bos_down_events(df)

                divergence_events = []

                if timeframe in TIMEFRAMES["BULLISH RSI DIVERGENCE"]:
                    divergence_events = find_bullish_divergence_events(df)

                print("PASS: Live candle data received.")
                print("PASS: EMA50, EMA200 and RSI14 valid.")
                print("BOS UP events:", len(bullish_events))
                print("SPECIAL BOS UP events:", len(special_events))
                print("BOS DOWN events:", len(bearish_events))
                print("BULLISH RSI DIVERGENCE events:", len(divergence_events))

                successful += 1

            except Exception as error:

                failed += 1

                print("FAIL:", error)

    print("\nLIVE-DATA TEST SUMMARY")
    print("Successful tests:", successful)
    print("Failed tests:", failed)

    if failed:
        raise AssertionError("Some live-data tests failed.")

    print("\nALL LIVE-DATA TESTS PASSED.")
    print("No Telegram alerts were sent.")


if __name__ == "__main__":
    main()

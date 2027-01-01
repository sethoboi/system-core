from unittest.mock import patch

import pandas as pd
import scanner


def test_alert_delivery_wiring():

    fake_df = pd.DataFrame({
        "timestamp": [1234567890000],
        "close": [100.0]
    })

    fake_alert = {
        "symbol": "BTC/USDT:USDT",
        "timeframe": "15m",
        "signal": "BOS UP",
        "price": 100.0,
        "event_id": "BTC|15m|BOS UP|1234567890000",
        "df": fake_df,
        "activity": "HIGH",
        "quote_volume": 15_000_000
    }

    def fake_analyze(symbol, timeframe, quote_volume):
        if timeframe == "15m":
            return [fake_alert]
        return []

    with (
        patch.object(
            scanner,
            "get_usdt_swap_symbols",
            return_value=["BTC/USDT:USDT"]
        ),
        patch.object(
            scanner,
            "get_market_volumes",
            return_value={"BTC/USDT:USDT": 15_000_000}
        ),
        patch.object(
            scanner,
            "analyze_coin",
            side_effect=fake_analyze
        ),
        patch.object(
            scanner,
            "send_telegram_alert",
            return_value=True
        ) as telegram_mock,
        patch.object(scanner.time, "sleep")
    ):

        scanner.run_scanner()

    assert telegram_mock.call_count == 1

    sent = telegram_mock.call_args.kwargs

    assert sent["symbol"] == "BTC/USDT:USDT"
    assert sent["signal"] == "BOS UP"
    assert sent["timeframe"] == "15M"
    assert sent["event_id"] == fake_alert["event_id"]

    print("PASS: Confirmed alert reaches Telegram delivery function.")
    print("PASS: Test used a mock; no real Telegram message was sent.")


if __name__ == "__main__":
    print("\nSTARTING FINAL SCANNER TEST\n")
    test_alert_delivery_wiring()
    print("\nFINAL SCANNER TEST PASSED.")

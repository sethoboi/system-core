
import os
import requests

from telegram_alerts import send_telegram_alert


def test_telegram_delivery():

    token = os.getenv("BOT_TOKEN")
    chat_id = os.getenv("CHAT_ID")

    assert token, "BOT_TOKEN secret is missing."
    assert chat_id, "CHAT_ID secret is missing."

    event_id = "connection-test-2027-01-01"

    first = send_telegram_alert(
        symbol="SCANNER TEST",
        signal="TELEGRAM CONNECTION TEST",
        price=1.0,
        timeframe="TEST",
        event_id=event_id,
        activity="TEST",
        quote_volume=0
    )

    assert first is True, "Telegram test message failed."

    second = send_telegram_alert(
        symbol="SCANNER TEST",
        signal="TELEGRAM CONNECTION TEST",
        price=1.0,
        timeframe="TEST",
        event_id=event_id,
        activity="TEST",
        quote_volume=0
    )

    assert second is False, "Duplicate alert was not blocked."

    print("PASS: Real Telegram message delivered.")
    print("PASS: Duplicate alert successfully blocked.")


if __name__ == "__main__":
    test_telegram_delivery()

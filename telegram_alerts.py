
import requests
import json
import os
import io
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.patches import Rectangle


# ==========================================
# TELEGRAM SETTINGS
# ==========================================

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")

HISTORY_FILE = "telegram_alert_history.json"


# ==========================================
# ALERT HISTORY
# ==========================================

def load_alert_history():

    if not os.path.exists(HISTORY_FILE):
        return {}

    try:

        with open(HISTORY_FILE, "r") as file:
            history = json.load(file)

        return history if isinstance(history, dict) else {}

    except (json.JSONDecodeError, OSError):
        return {}


def save_alert_history(history):

    with open(HISTORY_FILE, "w") as file:

        json.dump(
            history,
            file,
            indent=4
        )


# ==========================================
# CREATE CHART
# ==========================================

def create_chart(df, symbol, signal):

    data = df.tail(70).copy()

    data["date"] = pd.to_datetime(
        data["timestamp"],
        unit="ms"
    )

    fig, ax = plt.subplots(figsize=(12, 6))

    candle_width = 15 / (24 * 60)

    for _, candle in data.iterrows():

        bullish = candle["close"] >= candle["open"]

        candle_color = "green" if bullish else "red"

        ax.plot(
            [candle["date"], candle["date"]],
            [candle["low"], candle["high"]],
            color=candle_color,
            linewidth=1
        )

        body_low = min(
            candle["open"],
            candle["close"]
        )

        body_height = abs(
            candle["close"] - candle["open"]
        )

        if body_height == 0:

            body_height = max(
                candle["close"] * 0.0001,
                0.00000001
            )

        rectangle = Rectangle(
            (
                mdates.date2num(candle["date"]),
                body_low
            ),
            candle_width,
            body_height,
            facecolor=candle_color,
            edgecolor=candle_color
        )

        ax.add_patch(rectangle)

    if "EMA50" in data.columns:

        ax.plot(
            data["date"],
            data["EMA50"],
            label="EMA 50",
            linewidth=1.2
        )

    if "EMA200" in data.columns:

        ax.plot(
            data["date"],
            data["EMA200"],
            label="EMA 200",
            linewidth=1.2
        )

    ax.set_title(f"{symbol} | {signal}")
    ax.set_xlabel("Time")
    ax.set_ylabel("Price")

    ax.legend()
    ax.grid(alpha=0.2)

    fig.autofmt_xdate()
    fig.tight_layout()

    image_buffer = io.BytesIO()

    fig.savefig(
        image_buffer,
        format="png",
        dpi=130
    )

    plt.close(fig)

    image_buffer.seek(0)

    return image_buffer


# ==========================================
# SEND TELEGRAM ALERT
# ==========================================

def send_telegram_alert(
    symbol,
    signal,
    price,
    timeframe="15M",
    df=None,
    event_id=None
):

    if not BOT_TOKEN or not CHAT_ID:

        print("Telegram credentials are missing.")
        return False

    history = load_alert_history()

    alert_key = f"{symbol}|{signal}|{timeframe}"

    if event_id is None:

        if df is not None and "timestamp" in df.columns:

            event_id = str(
                df["timestamp"].iloc[-1]
            )

        else:

            event_id = str(price)

    event_id = str(event_id)

    # Support older history format

    saved_events = history.get(alert_key, [])

    if isinstance(saved_events, str):
        saved_events = [saved_events]

    if not isinstance(saved_events, list):
        saved_events = []

    # Block an event already sent

    if event_id in saved_events:

        print(
            f"Duplicate alert blocked: "
            f"{symbol} {signal} {event_id}"
        )

        return False

    message = (
        f"🚨 AI SMC TRADER ALERT\n\n"
        f"Coin: {symbol}\n"
        f"Signal: {signal}\n"
        f"Price: {price}\n"
        f"Timeframe: {timeframe}\n\n"
        f"Event time: {event_id}\n\n"
        f"Check the chart for analysis."
    )

    try:

        if df is not None:

            chart = create_chart(
                df,
                symbol,
                signal
            )

            url = (
                f"https://api.telegram.org/"
                f"bot{BOT_TOKEN}/sendPhoto"
            )

            response = requests.post(
                url,
                data={
                    "chat_id": CHAT_ID,
                    "caption": message
                },
                files={
                    "photo": (
                        "chart.png",
                        chart,
                        "image/png"
                    )
                },
                timeout=30
            )

        else:

            url = (
                f"https://api.telegram.org/"
                f"bot{BOT_TOKEN}/sendMessage"
            )

            response = requests.post(
                url,
                json={
                    "chat_id": CHAT_ID,
                    "text": message
                },
                timeout=15
            )

        response.raise_for_status()

        result = response.json()

        if result.get("ok"):

            saved_events.append(event_id)

            # Keep the latest 200 event IDs per signal

            history[alert_key] = saved_events[-200:]

            save_alert_history(history)

            print(
                f"Telegram alert sent: "
                f"{symbol} | {signal}"
            )

            return True

        print("Telegram error:", result)

        return False

    except (
        requests.RequestException,
        OSError,
        ValueError
    ) as error:

        print("Telegram alert error:", error)

        return False

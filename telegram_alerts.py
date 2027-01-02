
import requests
import json
import os
import io
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.patches import Rectangle


# ==========================================
# TELEGRAM CONFIGURATION
# ==========================================

BOT_TOKEN = (
    os.getenv("TELEGRAM_BOT_TOKEN")
    or os.getenv("BOT_TOKEN")
)

CHAT_ID = (
    os.getenv("TELEGRAM_CHAT_ID")
    or os.getenv("CHAT_ID")
)

HISTORY_FILE = "telegram_alert_history.json"


# ==========================================
# ALERT HISTORY
# ==========================================

def load_alert_history():

    if not os.path.exists(HISTORY_FILE):
        return {}

    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as file:
            history = json.load(file)

        return history if isinstance(history, dict) else {}

    except (json.JSONDecodeError, OSError):
        print("Warning: Could not read alert history.")
        return {}


def save_alert_history(history):

    temporary_file = HISTORY_FILE + ".tmp"

    with open(temporary_file, "w", encoding="utf-8") as file:
        json.dump(history, file, indent=4)

    os.replace(temporary_file, HISTORY_FILE)


def event_already_sent(history, alert_key, event_id):

    saved_events = history.get(alert_key, [])

    if isinstance(saved_events, str):
        saved_events = [saved_events]

    if not isinstance(saved_events, list):
        saved_events = []

    return str(event_id) in [str(item) for item in saved_events]


def record_sent_event(history, alert_key, event_id):

    saved_events = history.get(alert_key, [])

    if isinstance(saved_events, str):
        saved_events = [saved_events]

    if not isinstance(saved_events, list):
        saved_events = []

    event_id = str(event_id)

    if event_id not in [str(item) for item in saved_events]:
        saved_events.append(event_id)

    history[alert_key] = saved_events[-500:]

    save_alert_history(history)


# ==========================================
# CREATE CHART
# ==========================================

def create_chart(df, symbol, signal):

    data = df.tail(70).copy()

    # Support both Unix milliseconds and datetime timestamps.
    if pd.api.types.is_numeric_dtype(data["timestamp"]):
        data["date"] = pd.to_datetime(
            data["timestamp"],
            unit="ms"
        )
    else:
        data["date"] = pd.to_datetime(data["timestamp"])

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

        body_low = min(candle["open"], candle["close"])
        body_height = abs(candle["close"] - candle["open"])

        if body_height == 0:
            body_height = max(
                abs(candle["close"]) * 0.0001,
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
    event_id=None,
    activity="UNKNOWN",
    quote_volume=0,
    details=None
):

    if not BOT_TOKEN or not CHAT_ID:
        print("Telegram credentials are missing.")
        return False

    history = load_alert_history()

    alert_key = f"{symbol}|{signal}|{timeframe}"

    if event_id is None:

        if df is not None and "timestamp" in df.columns:
            event_id = str(df["timestamp"].iloc[-1])
        else:
            event_id = str(price)

    event_id = str(event_id)

    if event_already_sent(history, alert_key, event_id):

        print(
            f"Duplicate alert blocked: "
            f"{symbol} | {signal} | {event_id}"
        )

        return False

    message = (
        f"🚨 BITGET AI SMC TRADER ALERT\n\n"
        f"Coin: {symbol}\n"
        f"Signal: {signal}\n"
        f"Price: {price}\n"
        f"Timeframe: {timeframe}\n"
        f"Market Activity: {activity}\n"
        f"24H Quote Volume: ${quote_volume:,.2f}\n"
    )

    if details:

        for key, value in details.items():

            if key not in ("index", "signal"):
                message += f"{key.replace('_', ' ').title()}: {value}\n"

    message += (
        f"\nEvent time: {event_id}\n\n"
        f"Check the chart for analysis."
    )

    try:

        if df is not None:

            chart = create_chart(df, symbol, signal)

            url = (
                f"https://api.telegram.org/"
                f"bot{BOT_TOKEN}/sendPhoto"
            )

            response = requests.post(
                url,
                data={
                    "chat_id": CHAT_ID,
                    "caption": message[:1024]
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

            record_sent_event(history, alert_key, event_id)

            print(
                f"Telegram alert sent: "
                f"{symbol} | {signal} | {event_id}"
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

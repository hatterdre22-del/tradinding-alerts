import os
import requests
import pandas as pd
from datetime import datetime, timezone

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

SYMBOLS = [x.strip().upper() for x in os.getenv("SYMBOLS", "BTCUSDT,ETHUSDT").split(",") if x.strip()]
INTERVAL = os.getenv("INTERVAL", "1m")
MIN_SCORE = int(os.getenv("MIN_SCORE", "3"))

BINANCE_URL = "https://api.binance.com/api/v3/klines"


def get_candles(symbol):
    r = requests.get(
        BINANCE_URL,
        params={"symbol": symbol, "interval": INTERVAL, "limit": 150},
        timeout=15,
    )
    r.raise_for_status()
    cols = ["open_time","open","high","low","close","volume",
            "close_time","quote_volume","trades","taker_base",
            "taker_quote","ignore"]
    df = pd.DataFrame(r.json(), columns=cols)
    for c in ["open","high","low","close","volume"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def make_signal(df):
    # Ignore the currently forming candle.
    x = df.iloc[:-1].copy()
    if len(x) < 60:
        return None

    close = x["close"]
    ema9 = close.ewm(span=9, adjust=False).mean()
    ema21 = close.ewm(span=21, adjust=False).mean()

    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1/14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1/14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, pd.NA)
    rsi = (100 - (100 / (1 + rs))).fillna(50)

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    macd_signal = macd.ewm(span=9, adjust=False).mean()
    hist = macd - macd_signal

    i = -1
    buy = sell = 0
    buy_reasons, sell_reasons = [], []

    if ema9.iloc[i] > ema21.iloc[i]:
        buy += 1; buy_reasons.append("EMA9 > EMA21")
    elif ema9.iloc[i] < ema21.iloc[i]:
        sell += 1; sell_reasons.append("EMA9 < EMA21")

    if rsi.iloc[i] < 35:
        buy += 1; buy_reasons.append(f"RSI {rsi.iloc[i]:.1f} oversold")
    elif rsi.iloc[i] > 65:
        sell += 1; sell_reasons.append(f"RSI {rsi.iloc[i]:.1f} overbought")

    if hist.iloc[i] > 0 and hist.iloc[i-1] <= 0:
        buy += 1; buy_reasons.append("MACD crossed up")
    elif hist.iloc[i] < 0 and hist.iloc[i-1] >= 0:
        sell += 1; sell_reasons.append("MACD crossed down")

    prev, cur = x.iloc[i-1], x.iloc[i]
    if cur["close"] > cur["open"] and cur["close"] > prev["high"]:
        buy += 1; buy_reasons.append("bullish breakout")
    elif cur["close"] < cur["open"] and cur["close"] < prev["low"]:
        sell += 1; sell_reasons.append("bearish breakout")

    candle_time = datetime.fromtimestamp(
        cur["close_time"] / 1000, tz=timezone.utc
    ).strftime("%Y-%m-%d %H:%M:%S UTC")

    if buy >= MIN_SCORE and buy > sell:
        return "BUY", buy, buy_reasons, candle_time
    if sell >= MIN_SCORE and sell > buy:
        return "SELL", sell, sell_reasons, candle_time
    return None


def send_telegram(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    r = requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": text}, timeout=15)
    r.raise_for_status()


def main():
    found = False
    for symbol in SYMBOLS:
        try:
            result = make_signal(get_candles(symbol))
            if not result:
                continue

            direction, score, reasons, candle_time = result
            strength = round(score / 4 * 100)
            emoji = "🟢 BUY" if direction == "BUY" else "🔴 SELL"

            msg = (
                "🚨 POCKET OPTION ALERT\n\n"
                f"Asset: {symbol}\n"
                f"Timeframe: {INTERVAL}\n"
                f"Signal: {emoji}\n"
                f"Closed candle: {candle_time}\n"
                f"Score: {score}/4 ({strength}%)\n\n"
                "Confirmation:\n" +
                "\n".join("• " + x for x in reasons) +
                "\n\n⚠️ ALERT ONLY — verify the Pocket Option chart before trading."
            )
            send_telegram(msg)
            print(msg)
            found = True
        except Exception as e:
            print(f"{symbol}: {e}")

    if not found:
        print("No qualifying signal this run.")


if __name__ == "__main__":
    main()

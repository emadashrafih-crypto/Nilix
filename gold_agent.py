"""ایجنت سیگنال انس طلا: پرایس اکشن + فیلتر خبر. هیچ سفارشی ثبت نمی‌کند.

اجرا (ویندوز، با متاتریدر ۵ باز و لاگین‌شده روی حساب دمو):
    pip install MetaTrader5
    python gold_agent.py
"""
import csv
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

SYMBOL = "XAUUSD"          # نام نماد در بروکر شما (مثلاً XAUUSDm یا GOLD)
NEWS_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
NEWS_WINDOW = timedelta(minutes=30)   # توقف قبل و بعد از خبر مهم
RR = 2.0                   # نسبت سود به ضرر
LOG_FILE = "signals.csv"
TG_TOKEN = os.getenv("TG_TOKEN")      # اختیاری: هشدار تلگرام
TG_CHAT = os.getenv("TG_CHAT")


# ---------- خبر ----------
_news_cache = {"at": None, "tried": None, "events": None}

def parse_news(raw):
    return [(datetime.fromisoformat(e["date"]), e["title"]) for e in raw
            if e.get("country") == "USD" and e.get("impact") == "High"]

def get_news():
    """خبرهای مهم دلار؛ هر ساعت یک‌بار تازه می‌شود. اگر دریافت نشود None."""
    now = datetime.now(timezone.utc)
    if _news_cache["at"] and now - _news_cache["at"] < timedelta(hours=1):
        return _news_cache["events"]
    if _news_cache["tried"] and now - _news_cache["tried"] < timedelta(minutes=10):
        return _news_cache["events"]   # بعد از خطا زود دوباره درخواست نده
    _news_cache["tried"] = now
    try:
        req = urllib.request.Request(NEWS_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            _news_cache.update(at=now, events=parse_news(json.load(r)))
    except Exception as ex:
        print("خطا در دریافت خبر:", ex)
        if _news_cache["at"] and now - _news_cache["at"] > timedelta(hours=6):
            _news_cache["events"] = None
    return _news_cache["events"]

def blocking_news(events, now):
    for when, title in events:
        if abs(when - now) <= NEWS_WINDOW:
            return title
    return None


# ---------- پرایس اکشن ----------
# هر کندل: dict با open, high, low, close ؛ ترتیب از قدیم به جدید

def swings(c, n=3):
    highs, lows = [], []
    for i in range(n, len(c) - n):
        part = c[i - n:i + n + 1]
        if c[i]["high"] == max(x["high"] for x in part):
            highs.append(c[i]["high"])
        if c[i]["low"] == min(x["low"] for x in part):
            lows.append(c[i]["low"])
    return highs, lows

def trend(h1):
    highs, lows = swings(h1)
    if len(highs) < 2 or len(lows) < 2:
        return None
    if highs[-1] > highs[-2] and lows[-1] > lows[-2]:
        return "BUY"
    if highs[-1] < highs[-2] and lows[-1] < lows[-2]:
        return "SELL"
    return None

def atr(c, n=14):
    tr = [max(b["high"] - b["low"], abs(b["high"] - a["close"]), abs(b["low"] - a["close"]))
          for a, b in zip(c[-n - 1:-1], c[-n:])]
    return sum(tr) / len(tr)

def pattern(prev, last):
    body = abs(last["close"] - last["open"])
    upper = last["high"] - max(last["open"], last["close"])
    lower = min(last["open"], last["close"]) - last["low"]
    up, down = last["close"] > last["open"], last["close"] < last["open"]
    if up and prev["close"] < prev["open"] and last["close"] >= prev["open"] and last["open"] <= prev["close"]:
        return "BUY", "انگالفینگ صعودی"
    if down and prev["close"] > prev["open"] and last["close"] <= prev["open"] and last["open"] >= prev["close"]:
        return "SELL", "انگالفینگ نزولی"
    if body and lower >= 2 * body and upper <= body:
        return "BUY", "پین‌بار صعودی"
    if body and upper >= 2 * body and lower <= body:
        return "SELL", "پین‌بار نزولی"
    return None, None

def signal(h1, m15):
    """روند H1 + الگوی کندلی M15 نزدیک حمایت/مقاومت."""
    side = trend(h1)
    p_side, name = pattern(m15[-2], m15[-1])
    if not side or side != p_side:
        return None
    a = atr(m15)
    highs, lows = swings(m15[-100:])
    last = m15[-1]
    levels = highs + lows   # سطح شکسته‌شده هم می‌تواند حمایت/مقاومت شود
    touch = last["low"] if side == "BUY" else last["high"]
    if not any(abs(touch - lv) <= 0.5 * a for lv in levels):
        return None
    entry = last["close"]
    sl = last["low"] - 0.2 * a if side == "BUY" else last["high"] + 0.2 * a
    tp = entry + RR * (entry - sl)
    return {"side": side, "entry": round(entry, 2), "sl": round(sl, 2),
            "tp": round(tp, 2), "pattern": name}


# ---------- اجرا ----------
def notify(text):
    print(text)
    if TG_TOKEN and TG_CHAT:
        try:
            data = urllib.parse.urlencode({"chat_id": TG_CHAT, "text": text}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", data, timeout=20)
        except Exception as ex:
            print("ارسال تلگرام ناموفق:", type(ex).__name__)

def log(sig):
    new = not os.path.exists(LOG_FILE)
    with open(LOG_FILE, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, ["time", *sig])
        if new:
            w.writeheader()
        w.writerow({"time": datetime.now().isoformat(timespec="seconds"), **sig})

def candles(mt5, tf, count=300):
    rates = mt5.copy_rates_from_pos(SYMBOL, tf, 1, count)  # فقط کندل‌های بسته‌شده
    if rates is None or len(rates) < 50:
        return None
    return [{k: float(r[k]) for k in ("time", "open", "high", "low", "close")} for r in rates]

def main():
    import MetaTrader5 as mt5
    if not mt5.initialize() or not mt5.symbol_select(SYMBOL, True):
        raise SystemExit(f"اتصال یا نماد ناموفق: {mt5.last_error()}")
    notify(f"ایجنت طلا روشن شد ({SYMBOL})")
    seen = None
    while True:
        h1, m15 = candles(mt5, mt5.TIMEFRAME_H1), candles(mt5, mt5.TIMEFRAME_M15)
        if h1 and m15 and m15[-1]["time"] != seen:
            events = get_news()
            if events is None:
                print("تقویم خبر در دسترس نیست؛ سیگنال متوقف است.")
            else:
                seen = m15[-1]["time"]
                news = blocking_news(events, datetime.now(timezone.utc))
                sig = None if news else signal(h1, m15)
                if news:
                    print("توقف به‌خاطر خبر:", news)
                elif sig:
                    log(sig)
                    notify(f"{sig['side']} {SYMBOL} | {sig['pattern']}\n"
                           f"ورود: {sig['entry']}\nحد ضرر: {sig['sl']}\nحد سود: {sig['tp']}")
        time.sleep(20)

if __name__ == "__main__":
    main()

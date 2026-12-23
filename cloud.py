"""یک بار بازار را بررسی می‌کند و اگر سیگنالی بود به تلگرام می‌فرستد (برای GitHub Actions)."""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

import gold_agent as g


def candles(interval, minutes, now):
    q = urllib.parse.urlencode({"symbol": "XAU/USD", "interval": interval, "outputsize": 300,
                                "timezone": "UTC", "apikey": os.environ["TD_KEY"]})
    with urllib.request.urlopen("https://api.twelvedata.com/time_series?" + q, timeout=30) as r:
        data = json.load(r)
    if data.get("status") != "ok":
        raise SystemExit("خطای دادهٔ طلا: " + str(data.get("message")))
    out = []
    for v in reversed(data["values"]):          # قدیم به جدید
        start = datetime.fromisoformat(v["datetime"]).replace(tzinfo=timezone.utc)
        if start + timedelta(minutes=minutes) <= now:   # فقط کندل بسته‌شده
            c = {k: float(v[k]) for k in ("open", "high", "low", "close")}
            c["end"] = start + timedelta(minutes=minutes)
            out.append(c)
    return out


def check(h1, m15, events, now):
    """متن پیام یا None به همراه دلیل."""
    if now - m15[-1]["end"] >= timedelta(minutes=15):
        return None, "کندل تازه‌ای نیست (بازار بسته است)"
    if events is None:
        return None, "تقویم خبر در دسترس نیست"
    news = g.blocking_news(events, now)
    if news:
        return None, "توقف به‌خاطر خبر: " + news
    s = g.signal(h1, m15)
    if not s:
        return None, "سیگنالی نیست"
    side = "خرید" if s["side"] == "BUY" else "فروش"
    return (f"طلا | {side} ({s['pattern']})\nورود: {s['entry']}\n"
            f"حد ضرر: {s['sl']}\nحد سود: {s['tp']}"), "ارسال شد"


def main():
    if not (g.TG_TOKEN and g.TG_CHAT):
        raise SystemExit("TG_TOKEN و TG_CHAT تنظیم نشده‌اند")
    now = datetime.now(timezone.utc)
    h1, m15 = candles("1h", 60, now), candles("15min", 15, now)
    if os.getenv("TEST") == "true":
        g.notify(f"آزمایش: ایجنت طلا وصل است. آخرین قیمت بسته‌شده: {m15[-1]['close']}")
        return
    text, reason = check(h1, m15, g.get_news(), now)
    print(reason)
    if text:
        g.notify(text)


if __name__ == "__main__":
    main()

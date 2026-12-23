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


def sweep(c, n=5, tol=0.25):
    """آیا آخرین کندل بسته‌شده یک استخر نقدینگی دست‌نخورده را زده و برگشته است؟"""
    if len(c) < 2 * n + 16:
        return None
    last, a, found = c[-1], g.atr(c), []
    for key, sign, title in (("high", 1, "بالای سقف (BSL)"), ("low", -1, "زیر کف (SSL)")):
        v = [sign * x[key] for x in c]      # برای کف‌ها علامت برعکس می‌شود
        pools = [v[i] for i in range(n, len(c) - 1 - n)
                 if v[i] == max(v[i - n:i + n + 1]) and max(v[i + 1:-1]) <= v[i]]
        close = sign * last["close"]
        hit = [lv for lv in pools if v[-1] > lv and close < lv]
        if hit:
            top = max(hit)
            count = sum(1 for lv in hit if top - lv <= tol * a)
            equal = f" | {count} سطح نزدیک به هم" if count > 1 else ""
            found.append(f"Sweep نقدینگی {title}: {round(sign * top, 2)}{equal}")
    return "\n".join(found) or None


def check(h1, m15, events, now):
    """متن پیام یا None به همراه دلیل."""
    if now - m15[-1]["end"] >= timedelta(minutes=15):
        return None, "کندل تازه‌ای نیست (بازار بسته است)"
    if events is None:
        return None, "تقویم خبر در دسترس نیست"
    news = g.blocking_news(events, now)
    if news:
        return None, "توقف به‌خاطر خبر: " + news
    parts = []
    pool = sweep(m15)
    if pool:
        parts.append(f"طلا | {pool}\nقیمت: {round(m15[-1]['close'], 2)} (هشدار، نه سیگنال ورود)")
    s = g.signal(h1, m15)
    if s:
        side = "خرید" if s["side"] == "BUY" else "فروش"
        parts.append(f"طلا | {side} ({s['pattern']})\nورود: {s['entry']}\n"
                     f"حد ضرر: {s['sl']}\nحد سود: {s['tp']}")
    if not parts:
        return None, "سیگنالی نیست"
    return "\n\n".join(parts), "ارسال شد"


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

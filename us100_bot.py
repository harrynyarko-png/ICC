"""ICC alerts for US100, using Nasdaq 100 futures (NQ=F) from Yahoo Finance.
Data is about 10 minutes late. Needs icc_bot.py in the same repo."""
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone

import icc_bot as icc

icc.STOP_BUFFER = 5.0     # index points beyond the stop
DELAY_MIN = 12            # wait for delayed data to finish each candle
MAX_AGE_MIN = 60


def fetch(interval, minutes, days):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/NQ%3DF"
           f"?interval={interval}&range={days}d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)["chart"]["result"][0]
    q = data["indicators"]["quote"][0]
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=DELAY_MIN)
    candles = []
    for stamp, o, h, l, c in zip(data["timestamp"], q["open"], q["high"],
                                 q["low"], q["close"]):
        if None in (o, h, l, c) or stamp % (minutes * 60):
            continue
        t = datetime.fromtimestamp(stamp, timezone.utc)
        end = t + timedelta(minutes=minutes)
        if end <= cutoff:
            candles.append({"t": t, "end": end, "o": o, "h": h, "l": l, "c": c})
    return candles


def main():
    if os.environ.get("TEST") == "true":
        h1, m15 = fetch("1h", 60, 60), fetch("15m", 15, 30)
        icc.notify("US100 bot test",
                   f"Working. Last futures close: {m15[-1]['c']:.1f} "
                   f"({len(h1)} 1H and {len(m15)} 15M candles)")
        return
    signals = icc.find_signals(fetch("1h", 60, 60), fetch("15m", 15, 30))
    now = datetime.now(timezone.utc)
    if not signals or now - signals[-1]["time"] > timedelta(minutes=MAX_AGE_MIN):
        print("No new signal")
        return
    s = signals[-1]
    tag = "ref US100 " + s["time"].strftime("%Y%m%d-%H%M")
    if icc.already_sent(tag):
        print("Already sent", tag)
        return
    risk = abs(s["entry"] - s["stop"])
    icc.notify(f"ICC {s['side']} US100",
               f"Stop distance: {risk:.0f} points\n"
               f"Target distance: {abs(s['target'] - s['entry']):.0f} points\n"
               f"Futures entry {s['entry']:.0f}, stop {s['stop']:.0f}, "
               f"target {s['target']:.0f}\n"
               f"Candle closed {s['time']:%H:%M} GMT. Data is delayed.\n{tag}")
    print("Sent", tag)


if __name__ == "__main__":
    main()

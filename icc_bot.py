"""ICC signal bot: Indication on 1H, Correction and Continuation on 15M.
Sends alerts to ntfy. It does not place trades. Test on demo first."""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

SYMBOL = "XAU/USD"
SWING_H1 = 3          # candles each side of a 1H swing
SWING_M15 = 2         # candles each side of a 15M swing
EXPIRY_BARS = 48      # setup expires after this many 15M candles
STOP_BUFFER = 0.30    # extra room beyond the stop, in price units
REWARD_RISK = 2.0     # take profit = 2 x risk
MAX_AGE_MIN = 60      # ignore signals older than this


def fetch(interval, minutes, size):
    query = urllib.parse.urlencode({
        "symbol": SYMBOL, "interval": interval, "outputsize": size,
        "timezone": "UTC", "apikey": os.environ["TWELVEDATA_KEY"]})
    with urllib.request.urlopen(
            "https://api.twelvedata.com/time_series?" + query, timeout=30) as r:
        data = json.load(r)
    if "values" not in data:
        raise SystemExit("Data error: " + str(data.get("message", data)))
    now = datetime.now(timezone.utc)
    candles = []
    for v in reversed(data["values"]):          # oldest first
        t = datetime.fromisoformat(v["datetime"]).replace(tzinfo=timezone.utc)
        end = t + timedelta(minutes=minutes)
        if end <= now:                          # closed candles only
            candles.append({"t": t, "end": end,
                            "o": float(v["open"]), "h": float(v["high"]),
                            "l": float(v["low"]), "c": float(v["close"])})
    return candles


def last_swing(c, now_i, key, strength):
    """Most recent confirmed swing high ('h') or low ('l') before candle now_i."""
    for i in range(now_i - strength - 1, strength - 1, -1):
        p = c[i][key]
        near = [c[i + k][key] for k in range(-strength, strength + 1) if k]
        if (key == "h" and p > max(near)) or (key == "l" and p < min(near)):
            return p
    return None


def indication(h1, j):
    sh = last_swing(h1, j, "h", SWING_H1)
    sl = last_swing(h1, j, "l", SWING_H1)
    if j < 1 or sh is None or sl is None:
        return None
    close, prev = h1[j]["c"], h1[j - 1]["c"]
    if close > sh and prev <= sh:
        d, level, invalid = 1, sh, sl
    elif close < sl and prev >= sl:
        d, level, invalid = -1, sl, sh
    else:
        return None
    return {"d": d, "level": level, "invalid": invalid,
            "stage": 1, "bars": 0, "extreme": None}


def find_signals(h1, m15):
    """Replay the candles in order and return every completed ICC setup."""
    signals, setup, j = [], None, 0
    for n, bar in enumerate(m15):
        while j < len(h1) and h1[j]["end"] <= bar["t"]:
            setup = indication(h1, j) or setup
            j += 1
        if not setup:
            continue
        d, level = setup["d"], setup["level"]
        setup["bars"] += 1
        if (bar["c"] - setup["invalid"]) * d < 0 or setup["bars"] > EXPIRY_BARS:
            setup = None
            continue
        far = bar["l"] if d == 1 else bar["h"]
        if setup["stage"] == 1:                 # waiting for correction
            if (far - level) * d <= 0:
                setup["stage"], setup["extreme"] = 2, far
            continue
        pick = min if d == 1 else max
        setup["extreme"] = pick(setup["extreme"], far)
        swing = last_swing(m15, n, "h" if d == 1 else "l", SWING_M15)
        if swing is None:
            continue
        if ((bar["c"] - swing) * d > 0 and (bar["c"] - level) * d > 0
                and (bar["c"] - bar["o"]) * d > 0):
            entry = bar["c"]
            stop = setup["extreme"] - d * STOP_BUFFER
            signals.append({
                "side": "BUY" if d == 1 else "SELL", "time": bar["end"],
                "entry": entry, "stop": stop, "level": level,
                "target": entry + REWARD_RISK * (entry - stop)})
            setup = None
    return signals


def ntfy_url():
    return "https://ntfy.sh/" + os.environ["NTFY_TOPIC"].strip()


def already_sent(tag):
    with urllib.request.urlopen(ntfy_url() + "/json?poll=1&since=12h", timeout=30) as r:
        return tag in r.read().decode()


def notify(title, message):
    req = urllib.request.Request(ntfy_url(), data=message.encode(),
                                 headers={"Title": title, "Priority": "high"})
    urllib.request.urlopen(req, timeout=30).close()


def main():
    if os.environ.get("TEST") == "true":
        notify("ICC bot test", "Your notifications are working.")
        return
    signals = find_signals(fetch("1h", 60, 500), fetch("15min", 15, 1000))
    now = datetime.now(timezone.utc)
    if not signals or now - signals[-1]["time"] > timedelta(minutes=MAX_AGE_MIN):
        print("No new signal")
        return
    s = signals[-1]
    tag = "ref " + s["time"].strftime("%Y%m%d-%H%M")
    if already_sent(tag):
        print("Already sent", tag)
        return
    notify(f"ICC {s['side']} {SYMBOL}",
           f"Entry: {s['entry']:.2f}\nStop: {s['stop']:.2f}\n"
           f"Target: {s['target']:.2f}\nLevel: {s['level']:.2f}\n"
           f"Candle closed {s['time']:%H:%M} GMT. Check price before entering.\n{tag}")
    print("Sent", tag)


if __name__ == "__main__":
    main()

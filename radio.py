"""Measuring the radio: the /radiotest probe run and the session log.

The test sends packets of three sizes, one at a time, and the server returns each one.
They bypass the game's resending, so what goes missing really was lost on the air. The
difference in round trip between short and long packets gives the usable speed.
"""
import csv, os, time
from statistics import median
from protocol import PROBE, air_size

SIZES = [("short", 4), ("medium", 120), ("long", 370)]      # bytes carried
EACH = 8                    # packets of each size
LONGEST = 120               # give up after this many seconds


class RadioTest:
    def __init__(self, send, rtt=None):
        self.send = send                        # puts one raw packet on the link
        self.plan = [i % len(SIZES) for i in range(EACH * len(SIZES))]      # sizes take turns, so a fade hits all alike
        self.at = 0                             # which packet is next
        self.waiting = None                     # when the current one was sent
        self.next_at = self.began = time.time()
        self.limit = min(40, max(8, 6 * (rtt or 0)))
        self.sent, self.times = [0] * len(SIZES), [[] for _ in SIZES]
        self.pace = 0.0                         # slowest seconds per byte on the air so far
        self.reached = 0                        # how many of ours the server says it got
        self.signal = []                        # (rssi, snr) seen along the way
        self.mark = int(self.began * 10) & 0xFF
        self.done, self.failed = False, None

    def step(self):
        now = time.time()
        if self.done:
            return
        if self.waiting is not None and now - self.waiting > self.limit:
            self.waiting, self.next_at = None, now          # that one is lost
            self.at += 1
            if self.at == 6 and not self.reached:
                self.failed = "Nothing came back. The server may be an older version, or the link has just dropped."
        if now - self.began > LONGEST and self.waiting is not None and not self.failed:
            self.sent[self.plan[self.at]] -= 1              # out of time with one still in the air: not a loss
            self.waiting = None
        if self.failed or self.at >= len(self.plan) or now - self.began > LONGEST:
            self.done = True
            return
        if self.waiting is None and now >= self.next_at:
            kind = self.plan[self.at]
            self.sent[kind] += 1
            if self.pace:                       # allow twice what this size should need
                self.limit = min(40, 2 * self.pace * air_size(SIZES[kind][1]) + 2)
            self.waiting = now
            self.send(bytes([PROBE, self.mark, self.at, 0]) + os.urandom(SIZES[kind][1] - 4))

    def echo(self, raw, arrived, signal=(None, None)):
        """A returned packet. `arrived` is when the radio handed it over."""
        if len(raw) < 4 or raw[1] != self.mark:
            return
        self.reached = max(self.reached, raw[3])
        if signal[0] is not None or signal[1] is not None:
            self.signal.append(signal)
        if self.waiting is not None and raw[2] == self.at:
            self.times[self.plan[self.at]].append(arrived - self.waiting)
            self.pace = max(self.pace, (arrived - self.waiting) / air_size(SIZES[self.plan[self.at]][1]))
            self.waiting, self.next_at = None, time.time() + 0.15
            self.at += 1

    def report(self):
        """Everything measured, as plain numbers."""
        sent, back = sum(self.sent), sum(map(len, self.times))
        out = {"sent": sent, "back": back, "reached": max(back, min(self.reached, sent)),
               "sizes": [(name, n, len(t), median(t) if t else None) for (name, _), n, t in zip(SIZES, self.sent, self.times)]}
        short, long = self.times[0], self.times[2]
        out["bps"] = None                       # bits per second; None = too fast to tell, or no data
        if len(short) >= 2 and len(long) >= 2:
            extra = median(long) - median(short)
            if extra > 0.03:
                out["bps"] = 2 * 8 * (air_size(SIZES[2][1]) - air_size(SIZES[0][1])) / extra
        for i, key in enumerate(("rssi", "snr")):
            seen = [s[i] for s in self.signal if s[i] is not None]
            out[key] = sum(seen) / len(seen) if seen else None
        out["window"] = None                    # a better batching window than the automatic one
        if short and median(short) > 1.3:
            out["window"] = round(min(3.0, median(short)), 1)
        return out

    def advice(self):
        """The result in sentences."""
        if self.failed:
            return [self.failed]
        r = self.report()
        if not r["back"]:
            return ["No test packet came back at all."]
        out = []
        lost = 1 - r["back"] / r["sent"]
        up, down = r["sent"] - r["reached"], r["reached"] - r["back"]
        out.append(f"{r['back']} of {r['sent']} packets made the round trip ({lost:.0%} lost" +
                   (f": {up} on the way there, {down} on the way back)." if lost else ")."))
        if r["bps"]:
            action = 2 * air_size(20) * 8 / r["bps"]
            out.append(f"Usable speed: about {r['bps']:,.0f} bits per second. One chat line and its reply takes {action:.1f} s of air.")
        elif len(self.times[2]) >= 2:
            out.append("Too fast to measure: this is not a slow radio link.")
        short, long = r["sizes"][0], r["sizes"][2]
        if lost < 0.05:
            out.append("The link is solid.")
        elif long[1] and short[1] and (1 - long[2] / long[1]) - (1 - short[2] / short[1]) >= 0.3:
            out.append("Long packets suffer most: a higher spreading factor, more power or a better antenna spot should help.")
        elif lost < 0.25:
            out.append("Playable: lost packets are resent, at the cost of some extra delay.")
        else:
            out.append("Weak link: move closer, raise the antenna, or use a slower and sturdier radio setting.")
        out.append(f"Try /batch {r['window']} - this link is slower than the automatic window allows for." if r["window"]
                   else "The automatic batching window suits this link.")
        return out


def radios(interfaces):
    """Settings of any RNode this program drives itself (not one shared through rnsd)."""
    out = []
    for i in interfaces:
        if getattr(i, "frequency", None) and getattr(i, "bandwidth", None):
            out.append(f"{i.frequency / 1e6:g} MHz, {i.bandwidth / 1e3:g} kHz, SF{getattr(i, 'sf', '?')}, "
                       f"CR{getattr(i, 'cr', '?')}, {getattr(i, 'txpower', '?')} dBm")
    return out


class SessionLog:
    """A spreadsheet file of how the link behaved. Holds no names, chat, keys or addresses."""
    FIELDS = ["time", "event", "detail", "rssi_dbm", "snr_db", "quality", "rtt_s", "action_delay_s", "window_s",
              "packets_out", "packets_in", "resent", "air_out", "air_in", "people", "shared_channel"]
    EVERY = 10

    def __init__(self, folder):
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, time.strftime("link-%Y%m%d-%H%M%S.csv"))
        self.next_at = 0.0
        self.file = open(self.path, "w", newline="")
        self.rows = csv.DictWriter(self.file, self.FIELDS)
        self.rows.writeheader()

    def write(self, event, detail="", **numbers):
        row = {k: round(v, 3) if isinstance(v, float) else v for k, v in numbers.items() if v is not None}
        self.rows.writerow({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, "detail": detail, **row})
        self.file.flush()

    def due(self):
        if time.time() < self.next_at:
            return False
        self.next_at = time.time() + self.EVERY
        return True

    def close(self):
        self.file.close()

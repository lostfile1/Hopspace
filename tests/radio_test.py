"""Checks that the radio test measures a simulated link correctly: speed, loss and direction."""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import protocol, radio
from protocol import *


class Clock:
    t = 1000.0

    def time(self):
        return Clock.t


protocol.time = radio.time = Clock()


class Link:
    rtt = 0.5


def trial(bps, up, down, seed, answers=True):
    rng, air = random.Random(seed), []
    server = Wire(Link(), 0.1)
    server._send = lambda raw: rng.random() >= down and air.append((Clock.t + air_size(len(raw)) * 8 / bps, "client", raw))
    test = radio.RadioTest(lambda raw: rng.random() >= up and air.append((Clock.t + air_size(len(raw)) * 8 / bps, "server", raw)), 0.5)
    while not test.done:
        Clock.t += 0.01
        test.step()
        for p in [p for p in air if p[0] <= Clock.t]:
            air.remove(p)
            if p[1] == "client":
                test.echo(p[2], p[0], (-90.0, 5.0))
            elif answers:
                server.receive(p[2])
    return test


failed = False
for bps in (290, 540, 3100, 12500):
    t = trial(bps, 0, 0, 1)
    r = t.report()
    good = abs(r["bps"] / bps - 1) < 0.1 and r["back"] == r["sent"] >= 8
    failed |= not good
    print(f"{bps} bit/s link: measured {r['bps']:.0f}, took {Clock.t - t.began:.0f} s, window {r['window']}", "ok" if good else "WRONG")
runs = [trial(12500, 0.2, 0.0, s) for s in range(40)]
up = sum(t.report()["sent"] - t.report()["reached"] for t in runs)
down = sum(t.report()["reached"] - t.report()["back"] for t in runs)
sent = sum(t.report()["sent"] for t in runs)
good = 0.15 < up / sent < 0.25 and down == 0
failed |= not good
print(f"20% lost on the way there: measured {up / sent:.0%} there, {down / sent:.0%} back", "ok" if good else "WRONG")
t = trial(12500, 0, 0, 1, answers=False)
failed |= not t.failed
print("a server that does not answer:", t.advice()[0])
sys.exit(failed)

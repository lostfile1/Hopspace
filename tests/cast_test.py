"""Checks room-wide delivery on a simulated radio: every listener must end up with every
message, once and in order, whatever the loss, and at far fewer packets than one by one."""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import protocol
from protocol import *


class Clock:
    t = 1000.0

    def time(self):
        return Clock.t


protocol.time = Clock()


def trial(listeners, loss, messages, seed, start=0):
    rng = random.Random(seed)
    air = []                                    # (arrival time, listener, packet)

    def send(raw):
        for i in range(listeners):
            if rng.random() >= loss:
                air.append((Clock.t + 0.02 + rng.random() * 0.2, i, bytes(raw)))

    c = Caster(1, send=send)
    c.seq = start
    ears = [Ear(1, c.id, c.key) for _ in range(listeners)]
    got = [[] for _ in ears]
    for e, g in zip(ears, got):
        g += e.start(start)
    sent = extra = 0
    for step in range(60000):
        Clock.t += 0.02
        if sent < messages and rng.random() < 0.15:
            c.add(frame(S_CHAT, sent.to_bytes(3, "big")))
            sent += 1
        c.pump(0.15)
        due, air[:] = [p for p in air if p[0] <= Clock.t], [p for p in air if p[0] > Clock.t]
        for _, i, raw in sorted(due):
            got[i] += ears[i].take(raw)
        for i, e in enumerate(ears):
            gap = e.missing(2)
            if gap:                             # requests travel over the reliable link
                first, n = gap
                for q in [(first + k) & 0xFFFF for k in range(n)]:
                    extra += 1
                    got[i] += e.take(q.to_bytes(2, "big") + c.history[q])
        if sent == messages and step % 500 == 0:
            for e in ears:                      # the server's occasional "you should be at N" on each link
                e._know(c.seq)
        if sent == messages and not c.queue and not c.tails and not air and all(e.expected == c.seq for e in ears):
            break
    want = [i.to_bytes(3, "big") for i in range(messages)]
    ok = [[p for data in g for _, p in unpack(data)] == want for g in got]
    return ok, c.packets, extra


failed = False
for loss in (0, 0.1, 0.3):
    runs = [trial(6, loss, 300, s) for s in range(5)]
    missed = sum(not o for ok, _, _ in runs for o in ok)
    failed |= missed > 0
    print(f"loss {loss:.0%}: {30 - missed}/30 listeners got all 300 messages in order | "
          f"{runs[0][1]} shared packets + {runs[0][2]} repeats (one by one: about {runs[0][1] * 6})")
ok, _, _ = trial(3, 0.1, 400, 9, start=65400)
failed |= not all(ok)
print("numbers wrapping past 65535:", all(ok))
e = Ear(1, b"abcd", os.urandom(32))
print("a packet made with another key is ignored:", e.decrypt(Caster(1, send=lambda r: None).token.encrypt(b"xxxx")) is None)
sys.exit(failed)

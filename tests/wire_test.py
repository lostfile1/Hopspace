import sys, random
sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__file__), ".."))
import protocol
from protocol import *
class Clock:
    t=1000.0
    def time(self): return Clock.t
protocol.time = Clock()
class FakeLink:
    rtt=0.05
    def __init__(self): self.down=False
    def teardown(self): self.down=True
def trial(loss, dup, reorder, n, seed):
    rng=random.Random(seed)
    la, lb = FakeLink(), FakeLink()
    a, b = Wire(la, 0.05), Wire(lb, 0.05)
    air=[[],[]]   # packets in flight: (deliver_at, raw)
    def mk(idx):
        def send(raw):
            w=(a,b)[idx]; w.packets+=1; w.air+=air_size(len(raw))
            if rng.random()<loss: return
            delay=0.025+(rng.random()*0.3 if rng.random()<reorder else 0)
            air[idx].append((Clock.t+delay, bytes(raw)))
            if rng.random()<dup: air[idx].append((Clock.t+delay+0.01, bytes(raw)))
        return send
    a._send, b._send = mk(0), mk(1)
    got=[[],[]]; sent=[0,0]
    steps=0
    while steps < 400000:
        steps+=1; Clock.t+=0.01
        for idx,(w,other) in enumerate(((a,b),(b,a))):
            # traffic: a sends a lot, b sends rarely (so b mostly has to ack on its own)
            if sent[idx] < n[idx] and rng.random() < (0.3 if idx==0 else 0.03):
                w.add(frame(C_CHAT, sent[idx].to_bytes(2,"big"))); sent[idx]+=1
            w.pump()
            due=[p for p in air[idx] if p[0]<=Clock.t]; air[idx]=[p for p in air[idx] if p[0]>Clock.t]
            for _,raw in due:
                for payload in other.receive(raw):
                    for op,p in unpack(payload): got[1-idx].append(int.from_bytes(p,"big"))
        if la.down or lb.down: break
        if sent==n and len(got[1])==n[0] and len(got[0])==n[1] and not a.flying and not b.flying and not a.queue and not b.queue: break
    ok = got[1]==list(range(n[0])) and got[0]==list(range(n[1]))
    return ok, la.down or lb.down, a.packets, b.packets, a.resent, b.resent, round(Clock.t-1000)
for loss,dup,reo in ((0,0,0),(0.1,0.05,0.2),(0.2,0.1,0.3),(0.3,0.1,0.3)):
    res=[trial(loss,dup,reo,[400,40],s) for s in range(6)]
    print(f"loss {loss:.0%} dup {dup:.0%} reorder {reo:.0%}: all in order, exactly once: {all(r[0] for r in res)} | links dropped: {sum(r[1] for r in res)}/6 | A sent {res[0][2]} pkts ({res[0][4]} resends), B sent {res[0][3]} pkts ({res[0][5]} resends) for 400+40 messages")
# sequence wrap: more than 256 packets each way
print("wrap:", trial(0.1,0.05,0.2,[3000,3000],9)[:2])

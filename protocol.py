"""Hopspace wire protocol - shared by server and client.

Designed for LoRa: every message is a few bytes. A packet is a sequence of
frames, each  [length:1][opcode:1][payload...]  so several small messages can
share one radio packet. Packets travel over a Reticulum Channel, which resends
anything the radio loses and keeps messages in order.

Nobody ever sends positions per frame: a walk is one 3-byte message and every
client runs the same pathfinder locally.
"""
from collections import deque
import RNS

APP_NAME = "hopspace"
ASPECT = "world"

MAX_PACKET = 380        # stays under the Reticulum link/channel MDU
MAX_NAME = 12           # bytes
MAX_CHAT = 120          # bytes
STEP_TIME = 0.45        # seconds per tile walked
MAX_ITEMS = 120         # furniture items per room
MAX_OWNED = 3           # rooms one person can make
MIN_SIZE, MAX_SIZE = 4, 14
MAX_DOORS = 8
MAX_PORTALS = 2         # doors to other worlds, per room
NO_ROOM = 255           # door target meaning "remove this door"
NTRACKS = 4             # jukebox tunes (0 = off)

# client -> server
(C_HELLO, C_WALK, C_CHAT, C_GOTO, C_PLACE, C_PICKUP, C_CREATE, C_DELETE, C_WALL, C_DOOR,
 C_LIST, C_STYLE, C_PORTAL, C_PAINT, C_ROTATE, C_LOOK, C_EMOTE, C_JUKE, C_GAME, C_CMD,
 C_FRIENDS) = range(1, 22)
# server -> client
(S_WELCOME, S_ROOM, S_JOIN, S_LEAVE, S_WALK, S_CHAT, S_FURNI, S_UNFURNI, S_ROOMLIST, S_NOTICE,
 S_WALL, S_DOOR, S_STYLE, S_PORTAL, S_PAINT, S_ROTATE, S_LOOK, S_EMOTE, S_JUKE, S_GAME,
 S_WHISPER, S_FRIENDS) = range(0x81, 0x97)

E_NONE, E_WAVE, E_DANCE, E_JUMP = 0, 1, 2, 3

# furniture: id -> (name, solid, sit, surface, small)
#   surface: a small item can be stacked on top      small: can sit on a surface
FURNI = {
    0: ("chair", False, True, False, False),
    1: ("table", True, False, True, False),
    2: ("plant", True, False, False, True),
    3: ("lamp", True, False, False, True),
    4: ("rug", False, False, False, False),
    5: ("sofa", False, True, False, False),
    6: ("jukebox", True, False, False, False),
    7: ("bed", False, True, False, False),
    8: ("bookshelf", True, False, False, False),
    9: ("tv", True, False, False, True),
    10: ("crate", True, False, True, False),
    11: ("stool", False, True, False, False),
    12: ("counter", True, False, True, False),
    13: ("game table", True, False, False, False),
    14: ("arcade", True, False, False, False),
    15: ("candle", True, False, False, True),
    16: ("flowers", True, False, False, True),
}
F_JUKEBOX, F_GAME = 6, 13


def item(ftype, rot=0):
    return (ftype & 31) | ((rot & 3) << 5)


def itype(b):
    return b & 31


def irot(b):
    return (b >> 5) & 3


def tile(x, y):
    return (y << 4) | x


def untile(t):
    return t & 15, t >> 4


def frame(op, payload=b""):
    assert len(payload) < 255
    return bytes([len(payload) + 1, op]) + payload


def unpack(data):
    """Yield (opcode, payload) for each frame; ignores a damaged tail."""
    i = 0
    while i + 1 < len(data):
        n = data[i]
        if n < 1 or i + 1 + n > len(data):
            return
        yield data[i + 1], data[i + 2:i + 1 + n]
        i += 1 + n


def clean_text(raw, limit):
    s = raw.decode("utf-8", "ignore") if isinstance(raw, (bytes, bytearray)) else raw
    s = "".join(c for c in s if c.isprintable()).strip()
    return s.encode("utf-8")[:limit].decode("utf-8", "ignore")


class Msg(RNS.MessageBase):
    """One reliable channel message carrying a batch of frames."""
    MSGTYPE = 0x0101

    def __init__(self, data=b""):
        self.data = data

    def pack(self):
        return self.data

    def unpack(self, raw):
        self.data = raw


class Outbox:
    """Queue of frames sent over a reliable Reticulum channel, batched per packet."""

    def __init__(self, link):
        self.channel = link.get_channel()
        self.channel.register_message_type(Msg)
        self.queue = []
        self.sent = 0

    def add(self, f, replace=None):
        if replace:                       # drop a queued frame this one supersedes
            self.queue = [q for q in self.queue if not replace(q)]
        self.queue.append(f)

    def pump(self):
        try:
            while self.queue and self.channel.is_ready_to_send():
                data = b""
                while self.queue and len(data) + len(self.queue[0]) <= MAX_PACKET:
                    data += self.queue.pop(0)
                self.channel.send(Msg(data))
                self.sent += len(data)
        except Exception as e:            # link went away mid-send
            RNS.log(f"channel send failed: {e}", RNS.LOG_DEBUG)


class Room:
    """Room geometry + contents. Used identically on both sides."""

    def __init__(self, rid, w, h, walls=(), doors=None, name=""):
        self.id, self.w, self.h, self.name = rid, w, h, name
        self.walls = set(walls)          # blocked tiles (x, y)
        self.doors = dict(doors or {})   # (x, y) -> target room id
        self.portals = {}                # (x, y) -> (world address bytes, room name)
        self.furni = {}                  # (x, y) -> [item byte, ...] bottom first
        self.paint = {}                  # (x, y) -> floor colour 1-8
        self.style = 0                   # floor colour (bits 0-2) | wall colour (bits 3-5)
        self.track = 0                   # jukebox tune, 0 = off

    # --- geometry -------------------------------------------------------
    def inside(self, x, y):
        return 0 <= x < self.w and 0 <= y < self.h

    def base(self, pos):
        items = self.furni.get(pos)
        return itype(items[0]) if items else None

    def walkable(self, x, y):
        if not self.inside(x, y) or (x, y) in self.walls:
            return False
        b = self.base((x, y))
        return b is None or not FURNI[b][1]

    def seat(self, pos):
        b = self.base(pos)
        return b is not None and FURNI[b][2]

    def can_stack(self, pos, ftype):
        items = self.furni.get(pos)
        return bool(items) and len(items) == 1 and FURNI[itype(items[0])][3] and FURNI[ftype][4]

    def count_items(self):
        return sum(len(v) for v in self.furni.values())

    def has(self, ftype):
        return any(itype(i) == ftype for v in self.furni.values() for i in v)

    def find_path(self, start, goal):
        """Deterministic 8-way BFS. Returns list of tiles after start, or None."""
        if start == goal or not self.walkable(*goal):
            return None
        prev = {start: None}
        q = deque([start])
        while q:
            cur = q.popleft()
            if cur == goal:
                path = []
                while cur != start:
                    path.append(cur)
                    cur = prev[cur]
                return path[::-1]
            x, y = cur
            for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1), (1, 1), (-1, 1), (-1, -1), (1, -1)):
                n = (x + dx, y + dy)
                if n in prev or not self.walkable(*n):
                    continue
                if dx and dy and not (self.walkable(x + dx, y) and self.walkable(x, y + dy)):
                    continue  # no cutting corners
                prev[n] = cur
                q.append(n)
        return None

    # --- wire format ----------------------------------------------------
    def encode(self, flags=0):
        mask = bytearray((self.w * self.h + 7) // 8)
        for (x, y) in self.walls:
            i = y * self.w + x
            mask[i >> 3] |= 1 << (i & 7)
        doors = b"".join(bytes([tile(x, y), r]) for (x, y), r in sorted(self.doors.items()))
        return (bytes([self.style, self.track, flags, self.id, self.w, self.h]) + bytes(mask)
                + bytes([len(self.doors)]) + doors + self.name.encode()[:16])

    @classmethod
    def decode(cls, p):
        style, track, flags, rid, w, h = p[:6]
        n = (w * h + 7) // 8
        mask = p[6:6 + n]
        walls = {(i % w, i // w) for i in range(w * h) if mask[i >> 3] & (1 << (i & 7))}
        nd = p[6 + n]
        doors, o = {}, 7 + n
        for _ in range(nd):
            doors[untile(p[o])] = p[o + 1]
            o += 2
        room = cls(rid, w, h, walls, doors, p[o:].decode("utf-8", "ignore"))
        room.style, room.track = style, track
        return room, flags

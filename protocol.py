"""Hopspace wire protocol - shared by server and client.

Designed for LoRa: every message is a few bytes. A packet is a sequence of
frames, each  [length:1][opcode:1][payload...]  so several small messages can
share one radio packet. Packets travel over a Reticulum Channel, which resends
anything the radio loses and keeps messages in order.

Nobody ever sends positions per frame: a walk is one 3-byte message and every
client runs the same pathfinder locally.
"""
import random, time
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
NTRACKS = 10            # jukebox tunes (0 = off)
QUIET_AT = 8            # people in a room before movement updates are slowed
QUIET_GAP = 8.0         # seconds between movement updates per person in a quiet room

# client -> server
(C_HELLO, C_WALK, C_CHAT, C_GOTO, C_PLACE, C_PICKUP, C_CREATE, C_DELETE, C_WALL, C_DOOR,
 C_LIST, C_STYLE, C_PORTAL, C_PAINT, C_ROTATE, C_LOOK, C_EMOTE, C_JUKE, C_GAME, C_CMD,
 C_FRIENDS, C_CACHE) = range(1, 23)
# server -> client
(S_WELCOME, S_ROOM, S_JOIN, S_LEAVE, S_WALK, S_CHAT, S_FURNI, S_UNFURNI, S_ROOMLIST, S_NOTICE,
 S_WALL, S_DOOR, S_STYLE, S_PORTAL, S_PAINT, S_ROTATE, S_LOOK, S_EMOTE, S_JUKE, S_GAME,
 S_WHISPER, S_FRIENDS, S_SAME, S_LOCK, S_QUIET) = range(0x81, 0x9A)
# live messages that change a room's contents: each one moves its version on by exactly one,
# on the server and on every client in the room, so a cached copy can be checked with 2 bytes
BUMPS = {S_FURNI, S_UNFURNI, S_ROTATE, S_PAINT, S_STYLE, S_WALL, S_DOOR, S_PORTAL, S_JUKE, S_LOCK}

# chat lines sent as a single byte
PHRASES = ["hello", "hi", "hey", "bye", "brb", "back", "lol", "haha", "ok", "yes", "no", "thanks",
           "sorry", "nice", "cool", "wow", "gg", "wb", "afk", "what?", "welcome!", "see you",
           "good morning", "good night", "follow me", "come here", ":)", ":(", "o/", "?", "!"]

# mini-games on a game table: id -> (name, cells on the wire, bits per cell)
G_TTT, G_FOUR, G_CHECKERS, G_SHIPS = range(4)
GAMES = {G_TTT: ("tic-tac-toe", 9, 2), G_FOUR: ("four in a row", 42, 2),
         G_CHECKERS: ("checkers", 32, 3), G_SHIPS: ("ships", 72, 2)}
GAME_QUERY, GAME_NEW = 255, 254
DARK = [i for i in range(64) if (i // 8 + i % 8) % 2]     # the 32 squares checkers is played on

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
    17: ("fridge", True, False, False, False),
    18: ("piano", True, False, False, False),
    19: ("fish tank", True, False, False, True),
    20: ("fireplace", True, False, False, False),
    21: ("bench", False, True, False, False),
    22: ("beanbag", False, True, False, False),
    23: ("desk", True, False, True, False),
    24: ("computer", True, False, False, True),
    25: ("fence", True, False, False, False),
    26: ("tree", True, False, False, False),
    27: ("fountain", True, False, False, False),
    28: ("statue", True, False, False, False),
    29: ("radio", True, False, False, True),
    30: ("teddy", True, False, False, True),
    31: ("disco tile", False, False, False, False),
    32: ("wardrobe", True, False, False, False),
    33: ("sink", True, False, False, False),
    34: ("stove", True, False, False, False),
    35: ("bathtub", False, True, False, False),
    36: ("toilet", False, True, False, False),
    37: ("mirror", True, False, False, False),
    38: ("easel", True, False, False, False),
    39: ("drum kit", True, False, False, False),
    40: ("speaker", True, False, False, False),
    41: ("neon sign", True, False, False, False),
    42: ("vending machine", True, False, False, False),
    43: ("pool table", True, False, False, False),
    44: ("bush", True, False, False, False),
    45: ("street lamp", True, False, False, False),
    46: ("campfire", True, False, False, False),
    47: ("christmas tree", True, False, False, False),
    48: ("gift", True, False, False, True),
    49: ("globe", True, False, False, True),
}
FLAT = (4, 31)          # drawn as part of the floor

# ready-made rooms: both sides know them, so a fresh one is described by its number alone
#   name -> (w, h, style, walls, [(x, y, type, rot)...], [(x, y, colour)...])
TEMPLATES = {
    1: ("cafe", 9, 8, 3 | (4 << 3), [],
        [(1, 0, 12, 0), (2, 0, 12, 0), (3, 0, 12, 0), (2, 0, 16, 0), (4, 0, 17, 0), (7, 0, 6, 0),
         (2, 3, 1, 0), (2, 2, 0, 0), (1, 3, 0, 1), (3, 3, 0, 3), (2, 3, 15, 0),
         (6, 3, 1, 0), (6, 2, 0, 0), (5, 3, 0, 1), (7, 3, 0, 3),
         (2, 6, 1, 0), (1, 6, 11, 0), (3, 6, 11, 0), (6, 6, 5, 0), (7, 6, 5, 0), (8, 7, 2, 0)],
        [(x, 1, 4) for x in range(1, 5)]),
    2: ("lounge", 8, 8, 1 | (5 << 3), [],
        [(1, 0, 8, 0), (2, 0, 8, 0), (4, 0, 20, 0), (6, 0, 3, 0), (3, 2, 5, 0), (4, 2, 5, 0), (5, 2, 5, 0),
         (4, 4, 1, 0), (4, 4, 16, 0), (2, 4, 22, 0), (6, 4, 22, 0), (3, 3, 4, 1), (4, 3, 4, 1), (5, 3, 4, 1),
         (7, 7, 26, 0), (1, 7, 9, 1), (6, 6, 13, 0)],
        []),
    3: ("arcade", 9, 7, 4 | (7 << 3), [],
        [(1, 0, 14, 0), (2, 0, 14, 0), (3, 0, 14, 0), (5, 0, 14, 0), (6, 0, 14, 0), (8, 0, 6, 0),
         (2, 3, 31, 0), (3, 3, 31, 0), (2, 4, 31, 0), (3, 4, 31, 0), (6, 3, 13, 0), (6, 5, 13, 0),
         (5, 3, 11, 0), (7, 3, 11, 0), (5, 5, 11, 0), (7, 5, 11, 0), (8, 6, 3, 0)],
        []),
    4: ("garden", 10, 9, 2 | (2 << 3), [],
        [(1, 0, 26, 0), (4, 0, 26, 0), (8, 0, 26, 0), (9, 4, 26, 0), (5, 4, 27, 0),
         (3, 2, 21, 0), (7, 2, 21, 0), (3, 6, 21, 2), (7, 6, 21, 2), (2, 4, 16, 0), (8, 6, 16, 0),
         (1, 8, 25, 0), (2, 8, 25, 0), (8, 8, 25, 0), (9, 8, 25, 0), (9, 0, 28, 0)],
        [(x, 4, 1) for x in range(1, 5)] + [(5, y, 1) for y in (2, 3, 5, 6, 7)]),
    5: ("bedroom", 7, 7, 5 | (6 << 3), [],
        [(1, 0, 7, 0), (2, 0, 10, 0), (2, 0, 3, 0), (4, 0, 8, 0), (5, 0, 23, 0), (5, 0, 24, 0), (5, 1, 0, 0),
         (6, 3, 22, 0), (3, 3, 4, 3), (4, 3, 4, 3), (3, 4, 4, 3), (4, 4, 4, 3), (1, 6, 30, 0), (6, 6, 2, 0), (1, 1, 29, 0)],
        []),
}


def template_id(name):
    return next((t for t, v in TEMPLATES.items() if v[0] == name.strip().lower()), 0)


def packbits(values, bits):
    n = 0
    for i, v in enumerate(values):
        n |= v << (bits * i)
    return n.to_bytes((len(values) * bits + 7) // 8, "little")


def unpackbits(data, bits, count):
    n = int.from_bytes(data, "little")
    return [(n >> (bits * i)) & ((1 << bits) - 1) for i in range(count)]

F_JUKEBOX, F_GAME = 6, 13


def item(ftype, rot=0):
    return (ftype & 63) | ((rot & 3) << 6)       # one byte: 64 kinds, 4 directions


def itype(b):
    return b & 63


def irot(b):
    return (b >> 6) & 3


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


ACK_AIR = 115           # bytes on the air for the acknowledgement Reticulum sends back per packet


def air_size(n):
    """Bytes on the air for one packet carrying n bytes of ours: Reticulum's header, the link
    encryption (which pads to 16-byte blocks) and the channel envelope all ride along."""
    return 67 + 16 * ((n + 6) // 16 + 1)


def category(op, loading=False):
    """Which line of the traffic breakdown a message belongs on (see CATEGORIES)."""
    if op in (C_WALK, S_WALK):
        return 0
    if op in (C_CHAT, S_CHAT, S_WHISPER, S_NOTICE, C_CMD):
        return 1
    if op in (S_ROOM, S_SAME, C_GOTO) or (loading and op in (S_FURNI, S_PAINT, S_PORTAL, S_JOIN)):
        return 3
    if op in (C_PLACE, C_PICKUP, C_CREATE, C_DELETE, C_WALL, C_DOOR, C_STYLE, C_PORTAL, C_PAINT, C_ROTATE) \
            or (op in BUMPS and op != S_JUKE):
        return 2
    if op in (S_JOIN, S_LEAVE):
        return 4
    if op in (S_ROOMLIST, C_LIST, S_FRIENDS, C_FRIENDS):
        return 5
    if op in (C_GAME, S_GAME):
        return 6
    if op in (C_HELLO, C_CACHE, S_WELCOME):
        return 8
    return 7


CATEGORIES = ["movement", "chat and commands", "building", "entering rooms", "people coming and going",
              "room and friend lists", "games", "avatars and music", "connecting"]


class Outbox:
    """Queue of frames sent over a reliable Reticulum channel.

    Every packet costs at least 83 bytes on the air plus a 115-byte acknowledgement, however
    little it carries, so small messages are held for a short batching window and sent
    together. The window follows the link: about 0.15 s on a fast link, up to 1 s over LoRa."""

    def __init__(self, link, window=None):
        self.link = link
        self.channel = link.get_channel()
        self.channel.register_message_type(Msg)
        self.queue = []
        self.fixed = window         # None = follow the link's round-trip time
        self.first_at = 0.0         # when the oldest waiting frame was queued
        self.sent = self.packets = self.air = 0

    def window(self):
        if self.fixed is not None:
            return self.fixed
        return min(1.0, 0.15 + (self.link.rtt or 0))

    def add(self, f, replace=None):
        if replace:                       # drop a queued frame this one supersedes
            self.queue = [q for q in self.queue if not replace(q)]
        if not self.queue:
            self.first_at = time.time()
        self.queue.append(f)

    def pump(self):
        if not self.queue:
            return
        if time.time() - self.first_at < self.window() and sum(map(len, self.queue)) < MAX_PACKET:
            return                        # still inside the batching window
        try:
            while self.queue and self.channel.is_ready_to_send():
                data = b""
                while self.queue and len(data) + len(self.queue[0]) <= MAX_PACKET:
                    data += self.queue.pop(0)
                self.channel.send(Msg(data))
                self.sent += len(data)
                self.packets += 1
                self.air += air_size(len(data))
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
        self.locked = False
        self.version = random.randrange(65536)   # moves on by one with every change

    def bump(self):
        self.version = (self.version + 1) % 65536

    def fill(self, tid):
        """Put a template's furniture and paint in place."""
        _, _, _, _, _, items, paint = TEMPLATES[tid]
        self.furni, self.paint = {}, {(x, y): c for x, y, c in paint}
        for x, y, t, rot in items:
            self.furni.setdefault((x, y), []).append(item(t, rot))

    # --- saved copies (the client's room cache) ---------------------------
    def dump(self):
        return dict(w=self.w, h=self.h, name=self.name, style=self.style, track=self.track,
                    locked=self.locked, walls=sorted(self.walls),
                    doors=[[x, y, t] for (x, y), t in self.doors.items()],
                    portals=[[x, y, a.hex(), n] for (x, y), (a, n) in self.portals.items()],
                    furni=[[x, y, v] for (x, y), v in self.furni.items()],
                    paint=[[x, y, c] for (x, y), c in self.paint.items()])

    @classmethod
    def load(cls, rid, d):
        r = cls(rid, d["w"], d["h"], {tuple(w) for w in d["walls"]},
                {(x, y): t for x, y, t in d["doors"]}, d["name"])
        r.style, r.track, r.locked = d["style"], d["track"], d["locked"]
        r.portals = {(x, y): (bytes.fromhex(a), n) for x, y, a, n in d["portals"]}
        r.furni = {(x, y): list(v) for x, y, v in d["furni"]}
        r.paint = {(x, y): c for x, y, c in d["paint"]}
        return r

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
        return (bytes([self.style, self.track, flags, self.version >> 8, self.version & 255,
                       self.id, self.w, self.h]) + bytes(mask)
                + bytes([len(self.doors)]) + doors + self.name.encode()[:16])

    @classmethod
    def decode(cls, p):
        """Returns (room, flags). flags: bit 0 locked, bits 1-3 untouched template, bit 4 quiet."""
        style, track, flags, vh, vl, rid, w, h = p[:8]
        n = (w * h + 7) // 8
        mask = p[8:8 + n]
        walls = {(i % w, i // w) for i in range(w * h) if mask[i >> 3] & (1 << (i & 7))}
        nd = p[8 + n]
        doors, o = {}, 9 + n
        for _ in range(nd):
            doors[untile(p[o])] = p[o + 1]
            o += 2
        room = cls(rid, w, h, walls, doors, p[o:].decode("utf-8", "ignore"))
        room.style, room.track, room.locked, room.version = style, track, bool(flags & 1), (vh << 8) | vl
        if (flags >> 1) & 7 in TEMPLATES:
            room.fill((flags >> 1) & 7)
        return room, flags

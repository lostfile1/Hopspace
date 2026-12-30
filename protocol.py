"""Hopspace wire protocol - shared by server and client.

Designed for LoRa: every message is a few bytes. A packet is a sequence of
frames, each  [length:1][opcode:1][payload...]  so several small messages can
share one radio packet. The Wire class resends anything the radio loses and keeps
messages in order; Caster and Ear do the same for packets sent once to a whole room.

Nobody ever sends positions per frame: a walk is one 3-byte message and every
client runs the same pathfinder locally.
"""
import os, random, time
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
CUSTOM_TRACK = NTRACKS + 1           # the room's own melody
TUNE_LEN = 16                        # notes in it: 0 = rest, else semitone + 24 (A4 = 24)
TUNE_STEPS = [0.10, 0.14, 0.18, 0.24, 0.32]      # seconds per note
MAX_MAIL, MAX_WAITING = 140, 20      # bytes in a letter, letters kept waiting per person
CAST_AT = 3             # people in a room before its messages are sent once for everybody
MAX_CAST = 240          # bytes of frames in one room-wide packet
QUIET_AT = 8            # people in a room before movement updates are slowed
QUIET_GAP = 8.0         # seconds between movement updates per person in a quiet room

# client -> server
(C_HELLO, C_WALK, C_CHAT, C_GOTO, C_PLACE, C_PICKUP, C_CREATE, C_DELETE, C_WALL, C_DOOR,
 C_LIST, C_STYLE, C_PORTAL, C_PAINT, C_ROTATE, C_LOOK, C_EMOTE, C_JUKE, C_GAME, C_CMD,
 C_FRIENDS, C_CACHE, C_SIGN, C_BOARD, C_MAIL, C_SWITCH, C_POSTER, C_TUNE, C_BULK, C_HEAR) = range(1, 31)
# server -> client
(S_WELCOME, S_ROOM, S_JOIN, S_LEAVE, S_WALK, S_CHAT, S_FURNI, S_UNFURNI, S_ROOMLIST, S_NOTICE,
 S_WALL, S_DOOR, S_STYLE, S_PORTAL, S_PAINT, S_ROTATE, S_LOOK, S_EMOTE, S_JUKE, S_GAME,
 S_WHISPER, S_FRIENDS, S_SAME, S_LOCK, S_QUIET, S_SIGN, S_NOTE, S_MAIL, S_SWITCH, S_POSTER, S_TUNE,
 S_BULK, S_CAST, S_HEARD, S_SEQ, S_RECAST) = range(0x81, 0xA5)
# live messages that change a room's contents: each one moves its version on by exactly one,
# on the server and on every client in the room, so a cached copy can be checked with 2 bytes
BUMPS = {S_FURNI, S_UNFURNI, S_ROTATE, S_PAINT, S_STYLE, S_WALL, S_DOOR, S_PORTAL, S_JUKE, S_LOCK, S_SIGN,
         S_SWITCH, S_POSTER, S_TUNE}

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
# quick reactions shown over your head: emote numbers 4 and up
REACTIONS = ["heart", "laugh", "yes", "wow", "sad", "what", "clap", "zzz"]
E_REACT = 4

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
    50: ("sign", True, False, False, True),
    51: ("notice board", True, False, False, False),
    52: ("guest book", True, False, False, True),
    53: ("poster", False, False, False, False),
    54: ("cat basket", False, False, False, False),
    55: ("dog basket", False, False, False, False),
}
F_POSTER, F_CAT, F_DOG = 53, 54, 55
MAX_POSTERS = 12                        # 8x8 pictures per room, 10 bytes each on the air
SWITCHABLE = {3, 9, 14, 15, 19, 20, 24, 27, 29, 41, 42, 45, 46, 47}      # things a click turns on and off
F_SIGN = 50
F_NOTES = (51, 52)      # things people can leave notes on
MAX_SIGNS, MAX_SIGN = 20, 48            # signs per room, bytes of text on one
MAX_NOTES, MAX_NOTE = 12, 80            # notes kept per board, bytes in one
NOTES_SAME = 255                        # "your saved copy of this board is current"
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


def air_size(n):
    """Bytes on the air for one link packet carrying n bytes of ours: Reticulum's 19-byte
    header plus the link encryption (a 16-byte IV, 16-byte blocks, a 32-byte signature)."""
    return 67 + 16 * (n // 16 + 1)


def category(op, loading=False):
    """Which line of the traffic breakdown a message belongs on (see CATEGORIES)."""
    if op in (C_WALK, S_WALK):
        return 0
    if op in (C_CHAT, S_CHAT, S_WHISPER, S_NOTICE, C_CMD, C_BOARD, S_NOTE, C_MAIL, S_MAIL):
        return 1
    if op in (S_CAST, S_HEARD, S_SEQ, S_RECAST, C_HEAR):
        return 9
    if op in (S_ROOM, S_SAME, C_GOTO) or (loading and (op in BUMPS or op == S_JOIN)):
        return 3
    if op in (C_PLACE, C_PICKUP, C_CREATE, C_DELETE, C_WALL, C_DOOR, C_STYLE, C_PORTAL, C_PAINT, C_ROTATE, C_SIGN,
              C_SWITCH, C_POSTER, C_TUNE, C_BULK, S_BULK) \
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
              "room and friend lists", "games", "avatars and music", "connecting", "keeping rooms in step"]


PROBE, ECHO = 2, 3      # first byte of a radio test packet and of the server's copy sent back


class Wire:
    """Reliable, ordered delivery of frames over a Reticulum link, built to be cheap on LoRa.

    Reticulum's own reliable channel answers every packet with a 115-byte proof. This sends
    plain link packets instead and acknowledges them itself: each data packet carries a
    sequence number and "I have everything before N" (2 bytes), so in a two-way exchange the
    acknowledgements ride along for free. When there is nothing to send back, one small
    packet acknowledges everything received so far.

    Packet layout:  data: [0][seq][ack] + frames      bare acknowledgement: [1][ack]
    Radio test:     [2][run][number][0] + padding, returned as [3][run][number][how many so far]

    Every packet costs at least 83 bytes on the air however little it carries, so small
    messages are also held for a short batching window and sent together. The window follows
    the link: about 0.15 s on a fast link, up to 1 s over LoRa.

    Not thread-safe by design: add(), pump() and receive() are all called from one thread."""

    UNACKED = 4             # data packets allowed in flight
    TRIES = 8               # resends before the link is given up on

    def __init__(self, link, window=None):
        self.link = link
        self.queue = []
        self.fixed = window         # None = follow the link's round-trip time
        self.first_at = 0.0         # when the oldest waiting frame was queued
        self.next_seq = 0
        self.flying = {}            # seq -> [payload, time sent, resends so far]
        self.expected = 0           # next sequence number we want from the other side
        self.ahead = {}             # packets that arrived early, waiting for a gap to fill
        self.owe_ack = None         # since when we have owed an acknowledgement
        self.sent = self.packets = self.air = self.resent = 0
        self.rx_packets = self.rx_air = 0
        self.probe_run, self.probes, self.probe_log = None, 0, []

    def window(self):
        if self.fixed is not None:
            return self.fixed
        return min(1.0, 0.15 + (self.link.rtt or 0))

    def ack_delay(self):
        """How long to wait for something to send back before acknowledging on its own."""
        return 2 * self.window() + 0.2

    def resend_after(self, tries):
        return (3 * (self.link.rtt or 0) + self.ack_delay() + self.window() + 0.5) * 1.5 ** tries

    def add(self, f, replace=None):
        if replace:                       # drop a queued frame this one supersedes
            self.queue = [q for q in self.queue if not replace(q)]
        if not self.queue:
            self.first_at = time.time()
        self.queue.append(f)

    def _send(self, raw):
        try:
            RNS.Packet(self.link, raw, create_receipt=False).send()
        except Exception as e:            # link went away mid-send
            RNS.log(f"send failed: {e}", RNS.LOG_DEBUG)
        self.packets += 1
        self.air += air_size(len(raw))

    def pump(self):
        now = time.time()
        for seq, (payload, at, tries) in list(self.flying.items()):
            if now - at >= self.resend_after(tries):
                if tries >= self.TRIES:
                    self.flying.clear()
                    return self.link.teardown()          # nothing is getting through
                self.flying[seq] = [payload, now, tries + 1]
                self.resent += 1
                self._send(bytes([0, seq, self.expected]) + payload)
                self.owe_ack = None
        if self.queue and (now - self.first_at >= self.window() or sum(map(len, self.queue)) >= MAX_PACKET):
            while self.queue and len(self.flying) < self.UNACKED:
                data = b""
                while self.queue and len(data) + len(self.queue[0]) <= MAX_PACKET:
                    data += self.queue.pop(0)
                seq, self.next_seq = self.next_seq, (self.next_seq + 1) % 256
                self.flying[seq] = [data, now, 0]
                self.sent += len(data)
                self._send(bytes([0, seq, self.expected]) + data)
                self.owe_ack = None                      # the data packet carried it
        if self.owe_ack is not None and now - self.owe_ack >= self.ack_delay():
            self._send(bytes([1, self.expected]))
            self.owe_ack = None

    def _acked(self, ack):
        for seq in list(self.flying):
            if (ack - seq - 1) % 256 < 127:              # everything before `ack` has arrived
                del self.flying[seq]

    def receive(self, raw):
        """Take one packet off the link; return the payloads now deliverable, in order."""
        self.rx_packets += 1
        self.rx_air += air_size(len(raw))
        out = []
        if len(raw) >= 2 and raw[0] == 1:
            self._acked(raw[1])
        elif len(raw) >= 4 and raw[0] == PROBE:
            now = time.time()                            # return it at once, but never more than 60 in 2 minutes
            self.probe_log = [t for t in self.probe_log if now - t < 120]
            if len(self.probe_log) < 60:
                self.probe_log.append(now)
                if raw[1] != self.probe_run:
                    self.probe_run, self.probes = raw[1], 0
                self.probes = min(255, self.probes + 1)
                self._send(bytes([ECHO, raw[1], raw[2], self.probes]) + bytes(raw[4:]))
        elif len(raw) >= 3 and raw[0] == 0:
            seq, payload = raw[1], bytes(raw[3:])
            self._acked(raw[2])
            gap = (seq - self.expected) % 256
            if gap == 0:
                out.append(payload)
                self.expected = (self.expected + 1) % 256
                while self.expected in self.ahead:
                    out.append(self.ahead.pop(self.expected))
                    self.expected = (self.expected + 1) % 256
                if self.owe_ack is None:
                    self.owe_ack = time.time()
            elif gap < 32:
                self.ahead[seq] = payload                # arrived early: something before it was lost
                self.owe_ack = 0                         # say so at once
            else:
                self.owe_ack = 0                         # a repeat: our acknowledgement was lost
        return out


class Caster:
    """Server side of room-wide packets: each message is sent once and everybody hears it.

    Plain Reticulum broadcasts are not encrypted and are only heard by direct neighbours, so
    the packets are encrypted here with a key given to each person in the room over their
    own link, and only people who have proved that they hear them rely on them (see Ear).

    Packet: encrypted [seq:2] + frames. With no frames it says "the next number is seq",
    sent after a pause so that nobody misses the end of a burst."""

    KEEP = 64               # packets remembered for anyone who missed one

    def __init__(self, room_id, window=None, send=None):
        self.room_id, self.fixed = room_id, window
        self.id, self.key = os.urandom(4), os.urandom(32)
        self.token = RNS.Cryptography.Token(self.key)
        self.dest = None
        if send:
            self._send = send               # tests supply their own radio
        else:
            self.dest = RNS.Destination(None, RNS.Destination.OUT, RNS.Destination.PLAIN, APP_NAME, "cast", self.id.hex())
        self.queue, self.first_at = [], 0.0
        self.seq = 0
        self.history = {}
        self.tails = []                     # when to repeat "the next number is ..."
        self.packets = self.air = 0

    def _send(self, raw):
        try:
            RNS.Packet(self.dest, self.token.encrypt(raw), create_receipt=False).send()
        except Exception as e:
            RNS.log(f"room-wide send failed: {e}", RNS.LOG_DEBUG)

    def transmit(self, raw):
        self._send(raw)
        self.packets += 1
        self.air += air_size(len(raw))

    def add(self, f, replace=None):
        if replace:
            self.queue = [q for q in self.queue if not replace(q)]
        if not self.queue:
            self.first_at = time.time()
        self.queue.append(f)

    def probe(self, *delays):
        self.tails = sorted(self.tails + [time.time() + d for d in delays])

    def flush(self):
        while self.queue:
            data = b""
            while self.queue and len(data) + len(self.queue[0]) <= max(MAX_CAST, len(self.queue[0])):
                data += self.queue.pop(0)
            self.history[self.seq] = data
            self.history.pop((self.seq - self.KEEP) & 0xFFFF, None)
            self.transmit(self.seq.to_bytes(2, "big") + data)
            self.seq = (self.seq + 1) & 0xFFFF
            self.tails = [time.time() + 3, time.time() + 20]

    def pump(self, window):
        now = time.time()
        if self.queue and (now - self.first_at >= window or sum(map(len, self.queue)) >= MAX_CAST):
            self.flush()
        if self.tails and now >= self.tails[0]:
            self.tails.pop(0)
            self.transmit(self.seq.to_bytes(2, "big"))


class Ear:
    """Client side of room-wide packets: puts them in order and notices what is missing.

    Nothing is delivered until start(): the server says from which number on our own link
    no longer carries the room's messages."""

    def __init__(self, room_id, cast_id, key):
        self.room_id, self.id = room_id, cast_id
        self.token = RNS.Cryptography.Token(key)
        self.heard = self.told = False
        self.expected = None
        self.early, self.recent = {}, {}
        self.upto = None            # the server has sent everything before this number
        self.asked, self.asked_for = 0.0, None

    def _behind(self):
        return self.expected is not None and self.upto is not None and 0 < (self.upto - self.expected) & 0xFFFF < 0x8000

    def _know(self, nxt):
        if self.upto is None or 0 < (nxt - self.upto) & 0xFFFF < 0x8000:
            self.upto = nxt
            if not self._behind():
                self.asked = 0.0

    def _drain(self):
        out = []
        while self.expected in self.early:
            out.append(self.early.pop(self.expected))
            self.expected = (self.expected + 1) & 0xFFFF
        return out

    def decrypt(self, data):
        try:
            return self.token.decrypt(data)
        except Exception:
            return None                      # not for us, or damaged

    def take(self, raw):
        """One decrypted packet; returns the payloads now deliverable, in order."""
        self.heard = True
        seq, payload = int.from_bytes(raw[:2], "big"), bytes(raw[2:])
        if not payload:
            self._know(seq)
            return []
        self.recent[seq] = payload
        self.recent.pop((seq - 64) & 0xFFFF, None)
        self._know((seq + 1) & 0xFFFF)
        if self.expected is None or (seq - self.expected) & 0xFFFF < 0x8000:
            self.early[seq] = payload
        return self._drain() if self.expected is not None else []

    def start(self, seq):
        self.expected, self.upto = seq, seq
        self.early = {s: d for s, d in {**self.recent, **self.early}.items() if (s - seq) & 0xFFFF < 0x8000}
        for s in self.early:
            self._know((s + 1) & 0xFFFF)
        return self._drain()

    def hold(self):
        self.expected = None

    def missing(self, retry):
        """(first missing number, how many) when it is time to ask the server again, else None."""
        now = time.time()
        if not self._behind():
            self.asked = 0.0
            return None
        if not self.asked or self.asked_for != self.expected:       # a different gap: ask about it soon
            self.asked_for = self.expected
            self.asked = now + 0.3 - retry   # give a late packet a moment to turn up
        if now - self.asked < retry:
            return None
        self.asked = now
        n = 0
        while n < 255 and (self.expected + n) & 0xFFFF != self.upto and (self.expected + n) & 0xFFFF not in self.early:
            n += 1
        return self.expected, n


class Room:
    """Room geometry + contents. Used identically on both sides."""

    def __init__(self, rid, w, h, walls=(), doors=None, name=""):
        self.id, self.w, self.h, self.name = rid, w, h, name
        self.walls = set(walls)          # blocked tiles (x, y)
        self.doors = dict(doors or {})   # (x, y) -> target room id
        self.portals = {}                # (x, y) -> (world address bytes, room name)
        self.furni = {}                  # (x, y) -> [item byte, ...] bottom first
        self.paint = {}                  # (x, y) -> floor colour 1-16
        self.signs = {}                  # (x, y) -> text on the sign standing there
        self.posters = {}                # (x, y) -> (colour, 8 bytes: one per row of the picture)
        self.off = set()                 # tiles whose lamp, tv, fire... is switched off
        self.tune = None                 # the room's own melody: speed byte + 16 notes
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
                    paint=[[x, y, c] for (x, y), c in self.paint.items()],
                    signs=[[x, y, t] for (x, y), t in self.signs.items()], **self.extras())

    def extras(self):
        return dict(posters=[[x, y, c, d.hex()] for (x, y), (c, d) in self.posters.items()],
                    off=sorted(self.off), tune=self.tune.hex() if self.tune else None)

    def load_extras(self, d):
        self.posters = {(x, y): (c, bytes.fromhex(h)) for x, y, c, h in d.get("posters", [])}
        self.off = {tuple(t) for t in d.get("off", [])}
        self.tune = bytes.fromhex(d["tune"]) if d.get("tune") else None

    @classmethod
    def load(cls, rid, d):
        r = cls(rid, d["w"], d["h"], {tuple(w) for w in d["walls"]},
                {(x, y): t for x, y, t in d["doors"]}, d["name"])
        r.style, r.track, r.locked = d["style"], d["track"], d["locked"]
        r.portals = {(x, y): (bytes.fromhex(a), n) for x, y, a, n in d["portals"]}
        r.furni = {(x, y): list(v) for x, y, v in d["furni"]}
        r.paint = {(x, y): c for x, y, c in d["paint"]}
        r.signs = {(x, y): t for x, y, t in d.get("signs", [])}
        r.load_extras(d)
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

    def take_top(self, pos):
        """Remove the top item on a tile, with whatever was attached to it. Returns its kind."""
        gone = itype(self.furni[pos].pop())
        if gone == F_SIGN:
            self.signs.pop(pos, None)
        elif gone == F_POSTER:
            self.posters.pop(pos, None)
        if gone in SWITCHABLE:
            self.off.discard(pos)
        if not self.furni[pos]:
            del self.furni[pos]
        return gone

    def holds(self, pos, kinds):
        """Is one of these kinds of item on this tile (at any height)?"""
        return any(itype(b) in kinds for b in self.furni.get(pos, ()))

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

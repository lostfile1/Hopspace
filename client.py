#!/usr/bin/env python3
"""Hopspace client - isometric player-built rooms over Reticulum.

    python3 client.py --name Zed                 # joins the first world it hears announce
    python3 client.py --name Zed <world address> # joins a specific world

Rooms, Avatar, Friends, Build and Chat have buttons at the top of the window; F1-F5 and
Ctrl+1-5 open the same panels.  The Help button (or /help) lists every command.
Picking something from Build puts you in build mode; Esc or "Exit build" leaves it.
"""
import argparse, array, datetime, json, math, os, queue, random, threading, time, warnings, zlib
import pygame
import RNS
from protocol import *

W, H = 960, 640
TW, TH = 32, 16  # half tile width / height
HOME = os.path.expanduser("~/.hopspace")

TOOLS = [FURNI[i][0] for i in sorted(FURNI)] + ["wall", "door", "world door", "paint", "rotate"]
T_WALL, T_DOOR, T_PORTAL, T_PAINT, T_ROTATE = range(len(FURNI), len(FURNI) + 5)
SURFACE_H = {1: 20, 10: 22, 12: 26, 23: 20}     # how high a stacked item sits on each surface
GLOW = {3: 44, 15: 18, 9: 14, 20: 18, 14: 30, 24: 12, 31: 0, 19: 8,
        41: 32, 42: 30, 45: 62, 46: 10, 47: 30}                        # lit items: glow height

SKIN = [(255, 219, 172), (241, 194, 125), (224, 172, 105), (198, 134, 66), (141, 85, 36), (255, 205, 180), (120, 72, 40), (233, 185, 149)]
HAIR = [(40, 30, 20), (120, 70, 20), (230, 200, 90), (190, 60, 40), (90, 90, 100), (255, 90, 200), (60, 200, 220), (240, 240, 240)]
CLOTH = [(220, 60, 60), (60, 120, 220), (60, 180, 90), (240, 190, 40), (160, 80, 200), (240, 130, 40), (40, 200, 200), (240, 240, 240),
         (50, 50, 60), (255, 120, 170), (120, 90, 60), (100, 140, 60), (30, 60, 120), (180, 180, 190), (130, 30, 50), (90, 220, 150)]
FLOORS = [(162, 150, 120), (120, 150, 172), (128, 170, 118), (192, 132, 110), (92, 92, 112), (222, 200, 222), (64, 142, 152), (204, 182, 92),
          (236, 236, 228), (44, 44, 52), (150, 92, 70), (96, 130, 196), (200, 100, 150), (110, 190, 170), (232, 150, 80), (130, 100, 170)]
WALLS = [(88, 74, 130), (132, 80, 82), (70, 112, 100), (110, 110, 122), (150, 120, 72), (60, 82, 142), (150, 90, 140), (52, 52, 62)]
RUGS = [((200, 70, 90), (240, 190, 90)), ((60, 110, 190), (220, 230, 250)), ((70, 150, 90), (230, 220, 140)), ((120, 70, 160), (250, 170, 210))]
HAIR_STYLES = ["short", "long", "mohawk", "beanie", "ponytail", "afro", "bob", "spiky"]
ACCESSORIES = ["none", "glasses", "shades", "headphones", "cap", "crown", "bow", "scarf"]
# avatar look bits: (label, shift, bits, colours or names)
LOOK_PARTS = [("Skin", 0, 3, SKIN), ("Hair colour", 3, 3, HAIR), ("Hair style", 14, 3, HAIR_STYLES),
              ("Shirt", 6, 4, CLOTH), ("Pants", 10, 4, CLOTH), ("Accessory", 17, 3, ACCESSORIES)]
# jukebox tunes: (seconds per step, semitones from A4; None = rest)
TUNES = [
    (0.16, [0, 3, 7, 12, 7, 3, 0, None, -2, 2, 5, 10, 5, 2, -2, None]),
    (0.14, [0, 4, 7, 4, 5, 9, 12, 9, 7, 4, 0, None, 2, 5, 9, None]),
    (0.26, [0, None, 7, None, 5, None, 3, None, 0, None, -5, None, -2, None, 0, None]),
    (0.11, [0, 2, 3, 5, 7, 8, 10, 12, 10, 8, 7, 5, 3, 2, 0, None]),
    (0.18, [-12, 0, -12, 0, -9, 3, -9, 3, -7, 5, -7, 5, -5, 7, -5, 7]),
    (0.13, [12, 7, 3, 7, 12, 7, 3, 7, 10, 7, 2, 7, 10, 7, 2, 7]),
    (0.22, [0, 0, 7, 7, 9, 9, 7, None, 5, 5, 4, 4, 2, 2, 0, None]),
    (0.15, [0, None, 0, 3, None, 3, 5, None, 5, 6, 5, 3, 0, None, -2, None]),
    (0.30, [-5, 0, 4, 7, 4, 0, -5, None, -7, -2, 2, 5, 2, -2, -7, None]),
    (0.10, [0, 12, 0, 12, 3, 15, 3, 15, 5, 17, 5, 17, 7, 19, 7, 19]),
]
HELP = [
    "Panels: buttons at the top, F1-F5, Ctrl+1-5.   /go <room>  /home  /sync  /address  /back  /quit",
    "/wave /dance /jump    /w <name> <msg> whispers    /friend <name>  /unfriend <name>",
    "Build: /create <name> [w h]   /template <kind> <name>  (/templates lists kinds)   /delete",
    "  /floor  /walls  /door <room>  /portal <address> [room]   Ctrl+Z or /undo takes back a step",
    "Build mode: pick a tool (Build, Tab). Right click places. Rotate button or Ctrl+R turns the",
    "  next item; Shift+right-click turns one already placed. Esc leaves build mode.",
    "Owner: /kick /ban /unban /allow /disallow <name>   /lock  /unlock  /limit <n>  /quiet on|off|auto",
    "Say it small: /heart /laugh /yes /wow /sad /what /clap /zzz (or the buttons, top right).",
    "/sign <words> then right-click puts up a sign. Click a notice board or guest book to read and write notes.",
    "/name <new name> renames you. Your name, avatar and key are saved on this computer.",
    "Just for you: /sound on|off   /light auto|day|dusk|night   /zoom   /mute <name>  /unmute <name>   F11",
    "Radio: the Stats button (F6) shows where the traffic goes.  /batch auto|<seconds> sets the batching window.",
]
DEFAULTS = {"sound": True, "light": "auto", "zoom": 1, "muted": [], "batch": "auto",
            "keys": {"rooms": "f1", "avatar": "f2", "friends": "f3", "build": "f4", "chat": "f5", "stats": "f6"}}
PANEL_OF = {"rooms": "rooms", "avatar": "look", "friends": "friends", "build": "build", "chat": "chat", "stats": "stats"}


def shade(c, k):
    return tuple(min(255, int(v * k)) for v in c)


def load_json(name, default):
    try:
        with open(os.path.join(HOME, name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(name, data):
    os.makedirs(HOME, exist_ok=True)
    tmp = os.path.join(HOME, name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, os.path.join(HOME, name))


class Audio:
    """Jukebox tunes and sound effects, all generated here - nothing is sent over the air."""

    def __init__(self, on=True):
        self.tunes, self.playing, self.on, self.sfx = {}, 0, on, {}
        try:
            pygame.mixer.init(22050, -16, 1, 512)
            self.music = pygame.mixer.Channel(0)
            pygame.mixer.set_reserved(1)
            self.ok = True
        except pygame.error:
            self.ok = False
            return
        for name, spec in dict(step=[(90, 60, 0.04, 900)], chat=[(880, 880, 0.04, 1800), (1320, 1320, 0.05, 1800)],
                               door=[(300, 700, 0.16, 1500)], pop=[(500, 240, 0.06, 1800)],
                               ding=[(990, 990, 0.07, 1600), (1480, 1480, 0.12, 1400)],
                               whisper=[(660, 660, 0.06, 1500), (660, 990, 0.12, 1500)],
                               join=[(520, 780, 0.1, 1200)]).items():
            buf = array.array("h")
            for f0, f1, dur, vol in spec:
                buf.extend(self.tone(f0, f1, dur, vol))
            self.sfx[name] = pygame.mixer.Sound(buffer=buf.tobytes())

    @staticmethod
    def tone(f0, f1, dur, vol):
        n, phase, out = int(22050 * dur), 0.0, []
        for i in range(n):
            phase += (f0 + (f1 - f0) * i / n) / 22050
            out.append(int((vol if phase % 1 < 0.5 else -vol) * (1 - i / n)))
        return out

    def effect(self, name):
        if self.ok and self.on:
            self.sfx[name].play()

    def build(self, track):
        step, notes = TUNES[track - 1]
        buf = array.array("h")
        for note in notes:
            n = int(22050 * step)
            buf.extend([0] * n if note is None else self.tone(440 * 2 ** (note / 12), 440 * 2 ** (note / 12), step, 3600))
        return pygame.mixer.Sound(buffer=buf.tobytes())

    def play(self, track):
        track = track if self.on and 0 <= track <= len(TUNES) else 0
        if not self.ok or track == self.playing:
            return
        self.music.stop()
        self.playing = track
        if track:
            if track not in self.tunes:
                self.tunes[track] = self.build(track)
            self.music.play(self.tunes[track], -1)


class Net:
    """All Reticulum work; talks to the game through a thread-safe queue."""

    aspect_filter = f"{APP_NAME}.{ASPECT}"   # announce handler interface
    batch = None                             # batching window in seconds; None follows the link

    def __init__(self, name, look, dest_hash=None, configdir=None, identity=None):
        self.name, self.look, self.dest_hash = name, look, dest_hash
        self.events = queue.Queue()
        self.status = "starting Reticulum..."
        self.link, self.out = None, None
        self.tx = self.rx = 0
        self.sent_before = [0, 0, 0]
        self.reset_stats()
        self.gen = 0                 # bumps on every (re)connect so stale callbacks are ignored
        self.history = []            # worlds we came from, for /back
        self.pending_room = None     # room to enter after arriving in another world
        self.cache = {}              # room id -> {"v": version, "room": saved copy} for this world
        self.boards = {}             # "room:tile" -> [version, [[name, day, text]...]] notes we have read
        if configdir is not False:
            self.rns = RNS.Reticulum(configdir)
        # a persistent key proves who you are: your rooms and friends follow it
        os.makedirs(HOME, exist_ok=True)
        idfile = os.path.join(HOME, f"key_{name}")           # (the game itself passes the one saved key)
        if identity:
            self.identity = identity
        elif os.path.exists(idfile):
            self.identity = RNS.Identity.from_file(idfile)
        else:
            self.identity = RNS.Identity()
            self.identity.to_file(idfile)
        RNS.Transport.register_announce_handler(self)
        threading.Thread(target=self.connect, args=(0,), daemon=True).start()

    def reset_stats(self):
        self.stats = {"tx": [0] * len(CATEGORIES), "rx": [0] * len(CATEGORIES)}
        self.packets = [0, 0]        # sent, received
        self.air = [0, 0]            # estimated bytes on the air: sent, received
        self.since = time.time()
        self.delay = None            # seconds from our last walk to the server's confirmation

    def signal(self):
        """(rssi dBm, snr dB, quality %) from the radio, each None when the link is not a radio."""
        l = self.link
        if not l:
            return None, None, None
        try:
            return l.get_rssi(), l.get_snr(), l.get_q()
        except Exception:
            return None, None, None

    def received_announce(self, destination_hash, announced_identity, app_data):
        if self.dest_hash is None:
            self.dest_hash = destination_hash

    def cache_file(self):
        return f"rooms3_{self.identity.hash.hex()[:12]}_{self.dest_hash.hex()}.json"

    def save_cache(self):
        if self.dest_hash:
            save_json(self.cache_file(), {"rooms": self.cache, "boards": self.boards})

    def connect(self, gen):
        if self.dest_hash is None:
            self.status = "listening for a world announce..."
            while self.dest_hash is None:
                time.sleep(0.2)
        h = self.dest_hash
        try:
            saved = load_json(self.cache_file(), {})
            self.cache = {int(k): v for k, v in saved.get("rooms", {}).items()}
            self.boards = dict(saved.get("boards", {}))
        except (ValueError, AttributeError):
            self.cache, self.boards = {}, {}
        tries = 0
        while not RNS.Transport.has_path(h):
            self.status = "finding a path to the world...  (/back to give up)" if self.history else "finding a path to the world..."
            if gen != self.gen:
                return
            if tries % 75 == 0:      # ask again every 15 s; LoRa hops are slow
                RNS.Transport.request_path(h)
            tries += 1
            time.sleep(0.2)
        if gen != self.gen:
            return
        ident = RNS.Identity.recall(h)
        while ident is None:         # path known but the world's key not heard yet
            if gen != self.gen:
                return
            time.sleep(0.5)
            ident = RNS.Identity.recall(h)
        dest = RNS.Destination(ident, RNS.Destination.OUT, RNS.Destination.SINGLE, APP_NAME, ASPECT)
        self.status = "opening link..."
        self.link = RNS.Link(dest, established_callback=lambda l: self.on_up(l, gen),
                             closed_callback=lambda l: self.on_down(gen))

    def on_up(self, link, gen):
        if gen != self.gen:
            return link.teardown()
        self.sent_before = [0, 0, 0]         # bytes, packets, air already counted from this link
        self.out = Wire(link, self.batch)
        if hasattr(link, "track_phy_stats"):
            link.track_phy_stats(True)       # ask Reticulum to keep signal strength for this link
        link.set_packet_callback(lambda data, packet: self.events.put(("raw", (gen, data))))
        self.status = "connected"
        # which rooms we already hold a copy of (3 bytes each), so the server can skip resending them
        known = [(rid, e["v"]) for rid, e in list(self.cache.items())[-80:]]
        if known:
            self.send(C_CACHE, b"".join(bytes([rid, v >> 8, v & 255]) for rid, v in known))
        # prove we hold our key by signing this link's unique id
        self.send(C_HELLO, self.look.to_bytes(3, "big") + self.identity.get_public_key()
                  + self.identity.sign(link.link_id) + self.name.encode()[:MAX_NAME])

    def on_down(self, gen):
        if gen != self.gen:
            return
        self.status = "link lost - reconnecting..."
        self.link = self.out = None
        self.events.put((None, b"lost"))

    def poll(self):
        """Everything that has arrived, as (opcode, payload) pairs in order. Main thread only."""
        out = []
        while True:
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                return out
            if kind != "raw":
                out.append((kind, data))                 # (None, reason): the link went away
            elif data[0] == self.gen and self.out:
                self.packets[1] += 1
                self.air[1] += air_size(len(data[1]))
                for payload in self.out.receive(data[1]):
                    self.rx += len(payload)
                    out.extend(unpack(payload))

    def send(self, op, payload=b""):
        if self.out:                 # queued here, sent by pump() on the main thread
            self.out.add(frame(op, payload))
            self.stats["tx"][category(op)] += len(payload) + 2

    def pump(self):
        if self.out:
            o, b = self.out, self.sent_before
            o.pump()
            self.tx += o.sent - b[0]
            self.packets[0] += o.packets - b[1]
            self.air[0] += o.air - b[2]
            self.sent_before = [o.sent, o.packets, o.air]

    def travel(self, dest_hash, room=None, remember=True):
        """Leave this world and connect to another one."""
        if remember and self.dest_hash:
            self.history.append(self.dest_hash)
        self.gen += 1
        old, self.link, self.out = self.link, None, None
        if old:
            old.teardown()
        self.dest_hash, self.pending_room = dest_hash, room
        self.status = "travelling..."
        self.events.put((None, b""))
        threading.Thread(target=self.connect, args=(self.gen,), daemon=True).start()

    def reconnect(self, room=None):
        if self.link is None and self.status.startswith("link lost"):
            self.travel(self.dest_hash, room, remember=False)

    def close(self):
        self.gen += 1
        if self.link:
            self.link.teardown()


class Avatar:
    def __init__(self, uid, name, look, pos, emote=0):
        self.id, self.name, self.look, self.pos = uid, name, look, pos
        self.path, self.start = None, 0.0
        self.emote, self.emote_start = emote, time.time()

    def where(self, now):
        """Fractional tile position, and whether we are moving."""
        if self.path:
            t = (now - self.start) / STEP_TIME
            i = int(t)
            if i >= len(self.path):
                self.pos, self.path = self.path[-1], None
            else:
                a = self.pos if i == 0 else self.path[i - 1]
                b = self.path[i]
                f = t - i
                return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f), True
        return (float(self.pos[0]), float(self.pos[1])), False

    def tile(self, now):
        """The whole tile we have reached (the same rule the server uses)."""
        if not self.path:
            return self.pos
        i = int((now - self.start) / STEP_TIME)
        return self.pos if i < 1 else self.path[min(i, len(self.path)) - 1]


class Game:
    def __init__(self, net):
        pygame.display.init()
        pygame.font.init()
        self.net = net
        self.settings = {**DEFAULTS, **load_json("settings.json", {})}
        self.settings["keys"] = {**DEFAULTS["keys"], **self.settings.get("keys", {})}
        self.audio = Audio(self.settings["sound"])
        try:        # a resizable window that scales the whole game with it
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                self.screen = pygame.display.set_mode((W, H), pygame.SCALED | pygame.RESIZABLE)
        except pygame.error:
            self.screen = pygame.display.set_mode((W, H))
        pygame.display.set_caption("Hopspace")
        pygame.key.set_repeat(400, 40)
        self.font = pygame.font.Font(None, 20)
        self.small = pygame.font.Font(None, 16)
        self.big = pygame.font.Font(None, 36)
        self.clock = pygame.time.Clock()
        self.window = self.screen                    # the real window; self.screen is whatever we draw on
        self.scene = pygame.Surface((W, H))          # the room, before zoom and lighting
        self.ghost = pygame.Surface((160, 180), pygame.SRCALPHA)
        self.shadow = pygame.Surface((22, 9), pygame.SRCALPHA)
        pygame.draw.ellipse(self.shadow, (0, 0, 0, 70), (0, 0, 22, 9))
        self.glow = pygame.Surface((150, 150))
        for r in range(75, 0, -3):
            k = (1 - r / 75) ** 2
            pygame.draw.circle(self.glow, (int(105 * k), int(80 * k), int(34 * k)), (75, 75), r)
        self.keymap = {}
        for action, key in self.settings["keys"].items():
            try:
                self.keymap[pygame.key.key_code(str(key))] = PANEL_OF[action]
            except (ValueError, KeyError):
                pass
        self.room = None
        self.version, self.loading = 0, False
        self.quiet = False
        self.users = {}
        self.me = None
        self.world = ""
        self.roomlist = {}      # id -> (name, count, mine, locked)
        self.friends = []       # (status, room id, name)
        self.games = {}         # tile -> (type, status, x id, o id, cells)
        self.pick = None        # checkers piece chosen to move
        self.bubbles = []       # [text, scene x, y, born]
        self.log = []           # (text, colour, time)   recent lines above the chat bar
        self.history = []       # (time, text, colour)   everything, for the chat panel
        self.scroll = 0
        self.text = ""
        self.sel = None         # the build tool in hand; None = not building
        self.last_tool = 0
        self.rot = 0            # which way the next item will face
        self.hinted = False
        self.paint = 1
        self.last_walk = 0
        self.walks = []         # destinations we started walking to before the server confirmed
        self.walk_sent = 0
        self.steps = 0
        self.undo = []          # (label, [(op, payload)...], check)
        self.sign_text = ""     # words the sign tool will put up
        self.incoming = []      # notes arriving for a board, until the last one lands
        self.door_to = None     # room id the door tool points at
        self.portal_to = None   # (world address, room name) for the world door tool
        self.panel = None       # None | "rooms" | "friends" | "look" | "build" | "chat" | ("game", tile)
        self.was_moving = False
        self.retry_at, self.retry_room = 0, None   # automatic reconnect after a dropped link
        self.held = set()       # shortcut keys currently down, so holding one acts once
        self.view = (1, 0, 0)   # zoom, x offset, y offset from scene to window
        self.asked_list = False
        self.running = True

    # --- coordinates ----------------------------------------------------
    def origin(self):
        r = self.room
        return W // 2 - (r.w - r.h) * TW // 2, 170

    def to_screen(self, x, y):
        ox, oy = self.origin()
        return ox + (x - y) * TW, oy + (x + y) * TH

    def unzoom(self, pos):
        z, ox, oy = self.view
        return (pos[0] - ox) / z, (pos[1] - oy) / z

    def to_tile(self, mx, my):
        mx, my = self.unzoom((mx, my))
        ox, oy = self.origin()
        a, b = (mx - ox) / TW, (my - oy) / TH
        return round((a + b) / 2), round((b - a) / 2)

    # --- keeping text inside its box ------------------------------------
    @staticmethod
    def fit(font, text, width):
        """The text, cut short with "..." if it would be wider than `width` pixels."""
        if font.size(text)[0] <= width:
            return text
        while text and font.size(text + "...")[0] > width:
            text = text[:-1]
        return text + "..."

    @staticmethod
    def wrap(font, text, width):
        """The text broken into lines no wider than `width` pixels."""
        lines = [""]
        for word in text.split(" "):
            trial = (lines[-1] + " " + word) if lines[-1] else word
            if font.size(trial)[0] <= width:
                lines[-1] = trial
                continue
            if lines[-1]:
                lines.append("")
            while font.size(word)[0] > width:            # one word longer than the line: split it
                cut = len(word)
                while cut > 1 and font.size(word[:cut])[0] > width:
                    cut -= 1
                lines[-1] = word[:cut]
                lines.append("")
                word = word[cut:]
            lines[-1] = word
        return lines

    # --- messages on screen ---------------------------------------------
    def say(self, text, colour=(255, 230, 140)):
        self.log.append((text, colour, time.time()))
        self.log = self.log[-8:]
        self.history.append((time.time(), text, colour))
        self.history = self.history[-300:]

    def set(self, key, value):
        self.settings[key] = value
        save_json("settings.json", self.settings)

    # --- room cache -----------------------------------------------------
    def stash(self):
        """Keep a copy of the room we are leaving so coming back costs almost nothing."""
        if self.room and not self.loading:
            self.net.cache[self.room.id] = {"v": self.version, "room": self.room.dump()}
            self.net.save_cache()

    def enter(self, room, flags):
        self.room, self.version, self.loading = room, room.version, True
        self.quiet = bool(flags & 16)
        self.users, self.bubbles, self.games, self.walks, self.undo = {}, [], {}, [], []
        self.asked_list = False
        if isinstance(self.panel, tuple):
            self.panel = None
        self.audio.play(room.track)
        self.audio.effect("door")

    # --- network events -------------------------------------------------
    def handle(self, op, p):
        now = time.time()
        r = self.room
        if op is not None:
            self.net.stats["rx"][category(op, self.loading)] += len(p) + 2
        if r is not None and op in BUMPS and not self.loading:
            self.version = (self.version + 1) % 65536     # stays in step with the server's count
        if op is None:
            self.stash()
            if p == b"lost":             # the radio link dropped: come back to the same room
                self.retry_at = now + 3
                self.retry_room = r.name if r else self.retry_room
            self.room, self.users, self.panel = None, {}, None
            self.audio.play(0)
        elif op == S_WELCOME:
            self.me, self.world = p[0], p[1:].decode("utf-8", "ignore")
            if self.net.pending_room:
                self.net.send(C_CMD, f"go {self.net.pending_room}".encode())
                self.net.pending_room = None
        elif op == S_ROOM:
            self.stash()
            self.enter(*Room.decode(p))
        elif op == S_SAME:
            self.stash()
            saved = self.net.cache.get(p[0])
            if not saved or saved["v"] != (p[1] << 8) | p[2]:
                self.room = None                     # our copy is gone: ask for the whole room
                self.net.send(C_GOTO, bytes([p[0]]))
            else:
                room = Room.load(p[0], saved["room"])
                room.version = saved["v"]
                self.enter(room, p[3])
        elif op == S_ROOMLIST:
            if p[0] == 0:
                self.roomlist = {}
            p, i = p[1:], 0
            while i + 3 < len(p):
                n = p[i + 3]
                self.roomlist[p[i]] = (p[i + 4:i + 4 + n].decode("utf-8", "ignore"), p[i + 1],
                                       bool(p[i + 2] & 1), bool(p[i + 2] & 2))
                i += 4 + n
        elif op == S_FRIENDS:
            if p[0] == 0:
                self.friends = []
            p, i = p[1:], 0
            while i + 2 < len(p):
                n = p[i + 2]
                self.friends.append((p[i], p[i + 1], p[i + 3:i + 3 + n].decode("utf-8", "ignore")))
                i += 3 + n
            if any(st == 1 and rid not in self.roomlist for st, rid, _ in self.friends):
                self.net.send(C_LIST)
        elif op == S_NOTICE:
            self.say(p.decode("utf-8", "ignore"))
            self.audio.effect("ding")
        elif op == S_WHISPER:
            n = p[1]
            who, msg = p[2:2 + n].decode("utf-8", "ignore"), p[2 + n:].decode("utf-8", "ignore")
            if p[0] or who.lower() not in self.settings["muted"]:
                self.say(f"[to {who}] {msg}" if p[0] else f"[{who} whispers] {msg}", (255, 150, 210))
                self.audio.effect("whisper")
        elif r is None:
            return
        elif op == S_FURNI:
            for i in range(0, len(p) - 1, 2):
                r.furni.setdefault(untile(p[i + 1]), []).append(p[i])
            if not self.loading:
                self.audio.effect("pop")
        elif op == S_UNFURNI:
            items = r.furni.get(untile(p[0]))
            if items:
                if itype(items.pop()) == F_SIGN:
                    r.signs.pop(untile(p[0]), None)
                if not items:
                    del r.furni[untile(p[0])]
                    self.games.pop(untile(p[0]), None)
            self.audio.effect("pop")
        elif op == S_SIGN:
            r.signs[untile(p[0])] = bytes(p[1:]).decode("utf-8", "ignore")
        elif op == S_NOTE:
            key = f"{r.id}:{p[0]}"
            if p[3] == 0:
                self.net.boards[key] = [p[1], []]
            elif p[3] != NOTES_SAME:
                n = p[6]
                if p[2] == 0:
                    self.incoming = []
                self.incoming.append([bytes(p[7:7 + n]).decode("utf-8", "ignore"), (p[4] << 8) | p[5],
                                      bytes(p[7 + n:]).decode("utf-8", "ignore")])
                if p[2] == p[3] - 1:
                    self.net.boards[key] = [p[1], self.incoming]
                    self.net.save_cache()
        elif op == S_ROTATE:
            items = r.furni.get(untile(p[0]))
            if items:
                items[-1] = p[1]
        elif op == S_PAINT:
            for i in range(0, len(p) - 1, 2):
                if p[i + 1]:
                    r.paint[untile(p[i])] = p[i + 1]
                else:
                    r.paint.pop(untile(p[i]), None)
        elif op == S_STYLE:
            r.style = p[0]
        elif op == S_LOCK:
            r.locked = bool(p[0])
        elif op == S_QUIET:
            self.quiet = bool(p[0])
            self.say("This room is busy: movement updates are slowed to save airtime." if self.quiet
                     else "Movement updates are back to normal.")
        elif op == S_WALL:
            (r.walls.add if p[1] else r.walls.discard)(untile(p[0]))
            self.audio.effect("pop")
        elif op == S_DOOR:
            if p[1] == NO_ROOM:
                r.doors.pop(untile(p[0]), None)
                r.portals.pop(untile(p[0]), None)
            else:
                r.doors[untile(p[0])] = p[1]
        elif op == S_PORTAL:
            r.portals[untile(p[0])] = (bytes(p[1:17]), p[17:].decode("utf-8", "ignore"))
        elif op == S_JOIN:
            look = (p[2] << 8) | p[3] | ((p[4] >> 2) << 16)
            self.users[p[0]] = Avatar(p[0], p[5:].decode("utf-8", "ignore"), look, untile(p[1]), p[4] & 3)
            if self.loading:
                self.loading = False     # the first join marks the end of the room's contents
            elif p[0] != self.me:
                self.audio.effect("join")
        elif op == S_LEAVE:
            self.users.pop(p[0], None)
        elif op == S_WALK:
            u = self.users.get(p[0])
            dest = untile(p[2])
            if u and p[0] == self.me and dest in self.walks:
                del self.walks[:self.walks.index(dest) + 1]      # the walk we already started
                self.net.delay = now - self.walk_sent
            elif u:
                u.pos, u.emote = untile(p[1]), 0
                u.path, u.start = r.find_path(u.pos, dest), now
        elif op == S_LOOK:
            if p[0] in self.users:
                self.users[p[0]].look = (p[1] << 16) | (p[2] << 8) | p[3]
        elif op == S_EMOTE:
            if p[0] in self.users:
                self.users[p[0]].emote, self.users[p[0]].emote_start = p[1], now
        elif op == S_JUKE:
            r.track = p[0]
            self.audio.play(p[0])
        elif op == S_GAME:
            gtype = p[1]
            if gtype in GAMES:
                self.games[untile(p[0])] = (gtype, p[2], p[3], p[4], unpackbits(bytes(p[5:]), GAMES[gtype][2], GAMES[gtype][1]))
        elif op == S_CHAT:
            u = self.users.get(p[0])
            if u and u.name.lower() not in self.settings["muted"]:
                raw = bytes(p[1:])
                text = PHRASES[raw[0] - 1] if len(raw) == 1 and 0 < raw[0] <= len(PHRASES) else raw.decode("utf-8", "ignore")
                (fx, fy), _ = u.where(now)
                sx, _ = self.to_screen(fx, fy)
                lines = self.wrap(self.font, f"{u.name}: {text}", 380)
                tall = 6 + 16 * len(lines)
                for b in self.bubbles:
                    b[2] -= tall + 4
                self.bubbles.append([lines, sx, 140 - tall, now])
                self.history.append((now, f"{u.name}: {text}", (230, 230, 240)))
                if p[0] != self.me:
                    self.audio.effect("chat")
        if self.room and not self.loading and not self.asked_list and \
                any(t not in self.roomlist for t in self.room.doors.values()):
            self.asked_list = True
            self.net.send(C_LIST)            # a door leads somewhere we have no name for

    # --- commands -------------------------------------------------------
    def find_room(self, arg):
        a = arg.strip().lower()
        hits = [rid for rid, v in self.roomlist.items() if v[0].lower() == a] or \
               [rid for rid, v in self.roomlist.items() if a and v[0].lower().startswith(a)]
        return hits[0] if hits else None

    def toolbar(self):
        k = self.settings["keys"]
        names = [("Rooms", "rooms"), ("Avatar", "avatar"), ("Friends", "friends"), ("Build", "build"), ("Chat", "chat"), ("Stats", "stats")]
        out = [(PANEL_OF[a], pygame.Rect(10 + i * 88, 27, 84, 20), f"{label} {str(k[a]).upper()}") for i, (label, a) in enumerate(names)]
        return out + [("help", pygame.Rect(10 + 6 * 88, 27, 60, 20), "Help")]

    def open_panel(self, name):
        self.panel = None if self.panel == name else name
        self.scroll = 0
        if self.panel == "rooms":
            self.net.send(C_LIST)        # ask for fresh visitor counts
        elif self.panel == "friends":
            self.net.send(C_FRIENDS)

    def build(self, op, payload, label=None, inverse=None, check=None):
        """Send a building action and remember how to take it back."""
        self.net.send(op, payload)
        if inverse:
            self.undo.append((label, inverse, check))
            self.undo = self.undo[-30:]

    def undo_last(self):
        while self.undo:
            label, inverse, check = self.undo.pop()
            if check is None or check():
                for op, payload in inverse:
                    self.net.send(op, payload)
                return self.say(f"Undid: {label}")
        self.say("Nothing to undo.")

    def set_zoom(self, z):
        self.set("zoom", z)
        self.say(f"Zoom {z}x")

    def command(self, line):
        cmd, _, arg = line[1:].partition(" ")
        cmd, arg = cmd.lower(), arg.strip()
        send = self.net.send
        if cmd == "go":
            rid = self.find_room(arg)
            if rid is not None:
                send(C_GOTO, bytes([rid]))
            else:
                send(C_CMD, f"go {arg}".encode()[:200])
        elif cmd == "door":
            rid = self.find_room(arg)
            if rid is None or (self.room and rid == self.room.id):
                self.say("usage: /door <another room's name>")
            else:
                self.door_to, self.sel = rid, T_DOOR
                self.say(f"Right-click a tile to put a door to {self.roomlist[rid][0]} there.")
        elif cmd == "portal":
            addr, _, name = arg.partition(" ")
            try:
                raw = bytes.fromhex(addr)
                assert len(raw) == 16
            except (ValueError, AssertionError):
                return self.say("usage: /portal <world address> [room name]   (/address shows this world's)")
            self.portal_to, self.sel = (raw, clean_text(name, 16)), T_PORTAL
            self.say("Right-click a tile to put a door to that world there.")
        elif cmd == "name":
            new = clean_text(arg, MAX_NAME).replace(" ", "_")
            if not new or new == self.net.name:
                return self.say(f"Your name is {self.net.name}. Change it with /name <new name> (up to {MAX_NAME} letters).")
            self.net.name = new
            save_look(new, self.net.look)
            save_profile(name=new, look=self.net.look)
            self.say(f"You are now {new}. Your rooms, friends and avatar come with you. Reconnecting...")
            here = self.room.name if self.room else None
            self.stash()
            self.net.travel(self.net.dest_hash, here, remember=False)       # rejoin under the new name
        elif cmd == "address":
            self.say("This world's address: " + (self.net.dest_hash.hex() if self.net.dest_hash else "?"))
        elif cmd == "back":
            if self.net.history:
                self.net.travel(self.net.history.pop(), remember=False)
            else:
                self.say("You haven't travelled anywhere yet.")
        elif cmd == "sync":
            if self.room:
                send(C_GOTO, bytes([self.room.id]))
        elif cmd == "create":
            parts = arg.split()
            w = h = 8
            if len(parts) >= 3 and parts[-1].isdigit() and parts[-2].isdigit():
                w, h = max(1, min(int(parts[-2]), 15)), min(int(parts[-1]), 255)
                parts = parts[:-2]
            send(C_CREATE, bytes([w, h]) + " ".join(parts).encode()[:16])
        elif cmd == "template":
            kind, _, name = arg.partition(" ")
            tid = template_id(kind)
            if not tid:
                return self.say("Kinds: " + ", ".join(v[0] for v in TEMPLATES.values()) + "   e.g. /template cafe My Place")
            send(C_CREATE, bytes([tid << 4, 0]) + name.strip().encode()[:16])
        elif cmd == "templates":
            self.say("Ready-made rooms: " + ", ".join(v[0] for v in TEMPLATES.values()) + "   use /template <kind> <name>")
        elif cmd == "delete":
            send(C_DELETE)
        elif cmd == "undo":
            self.undo_last()
        elif cmd == "stats":
            if arg.lower() == "reset":
                self.net.reset_stats()
                self.say("Traffic counters reset.")
            else:
                self.open_panel("stats")
        elif cmd == "batch":
            try:
                value = max(0.0, min(5.0, float(arg)))
            except ValueError:
                value = "auto"
            self.set("batch", value)
            Net.batch = None if value == "auto" else value
            if self.net.out:
                self.net.out.fixed = Net.batch
            self.say(f"Batching window: {value if value == 'auto' else str(value) + ' s'}")
        elif cmd in ("rooms", "friends", "build", "help", "chat"):
            self.open_panel(cmd)
        elif cmd in ("avatar", "look"):
            self.open_panel("look")
        elif cmd in ("floor", "walls") and self.room:
            old = self.room.style
            st = (old & 0x38) | ((old + 1) & 7) if cmd == "floor" else (old & 7) | ((((old >> 3) + 1) & 7) << 3)
            self.build(C_STYLE, bytes([st]), f"{cmd} colour", [(C_STYLE, bytes([old]))])
        elif cmd in REACTIONS:
            send(C_EMOTE, bytes([E_REACT + REACTIONS.index(cmd)]))
        elif cmd == "sign":
            self.sign_text = clean_text(arg, MAX_SIGN)
            if not self.sign_text:
                return self.say("usage: /sign <a few words>   then right-click where the sign should stand")
            self.sel = self.last_tool = F_SIGN
            self.say("Right-click a tile, a table or an existing sign to put those words there.")
        elif cmd in ("wave", "dance", "jump"):
            e = {"wave": E_WAVE, "dance": E_DANCE, "jump": E_JUMP}[cmd]
            me = self.users.get(self.me)
            send(C_EMOTE, bytes([E_NONE if e == E_DANCE and me and me.emote == E_DANCE else e]))
        elif cmd == "sound":
            on = arg.lower() != "off" if arg else not self.settings["sound"]
            self.set("sound", on)
            self.audio.on = on
            self.audio.play(self.room.track if self.room else 0)
            self.say("Sound on." if on else "Sound off.")
        elif cmd == "light":
            self.set("light", arg.lower() if arg.lower() in ("auto", "day", "dusk", "night") else "auto")
            self.say(f"Lighting: {self.settings['light']}")
        elif cmd == "zoom":
            try:
                self.set_zoom(max(1, min(3, float(arg))))
            except ValueError:
                self.set_zoom({1: 1.5, 1.5: 2}.get(self.settings["zoom"], 1))
        elif cmd in ("mute", "unmute"):
            muted = [m for m in self.settings["muted"] if m != arg.lower()]
            if cmd == "mute" and arg:
                muted.append(arg.lower())
            self.set("muted", muted)
            self.say(f"Muted on your side: {', '.join(muted) or 'nobody'}")
        elif cmd == "quit":
            self.running = False
        elif cmd:
            send(C_CMD, line[1:].encode()[:200])      # the server handles the rest

    # --- panels ---------------------------------------------------------
    BUTTON = pygame.Rect(W // 2 - 70, 470, 140, 32)

    def room_rows(self):
        rooms = sorted(self.roomlist.items(), key=lambda kv: (-kv[1][1], not kv[1][2], kv[1][0].lower()))
        return [(rid, v, pygame.Rect(W // 2 - 190, 138 + i * 26, 380, 24)) for i, (rid, v) in enumerate(rooms[:16])]

    def friend_rows(self):
        order = sorted(self.friends, key=lambda f: ({1: 0, 3: 1, 0: 2, 2: 3}[f[0]], f[2].lower()))
        return [(f, pygame.Rect(W // 2 - 190, 138 + i * 26, 380, 24)) for i, f in enumerate(order[:16])]

    def tool_rows(self):
        return [(i, pygame.Rect(W // 2 - 200 + (i % 4) * 101, 132 + (i // 4) * 27, 97, 24)) for i in range(len(TOOLS))]

    def look_rows(self):
        return [(part, pygame.Rect(W // 2 - 10, 146 + i * 44, 30, 30), pygame.Rect(W // 2 + 150, 146 + i * 44, 30, 30))
                for i, part in enumerate(LOOK_PARTS)]

    def game_buttons(self):
        return [(g, pygame.Rect(W // 2 - 200 + i * 101, 484, 97, 26)) for i, g in enumerate(GAMES)]

    def game_cells(self, gtype):
        """(index, rectangle) for every square of a game's board."""
        if gtype == G_TTT:
            return [(i, pygame.Rect(W // 2 - 96 + (i % 3) * 64, 200 + (i // 3) * 64, 60, 60)) for i in range(9)]
        if gtype == G_FOUR:
            return [(i, pygame.Rect(W // 2 - 147 + (i % 7) * 42, 196 + (i // 7) * 42, 40, 40)) for i in range(42)]
        if gtype == G_CHECKERS:
            return [(i, pygame.Rect(W // 2 - 136 + (i % 8) * 34, 192 + (i // 8) * 34, 34, 34)) for i in range(64)]
        return [(i, pygame.Rect(W // 2 - 190 + (212 if i >= 36 else 0) + (i % 36 % 6) * 28, 230 + (i % 36 // 6) * 28, 26, 26))
                for i in range(72)]

    def swatches(self):
        return [(c, pygame.Rect(W - 456 + c * 26, H - 64, 22, 22)) for c in range(17)]

    def game_click(self, pos):
        t = self.panel[1]
        tb = bytes([tile(*t)])
        gtype, status, xid, oid, cells = self.games.get(t, (G_TTT, 0, 0, 0, [0] * 9))
        for g, rect in self.game_buttons():
            if rect.collidepoint(pos):
                self.pick = None
                self.net.send(C_GAME, tb + bytes([GAME_NEW, g]))
                return True
        for i, rect in self.game_cells(gtype):
            if not rect.collidepoint(pos):
                continue
            if gtype == G_TTT:
                self.net.send(C_GAME, tb + bytes([i]))
            elif gtype == G_FOUR:
                self.net.send(C_GAME, tb + bytes([i % 7]))
            elif gtype == G_SHIPS:
                if (status == 0) == (i >= 36):           # X fires at the right-hand waters, O at the left
                    self.net.send(C_GAME, tb + bytes([i % 36]))
            elif self.pick is None or i == self.pick:
                self.pick = None if i == self.pick else i
            else:
                self.net.send(C_GAME, tb + bytes([self.pick, i]))
                self.pick = i if abs(i // 8 - self.pick // 8) == 2 else None    # keep the piece for a double jump
            return True
        return False

    def panel_click(self, pos):
        send = self.net.send
        keep = False
        if self.panel == "rooms":
            for rid, _, rect in self.room_rows():
                if rect.collidepoint(pos):
                    send(C_GOTO, bytes([rid]))
        elif self.panel == "friends":
            for (status, rid, name), rect in self.friend_rows():
                if rect.collidepoint(pos):
                    if status == 1 and rid != NO_ROOM:
                        send(C_GOTO, bytes([rid]))
                    elif status == 3:
                        send(C_CMD, f"friend {name}".encode())
        elif self.panel == "build":
            for i, rect in self.tool_rows():
                if rect.collidepoint(pos):
                    self.sel = self.last_tool = i
        elif self.panel == "look":
            keep = True
            for (label, shift, bits, _), left, right in self.look_rows():
                step = -1 if left.collidepoint(pos) else 1 if right.collidepoint(pos) else 0
                if step:
                    mask = (1 << bits) - 1
                    v = ((self.net.look >> shift) + step) & mask
                    self.net.look = (self.net.look & ~(mask << shift)) | (v << shift)
            if self.BUTTON.collidepoint(pos):
                keep = False
                send(C_LOOK, self.net.look.to_bytes(3, "big"))
                save_look(self.net.name, self.net.look)
        elif self.panel == "stats":
            keep = self.BUTTON.collidepoint(pos)
            if keep:
                self.net.reset_stats()
        elif isinstance(self.panel, tuple) and self.panel[0] == "board":
            keep = pygame.Rect(W // 2 - 210, 90, 420, 480).collidepoint(pos)
            for index, _, _, cross in self.board_rows():
                if cross.collidepoint(pos):
                    send(C_BOARD, bytes([tile(*self.panel[1]), 2, index]))
        elif isinstance(self.panel, tuple):
            keep = self.game_click(pos)
        if not keep:
            self.panel = None

    # --- input ----------------------------------------------------------
    def walk_to(self, t):
        """Start moving at once; the server's confirmation catches up later."""
        me, now = self.users.get(self.me), time.time()
        if not me or now - self.last_walk < 0.5:
            return
        cur = me.tile(now)
        path = self.room.find_path(cur, t)
        if not path:
            return
        self.last_walk = self.walk_sent = now
        me.pos, me.path, me.start, me.emote = cur, path, now, 0
        self.walks.append(t)
        self.net.send(C_WALK, bytes([tile(*t)]))

    def react_bar(self):
        """Quick reactions, shown top right when not building."""
        labels = ["<3", "ha", "yes", "wow", ":(", "?", "clap", "zzz"]
        return [(i, pygame.Rect(W - 10 - (8 - i) * 37, 27, 34, 20), labels[i]) for i in range(8)]

    def board_rows(self):
        """(index, note, block, delete button) for the newest notes on the open board."""
        have = self.net.boards.get(f"{self.room.id}:{tile(*self.panel[1])}")
        notes = have[1] if have else []
        first = max(0, len(notes) - 8)
        return [(first + k, note, pygame.Rect(W // 2 - 196, 136 + k * 46, 392, 42), pygame.Rect(W // 2 + 174, 138 + k * 46, 18, 16))
                for k, note in enumerate(notes[first:])]

    def build_bar(self):
        """Buttons shown while a build tool is in hand."""
        return [("rotate", pygame.Rect(W - 250, 27, 116, 20), "Rotate  Ctrl+R"),
                ("exit", pygame.Rect(W - 128, 27, 118, 20), "Exit build  Esc")]

    def bar_click(self, what):
        if what == "rotate":
            self.rot = (self.rot + 1) % 4
        else:
            self.sel = None

    def right_click(self, t, shift=False):
        r, tb, items = self.room, bytes([tile(*t)]), self.room.furni.get(t)
        if self.sel is None:
            if not self.hinted:
                self.hinted = True
                self.say("You're not in build mode. Press the Build button to pick something to place.")
        elif self.sel == F_SIGN and self.sign_text and not shift and \
                (not items or itype(items[-1]) == F_SIGN or r.can_stack(t, F_SIGN)):
            old = r.signs.get(t) if items and itype(items[-1]) == F_SIGN else None
            self.build(C_SIGN, tb + self.sign_text.encode(), "sign",
                       [(C_SIGN, tb + old.encode())] if old else [(C_PICKUP, tb)])
        elif self.sel == T_ROTATE or (shift and items):        # turn what is already there
            self.build(C_ROTATE, tb, "rotate", [(C_ROTATE, tb)] * 3)
        elif self.sel == T_WALL:
            self.build(C_WALL, tb, "wall", [(C_WALL, tb)])
        elif self.sel == T_PAINT:
            self.build(C_PAINT, tb + bytes([self.paint]), "paint", [(C_PAINT, tb + bytes([r.paint.get(t, 0)]))])
        elif self.sel in (T_DOOR, T_PORTAL):
            if t in r.doors:
                self.build(C_DOOR, tb + bytes([NO_ROOM]), "remove door", [(C_DOOR, tb + bytes([r.doors[t]]))])
            elif t in r.portals:
                addr, name = r.portals[t]
                self.build(C_DOOR, tb + bytes([NO_ROOM]), "remove world door", [(C_PORTAL, tb + addr + name.encode())])
            elif self.sel == T_DOOR and self.door_to in self.roomlist:
                self.build(C_DOOR, tb + bytes([self.door_to]), "door", [(C_DOOR, tb + bytes([NO_ROOM]))])
            elif self.sel == T_PORTAL and self.portal_to:
                self.build(C_PORTAL, tb + self.portal_to[0] + self.portal_to[1].encode(), "world door", [(C_DOOR, tb + bytes([NO_ROOM]))])
            else:
                self.say("Choose where it leads first: /door <room>  or  /portal <address> [room]")
        elif items and not r.can_stack(t, self.sel):
            self.build(C_PICKUP, tb, f"pick up {FURNI[itype(items[-1])][0]}", [(C_PLACE, bytes([items[-1], tile(*t)]))])
        else:
            b = item(self.sel, self.rot)
            self.build(C_PLACE, bytes([b, tile(*t)]), f"place {FURNI[self.sel][0]}", [(C_PICKUP, tb)],
                       lambda: bool(r.furni.get(t)) and r.furni[t][-1] == b)

    def on_event(self, e):
        send = self.net.send
        if e.type == pygame.QUIT:
            self.running = False
        elif e.type == pygame.KEYDOWN:
            if e.mod & pygame.KMOD_CTRL:     # Ctrl+1..5 work where F-keys are taken by the system
                ctrl = {pygame.K_1: "rooms", pygame.K_2: "look", pygame.K_3: "friends", pygame.K_4: "build",
                        pygame.K_5: "chat", pygame.K_6: "stats"}
                if e.key in self.held:
                    return
                self.held.add(e.key)
                if e.key in ctrl:
                    self.open_panel(ctrl[e.key])
                elif e.key == pygame.K_z:
                    self.undo_last()
                elif e.key == pygame.K_r:
                    self.rot = (self.rot + 1) % 4
                elif e.key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
                    self.set_zoom(min(3, self.settings["zoom"] + 0.5))
                elif e.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                    self.set_zoom(max(1, self.settings["zoom"] - 0.5))
            elif e.key == pygame.K_RETURN:
                line = self.text.strip()
                self.text = ""
                if line.startswith("/"):
                    self.command(line)
                elif isinstance(self.panel, tuple) and self.panel[0] == "board":
                    if line:                                 # with a board open, Enter leaves a note on it
                        send(C_BOARD, bytes([tile(*self.panel[1]), 1]) + line.encode()[:MAX_NOTE])
                elif line in PHRASES:
                    send(C_CHAT, bytes([PHRASES.index(line) + 1]))     # one byte on the air
                elif line:
                    send(C_CHAT, line.encode()[:MAX_CHAT])
            elif e.key == pygame.K_BACKSPACE:
                self.text = self.text[:-1]
            elif e.key == pygame.K_TAB:      # into build mode, or on to the next tool
                self.sel = self.last_tool if self.sel is None else (self.sel + 1) % len(TOOLS)
                self.last_tool = self.sel
            elif e.key in self.keymap or e.key == pygame.K_F11:
                if e.key not in self.held:   # key repeat must not flip the panel open and shut
                    self.held.add(e.key)
                    if e.key == pygame.K_F11:
                        pygame.display.toggle_fullscreen()
                    else:
                        self.open_panel(self.keymap[e.key])
            elif e.key == pygame.K_ESCAPE:   # closes a panel first, then leaves build mode
                if self.panel:
                    self.panel = None
                elif self.text:
                    self.text = ""
                else:
                    self.sel = None
            elif e.unicode and e.unicode.isprintable() and len(self.text.encode()) < MAX_CHAT:
                self.text += e.unicode
        elif e.type == pygame.KEYUP:
            self.held.discard(e.key)
        elif e.type == pygame.MOUSEWHEEL:
            if self.panel == "chat":
                self.scroll = max(0, min(max(0, len(self.history) - 18), self.scroll + e.y * 3))
            elif pygame.key.get_mods() & pygame.KMOD_CTRL:
                self.set_zoom(max(1, min(3, self.settings["zoom"] + 0.5 * e.y)))
            elif not self.panel and self.sel is not None:
                self.sel = self.last_tool = (self.sel - e.y) % len(TOOLS)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button > 3:
            pass                             # wheel "buttons": handled as MOUSEWHEEL above
        elif e.type == pygame.MOUSEBUTTONDOWN and self.room and e.button == 1 and \
                any(rect.collidepoint(e.pos) for _, rect, _ in self.toolbar()):
            for panel, rect, _ in self.toolbar():
                if rect.collidepoint(e.pos):
                    self.open_panel(panel)
        elif e.type == pygame.MOUSEBUTTONDOWN and self.room and e.button == 1 and self.sel is not None and \
                not self.panel and any(rect.collidepoint(e.pos) for _, rect, _ in self.build_bar()):
            for what, rect, _ in self.build_bar():
                if rect.collidepoint(e.pos):
                    self.bar_click(what)
        elif e.type == pygame.MOUSEBUTTONDOWN and self.room and e.button == 1 and self.sel is None and \
                not self.panel and any(rect.collidepoint(e.pos) for _, rect, _ in self.react_bar()):
            for i, rect, _ in self.react_bar():
                if rect.collidepoint(e.pos):
                    send(C_EMOTE, bytes([E_REACT + i]))
        elif e.type == pygame.MOUSEBUTTONDOWN and self.panel:
            if e.button == 1:
                self.panel_click(e.pos)
        elif e.type == pygame.MOUSEBUTTONDOWN and self.room:
            if self.sel == T_PAINT:
                for c, rect in self.swatches():
                    if rect.collidepoint(e.pos):
                        self.paint = c
                        return
            t = self.to_tile(*e.pos)
            if not self.room.inside(*t):
                return
            if e.button == 1:
                base = self.room.base(t)
                if base == F_GAME:
                    self.panel, self.pick = ("game", t), None
                    send(C_GAME, bytes([tile(*t), GAME_QUERY]))
                elif base == F_JUKEBOX:
                    send(C_JUKE)
                elif self.room.holds(t, F_NOTES):
                    self.panel = ("board", t)
                    have = self.net.boards.get(f"{self.room.id}:{tile(*t)}")
                    send(C_BOARD, bytes([tile(*t), 0]) + (bytes([have[0]]) if have else b""))
                elif self.room.walkable(*t):
                    self.walk_to(t)
            elif e.button == 2:
                self.build(C_ROTATE, bytes([tile(*t)]), "rotate", [(C_ROTATE, bytes([tile(*t)]))] * 3)
            elif e.button == 3:
                self.right_click(t, bool(pygame.key.get_mods() & pygame.KMOD_SHIFT))

    # --- drawing primitives (all in screen space) -----------------------
    def diamond(self, sx, sy, color, inset=0, border=None):
        w, h = TW - inset * 2, TH - inset
        pts = [(sx, sy - h), (sx + w, sy), (sx, sy + h), (sx - w, sy)]
        pygame.draw.polygon(self.screen, color, pts)
        if border:
            pygame.draw.polygon(self.screen, border, pts, 1)

    def box(self, sx, sy, height, color, inset=4):
        w, h = TW - inset * 2, TH - inset
        s = self.screen
        pygame.draw.polygon(s, shade(color, 0.6), [(sx - w, sy), (sx, sy + h), (sx, sy + h - height), (sx - w, sy - height)])
        pygame.draw.polygon(s, shade(color, 0.8), [(sx + w, sy), (sx, sy + h), (sx, sy + h - height), (sx + w, sy - height)])
        top = [(sx, sy - h - height), (sx + w, sy - height), (sx, sy + h - height), (sx - w, sy - height)]
        pygame.draw.polygon(s, color, top)
        pygame.draw.lines(s, shade(color, 1.18), False, [top[3], top[0], top[1]], 1)    # lit back edge

    def side(self, sx, sy, edge, inset, z0, z1, color):
        """Upright panel along one tile edge: 0 NW, 1 NE, 2 SE, 3 SW."""
        w, h = TW - inset * 2, TH - inset
        T, R, B, L = (sx, sy - h), (sx + w, sy), (sx, sy + h), (sx - w, sy)
        a, b = ((L, T), (T, R), (R, B), (L, B))[edge]
        pygame.draw.polygon(self.screen, color, [(a[0], a[1] - z0), (b[0], b[1] - z0), (b[0], b[1] - z1), (a[0], a[1] - z1)])

    def decal(self, sx, sy, inset, face, t0, t1, z0, z1, color):
        """Rectangle painted on a box's left (0) or right (1) front face."""
        w, h = TW - inset * 2, TH - inset
        if face == 0:
            a, b = (sx - w + t0 * w, sy + t0 * h), (sx - w + t1 * w, sy + t1 * h)
        else:
            a, b = (sx + t0 * w, sy + h - t0 * h), (sx + t1 * w, sy + h - t1 * h)
        pygame.draw.polygon(self.screen, color, [(a[0], a[1] - z0), (b[0], b[1] - z0), (b[0], b[1] - z1), (a[0], a[1] - z1)])

    def seat(self, sx, sy, rot, inset, seat_h, back_h, color):
        back = lambda: self.side(sx, sy, rot, inset, seat_h, back_h, shade(color, 0.75 if rot in (0, 3) else 0.9))
        if rot < 2:
            back()
        self.box(sx, sy, seat_h, color, inset)
        if rot >= 2:
            back()

    def draw_flat(self, sx, sy, b, now):
        if itype(b) == 4:
            c1, c2 = RUGS[irot(b)]
            self.diamond(sx, sy, c1, 3)
            self.diamond(sx, sy, c2, 9)
        else:           # disco tile
            self.diamond(sx, sy, (30, 30, 40), 1)
            self.diamond(sx, sy, CLOTH[(int(now * 3) + int(sx) // 32 + int(sy) // 16) % 16], 4)

    def draw_item(self, sx, sy, b, now):
        s, t, rot = self.screen, itype(b), irot(b)
        if t in FLAT:
            self.draw_flat(sx, sy, b, now)
        elif t == 0:      # chair
            self.seat(sx, sy, rot, 9, 10, 30, (190, 120, 70))
        elif t == 11:   # stool
            self.box(sx, sy, 12, (200, 90, 80), 11)
        elif t == 5:    # sofa
            self.seat(sx, sy, rot, 3, 12, 30, (90, 110, 200))
        elif t == 21:   # bench
            self.seat(sx, sy, rot, 4, 9, 22, (160, 120, 80))
        elif t == 22:   # beanbag
            pygame.draw.ellipse(s, (150, 70, 160), (sx - 20, sy - 16, 40, 24))
            pygame.draw.ellipse(s, (185, 100, 195), (sx - 14, sy - 20, 28, 16))
        elif t == 7:    # bed
            self.seat(sx, sy, rot, 2, 9, 24, (150, 100, 70))
            self.diamond(sx, sy - 10, (230, 232, 245), 5)
            self.diamond(sx, sy - 10, (110, 150, 220), 10)
        elif t in (1, 13, 23):   # table, game table, desk
            leg, top = {1: ((120, 90, 60), (200, 170, 120)), 13: ((60, 60, 70), (70, 150, 110)), 23: ((70, 70, 80), (150, 160, 175))}[t]
            pygame.draw.line(s, leg, (sx, sy + 8), (sx, sy - 14), 4)
            self.box(sx, sy - 16, 4, top, 2 if t != 13 else 3)
            if t == 13:
                cy = sy - 20
                L, T, R, B = (sx - 26, cy), (sx, cy - 13), (sx + 26, cy), (sx, cy + 13)
                mix = lambda p, q, k: (p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k)
                for k in (1 / 3, 2 / 3):
                    pygame.draw.line(s, (230, 240, 230), mix(L, T, k), mix(B, R, k), 1)
                    pygame.draw.line(s, (230, 240, 230), mix(L, B, k), mix(T, R, k), 1)
        elif t == 12:   # counter
            self.box(sx, sy, 26, (150, 105, 70), 2)
            self.diamond(sx, sy - 26, (225, 215, 200), 3)
        elif t == 10:   # crate
            self.box(sx, sy, 22, (180, 140, 85), 6)
            self.decal(sx, sy, 6, 0, 0.08, 0.92, 9, 12, (120, 90, 50))
            self.decal(sx, sy, 6, 1, 0.08, 0.92, 9, 12, (140, 105, 60))
        elif t == 8:    # bookshelf
            self.box(sx, sy, 50, (120, 85, 55), 4)
            if rot < 2:
                for row in range(3):
                    for k in range(5):
                        self.decal(sx, sy, 4, rot, 0.1 + k * 0.16, 0.23 + k * 0.16, 6 + row * 15, 17 + row * 15, CLOTH[(row * 5 + k * 3) % 16])
        elif t == 17:   # fridge
            self.box(sx, sy, 50, (225, 230, 235), 6)
            if rot < 2:
                self.decal(sx, sy, 6, rot, 0.05, 0.95, 30, 31, (150, 155, 160))
                self.decal(sx, sy, 6, rot, 0.75, 0.82, 34, 44, (120, 125, 130))
        elif t == 18:   # piano
            self.box(sx, sy, 26, (35, 30, 35), 3)
            if rot < 2:
                self.decal(sx, sy, 3, rot, 0.06, 0.94, 14, 20, (240, 240, 235))
                for k in range(7):
                    self.decal(sx, sy, 3, rot, 0.1 + k * 0.12, 0.15 + k * 0.12, 17, 20, (30, 30, 30))
        elif t == 20:   # fireplace
            self.box(sx, sy, 40, (150, 80, 65), 4)
            if rot < 2:
                self.decal(sx, sy, 4, rot, 0.2, 0.8, 2, 24, (30, 20, 20))
                self.decal(sx, sy, 4, rot, 0.3, 0.7, 2, 12 + int(now * 9) % 5, (250, 150, 40))
                self.decal(sx, sy, 4, rot, 0.4, 0.6, 2, 7 + int(now * 13) % 4, (255, 230, 120))
        elif t == 9:    # tv
            self.box(sx, sy, 24, (45, 45, 55), 8)
            if rot < 2:
                self.decal(sx, sy, 8, rot, 0.12, 0.88, 5, 21, HAIR[2 + int(now * 2) % 6])
        elif t == 24:   # computer
            self.box(sx, sy, 4, (120, 125, 135), 9)
            self.box(sx, sy - 6, 14, (60, 62, 72), 11)
            if rot < 2:
                self.decal(sx, sy - 6, 11, rot, 0.1, 0.9, 2, 12, (90, 220, 150) if int(now * 2) % 2 else (70, 190, 130))
        elif t == 14:   # arcade
            self.box(sx, sy, 46, (70, 60, 170), 6)
            if rot < 2:
                self.decal(sx, sy, 6, rot, 0.15, 0.85, 24, 40, HAIR[int(now * 4) % 8])
                self.decal(sx, sy, 6, rot, 0.15, 0.85, 14, 19, (230, 60, 80))
        elif t == 6:    # jukebox
            self.box(sx, sy, 44, (200, 60, 120), 7)
            on = self.room is not None and self.room.track
            if rot < 2:
                self.decal(sx, sy, 7, rot, 0.15, 0.85, 12, 34, HAIR[int(now * 6) % 8] if on else (90, 40, 70))
            if on:
                n = self.small.render("~", True, (255, 240, 160))
                s.blit(n, (sx + 10 + int(now * 20) % 12, sy - 62 - int(now * 20) % 12))
        elif t == 29:   # radio
            self.box(sx, sy, 10, (130, 80, 50), 10)
            pygame.draw.line(s, (200, 200, 210), (sx + 6, sy - 10), (sx + 14, sy - 26), 1)
        elif t == 19:   # fish tank
            self.box(sx, sy, 14, (120, 190, 230), 9)
            pygame.draw.circle(s, (250, 140, 40), (sx - 8 + int(now * 6) % 16, sy - 6), 2)
        elif t == 25:   # fence
            self.side(sx, sy, rot, 1, 0, 22, (200, 170, 120))
            self.side(sx, sy, rot, 1, 8, 11, (150, 120, 80))
            self.side(sx, sy, rot, 1, 16, 19, (150, 120, 80))
        elif t == 26:   # tree
            self.box(sx, sy, 24, (110, 75, 45), 13)
            for dx, dy, r in ((0, -52, 17), (-13, -38, 14), (13, -38, 14), (0, -30, 14)):
                pygame.draw.circle(s, (40, 130 + dy // 2, 60), (sx + dx, sy + dy), r)
        elif t == 27:   # fountain
            self.box(sx, sy, 10, (150, 155, 165), 3)
            self.diamond(sx, sy - 10, (90, 170, 230), 7)
            for k in range(3):
                ph = (now * 1.5 + k / 3) % 1
                pygame.draw.circle(s, (200, 235, 255), (sx + int((k - 1) * 9 * ph), sy - 12 - int(26 * math.sin(ph * math.pi))), 2)
        elif t == 28:   # statue
            self.box(sx, sy, 12, (140, 140, 150), 8)
            pygame.draw.rect(s, (190, 190, 200), (sx - 5, sy - 34, 10, 22), border_radius=3)
            pygame.draw.circle(s, (200, 200, 210), (sx, sy - 40), 6)
        elif t == 30:   # teddy
            pygame.draw.circle(s, (170, 115, 70), (sx, sy - 6), 8)
            pygame.draw.circle(s, (185, 130, 85), (sx, sy - 17), 6)
            for dx in (-5, 5):
                pygame.draw.circle(s, (170, 115, 70), (sx + dx, sy - 22), 3)
        elif t == 32:   # wardrobe
            self.box(sx, sy, 54, (135, 95, 60), 4)
            if rot < 2:
                self.decal(sx, sy, 4, rot, 0.48, 0.52, 4, 50, (90, 60, 35))
                self.decal(sx, sy, 4, rot, 0.38, 0.44, 24, 30, (230, 200, 120))
                self.decal(sx, sy, 4, rot, 0.56, 0.62, 24, 30, (230, 200, 120))
        elif t == 33:   # sink
            self.box(sx, sy, 24, (235, 238, 242), 4)
            self.diamond(sx, sy - 24, (150, 190, 215), 10)
            pygame.draw.line(s, (150, 155, 165), (sx, sy - 30), (sx, sy - 40), 2)
            pygame.draw.line(s, (150, 155, 165), (sx, sy - 40), (sx + 6, sy - 37), 2)
        elif t == 34:   # stove
            self.box(sx, sy, 24, (175, 178, 186), 4)
            for dx in (-9, 9):
                pygame.draw.ellipse(s, (40, 40, 46), (sx + dx - 6, sy - 28, 12, 6))
            if rot < 2:
                self.decal(sx, sy, 4, rot, 0.2, 0.8, 5, 16, (50, 40, 40))
        elif t == 35:   # bathtub
            self.box(sx, sy, 12, (240, 242, 246), 2)
            self.diamond(sx, sy - 12, (150, 205, 235), 7)
        elif t == 36:   # toilet
            self.seat(sx, sy, rot, 10, 9, 22, (238, 240, 244))
        elif t == 37:   # mirror
            self.side(sx, sy, rot, 3, 2, 48, (170, 130, 70))
            self.side(sx, sy, rot, 6, 6, 44, (190, 225, 240))
        elif t == 38:   # easel
            for dx in (-9, 9, 0):
                pygame.draw.line(s, (150, 110, 70), (sx, sy - 44), (sx + dx, sy + (2 if dx else -6)), 2)
            pygame.draw.rect(s, (245, 245, 240), (sx - 11, sy - 40, 22, 22))
            for i, (dx, dy) in enumerate(((-5, -34), (3, -30), (-2, -24), (6, -36))):
                pygame.draw.circle(s, CLOTH[(i * 5 + 1) % 16], (sx + dx, sy + dy), 3)
        elif t == 39:   # drum kit
            pygame.draw.ellipse(s, (200, 60, 60), (sx - 12, sy - 18, 24, 20))
            pygame.draw.ellipse(s, (240, 240, 235), (sx - 9, sy - 15, 18, 14))
            for dx in (-15, 15):
                pygame.draw.ellipse(s, (60, 110, 200), (sx + dx - 6, sy - 24, 12, 8))
            pygame.draw.line(s, (120, 120, 130), (sx + 14, sy - 6), (sx + 14, sy - 36), 1)
            pygame.draw.ellipse(s, (230, 200, 90), (sx + 6, sy - 39, 16, 5))
        elif t == 40:   # speaker
            self.box(sx, sy, 40, (40, 40, 48), 9)
            if rot < 2:
                self.decal(sx, sy, 9, rot, 0.2, 0.8, 6, 20, (90, 90, 100))
                self.decal(sx, sy, 9, rot, 0.3, 0.7, 25, 34, (90, 90, 100))
        elif t == 41:   # neon sign
            self.side(sx, sy, rot, 2, 18, 46, (30, 26, 44))
            for k in range(3):
                self.side(sx, sy, rot, 6 + k, 23 + k * 7, 27 + k * 7, HAIR[(int(now * 2) + k * 2) % 8])
        elif t == 42:   # vending machine
            self.box(sx, sy, 50, (200, 60, 60), 6)
            if rot < 2:
                self.decal(sx, sy, 6, rot, 0.1, 0.7, 14, 44, (190, 230, 240))
                for row in range(3):
                    for k in range(3):
                        self.decal(sx, sy, 6, rot, 0.16 + k * 0.18, 0.26 + k * 0.18, 18 + row * 9, 23 + row * 9, CLOTH[(row * 3 + k * 5) % 16])
        elif t == 43:   # pool table
            self.box(sx, sy, 16, (120, 80, 50), 1)
            self.diamond(sx, sy - 16, (40, 140, 90), 4)
            for i, (dx, dy) in enumerate(((-8, -17), (4, -14), (10, -18), (-2, -20))):
                pygame.draw.circle(s, CLOTH[(i * 4 + 3) % 16], (sx + dx, sy + dy), 2)
        elif t == 44:   # bush
            for dx, dy, r in ((-9, -8, 10), (9, -8, 10), (0, -15, 12)):
                pygame.draw.circle(s, (50, 135 + dy, 65), (sx + dx, sy + dy), r)
        elif t == 45:   # street lamp
            pygame.draw.ellipse(s, (60, 60, 70), (sx - 8, sy - 4, 16, 8))
            pygame.draw.line(s, (70, 70, 82), (sx, sy), (sx, sy - 60), 4)
            pygame.draw.rect(s, (70, 70, 82), (sx - 7, sy - 70, 14, 4))
            pygame.draw.circle(s, (255, 240, 170), (sx, sy - 62), 7)
        elif t == 46:   # campfire
            pygame.draw.line(s, (110, 75, 45), (sx - 12, sy - 2), (sx + 12, sy + 4), 4)
            pygame.draw.line(s, (110, 75, 45), (sx - 12, sy + 4), (sx + 12, sy - 2), 4)
            f = int(now * 10) % 4
            pygame.draw.polygon(s, (250, 140, 40), [(sx - 8, sy), (sx - 2, sy - 20 - f), (sx + 8, sy)])
            pygame.draw.polygon(s, (255, 225, 110), [(sx - 4, sy), (sx + 1, sy - 11 - f), (sx + 5, sy)])
        elif t == 47:   # christmas tree
            self.box(sx, sy, 8, (110, 75, 45), 13)
            for k, (w, y) in enumerate(((20, -8), (16, -24), (11, -40))):
                pygame.draw.polygon(s, (30, 120 + k * 12, 60), [(sx - w, sy + y), (sx, sy + y - 24), (sx + w, sy + y)])
            for i, (dx, dy) in enumerate(((-9, -12), (6, -16), (-4, -28), (7, -30), (0, -44), (-12, -10), (11, -11))):
                if (int(now * 2) + i) % 3:
                    pygame.draw.circle(s, CLOTH[(i * 3) % 16], (sx + dx, sy + dy), 2)
            pygame.draw.circle(s, (255, 230, 100), (sx, sy - 64), 4)
        elif t == 48:   # gift
            self.box(sx, sy, 10, (210, 50, 70), 11)
            self.decal(sx, sy, 11, 0, 0.4, 0.6, 0, 10, (250, 220, 90))
            self.decal(sx, sy, 11, 1, 0.4, 0.6, 0, 10, (250, 220, 90))
        elif t == 49:   # globe
            self.box(sx, sy, 4, (120, 90, 60), 12)
            pygame.draw.circle(s, (70, 130, 210), (sx, sy - 14), 8)
            pygame.draw.circle(s, (80, 170, 100), (sx - 2, sy - 16), 4)
        elif t == F_SIGN:
            pygame.draw.line(s, (120, 85, 50), (sx, sy + 2), (sx, sy - 22), 3)
            pygame.draw.rect(s, (205, 170, 110), (sx - 15, sy - 36, 30, 17), border_radius=2)
            for dy in (-31, -26):
                pygame.draw.line(s, (120, 85, 50), (sx - 10, sy + dy), (sx + 10, sy + dy), 1)
        elif t == 51:   # notice board
            self.side(sx, sy, rot, 2, 0, 14, (120, 85, 50))
            self.side(sx, sy, rot, 2, 14, 48, (190, 150, 100))
            for k, colour in enumerate(((250, 245, 220), (200, 230, 250), (250, 210, 220))):
                self.side(sx, sy, rot, 5 + k * 3, 20 + k * 8, 28 + k * 8, colour)
        elif t == 52:   # guest book
            self.box(sx, sy, 4, (150, 60, 70), 10)
            self.diamond(sx, sy - 5, (245, 240, 225), 12)
        elif t == 2:    # plant
            self.box(sx, sy, 12, (180, 90, 60), 10)
            for dx, dy, r in ((0, -30, 13), (-9, -22, 9), (9, -22, 9)):
                pygame.draw.circle(s, (50, 150 + dy, 70), (sx + dx, sy + dy), r)
        elif t == 16:   # flowers
            self.box(sx, sy, 10, (90, 140, 200), 11)
            for i, (dx, dy) in enumerate(((0, -24), (-7, -18), (7, -18), (-3, -13), (4, -13))):
                pygame.draw.line(s, (60, 140, 70), (sx, sy - 10), (sx + dx, sy + dy), 1)
                pygame.draw.circle(s, CLOTH[(i * 3 + 9) % 16], (sx + dx, sy + dy), 4)
        elif t == 3:    # lamp
            pygame.draw.ellipse(s, (70, 70, 80), (sx - 9, sy - 4, 18, 9))
            pygame.draw.line(s, (90, 90, 100), (sx, sy), (sx, sy - 40), 3)
            pygame.draw.circle(s, (255, 235, 140), (sx, sy - 44), 10)
        elif t == 15:   # candle
            self.box(sx, sy, 14, (240, 235, 220), 13)
            f = int(now * 9) % 3
            pygame.draw.circle(s, (255, 200, 70), (sx, sy - 19 - f), 4)
            pygame.draw.circle(s, (255, 245, 190), (sx, sy - 18 - f), 2)

    def draw_avatar(self, sx, sy, look, now, moving=False, sit=False, emote=0, since=0.0, seed=0):
        s = self.screen
        sx, sy = int(sx), int(sy) - (8 if sit else 0)
        skin, hair = SKIN[look & 7], HAIR[(look >> 3) & 7]
        shirt, pants = CLOTH[(look >> 6) & 15], CLOTH[(look >> 10) & 15]
        style, extra = (look >> 14) & 7, (look >> 17) & 7
        if emote >= E_REACT:            # a reaction is a bubble over the head, drawn separately
            emote = 0
        age = now - since
        if emote == E_WAVE and age > 2.5 or emote == E_JUMP and age > 0.6:
            emote = 0
        s.blit(self.shadow, (sx - 11, sy - 4))
        bob = int(abs((now * 6) % 2 - 1) * 3) if moving else int((now * 0.8 + seed * 0.37) % 2 < 1)   # walking bounce / breathing
        if emote == E_DANCE:
            bob, sx = int(abs((now * 5) % 2 - 1) * 5), sx + (2 if int(now * 5) % 2 else -2)
        elif emote == E_JUMP:
            bob = int(math.sin(age / 0.6 * math.pi) * 22)
        leg = 6 if sit else 14
        swing = 3 if moving and int(now * 6) % 2 else 0
        feet = bob if moving or emote in (E_DANCE, E_JUMP) else 0
        pygame.draw.rect(s, pants, (sx - 6, sy - leg - feet + swing, 5, leg - swing))
        pygame.draw.rect(s, pants, (sx + 1, sy - leg - feet, 5, leg))
        top = sy - leg - bob
        pygame.draw.rect(s, shirt, (sx - 8, top - 16, 16, 17 + (bob - feet)), border_radius=3)
        beat = int(now * 5) % 2
        left_up = emote == E_DANCE and beat
        right_up = emote == E_WAVE or (emote == E_DANCE and not beat)
        pygame.draw.rect(s, skin, (sx - 11, top - 27, 3, 12) if left_up else (sx - 11, top - 14, 3, 11))
        if right_up:
            wig = 2 if emote == E_WAVE and int(now * 8) % 2 else 0
            pygame.draw.rect(s, skin, (sx + 8 + wig, top - 28, 3, 13))
        else:
            pygame.draw.rect(s, skin, (sx + 8, top - 14, 3, 11))
        if extra == 7:      # scarf
            pygame.draw.rect(s, pants, (sx - 8, top - 17, 16, 4), border_radius=2)
            pygame.draw.rect(s, pants, (sx + 3, top - 15, 4, 9))
        if style == 5:      # afro sits behind the head
            pygame.draw.circle(s, hair, (sx, top - 26), 13)
        pygame.draw.circle(s, skin, (sx, top - 23), 9)
        if style == 0:
            pygame.draw.rect(s, hair, (sx - 9, top - 33, 18, 7), border_radius=4)
        elif style in (1, 6):       # long, bob
            pygame.draw.rect(s, hair, (sx - 10, top - 33, 20, 8), border_radius=4)
            drop = 15 if style == 1 else 9
            pygame.draw.rect(s, hair, (sx - 11, top - 29, 4, drop))
            pygame.draw.rect(s, hair, (sx + 7, top - 29, 4, drop))
        elif style == 2:
            pygame.draw.rect(s, hair, (sx - 2, top - 39, 5, 12), border_radius=2)
        elif style == 3:
            pygame.draw.rect(s, shirt, (sx - 9, top - 34, 18, 9), border_radius=4)
            pygame.draw.circle(s, (245, 245, 245), (sx, top - 36), 3)
        elif style == 4:            # ponytail
            pygame.draw.rect(s, hair, (sx - 9, top - 33, 18, 7), border_radius=4)
            pygame.draw.rect(s, hair, (sx - 14, top - 30, 5, 14), border_radius=2)
        elif style == 7:            # spiky
            for dx in (-7, -2, 3):
                pygame.draw.polygon(s, hair, [(sx + dx, top - 30), (sx + dx + 3, top - 40), (sx + dx + 6, top - 30)])
        if (now + seed * 0.7) % 4.2 < 0.14:                     # blink
            pygame.draw.line(s, (20, 20, 20), (sx - 4, top - 23), (sx - 2, top - 23))
            pygame.draw.line(s, (20, 20, 20), (sx + 3, top - 23), (sx + 5, top - 23))
        else:
            pygame.draw.circle(s, (20, 20, 20), (sx - 3, top - 23), 1)
            pygame.draw.circle(s, (20, 20, 20), (sx + 4, top - 23), 1)
        if extra == 1:
            pygame.draw.rect(s, (40, 40, 50), (sx - 6, top - 26, 5, 5), 1)
            pygame.draw.rect(s, (40, 40, 50), (sx + 1, top - 26, 5, 5), 1)
        elif extra == 2:
            pygame.draw.rect(s, (15, 15, 20), (sx - 7, top - 26, 14, 4), border_radius=2)
        elif extra == 3:
            pygame.draw.arc(s, (40, 40, 50), (sx - 10, top - 35, 20, 20), 0, math.pi, 2)
            pygame.draw.rect(s, (40, 40, 50), (sx - 11, top - 27, 4, 7))
            pygame.draw.rect(s, (40, 40, 50), (sx + 7, top - 27, 4, 7))
        elif extra == 4:
            pygame.draw.rect(s, pants, (sx - 9, top - 34, 18, 6), border_radius=3)
            pygame.draw.rect(s, pants, (sx + 2, top - 30, 12, 3))
        elif extra == 5:
            pygame.draw.polygon(s, (250, 210, 60), [(sx - 7, top - 31), (sx - 7, top - 39), (sx - 3, top - 35), (sx, top - 40),
                                                    (sx + 3, top - 35), (sx + 7, top - 39), (sx + 7, top - 31)])
        elif extra == 6:
            pygame.draw.polygon(s, (255, 110, 170), [(sx, top - 33), (sx - 7, top - 38), (sx - 7, top - 29)])
            pygame.draw.polygon(s, (255, 110, 170), [(sx, top - 33), (sx + 7, top - 38), (sx + 7, top - 29)])

    def frame_panel(self, title, height=480):
        s = self.screen
        pygame.draw.rect(s, (36, 28, 60), (W // 2 - 210, 90, 420, height), border_radius=10)
        pygame.draw.rect(s, (255, 150, 210), (W // 2 - 210, 90, 420, height), 2, border_radius=10)
        s.blit(self.font.render(self.fit(self.font, title, 380), True, (255, 150, 210)), (W // 2 - 190, 106))

    def button(self, rect, text, on=False, font=None):
        hot = rect.collidepoint(pygame.mouse.get_pos())
        pygame.draw.rect(self.screen, (255, 150, 210) if on else (110, 80, 160) if hot else (70, 56, 110), rect, border_radius=6)
        t = (font or self.font).render(text, True, (30, 20, 40) if on else (240, 240, 255))
        self.screen.blit(t, (rect.centerx - t.get_width() // 2, rect.centery - t.get_height() // 2))

    def row(self, rect, text, right="", colour=(230, 230, 240)):
        s = self.screen
        if rect.collidepoint(pygame.mouse.get_pos()):
            pygame.draw.rect(s, (70, 56, 110), rect, border_radius=5)
        n = self.font.render(self.fit(self.font, right, rect.w - 90), True, (150, 220, 200))
        s.blit(self.font.render(self.fit(self.font, text, rect.w - n.get_width() - 28), True, colour), (rect.x + 8, rect.y + 5))
        s.blit(n, (rect.right - n.get_width() - 8, rect.y + 5))

    def draw_game(self):
        s = self.screen
        gtype, status, xid, oid, cells = self.games.get(self.panel[1], (G_TTT, 0, 0, 0, [0] * 9))
        self.frame_panel(GAMES[gtype][0].capitalize(), 440)
        who = lambda uid: self.users[uid].name if uid in self.users else ("open seat" if uid == 0 else "someone")
        msg = [f"X to move ({who(xid)})", f"O to move ({who(oid)})", f"X wins - {who(xid)}!", f"O wins - {who(oid)}!", "Draw."][status]
        s.blit(self.font.render(self.fit(self.font, msg, 380), True, (240, 240, 255)), (W // 2 - 190, 134))
        s.blit(self.small.render(self.fit(self.small, f"X (pink): {who(xid)}     O (teal): {who(oid)}", 380), True, (170, 170, 190)), (W // 2 - 190, 156))
        X, O = (255, 150, 210), (150, 220, 200)
        squares = self.game_cells(gtype)
        if gtype == G_CHECKERS:
            board = [0] * 64
            for j, i in enumerate(DARK):
                board[i] = cells[j]
            for i, rect in squares:
                pygame.draw.rect(s, (70, 56, 110) if (i // 8 + i % 8) % 2 else (150, 135, 175), rect)
                if i == self.pick:
                    pygame.draw.rect(s, (255, 240, 150), rect, 3)
                if board[i]:
                    pygame.draw.circle(s, X if board[i] in (1, 3) else O, rect.center, 13)
                    if board[i] > 2:
                        pygame.draw.circle(s, (40, 30, 60), rect.center, 6, 3)
            s.blit(self.small.render("X moves up the board. Click a piece, then where it goes.", True, (170, 170, 190)), (W // 2 - 190, 468))
        elif gtype == G_SHIPS:
            for label, x in ((f"{who(xid)} - O fires here", W // 2 - 190), (f"{who(oid)} - X fires here", W // 2 + 22)):
                s.blit(self.small.render(self.fit(self.small, label, 166), True, (170, 170, 190)), (x, 210))
            for i, rect in squares:
                pygame.draw.rect(s, (50, 80, 130), rect, border_radius=3)
                if cells[i] == 1:
                    pygame.draw.circle(s, (200, 215, 235), rect.center, 3)
                elif cells[i] == 2:
                    pygame.draw.rect(s, (230, 80, 70), rect.inflate(-6, -6), border_radius=3)
                elif cells[i] == 3:
                    pygame.draw.rect(s, (150, 150, 160), rect.inflate(-6, -6), border_radius=3)
            s.blit(self.small.render("Each side hides ships of 3, 2 and 2 squares. Red = hit, dot = miss.", True, (170, 170, 190)), (W // 2 - 190, 420))
        else:
            for i, rect in squares:
                pygame.draw.rect(s, (70, 56, 110), rect, border_radius=6)
                if gtype == G_FOUR:
                    pygame.draw.circle(s, X if cells[i] == 1 else O if cells[i] == 2 else (40, 32, 64), rect.center, 15)
                elif cells[i] == 1:
                    m = rect.inflate(-24, -24)
                    pygame.draw.line(s, X, m.topleft, m.bottomright, 5)
                    pygame.draw.line(s, X, m.topright, m.bottomleft, 5)
                elif cells[i] == 2:
                    pygame.draw.circle(s, O, rect.center, 19, 5)
        for g, rect in self.game_buttons():
            self.button(rect, GAMES[g][0], g == gtype, self.small)

    def status_text(self):
        return f"{self.net.status}   {self.link_text()[1]}   TX {self.net.tx} B   RX {self.net.rx} B"

    def draw_board(self):
        s, t = self.screen, self.panel[1]
        self.frame_panel("Guest book" if self.room.holds(t, (52,)) else "Notice board")
        have = self.net.boards.get(f"{self.room.id}:{tile(*t)}")
        if have is None:
            s.blit(self.font.render("Reading the notes...", True, (200, 200, 220)), (W // 2 - 190, 146))
        elif not have[1]:
            s.blit(self.font.render("No notes yet. Be the first.", True, (200, 200, 220)), (W // 2 - 190, 146))
        for index, (name, day, text), block, cross in self.board_rows():
            pygame.draw.rect(s, (58, 46, 92), block, border_radius=6)
            when = (datetime.date(2026, 1, 1) + datetime.timedelta(days=day)).strftime("%b %d")
            s.blit(self.small.render(self.fit(self.small, f"{name}  -  {when}", 340), True, (255, 150, 210)), (block.x + 8, block.y + 4))
            lines = self.wrap(self.small, text, 350)
            if len(lines) > 2:
                lines = [lines[0], self.fit(self.small, " ".join(lines[1:]), 350)]
            for k, line in enumerate(lines[:2]):
                s.blit(self.small.render(line, True, (235, 235, 245)), (block.x + 8, block.y + 17 + k * 12))
            pygame.draw.rect(s, (110, 80, 160) if cross.collidepoint(pygame.mouse.get_pos()) else (80, 64, 120), cross, border_radius=4)
            s.blit(self.small.render("x", True, (240, 240, 255)), (cross.x + 6, cross.y + 2))
        s.blit(self.small.render("Type a note below and press Enter.  x takes down a note of yours.", True, (170, 170, 190)), (W // 2 - 196, 548))

    def link_text(self):
        """Signal bars (1-4) and a short description of the link."""
        net = self.net
        rssi, snr, q = net.signal()
        rtt = net.link.rtt if net.link and net.link.rtt else None
        parts = []
        if rssi is not None:
            parts.append(f"{rssi:.0f} dBm")
        if snr is not None:
            parts.append(f"SNR {snr:.0f} dB")
        if rtt is not None:
            parts.append(f"RTT {rtt * 1000:.0f} ms" if rtt < 1 else f"RTT {rtt:.1f} s")
        if snr is not None:
            bars = 1 + (snr > -10) + (snr > -3) + (snr > 5)
        elif rtt is not None:
            bars = 1 + (rtt < 4) + (rtt < 1.5) + (rtt < 0.4)
        else:
            bars = 0
        return bars, "  ".join(parts)

    def draw_stats(self, now):
        s, net = self.screen, self.net
        mins = max(0.1, (now - net.since) / 60)
        self.frame_panel(f"Radio traffic - last {mins:.0f} min" if mins >= 1 else "Radio traffic - last minute", 440)
        x, y = W // 2 - 190, 136
        dim, lit = (170, 170, 190), (240, 240, 255)
        for text, dx in (("what", 0), ("sent", 250), ("received", 320)):
            s.blit(self.small.render(text, True, dim), (x + dx, y))
        y += 18
        for i, name in enumerate(CATEGORIES):
            tx, rx = net.stats["tx"][i], net.stats["rx"][i]
            if tx or rx:
                s.blit(self.small.render(name, True, lit), (x, y))
                s.blit(self.small.render(f"{tx} B", True, lit), (x + 250, y))
                s.blit(self.small.render(f"{rx} B", True, lit), (x + 320, y))
                y += 17
        pygame.draw.line(s, (90, 80, 130), (x, y + 2), (x + 380, y + 2))
        y += 7
        air = net.air[0] + net.air[1]
        rows = [("game data", f"{sum(net.stats['tx'])} B", f"{sum(net.stats['rx'])} B", lit),
                ("packets", str(net.packets[0]), str(net.packets[1]), lit),
                ("on the air (estimate)", f"{net.air[0]} B", f"{net.air[1]} B", (255, 230, 140))]
        for name, a, b, colour in rows:
            s.blit(self.small.render(name, True, colour), (x, y))
            s.blit(self.small.render(a, True, colour), (x + 250, y))
            s.blit(self.small.render(b, True, colour), (x + 320, y))
            y += 17
        y += 6
        bars, link = self.link_text()
        rssi, snr, q = net.signal()
        window = net.out.window() if net.out else 0
        notes = [f"Average on the air: {air / mins:.0f} B per minute.",
                 "Every packet costs at least 83 B on the air however little it carries,",
                 "so messages are batched and acknowledgements ride along with them.",
                 f"Batching window: {window:.2f} s ({self.settings['batch']}).   " +
                 (f"Last action confirmed in {net.delay:.2f} s." if net.delay is not None else "Walk somewhere to time the link."),
                 "Link: " + (link or "not connected") + (f"  quality {q:.0f}%" if q is not None else "") +
                 ("" if rssi is not None or not link else "   (no signal readings: not a radio link)")]
        for line in [part for note in notes for part in self.wrap(self.small, note, 384)]:
            if y < 462:                                  # never run into the button below
                s.blit(self.small.render(line, True, dim), (x, y))
            y += 15
        self.button(self.BUTTON, "Reset counters")

    def draw_panel(self, now):
        s = self.screen
        if self.panel == "rooms":
            self.frame_panel("Rooms - click one to visit")
            for rid, (name, count, mine, locked), rect in self.room_rows():
                tag = ("  (yours)" if mine else "") + ("  [locked]" if locked else "") + \
                      ("  - you are here" if self.room and rid == self.room.id else "")
                self.row(rect, name + tag, str(count), (255, 255, 160) if mine else (230, 230, 240))
            if len(self.roomlist) > 16:
                s.blit(self.small.render("more rooms exist - use /go <name>", True, (150, 150, 180)), (W // 2 - 190, 548))
        elif self.panel == "friends":
            self.frame_panel("Friends - click an online friend to join them")
            if not self.friends:
                s.blit(self.font.render("Nobody yet. Add someone with /friend <name>", True, (200, 200, 220)), (W // 2 - 190, 146))
            for (status, rid, name), rect in self.friend_rows():
                where = self.roomlist.get(rid, ("?",))[0] if status == 1 else ""
                info = {0: "offline", 1: f"in {where}", 2: "request sent", 3: "wants to be friends - click to accept"}[status]
                self.row(rect, name, info, (160, 255, 190) if status == 1 else (255, 230, 140) if status == 3 else (170, 170, 190))
        elif self.panel == "chat":
            self.frame_panel("Chat log - scroll with the mouse wheel")
            lines = self.history[max(0, len(self.history) - 18 - self.scroll):len(self.history) - self.scroll]
            for i, (ts, text, colour) in enumerate(lines):
                s.blit(self.small.render(time.strftime("%H:%M", time.localtime(ts)), True, (140, 140, 165)), (W // 2 - 196, 140 + i * 23))
                s.blit(self.small.render(self.fit(self.small, text, 352), True, colour), (W // 2 - 160, 140 + i * 23))
            if not self.history:
                s.blit(self.font.render("Nothing said yet.", True, (200, 200, 220)), (W // 2 - 190, 146))
        elif self.panel == "help":           # wider than the other panels so each tip fits on a line or two
            box = pygame.Rect(W // 2 - 360, 70, 720, 500)
            pygame.draw.rect(s, (36, 28, 60), box, border_radius=10)
            pygame.draw.rect(s, (255, 150, 210), box, 2, border_radius=10)
            s.blit(self.font.render("Help - click anywhere to close", True, (255, 150, 210)), (box.x + 20, box.y + 16))
            y = box.y + 46
            for tip in HELP:
                for k, line in enumerate(self.wrap(self.small, tip.strip(), box.w - 40)):
                    if y < box.bottom - 18:
                        s.blit(self.small.render(line, True, (235, 235, 245) if k == 0 else (200, 200, 220)), (box.x + 20, y))
                    y += 16
                y += 6
        elif self.panel == "stats":
            self.draw_stats(now)
        elif isinstance(self.panel, tuple) and self.panel[0] == "board":
            self.draw_board()
        elif self.panel == "build":
            self.frame_panel("Build menu - pick what right-click does", 480)
            for i, rect in self.tool_rows():
                self.button(rect, TOOLS[i], i == self.sel, self.small)
            s.blit(self.small.render("Ctrl+R turns the next item.  Ctrl+Z undoes a step.  Esc leaves build mode.", True, (170, 170, 190)), (W // 2 - 200, 548))
        elif self.panel == "look":
            self.frame_panel(f"Your avatar - {self.net.name}", 430)
            s.blit(self.small.render("Saved on this computer. Change your name with /name <new name>.", True, (170, 170, 190)), (W // 2 - 190, 124))
            look = self.net.look
            self.draw_avatar(W // 2 - 130, 300, look, now)
            self.draw_avatar(W // 2 - 130, 390, look, now, emote=E_DANCE)
            for (label, shift, bits, options), left, right in self.look_rows():
                v = (look >> shift) & ((1 << bits) - 1)
                self.button(left, "<")
                self.button(right, ">")
                s.blit(self.small.render(label, True, (200, 200, 220)), (left.right + 10, left.y - 2))
                if isinstance(options[0], tuple):
                    pygame.draw.rect(s, options[v], (left.right + 10, left.y + 12, 100, 14), border_radius=4)
                else:
                    s.blit(self.font.render(options[v], True, (240, 240, 255)), (left.right + 10, left.y + 12))
            self.button(self.BUTTON, "Done")
        elif isinstance(self.panel, tuple):
            self.draw_game()

    def light(self):
        """(tint colour with alpha, or None) for the time of day on this computer's clock."""
        mode = self.settings["light"]
        if mode == "auto":
            hour = time.localtime().tm_hour
            mode = "night" if hour >= 21 or hour < 5 else "dusk" if hour >= 18 or hour < 7 else "day"
        return {"night": (12, 16, 60, 105), "dusk": (255, 130, 50, 30)}.get(mode)

    def draw_preview(self, hover, now):
        """A see-through copy of what a right-click would do here."""
        r = self.room
        if self.panel or not r.inside(*hover) or hover in r.doors or hover in r.portals:
            return
        sx, sy = self.to_screen(*hover)
        items = r.furni.get(hover)
        g = self.ghost
        g.fill((0, 0, 0, 0))
        real, self.screen = self.screen, g
        if self.sel is None:
            return
        if self.sel < len(FURNI) and hover not in r.walls and (not items or r.can_stack(hover, self.sel)):
            lift = SURFACE_H.get(itype(items[0]), 0) if items else 0
            self.draw_item(80, 140 - lift, item(self.sel, self.rot), now)
        elif self.sel == T_WALL and not items and hover not in r.walls:
            self.box(80, 140, 60, shade(WALLS[(r.style >> 3) & 7], 1.25), 0)
        elif self.sel == T_PAINT and hover not in r.walls and self.paint:
            self.diamond(80, 140, FLOORS[self.paint - 1])
        elif self.sel == T_DOOR and not items and hover not in r.walls:
            self.diamond(80, 140, (90, 200, 170))
        elif self.sel == T_PORTAL and not items and hover not in r.walls:
            self.diamond(80, 140, (190, 120, 255))
        self.screen = real
        g.set_alpha(150)
        self.screen.blit(g, (sx - 80, sy - 140))

    def draw_scene(self, now):
        """The room itself, drawn on the scene surface (before zoom)."""
        s, r = self.screen, self.room
        s.fill((24, 18, 40))
        floor, wall = FLOORS[r.style & 7], WALLS[(r.style >> 3) & 7]
        for x in range(r.w):
            a, b = self.to_screen(x - 0.5, -0.5), self.to_screen(x + 0.5, -0.5)
            pygame.draw.polygon(s, wall, [a, b, (b[0], b[1] - 84), (a[0], a[1] - 84)])
            pygame.draw.polygon(s, shade(wall, 0.8), [a, b, (b[0], b[1] - 7), (a[0], a[1] - 7)])      # skirting board
        for y in range(r.h):
            a, b = self.to_screen(-0.5, y - 0.5), self.to_screen(-0.5, y + 0.5)
            pygame.draw.polygon(s, shade(wall, 0.75), [a, b, (b[0], b[1] - 84), (a[0], a[1] - 84)])
            pygame.draw.polygon(s, shade(wall, 0.6), [a, b, (b[0], b[1] - 7), (a[0], a[1] - 7)])
        hover = self.to_tile(*pygame.mouse.get_pos())
        lights = []
        for y in range(r.h):
            for x in range(r.w):
                if (x, y) in r.walls:
                    continue
                base = FLOORS[r.paint[(x, y)] - 1] if (x, y) in r.paint else floor
                col = shade(base, 0.93) if (x + y) % 2 else base
                if (x, y) in r.doors:
                    col = (90, 200, 170)
                elif (x, y) in r.portals:
                    col = (190, 120, 255)
                sx, sy = self.to_screen(x, y)
                self.diamond(sx, sy, col, border=shade(base, 0.75))
                items = r.furni.get((x, y))
                if items and itype(items[0]) in FLAT:
                    self.draw_flat(sx, sy, items[0], now)
                if (x, y) == hover and not self.panel:
                    pygame.draw.polygon(s, (255, 255, 255), [(sx, sy - TH), (sx + TW, sy), (sx, sy + TH), (sx - TW, sy)], 2)
        things = [(x + y, 0, ("wall", x, y)) for (x, y) in r.walls]
        things += [(x + y, 0, ("furni", x, y, v)) for (x, y), v in r.furni.items()]
        for u in self.users.values():
            (fx, fy), moving = u.where(now)
            things.append((fx + fy, 1, ("user", u, fx, fy, moving)))
        names, words, reacts = [], [], []
        me = self.users.get(self.me)
        me_tile = me.tile(now) if me else None
        for _, _, th in sorted(things, key=lambda k: (k[0], k[1])):
            if th[0] == "wall":
                self.box(*self.to_screen(th[1], th[2]), 60, shade(wall, 1.25), 0)
            elif th[0] == "furni":
                sx, sy = self.to_screen(th[1], th[2])
                for i, b in enumerate(th[3]):
                    lift = SURFACE_H.get(itype(th[3][0]), 0) if i else 0
                    if itype(b) not in FLAT:
                        self.draw_item(sx, sy - lift, b, now)
                    if itype(b) in GLOW or (itype(b) == F_JUKEBOX and r.track):
                        lights.append((sx, sy - lift - GLOW.get(itype(b), 24)))
                    if itype(b) == F_SIGN and (th[1], th[2]) in r.signs:
                        near = me_tile and max(abs(me_tile[0] - th[1]), abs(me_tile[1] - th[2])) <= 2
                        if near or hover == (th[1], th[2]):  # read a sign by standing near it or pointing at it
                            words.append((r.signs[(th[1], th[2])], sx, sy - lift - 56))
            else:
                u, fx, fy, moving = th[1:]
                sx, sy = self.to_screen(fx, fy)
                sit = not moving and r.seat(u.pos)
                self.draw_avatar(sx, sy, u.look, now, moving, sit, u.emote, u.emote_start, u.id)
                names.append((u.name, sx, sy - (8 if sit else 0) + 6, (255, 255, 160) if u.id == self.me else (230, 230, 240)))
                if u.emote >= E_REACT and now - u.emote_start < 3:
                    reacts.append((u.emote - E_REACT, int(sx), int(sy) - (8 if sit else 0) - 66))
        if not self.panel:
            self.draw_preview(hover, now)
        tint = self.light()
        if tint:
            veil = pygame.Surface((W, H), pygame.SRCALPHA)
            veil.fill(tint)
            s.blit(veil, (0, 0))
            if tint[3] > 60:                 # night: lamps, screens and fires light their corner
                for lx, ly in lights:
                    s.blit(self.glow, (lx - 75, ly - 75), special_flags=pygame.BLEND_RGB_ADD)
        for name, sx, sy, colour in names:   # after the lighting, so they stay readable
            label = self.small.render(name, True, colour)
            s.blit(label, (int(sx) - label.get_width() // 2, int(sy)))
        for text, sx, sy in words:           # what a nearby sign says
            lab = self.small.render(text, True, (60, 40, 20))
            sx = max(lab.get_width() // 2 + 8, min(W - lab.get_width() // 2 - 8, sx))
            pygame.draw.rect(s, (240, 220, 170), (sx - lab.get_width() // 2 - 6, sy - 3, lab.get_width() + 12, 18), border_radius=5)
            pygame.draw.rect(s, (120, 85, 50), (sx - lab.get_width() // 2 - 6, sy - 3, lab.get_width() + 12, 18), 1, border_radius=5)
            s.blit(lab, (sx - lab.get_width() // 2, sy))
        for kind, sx, sy in reacts:          # quick reactions over people's heads
            pygame.draw.rect(s, (255, 255, 255), (sx - 17, sy, 34, 20), border_radius=9)
            pygame.draw.polygon(s, (255, 255, 255), [(sx - 4, sy + 19), (sx + 4, sy + 19), (sx, sy + 25)])
            if kind == 0:
                for dx in (-4, 4):
                    pygame.draw.circle(s, (235, 60, 90), (sx + dx, sy + 8), 5)
                pygame.draw.polygon(s, (235, 60, 90), [(sx - 9, sy + 9), (sx + 9, sy + 9), (sx, sy + 18)])
            else:
                text, colour = [None, ("ha!", (230, 150, 30)), ("yes!", (50, 160, 90)), ("wow", (200, 80, 200)), (":(", (70, 110, 200)),
                                ("?", (60, 60, 80)), ("clap", (200, 120, 40)), ("zzz", (110, 110, 150))][kind]
                lab = self.small.render(text, True, colour)
                s.blit(lab, (sx - lab.get_width() // 2, sy + 4))
        # door signs: all of them in a small room, only the one you point at when there are many
        crowded = len(r.doors) + len(r.portals) > 4
        signs = [((x, y), f"> {self.roomlist.get(t, ('?',))[0]}", (20, 60, 50)) for (x, y), t in r.doors.items()]
        signs += [((x, y), f">> {name or 'world ' + addr.hex()[:6]}", (50, 20, 90)) for (x, y), (addr, name) in r.portals.items()]
        for pos, text, colour in signs:
            if crowded and pos != hover:
                continue
            sx, sy = self.to_screen(*pos)
            lab = self.small.render(text, True, colour)
            sx = max(lab.get_width() // 2 + 8, min(W - lab.get_width() // 2 - 8, sx))
            if crowded or tint:
                pygame.draw.rect(s, (235, 250, 245), (sx - lab.get_width() // 2 - 5, sy - 8, lab.get_width() + 10, 16), border_radius=6)
            s.blit(lab, (sx - lab.get_width() // 2, sy - 5))

    def draw(self):
        now = time.time()
        win, r = self.window, self.room
        self.screen = win
        if r is None:
            win.fill((24, 18, 40))
            t = self.big.render("HOPSPACE", True, (255, 120, 200))
            win.blit(t, (W // 2 - t.get_width() // 2, H // 2 - 50))
            t = self.font.render(self.net.status, True, (200, 200, 220))
            win.blit(t, (W // 2 - t.get_width() // 2, H // 2))
            self.view = (1, 0, 0)
        else:
            z = self.settings["zoom"]
            me = self.users.get(self.me)
            if z > 1 and me:             # zoomed in: keep our own avatar in the middle
                (fx, fy), _ = me.where(now)
                ax, ay = self.to_screen(fx, fy)
                self.view = (z, W / 2 - ax * z, (H - 36) / 2 - (ay - 20) * z)
            else:
                self.view = (1, 0, 0)
            self.screen = self.scene
            self.draw_scene(now)
            self.screen = win
            if self.view[0] == 1:
                win.blit(self.scene, (0, 0))
            else:
                win.fill((24, 18, 40))
                win.blit(pygame.transform.scale(self.scene, (int(W * z), int(H * z))), (int(self.view[1]), int(self.view[2])))
            self.bubbles = [b for b in self.bubbles if now - b[3] < 14 and b[2] > 54]
            for lines, bx, by, _ in self.bubbles:
                w = max(self.font.size(line)[0] for line in lines) + 16
                tall = 6 + 16 * len(lines)
                bx = max(4, min(W - w - 4, int(bx * self.view[0] + self.view[1] - w / 2)))
                pygame.draw.rect(win, (255, 255, 255), (bx, by, w, tall), border_radius=10)
                pygame.draw.rect(win, (60, 60, 80), (bx, by, w, tall), 1, border_radius=10)
                for k, line in enumerate(lines):
                    win.blit(self.font.render(line, True, (20, 20, 30)), (bx + 8, by + 4 + k * 16))
            tags = ("  [locked]" if r.locked else "") + ("  [quiet]" if self.quiet else "")
            room_for_head = W - 60 - self.small.size(self.status_text())[0]
            head = self.font.render(self.fit(self.font, f"{self.world}  /  {r.name}{tags}  ({len(self.users)} here)", room_for_head),
                                    True, (255, 150, 210))
            pygame.draw.rect(win, (24, 18, 40), (0, 0, head.get_width() + 20, 24))
            win.blit(head, (10, 8))
            for panel, rect, label in self.toolbar():
                self.button(rect, label, panel == self.panel, self.small)
            if self.panel:
                self.draw_panel(now)
        # HUD
        bars, link = self.link_text()
        stat = self.small.render(self.fit(self.small, self.status_text(), W - 60), True, (150, 150, 180))
        win.blit(stat, (W - stat.get_width() - 10, 10))
        for i in range(4):                   # signal bars: from the radio's SNR, else from round-trip time
            colour = ((230, 90, 80), (240, 180, 70), (150, 220, 120), (120, 230, 160))[max(0, bars - 1)] if i < bars else (70, 66, 96)
            pygame.draw.rect(win, colour, (W - stat.get_width() - 34 + i * 5, 19 - i * 3, 4, 3 + i * 3))
        lines = [(part, c) for t, c, born in self.log if now - born < 20 for part in self.wrap(self.font, t, W - 24)][-10:]
        for i, (t, c) in enumerate(lines):
            y = H - 44 - (len(lines) - i) * 20
            back = pygame.Surface((self.font.size(t)[0] + 12, 20), pygame.SRCALPHA)
            back.fill((24, 18, 40, 190))                 # keeps the line readable over the room or a panel
            win.blit(back, (4, y - 2))
            win.blit(self.font.render(t, True, c), (10, y))
        pygame.draw.rect(win, (40, 32, 64), (0, H - 36, W, 36))
        cursor = "_" if int(now * 2) % 2 else " "
        typing = self.text
        if self.sel is None:
            tip = self.small.render("Build button (or Tab) to decorate", True, (130, 130, 160))
            if r is not None and not self.panel:
                for i, rect, label in self.react_bar():
                    self.button(rect, label, False, self.small)
        else:
            tool = TOOLS[self.sel]
            if self.sel == T_DOOR and self.door_to in self.roomlist:
                tool += " to " + self.roomlist[self.door_to][0]
            facing = f", facing {'NW NE SE SW'.split()[self.rot]}" if self.sel < len(FURNI) else ""
            tip = self.small.render(f"BUILD: right-click places [{tool}]{facing}  -  Esc exits", True, (150, 220, 200))
            if r is not None and not self.panel:
                for what, rect, label in self.build_bar():
                    self.button(rect, label, False, self.small)
        room_to_type = W - 40 - tip.get_width()          # the chat line stops short of the hint on its right
        while typing and self.font.size("> " + typing + "_")[0] > room_to_type:
            typing = typing[1:]                          # long line: show its end, where the cursor is
        win.blit(self.font.render("> " + typing + cursor, True, (240, 240, 255)), (10, H - 26))
        win.blit(tip, (W - tip.get_width() - 10, H - 24))
        if self.sel == T_PAINT and r is not None and not self.panel:
            for c, rect in self.swatches():
                pygame.draw.rect(win, FLOORS[c - 1] if c else (30, 24, 48), rect, border_radius=4)
                pygame.draw.rect(win, (255, 255, 255) if c == self.paint else (90, 90, 110), rect, 2, border_radius=4)
                if c == 0:
                    pygame.draw.line(win, (200, 80, 80), rect.topleft, rect.bottomright, 2)
        pygame.display.flip()

    def step(self):
        now = time.time()
        self.net.pump()
        if self.retry_at and now > self.retry_at:
            self.retry_at = 0
            self.net.reconnect(self.retry_room)
        for op, p in self.net.poll():
            self.handle(op, p)
        for e in pygame.event.get():
            self.on_event(e)
        if self.walks and now - self.walk_sent > 20 and self.room:
            self.walks = []                  # the server never confirmed that walk: get back in step
            self.net.send(C_GOTO, bytes([self.room.id]))
        me = self.users.get(self.me) if self.room else None
        if me:
            _, moving = me.where(now)
            steps = int((now - me.start) / STEP_TIME) if moving else 0
            if moving and steps != self.steps:
                self.audio.effect("step")
            self.steps = steps
            # stepping onto a door to another world takes us there
            if self.was_moving and not moving and me.pos in self.room.portals:
                addr, name = self.room.portals[me.pos]
                self.say("Travelling to another world...  (/back returns)")
                self.net.travel(addr, name or None)
            self.was_moving = moving
        self.draw()

    def run(self):
        while self.running:
            self.step()
            self.clock.tick(30)
        self.stash()
        self.net.close()
        pygame.quit()


def load_look(name):
    saved = load_json(f"look_{name}.json", {})
    if isinstance(saved.get("look"), int):
        return saved["look"] & 0xFFFFF
    return random.Random(zlib.crc32(name.encode())).getrandbits(17)    # random body and hair, no accessory


def save_look(name, look):
    save_json(f"look_{name}.json", {"look": look})
    if load_json("profile.json", {}).get("name") == name:
        save_profile(look=look)


def save_profile(**changes):
    """profile.json remembers who you are between runs: name, avatar and the last world."""
    save_json("profile.json", {**load_json("profile.json", {}), **changes})


def load_identity(name):
    """One key for this player, whatever they are called. Older installs kept one per name."""
    os.makedirs(HOME, exist_ok=True)
    path, old = os.path.join(HOME, "key"), os.path.join(HOME, f"key_{name}")
    if os.path.exists(path):
        return RNS.Identity.from_file(path)
    identity = RNS.Identity.from_file(old) if os.path.exists(old) else RNS.Identity()
    identity.to_file(path)
    return identity


def ask_name():
    """First run: a small window asking what to be called."""
    pygame.display.init()
    pygame.font.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Hopspace")
    pygame.key.set_repeat(400, 40)
    big, font, small = pygame.font.Font(None, 36), pygame.font.Font(None, 28), pygame.font.Font(None, 18)
    text, clock = "", pygame.time.Clock()
    while True:
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                raise SystemExit
            if e.type == pygame.KEYDOWN:
                name = clean_text(text, MAX_NAME).replace(" ", "_")
                if e.key == pygame.K_RETURN and name:
                    return name
                if e.key == pygame.K_BACKSPACE:
                    text = text[:-1]
                elif e.unicode and e.unicode.isprintable() and len(text.encode()) < MAX_NAME:
                    text += e.unicode
        screen.fill((24, 18, 40))
        for surf, y in ((big.render("HOPSPACE", True, (255, 120, 200)), 210),
                        (small.render(f"What should people call you? (up to {MAX_NAME} letters)  Press Enter when done.", True, (200, 200, 220)), 270),
                        (font.render(text + ("_" if int(time.time() * 2) % 2 else " "), True, (240, 240, 255)), 310),
                        (small.render("It is saved on this computer, and you can change it later with /name.", True, (140, 140, 165)), 360)):
            screen.blit(surf, (W // 2 - surf.get_width() // 2, y))
        pygame.display.flip()
        clock.tick(30)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Hopspace client")
    ap.add_argument("address", nargs="?", help="world address (hex); omit to return to the last world you gave")
    ap.add_argument("--name", default=None, help="your name (asked on first run, then remembered)")
    ap.add_argument("--any", action="store_true", help="join the first world heard announcing, not the last one used")
    ap.add_argument("--config", default=None, help="Reticulum config directory")
    a = ap.parse_args()
    profile = load_json("profile.json", {})
    address = None
    given = a.address or (None if a.any else profile.get("world"))
    if given:
        try:
            address = bytes.fromhex(given.strip().strip("<>"))
            assert len(address) == 16
        except (ValueError, AssertionError):
            raise SystemExit("The world address should be the 32 hex characters the server prints.")
    name = clean_text(a.name or profile.get("name") or "", MAX_NAME).replace(" ", "_") or ask_name()
    look = profile["look"] if isinstance(profile.get("look"), int) and name == profile.get("name") else load_look(name)
    save_profile(name=name, look=look, **({"world": address.hex()} if a.address else {}))
    batch = load_json("settings.json", {}).get("batch", "auto")
    Net.batch = batch if isinstance(batch, (int, float)) else None
    net = Net(name, look & 0xFFFFF, address, a.config, identity=load_identity(name))
    Game(net).run()

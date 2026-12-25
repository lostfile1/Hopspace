#!/usr/bin/env python3
"""Hopspace client - isometric player-built rooms over Reticulum.

    python3 client.py --name Zed                 # joins the first world it hears announce
    python3 client.py --name Zed <world address> # joins a specific world

Rooms, Avatar, Friends and Build have buttons at the top of the window; F1-F4 and
Ctrl+1-4 open the same panels.  /help lists every command.
Left click: walk, or use a jukebox / game table.  Type + Enter: chat.
"""
import argparse, array, json, math, os, queue, random, threading, time, zlib
import pygame
import RNS
from protocol import *

W, H = 960, 640
TW, TH = 32, 16  # half tile width / height
HOME = os.path.expanduser("~/.hopspace")

TOOLS = [FURNI[i][0] for i in sorted(FURNI)] + ["wall", "door", "world door", "paint", "rotate"]
T_WALL, T_DOOR, T_PORTAL, T_PAINT, T_ROTATE = range(len(FURNI), len(FURNI) + 5)
SURFACE_H = {1: 20, 10: 22, 12: 26}     # how high a stacked item sits on each surface

SKIN = [(255, 219, 172), (241, 194, 125), (224, 172, 105), (198, 134, 66), (141, 85, 36), (255, 205, 180), (120, 72, 40), (233, 185, 149)]
HAIR = [(40, 30, 20), (120, 70, 20), (230, 200, 90), (190, 60, 40), (90, 90, 100), (255, 90, 200), (60, 200, 220), (240, 240, 240)]
CLOTH = [(220, 60, 60), (60, 120, 220), (60, 180, 90), (240, 190, 40), (160, 80, 200), (240, 130, 40), (40, 200, 200), (240, 240, 240),
         (50, 50, 60), (255, 120, 170), (120, 90, 60), (100, 140, 60), (30, 60, 120), (180, 180, 190), (130, 30, 50), (90, 220, 150)]
FLOORS = [(162, 150, 120), (120, 150, 172), (128, 170, 118), (192, 132, 110), (92, 92, 112), (222, 200, 222), (64, 142, 152), (204, 182, 92)]
WALLS = [(88, 74, 130), (132, 80, 82), (70, 112, 100), (110, 110, 122), (150, 120, 72), (60, 82, 142), (150, 90, 140), (52, 52, 62)]
RUGS = [((200, 70, 90), (240, 190, 90)), ((60, 110, 190), (220, 230, 250)), ((70, 150, 90), (230, 220, 140)), ((120, 70, 160), (250, 170, 210))]
# avatar look bits: (label, shift, bits, palette)
LOOK_PARTS = [("Skin", 0, 3, SKIN), ("Hair colour", 3, 3, HAIR), ("Hair style", 14, 2, None), ("Shirt", 6, 4, CLOTH), ("Pants", 10, 4, CLOTH)]
HAIR_STYLES = ["short", "long", "mohawk", "beanie"]
# jukebox tunes: semitones from A4, None = rest
TUNES = [
    (0.16, [0, 3, 7, 12, 7, 3, 0, None, -2, 2, 5, 10, 5, 2, -2, None]),
    (0.14, [0, 4, 7, 4, 5, 9, 12, 9, 7, 4, 0, None, 2, 5, 9, None]),
    (0.26, [0, None, 7, None, 5, None, 3, None, 0, None, -5, None, -2, None, 0, None]),
    (0.11, [0, 2, 3, 5, 7, 8, 10, 12, 10, 8, 7, 5, 3, 2, 0, None]),
]
HELP = [
    "Panels: buttons at the top, F1-F4, Ctrl+1-4, or /rooms /avatar /friends /build",
    "/go <room>  /home  /sync  /address  /back  /quit",
    "/wave /dance /jump    /w <name> <msg> whispers    /friend <name>  /unfriend <name>",
    "Build: /create <name> [w h]  /delete  /floor  /walls  /door <room>  /portal <address> [room]",
    "Right click uses the chosen tool (Tab, wheel or F4). Small items stack on tables.",
    "Owner: /kick /ban /unban /allow /disallow <name>   /lock  /unlock  /limit <n>",
]


def shade(c, k):
    return tuple(min(255, int(v * k)) for v in c)


class Audio:
    """Square-wave chiptunes for the jukebox, generated here - nothing is sent over the air."""

    def __init__(self):
        self.sounds, self.playing = {}, 0
        try:
            pygame.mixer.init(22050, -16, 1, 512)
            self.ok = True
        except pygame.error:
            self.ok = False

    def build(self, track):
        step, notes = TUNES[track - 1]
        n = int(22050 * step)
        buf = array.array("h")
        for note in notes:
            if note is None:
                buf.extend([0] * n)
                continue
            period = 22050 / (440 * 2 ** (note / 12))
            for i in range(n):
                amp = 4200 * (1 - i / n) ** 0.7
                buf.append(int(amp if (i % period) < period / 2 else -amp))
        return pygame.mixer.Sound(buffer=buf.tobytes())

    def play(self, track):
        if not self.ok or track == self.playing:
            self.playing = track
            return
        pygame.mixer.stop()
        self.playing = track
        if track:
            if track not in self.sounds:
                self.sounds[track] = self.build(track)
            self.sounds[track].play(-1)


class Net:
    """All Reticulum work; talks to the game through a thread-safe queue."""

    aspect_filter = f"{APP_NAME}.{ASPECT}"   # announce handler interface

    def __init__(self, name, look, dest_hash=None, configdir=None, identity=None):
        self.name, self.look, self.dest_hash = name, look, dest_hash
        self.events = queue.Queue()
        self.status = "starting Reticulum..."
        self.link, self.out = None, None
        self.tx = self.rx = 0
        self.gen = 0                 # bumps on every (re)connect so stale callbacks are ignored
        self.history = []            # worlds we came from, for /back
        self.pending_room = None     # room to enter after arriving in another world
        if configdir is not False:
            self.rns = RNS.Reticulum(configdir)
        # a persistent key proves who you are: your rooms and friends follow it
        os.makedirs(HOME, exist_ok=True)
        idfile = os.path.join(HOME, f"key_{name}")
        if identity:
            self.identity = identity
        elif os.path.exists(idfile):
            self.identity = RNS.Identity.from_file(idfile)
        else:
            self.identity = RNS.Identity()
            self.identity.to_file(idfile)
        RNS.Transport.register_announce_handler(self)
        threading.Thread(target=self.connect, args=(0,), daemon=True).start()

    def received_announce(self, destination_hash, announced_identity, app_data):
        if self.dest_hash is None:
            self.dest_hash = destination_hash

    def connect(self, gen):
        if self.dest_hash is None:
            self.status = "listening for a world announce..."
            while self.dest_hash is None:
                time.sleep(0.2)
        h = self.dest_hash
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
        self.out = Outbox(link)
        self.out.channel.add_message_handler(lambda m: self.on_message(m, gen))
        self.status = "connected"
        # prove we hold our key by signing this link's unique id
        self.send(C_HELLO, bytes([self.look >> 8, self.look & 255]) + self.identity.get_public_key()
                  + self.identity.sign(link.link_id) + self.name.encode()[:MAX_NAME])

    def on_down(self, gen):
        if gen != self.gen:
            return
        self.status = "link lost - reconnecting..."
        self.link = self.out = None
        self.events.put((None, b"lost"))

    def on_message(self, msg, gen):
        if gen == self.gen:
            self.rx += len(msg.data)
            for op, p in unpack(msg.data):
                self.events.put((op, p))
        return True

    def send(self, op, payload=b""):
        if self.out:                 # queued here, sent by pump() on the main thread
            self.out.add(frame(op, payload))

    def pump(self):
        if self.out:
            self.out.pump()
            self.tx = self.out.sent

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


class Game:
    def __init__(self, net):
        pygame.display.init()
        pygame.font.init()
        self.net = net
        self.audio = Audio()
        self.screen = pygame.display.set_mode((W, H))
        pygame.display.set_caption("Hopspace")
        pygame.key.set_repeat(400, 40)
        self.font = pygame.font.Font(None, 20)
        self.small = pygame.font.Font(None, 16)
        self.big = pygame.font.Font(None, 36)
        self.clock = pygame.time.Clock()
        self.room = None
        self.locked = False
        self.users = {}
        self.me = None
        self.world = ""
        self.roomlist = {}      # id -> (name, count, mine, locked)
        self.friends = []       # (status, room id, name)
        self.games = {}         # tile -> (board, status, x id, o id)
        self.bubbles = []       # [text, x, y, born]
        self.log = []           # (text, colour, time)
        self.text = ""
        self.sel = 0
        self.paint = 1
        self.last_walk = 0
        self.door_to = None     # room id the door tool points at
        self.portal_to = None   # (world address, room name) for the world door tool
        self.panel = None       # None | "rooms" | "friends" | "look" | "build" | ("game", tile)
        self.was_moving = False
        self.retry_at, self.retry_room = 0, None   # automatic reconnect after a dropped link
        self.held = set()       # shortcut keys currently down, so holding one acts once
        self.running = True

    # --- coordinates ----------------------------------------------------
    def origin(self):
        r = self.room
        return W // 2 - (r.w - r.h) * TW // 2, 170

    def to_screen(self, x, y):
        ox, oy = self.origin()
        return ox + (x - y) * TW, oy + (x + y) * TH

    def to_tile(self, mx, my):
        ox, oy = self.origin()
        a, b = (mx - ox) / TW, (my - oy) / TH
        return round((a + b) / 2), round((b - a) / 2)

    # --- network events -------------------------------------------------
    def say(self, text, colour=(255, 230, 140)):
        self.log.append((text, colour, time.time()))
        self.log = self.log[-7:]

    def handle(self, op, p):
        now = time.time()
        if op is None:
            if p == b"lost":             # the radio link dropped: come back to the same room
                self.retry_at = now + 3
                self.retry_room = self.room.name if self.room else self.retry_room
            self.room, self.users, self.panel = None, {}, None
            self.audio.play(0)
        elif op == S_WELCOME:
            self.me, self.world = p[0], p[1:].decode("utf-8", "ignore")
            if self.net.pending_room:
                self.net.send(C_CMD, f"go {self.net.pending_room}".encode())
                self.net.pending_room = None
        elif op == S_ROOM:
            self.room, flags = Room.decode(p)
            self.locked = bool(flags & 1)
            self.users, self.bubbles, self.games = {}, [], {}
            if isinstance(self.panel, tuple):
                self.panel = None
            self.audio.play(self.room.track)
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
        elif op == S_NOTICE:
            self.say(p.decode("utf-8", "ignore"))
        elif op == S_WHISPER:
            n = p[1]
            who, msg = p[2:2 + n].decode("utf-8", "ignore"), p[2 + n:].decode("utf-8", "ignore")
            self.say(f"[to {who}] {msg}" if p[0] else f"[{who} whispers] {msg}", (255, 150, 210))
        elif self.room is None:
            return
        elif op == S_FURNI:
            for i in range(0, len(p) - 1, 2):
                self.room.furni.setdefault(untile(p[i + 1]), []).append(p[i])
        elif op == S_UNFURNI:
            items = self.room.furni.get(untile(p[0]))
            if items:
                items.pop()
                if not items:
                    del self.room.furni[untile(p[0])]
                    self.games.pop(untile(p[0]), None)
        elif op == S_ROTATE:
            items = self.room.furni.get(untile(p[0]))
            if items:
                items[-1] = p[1]
        elif op == S_PAINT:
            for i in range(0, len(p) - 1, 2):
                if p[i + 1]:
                    self.room.paint[untile(p[i])] = p[i + 1]
                else:
                    self.room.paint.pop(untile(p[i]), None)
        elif op == S_STYLE:
            self.room.style = p[0]
        elif op == S_WALL:
            (self.room.walls.add if p[1] else self.room.walls.discard)(untile(p[0]))
        elif op == S_DOOR:
            if p[1] == NO_ROOM:
                self.room.doors.pop(untile(p[0]), None)
                self.room.portals.pop(untile(p[0]), None)
            else:
                self.room.doors[untile(p[0])] = p[1]
                if p[1] not in self.roomlist:
                    self.net.send(C_LIST)        # a door to a room we have not heard of yet
        elif op == S_PORTAL:
            self.room.portals[untile(p[0])] = (bytes(p[1:17]), p[17:].decode("utf-8", "ignore"))
        elif op == S_JOIN:
            self.users[p[0]] = Avatar(p[0], p[5:].decode("utf-8", "ignore"), (p[2] << 8) | p[3], untile(p[1]), p[4])
        elif op == S_LEAVE:
            self.users.pop(p[0], None)
        elif op == S_WALK:
            u = self.users.get(p[0])
            if u:
                u.pos, u.emote = untile(p[1]), 0
                u.path, u.start = self.room.find_path(u.pos, untile(p[2])), now
        elif op == S_LOOK:
            if p[0] in self.users:
                self.users[p[0]].look = (p[1] << 8) | p[2]
        elif op == S_EMOTE:
            if p[0] in self.users:
                self.users[p[0]].emote, self.users[p[0]].emote_start = p[1], now
        elif op == S_JUKE:
            self.room.track = p[0]
            self.audio.play(p[0])
        elif op == S_GAME:
            bits = p[1] | (p[2] << 8) | (p[3] << 16)
            self.games[untile(p[0])] = ([(bits >> (2 * i)) & 3 for i in range(9)], p[4], p[5], p[6])
        elif op == S_CHAT:
            u = self.users.get(p[0])
            if u:
                (fx, fy), _ = u.where(now)
                sx, _ = self.to_screen(fx, fy)
                for b in self.bubbles:
                    b[2] -= 26
                self.bubbles.append([f"{u.name}: {p[1:].decode('utf-8', 'ignore')}", sx, 118, now])

    # --- commands -------------------------------------------------------
    def find_room(self, arg):
        a = arg.strip().lower()
        hits = [rid for rid, v in self.roomlist.items() if v[0].lower() == a] or \
               [rid for rid, v in self.roomlist.items() if a and v[0].lower().startswith(a)]
        return hits[0] if hits else None

    def toolbar(self):
        names = [("Rooms F1", "rooms"), ("Avatar F2", "look"), ("Friends F3", "friends"), ("Build F4", "build"), ("Help", "help")]
        return [(panel, pygame.Rect(10 + i * 88, 27, 84, 20), label) for i, (label, panel) in enumerate(names)]

    def open_panel(self, name):
        if name == "help":
            for line in HELP:
                self.say(line, (150, 220, 200))
            return
        self.panel = None if self.panel == name else name
        if self.panel == "rooms":
            self.net.send(C_LIST)        # ask for fresh visitor counts
        elif self.panel == "friends":
            self.net.send(C_FRIENDS)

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
                w, h = min(int(parts[-2]), 255), min(int(parts[-1]), 255)
                parts = parts[:-2]
            send(C_CREATE, bytes([w, h]) + " ".join(parts).encode()[:16])
        elif cmd == "delete":
            send(C_DELETE)
        elif cmd == "home":
            mine = [rid for rid, v in self.roomlist.items() if v[2]]
            if mine:
                send(C_GOTO, bytes([mine[0]]))
            else:
                self.say("make a room first: /create <name> [width height]")
        elif cmd in ("rooms", "friends", "build", "help"):
            self.open_panel(cmd)
        elif cmd in ("avatar", "look"):
            self.open_panel("look")
        elif cmd in ("floor", "walls") and self.room:
            st = self.room.style
            st = (st & 0x38) | ((st + 1) & 7) if cmd == "floor" else (st & 7) | ((((st >> 3) + 1) & 7) << 3)
            send(C_STYLE, bytes([st]))
        elif cmd in ("wave", "dance", "jump"):
            e = {"wave": E_WAVE, "dance": E_DANCE, "jump": E_JUMP}[cmd]
            me = self.users.get(self.me)
            send(C_EMOTE, bytes([E_NONE if e == E_DANCE and me and me.emote == E_DANCE else e]))
        elif cmd == "quit":
            self.running = False
        elif cmd:
            send(C_CMD, line[1:].encode()[:200])      # the server handles the rest

    # --- panels ---------------------------------------------------------
    def room_rows(self):
        rooms = sorted(self.roomlist.items(), key=lambda kv: (-kv[1][1], not kv[1][2], kv[1][0].lower()))
        return [(rid, v, pygame.Rect(W // 2 - 190, 138 + i * 26, 380, 24)) for i, (rid, v) in enumerate(rooms[:16])]

    def friend_rows(self):
        order = sorted(self.friends, key=lambda f: ({1: 0, 3: 1, 0: 2, 2: 3}[f[0]], f[2].lower()))
        return [(f, pygame.Rect(W // 2 - 190, 138 + i * 26, 380, 24)) for i, f in enumerate(order[:16])]

    def tool_rows(self):
        return [(i, pygame.Rect(W // 2 - 196 + (i % 3) * 132, 138 + (i // 3) * 30, 126, 26)) for i in range(len(TOOLS))]

    def look_rows(self):
        return [(part, pygame.Rect(W // 2 - 10, 150 + i * 44, 30, 30), pygame.Rect(W // 2 + 150, 150 + i * 44, 30, 30))
                for i, part in enumerate(LOOK_PARTS)]

    def game_cells(self):
        return [pygame.Rect(W // 2 - 96 + (i % 3) * 64, 190 + (i // 3) * 64, 60, 60) for i in range(9)]

    BUTTON = pygame.Rect(W // 2 - 70, 400, 140, 32)

    def swatches(self):
        return [(c, pygame.Rect(W - 250 + c * 26, H - 64, 22, 22)) for c in range(9)]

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
                    self.sel = i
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
                send(C_LOOK, bytes([self.net.look >> 8, self.net.look & 255]))
                save_look(self.net.name, self.net.look)
        elif isinstance(self.panel, tuple):
            t = self.panel[1]
            for i, rect in enumerate(self.game_cells()):
                if rect.collidepoint(pos):
                    send(C_GAME, bytes([tile(*t), i]))
                    keep = True
            if self.BUTTON.collidepoint(pos):
                send(C_GAME, bytes([tile(*t), 9]))
                keep = True
        if not keep:
            self.panel = None

    # --- input ----------------------------------------------------------
    def on_event(self, e):
        send = self.net.send
        if e.type == pygame.QUIT:
            self.running = False
        elif e.type == pygame.KEYDOWN:
            keys = {pygame.K_F1: "rooms", pygame.K_F2: "look", pygame.K_F3: "friends", pygame.K_F4: "build"}
            if e.mod & pygame.KMOD_CTRL:     # Ctrl+1..4 work where F-keys are taken by the system
                keys = {pygame.K_1: "rooms", pygame.K_2: "look", pygame.K_3: "friends", pygame.K_4: "build"}
                if e.key in keys and e.key not in self.held:
                    self.held.add(e.key)
                    self.open_panel(keys[e.key])
            elif e.key == pygame.K_RETURN:
                line = self.text.strip()
                self.text = ""
                if line.startswith("/"):
                    self.command(line)
                elif line:
                    send(C_CHAT, line.encode()[:MAX_CHAT])
            elif e.key == pygame.K_BACKSPACE:
                self.text = self.text[:-1]
            elif e.key == pygame.K_TAB:
                self.sel = (self.sel + 1) % len(TOOLS)
            elif e.key in keys:
                if e.key not in self.held:   # key repeat must not flip the panel open and shut
                    self.held.add(e.key)
                    self.open_panel(keys[e.key])
            elif e.key == pygame.K_F5:
                self.net.reconnect()
            elif e.key == pygame.K_ESCAPE:
                self.text, self.panel = "", None
            elif e.unicode and e.unicode.isprintable() and len(self.text.encode()) < MAX_CHAT:
                self.text += e.unicode
        elif e.type == pygame.KEYUP:
            self.held.discard(e.key)
        elif e.type == pygame.MOUSEWHEEL:
            if not self.panel:
                self.sel = (self.sel - e.y) % len(TOOLS)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button > 3:
            pass                             # wheel "buttons": handled as MOUSEWHEEL above
        elif e.type == pygame.MOUSEBUTTONDOWN and self.room and e.button == 1 and \
                any(rect.collidepoint(e.pos) for _, rect, _ in self.toolbar()):
            for panel, rect, _ in self.toolbar():
                if rect.collidepoint(e.pos):
                    self.open_panel(panel)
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
            tb, items = bytes([tile(*t)]), self.room.furni.get(t)
            if e.button == 1:
                base = self.room.base(t)
                if base == F_GAME:
                    self.panel = ("game", t)
                    send(C_GAME, tb + bytes([255]))
                elif base == F_JUKEBOX:
                    send(C_JUKE)
                elif time.time() - self.last_walk > 0.5 and self.room.walkable(*t):
                    self.last_walk = time.time()
                    send(C_WALK, tb)
            elif e.button == 2 or (e.button == 3 and self.sel == T_ROTATE):
                send(C_ROTATE, tb)
            elif e.button == 3 and self.sel == T_WALL:
                send(C_WALL, tb)
            elif e.button == 3 and self.sel == T_PAINT:
                send(C_PAINT, tb + bytes([self.paint]))
            elif e.button == 3 and self.sel in (T_DOOR, T_PORTAL):
                if t in self.room.doors or t in self.room.portals:
                    send(C_DOOR, tb + bytes([NO_ROOM]))
                elif self.sel == T_DOOR and self.door_to in self.roomlist:
                    send(C_DOOR, tb + bytes([self.door_to]))
                elif self.sel == T_PORTAL and self.portal_to:
                    send(C_PORTAL, tb + self.portal_to[0] + self.portal_to[1].encode())
                else:
                    self.say("Choose where it leads first: /door <room>  or  /portal <address> [room]")
            elif e.button == 3:
                if items and not self.room.can_stack(t, self.sel):
                    send(C_PICKUP, tb)
                else:
                    send(C_PLACE, bytes([item(self.sel), tile(*t)]))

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
        pygame.draw.polygon(s, color, [(sx, sy - h - height), (sx + w, sy - height), (sx, sy + h - height), (sx - w, sy - height)])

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

    def draw_item(self, sx, sy, b, now):
        s, t, rot = self.screen, itype(b), irot(b)
        if t == 0:      # chair
            self.seat(sx, sy, rot, 9, 10, 30, (190, 120, 70))
        elif t == 11:   # stool
            self.box(sx, sy, 12, (200, 90, 80), 11)
        elif t == 5:    # sofa
            self.seat(sx, sy, rot, 3, 12, 30, (90, 110, 200))
        elif t == 7:    # bed
            self.seat(sx, sy, rot, 2, 9, 24, (150, 100, 70))
            self.diamond(sx, sy - 10, (230, 232, 245), 5)
            self.diamond(sx, sy - 10, (110, 150, 220), 10)
        elif t == 1:    # table
            pygame.draw.line(s, (120, 90, 60), (sx, sy + 8), (sx, sy - 14), 4)
            self.box(sx, sy - 16, 4, (200, 170, 120), 2)
        elif t == 13:   # game table
            pygame.draw.line(s, (60, 60, 70), (sx, sy + 8), (sx, sy - 14), 4)
            self.box(sx, sy - 16, 4, (70, 150, 110), 3)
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
        elif t == 9:    # tv
            self.box(sx, sy, 24, (45, 45, 55), 8)
            if rot < 2:
                self.decal(sx, sy, 8, rot, 0.12, 0.88, 5, 21, HAIR[2 + int(now * 2) % 6])
        elif t == 14:   # arcade
            self.box(sx, sy, 46, (70, 60, 170), 6)
            if rot < 2:
                self.decal(sx, sy, 6, rot, 0.15, 0.85, 24, 40, HAIR[int(now * 4) % 8])
                self.decal(sx, sy, 6, rot, 0.15, 0.85, 14, 19, (230, 60, 80))
        elif t == 6:    # jukebox
            self.box(sx, sy, 44, (200, 60, 120), 7)
            on = self.room is not None and self.room.track
            self.decal(sx, sy, 7, 1, 0.15, 0.85, 12, 34, HAIR[int(now * 6) % 8] if on else (90, 40, 70))
            if on:
                n = self.small.render("~", True, (255, 240, 160))
                s.blit(n, (sx + 10 + int(now * 20) % 12, sy - 62 - int(now * 20) % 12))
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

    def draw_avatar(self, sx, sy, look, now, moving=False, sit=False, emote=0, since=0.0, name=None, me=False):
        s = self.screen
        sx, sy = int(sx), int(sy) - (8 if sit else 0)
        skin, hair = SKIN[look & 7], HAIR[(look >> 3) & 7]
        shirt, pants, style = CLOTH[(look >> 6) & 15], CLOTH[(look >> 10) & 15], (look >> 14) & 3
        age = now - since
        if emote == E_WAVE and age > 2.5 or emote == E_JUMP and age > 0.6:
            emote = 0
        pygame.draw.ellipse(s, (0, 0, 0), (sx - 11, sy - 4, 22, 9))
        bob = int(abs((now * 6) % 2 - 1) * 3) if moving else 0
        if emote == E_DANCE:
            bob, sx = int(abs((now * 5) % 2 - 1) * 5), sx + (2 if int(now * 5) % 2 else -2)
        elif emote == E_JUMP:
            bob = int(math.sin(age / 0.6 * math.pi) * 22)
        leg = 6 if sit else 14
        swing = 3 if moving and int(now * 6) % 2 else 0
        pygame.draw.rect(s, pants, (sx - 6, sy - leg - bob + swing, 5, leg - swing))
        pygame.draw.rect(s, pants, (sx + 1, sy - leg - bob, 5, leg))
        top = sy - leg - bob
        pygame.draw.rect(s, shirt, (sx - 8, top - 16, 16, 17), border_radius=3)
        beat = int(now * 5) % 2
        left_up = emote == E_DANCE and beat
        right_up = emote == E_WAVE or (emote == E_DANCE and not beat)
        pygame.draw.rect(s, skin, (sx - 11, top - 27, 3, 12) if left_up else (sx - 11, top - 14, 3, 11))
        if right_up:
            wig = 2 if emote == E_WAVE and int(now * 8) % 2 else 0
            pygame.draw.rect(s, skin, (sx + 8 + wig, top - 28, 3, 13))
        else:
            pygame.draw.rect(s, skin, (sx + 8, top - 14, 3, 11))
        pygame.draw.circle(s, skin, (sx, top - 23), 9)
        if style == 0:
            pygame.draw.rect(s, hair, (sx - 9, top - 33, 18, 7), border_radius=4)
        elif style == 1:
            pygame.draw.rect(s, hair, (sx - 10, top - 33, 20, 8), border_radius=4)
            pygame.draw.rect(s, hair, (sx - 11, top - 29, 4, 15))
            pygame.draw.rect(s, hair, (sx + 7, top - 29, 4, 15))
        elif style == 2:
            pygame.draw.rect(s, hair, (sx - 2, top - 39, 5, 12), border_radius=2)
        else:
            pygame.draw.rect(s, shirt, (sx - 9, top - 34, 18, 9), border_radius=4)
            pygame.draw.circle(s, (245, 245, 245), (sx, top - 36), 3)
        pygame.draw.circle(s, (20, 20, 20), (sx - 3, top - 23), 1)
        pygame.draw.circle(s, (20, 20, 20), (sx + 4, top - 23), 1)
        if name:
            label = self.small.render(name, True, (255, 255, 160) if me else (230, 230, 240))
            s.blit(label, (sx - label.get_width() // 2, sy + 6))

    def frame_panel(self, title, height=480):
        s = self.screen
        pygame.draw.rect(s, (36, 28, 60), (W // 2 - 210, 90, 420, height), border_radius=10)
        pygame.draw.rect(s, (255, 150, 210), (W // 2 - 210, 90, 420, height), 2, border_radius=10)
        s.blit(self.font.render(title, True, (255, 150, 210)), (W // 2 - 190, 106))

    def button(self, rect, text):
        hot = rect.collidepoint(pygame.mouse.get_pos())
        pygame.draw.rect(self.screen, (110, 80, 160) if hot else (70, 56, 110), rect, border_radius=6)
        t = self.font.render(text, True, (240, 240, 255))
        self.screen.blit(t, (rect.centerx - t.get_width() // 2, rect.centery - t.get_height() // 2))

    def row(self, rect, text, right="", colour=(230, 230, 240)):
        s = self.screen
        if rect.collidepoint(pygame.mouse.get_pos()):
            pygame.draw.rect(s, (70, 56, 110), rect, border_radius=5)
        s.blit(self.font.render(text, True, colour), (rect.x + 8, rect.y + 5))
        n = self.font.render(right, True, (150, 220, 200))
        s.blit(n, (rect.right - n.get_width() - 8, rect.y + 5))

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
        elif self.panel == "build":
            self.frame_panel("Build menu - pick what right-click does", 330)
            for i, rect in self.tool_rows():
                pygame.draw.rect(s, (255, 150, 210) if i == self.sel else (70, 56, 110), rect, border_radius=6)
                t = self.small.render(TOOLS[i], True, (30, 20, 40) if i == self.sel else (240, 240, 255))
                s.blit(t, (rect.centerx - t.get_width() // 2, rect.centery - t.get_height() // 2))
        elif self.panel == "look":
            self.frame_panel("Your avatar", 360)
            look = self.net.look
            self.draw_avatar(W // 2 - 130, 300, look, now)
            self.draw_avatar(W // 2 - 130, 380, look, now, emote=E_DANCE)
            for (label, shift, bits, palette), left, right in self.look_rows():
                v = (look >> shift) & ((1 << bits) - 1)
                self.button(left, "<")
                self.button(right, ">")
                s.blit(self.small.render(label, True, (200, 200, 220)), (left.right + 10, left.y - 2))
                if palette:
                    pygame.draw.rect(s, palette[v], (left.right + 10, left.y + 12, 100, 14), border_radius=4)
                else:
                    s.blit(self.font.render(HAIR_STYLES[v], True, (240, 240, 255)), (left.right + 10, left.y + 12))
            self.button(self.BUTTON, "Done")
        elif isinstance(self.panel, tuple):
            self.frame_panel("Tic-tac-toe", 360)
            board, status, xid, oid = self.games.get(self.panel[1], ([0] * 9, 0, 0, 0))
            who = lambda uid: self.users[uid].name if uid in self.users else ("open seat" if uid == 0 else "someone")
            msg = [f"X to move ({who(xid)})", f"O to move ({who(oid)})", f"X wins - {who(xid)}!", f"O wins - {who(oid)}!", "Draw."][status]
            s.blit(self.font.render(msg, True, (240, 240, 255)), (W // 2 - 190, 140))
            s.blit(self.small.render(f"X: {who(xid)}    O: {who(oid)}", True, (170, 170, 190)), (W // 2 - 190, 162))
            for i, rect in enumerate(self.game_cells()):
                pygame.draw.rect(s, (70, 56, 110), rect, border_radius=6)
                if board[i] == 1:
                    m = rect.inflate(-24, -24)
                    pygame.draw.line(s, (255, 150, 210), m.topleft, m.bottomright, 5)
                    pygame.draw.line(s, (255, 150, 210), m.topright, m.bottomleft, 5)
                elif board[i] == 2:
                    pygame.draw.circle(s, (150, 220, 200), rect.center, 19, 5)
            self.button(self.BUTTON, "New game")

    def draw(self):
        s = self.screen
        now = time.time()
        s.fill((24, 18, 40))
        r = self.room
        if r is None:
            t = self.big.render("HOPSPACE", True, (255, 120, 200))
            s.blit(t, (W // 2 - t.get_width() // 2, H // 2 - 50))
            t = self.font.render(self.net.status, True, (200, 200, 220))
            s.blit(t, (W // 2 - t.get_width() // 2, H // 2))
        else:
            floor, wall = FLOORS[r.style & 7], WALLS[(r.style >> 3) & 7]
            for x in range(r.w):
                a, b = self.to_screen(x - 0.5, -0.5), self.to_screen(x + 0.5, -0.5)
                pygame.draw.polygon(s, wall, [a, b, (b[0], b[1] - 84), (a[0], a[1] - 84)])
            for y in range(r.h):
                a, b = self.to_screen(-0.5, y - 0.5), self.to_screen(-0.5, y + 0.5)
                pygame.draw.polygon(s, shade(wall, 0.75), [a, b, (b[0], b[1] - 84), (a[0], a[1] - 84)])
            hover = self.to_tile(*pygame.mouse.get_pos())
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
                    if items and itype(items[0]) == 4:
                        c1, c2 = RUGS[irot(items[0])]
                        self.diamond(sx, sy, c1, 3)
                        self.diamond(sx, sy, c2, 9)
                    if (x, y) == hover and not self.panel:
                        pygame.draw.polygon(s, (255, 255, 255), [(sx, sy - TH), (sx + TW, sy), (sx, sy + TH), (sx - TW, sy)], 2)
            things = [(x + y, 0, ("wall", x, y)) for (x, y) in r.walls]
            things += [(x + y, 0, ("furni", x, y, v)) for (x, y), v in r.furni.items()]
            for u in self.users.values():
                (fx, fy), moving = u.where(now)
                things.append((fx + fy, 1, ("user", u, fx, fy, moving)))
            for _, _, th in sorted(things, key=lambda k: (k[0], k[1])):
                if th[0] == "wall":
                    self.box(*self.to_screen(th[1], th[2]), 60, shade(wall, 1.25), 0)
                elif th[0] == "furni":
                    sx, sy = self.to_screen(th[1], th[2])
                    for i, b in enumerate(th[3]):
                        if itype(b) != 4:
                            self.draw_item(sx, sy - (SURFACE_H.get(itype(th[3][0]), 0) if i else 0), b, now)
                else:
                    u, fx, fy, moving = th[1:]
                    sx, sy = self.to_screen(fx, fy)
                    self.draw_avatar(sx, sy, u.look, now, moving, not moving and r.seat(u.pos),
                                     u.emote, u.emote_start, u.name, u.id == self.me)
            # door signs: all of them in a small room, only the one you point at when there are many
            crowded = len(r.doors) + len(r.portals) > 4
            signs = [((x, y), f"> {self.roomlist.get(t, ('?',))[0]}", (20, 60, 50)) for (x, y), t in r.doors.items()]
            signs += [((x, y), f">> {name or 'world ' + addr.hex()[:6]}", (50, 20, 90)) for (x, y), (addr, name) in r.portals.items()]
            for pos, text, colour in signs:
                if crowded and pos != hover:
                    continue
                sx, sy = self.to_screen(*pos)
                lab = self.small.render(text, True, colour)
                if crowded:
                    pygame.draw.rect(s, (235, 250, 245), (sx - lab.get_width() // 2 - 5, sy - 8, lab.get_width() + 10, 16), border_radius=6)
                s.blit(lab, (sx - lab.get_width() // 2, sy - 5))
            self.bubbles = [b for b in self.bubbles if now - b[3] < 14 and b[2] > 44]
            for text, bx, by, _ in self.bubbles:
                lab = self.font.render(text, True, (20, 20, 30))
                w = lab.get_width() + 16
                bx = max(4, min(W - w - 4, int(bx - w / 2)))
                pygame.draw.rect(s, (255, 255, 255), (bx, by, w, 22), border_radius=10)
                pygame.draw.rect(s, (60, 60, 80), (bx, by, w, 22), 1, border_radius=10)
                s.blit(lab, (bx + 8, by + 4))
            lock = "  [locked]" if self.locked else ""
            head = self.font.render(f"{self.world}  /  {r.name}{lock}  ({len(self.users)} here)", True, (255, 150, 210))
            s.blit(head, (10, 8))
            for panel, rect, label in self.toolbar():
                on = panel == self.panel
                hot = rect.collidepoint(pygame.mouse.get_pos())
                pygame.draw.rect(s, (255, 150, 210) if on else (90, 70, 135) if hot else (58, 46, 92), rect, border_radius=5)
                t = self.small.render(label, True, (30, 20, 40) if on else (225, 225, 240))
                s.blit(t, (rect.centerx - t.get_width() // 2, rect.centery - t.get_height() // 2))
            if self.panel:
                self.draw_panel(now)
        # HUD
        stat = self.small.render(f"{self.net.status}   TX {self.net.tx} B   RX {self.net.rx} B", True, (150, 150, 180))
        s.blit(stat, (W - stat.get_width() - 10, 10))
        lines = [(t, c) for t, c, born in self.log if now - born < 20]
        for i, (t, c) in enumerate(lines):
            s.blit(self.font.render(t, True, c), (10, H - 44 - (len(lines) - i) * 20))
        pygame.draw.rect(s, (40, 32, 64), (0, H - 36, W, 36))
        cursor = "_" if int(now * 2) % 2 else " "
        s.blit(self.font.render("> " + self.text + cursor, True, (240, 240, 255)), (10, H - 26))
        tool = TOOLS[self.sel]
        if self.sel == T_DOOR and self.door_to in self.roomlist:
            tool += " to " + self.roomlist[self.door_to][0]
        tip = self.small.render(f"right-click: [{tool}]  (Tab / wheel / F4)", True, (150, 220, 200))
        s.blit(tip, (W - tip.get_width() - 10, H - 24))
        if self.sel == T_PAINT and r is not None and not self.panel:
            for c, rect in self.swatches():
                pygame.draw.rect(s, FLOORS[c - 1] if c else (30, 24, 48), rect, border_radius=4)
                pygame.draw.rect(s, (255, 255, 255) if c == self.paint else (90, 90, 110), rect, 2, border_radius=4)
                if c == 0:
                    pygame.draw.line(s, (200, 80, 80), rect.topleft, rect.bottomright, 2)
        pygame.display.flip()

    def step(self):
        self.net.pump()
        if self.retry_at and time.time() > self.retry_at:
            self.retry_at = 0
            self.net.reconnect(self.retry_room)
        while True:
            try:
                self.handle(*self.net.events.get_nowait())
            except queue.Empty:
                break
        for e in pygame.event.get():
            self.on_event(e)
        # stepping onto a door to another world takes us there
        me = self.users.get(self.me) if self.room else None
        if me:
            _, moving = me.where(time.time())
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
        self.net.close()
        pygame.quit()


def load_look(name):
    try:
        with open(os.path.join(HOME, f"look_{name}.json")) as f:
            return int(json.load(f)["look"]) & 0xFFFF
    except (OSError, ValueError, KeyError):
        return random.Random(zlib.crc32(name.encode())).getrandbits(16)


def save_look(name, look):
    os.makedirs(HOME, exist_ok=True)
    with open(os.path.join(HOME, f"look_{name}.json"), "w") as f:
        json.dump({"look": look}, f)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Hopspace client")
    ap.add_argument("address", nargs="?", help="world address (hex); omit to join the first world announced")
    ap.add_argument("--name", default=f"guest{random.randint(10, 99)}")
    ap.add_argument("--config", default=None, help="Reticulum config directory")
    a = ap.parse_args()
    name = clean_text(a.name, MAX_NAME).replace(" ", "_") or "guest"
    address = None
    if a.address:
        try:
            address = bytes.fromhex(a.address.strip().strip("<>"))
            assert len(address) == 16
        except (ValueError, AssertionError):
            raise SystemExit("The world address should be the 32 hex characters the server prints.")
    net = Net(name, load_look(name), address, a.config)
    Game(net).run()

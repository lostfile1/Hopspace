#!/usr/bin/env python3
"""Hopspace server - a world made only of rooms its players build, on a Reticulum mesh.

    python3 server.py                  # uses your normal ~/.reticulum config
    python3 server.py --name "My World"

Prints the world address (destination hash) that clients connect to.
"""
import argparse, datetime, json, os, queue, random, signal, sys, time, traceback
import RNS
import games
from protocol import *

OWNER_CMDS = ("kick", "ban", "unban", "lock", "unlock", "limit", "allow", "disallow", "quiet")


def commons():
    """The only built-in room: a landing spot whose walls fill up with doors to player rooms."""
    r = Room(0, 11, 11, name="Commons")
    r.furni = {(0, 0): [item(2)], (10, 0): [item(2)], (0, 10): [item(2)], (5, 5): [item(4)]}
    return r


def server_fields(r, owner=None, owner_name=""):
    r.owner, r.owner_name = owner, owner_name
    r.builders, r.banned = {}, {}        # identity hash -> name
    r.locked, r.limit = False, 0
    r.games = {}                         # tile -> game in progress
    r.boards = {}                        # tile -> {"v": version, "notes": [[name, key, text, day]]}
    r.commons_door = None                # where this room's door sits in the Commons
    r.template, r.pristine = 0, False    # made from a template and not changed since
    r.quiet, r.was_quiet = "auto", False # slow movement updates: auto / on / off
    return r


class User:
    def __init__(self, uid, link, window=None):
        self.id, self.link = uid, link
        self.out = Wire(link, window)
        self.name, self.look, self.ident = None, 0, None
        self.room = None
        self.pos = (1, 1)
        self.path, self.walk_start = None, 0.0
        self.emote = 0
        self.timers = {}
        self.cache = {}              # room id -> version this player's client has saved
        self.relay_due, self.last_relay = False, 0.0   # held-back movement update (quiet rooms)

    def ready(self, key, gap, now, burst=1):
        """Rate limit: one action per `gap` seconds on average, with room for a burst.
        Bursts matter on radio: after a retransmission several queued actions arrive at once."""
        tokens, last = self.timers.get(key, (burst, now))
        tokens = min(burst, tokens + (now - last) / gap)
        ok = tokens >= 1
        self.timers[key] = (tokens - 1 if ok else tokens, now)
        return ok

    def current(self, now):
        if not self.path:
            return self.pos
        i = int((now - self.walk_start) / STEP_TIME)
        return self.pos if i < 1 else self.path[min(i, len(self.path)) - 1]

    def join_bytes(self, now):
        return bytes([self.id, tile(*self.current(now)), (self.look >> 8) & 255, self.look & 255,
                      self.emote | (((self.look >> 16) & 63) << 2)]) + self.name.encode()


class World:
    def __init__(self, name, configdir=None, datadir=None, batch=None):
        self.batch = batch                       # batching window in seconds; None follows each link
        self.air = [0, 0, 0, 0]                  # on-air estimate: bytes out, bytes in, packets out, packets in
        self.last_report = time.time()
        self.dir = os.path.expanduser(datadir or "~/.hopspace")
        os.makedirs(self.dir, exist_ok=True)
        self.name = name
        self.inbox = queue.Queue()   # everything from the network, handled on one thread
        self.users = {}              # link -> User
        self.rooms = {0: server_fields(commons())}
        self.friends = {}            # identity -> {identity: name}
        self.names = {}              # identity -> last name used
        self.state_file = os.path.join(self.dir, "world.json")
        self.dirty, self.last_save = False, 0
        self.load()

        self.rns = RNS.Reticulum(configdir)
        idfile = os.path.join(self.dir, "identity")
        if os.path.exists(idfile):
            ident = RNS.Identity.from_file(idfile)
        else:
            ident = RNS.Identity()
            ident.to_file(idfile)
        self.dest = RNS.Destination(ident, RNS.Destination.IN, RNS.Destination.SINGLE, APP_NAME, ASPECT)
        self.dest.set_link_established_callback(self.on_link)

    # --- persistence ----------------------------------------------------
    def load(self):
        try:
            with open(self.state_file) as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        for d in data.get("rooms", []):
            r = Room(d["id"], d["w"], d["h"], walls={tuple(w) for w in d["walls"]},
                     doors={(x, y): t for x, y, t in d["doors"]}, name=d["name"])
            server_fields(r, d["owner"], d.get("owner_name", ""))
            r.portals = {(x, y): (bytes.fromhex(a), n) for x, y, a, n in d.get("portals", [])}
            r.furni = {(x, y): items for x, y, items in d.get("furni", [])}
            if data.get("format", 1) < 2:        # older saves kept the direction in different bits
                r.furni = {k: [item(b & 31, (b >> 5) & 3) for b in v] for k, v in r.furni.items()}
            r.paint = {(x, y): c for x, y, c in d.get("paint", [])}
            r.signs = {(x, y): t for x, y, t in d.get("signs", [])}
            r.boards = {(x, y): {"v": v, "notes": notes} for x, y, v, notes in d.get("boards", [])}
            r.style, r.track = d.get("style", 0), d.get("track", 0)
            r.builders, r.banned = d.get("builders", {}), d.get("banned", {})
            r.locked, r.limit = d.get("locked", False), d.get("limit", 0)
            r.commons_door = tuple(d["commons_door"]) if d.get("commons_door") else None
            r.version = d.get("version", r.version)
            r.template, r.pristine, r.quiet = d.get("template", 0), d.get("pristine", False), d.get("quiet", "auto")
            self.rooms[r.id] = r
        for r in self.rooms.values():
            r.doors = {k: t for k, t in r.doors.items() if t in self.rooms}
        for r in sorted(self.rooms.values(), key=lambda r: r.id):
            if r.owner:
                self.add_commons_door(r)
        self.friends = data.get("friends", {})
        self.names = data.get("names", {})

    def save(self):
        rooms = [dict(id=r.id, w=r.w, h=r.h, name=r.name, owner=r.owner, owner_name=r.owner_name,
                      style=r.style, track=r.track, locked=r.locked, limit=r.limit,
                      commons_door=list(r.commons_door) if r.commons_door else None,
                      version=r.version, template=r.template, pristine=r.pristine, quiet=r.quiet,
                      builders=r.builders, banned=r.banned, walls=sorted(r.walls),
                      doors=[[x, y, t] for (x, y), t in r.doors.items()],
                      portals=[[x, y, a.hex(), n] for (x, y), (a, n) in r.portals.items()],
                      furni=[[x, y, v] for (x, y), v in r.furni.items()],
                      paint=[[x, y, c] for (x, y), c in r.paint.items()],
                      signs=[[x, y, t] for (x, y), t in r.signs.items()],
                      boards=[[x, y, b["v"], b["notes"]] for (x, y), b in r.boards.items()])
                 for r in self.rooms.values() if r.owner]
        tmp = self.state_file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(dict(format=2, rooms=rooms, friends=self.friends, names=self.names), f)
        os.replace(tmp, self.state_file)
        self.dirty, self.last_save = False, time.time()

    # --- sending --------------------------------------------------------
    def send(self, user, frames):
        for f in frames:
            if f[1] == S_WALK:   # a newer walk for the same avatar replaces one still queued
                user.out.add(f, lambda q: q[1] == S_WALK and q[2] == f[2])
            else:
                user.out.add(f)
        user.out.pump()

    def broadcast(self, room_id, frames, skip=None):
        for u in list(self.users.values()):
            if u.room == room_id and u is not skip and u.name:
                self.send(u, frames)

    def notice(self, u, text):
        self.send(u, [frame(S_NOTICE, text.encode()[:200])])

    def roomlist_frames(self, u):
        counts = {rid: 0 for rid in self.rooms}
        for x in self.users.values():
            if x.room in counts:
                counts[x.room] += 1
        frames, body, first = [], b"", 0
        for r in self.rooms.values():
            n = r.name.encode()[:16]
            flags = (1 if u.ident and r.owner == u.ident else 0) | (2 if r.locked else 0)
            entry = bytes([r.id, min(counts[r.id], 255), flags, len(n)]) + n
            if len(body) + len(entry) > 240:
                frames.append(frame(S_ROOMLIST, bytes([first]) + body))
                body, first = b"", 1
            body += entry
        frames.append(frame(S_ROOMLIST, bytes([first]) + body))
        return frames

    def friends_frames(self, u):
        entries = []
        if u.ident:
            online = {x.ident: x for x in self.users.values() if x.ident and x.name}
            mine = self.friends.get(u.ident, {})
            for h, name in mine.items():
                x = online.get(h)
                if u.ident not in self.friends.get(h, {}):
                    entries.append((2, NO_ROOM, name))                    # waiting for them
                elif x:
                    entries.append((1, x.room, x.name))                   # online, in this room
                else:
                    entries.append((0, NO_ROOM, name))
            for h, d in self.friends.items():
                if u.ident in d and h not in mine:
                    entries.append((3, NO_ROOM, self.names.get(h, "?")))  # asked you
        frames, body, first = [], b"", 0
        for status, rid, name in entries:
            n = name.encode()[:MAX_NAME]
            if len(body) + len(n) + 3 > 240:
                frames.append(frame(S_FRIENDS, bytes([first]) + body))
                body, first = b"", 1
            body += bytes([status, rid, len(n)]) + n
        frames.append(frame(S_FRIENDS, bytes([first]) + body))
        return frames

    def free_id(self):
        used = {u.id for u in self.users.values()}
        return next((i for i in range(1, 255) if i not in used), None)

    def find_user(self, name):
        name = name.strip().lower()
        return next((x for x in self.users.values() if x.name and x.name.lower() == name), None)

    def find_room(self, name):
        a = name.strip().lower()
        return next((r for r in self.rooms.values() if r.name.lower() == a), None) or \
            next((r for r in self.rooms.values() if a and r.name.lower().startswith(a)), None)

    # --- link events ----------------------------------------------------
    # Reticulum calls these from its own threads. They only queue work; the game loop in run() is the one thread that touches
    # game state and sends, so the two can never deadlock each other.
    def on_link(self, link):
        user = User(0, link, self.batch)
        link.set_packet_callback(lambda data, packet: self.inbox.put(("msg", user, data)))
        link.set_link_closed_callback(lambda l: self.inbox.put(("closed", user, None)))
        self.inbox.put(("link", user, None))

    def tally(self, u):
        """Fold one player's traffic into the world totals (and zero their counters)."""
        o = u.out
        self.air[0] += o.air
        self.air[1] += o.rx_air
        self.air[2] += o.packets
        self.air[3] += o.rx_packets
        o.air = o.packets = o.rx_air = o.rx_packets = 0

    def gone(self, user):
        """A player's link has closed, or a newer connection of theirs has replaced it."""
        self.tally(user)
        if self.users.pop(user.link, None) and user.name:
            RNS.log(f"{user.name} left")
            self.leave_games(user)
            self.broadcast(user.room, [frame(S_LEAVE, bytes([user.id]))])
            if user.room in self.rooms:
                self.update_quiet(self.rooms[user.room])

    def process(self, kind, user, data):
        if kind == "link":
            uid = self.free_id()
            if uid is None:
                return user.link.teardown()
            user.id = uid
            self.users[user.link] = user
        elif kind == "closed":
            self.gone(user)
        elif user.link in self.users:
            for payload in user.out.receive(data):
                for op, p in unpack(payload):
                    try:
                        self.handle(user, op, p)
                    except Exception as e:       # one bad message must never stop the world
                        RNS.log(f"error handling frame {op} from {user.name}: {e!r}")

    # --- permissions ----------------------------------------------------
    def is_owner(self, u, room):
        return room.owner is not None and room.owner == u.ident

    def can_build(self, u, room):
        if room.owner is None:
            self.notice(u, "The Commons can't be changed. Make your own room: /create <name>")
        elif self.is_owner(u, room) or (u.ident and u.ident in room.builders):
            return True
        else:
            self.notice(u, "Only the room's maker (and people they /allow) can change it.")
        return False

    def refusal(self, u, room):
        if self.is_owner(u, room) or (u.ident and u.ident in room.builders) or room.owner is None:
            return None
        if u.ident and u.ident in room.banned:
            return f"You are banned from {room.name}."
        if room.locked:
            return f"{room.name} is locked."
        if room.limit and sum(1 for x in self.users.values() if x.room == room.id) >= room.limit:
            return f"{room.name} is full."
        return None

    # --- game logic -----------------------------------------------------
    def handle(self, u, op, p):
        now = time.time()
        if op == C_HELLO:
            if u.name or len(p) < 131:
                return
            u.look = (p[0] << 16) | (p[1] << 8) | p[2]
            ident = RNS.Identity(create_keys=False)
            ident.load_public_key(bytes(p[3:67]))
            if ident.validate(bytes(p[67:131]), u.link.link_id):   # they hold the private key
                u.ident = ident.hash.hex()
                for x in list(self.users.values()):      # same key, older connection: the radio dropped
                    if x is not u and x.ident == u.ident:    # and they are back, so retire the stale one
                        self.gone(x)
                        x.link.teardown()
            name = clean_text(p[131:], MAX_NAME).replace(" ", "_") or f"guest{u.id}"
            taken = {x.name.lower() for x in self.users.values() if x.name}
            base, n = name, 2
            while name.lower() in taken:
                name = f"{base[:MAX_NAME - 2]}{n}"
                n += 1
            u.name = name
            RNS.log(f"{name} arrived")
            self.send(u, [frame(S_WELCOME, bytes([u.id]) + self.name.encode()[:24])] + self.roomlist_frames(u))
            self.enter_room(u, 0)
            self.notice(u, "Doors lead to player rooms.  /create <name> makes your own.  Help button for more.")
            if u.ident:
                self.names[u.ident] = name
                self.dirty = True
                for x in self.users.values():    # tell mutual friends who are online
                    if x.ident and x is not u and u.ident in self.friends.get(x.ident, {}) \
                            and x.ident in self.friends.get(u.ident, {}):
                        self.notice(x, f"Your friend {name} is online.")
            return
        if op == C_CACHE:                # which rooms this client has saved, and at what version
            for i in range(0, min(len(p), 240) - 2, 3):
                u.cache[p[i]] = (p[i + 1] << 8) | p[i + 2]
            return
        if not u.name:
            return
        room = self.rooms[u.room]

        if op == C_WALK:
            if not u.ready("walk", 0.4, now, 3):
                return
            cur = u.current(now)
            path = room.find_path(cur, untile(p[0]))
            if not path:
                return
            u.pos, u.path, u.walk_start, u.emote = cur, path, now, 0
            walk = frame(S_WALK, bytes([u.id, tile(*cur), p[0]]))
            if self.is_quiet(room) and now - u.last_relay < QUIET_GAP:
                self.send(u, [walk])     # busy room: the others get one catch-up update later
                u.relay_due = True
            else:
                u.relay_due, u.last_relay = False, now
                self.broadcast(u.room, [walk])
        elif op == C_CHAT:
            if len(p) == 1 and 0 < p[0] <= len(PHRASES):      # a stock phrase, sent as one byte
                if u.ready("chat", 1.0, now, 4):
                    self.broadcast(u.room, [frame(S_CHAT, bytes([u.id, p[0]]))])
                return
            text = clean_text(p, MAX_CHAT)
            if text and u.ready("chat", 1.0, now, 4):
                self.broadcast(u.room, [frame(S_CHAT, bytes([u.id]) + text.encode())])
        elif op == C_GOTO:
            if p[0] == u.room:           # re-sync: resend the room
                if u.ready("sync", 5, now, 2):
                    u.cache.pop(room.id, None)       # always the full room
                    self.send(u, self.snapshot(room, now, u))
            elif p[0] in self.rooms:
                self.enter_room(u, p[0])
        elif op == C_LIST:
            if u.ready("list", 2, now):
                self.send(u, self.roomlist_frames(u))
        elif op == C_FRIENDS:
            if u.ready("friends", 2, now):
                self.send(u, self.friends_frames(u))
        elif op == C_LOOK:
            if u.ready("look", 2, now):
                u.look = (p[0] << 16) | (p[1] << 8) | p[2]
                self.broadcast(u.room, [frame(S_LOOK, bytes([u.id, p[0], p[1], p[2]]))])
        elif op == C_EMOTE:
            if p[0] < E_REACT + len(REACTIONS) and u.ready("emote", 0.8, now, 3):
                u.emote = E_DANCE if p[0] == E_DANCE else 0
                self.broadcast(u.room, [frame(S_EMOTE, bytes([u.id, p[0]]))])
        elif op == C_JUKE:
            if room.has(F_JUKEBOX) and u.ready("juke", 1.0, now, 2):
                room.track = (room.track + 1) % (NTRACKS + 1)
                self.bump(room)
                self.broadcast(u.room, [frame(S_JUKE, bytes([room.track]))])
        elif op == C_GAME:
            self.play(u, room, untile(p[0]), bytes(p[1:]))
        elif op == C_CMD:
            self.command(u, room, clean_text(p, 200), now)
        elif op == C_CREATE:
            self.create_room(u, p[0], p[1], p[2:])
        elif op == C_DELETE:
            self.delete_room(u)
        elif op == C_BOARD:
            self.board(u, room, untile(p[0]), p[1], bytes(p[2:]), now)
        elif op in (C_PLACE, C_PICKUP, C_ROTATE, C_PAINT, C_STYLE, C_WALL, C_DOOR, C_PORTAL, C_SIGN):
            if u.ready("build", 0.3, now, 30) and self.can_build(u, room):
                self.build(u, room, op, p, now)

    def build(self, u, room, op, p, now):
        out = None
        if op == C_STYLE:
            room.style = p[0] & 63
            out = frame(S_STYLE, bytes([room.style]))
        else:
            t = p[1] if op == C_PLACE else p[0]
            pos = untile(t)
            if not room.inside(*pos):
                return
            items = room.furni.get(pos)
            taken = pos in room.walls or pos in room.doors or pos in room.portals
            if op in (C_PLACE, C_SIGN):
                text = clean_text(p[1:], MAX_SIGN) if op == C_SIGN else ""
                b = item(F_SIGN) if op == C_SIGN else p[0]
                ftype = itype(b)
                if op == C_SIGN and (not text or (pos not in room.signs and len(room.signs) >= MAX_SIGNS)):
                    return
                if op == C_SIGN and items and itype(items[-1]) == F_SIGN:
                    out = []                                 # a sign is already here: just new words
                elif ftype not in FURNI or taken or room.count_items() >= MAX_ITEMS:
                    return
                elif items:
                    if not room.can_stack(pos, ftype):
                        return
                    items.append(b)
                    out = [frame(S_FURNI, bytes([b, t]))]
                else:
                    standing = any(x.room == room.id and x.current(now) == pos for x in self.users.values())
                    if standing and FURNI[ftype][1]:
                        return
                    room.furni[pos] = [b]
                    out = [frame(S_FURNI, bytes([b, t]))]
                if text:
                    room.signs[pos] = text
                    out.append(frame(S_SIGN, bytes([t]) + text.encode()))
            elif op == C_PICKUP:
                if not items:
                    return
                gone = itype(items.pop())
                if gone == F_SIGN:
                    room.signs.pop(pos, None)
                elif gone in F_NOTES:
                    room.boards.pop(pos, None)
                if not items:
                    del room.furni[pos]
                    room.games.pop(pos, None)
                out = frame(S_UNFURNI, bytes([t]))
            elif op == C_ROTATE:
                if not items:
                    return
                items[-1] = item(itype(items[-1]), irot(items[-1]) + 1)
                out = frame(S_ROTATE, bytes([t, items[-1]]))
            elif op == C_PAINT:
                if p[1] > 16 or pos in room.walls:
                    return
                if p[1]:
                    room.paint[pos] = p[1]
                else:
                    room.paint.pop(pos, None)
                out = frame(S_PAINT, bytes([t, p[1]]))
            elif op == C_WALL:
                if pos in room.walls:
                    room.walls.discard(pos)
                    state = 0
                else:
                    in_way = any(x.room == room.id and (x.current(now) == pos or (x.path and pos in x.path))
                                 for x in self.users.values())
                    if pos in room.doors or pos in room.portals or items or in_way:
                        return
                    room.walls.add(pos)
                    state = 1
                out = frame(S_WALL, bytes([t, state]))
            elif op == C_DOOR:
                target = p[1]
                if target == NO_ROOM:
                    if pos in room.portals:
                        del room.portals[pos]
                    elif pos in room.doors:
                        if len(room.doors) <= 1:
                            return self.notice(u, "A room needs at least one door.")
                        del room.doors[pos]
                    else:
                        return
                else:
                    if target not in self.rooms or target == room.id:
                        return self.notice(u, "That room does not exist.")
                    if pos in room.walls or items or pos in room.portals:
                        return
                    if pos not in room.doors and len(room.doors) >= MAX_DOORS:
                        return self.notice(u, f"A room can have {MAX_DOORS} doors at most.")
                    room.doors[pos] = target
                out = frame(S_DOOR, bytes([t, target]))
            elif op == C_PORTAL:
                addr, name = bytes(p[1:17]), clean_text(p[17:], 16)
                if len(addr) != 16 or pos in room.walls or items or pos in room.doors:
                    return
                if pos not in room.portals and len(room.portals) >= MAX_PORTALS:
                    return self.notice(u, f"A room can have {MAX_PORTALS} doors to other worlds at most.")
                room.portals[pos] = (addr, name)
                out = frame(S_PORTAL, bytes([t]) + addr + name.encode())
        frames = out if isinstance(out, list) else [out]
        for _ in frames:                 # one step of the room's version per message, as clients count
            self.bump(room)
        self.broadcast(room.id, frames)

    # --- notice boards and guest books ----------------------------------
    def note_frames(self, pos, b):
        t, total = tile(*pos), len(b["notes"])
        if not total:
            return [frame(S_NOTE, bytes([t, b["v"], 0, 0]))]
        return [frame(S_NOTE, bytes([t, b["v"], i, total, day >> 8, day & 255, len(name.encode())])
                      + name.encode() + text.encode())
                for i, (name, key, text, day) in enumerate(b["notes"])]

    def board(self, u, room, pos, action, data, now):
        if not room.holds(pos, F_NOTES):
            return
        b = room.boards.setdefault(pos, {"v": 0, "notes": []})
        if action == 0:                                  # read; data[0] is the version they hold
            if data and data[0] == b["v"] and b["notes"]:
                return self.send(u, [frame(S_NOTE, bytes([tile(*pos), b["v"], NOTES_SAME, NOTES_SAME]))])
        elif action == 1:                                # leave a note
            text = clean_text(data, MAX_NOTE)
            if not text or not u.ready("note", 5.0, now, 2):
                return
            day = (datetime.date.today() - datetime.date(2026, 1, 1)).days
            b["notes"] = (b["notes"] + [[u.name, u.ident, text, max(0, day)]])[-MAX_NOTES:]
        elif action == 2:                                # take a note down
            if not data or data[0] >= len(b["notes"]):
                return
            mine = u.ident and b["notes"][data[0]][1] == u.ident
            if not (mine or self.is_owner(u, room) or (u.ident and u.ident in room.builders)):
                return self.notice(u, "You can only take down your own notes.")
            del b["notes"][data[0]]
        else:
            return
        if action:
            b["v"] = (b["v"] + 1) % 250
            self.dirty = True
        self.send(u, self.note_frames(pos, b))

    def bump(self, room):
        """A room changed: move its version on, for it and for everyone watching it live."""
        room.bump()
        room.pristine = False
        self.dirty = True
        for x in self.users.values():
            if x.room == room.id:
                x.cache[room.id] = room.version

    def is_quiet(self, room):
        if room.quiet == "auto":
            return sum(1 for x in self.users.values() if x.room == room.id) >= QUIET_AT
        return room.quiet == "on"

    def update_quiet(self, room):
        q = self.is_quiet(room)
        if q != room.was_quiet:
            room.was_quiet = q
            self.broadcast(room.id, [frame(S_QUIET, bytes([q]))])

    # --- mini-games -----------------------------------------------------
    def game_frame(self, pos, g):
        return frame(S_GAME, bytes([tile(*pos)]) + games.wire(g))

    def play(self, u, room, pos, data):
        if room.base(pos) != F_GAME or not data:
            return
        g = room.games.get(pos) or room.games.setdefault(pos, games.new_game(G_TTT, random))
        if data[0] == GAME_QUERY:                    # just asking for the board
            return self.send(u, [self.game_frame(pos, g)])
        if data[0] == GAME_NEW:
            gtype = data[1] if len(data) > 1 and data[1] in GAMES else g["type"]
            g = room.games[pos] = games.new_game(gtype, random)
        elif g["status"] < 2:
            side = g["status"]
            mine, theirs = ("x", "o") if side == 0 else ("o", "x")
            if g[mine] == 0 and g[theirs] != u.id:
                g[mine] = u.id                       # take the open seat
            if g[mine] != u.id:
                return self.notice(u, "It's not your turn - a game needs two players.")
            if not games.move(g, side, data):
                return
        else:
            return
        self.broadcast(room.id, [self.game_frame(pos, g)])

    def leave_games(self, u):
        """Free this player's seat in any unfinished game in the room they are leaving."""
        room = self.rooms.get(u.room)
        for pos, g in (room.games.items() if room else ()):
            if g["status"] < 2 and u.id in (g["x"], g["o"]):
                g["x"] = 0 if g["x"] == u.id else g["x"]
                g["o"] = 0 if g["o"] == u.id else g["o"]
                self.broadcast(room.id, [self.game_frame(pos, g)], skip=u)

    # --- text commands --------------------------------------------------
    def command(self, u, room, text, now):
        cmd, _, arg = text.partition(" ")
        cmd, arg = cmd.lower(), arg.strip()
        if cmd == "home":
            mine = [r for r in self.rooms.values() if u.ident and r.owner == u.ident]
            if not mine:
                self.notice(u, "Make a room first: /create <name> [width height]")
            elif mine[0].id != u.room:
                self.enter_room(u, mine[0].id)
        elif cmd == "go":
            r = self.find_room(arg)
            if r is None:
                self.notice(u, f"No room called '{arg}' here.")
            elif r.id != u.room:
                self.enter_room(u, r.id)
        elif cmd == "w":
            name, _, msg = arg.partition(" ")
            target, msg = self.find_user(name), clean_text(msg, MAX_CHAT)
            if not target or not msg:
                return self.notice(u, "Usage: /w <name> <message>  (they must be online)")
            if u.ready("chat", 1.0, now, 4):
                n = u.name.encode()
                self.send(target, [frame(S_WHISPER, bytes([0, len(n)]) + n + msg.encode())])
                n = target.name.encode()
                self.send(u, [frame(S_WHISPER, bytes([1, len(n)]) + n + msg.encode())])
        elif cmd in ("friend", "unfriend"):
            if not u.ident:
                return self.notice(u, "Your key could not be verified, so friends are unavailable.")
            mine = self.friends.setdefault(u.ident, {})
            if cmd == "friend":
                target = self.find_user(arg)
                if not target or not target.ident or target is u:
                    return self.notice(u, "Usage: /friend <name>  (they must be online)")
                mine[target.ident] = target.name
                if u.ident in self.friends.get(target.ident, {}):
                    self.notice(u, f"You and {target.name} are now friends. F3 shows where they are.")
                    self.notice(target, f"You and {u.name} are now friends. F3 shows where they are.")
                else:
                    self.notice(u, f"Friend request sent to {target.name}.")
                    self.notice(target, f"{u.name} wants to be friends. Type /friend {u.name} to accept.")
            else:
                h = next((h for h, n in mine.items() if n.lower() == arg.lower()), None)
                if h is None:
                    return self.notice(u, f"{arg} is not on your friends list.")
                del mine[h]
                self.friends.get(h, {}).pop(u.ident, None)
                self.notice(u, f"Removed {arg} from your friends.")
            self.dirty = True
        elif cmd in OWNER_CMDS:
            if not self.is_owner(u, room):
                return self.notice(u, "Only a room's maker can do that, from inside the room.")
            self.owner_command(u, room, cmd, arg)
            self.dirty = True
        else:
            self.notice(u, "Unknown command. Try /help")

    def owner_command(self, u, room, cmd, arg):
        target = self.find_user(arg)
        if cmd in ("lock", "unlock"):
            if room.locked != (cmd == "lock"):
                room.locked = cmd == "lock"
                self.bump(room)
                self.broadcast(room.id, [frame(S_LOCK, bytes([room.locked]))])
            self.notice(u, "Room locked: only you and people you /allow can come in." if room.locked else "Room unlocked.")
        elif cmd == "quiet":
            room.quiet = arg.lower() if arg.lower() in ("on", "off", "auto") else "auto"
            self.update_quiet(room)
            self.notice(u, f"Quiet mode: {room.quiet}. When quiet, movement is relayed every {QUIET_GAP:.0f} s to save airtime.")
        elif cmd == "limit":
            room.limit = max(0, min(100, int(arg))) if arg.isdigit() else 0
            self.notice(u, f"Visitor limit: {room.limit}." if room.limit else "No visitor limit.")
        elif cmd in ("kick", "ban"):
            if not target or target is u:
                return self.notice(u, f"Usage: /{cmd} <name>")
            if cmd == "ban":
                if not target.ident:
                    return self.notice(u, f"{target.name} has no verified key, so can only be kicked.")
                room.banned[target.ident] = target.name
                room.builders.pop(target.ident, None)
            if target.room == room.id:
                self.enter_room(target, 0, force=True)
                self.notice(target, f"You were {'banned' if cmd == 'ban' else 'removed'} from {room.name}.")
            self.notice(u, f"{target.name} {'banned' if cmd == 'ban' else 'removed'}.")
        elif cmd == "allow":
            if not target or not target.ident or target is u:
                return self.notice(u, "Usage: /allow <name>  (they must be online)")
            room.builders[target.ident] = target.name
            room.banned.pop(target.ident, None)
            self.notice(u, f"{target.name} can now build in {room.name}.")
            self.notice(target, f"{u.name} lets you build in {room.name}.")
        elif cmd in ("unban", "disallow"):
            d = room.banned if cmd == "unban" else room.builders
            h = next((h for h, n in d.items() if n.lower() == arg.lower()), None)
            if h is None:
                return self.notice(u, f"{arg} is not on that list.")
            del d[h]
            self.notice(u, f"{arg} {'unbanned' if cmd == 'unban' else 'can no longer build here'}.")

    # --- rooms ----------------------------------------------------------
    def add_commons_door(self, room):
        """Give a player room a door on the Commons' edge. False if the walls are full."""
        c = self.rooms[0]
        spread = lambda n: list(range(1, n - 1, 2)) + list(range(2, n - 1, 2))   # every other tile first
        xs, ys = spread(c.w), spread(c.h)
        back = [t for x, y in zip(xs, ys) for t in ((x, 0), (0, y))]
        front = [t for x, y in zip(xs, ys) for t in ((c.w - 1, y), (x, c.h - 1))]
        free = [t for t in back + front if t not in c.doors and t not in c.furni]
        slot = room.commons_door if room.commons_door in free else (free[0] if free else None)
        room.commons_door = slot
        if slot:
            c.doors[slot] = room.id
        return slot is not None

    def create_room(self, u, w, h, raw_name):
        if u.ident is None:
            return self.notice(u, "Your key could not be verified, so you can't own a room.")
        if sum(1 for r in self.rooms.values() if r.owner == u.ident) >= MAX_OWNED:
            return self.notice(u, f"You already have {MAX_OWNED} rooms. /delete one first.")
        rid = next((i for i in range(1, 255) if i not in self.rooms), None)
        if rid is None:
            return self.notice(u, "This world has no room numbers left.")
        tid, w = (w >> 4) if (w >> 4) in TEMPLATES else 0, w & 15     # template number rides in the size byte
        if tid:
            w, h = TEMPLATES[tid][1], TEMPLATES[tid][2]
        w, h = max(MIN_SIZE, min(MAX_SIZE, w)), max(MIN_SIZE, min(MAX_SIZE, h))
        name = clean_text(raw_name, 16) or f"{u.name}'s place"[:16]
        taken = {r.name.lower() for r in self.rooms.values()}
        base, n = name, 2
        while name.lower() in taken:
            name = f"{base[:14]}{n}"
            n += 1
        room = server_fields(Room(rid, w, h, doors={(0, h // 2): 0}, name=name), u.ident, u.name)
        if tid:
            room.style, room.walls = TEMPLATES[tid][3], set(TEMPLATES[tid][4])
            room.fill(tid)
            room.template, room.pristine = tid, True
        self.rooms[rid] = room
        self.dirty = True
        RNS.log(f"{u.name} built room '{name}' ({w}x{h})")
        if self.add_commons_door(room):      # people in the Commons see the new door appear
            n = name.encode()
            self.broadcast(0, [frame(S_ROOMLIST, bytes([1, rid, 0, 0, len(n)]) + n),
                               frame(S_DOOR, bytes([tile(*room.commons_door), rid]))])
            self.bump(self.rooms[0])
        self.enter_room(u, rid)
        if not room.commons_door:
            self.notice(u, "The Commons has no wall space left for a door, but F1 still lists your room.")

    def delete_room(self, u):
        room = self.rooms[u.room]
        if not self.is_owner(u, room):
            return self.notice(u, "You can only delete a room you made, from inside it.")
        for x in list(self.users.values()):
            if x.room == room.id:
                x.room = None            # nobody left to tell
                self.enter_room(x, 0, force=True)
        del self.rooms[room.id]
        for x in self.users.values():    # the number may be reused by a different room later
            x.cache.pop(room.id, None)
        for r in self.rooms.values():    # close doors that led here
            for pos in [k for k, t in r.doors.items() if t == room.id]:
                del r.doors[pos]
                self.bump(r)
                self.broadcast(r.id, [frame(S_DOOR, bytes([tile(*pos), NO_ROOM]))])
        self.dirty = True

    def spawn_point(self, room, came_from):
        """Next to the door we came through if possible, and not on top of someone."""
        now = time.time()
        busy = {x.current(now) for x in self.users.values() if x.room == room.id}
        ok = lambda n: room.walkable(*n) and n not in room.doors and n not in room.portals
        near = [(dx + ax, dy + ay) for (dx, dy), target in room.doors.items() if target == came_from
                for ax, ay in ((1, 0), (0, 1), (-1, 0), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))]
        every = sorted(((x, y) for y in range(room.h) for x in range(room.w)),     # middle of the room first
                       key=lambda t: (abs(t[0] - room.w // 2) + abs(t[1] - room.h // 2), t))
        for free_only in (True, False):
            for n in near + every:
                if ok(n) and not (free_only and n in busy):
                    return n
        return next(iter(room.doors), (0, 0))

    def snapshot(self, room, now, u):
        """What a client needs on entering: the whole room, or 5 bytes if its saved copy is current."""
        quiet = 16 if self.is_quiet(room) else 0
        if u.cache.get(room.id) == room.version:
            frames = [frame(S_SAME, bytes([room.id, room.version >> 8, room.version & 255, quiet]))]
        else:
            fresh = room.template if room.pristine else 0       # untouched template: its number says it all
            frames = [frame(S_ROOM, room.encode((1 if room.locked else 0) | (fresh << 1) | quiet))]
            for (x, y), (addr, name) in room.portals.items():
                frames.append(frame(S_PORTAL, bytes([tile(x, y)]) + addr + name.encode()))
            if not fresh:
                paint = sorted(room.paint.items())
                for i in range(0, len(paint), 100):
                    frames.append(frame(S_PAINT, b"".join(bytes([tile(x, y), c]) for (x, y), c in paint[i:i + 100])))
                items = [(b, tile(x, y)) for (x, y), v in sorted(room.furni.items()) for b in v]
                for i in range(0, len(items), 100):
                    frames.append(frame(S_FURNI, b"".join(bytes(pair) for pair in items[i:i + 100])))
                for (x, y), text in sorted(room.signs.items()):
                    frames.append(frame(S_SIGN, bytes([tile(x, y)]) + text.encode()))
            u.cache[room.id] = room.version
        for x in self.users.values():        # the joins end the snapshot; the client's own is always there
            if x.room == room.id and x.name:
                frames.append(frame(S_JOIN, x.join_bytes(now)))
        return frames

    def enter_room(self, u, rid, force=False):
        now = time.time()
        room = self.rooms[rid]
        if not force:
            why = self.refusal(u, room)
            if why:
                self.notice(u, why)
                return False
        old = u.room
        if old is not None:
            self.leave_games(u)
            self.broadcast(old, [frame(S_LEAVE, bytes([u.id]))], skip=u)
        u.room, u.pos, u.path, u.emote, u.relay_due = rid, self.spawn_point(room, old), None, 0, False
        self.send(u, self.snapshot(room, now, u))
        self.broadcast(rid, [frame(S_JOIN, u.join_bytes(now))], skip=u)
        for r in (self.rooms.get(old), room):
            if r:
                self.update_quiet(r)
        return True

    def tick(self):
        now = time.time()
        for u in list(self.users.values()):
            if u.path and now - u.walk_start >= len(u.path) * STEP_TIME:
                u.pos, u.path = u.path[-1], None
                target = self.rooms[u.room].doors.get(u.pos)
                if target in self.rooms:
                    self.enter_room(u, target)
            if u.relay_due and now - u.last_relay >= QUIET_GAP:      # quiet room: catch the others up
                u.relay_due, u.last_relay = False, now
                dest = u.path[-1] if u.path else u.pos
                self.broadcast(u.room, [frame(S_WALK, bytes([u.id, tile(*u.current(now)), tile(*dest)]))], skip=u)
            u.out.pump()             # keep queued messages flowing
        if self.dirty and now - self.last_save > 5:
            self.save()
        if now - self.last_report > 600:         # every 10 minutes: how much air the world used
            for u in self.users.values():
                self.tally(u)
            if self.air[2] or self.air[3]:
                mins = (now - self.last_report) / 60
                RNS.log(f"traffic, last {mins:.0f} min: {len(self.users)} online, about {self.air[0]} B sent and "
                        f"{self.air[1]} B received on the air ({self.air[2]} + {self.air[3]} packets, "
                        f"{(self.air[0] + self.air[1]) / mins:.0f} B/min)")
            self.air, self.last_report = [0, 0, 0, 0], now

    def run(self, announce_every):
        print(f"\n  {self.name} is open.\n  World address: {RNS.hexrep(self.dest.hash, delimit=False)}\n", flush=True)
        last = 0
        try:
            while True:
                if time.time() - last > announce_every:
                    self.dest.announce(app_data=self.name.encode()[:24])
                    last = time.time()
                try:
                    try:
                        self.process(*self.inbox.get(timeout=0.05))
                        while True:
                            self.process(*self.inbox.get_nowait())
                    except queue.Empty:
                        pass
                    self.tick()
                except Exception:
                    RNS.log("game loop error:\n" + traceback.format_exc())
        finally:
            self.save()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Hopspace server")
    ap.add_argument("--name", default="Hopspace")
    ap.add_argument("--config", default=None, help="Reticulum config directory")
    ap.add_argument("--data", default=None, help="where to keep this world's files (default ~/.hopspace)")
    ap.add_argument("--announce", type=int, default=300, help="seconds between announces")
    ap.add_argument("--batch", type=float, default=None,
                    help="seconds to hold small messages so they share a packet (default: follows each link, 0.15-1)")
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))   # save on shutdown
    try:
        World(a.name, a.config, a.data, a.batch).run(a.announce)
    except KeyboardInterrupt:
        pass

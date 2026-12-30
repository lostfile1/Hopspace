"""The rules for changing a room, shared by the server and by offline building in the client.

apply(room, op, payload) changes the room and returns (frames, error): the messages that
tell everyone else about the change, or a sentence saying why it was refused. Nothing
happened if both are empty.
"""
from protocol import *

BUILD_OPS = (C_PLACE, C_PICKUP, C_ROTATE, C_PAINT, C_STYLE, C_WALL, C_DOOR, C_PORTAL, C_SIGN, C_POSTER, C_TUNE)


def switch(room, pos):
    """Turn whatever can be switched on this tile on or off."""
    if not any(itype(b) in SWITCHABLE for b in room.furni.get(pos, ())):
        return [], None
    on = pos in room.off
    (room.off.discard if on else room.off.add)(pos)
    return [frame(S_SWITCH, bytes([on, tile(*pos)]))], None


def valid_tune(p):
    return len(p) == TUNE_LEN + 1 and p[0] < len(TUNE_STEPS) and all(n <= 48 for n in p[1:]) and any(p[1:])


def apply(room, op, p, rooms=(), standing=(), in_way=()):
    """rooms: ids a door may lead to.  standing / in_way: tiles people are on / about to cross."""
    p = bytes(p)
    if op == C_STYLE:
        room.style = p[0] & 63
        return [frame(S_STYLE, bytes([room.style]))], None
    if op == C_TUNE:
        if not room.has(F_JUKEBOX):
            return [], "Put a jukebox in the room first."
        if not valid_tune(p):
            return [], None
        room.tune, room.track = p, CUSTOM_TRACK
        return [frame(S_TUNE, p)], None
    t = p[1] if op == C_PLACE else p[0]
    pos = untile(t)
    if not room.inside(*pos):
        return [], None
    items = room.furni.get(pos)
    taken = pos in room.walls or pos in room.doors or pos in room.portals
    if op == C_SWITCH:
        return switch(room, pos)
    if op in (C_PLACE, C_SIGN, C_POSTER):
        text = clean_text(p[1:], MAX_SIGN) if op == C_SIGN else ""
        if op == C_SIGN:
            b = item(F_SIGN)
            if not text or (pos not in room.signs and len(room.signs) >= MAX_SIGNS):
                return [], None
        elif op == C_POSTER:
            if len(p) != 10 or (pos not in room.posters and len(room.posters) >= MAX_POSTERS):
                return [], None
            b = item(F_POSTER, p[1] >> 4)
        else:
            b = p[0]
        ftype = itype(b)
        if op != C_PLACE and items and itype(items[-1]) == ftype:
            out = []                                 # already here: just new words or a new picture
        elif ftype not in FURNI or taken or room.count_items() >= MAX_ITEMS:
            return [], None
        else:
            if items:
                if not room.can_stack(pos, ftype):
                    return [], None
                items.append(b)
            else:
                if pos in standing and FURNI[ftype][1]:
                    return [], None
                room.furni[pos] = [b]
            out = [frame(S_FURNI, bytes([b, t]))]
        if op == C_SIGN:
            room.signs[pos] = text
            out.append(frame(S_SIGN, bytes([t]) + text.encode()))
        elif op == C_POSTER:
            room.posters[pos] = (p[1] & 15, p[2:10])
            out.append(frame(S_POSTER, bytes([t, p[1] & 15]) + p[2:10]))
        return out, None
    if op == C_PICKUP:
        if not items:
            return [], None
        room.take_top(pos)
        return [frame(S_UNFURNI, bytes([t]))], None
    if op == C_ROTATE:
        if not items:
            return [], None
        items[-1] = item(itype(items[-1]), irot(items[-1]) + 1)
        return [frame(S_ROTATE, bytes([t, items[-1]]))], None
    if op == C_PAINT:
        if p[1] > 16 or pos in room.walls:
            return [], None
        if p[1]:
            room.paint[pos] = p[1]
        else:
            room.paint.pop(pos, None)
        return [frame(S_PAINT, bytes([t, p[1]]))], None
    if op == C_WALL:
        if pos in room.walls:
            room.walls.discard(pos)
            return [frame(S_WALL, bytes([t, 0]))], None
        if pos in room.doors or pos in room.portals or items or pos in standing or pos in in_way:
            return [], None
        room.walls.add(pos)
        return [frame(S_WALL, bytes([t, 1]))], None
    if op == C_DOOR:
        target = p[1]
        if target == NO_ROOM:
            if pos in room.portals:
                del room.portals[pos]
            elif pos in room.doors:
                if len(room.doors) <= 1:
                    return [], "A room needs at least one door."
                del room.doors[pos]
            else:
                return [], None
        else:
            if target not in rooms or target == room.id:
                return [], "That room does not exist."
            if pos in room.walls or items or pos in room.portals:
                return [], None
            if pos not in room.doors and len(room.doors) >= MAX_DOORS:
                return [], f"A room can have {MAX_DOORS} doors at most."
            room.doors[pos] = target
        return [frame(S_DOOR, bytes([t, target]))], None
    if op == C_PORTAL:
        addr, name = p[1:17], clean_text(p[17:], 16)
        if len(addr) != 16 or pos in room.walls or items or pos in room.doors:
            return [], None
        if pos not in room.portals and len(room.portals) >= MAX_PORTALS:
            return [], f"A room can have {MAX_PORTALS} doors to other worlds at most."
        room.portals[pos] = (addr, name)
        return [frame(S_PORTAL, bytes([t]) + addr + name.encode())], None
    return [], None

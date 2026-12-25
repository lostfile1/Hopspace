# Hopspace

A social world made only of rooms its players build. Isometric avatars, chat
bubbles, furniture, mini-games - all carried over the Reticulum network, so it
works on LoRa (RNode), packet radio, TCP, or anything else Reticulum can use.

![A player-built room](screenshots/player-room.png)

There is no pre-built hotel. You land in the "Commons", whose walls fill up
with doors: every room a player makes gets one automatically. Walk through a
door or open the room list to visit what people have made - or build your own.

## Run it

    pip install rns pygame

    python3 server.py --name "My World"      # prints the world address
    python3 client.py --name Zed <address>   # or omit the address to join
                                             # the first world you hear announce

A server announces itself every 5 minutes (`--announce` changes that), so
giving the client the address is the quick way in.

Both use your normal Reticulum config (`~/.reticulum/config`). To play over
LoRa, add your RNode there (use the legal frequency for your region):

    [[RNode LoRa]]
      type = RNodeInterface
      enabled = yes
      port = /dev/ttyUSB0
      frequency = 915000000
      bandwidth = 500000
      txpower = 7
      spreadingfactor = 8
      codingrate = 5

## Getting around

| Do this | To |
|---|---|
| Rooms button, F1 or Ctrl+1 | room list (busiest first); click a room to visit |
| Avatar button, F2 or Ctrl+2 | avatar editor: skin, hair, clothes, accessory |
| Friends button, F3 or Ctrl+3 | friends list; click an online friend to join their room |
| Build button, F4 or Ctrl+4 | build menu |
| Chat button, F5 or Ctrl+5 | chat log with timestamps (mouse wheel scrolls) |
| Stats button, F6 or Ctrl+6 | where the radio traffic is going (see below) |
| Left click a tile | walk there - you start moving at once |
| Left click a jukebox | next tune / off (10 tunes; everyone in the room hears it) |
| Left click a game table | open its board |
| Type + Enter | chat |
| `/wave` `/dance` `/jump` | emotes |
| `/w <name> <message>` | whisper to someone anywhere in the world |
| `/friend <name>` | ask to be friends, or accept their request |
| `/go <room>`, `/home` | jump to a room by name / to a room you made |
| `/sync` | re-send the room if something looks wrong |
| Help button or `/help` | list every command |

Green tiles are doors to other rooms; point at one to see where it leads.
Purple tiles are doors to another world (another server): step on one and the
client reconnects there. `/back` returns to the world you came from.

### Games

A game table holds tic-tac-toe, four in a row, checkers or ships (a small
battleship: each side hides ships of 3, 2 and 2 squares). Buttons under the
board start a new game of any kind. The first two people to move take the two
seats; everyone else in the room can watch.

## Building your own room

| Do this | To |
|---|---|
| `/create <name> [w h]` | make an empty room (4-14 tiles a side, up to 3 per person) |
| `/template <kind> <name>` | make a furnished room: cafe, lounge, arcade, garden or bedroom |
| Build button, or Tab | enter build mode and choose an item or tool (50 kinds of furniture) |
| Right click | place the chosen item, or pick up what is there |
| Rotate button or Ctrl+R | turn the item you are about to place (the preview turns with it) |
| Shift+right click, or middle click | turn an item that is already placed |
| Esc, or the Exit build button | leave build mode |
| Ctrl+Z or `/undo` | take back your last building step |
| "wall" tool | add or remove a wall on a tile |
| "paint" tool | colour single floor tiles; click a swatch to pick one of 16 colours |
| `/floor`, `/walls` | cycle the whole room's floor / wall colour |
| `/door <room>` then right click | put a door to another room on that tile |
| `/portal <address> [room]` then right click | put a door to another world |
| "door" tool on a door | remove it (a room keeps at least one) |
| `/delete` | delete the room you are standing in |

You start outside build mode, where right click does nothing, so you can't
move furniture by accident. While building, a see-through preview shows what
a right click will do. Chairs, sofas, beds and benches face four ways;
screens, shelves, mirrors and signs show their front in two of the four.
Small things (lamp, plant, tv, computer, candle, flowers, fish tank, radio,
teddy, gift, globe) stack on tables, desks, counters and crates. Every new
room gets a door in the Commons. `/address` shows this world's address so
others can link to it.

![Every kind of furniture](screenshots/furniture.png)

## Running your room

| Command | Effect |
|---|---|
| `/allow <name>`, `/disallow <name>` | let a friend build in your room |
| `/kick <name>` | send someone back to the Commons |
| `/ban <name>`, `/unban <name>` | keep someone out |
| `/lock`, `/unlock` | only you and people you allow can enter |
| `/limit <n>` | cap visitors (0 = no cap) |
| `/quiet on`, `off`, `auto` | slow movement updates to save airtime (auto: from 8 people) |

## Just for you

These change only your own screen and send nothing.

| Do this | To |
|---|---|
| Drag the window edge, F11 | resize (the game scales with it) / full screen |
| `/zoom`, Ctrl+wheel, Ctrl+plus/minus | zoom the room in and out |
| `/light auto`, `day`, `dusk`, `night` | lighting; auto follows your clock, and lamps glow at night |
| `/sound on`, `off` | footsteps, chat and door sounds, jukebox |
| `/mute <name>`, `/unmute <name>` | hide someone's chat on your side |

Settings are kept in `~/.hopspace/settings.json`. To move the panel shortcuts
to other keys, edit its `"keys"` entry, for example
`"keys": {"rooms": "f6", "chat": "f9"}`.

## Watching the radio

The top right corner shows the link: signal bars, signal strength and
signal-to-noise ratio (when the link is a radio), round-trip time, and bytes
of game data sent and received.

The **Stats** panel breaks the traffic down by kind (movement, chat, building,
entering rooms and so on) and estimates what it really cost on the air. That
estimate matters more than the game-data figure: Reticulum wraps every packet
in a header and encryption, so a packet costs at least 83 bytes on the air,
and the other side answers each one with a 115-byte acknowledgement. A 3-byte
chat line sent alone therefore costs about 200 bytes of airtime.

That is why messages are batched. Small messages wait for a short window and
leave together in one packet. The window follows the link: about 0.15 s on a
fast link, up to 1 s over LoRa. Your own avatar still moves instantly. In a
test scene with three people walking and chatting while a fourth decorated,
one client received:

| Batching window | Packets | On the air |
|---|---|---|
| none | 47 | about 9,900 B |
| 0.15 s (fast link) | 12 | about 3,200 B |
| 1 s (LoRa) | 4 | about 1,500 B |

`/batch <seconds>` sets the window by hand on the client and `/batch auto`
returns to following the link; the server takes `--batch <seconds>`. The
server also logs its total estimated airtime every 10 minutes.

## Keys and ownership

Your key is made on first run and kept in `~/.hopspace/key_<name>`. When you
connect, the client proves it holds that key, and the server ties your rooms,
friends, bans and build permissions to it - not to your nickname. Keep the
file to keep your rooms. The same key works in every world. The server keeps
its state in `~/.hopspace/world.json` (or the folder given with `--data`).

## Why it fits on LoRa

- Walking is one 5-byte message (who, from tile, to tile). Every client runs
  the same pathfinder, so nobody streams positions. Your own avatar moves the
  moment you click, without waiting for the radio.
- Placing, rotating or painting is 4 bytes (an item's kind and direction share one byte); an emote or a look change 3-5;
  a game move 4-5 up and 12-27 down.
- Common chat lines ("hello", "brb", "lol", "thanks" and about 30 more) are
  sent as a single byte.
- Rooms are cached. Every room has a version number; the client keeps a copy
  of each room it has seen and tells the server which versions it holds
  (3 bytes per room, once per connection). Coming back to an unchanged room
  costs 5 bytes plus who is in it, where a full furnished room is 100-400.
- A room made from a template and not yet changed is sent as its template
  number - no furniture list at all.
- In a busy room, movement is relayed at most once every 8 seconds per person.
- Room and friend lists are only sent when you connect or open them.
- Jukebox music, sound effects, lighting and all art are made by each client.
  Nothing is downloaded.
- Messages go over a Reticulum Channel, which resends lost packets and keeps
  them in order. Small messages are held for a short window and sent together,
  because every packet carries about 200 bytes of overhead and acknowledgement
  however small it is (see "Watching the radio"). If the link itself drops, the client reconnects and returns you to
  the room you were in.
- Every packet stays under 380 bytes, inside Reticulum's link limit.

On a slow LoRa setting expect a second or more of delay for other people's
actions, and keep rooms to a handful of people - everyone in a room shares
the same airtime.

## Files

- `server.py` - the world server
- `client.py` - the game client
- `protocol.py` - the wire format both sides share
- `games.py` - rules for the mini-games (server side)

## License

MIT - see `LICENSE`.

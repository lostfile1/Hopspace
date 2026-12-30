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
    python3 client.py <address>              # first time: asks what to call you
    python3 client.py                        # afterwards: same name, same avatar, same world

The client remembers who you are between runs: your name, your avatar, your
key and the last world address you gave it. `--name <name>` sets the name from
the command line, `/name <new name>` changes it in the game, and `--any` joins
the first world heard announcing in place of the remembered one. A server
announces itself every 5 minutes (`--announce` changes that), and the start
screen and the Worlds panel list every world your client has heard.

To leave a world running on a Raspberry Pi, see `docs/raspberry-pi.md`. For
Android (experimental), see `docs/android.md`.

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
| Mail button, F7 or Ctrl+7 | letters from friends; click one to answer |
| Worlds button, F8 or Ctrl+8 | every world heard on the air; click one to go there |
| Stats button, F6 or Ctrl+6 | where the radio traffic is going (see below) |
| Left click a tile | walk there - you start moving at once |
| Left click a jukebox | next tune / off (10 tunes; everyone in the room hears it) |
| Left click a game table | open its board |
| Left click a lamp, fire, screen, fountain... | turn it on or off for everyone |
| `/mail <friend> <message>` | write to a friend; it waits for them until they connect |
| Type + Enter | chat |
| `/wave` `/dance` `/jump` | emotes |
| Buttons top right, or `/heart` `/laugh` `/yes` `/wow` `/sad` `/what` `/clap` `/zzz` | a quick reaction over your head |
| Left click a notice board or guest book | read the notes; with it open, type and press Enter to leave one |
| `/w <name> <message>` | whisper to someone anywhere in the world |
| `/friend <name>` | ask to be friends, or accept their request |
| `/go <room>`, `/home` | jump to a room by name / to a room you made |
| `/sync` | re-send the room if something looks wrong |
| `/name <new name>` | rename yourself (your rooms, friends and avatar come with you) |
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
| Build button, or Tab | enter build mode and choose an item or tool (56 kinds of furniture) |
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
| `/poster`, or pick "poster" | draw an 8x8 picture, then right click to hang it |
| `/tune` | write a 16-note melody for the room's jukebox |
| `/sign <words>` then right click | put up a sign (on the floor or a table), or reword one |
| `/delete` | delete the room you are standing in |

You start outside build mode, where right click does nothing, so you can't
move furniture by accident. While building, a see-through preview shows what
a right click will do. Chairs, sofas, beds and benches face four ways;
screens, shelves, mirrors and signs show their front in two of the four.
Small things (lamp, plant, tv, computer, candle, flowers, fish tank, radio,
teddy, gift, globe) stack on tables, desks, counters and crates. Every new
room gets a door in the Commons. A sign shows its words when you stand near it
or point at it. Notice boards and guest books keep the latest 12 notes; you
can take down your own, and a room's owner can take down any. `/address` shows this world's address so
others can link to it.

![Every kind of furniture](screenshots/furniture.png)

A cat basket or dog basket brings a pet that wanders the room.

### Building with no connection

The start screen lists your own rooms from the last world you visited. Open
one and decorate it; your changes are kept on your computer and uploaded in
as few packets as possible the next time you connect. If someone else changed
the room meanwhile, whatever still fits is applied and you are told how many
changes did not.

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
| `/weather on`, `off` | windows showing the sky: rain, snow and seasons from the clock |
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
in a header and encryption, so a packet costs at least 83 bytes on the air
however little it carries.

Three things keep the packet count down:

- **Batching.** Small messages wait for a short window and leave together in
  one packet. The window follows the link: about 0.15 s on a fast link, up to
  1 s over LoRa. Your own avatar still moves instantly.
- **Light acknowledgements.** Reticulum's own reliable channel answers every
  packet with a 115-byte proof. Hopspace instead numbers its packets and
  carries "I have everything up to N" in 2 bytes of whatever it sends next,
  so in a two-way exchange acknowledgements are free; when there is nothing
  to send back, one 83-byte packet acknowledges everything received so far.
  Lost packets are resent and delivered in order (`tests/wire_test.py` checks
  this at up to 30% loss with duplicates and reordering).
- **One packet for the whole room.** With three or more people in a room, what
  happens there is broadcast once instead of being sent to each person. In a
  two-minute test with six people, everything on the air for the whole room
  fell from about 42,200 to 12,400 bytes. Each client first proves that it
  hears the broadcasts; anyone who does not (Reticulum only delivers them to
  direct neighbours) keeps getting their own copies. Missed packets are
  noticed by number and repeated (`tests/cast_test.py`).

A test scene with three people walking and chatting while a fourth decorated,
before room-wide packets were added,
as received by one client:

| Setup | On the air |
|---|---|
| no batching, Reticulum acknowledgements | about 9,900 B |
| 0.15 s window, Reticulum acknowledgements | about 3,200 B |
| 0.15 s window, light acknowledgements | about 1,950 B |
| 1 s window (LoRa), light acknowledgements | about 875 B |

`/batch <seconds>` sets the window by hand on the client and `/batch auto`
returns to following the link; the server takes `--batch <seconds>`. The
server also logs its total estimated airtime every 10 minutes.

### Testing a link

`/radiotest`, or the Radio test button in the Stats panel, sends 24 packets of
three sizes to the server and back. It reports how many were lost and in which
direction, the round trip for each size, the usable speed, and whether a
different batching window would help. It takes a few seconds on a fast setting
and stops after two minutes on a slow one. Run it with nobody else playing.

`/log on` writes the link's readings to a spreadsheet file in
`~/.hopspace/logs` every 10 seconds, along with test results and dropped
links. `/log <note>` adds a remark such as "200 m, behind the hill", so you can
match readings to places later. The file holds no names, chat, keys or
addresses, other than what you write in your own notes. `/log off` ends it.

## Keys and ownership

Your key is made on first run and kept in `~/.hopspace/key`. When you connect,
the client proves it holds that key, and the server ties your rooms, friends,
bans and build permissions to it - not to your nickname, so renaming yourself
changes nothing else. Keep the file to keep your rooms. The same key works in
every world. Your name, avatar and last world are in `~/.hopspace/profile.json`.

If your radio drops and you reconnect, the server recognises the key and
retires the old connection, so you come back under your own name and no
"ghost" of you is left standing in the room.

The server keeps its state in `~/.hopspace/world.json` (or the folder given
with `--data`).

**Back your key up:** `/backup` in the game, or `python3 client.py --backup-key
FILE`, writes it to a small text file. `/restore FILE` or `--restore-key FILE`
brings it back on another computer. Anyone who has that file can be you.

A room's broadcasts are encrypted with a key only the people in that room are
given, and it is replaced when someone is kicked or banned. Because everyone in
the room shares it, a modified client could forge messages to the others there.

## Why it fits on LoRa

- Walking is one 5-byte message (who, from tile, to tile). Every client runs
  the same pathfinder, so nobody streams positions. Your own avatar moves the
  moment you click, without waiting for the radio.
- A reaction is 3 bytes. A sign's words travel once and are then part of the
  cached room. A board's notes are only sent when someone opens it, and
  reopening an unchanged board costs 6 bytes.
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
- Delivery is reliable and in order, with lost packets resent, using 2-byte
  acknowledgements that ride along with other traffic. Small messages are held
  for a short window and sent together, because every packet costs at least
  83 bytes on the air however small it is (see "Watching the radio"). If the link itself drops, the client reconnects and returns you to
  the room you were in.
- Every packet stays under 380 bytes, inside Reticulum's link limit.

On a slow LoRa setting expect a second or more of delay for other people's
actions, and keep rooms to a handful of people - everyone in a room shares
the same airtime.

## Files

- `server.py` - the world server
- `client.py` - the game client
- `protocol.py` - the wire format both sides share
- `radio.py` - the radio test and the link log
- `building.py` - rules for changing a room, used by the server and offline building
- `deploy/`, `docs/` - running a world on a Raspberry Pi
- `android/` - packaging for the experimental Android app
- `games.py` - rules for the mini-games (server side)
- `tests/wire_test.py` - checks the delivery layer on a simulated lossy link
- `tests/cast_test.py` - the same for room-wide packets
- `tests/radio_test.py` - checks the radio test against links of known speed and loss

## License

MIT - see `LICENSE`.

# Playing on an Android phone

**Status: experimental.** The tap controls are tested on a computer
(`python3 client.py --touch`). Nothing here has been run on a real phone yet.

## Controls

On Android the client switches to tap controls by itself:

| Do this | To |
|---|---|
| Tap a tile | walk; tap a lamp, jukebox or game table to use it |
| Tap the bar at the bottom | open the keyboard; what you type shows at the top |
| Build, pick an item, tap a tile | place it; tap it again to pick it up |
| Long press on an item while building | turn it |
| Undo, Rotate, Exit build | buttons at the top right while building |
| Back button | close the panel, then leave build mode |

## Way 1: a Python app

Install Pydroid 3, install `rns` and `pygame` with its Pip menu, copy
`client.py`, `protocol.py`, `building.py` and `radio.py` into one folder, and run
`client.py`.

## Way 2: build an app

In your copy of the repository on GitHub, open Actions, choose "Android app"
and press "Run workflow". The APK is attached to the finished run. This build
has not been tried yet, so expect to adjust `android/buildozer.spec`.

## Reaching the radio

The simplest route is Wi-Fi: a computer or Raspberry Pi with the RNode runs
`rnsd`, and the phone finds it on the same network. In that machine's
`~/.reticulum/config`, set `enable_transport = Yes` and keep an
`AutoInterface` beside the RNode section. A phone connected this way is more
than one hop from the world, so it does not use the shared room channel and
gets its own copy of each message.

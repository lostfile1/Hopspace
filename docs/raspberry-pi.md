# Running a world on a Raspberry Pi

A Pi with an RNode on a USB port makes a good always-on world: it starts by
itself, comes back after a power cut, and needs no screen.

## Set it up

    git clone https://github.com/lostfile1/Hopspace
    cd Hopspace
    ls /dev/ttyUSB* /dev/ttyACM*                         # find the RNode's port
    sudo sh deploy/install-pi.sh "My World" /dev/ttyUSB0

The last lines printed include the world address. Give it to your players, or
let them find the world in the Worlds panel (it announces every 5 minutes).

The script creates a `hopspace` user, installs the server in `/opt/hopspace`,
and starts it as a service. Run the script again after `git pull` to update;
your world and settings are kept.

## Settings

| File | What it holds |
|---|---|
| `/etc/hopspace/server.env` | the world's name |
| `/etc/hopspace/reticulum/config` | radio settings: every radio must match, and be legal where you live |
| `/var/lib/hopspace/` | the world itself. **Back this folder up**: `identity` is the world's address |

After changing anything: `sudo systemctl restart hopspace`

If you already run `rnsd` or another Reticulum program on the Pi, only one of
them can hold the RNode. Leave the radio with `rnsd`, change `share_instance`
to `Yes`, and remove the RNode section from Hopspace's config.

## Looking after it

    journalctl -u hopspace -f          # watch it live
    systemctl status hopspace          # is it running?

Every 10 minutes of activity it logs how much airtime the world used.

## Power cuts

The world is saved within 5 seconds of a change, written fully to the card
before the old copy is replaced, and the previous copy is kept as
`world.json.bak`. If the newest file is damaged the server loads the backup
and sets the damaged one aside.

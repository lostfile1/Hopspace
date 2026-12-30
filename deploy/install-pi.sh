#!/bin/sh
# Installs the Hopspace server as a service on a Raspberry Pi (or any Debian system).
#   sudo sh deploy/install-pi.sh "My World" /dev/ttyUSB0
# Running it again updates the program and keeps your world and settings.
set -eu

[ "$(id -u)" = 0 ] || { echo "Please run this with sudo."; exit 1; }
NAME="${1:-Hopspace}"
PORT="${2:-}"
SRC="$(cd "$(dirname "$0")/.." && pwd)"

apt-get install -y python3-venv
id hopspace >/dev/null 2>&1 || useradd --system --home-dir /var/lib/hopspace --shell /usr/sbin/nologin hopspace
mkdir -p /opt/hopspace /etc/hopspace/reticulum
for f in server.py protocol.py building.py games.py; do install -m 644 "$SRC/$f" /opt/hopspace/; done
[ -d /opt/hopspace/venv ] || python3 -m venv /opt/hopspace/venv
/opt/hopspace/venv/bin/pip install --upgrade rns

[ -f /etc/hopspace/server.env ] || printf 'WORLD_NAME="%s"\n' "$NAME" > /etc/hopspace/server.env

if [ ! -f /etc/hopspace/reticulum/config ]; then
    [ -n "$PORT" ] || PORT=/dev/ttyUSB0
    cat > /etc/hopspace/reticulum/config <<CONFIG
[reticulum]
  enable_transport = No
  share_instance = No

[logging]
  loglevel = 3

[interfaces]
  [[Local network]]
    type = AutoInterface
    enabled = yes

  # Every radio must use the same five settings, and they must be legal where you live.
  [[RNode LoRa]]
    type = RNodeInterface
    enabled = yes
    port = $PORT
    frequency = 915000000
    bandwidth = 500000
    txpower = 7
    spreadingfactor = 8
    codingrate = 5
CONFIG
fi
chown -R hopspace:hopspace /etc/hopspace

install -m 644 "$SRC/deploy/hopspace.service" /etc/systemd/system/hopspace.service
systemctl daemon-reload
systemctl enable hopspace
systemctl restart hopspace
sleep 6
journalctl -u hopspace -n 20 --no-pager
echo
echo "The world address is in the lines above. To see it again:  journalctl -u hopspace | grep address"

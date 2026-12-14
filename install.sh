#!/bin/bash
# airplay-avr installer: turns a Raspberry Pi into an AirPlay 2 receiver that
# runs your AV receiver the way built-in AirPlay does.
#
#   sudo ./install.sh [options]
#
#   --name NAME       name in the AirPlay menu (default: the Pi's hostname)
#   --config FILE     use FILE as /etc/default/airplay-avr (e.g. a saved setup)
#   --rebuild         rebuild nqptp and shairport-sync even if already installed
#   --no-auto-update  skip nightly OS updates and the weekly AirPlay rebuild
#   --overclock       Raspberry Pi 1 only: apply its 950 MHz "High" preset
#
# Safe to run again, to update airplay-avr or change these options; your
# settings in /etc/default/airplay-avr are kept.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
BIN=/usr/local/bin
SHARE=/usr/local/share/airplay-avr
CONF=/etc/default/airplay-avr
UNITS=/etc/systemd/system

usage() { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

NAME="" CONFIG="" REBUILD=0 AUTO_UPDATE=1 OVERCLOCK=0
while [ $# -gt 0 ]; do
  case "$1" in
    --name) NAME="${2:?--name needs a value}"; shift 2 ;;
    --config) CONFIG="${2:?--config needs a file}"; shift 2 ;;
    --rebuild) REBUILD=1; shift ;;
    --no-auto-update) AUTO_UPDATE=0; shift ;;
    --overclock) OVERCLOCK=1; shift ;;
    -h|--help) usage ;;
    *) echo "Unknown option: $1" >&2; usage 2 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo $0" >&2; exit 1; }
command -v apt-get >/dev/null || { echo "Needs Raspberry Pi OS or another Debian-based system." >&2; exit 1; }
[ -z "$CONFIG" ] || [ -f "$CONFIG" ] || { echo "No such file: $CONFIG" >&2; exit 1; }

step() { printf '\n==> %s\n' "$*"; }
MODEL="$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo unknown)"
is_pi1() { case "$MODEL" in "Raspberry Pi Model "[AB]*) return 0 ;; *) return 1 ;; esac; }

# ------------------------------------------------------------------ packages --
step "Installing packages"
PKGS=(build-essential git autoconf automake libtool pkg-config
      libpopt-dev libconfig-dev libasound2-dev avahi-daemon libavahi-client-dev libssl-dev
      libsoxr-dev libplist-dev libsodium-dev uuid-dev libgcrypt-dev xxd libplist-utils
      libavutil-dev libavcodec-dev libavformat-dev libglib2.0-dev
      alsa-utils v4l-utils dbus python3 python3-dbus)
apt-get update
# Only on newer releases (trixie has the systemd build files here; bookworm doesn't).
if apt-cache show systemd-dev >/dev/null 2>&1; then
  PKGS+=(systemd-dev)
fi
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${PKGS[@]}"

if dpkg -s shairport-sync >/dev/null 2>&1; then
  step "Removing Debian's shairport-sync package (it's built without AirPlay 2)"
  systemctl disable --now shairport-sync 2>/dev/null || true
  apt-get remove -y shairport-sync
fi

# --------------------------------------------------------------- airplay-avr --
step "Installing airplay-avr"
getent group shairport-sync >/dev/null || groupadd -r shairport-sync
getent passwd shairport-sync >/dev/null ||
  useradd -r -M -g shairport-sync -s /usr/sbin/nologin -G audio shairport-sync
usermod -aG audio,video shairport-sync      # video: HDMI-CEC (/dev/cec*)
install -m 0755 "$HERE/bin/airplay-avr" "$HERE/bin/airplay-avr-wake" \
  "$HERE/bin/airplay-avr-idle" "$HERE/bin/airplay-avr-update" "$BIN/"
cc -O2 -Wall -o "$BIN/airplay-avr-volume" "$HERE/src/airplay-avr-volume.c"
install -d "$SHARE"
install -m 0644 "$HERE/config/shairport-sync.conf.in" "$HERE/config/airplay-avr.conf" "$SHARE/"
install -d -o shairport-sync -g shairport-sync -m 0755 /var/lib/airplay-avr

# ---------------------------------------------------- nqptp + shairport-sync --
airplay2_ready() {
  local v
  v="$("$BIN/shairport-sync" -V 2>/dev/null)" || return 1
  [ -x "$BIN/nqptp" ] && [[ "$v" == *AirPlay2* ]] && [[ "$v" == *dbus* ]]
}
if [ "$REBUILD" = 1 ] || ! airplay2_ready; then
  step "Building nqptp and shairport-sync with AirPlay 2 (about an hour on a Pi 1, minutes on a Pi 4)"
  "$BIN/airplay-avr-update" --install
else
  step "shairport-sync $("$BIN/shairport-sync" -V | cut -d- -f1) with AirPlay 2 is already installed (--rebuild to build again)"
  # This version of airplay-avr may need it built with other options.
  "$BIN/airplay-avr-update" --flags || echo "Rebuild failed; keeping the current build."
fi

# ------------------------------------------------------------------ settings --
step "Settings: $CONF"
NEW_CONF=0
if [ -n "$CONFIG" ]; then
  install -m 0644 "$CONFIG" "$CONF"
  echo "Installed $CONFIG"
elif [ ! -f "$CONF" ]; then
  install -m 0644 "$HERE/config/airplay-avr.conf" "$CONF"
  NEW_CONF=1
else
  echo "Keeping your settings"
fi
[ -z "$NAME" ] || "$BIN/airplay-avr" set AIRPLAY_NAME "$NAME"
if [ "$NEW_CONF" = 1 ] && grep -q '^RECEIVER_CONTROL=onkyo' "$CONF"; then
  echo "Looking for the receiver on the network..."
  "$BIN/airplay-avr" discover --save || true
fi

# ------------------------------------------------------------------ services --
step "Starting AirPlay"
if [ -f "$UNITS/airplay-avr-volume.service" ]; then    # 1.0 name of airplay-avr.service
  systemctl disable --now airplay-avr-volume.service 2>/dev/null || true
  rm -f "$UNITS/airplay-avr-volume.service"
fi
install -m 0644 "$HERE/systemd/airplay-avr.service" "$UNITS/"
for unit in nqptp.service shairport-sync.service avahi-daemon.service; do
  install -D -m 0644 "$HERE/systemd/dropins/$unit.d/airplay-avr.conf" "$UNITS/$unit.d/airplay-avr.conf"
done
systemctl daemon-reload
systemctl enable nqptp shairport-sync airplay-avr
systemctl restart nqptp
"$BIN/airplay-avr" configure --restart

# ------------------------------------------------------------- auto-updates --
if [ "$AUTO_UPDATE" = 1 ]; then
  step "Automatic updates: OS updates nightly, AirPlay rebuild weekly, never mid-song"
  DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends unattended-upgrades
  install -m 0644 "$HERE/config/apt/20auto-upgrades" \
    "$HERE/config/apt/52airplay-avr-unattended-upgrades" /etc/apt/apt.conf.d/
  for unit in apt-daily.timer apt-daily-upgrade.timer apt-daily.service apt-daily-upgrade.service; do
    install -D -m 0644 "$HERE/systemd/dropins/$unit.d/airplay-avr.conf" "$UNITS/$unit.d/airplay-avr.conf"
  done
  install -m 0644 "$HERE/systemd/airplay-avr-update.service" "$HERE/systemd/airplay-avr-update.timer" "$UNITS/"
  systemctl daemon-reload
  systemctl enable --now apt-daily.timer apt-daily-upgrade.timer airplay-avr-update.timer
fi

# ----------------------------------------------------------------- overclock --
BOOTCFG=/boot/firmware/config.txt
[ -f "$BOOTCFG" ] || BOOTCFG=/boot/config.txt
if [ "$OVERCLOCK" = 1 ]; then
  if ! is_pi1; then
    echo "--overclock is only for a Raspberry Pi 1 (this is: $MODEL); skipped."
  elif grep -q '^# airplay-avr overclock' "$BOOTCFG"; then
    echo "Overclock already set in $BOOTCFG."
  else
    step "Overclocking to 950 MHz (delete the airplay-avr block in $BOOTCFG to undo)"
    cat >> "$BOOTCFG" <<'EOF'

# airplay-avr overclock (Raspberry Pi 1 "High" preset)
[pi1]
arm_freq=950
core_freq=250
sdram_freq=450
over_voltage=6
[all]
EOF
    echo "Reboot to apply:  sudo reboot"
  fi
fi

# ---------------------------------------------------------------------- done --
step "Done"
"$BIN/airplay-avr" status || true
echo
echo "Next:"
echo " - Pick this Pi in the AirPlay menu on a phone or Mac and play something."
echo " - Settings:  $CONF   (apply with: sudo airplay-avr configure --restart)"
echo " - Log:       journalctl -t airplay-avr -f"
if is_pi1 && ! grep -qE '^arm_freq=(9|1)[0-9]{2,3}' "$BOOTCFG" 2>/dev/null; then
  echo " - On a Pi 1, AirPlay 2 is smoother overclocked:  sudo ./install.sh --overclock"
fi

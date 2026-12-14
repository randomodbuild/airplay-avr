#!/bin/bash
# Remove airplay-avr. By default AirPlay itself (nqptp and shairport-sync) stays
# installed and keeps working, just without the receiver integration.
#
#   sudo ./uninstall.sh [--all] [--purge]
#
#   --all    also remove nqptp and shairport-sync, and their sources
#   --purge  also delete your settings, /etc/default/airplay-avr
#
# Nightly OS security updates stay on (/etc/apt/apt.conf.d/20auto-upgrades).
set -euo pipefail

ALL=0 PURGE=0
for arg in "$@"; do
  case "$arg" in
    --all) ALL=1 ;;
    --purge) PURGE=1 ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo $0" >&2; exit 1; }

BIN=/usr/local/bin
UNITS=/etc/systemd/system
SHAIRPORT_CONF=/etc/shairport-sync.conf

echo "==> Removing airplay-avr"
systemctl disable --now airplay-avr.service airplay-avr-volume.service airplay-avr-update.timer \
  2>/dev/null || true
rm -f "$UNITS/airplay-avr.service" "$UNITS/airplay-avr-volume.service" "$UNITS/airplay-avr-update.service" \
      "$UNITS/airplay-avr-update.timer"
for dropin in "$UNITS"/*.d/airplay-avr.conf; do
  [ -e "$dropin" ] || continue
  rm -f "$dropin"
  rmdir --ignore-fail-on-non-empty "$(dirname "$dropin")"
done
rm -f /etc/apt/apt.conf.d/52airplay-avr-unattended-upgrades
rm -f "$BIN/airplay-avr" "$BIN/airplay-avr-wake" "$BIN/airplay-avr-idle" \
      "$BIN/airplay-avr-update" "$BIN/airplay-avr-volume"
rm -rf /usr/local/share/airplay-avr /var/lib/airplay-avr
systemctl daemon-reload

if [ "$ALL" = 1 ]; then
  echo "==> Removing nqptp and shairport-sync"
  systemctl disable --now shairport-sync nqptp 2>/dev/null || true
  for name in shairport-sync nqptp; do
    if [ -d "/usr/local/src/$name" ]; then
      make -C "/usr/local/src/$name" uninstall >/dev/null 2>&1 || true
      rm -rf "/usr/local/src/$name"
    fi
    rm -f "$BIN/$name" "$BIN/$name.prev"
  done
  rm -f "$SHAIRPORT_CONF"
  systemctl daemon-reload
elif grep -qs "Written by airplay-avr" "$SHAIRPORT_CONF"; then
  # The config points at the hooks just removed: replace it with a plain one
  # that keeps the AirPlay name and audio output.
  echo "==> Writing a plain $SHAIRPORT_CONF"
  name="$(sed -n 's/^[[:space:]]*name = \(".*"\);/\1/p' "$SHAIRPORT_CONF" | head -n 1)"
  device="$(sed -n 's/^[[:space:]]*output_device = \(".*"\);/\1/p' "$SHAIRPORT_CONF" | head -n 1)"
  {
    echo "general = {"
    [ -z "$name" ] || echo "  name = $name;"
    echo '  output_backend = "alsa";'
    echo "};"
    echo "alsa = {"
    [ -z "$device" ] || echo "  output_device = $device;"
    echo "};"
  } > "$SHAIRPORT_CONF"
  systemctl try-restart shairport-sync || true
fi

if [ "$PURGE" = 1 ]; then
  rm -f /etc/default/airplay-avr
else
  [ -f /etc/default/airplay-avr ] && echo "Kept your settings in /etc/default/airplay-avr (--purge removes them)."
fi
echo "Done."

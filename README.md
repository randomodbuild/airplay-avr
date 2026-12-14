# airplay-avr

Turn a Raspberry Pi into an AirPlay 2 receiver for an AV receiver that doesn't
have AirPlay 2, and make it act like the AirPlay built into a newer one:

- **Turns the receiver on and switches it to the Pi** when you press play, over
  HDMI-CEC, with network control as a backup. If the receiver is already on, the
  music starts right away and the input switch happens in the background.
- **Two-way volume sync.** Your phone's volume slider sets the receiver's own
  volume, and the receiver's knob or remote moves the slider on your phone. It
  feels the same as a receiver with native AirPlay. The Pi always sends
  full-level audio, so you never lose resolution to digital attenuation.
- **Optional auto-standby** once AirPlay has been idle for a while, but only if
  the receiver is still on the Pi's input, so it never cuts off the TV.
- **Looks after itself.** Nightly OS security updates and a weekly rebuild of
  the AirPlay software from its stable branch, with automatic rollback. Neither
  runs while music is playing, and the services restart themselves after a crash.
- **Runs on anything from a Raspberry Pi 1** (ARMv6, overclocked) up. The parts
  that decide how fast things feel are kept light enough for one slow core.

AirPlay itself is [shairport-sync](https://github.com/mikebrady/shairport-sync)
with [nqptp](https://github.com/mikebrady/nqptp), built from source with AirPlay
2 support. airplay-avr is the glue between them and the receiver.

There's a short write-up, with a photo of the setup, on my blog:
[Adding AirPlay 2 to my old Onkyo receiver with an original Raspberry Pi](https://www.randomodbuild.com/posts/airplay-avr/).

## Requirements

- A Raspberry Pi with Raspberry Pi OS (Lite is fine), 32- or 64-bit, bookworm
  or newer, on the same network as your phone. Wired Ethernet is best on a Pi 1.
- An HDMI cable from the Pi into the receiver.
- **For volume sync and network control:** an Onkyo, Integra or Onkyo-made
  Pioneer receiver on the network. These speak eISCP, the protocol behind the
  Onkyo Remote app. Turn on *Network Standby* in its setup menu, so it listens
  while it's off.
- Any other receiver with HDMI-CEC still gets power-on and input switching
  (`RECEIVER_CONTROL=none`). The Pi then sets the volume itself.

Tested on a Raspberry Pi 1 Model B (Raspberry Pi OS Lite 32-bit, trixie) with an
Onkyo TX-NR616 on its Wi-Fi adapter.

## Install

On the Pi:

```bash
git clone https://github.com/randomodbuild/airplay-avr.git
cd airplay-avr
sudo ./install.sh --name "Living Room"
```

The first install builds shairport-sync. That takes a few minutes on a Pi 4, but
around an hour on a Pi 1. Add `--overclock` on a Pi 1 for its 950 MHz preset.
AirPlay 2 runs more smoothly with it.

The installer looks for the receiver on the network and saves its address.
Then:

1. Switch the receiver to the Pi's HDMI input and run `airplay-avr status`. It
   shows the input's code.
2. Save that code: `sudo airplay-avr set RECEIVER_INPUT 05` (use your code).
3. Set a safe maximum, then apply:
   ```bash
   sudo airplay-avr set VOLUME_MAX 60
   ```
   ```bash
   sudo airplay-avr configure --restart
   ```
4. Pick the Pi in the AirPlay menu on your phone or Mac and play something.

To update airplay-avr later, run `git pull` and then `sudo ./install.sh` again.
Your settings are kept, and the AirPlay build is skipped unless you add `--rebuild`.

## Settings

Everything is in `/etc/default/airplay-avr`. Apply changes with
`sudo airplay-avr configure --restart`.

| Setting | Default | |
|---|---|---|
| `AIRPLAY_NAME` | hostname | Name in the AirPlay menu |
| `RECEIVER_CONTROL` | `onkyo` | `onkyo` = network control (eISCP); `none` = HDMI-CEC only |
| `RECEIVER_HOST` | | Receiver's IP or hostname. Empty = discover it (same subnet only) |
| `RECEIVER_ID` | | Its discovery ID, usually the MAC. Finds it again if its address changes |
| `RECEIVER_INPUT` | | eISCP code of the Pi's input: `10` BD/DVD, `01` CBL/SAT, `00` STB/DVR, `02` GAME, `05` PC, `03` AUX |
| `AUTO_STANDBY` | `no` | `yes` = standby after `IDLE_MINUTES` idle, if still on the Pi's input |
| `IDLE_MINUTES` | `15` | |
| `VOLUME_SYNC` | `yes` | Two-way volume sync (network control only) |
| `VOLUME_MIN` / `VOLUME_MAX` | `20` / `60` | Receiver volume at the bottom and top of the phone's slider |
| `VOLUME_DEBUG` | `no` | Log every volume change |
| `LATENCY_OFFSET` | `0.0` | Seconds; see [Latency](#latency) |
| `AUDIO_DEVICE` | first HDMI | ALSA output |
| `CEC_DEVICE` | `/dev/cec0` | Pi 4/5: `/dev/cec1` for the second HDMI port |
| `CEC_NAME` | `AirPlay` | Name the Pi shows on HDMI-CEC |

## Latency

AirPlay 2 buffers 2 seconds of audio, so by default play, pause and skip take
about 2 seconds to be heard. That's the price of staying in sync with other
AirPlay speakers and with video. A negative `LATENCY_OFFSET` makes the Pi play
ahead of AirPlay's schedule:

| `LATENCY_OFFSET` | Responds in | In sync with video and grouped speakers | Buffer left for Wi-Fi hiccups |
|---|---|---|---|
| `0.0` | ~2 s | yes | 1.8 s |
| `-1.0` | ~1 s | no, 1 s early | 0.8 s |
| `-1.25` | ~0.75 s | no | 0.55 s |
| `-1.5` | ~0.5 s | no | 0.3 s (expect dropouts) |

Volume isn't affected: volume changes go straight to the receiver, not through
the audio buffer.

## How it works

```
 iPhone / Mac ──AirPlay 2──▶ shairport-sync ──HDMI audio──▶ receiver
                               │ hooks                         ▲  │
                               ▼                               │  │ volume reports
   airplay-avr-wake ─── HDMI-CEC power on / active source ─────┤  │ (knob, remote)
   airplay-avr-volume ──UDP──▶ airplay-avr volumed ── eISCP ───┘◀─┘
                                    │
                                    └── D-Bus ──▶ shairport-sync ──▶ phone's slider
```

- **Power and input.** When playback starts, shairport-sync runs
  `airplay-avr-wake` and holds the music until it exits. It's a shell script,
  because Python alone takes about 2 seconds to start on a Pi 1. If the receiver
  is already on, the music starts at once and the input switch runs in the
  background. If the receiver is off, the HDMI-CEC power-on goes out
  immediately, then `airplay-avr wake` waits for the HDMI link. It also sends a
  network power-on and switches the input over both CEC and the network.
- **Phone → receiver.** shairport-sync runs `airplay-avr-volume` (a tiny C
  program; a shell script cost about 65 ms per step on a Pi 1) on every volume
  change. It passes the change to the `airplay-avr volumed` daemon over local
  UDP. The daemon keeps a connection to the receiver open and sends the new
  level within a few milliseconds. The receiver takes about 0.2 s to confirm
  each command. If changes arrive faster than that, the daemon waits for the
  confirmation and then sends only the newest level, so a fast slider drag never
  builds a queue.
- **Receiver → phone.** The receiver reports every knob or remote change on
  that same connection. The daemon passes it to shairport-sync's D-Bus
  interface, which sends the phone an AirPlay 2 volume notification, as a
  HomePod does. The D-Bus calls run on their own thread, always with the newest
  value.
- **No echo fights.** Each side echoes the other: shairport-sync reports a
  pushed volume as if the phone had set it, and the receiver confirms a level
  as if its knob had turned. The daemon recognizes both by value, within a few
  seconds, and drops them, so every genuine change takes effect immediately.

## Commands

```
airplay-avr status              AirPlay, HDMI, HDMI-CEC and network control at a glance
airplay-avr discover [--save]   list Onkyo/Integra/Pioneer receivers on the network
airplay-avr configure --restart rewrite /etc/shairport-sync.conf from the settings
airplay-avr set KEY VALUE       change one setting
airplay-avr query MVL           ask the receiver for a value (PWR, SLI, MVL, ...)
airplay-avr send PWR01          send raw eISCP commands
airplay-avr-update --check      see whether shairport-sync / nqptp have fixes
journalctl -t airplay-avr -f    follow the log
```

## Updates and reliability

- **OS updates.** `unattended-upgrades` installs Raspberry Pi OS and Debian
  updates at about 04:15 every night. It reboots right away if an update needs
  it (a new kernel, say).
- **AirPlay updates.** `airplay-avr-update.timer` checks the stable branches of
  shairport-sync and nqptp on Sunday nights. If there are fixes, it rebuilds
  them. Nothing is installed unless every build succeeds, and if the new build
  doesn't come up, the previous one goes back. It stays on the installed major
  version.
- **Never mid-song.** Both jobs skip themselves while a sender is connected or
  audio is playing. shairport-sync, nqptp and avahi restart themselves if they
  crash, and Raspberry Pi OS's hardware watchdog reboots the Pi if it freezes.

Skip all of this with `./install.sh --no-auto-update`.

## Troubleshooting

- **Volume or input switching doesn't work.**
  - Run `airplay-avr status`.
  - If "receiver not reachable", turn on Network Standby on the receiver and
    set `RECEIVER_HOST`. Discovery can't cross subnets: a receiver on a separate
    Wi-Fi network needs its address set, ideally with a DHCP reservation.
- **The receiver doesn't turn on.**
  - Turn on HDMI-CEC in the receiver's setup. Onkyo calls it *HDMI Control
    (RIHD)*.
  - `airplay-avr status` should show a CEC physical address while the receiver
    is on.
- **The phone's slider doesn't follow the knob.**
  - Check that `RECEIVER_INPUT` is set and that the receiver is on that input.
    The sync only runs while the Pi is the active source.
- **Dropouts.**
  - Use Ethernet if you can.
  - Raise `LATENCY_OFFSET` toward 0.
  - On a Pi 1, use `--overclock`.
- **See every volume step:** set `VOLUME_DEBUG=yes`, then run
  `sudo systemctl restart airplay-avr-volume` and
  `journalctl -t airplay-avr -f`.

## Uninstall

```bash
sudo ./uninstall.sh            # keep shairport-sync, so plain AirPlay keeps working
sudo ./uninstall.sh --all      # remove shairport-sync and nqptp too
```

## Development

```bash
python3 -m unittest discover -s tests -v
```

The volume-sync decisions live in the I/O-free `VolumeSync` class, and the tests
cover them. Support for other brands (Denon/Marantz over telnet, Yamaha YNCA,
...) would need a counterpart to the `Receiver` class, and contributions are welcome.

## License

MIT. shairport-sync and nqptp are separate projects under their own licenses;
the installer downloads and builds them from their official repositories.

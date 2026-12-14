# airplay-avr

Turn a Raspberry Pi into an AirPlay 2 receiver for an AV receiver that doesn't
have AirPlay 2, and make it act like the AirPlay built into a newer one:

- **Turns the receiver on and switches it to the Pi** when you press play, over
  HDMI-CEC, with network control as a backup. If the receiver is already on, the
  music starts right away and the input switch happens in the background. It
  does this every time a phone connects, and when you press play after a pause.
- **Two-way volume sync.** Your phone's volume slider sets the receiver's own
  volume, and the receiver's knob or remote moves the slider on your phone. It
  feels the same as a receiver with native AirPlay. The Pi always sends
  full-level audio, so you never lose resolution to digital attenuation. It
  works over the network with Onkyo, Integra and Onkyo-made Pioneer receivers
  (instant), and over HDMI-CEC with any receiver that supports CEC volume
  control, which takes over when the network is down. Your phone at zero turns
  the receiver down to the minimum and mutes it.
- **Notices when you switch the receiver away.** Switch it to another input (or
  turn it off) while AirPlay plays, and the Pi pauses your phone. Switch back to
  the Pi and the music picks up again.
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
- HDMI-CEC turned on in the receiver (Onkyo calls it *HDMI Control (RIHD)*).
  That's enough for power-on, input switching, pausing when you switch away,
  and volume sync on receivers that support CEC volume control (most do),
  though CEC can only step the volume like a remote (about 4 steps a second).
- **Optional, for network control:** an Onkyo, Integra or Onkyo-made Pioneer
  receiver on the network. These speak eISCP, the protocol behind the Onkyo
  Remote app. It sets the volume instantly, and backs up power-on and input
  switching. Turn on *Network Standby* in its setup menu, so it listens while
  it's off. A wired connection is more reliable than the receiver's Wi-Fi.
  Without it, set `RECEIVER_CONTROL=none`.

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
| `SWITCH_AWAY` | `pause-resume` | Receiver switched away (or off) while AirPlay plays: `pause-resume` pauses, and switching back resumes; `pause`; `nothing` |
| `VOLUME_SYNC` | `yes` | Two-way volume sync |
| `VOLUME_CONTROL` | `auto` | `network` (eISCP), `cec`, or `auto`: the network while it's reachable, else HDMI-CEC |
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
 iPhone / Mac ──AirPlay 2──▶ shairport-sync ──HDMI audio──────────▶ receiver
                               │ hooks, metadata                      ▲  │
                               ▼                                      │  │ input changes,
   airplay-avr-wake ─── HDMI-CEC power on / active source ────────────┤  │ volume
   airplay-avr-volume ─UDP─▶ airplay-avr daemon ── eISCP or HDMI-CEC ──┘◀─┘
   (play/pause events) ─UDP─▶     │
                                  └── D-Bus ──▶ shairport-sync ──▶ phone (slider, pause/play)
```

- **Power and input.** Each time a stream starts (a phone connecting or
  reconnecting), shairport-sync runs `airplay-avr-wake` and holds the music
  until it exits. It's a shell script, because Python alone takes about 2
  seconds to start on a Pi 1. If the receiver is already on, the music starts at
  once and the input switch runs in the background. If the receiver is off, the
  HDMI-CEC power-on goes out immediately, then `airplay-avr wake` waits for the
  HDMI link. It also sends a network power-on and switches the input over both
  CEC and the network.
- **The daemon** (`airplay-avr daemon`, run by `airplay-avr.service`) hears
  shairport-sync's play and pause events and every volume change over local
  UDP, and listens on HDMI-CEC. Receivers announce an input change there
  (*Routing Change*), so the daemon knows when the receiver leaves the Pi, and
  pauses the phone through shairport-sync's D-Bus interface. When you press play
  again, or the receiver comes back to the Pi, it switches or resumes.
- **Phone → receiver.** shairport-sync runs `airplay-avr-volume` (a tiny C
  program; a shell script cost about 65 ms per step on a Pi 1) on every volume
  change, which passes it to the daemon. Over the network it sends the new
  level in a single command; the receiver takes about 0.2 s to confirm, and the
  daemon sends only the newest level, so a fast slider drag never builds a
  queue. A thread keeps the network connection open, reconnecting in the
  background, and while it's down the daemon uses HDMI-CEC instead. There it
  presses the receiver's volume keys one at a time, always heading for the
  newest level, because CEC before version 2.0 can't set a volume directly
  (the TX-NR616 rejects the 2.0 command). Pressed back to back, a receiver
  merges some presses and auto-repeats others, so the daemon spaces them 60 ms
  apart (about 4.7 steps a second on a TX-NR616, every press counted) and
  checks the real level every 8 presses. The phone's level is the one that counts:
  the daemon keeps pressing until the receiver reports it, and if the receiver
  stops moving (a volume limit, say), it tries again later rather than moving
  the phone's slider.
- **Phone at zero** turns the receiver down to `VOLUME_MIN` and mutes it, so
  raising the phone again starts quietly. Over the network both are instant.
  Over HDMI-CEC the daemon uses *Mute Function* and *Restore Volume Function*,
  which are explicit, unlike the mute key, which toggles. Most receivers unmute
  as soon as a volume key is pressed (the TX-NR616 does), so the daemon fades
  the receiver down first and mutes it at the bottom. On a receiver that stays
  muted, it mutes at once and steps down silently. It learns which kind it has
  the first time.
- **Receiver → phone.** Over the network, the receiver reports every change
  on the open connection. Over HDMI-CEC, the daemon asks the receiver for its
  volume every second while AirPlay plays (every 0.3 s while the knob is
  turning). Either way, the daemon passes the change to shairport-sync's
  D-Bus interface, which sends the phone an AirPlay 2 volume notification, as a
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
  - Run `airplay-avr status`. Over HDMI-CEC it should show the receiver's
    volume; if it says the receiver doesn't report it, use
    `VOLUME_CONTROL=network` (Onkyo) or `VOLUME_SYNC=no`.
  - Volume slow to follow big moves: that's HDMI-CEC stepping, used while the
    receiver isn't reachable on the network. `journalctl -t airplay-avr` logs
    when the network connection comes and goes.
  - If "receiver not reachable", turn on Network Standby on the receiver and
    set `RECEIVER_HOST`. Discovery can't cross subnets: a receiver on a separate
    Wi-Fi network needs its address set, ideally with a DHCP reservation.
- **The receiver doesn't turn on.**
  - Turn on HDMI-CEC in the receiver's setup. Onkyo calls it *HDMI Control
    (RIHD)*.
  - `airplay-avr status` should show a CEC physical address while the receiver
    is on.
- **The phone's slider doesn't follow the knob.**
  - The sync only runs while the receiver is on the Pi's input. With network
    volume, check that `RECEIVER_INPUT` is set.
- **Dropouts.**
  - Use Ethernet if you can.
  - Raise `LATENCY_OFFSET` toward 0.
  - On a Pi 1, use `--overclock`.
- **See every volume step and HDMI-CEC message:** set `VOLUME_DEBUG=yes`,
  then run `sudo systemctl restart airplay-avr` and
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

The volume-sync decisions live in the I/O-free `VolumeSync` class, and what to
do when the receiver changes input in `InputWatch`; the tests cover both, and
the daemon's choice between the network and HDMI-CEC. Support for other brands
(Denon/Marantz over telnet, Yamaha YNCA, ...) would need a counterpart to the
`Receiver` class, and contributions are welcome.

## License

MIT. shairport-sync and nqptp are separate projects under their own licenses;
the installer downloads and builds them from their official repositories.

# fm1-playstation-remote

Play your PS5 on an **M-VAVE FM-1** pocket synth. The game picture shows on the synth's 240 × 240 screen, the synth's
keys and knobs work as the gamepad, and the game sound comes out of the synth's speaker. Everything runs over the
one USB cable between the synth and a Mac.

![FM-1 showing Grand Theft Auto VI](docs/fm1-photo.png)

The frame on the screen is a real one from Grand Theft Auto VI, saved by `rfm_bridge.py snap` exactly as the synth
draws it (`fine` mode, saturation 1.6) and placed on M-VAVE's product photo of the FM-1.

![FM-1 controls](docs/fm1-controls.svg)

## How it works

```
PS5 ──Wi-Fi/LAN──▶ chiaki-ng (Mac) ──window──▶ rfm_bridge.py ──USB──▶ FM-1 screen
                        ▲                          │    ▲
                        │ key presses              │    │ panel events (MIDI)
                        └──────────────────────────┘    └──────────────── FM-1 keys / knobs
chiaki-ng sound ──▶ BlackHole ──▶ rfm_audio.py ──USB audio──▶ FM-1 speaker
```

- [chiaki-ng](https://github.com/streetpea/chiaki-ng) streams the PS5 to a window on the Mac and turns key presses
  into gamepad input.
- The bridge captures that window, scales it to 240 × 240, encodes it in palette tiles and sends it to the synth over
  the fast USB channel of the [RemoteFM1](https://github.com/Quixotic7/RemoteFM1) firmware.
- RemoteFM1 reports the synth's keys, buttons and knobs as MIDI. The bridge turns them into Mac key presses that go
  straight to chiaki-ng.
- chiaki-ng plays its sound into [BlackHole](https://github.com/ExistentialAudio/BlackHole), a virtual audio device.
  The bridge reads BlackHole and sends the sound to the synth's USB audio output.

## What you need

| | Tested with |
|---|---|
| M-VAVE FM-1 | the newer hardware revision |
| [RemoteFM1](https://github.com/Quixotic7/RemoteFM1) firmware on the synth (install it as its README says) | 0.4.1 |
| A Mac with Python 3.10 or newer | macOS 15, Apple Silicon |
| [chiaki-ng](https://github.com/streetpea/chiaki-ng/releases) | 1.10.1 |
| [BlackHole](https://existential.audio/blackhole/) 2ch or 16ch ([source](https://github.com/ExistentialAudio/BlackHole)) | 16ch |
| A PS5 with Remote Play enabled, on the same network | |

## Install

```bash
git clone https://github.com/tek-95/fm1-playstation-remote.git
```

```bash
cd fm1-playstation-remote
```

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt
```

Connect the synth by USB and check that the bridge sees it:

```bash
.venv/bin/python rfm_bridge.py hello
```

It prints a line starting with `synth: {'name': 'RemoteFM1', ...`.

## Set up chiaki-ng

1. **Register the console.** Open chiaki-ng, sign in to PSN or register the PS5 with the PIN from the console
   (Settings → System → Remote Play → Link Device). If the console never shows up, add it by IP with
   **Add Manual Host** on the main screen. A VPN on the Mac can hide the console: in that case the manual host by IP is
   the reliable way.
2. **Remap the sticks to letters.** chiaki-ng's default stick keys (`[ ] Insert Delete - = PageUp PageDown`) are
   awkward on a MacBook. The bridge expects the left stick on **W A S D** and the right stick on **I J K L**. Open
   Settings (the gear icon at the right end of the main screen's top bar) → **Keys** and set them there, or quit
   chiaki-ng and run:

   ```bash
   for k in "left_stick_up W" "left_stick_down S" "left_stick_left A" "left_stick_right D" "right_stick_up I" "right_stick_down K" "right_stick_left J" "right_stick_right L"; do set -- $k; defaults write com.chiaki.Chiaki "keymap.$1" -string "$2"; done
   ```

3. **Send the sound to BlackHole.** Settings → **Audio/Wifi** → **Output Device** → **BlackHole**. It applies at the
   next stream start. The game sound then no longer plays on the Mac's speakers.
4. **Optional: lighter rendering.** The synth shows 240 × 240 pixels, so there is no point in 1080p and the
   high-quality renderer. On one Mac, a full-screen 1080p stream with the default renderer was followed by a complete
   system hang (the cause was not proven). Lower settings, with chiaki-ng closed:

   ```bash
   defaults write com.chiaki.Chiaki "settings.placebo_preset" -string fast
   ```

   ```bash
   defaults write com.chiaki.Chiaki "settings.resolution_local_ps5" -string 720p
   ```

### macOS permissions

Give the app the bridge runs in (Terminal, iTerm, …) these permissions in System Settings → Privacy & Security:

| Permission | Why |
|---|---|
| Screen & System Audio Recording | to capture chiaki-ng's window |
| Accessibility | to send key presses to chiaki-ng |
| Microphone | to read the sound from BlackHole |

Without Screen Recording the bridge shows a black screen; without Accessibility it prints a warning and the keys do
nothing; without Microphone the synth plays silence.

## Play

Start a stream in chiaki-ng, then:

```bash
.venv/bin/python rfm_bridge.py play --audio BlackHole
```

Ctrl-C quits. Add `--verbose` to see every key and knob event. Without `--audio` the sound stays wherever chiaki-ng
sends it.

The window does not need to be in front: the bridge captures it even when other windows cover it, and it sends the key
presses straight to the chiaki-ng process. When you close the stream, the bridge keeps running with a black screen and
picks the window up again when the next stream opens.

## Controls

### FM-1 → gamepad

| FM-1 | Gamepad |
|---|---|
| F3 / F#3 or G#3 / G3 / A3 | left stick ← / ↑ / ↓ / → |
| C4 / C#4 or D#4 / D4 / E4 | D-pad ← / ↑ / ↓ / → |
| KN1, KN3 | right stick ← → (turn left / right) |
| KN2, KN4 | right stick ↑ ↓ (turn left / right) |
| C5 | □ Square |
| C#5 or D#5 | △ Triangle |
| D5 | ✕ Cross |
| E5 | ○ Circle |
| F4 / G4 | L1 / L2 |
| F5 / G5 | R1 / R2 |
| A4 / B4 | L3 / R3 |
| HOME | PS |
| PLAY | Options |
| REC | Create |
| SEL | touchpad |
| FX / ENV / LFO | picture settings, see below |

A knob turn holds the stick for 45 ms per click (`encoder_ms_per_click` in `controls.json`), so it suits camera
nudges rather than long pans. MASTER, SELECT, ALGORITHM, PRESETS, OCT−, OCT+, EDIT, GLO, SAVE, ARP, SEQ and the
remaining keys are free.

### Mac keyboard → gamepad (chiaki-ng)

![Mac keyboard controls](docs/keyboard-controls.svg)

| Mac key | Gamepad | | Mac key | Gamepad |
|---|---|---|---|---|
| W A S D | left stick | | 1 / 2 | L2 / L1 |
| I J K L | right stick | | 3 / 4 | R1 / R2 |
| arrows | D-pad | | 5 / 6 | L3 / R3 |
| Return | ✕ Cross | | O | Options |
| Backspace (delete) | ○ Circle | | F | Create |
| `\` | □ Square | | T | touchpad |
| C | △ Triangle | | Esc | PS |

Everything except the sticks is chiaki-ng's default keymap. Typing on the real keyboard with a non-Latin input source
(Russian, for example), chiaki-ng ignores the letter keys; switch to a Latin layout for that. The bridge's own key
presses carry their characters explicitly and work with any input source.

## Picture settings

Three synth buttons change the picture while you play; each press moves to the next value and the bridge prints it.

| Button | Setting | Values | Command-line option |
|---|---|---|---|
| FX | format | `crop` → `box` → `stretch` | `--fit` (default `crop`) |
| ENV | colour mode | `pal16` → `tile` → `fine` | `--mode` (default `fine`) |
| LFO | saturation | 1.0 → 1.3 → 1.6 → 2.0 | `--sat` (default 1.6) |
| — | contrast | any number, 1.0 = unchanged | `--contrast` (default 1.1) |

- **Format.** The PS5 picture is 16:9 and the screen is square. `crop` keeps the centre square and cuts off the sides,
  `box` shows the whole picture with black bars above and below, `stretch` squeezes the whole picture into the square.
- **Colour mode.** The screen gets palette tiles: every tile has up to 16 colours of its own. Smaller tiles give truer
  colour and fewer frames per second.

  | Mode | Tile | Measured on a game |
  |---|---|---|
  | `pal16` | 240 × 16 | about 25 fps, 29 KB a frame |
  | `tile` | 60 × 16 | about 24 fps, 28 KB a frame |
  | `fine` | 40 × 8 | about 19 fps, 32 KB a frame |

  Two more modes for `--mode` only: `pal4` (4 colours a strip, about 47 fps on the test pattern) and `raw` (RGB565
  without loss, about 7 fps). `pal16d` is `pal16` with dithering.
- **Saturation and contrast.** The synth's panel shows the same colour values much paler than a Mac display, so the
  bridge boosts saturation by default. Use `--sat 1.0 --contrast 1.0` for the picture as it is.

The numbers come from one unit: the USB channel carried about 800 KB/s and the synth took about 24 ms to draw a frame.

## Other commands

```bash
.venv/bin/python rfm_bridge.py bench
```

Measures frames per second for `raw`, `pal16` and `pal4` on a moving test pattern.

```bash
.venv/bin/python rfm_bridge.py image picture.png
```

Shows a picture for 6 seconds (`--secs` to change).

```bash
.venv/bin/python rfm_bridge.py screen --window "PS Remote Play" --secs 30
```

Streams any application's window (here Sony's PS Remote Play app) without the controls. `--region X,Y,W,H` streams a
part of the screen instead.

```bash
.venv/bin/python rfm_bridge.py snap frame.png
```

Saves the 240 × 240 picture the synth would show right now, with the same format, colour mode and saturation; no
synth needed. `python3 docs/make_svgs.py` puts `docs/screen.png` on the screen of the FM-1 control map.

```bash
.venv/bin/python rfm_bridge.py play --dry
```

Prints the Mac keys instead of pressing them: handy for checking a new mapping.

```bash
.venv/bin/python rfm_audio.py tone
```

Plays a 2-second 440 Hz tone on the synth's speaker. `rfm_audio.py devices` lists the Mac's audio inputs,
`rfm_audio.py play BlackHole` plays an input through the synth without the picture.

## Changing the mapping

`controls.json` maps the synth to Mac keys:

- `keys`: synth key number (0 = F3 … 26 = G5) → Mac key.
- `buttons`: button name (`OCT-`, `OCT+`, `FX`, `SEL`, `ENV`, `LFO`, `EDIT`, `GLO`, `HOME`, `SAVE`, `ARP`, `SEQ`,
  `PLAY`, `REC`) → Mac key.
- `encoders`: knob number (0 SELECT, 1 ALGORITHM, 2–5 KN1–KN4, 6 PRESETS) → `[key when turned left, key when turned
  right]`.
- `actions`: button name → bridge action (`fit`, `mode`, `sat`).

Mac key names: single letters and digits, punctuation (`\`, `[`, `-`, …), `return`, `backspace`, `escape`, `tab`,
`space`, `left`, `right`, `up`, `down`, `pageup`, `pagedown`, `fdelete`. To use the bridge with another streaming app
or a game on the Mac, change the mapping and pass `--window "<app name>"`. `--focus` sends the keys to whatever window
is in front instead of straight to the named app.

The control maps in `docs/` are generated by `python3 docs/make_svgs.py`.

## Notes and troubleshooting

- **"FM-1 running RemoteFM1 not found on USB".** The synth is not connected, or it runs another firmware.
- **The synth falls back to its own synth screen.** That is RemoteFM1's standalone mode when no host session is
  running: start the bridge again. If the bridge was killed in the middle of a frame, the next start clears the
  half-received frame by itself.
- **The MIDI port has an odd name.** macOS may keep the name of the firmware that was on the synth before (for example
  "X0X FM-1"). The bridge takes any MIDI input whose name contains "FM-1".
- **No FM-1 in the Mac's sound settings.** macOS does not list the synth as an audio device under RemoteFM1, so the
  bridge drives the synth's USB audio output (44.1 kHz, 16-bit stereo) itself.
- **HOME is Esc.** On chiaki-ng's main screen, outside a stream, Esc asks whether to quit chiaki-ng.
- **A stick keeps moving.** This happened with a non-Latin input source before key presses carried their characters
  explicitly. If it happens again, run with `--verbose` and look for a key that went `down` without an `up`.
- **Not measured:** the sound's latency and quality, and the total delay from the console to the synth's screen.

## Credits

- [RemoteFM1](https://github.com/Quixotic7/RemoteFM1) by Quixotic7: the firmware and the protocol that make the
  screen, the panel events and the USB audio reachable.
- [chiaki-ng](https://github.com/streetpea/chiaki-ng): PlayStation Remote Play for the Mac.
- [BlackHole](https://github.com/ExistentialAudio/BlackHole) by Existential Audio: the virtual audio device.

## License

[MIT](LICENSE).

Not affiliated with Sony, M-VAVE or Rockstar Games. PlayStation and PS5 are trademarks of Sony Interactive
Entertainment. The Grand Theft Auto VI frame in `docs/` is © Rockstar Games and the FM-1 product photo in `docs/fm1-photo.png`
is © M-VAVE; neither is covered by the MIT license.

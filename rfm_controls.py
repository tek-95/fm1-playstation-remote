"""The bridge's return channel: FM-1 panel events (RemoteFM1 sends them as plain MIDI) -> Mac key presses.

Events (RemoteFM1 docs/PROTOCOL.md, section 4):
  key k (0..26, 0 = F3)   Note On/Off on channel 16, note 53+k
  button b (0..13)        Note On/Off on channel 15, note b
  encoder e (0..6)        CC 16+e on channel 15, value 64+d (d = clicks, the sign is the direction)
  MASTER                  CC 7 / CC 39 on channel 15

The mapping lives in controls.json: what on the synth -> which Mac key.
"""
import json
import threading
import time
from pathlib import Path

KEYCODES = {                  # macOS virtual key codes (ANSI layout)
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13,
    "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25,
    "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "return": 36,
    "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47,
    "tab": 48, "space": 49, "`": 50, "backspace": 51, "escape": 53, "left": 123, "right": 124, "down": 125,
    "up": 126,
    "pageup": 116, "pagedown": 121, "fdelete": 117,
}
# Buttons and encoders in the order of the synth's scan matrix, which is the order of their event numbers.
BUTTONS = ["OCT-", "OCT+", "FX", "SEL", "ENV", "LFO", "EDIT", "GLO", "HOME", "SAVE", "ARP", "SEQ", "PLAY", "REC"]
ENCODERS = ["SELECT", "ALGORITHM", "KN1", "KN2", "KN3", "KN4", "PRESETS"]
NOTE_NAMES = ["F", "F#", "G", "G#", "A", "A#", "B", "C", "C#", "D", "D#", "E"]


def key_name(k):
    """Synth key by number: 0 -> F3, 7 -> C4, 26 -> G5"""
    return NOTE_NAMES[k % 12] + str(3 + (k + 5) // 12)


class Keyboard:
    """Mac key presses through Quartz; with dry=True they are only printed."""

    def __init__(self, dry=False, target=None):
        self.dry = dry
        self.target = target                          # application name: send keys to it alone, focused or not
        self.pid, self.pid_at = None, 0.0
        self.down = set()
        self.lock = threading.Lock()
        self.trusted = None
        if not dry:
            import Quartz
            self.Q = Quartz
            try:
                from ApplicationServices import AXIsProcessTrusted
                self.trusted = bool(AXIsProcessTrusted())
            except Exception:
                self.trusted = None

    def set(self, name, pressed):
        code = KEYCODES.get(name)
        if code is None:
            return
        with self.lock:
            if pressed == (name in self.down):
                return
            (self.down.add if pressed else self.down.discard)(name)
        if self.dry:
            print("   Mac key %-9s %s" % (name, "down" if pressed else "up"), flush=True)
            return
        if len(name) == 1:
            # A letter or a digit: build the event through NSEvent with its character given explicitly.
            # CGEventKeyboardSetUnicodeString only takes effect on key-down; the key-up is translated by the
            # current input source again, so with a non-Latin layout a "w" goes down and something else comes
            # up, and the receiving application believes the key is held forever.
            import AppKit
            make = AppKit.NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_  # noqa: E501
            ev = make(AppKit.NSEventTypeKeyDown if pressed else AppKit.NSEventTypeKeyUp, (0, 0), 0, 0, 0, None,
                      name, name, False, code).CGEvent()
        else:
            ev = self.Q.CGEventCreateKeyboardEvent(None, code, pressed)
        pid = self._pid() if self.target else None
        if pid:
            self.Q.CGEventPostToPid(pid, ev)          # straight to the application: no focus needed
        elif not self.target:
            self.Q.CGEventPost(self.Q.kCGHIDEventTap, ev)

    def _pid(self):
        now = time.time()
        if now - self.pid_at > 2.0:
            self.pid_at = now
            from AppKit import NSWorkspace
            self.pid = next((a.processIdentifier() for a in NSWorkspace.sharedWorkspace().runningApplications()
                             if self.target.lower() in str(a.localizedName() or "").lower()), None)
        return self.pid

    def release_all(self):
        for name in list(self.down):
            self.set(name, False)


class Controls:
    def __init__(self, mapping_path, dry=False, verbose=False, target=None):
        m = json.loads(Path(mapping_path).read_text(encoding="utf8"))
        self.keys = {int(k): v for k, v in m.get("keys", {}).items()}
        self.buttons = m.get("buttons", {})
        self.actions = m.get("actions", {})           # synth button -> bridge action (not a Mac key)
        self.on_action = None
        self.encoders = {int(k): v for k, v in m.get("encoders", {}).items()}
        self.pulse_ms = m.get("encoder_ms_per_click", 45)
        self.kb = Keyboard(dry, target)
        self.verbose = verbose or dry
        self.events = 0
        self.master = None
        self.deadline = {}            # Mac key -> when to release it (an encoder holds its key for a pulse)
        self.stop = False
        self.port = None
        threading.Thread(target=self._ticker, daemon=True).start()

    def open(self):
        import mido
        names = [n for n in mido.get_input_names() if "FM-1" in n]
        if not names:
            raise SystemExit("the synth's MIDI port was not found")
        self.port = mido.open_input(names[0], callback=self.on_midi)
        return names[0]

    def close(self):
        self.stop = True
        if self.port:
            self.port.close()
        self.kb.release_all()

    def _ticker(self):
        while not self.stop:
            now = time.perf_counter()
            for name, t in list(self.deadline.items()):
                if now >= t:
                    self.deadline.pop(name, None)
                    self.kb.set(name, False)
            time.sleep(0.005)

    def on_midi(self, msg):
        self.events += 1
        t = msg.type
        if t in ("note_on", "note_off"):
            pressed = t == "note_on" and msg.velocity > 0
            if msg.channel == 15:                     # keys
                k = msg.note - 53
                target = self.keys.get(k)
                what = "key %d (%s)" % (k, key_name(k)) if 0 <= k <= 26 else "note %d" % msg.note
            elif msg.channel == 14:                   # buttons
                name = BUTTONS[msg.note] if msg.note < len(BUTTONS) else "?"
                target = self.buttons.get(name)
                what = "button " + name
                act = self.actions.get(name)
                if act:
                    if pressed and self.on_action:
                        self.on_action(act)
                    return
            else:
                return
            if self.verbose:
                print("%s %s -> %s" % (what, "down" if pressed else "up", target or "unassigned"), flush=True)
            if target:
                self.kb.set(target, pressed)
        elif t == "control_change" and msg.channel == 14:
            if 16 <= msg.control <= 22:
                e, d = msg.control - 16, msg.value - 64
                pair = self.encoders.get(e)
                if self.verbose:
                    print("encoder %d (%s): %+d -> %s" % (e, ENCODERS[e], d, pair or "unassigned"), flush=True)
                if pair and d:
                    name, other = (pair[1], pair[0]) if d > 0 else (pair[0], pair[1])
                    if other in self.deadline:        # the direction changed: release the opposite key
                        self.deadline.pop(other, None)
                        self.kb.set(other, False)
                    now = time.perf_counter()
                    self.deadline[name] = max(self.deadline.get(name, now), now) + abs(d) * self.pulse_ms / 1000.0
                    self.kb.set(name, True)
            elif msg.control == 7:
                self.master = msg.value
                if self.verbose:
                    print("MASTER: %d of 127" % msg.value, flush=True)

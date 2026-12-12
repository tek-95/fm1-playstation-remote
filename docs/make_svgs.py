"""Generate docs/fm1-controls.svg and docs/keyboard-controls.svg:  python3 docs/make_svgs.py"""
import sys
from pathlib import Path

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
OUT.mkdir(exist_ok=True)

BG = "#14161c"
PANEL = "#23262f"
EDGE = "#3a3f4b"
TXT = "#e8eaf0"
DIM = "#8a90a0"
C = {  # group colours
    "ls": "#4f8cff", "rs": "#a970ff", "dpad": "#38c172", "face": "#ff6b9a",
    "shoulder": "#ffa53a", "sys": "#c9ced8", "bridge": "#22c3c3", "none": "#4a4f5c",
}
FONT = 'font-family="Helvetica, Arial, sans-serif"'


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=14, fill=TXT, anchor="middle", weight="normal"):
    return f'<text x="{x}" y="{y}" {FONT} font-size="{size}" fill="{fill}" text-anchor="{anchor}" font-weight="{weight}">{esc(s)}</text>'


def legend(x, y, items):
    out = []
    for name, col in items:
        out.append(f'<rect x="{x}" y="{y - 12}" width="16" height="16" rx="3" fill="{col}"/>')
        out.append(text(x + 24, y + 1, name, 14, TXT, "start"))
        x += 44 + len(name) * 7.4
    return out


# ------------------------------------------------------------------ FM-1 panel
def fm1():
    W, H = 1240, 700
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
         f'<rect width="{W}" height="{H}" fill="{BG}"/>',
         text(W / 2, 40, "M-VAVE FM-1 as a PS5 gamepad", 24, TXT, weight="bold"),
         f'<rect x="40" y="62" width="{W - 80}" height="300" rx="18" fill="{PANEL}" stroke="{EDGE}" stroke-width="2"/>']

    def knob(cx, cy, name, label, col):
        r = 26
        s.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#111318" stroke="{col}" stroke-width="4"/>')
        s.append(f'<line x1="{cx}" y1="{cy - r + 6}" x2="{cx}" y2="{cy - 8}" stroke="{TXT}" stroke-width="3" stroke-linecap="round"/>')
        s.append(text(cx, cy + r + 18, name, 12, DIM, weight="bold"))
        if label:
            s.append(text(cx, cy + r + 34, label, 13, col))

    def button(x, y, name, label, col, w=74, h=30):
        s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#111318" stroke="{col}" stroke-width="3"/>')
        s.append(text(x + w / 2, y + 20, name, 13, TXT, weight="bold"))
        if label:
            s.append(text(x + w / 2, y + h + 17, label, 12, col))

    # left: 2x2 knobs + octave buttons
    knob(110, 120, "MASTER", "", C["none"])
    knob(200, 120, "SELECT", "", C["none"])
    knob(110, 215, "PRESETS", "", C["none"])
    knob(200, 215, "ALGORITHM", "", C["none"])
    button(78, 290, "OCT−", "", C["none"], 64, 28)
    button(168, 290, "OCT+", "", C["none"], 64, 28)

    # display
    s.append(f'<rect x="290" y="82" width="250" height="250" rx="8" fill="#000" stroke="{EDGE}" stroke-width="3"/>')
    shot = OUT / "screen.png"                         # optional: a real frame, as `rfm_bridge.py snap` saves it
    if shot.exists():
        import base64
        data = base64.b64encode(shot.read_bytes()).decode()
        s.append(f'<image x="295" y="87" width="240" height="240" href="data:image/png;base64,{data}"/>')
    else:
        s.append(text(415, 198, "240 × 240 screen", 16, DIM))
        s.append(text(415, 222, "the game picture", 14, DIM))

    # right: KN1..KN4
    kn = [("KN1", "RS ← →", C["rs"]), ("KN2", "RS ↑ ↓", C["rs"]), ("KN3", "RS ← →", C["rs"]), ("KN4", "RS ↑ ↓", C["rs"])]
    for i, (n, l, c) in enumerate(kn):
        knob(640 + i * 150, 118, n, l, c)

    # right: 12 buttons in 2 rows
    row1 = [("FX", "format", "bridge"), ("SEL", "touchpad", "sys"), ("ENV", "colour", "bridge"),
            ("LFO", "saturation", "bridge"), ("EDIT", "", "none"), ("GLO", "", "none")]
    row2 = [("HOME", "PS", "sys"), ("SAVE", "", "none"), ("ARP", "", "none"),
            ("SEQ", "", "none"), ("PLAY", "Options", "sys"), ("REC", "Create", "sys")]
    for r, row in enumerate((row1, row2)):
        for i, (n, l, g) in enumerate(row):
            button(586 + i * 100, 196 + r * 76, n, l, C[g])

    # keybed
    whites = ["F3", "G3", "A3", "B3", "C4", "D4", "E4", "F4", "G4", "A4", "B4", "C5", "D5", "E5", "F5", "G5"]
    func = {
        "F3": ("LS ←", "ls"), "F#3": ("LS ↑", "ls"), "G3": ("LS ↓", "ls"), "G#3": ("LS ↑", "ls"), "A3": ("LS →", "ls"),
        "C4": ("◀", "dpad"), "C#4": ("▲", "dpad"), "D4": ("▼", "dpad"), "D#4": ("▲", "dpad"), "E4": ("▶", "dpad"),
        "F4": ("L1", "shoulder"), "G4": ("L2", "shoulder"), "A4": ("L3", "shoulder"), "B4": ("R3", "shoulder"),
        "C5": ("□", "face"), "C#5": ("△", "face"), "D5": ("✕", "face"), "D#5": ("△", "face"), "E5": ("○", "face"),
        "F5": ("R1", "shoulder"), "G5": ("R2", "shoulder"),
    }
    kx, ky, kw, kh = 60, 400, 70, 200
    for i, n in enumerate(whites):
        x = kx + i * kw
        f, g = func.get(n, ("", "none"))
        fill = "#f4f5f8" if g == "none" else C[g]
        s.append(f'<rect x="{x}" y="{ky}" width="{kw - 3}" height="{kh}" rx="5" fill="{fill}" stroke="#0b0c10" stroke-width="2"/>')
        s.append(text(x + kw / 2 - 1.5, ky + kh - 42, f, 22, "#111318", weight="bold"))
        s.append(text(x + kw / 2 - 1.5, ky + kh - 14, n, 13, "#2a2d36"))
    blacks = {"F3": "F#3", "G3": "G#3", "A3": "A#3", "C4": "C#4", "D4": "D#4", "F4": "F#4", "G4": "G#4",
              "A4": "A#4", "C5": "C#5", "D5": "D#5", "F5": "F#5"}
    bw, bh = 44, 118
    for i, n in enumerate(whites):
        b = blacks.get(n)
        if not b:
            continue
        x = kx + (i + 1) * kw - bw / 2 - 1.5
        f, g = func.get(b, ("", "none"))
        s.append(f'<rect x="{x}" y="{ky}" width="{bw}" height="{bh}" rx="4" fill="#15171d" stroke="{C[g] if g != "none" else "#0b0c10"}" stroke-width="3"/>')
        if f:
            s.append(text(x + bw / 2, ky + 66, f, 15, C[g], weight="bold"))
        s.append(text(x + bw / 2, ky + bh - 10, b, 11, DIM))

    s += legend(60, 655, [("left stick", C["ls"]), ("right stick", C["rs"]), ("D-pad", C["dpad"]),
                          ("face buttons", C["face"]), ("L/R", C["shoulder"]), ("PS / Options / Create / touchpad", C["sys"]),
                          ("picture settings", C["bridge"])])
    s.append(text(60, 684, "Two black keys repeat LS ↑ and ▲, and C#5 repeats △, so the main keys sit under one hand. Unmarked controls are free.", 13, DIM, "start"))
    s.append("</svg>")
    return "\n".join(s)


# ------------------------------------------------------------------ Mac keyboard
def keyboard():
    U = 58          # key unit
    W, H = 16 * U + 120, 5 * U + 190
    ox, oy = 40, 70
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
         f'<rect width="{W}" height="{H}" fill="{BG}"/>',
         text(W / 2, 40, "Mac keyboard in chiaki-ng (sticks remapped to WASD / IJKL)", 22, TXT, weight="bold")]
    m = {
        "w": ("LS ↑", "ls"), "a": ("LS ←", "ls"), "s": ("LS ↓", "ls"), "d": ("LS →", "ls"),
        "i": ("RS ↑", "rs"), "j": ("RS ←", "rs"), "k": ("RS ↓", "rs"), "l": ("RS →", "rs"),
        "up": ("▲", "dpad"), "down": ("▼", "dpad"), "left": ("◀", "dpad"), "right": ("▶", "dpad"),
        "return": ("✕", "face"), "delete": ("○", "face"), "\\": ("□", "face"), "c": ("△", "face"),
        "1": ("L2", "shoulder"), "2": ("L1", "shoulder"), "3": ("R1", "shoulder"), "4": ("R2", "shoulder"),
        "5": ("L3", "shoulder"), "6": ("R3", "shoulder"),
        "o": ("Options", "sys"), "f": ("Create", "sys"), "t": ("Touch", "sys"), "esc": ("PS", "sys"),
    }
    rows = [
        [("esc", 1.5)] + [(k, 1) for k in "1234567890-="] + [("delete", 1.5)],
        [("tab", 1.5)] + [(k, 1) for k in "qwertyuiop[]"] + [("\\", 1.5)],
        [("caps", 1.8)] + [(k, 1) for k in "asdfghjkl;'"] + [("return", 2.2)],
        [("shift", 2.3)] + [(k, 1) for k in "zxcvbnm,./"] + [("shift", 2.7)],
        [("fn", 1), ("ctrl", 1), ("opt", 1), ("cmd", 1.3), ("space", 5.4), ("cmd", 1.3), ("opt", 1)],
    ]
    names = {"esc": "esc", "delete": "delete", "tab": "tab", "caps": "caps", "return": "return", "shift": "shift"}

    def key(x, y, w, h, name, k):
        f, g = m.get(k, ("", "none"))
        col = C[g]
        fill = "#111318" if g == "none" else col
        s.append(f'<rect x="{x}" y="{y}" width="{w - 5}" height="{h - 5}" rx="6" fill="{fill}" stroke="{EDGE}" stroke-width="1.5"/>')
        lab_col = DIM if g == "none" else "#111318"
        if h < U:                                     # half-height arrow key: the glyph alone
            s.append(text(x + (w - 5) / 2, y + h - 11, f, 15, "#111318", weight="bold"))
            return
        s.append(text(x + 7, y + 16, name.upper() if len(name) == 1 else name, 12, lab_col, "start", "bold"))
        if f:
            s.append(text(x + (w - 5) / 2, y + h - 16, f, (12 if len(f) > 5 else 15) if len(f) > 2 else 18, "#111318", weight="bold"))

    y = oy
    for row in rows:
        x = ox
        for k, w in row:
            key(x, y, w * U, U, names.get(k, k), k)
            x += w * U
        y += U
    # arrow cluster, right of the bottom row
    ax = ox + 12.4 * U
    key(ax + U, oy + 4 * U, U, U / 2 + 2, "↑", "up")
    key(ax, oy + 4.5 * U + 2, U, U / 2 + 2, "←", "left")
    key(ax + U, oy + 4.5 * U + 2, U, U / 2 + 2, "↓", "down")
    key(ax + 2 * U, oy + 4.5 * U + 2, U, U / 2 + 2, "→", "right")

    s += legend(40, H - 70, [("left stick", C["ls"]), ("right stick", C["rs"]), ("D-pad", C["dpad"]),
                             ("face buttons", C["face"]), ("L/R", C["shoulder"]), ("PS / Options / Create / touchpad", C["sys"])])
    s.append(text(40, H - 36, "Everything except the sticks is chiaki-ng's default keymap. With a non-Latin input source chiaki-ng ignores letter keys", 13, DIM, "start"))
    s.append(text(40, H - 16, "typed on the real keyboard; the bridge's own key presses work with any input source.", 13, DIM, "start"))
    s.append("</svg>")
    return "\n".join(s)


(OUT / "fm1-controls.svg").write_text(fm1(), encoding="utf8")
(OUT / "keyboard-controls.svg").write_text(keyboard(), encoding="utf8")
print("written")

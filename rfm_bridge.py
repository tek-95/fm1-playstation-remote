#!/usr/bin/env python3
"""Mac window -> FM-1 screen bridge for the RemoteFM1 firmware (protocol v2, vendor bulk USB channel).

  rfm_bridge.py hello                 query the synth
  rfm_bridge.py bench [--secs 6]      measure the frame rate on a test pattern (raw / pal16 / pal4)
  rfm_bridge.py image FILE            show a picture
  rfm_bridge.py screen                stream a window (or a screen region) to the synth
  rfm_bridge.py play                  stream + synth keys and knobs as Mac key presses + sound (Ctrl-C quits)
  rfm_bridge.py snap [FILE]           save the 240x240 picture the synth would show now (no synth needed)

Run with --help for the options. Protocol: docs/PROTOCOL.md in github.com/Quixotic7/RemoteFM1.
"""
import argparse
import struct
import threading
import time
from pathlib import Path

import numpy as np
import usb.core
import usb.util
import libusb_package
from PIL import Image, ImageEnhance

VID, PID = 0x1209, 0x0001
HELLO, SESSION, TILES = 0x01, 0x10, 0x12
HELLO_R, ACK, FRAME_ACK, PANEL_R = 0x41, 0x46, 0x52, 0x53
ENC_RAW, ENC_FILL, ENC_PAL = 0, 1, 2
BODY_MAX = 16384
W = H = 240

FIT_ORDER = ["crop", "box", "stretch"]
MODE_ORDER = ["pal16", "tile", "fine"]
SAT_ORDER = [1.0, 1.3, 1.6, 2.0]

FIT = "crop"                  # how a wide picture becomes 240x240
MODE = None                   # when set, overrides the colour mode on the fly
SAT = 1.0                     # saturation, 1.0 = unchanged
CON = 1.0                     # contrast, 1.0 = unchanged


class Unit:
    """The synth's vendor bulk interface: framing, HELLO, SESSION, TILES."""

    def __init__(self):
        be = libusb_package.get_libusb1_backend()
        self.dev = usb.core.find(idVendor=VID, idProduct=PID, backend=be)
        if self.dev is None:
            raise SystemExit("FM-1 running RemoteFM1 not found on USB (1209:0001)")
        cfg = self.dev.get_active_configuration()
        self.intf = next((i for i in cfg if i.bInterfaceClass == 0xFF), None)
        if self.intf is None:
            raise SystemExit("the device has no vendor bulk interface (class 0xFF)")
        usb.util.claim_interface(self.dev, self.intf.bInterfaceNumber)
        eps = list(self.intf)
        self.ep_out = next(e for e in eps if not (e.bEndpointAddress & 0x80))
        self.ep_in = next(e for e in eps if e.bEndpointAddress & 0x80)
        self.seq = 0
        self.rx = bytearray()
        self.frame = 0
        self.acks = {}

    def close(self):
        try:
            usb.util.release_interface(self.dev, self.intf.bInterfaceNumber)
        finally:
            usb.util.dispose_resources(self.dev)

    def send(self, cmd, body=b""):
        self.seq += 1
        self.ep_out.write(b"RF" + bytes([cmd, 0]) + struct.pack("<HI", len(body), self.seq) + body, timeout=2000)

    def poll(self, timeout_ms=1):
        """Read whatever has arrived; return a list of (cmd, body)."""
        out = []
        try:
            self.rx += bytes(self.ep_in.read(16384 + 64, timeout=timeout_ms))
        except usb.core.USBError as e:
            if e.errno not in (60, 110) and "timeout" not in str(e).lower() and "timed out" not in str(e).lower():
                raise
        while True:
            i = self.rx.find(b"RF")
            if i < 0:
                self.rx.clear()
                break
            if i:
                del self.rx[:i]
            if len(self.rx) < 10:
                break
            n, = struct.unpack_from("<H", self.rx, 4)
            if len(self.rx) < 10 + n:
                break
            cmd, body = self.rx[2], bytes(self.rx[10:10 + n])
            del self.rx[:10 + n]
            if cmd == FRAME_ACK and len(body) >= 12:
                fr, st, us, nb, _pending = struct.unpack_from("<HBIIB", body)
                self.acks[fr] = (st, us, nb, time.perf_counter())
            out.append((cmd, body))
        return out

    def wait(self, want, secs=2.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            for cmd, body in self.poll(20):
                if cmd == want:
                    return body
        return None

    def hello(self):
        b = None
        for attempt in range(4):
            if attempt:
                # A host that died mid-frame leaves the synth waiting for the rest of that message body:
                # pad it out with zeros (the longest body there can be), then ask again.
                try:
                    self.ep_out.write(bytes(BODY_MAX + 64), timeout=3000)
                except usb.core.USBError:
                    pass
                time.sleep(0.3)
                self.poll(50)
            self.send(HELLO, b"fm1bridge")
            b = self.wait(HELLO_R, 1.0)
            if b is not None:
                break
        if b is None:
            raise SystemExit("the synth did not answer HELLO")

        def s(a, n):
            return b[a:a + n].split(b"\0")[0].decode("ascii", "replace")
        info = dict(name=s(0, 16), proto=b[16], ver=s(17, 8), transports=b[25], lcd_baud=b[27],
                    loader_state=struct.unpack_from("b", b, 28)[0], identity=s(43, 8))
        if len(b) >= 67:
            info.update(screen=struct.unpack_from("<HH", b, 51), caps=struct.unpack_from("<H", b, 55)[0],
                        in_flight=b[57], session=b[58], fw_ver=s(59, 8))
        return info

    def session(self, start=True, keepalive_ms=3000):
        self.send(SESSION, struct.pack("<BH", 1 if start else 0, keepalive_ms))
        self.wait(ACK, 1.5)
        self.frame = 0
        self.acks.clear()

    def send_frame(self, rects):
        """rects: encoded rectangles (x y w h enc payload). Split into messages of at most BODY_MAX bytes."""
        self.frame = (self.frame + 1) & 0xFFFF
        msgs, cur, n = [], bytearray(), 0
        for r in rects:
            if len(cur) + len(r) + 4 > BODY_MAX or n == 255:
                msgs.append((bytes(cur), n))
                cur, n = bytearray(), 0
            cur += r
            n += 1
        msgs.append((bytes(cur), n))
        total = 0
        for k, (payload, cnt) in enumerate(msgs):
            end = 1 if k == len(msgs) - 1 else 0
            self.send(TILES, struct.pack("<HBB", self.frame, end, cnt) + payload)
            total += len(payload) + 4
        return self.frame, total

    def wait_ack(self, frame, secs=3.0):
        t0 = time.perf_counter()
        while frame not in self.acks and time.perf_counter() - t0 < secs:
            self.poll(5)
        return self.acks.pop(frame, None)


# ---------------------------------------------------------------- frame encoding
def to565be(rgb):
    """HxWx3 uint8 -> HxW big-endian RGB565"""
    r, g, b = rgb[..., 0].astype(np.uint16), rgb[..., 1].astype(np.uint16), rgb[..., 2].astype(np.uint16)
    v = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
    return v.astype(">u2")


def enc_raw(img, rows=34):
    a = to565be(np.asarray(img))
    return [bytes([0, y, W, min(rows, H - y), ENC_RAW]) + a[y:y + rows].tobytes() for y in range(0, H, rows)]


def enc_pal(img, colors=16, strip=16, dither=False, tw=W):
    """Tiles of tw x strip pixels, each with a palette of its own (2..16 colours)."""
    out = []
    for y, x in ((y, x) for y in range(0, H, strip) for x in range(0, W, tw)):
        h = min(strip, H - y)
        tile = img.crop((x, y, x + tw, y + h))
        q = tile.quantize(colors, method=Image.Quantize.FASTOCTREE,
                          dither=Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE)
        raw = (q.getpalette() or [])[:colors * 3]
        raw += [0] * (colors * 3 - len(raw))          # a single-colour tile has a shorter palette: pad it
        pal = np.array(raw, dtype=np.uint8).reshape(-1, 3)
        idx = np.asarray(q, dtype=np.uint8)
        n = max(2, int(idx.max()) + 1)
        bpp = 1 if n <= 2 else (2 if n <= 4 else 4)   # the bit depth follows the tile's colour count
        pal565 = to565be(pal[:n].reshape(1, n, 3)).tobytes()
        if bpp == 4:
            packed = (idx[:, 0::2] << 4) | idx[:, 1::2]
        elif bpp == 2:
            packed = (idx[:, 0::4] << 6) | (idx[:, 1::4] << 4) | (idx[:, 2::4] << 2) | idx[:, 3::4]
        else:
            packed = np.packbits(idx, axis=1)
        out.append(bytes([x, y, tw, h, ENC_PAL, n]) + pal565 + packed.astype(np.uint8).tobytes())
    return out


def encode(img, mode):
    if mode == "raw":                                 # RGB565, no loss, about 7 fps
        return enc_raw(img)
    if mode == "pal16":                               # strips 240x16, 16 colours each
        return enc_pal(img, 16)
    if mode == "pal16d":                              # the same, dithered
        return enc_pal(img, 16, dither=True)
    if mode == "tile":                                # tiles 60x16, 16 colours each
        return enc_pal(img, 16, 16, tw=60)
    if mode == "fine":                                # tiles 40x8: the best colour, fewer frames
        return enc_pal(img, 16, 8, tw=40)
    if mode == "pal4":                                # strips 240x16, 4 colours each: the fastest
        return enc_pal(img, 4)
    raise SystemExit("mode: raw | pal16 | pal16d | pal4 | tile | fine")


def decode(rects):
    """Encoded rectangles -> the 240x240 picture the synth draws from them (RAW and PAL)."""
    out = np.zeros((H, W, 3), np.uint8)
    for r in rects:
        x, y, w, h, enc = r[:5]
        if enc == ENC_RAW:
            v = np.frombuffer(r[5:5 + w * h * 2], ">u2").reshape(h, w).astype(np.uint32)
        elif enc == ENC_PAL:
            n = r[5]
            pal = np.frombuffer(r[6:6 + 2 * n], ">u2").astype(np.uint32)
            bpp = 1 if n <= 2 else (2 if n <= 4 else 4)
            data = np.frombuffer(r[6 + 2 * n:], np.uint8).reshape(h, -1)
            bits = np.unpackbits(data, axis=1).reshape(h, -1, bpp)
            idx = (bits * (1 << np.arange(bpp - 1, -1, -1))).sum(-1)[:, :w]
            v = pal[idx]
        else:
            continue
        rgb = np.stack([(v >> 11) << 3, ((v >> 5) & 63) << 2, (v & 31) << 3], -1).astype(np.uint8)
        out[y:y + h, x:x + w] = rgb
    return Image.fromarray(out, "RGB")


def fit(img):
    """Any picture -> 240x240 RGB, with the saturation and contrast settings applied."""
    out = _fit(img)
    if SAT != 1.0:
        out = ImageEnhance.Color(out).enhance(SAT)
    if CON != 1.0:
        out = ImageEnhance.Contrast(out).enhance(CON)
    return out


def _fit(img):
    k = min(img.size) // 480
    if k >= 2:                                        # a big window: a cheap integer reduction first
        img = img.reduce(k)
    img = img.convert("RGB")
    w, h = img.size
    if FIT == "stretch":                              # squeeze: everything visible, proportions distorted
        return img.resize((W, H), Image.BILINEAR)
    if FIT == "box":                                  # letterbox: everything visible, black bars
        k = W / max(w, h)
        small = img.resize((max(1, round(w * k)), max(1, round(h * k))), Image.BILINEAR)
        out = Image.new("RGB", (W, H))
        out.paste(small, ((W - small.size[0]) // 2, (H - small.size[1]) // 2))
        return out
    s = min(w, h)                                     # crop: the centre square, the sides are cut off
    img = img.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
    return img.resize((W, H), Image.BILINEAR)


def test_frame(t):
    """A moving colour pattern that changes everywhere (the worst case for the encoder)."""
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    r = 127 + 127 * np.sin((x + 90 * t) / 23.0)
    g = 127 + 127 * np.sin((y - 70 * t) / 31.0 + x / 57.0)
    b = 127 + 127 * np.sin((x + y) / 41.0 + 3 * t)
    a = np.stack([r, g, b], -1).astype(np.uint8)
    cx, cy = int(120 + 80 * np.cos(2 * t)), int(120 + 80 * np.sin(3 * t))
    a[max(0, cy - 18):cy + 18, max(0, cx - 18):cx + 18] = (255, 255, 255)
    return Image.fromarray(a, "RGB")


def pump(u, frames, secs, mode, in_flight=2):
    """Send frames for secs seconds, at most in_flight of them unacknowledged; return the statistics."""
    sent, acked, nbytes, draw, lat, errs = [], 0, 0, [], [], 0
    t0 = time.perf_counter()
    enc_t = 0.0
    while time.perf_counter() - t0 < secs:
        e0 = time.perf_counter()
        f = next(frames)
        rects = f if isinstance(f, list) else encode(f, mode)
        enc_t += time.perf_counter() - e0
        while len(sent) >= in_flight:
            u.poll(2)
            for fr, ts in list(sent):
                a = u.acks.pop(fr, None)
                if a:
                    sent.remove((fr, ts))
                    acked += 1
                    draw.append(a[1] / 1000.0)
                    lat.append((a[3] - ts) * 1000.0)
                    errs += a[0] & 1
            if time.perf_counter() - t0 > secs + 3:
                break
        fr, nb = u.send_frame(rects)
        sent.append((fr, time.perf_counter()))
        nbytes += nb
    dt = time.perf_counter() - t0
    n = acked + len(sent)
    return dict(mode=mode, fps=acked / dt, kb_frame=nbytes / max(n, 1) / 1024, kb_s=nbytes / dt / 1024,
                draw_ms=float(np.mean(draw)) if draw else 0, lat_ms=float(np.mean(lat)) if lat else 0,
                enc_ms=enc_t / max(n, 1) * 1000, errors=errs, frames=acked)


# ---------------------------------------------------------------- capture
def grab_screen(region):
    import mss
    with mss.mss() as s:
        mon = s.monitors[1]
        box = dict(left=region[0], top=region[1], width=region[2], height=region[3]) if region else mon
        while True:
            shot = s.grab(box)
            yield fit(Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX"))


def find_window(name):
    """The largest normal window of the application whose name contains `name`."""
    import Quartz
    best = None
    # windows on the current desktop first; failing that, any (another Space, full screen)
    for opt in (Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGWindowListOptionAll):
        if best:
            break
        for w in Quartz.CGWindowListCopyWindowInfo(opt, Quartz.kCGNullWindowID):
            b = w["kCGWindowBounds"]
            if name.lower() in str(w.get("kCGWindowOwnerName", "")).lower() and w.get("kCGWindowLayer", 0) == 0:
                if best is None or b["Width"] * b["Height"] > best[1]:
                    best = (w["kCGWindowNumber"], b["Width"] * b["Height"], w.get("kCGWindowOwnerName"), dict(b))
    return best


def trim_bars(img, dark=24):
    """Cut the black bars a player window adds around a picture of another aspect ratio."""
    a = np.asarray(img)[::4, ::4, :3].max(axis=2)
    rows = np.nonzero(a.max(axis=1) > dark)[0]
    cols = np.nonzero(a.max(axis=0) > dark)[0]
    if len(rows) < 8 or len(cols) < 8:                # an all-dark frame: keep it as it is
        return img
    box = (cols[0] * 4, rows[0] * 4, min(img.size[0], cols[-1] * 4 + 4), min(img.size[1], rows[-1] * 4 + 4))
    if box[2] - box[0] < img.size[0] * 0.5 or box[3] - box[1] < img.size[1] * 0.5:
        return img                                    # a dark scene, not bars: do not zoom into it
    return img.crop(box)


def grab_window(name, titlebar=28):
    """Frames of one application window, even when other windows cover it; the title bar is cut off."""
    import Quartz
    win = find_window(name)
    if not win:
        raise SystemExit('no window of an application named "%s" found' % name)
    wid = win[0]
    opts = Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageNominalResolution
    while True:
        cg = Quartz.CGWindowListCreateImage(Quartz.CGRectNull, Quartz.kCGWindowListOptionIncludingWindow, wid, opts)
        w, h = (Quartz.CGImageGetWidth(cg), Quartz.CGImageGetHeight(cg)) if cg is not None else (0, 0)
        if w < 64 or h < 64:                          # the window was closed (a stream ended): wait for a new one
            print("window gone, waiting for it to come back (or Screen Recording permission is missing)",
                  flush=True)
            while True:
                yield Image.new("RGB", (W, H))
                time.sleep(1.0)
                win = find_window(name)
                if win and win[3]["Width"] >= 200 and win[3]["Height"] >= 150:
                    wid = win[0]
                    print("window found again", flush=True)
                    break
            continue
        raw = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(cg))
        img = Image.frombuffer("RGBX", (w, h), bytes(raw), "raw", "BGRX", Quartz.CGImageGetBytesPerRow(cg), 1)
        yield fit(trim_bars(img.crop((0, min(titlebar, h - 1), w, h))))


def latest(gen, mode):
    """Capture and encode on a thread of their own: the sender always takes the newest finished frame."""
    box, ready, err = [None], threading.Event(), []

    def run():
        try:
            for img in gen:
                box[0] = encode(img, MODE or mode)
                ready.set()
        except BaseException as e:                    # noqa: BLE001 (handed to the main thread)
            err.append(e)
            ready.set()
    threading.Thread(target=run, daemon=True).start()
    while True:
        ready.wait()
        ready.clear()
        if err:
            raise err[0]
        yield box[0]


def source(a):
    if a.region:
        g = grab_screen([int(v) for v in a.region.split(",")])
    elif a.window:
        g = grab_window(a.window)
    else:
        g = grab_screen(None)
    return latest(g, a.mode)


# ---------------------------------------------------------------- command line
def main():
    ap = argparse.ArgumentParser(description="Mac window -> FM-1 screen, FM-1 panel -> Mac keys, Mac sound -> FM-1")
    ap.add_argument("cmd", choices=["hello", "bench", "image", "screen", "play", "snap"])
    ap.add_argument("file", nargs="?", help="picture for image, output PNG for snap")
    ap.add_argument("--window", default="chiaki", help='application whose window to capture (default "chiaki")')
    ap.add_argument("--region", help="capture a screen region X,Y,W,H instead of a window")
    ap.add_argument("--mode", default="fine", help="colour: pal4 | pal16 | pal16d | tile | fine | raw (default fine)")
    ap.add_argument("--fit", choices=FIT_ORDER, default="crop",
                    help="crop the sides, box with black bars, or stretch into the square (default crop)")
    ap.add_argument("--sat", type=float, default=1.6, help="saturation, 1.0 = unchanged (default 1.6)")
    ap.add_argument("--contrast", type=float, default=1.1, help="contrast, 1.0 = unchanged (default 1.1)")
    ap.add_argument("--audio", help="Mac audio input to play through the synth's speaker, e.g. BlackHole")
    ap.add_argument("--gain", type=float, default=1.0, help="audio gain (default 1.0)")
    ap.add_argument("--map", default=str(Path(__file__).with_name("controls.json")), help="control mapping file")
    ap.add_argument("--focus", action="store_true",
                    help="send keys to whatever window has the focus instead of straight to the application")
    ap.add_argument("--dry", action="store_true", help="print the Mac keys instead of pressing them")
    ap.add_argument("--verbose", action="store_true", help="print every panel event")
    ap.add_argument("--secs", type=float, default=None, help="how long to run (play: a day, others: 6 s)")
    a = ap.parse_args()
    global FIT, SAT, CON
    FIT, SAT, CON = a.fit, a.sat, a.contrast
    if a.secs is None:
        a.secs = 86400.0 if a.cmd == "play" else 6.0
    if a.cmd == "snap":                               # no synth needed: save what it would show now
        g = grab_screen([int(v) for v in a.region.split(",")]) if a.region else grab_window(a.window)
        img = decode(encode(next(g), a.mode))
        img.save(a.file or "snap.png")
        print("saved", a.file or "snap.png", "(240x240, %s, fit %s, sat %s)" % (a.mode, FIT, SAT))
        return
    u = Unit()
    ctl = snd = cap = None
    try:
        info = u.hello()
        print("synth:", info)
        if a.cmd == "hello":
            return
        u.session(True)
        if a.cmd == "image":
            fr, nb = u.send_frame(encode(fit(Image.open(a.file)), a.mode))
            print("frame of", nb, "bytes, ack:", u.wait_ack(fr))
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < a.secs:      # keep the session alive so that the picture stays
                u.send_frame([])
                u.poll(500)
                time.sleep(0.5)
        elif a.cmd == "bench":
            def gen():
                t0 = time.perf_counter()
                while True:
                    yield test_frame(time.perf_counter() - t0)
            for mode in ("raw", "pal16", "pal4"):
                r = pump(u, gen(), a.secs, mode)
                print("%-6s %5.1f fps | %6.1f KB/frame | %6.0f KB/s | draw %5.1f ms | latency %5.1f ms | "
                      "encode %4.1f ms | errors %d" % (r["mode"], r["fps"], r["kb_frame"], r["kb_s"],
                                                       r["draw_ms"], r["lat_ms"], r["enc_ms"], r["errors"]))
        elif a.cmd == "screen":
            r = pump(u, source(a), a.secs, a.mode)
            print("screen: %.1f fps, %.1f KB/frame, capture and encode %.1f ms, latency %.0f ms, errors %d"
                  % (r["fps"], r["kb_frame"], r["enc_ms"], r["lat_ms"], r["errors"]))
        elif a.cmd == "play":
            from rfm_controls import Controls
            ctl = Controls(a.map, dry=a.dry, verbose=a.verbose, target=None if a.focus else a.window)

            def action(name):
                global FIT, MODE, SAT
                if name == "sat":
                    near = min(range(len(SAT_ORDER)), key=lambda i: abs(SAT_ORDER[i] - SAT))
                    SAT = SAT_ORDER[(near + 1) % len(SAT_ORDER)]
                    print("saturation:", SAT, flush=True)
                if name == "mode":
                    cur = MODE or a.mode
                    MODE = MODE_ORDER[(MODE_ORDER.index(cur) + 1) % len(MODE_ORDER)] if cur in MODE_ORDER \
                        else MODE_ORDER[0]
                    print("colour mode:", MODE, flush=True)
                if name == "fit":
                    FIT = FIT_ORDER[(FIT_ORDER.index(FIT) + 1) % len(FIT_ORDER)]
                    print("picture format:", FIT, flush=True)
            ctl.on_action = action
            port = ctl.open()
            print('synth panel: MIDI port "%s"%s' % (port, " (dry run: no Mac keys are pressed)" if a.dry else ""))
            if not a.dry and ctl.kb.trusted is False:
                print("WARNING: no Accessibility permission, so macOS will drop the key presses.")
            if a.audio:
                import rfm_audio
                snd = rfm_audio.UsbAudioOut(u.dev).start()
                cap = rfm_audio.Capture(snd, a.audio, a.gain).start()
                print('audio: "%s" -> synth speaker' % cap.info["name"], flush=True)
            u.session(True)                           # panel events only flow once a session has started
            try:
                r = pump(u, source(a), a.secs, a.mode)
            except KeyboardInterrupt:
                r = None
            if r:
                print("screen: %.1f fps, errors %d; panel events: %d; MASTER: %s"
                      % (r["fps"], r["errors"], ctl.events, ctl.master))
    finally:
        if cap:
            cap.stop()
        if snd:
            print("audio:", snd.stats())
            snd.stop()
        if ctl:
            ctl.close()
        try:
            u.session(False)
        except Exception:
            pass
        u.close()


if __name__ == "__main__":
    main()

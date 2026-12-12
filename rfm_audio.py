"""Sound to the FM-1's speaker straight over USB, bypassing the macOS audio system (which does not list the synth).

Under RemoteFM1 the synth declares an ordinary USB Audio 1.0 output: interface 3, alternate setting 1, endpoint
0x04 (isochronous, adaptive), 16-bit stereo PCM at 44100 Hz, one packet a millisecond. This module claims that
interface itself and sends the packets: 44 or 45 samples in each, 44.1 on average.

  UsbAudioOut(dev).start();  .write(int16 stereo bytes);  .stop()
  python rfm_audio.py tone        a 2 s test tone
  python rfm_audio.py devices     list the Mac's audio inputs
  python rfm_audio.py play NAME   play input NAME (e.g. BlackHole) through the synth, Ctrl-C quits
"""
import collections
import ctypes
import sys
import threading
import time

import usb.core
import usb.util
import usb.backend.libusb1 as L

RATE = 44100
FRAME = 4                     # bytes a sample: 2 channels of 16 bits
PKTS = 8                      # packets (milliseconds) in one transfer
NXFER = 4                     # transfers in flight: 32 ms queued


class UsbAudioOut:
    def __init__(self, dev, intf=3, ep=0x04, max_ms=250):
        self.dev, self.intf, self.ep = dev, intf, ep
        self.lib = L._lib
        self.buf = collections.deque()
        self.buffered = 0
        self.max_bytes = RATE * FRAME * max_ms // 1000
        self.lock = threading.Lock()
        self.acc = 0.0
        self.running = False
        self.underruns = 0
        self.dropped = 0
        self.errors = 0
        self.sent_pkts = 0
        self.live = 0
        self.xfers = []

    # ---- the sample queue
    def write(self, data):
        """Queue sound (bytes, int16 LE stereo at 44100 Hz); whatever exceeds the buffer limit is dropped."""
        with self.lock:
            self.buf.append(data)
            self.buffered += len(data)
            while self.buffered > self.max_bytes and len(self.buf) > 1:
                old = self.buf.popleft()
                self.buffered -= len(old)
                self.dropped += len(old)

    def _take(self, n):
        out = bytearray()
        with self.lock:
            while len(out) < n and self.buf:
                chunk = self.buf.popleft()
                need = n - len(out)
                if len(chunk) > need:
                    out += chunk[:need]
                    self.buf.appendleft(chunk[need:])
                else:
                    out += chunk
            self.buffered -= len(out)
        if len(out) < n:
            if out:
                self.underruns += 1
            out += bytes(n - len(out))
        return bytes(out)

    # ---- USB
    def start(self):
        usb.util.claim_interface(self.dev, self.intf)
        self.dev.set_interface_altsetting(self.intf, 1)
        self.handle = self.dev._ctx.handle.handle
        self.ctx = self.dev._ctx.backend.ctx
        self.cb = L._libusb_transfer_cb_fn_p(self._done)
        self.running = True
        maxlen = PKTS * 45 * FRAME
        for _ in range(NXFER):
            tr = self.lib.libusb_alloc_transfer(PKTS)
            raw = (ctypes.c_ubyte * maxlen)()
            self.lib.libusb_fill_iso_transfer(tr, self.handle, self.ep, raw, maxlen, PKTS, self.cb, None, 1000)
            self.xfers.append((tr, raw))
            self._fill(tr, raw)
            L._check(self.lib.libusb_submit_transfer(tr))
            self.live += 1
        self.thread = threading.Thread(target=self._events, daemon=True)
        self.thread.start()
        return self

    def _fill(self, tr, raw):
        sizes = []
        for _ in range(PKTS):
            self.acc += RATE / 1000.0
            n = int(self.acc)
            self.acc -= n
            sizes.append(n * FRAME)
        data = self._take(sum(sizes))
        ctypes.memmove(raw, data, len(data))
        tr.contents.length = len(data)
        pk = L._get_iso_packet_list(tr.contents)
        for i, s in enumerate(sizes):
            pk[i].length = s

    def _done(self, tr):
        try:
            if tr.contents.status != L.LIBUSB_TRANSFER_COMPLETED:
                self.errors += 1
            self.sent_pkts += PKTS
            if not self.running:
                self.live -= 1
                return
            raw = next(r for t, r in self.xfers if ctypes.addressof(t.contents) == ctypes.addressof(tr.contents))
            self._fill(tr, raw)
            if self.lib.libusb_submit_transfer(tr) != 0:
                self.errors += 1
                self.live -= 1
        except Exception:                             # a callback must never bring the event thread down
            self.errors += 1

    def _events(self):
        while self.running or self.live > 0:
            self.lib.libusb_handle_events(self.ctx)

    def stop(self):
        self.running = False
        t0 = time.time()
        while self.live > 0 and time.time() - t0 < 1.0:
            time.sleep(0.01)
        try:
            self.dev.set_interface_altsetting(self.intf, 0)
            usb.util.release_interface(self.dev, self.intf)
        except usb.core.USBError:
            pass

    def stats(self):
        return dict(sent_ms=self.sent_pkts, underruns=self.underruns, dropped_ms=self.dropped * 1000 // (RATE * FRAME),
                    errors=self.errors, buffered_ms=self.buffered * 1000 // (RATE * FRAME))


class Capture:
    """A Mac audio input (e.g. BlackHole) -> UsbAudioOut"""

    def __init__(self, out, name="BlackHole", gain=1.0):
        import sounddevice as sd
        self.sd, self.out, self.gain = sd, out, gain
        devs = [(i, d) for i, d in enumerate(sd.query_devices())
                if d["max_input_channels"] >= 2 and name.lower() in d["name"].lower()]
        if not devs:
            raise SystemExit('audio input "%s" not found' % name)
        self.index, self.info = devs[0]
        self.stream = None

    def _cb(self, indata, frames, t, status):
        import numpy as np
        a = indata[:, :2]
        if self.gain != 1.0:
            a = np.clip(a.astype(np.float32) * self.gain, -32768, 32767).astype(np.int16)
        self.out.write(a.tobytes())

    def start(self):
        self.stream = self.sd.InputStream(device=self.index, samplerate=RATE, channels=2, dtype="int16",
                                          blocksize=441, latency="low", callback=self._cb)
        self.stream.start()
        return self

    def stop(self):
        if self.stream:
            self.stream.stop()
            self.stream.close()


def _open():
    import libusb_package
    dev = usb.core.find(idVendor=0x1209, idProduct=0x0001, backend=libusb_package.get_libusb1_backend())
    if dev is None:
        raise SystemExit("FM-1 not found on USB")
    return dev


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "tone"
    if cmd == "devices":
        import sounddevice as sd
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                print(i, d["name"], d["max_input_channels"], "in,", int(d["default_samplerate"]), "Hz")
    elif cmd == "tone":
        import numpy as np
        out = UsbAudioOut(_open()).start()
        t = np.arange(RATE * 2) / RATE
        env = np.minimum(1, np.minimum(t, 2 - t) * 20)
        s = (np.sin(2 * np.pi * 440 * t) * env * 0.2 * 32767).astype("<i2")
        pcm = np.stack([s, s], 1).tobytes()
        for i in range(0, len(pcm), 4410 * FRAME):
            out.write(pcm[i:i + 4410 * FRAME])
            time.sleep(0.1 * 0.98)
        time.sleep(0.3)
        print(out.stats())
        out.stop()
    elif cmd == "play":
        out = UsbAudioOut(_open()).start()
        cap = Capture(out, sys.argv[2] if len(sys.argv) > 2 else "BlackHole").start()
        print("input:", cap.info["name"])
        try:
            while True:
                time.sleep(2)
                print(out.stats(), flush=True)
        except KeyboardInterrupt:
            pass
        cap.stop()
        out.stop()
    else:
        raise SystemExit(__doc__)

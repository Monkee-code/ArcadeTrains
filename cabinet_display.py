"""Temporary Windows display layouts for a four-view arcade cabinet."""
import ctypes as C
import struct
from dataclasses import dataclass
from itertools import product

u = C.windll.user32 if hasattr(C, "windll") else None
PATH, MODE = 72, 64


def check(rc):
    if rc:
        raise OSError(f"Windows display error {rc}")


def snapshot(flags=2):
    for _ in range(4):
        n, m = C.c_uint(), C.c_uint()
        check(u.GetDisplayConfigBufferSizes(flags, C.byref(n), C.byref(m)))
        p, q = C.create_string_buffer(n.value * PATH), C.create_string_buffer(m.value * MODE)
        rc = u.QueryDisplayConfig(flags, C.byref(n), p, C.byref(m), q, None)
        if rc != 122:
            check(rc)
            return p.raw[:n.value * PATH], q.raw[:m.value * MODE]
    raise OSError("Displays changed during detection. Try again.")


def send(layout, flags):
    p, q = layout
    return u.SetDisplayConfig(len(p) // PATH, C.create_string_buffer(p),
                              len(q) // MODE, C.create_string_buffer(q), flags | 0x20)


@dataclass
class Output:
    name: str
    x: int
    y: int
    w: int
    h: int
    paths: list


def connected():
    paths, modes = snapshot(1)
    result = {}
    for off in range(0, len(paths), PATH):
        path = paths[off:off + PATH]
        if not path[60]:
            continue
        key = path[20:32]
        if key not in result:
            buf = C.create_string_buffer(420)
            buf[:20] = struct.pack("<II", 2, 420) + key
            if u.DisplayConfigGetDeviceInfo(buf):
                continue
            name = buf.raw[36:164].decode("utf-16-le").rstrip("\x00")
            result[key] = Output(name, 0, 0, 0, 0, [])
        out = result[key]
        if path[68] & 1:
            i = struct.unpack_from("<I", path, 12)[0]
            out.w, out.h, _, out.x, out.y = struct.unpack_from("<IIIii", modes, MODE * i + 16)
            out.paths.insert(0, path)
        else:
            out.paths.append(path)
    return list(result.values())


def arrange(outputs, triple, touch, panels):
    """Match known panels, never select an arbitrary monitor as the touchscreen."""
    driving = [o for o in outputs if o.name not in panels and o.w]
    main = next((o for o in driving if o.x == o.y == 0), None)
    if main is None:
        raise OSError("Set the centre driving screen as primary in Windows.")
    panel = None
    if touch:
        matches = [o for o in outputs if o.name in panels]
        if not matches:
            raise OSError("No known touch display. Connect it or turn Touch off.")
        panel = sorted(matches, key=lambda o: (not o.w, list(panels).index(o.name)))[0]
    w, h = (1920, 1080) if touch or triple else (main.w, main.h)
    y = -h if touch else 0
    layout = [(main, 0, y, w, h)]
    if panel:
        layout.insert(0, (panel, 0, 0, *panels[panel.name]))
    if triple:
        left = [o for o in driving if o.x < 0]
        right = [o for o in driving if o.x > 0]
        if len(left) != 1 or len(right) != 1 or len(driving) != 3:
            raise OSError("Extend three driving displays in Windows, centre primary, one on each side.")
        layout.extend([(left[0], -w, y, w, h), (right[0], w, y, w, h)])
    return layout, (w, h, y)


def candidates(layout):
    # DISPLAYCONFIG_PATH_INFO, DISPLAYCONFIG_MODE_INFO (non-virtual mode).
    for paths in product(*(o.paths for o, *_ in layout)):
        if len({p[:12] for p in paths}) != len(paths):
            continue
        p, q = bytearray(), bytearray()
        for i, (src, (_, x, y, w, h)) in enumerate(zip(paths, layout)):
            path = bytearray(src)
            struct.pack_into("<I", path, 12, i)
            struct.pack_into("<I", path, 32, 0xffffffff)
            struct.pack_into("<IIIII", path, 40, 1, 128, 0, 0, 0)
            struct.pack_into("<I", path, 68, 1)
            p.extend(path)
            q.extend(struct.pack("<II8sIIIii28x", 1, struct.unpack_from("<I", src, 8)[0],
                                 src[:8], w, h, 4, x, y))
        yield bytes(p), bytes(q)


def matches(outputs, layout):
    return sorted((o.name, o.x, o.y, o.w, o.h) for o in outputs if o.w) == sorted(
        (o.name, *rect) for o, *rect in layout)


def restore(previous):
    # First restore exact timings. Allow Windows to renegotiate after a hotplug.
    if send(previous, 0x80) and send(previous, 0x480):
        check(u.SetDisplayConfig(0, None, 0, None, 0x8f))


def _watch(pipe, previous):
    # A broken pipe means the launcher exited before normal restoration.
    try:
        pipe.recv_bytes()
    except EOFError:
        restore(previous)
    finally:
        pipe.close()


class Desktop:
    guard = None
    previous = None
    window = None
    thumb = None
    source = None

    def start(self, triple, touch, panels):
        outputs = connected()
        layout, self.geometry = arrange(outputs, triple, touch, panels)
        self.triple = triple
        if not matches(outputs, layout):
            proposal = next((v for v in candidates(layout) if send(v, 0x440) == 0), None)
            if proposal is None:
                raise OSError("Windows cannot use that display layout. Check display settings.")
            self.previous = snapshot()
            import multiprocessing as mp
            receiver, self.guard = mp.Pipe(duplex=False)
            worker = mp.Process(target=_watch, args=(receiver, self.previous))
            worker.start()
            receiver.close()
            check(send(proposal, 0x480))  # temporary, never SAVE_TO_DATABASE
            if not matches(connected(), layout):
                raise OSError("Windows selected a different layout. Restoring the previous one.")
        w, h, y = self.geometry
        return ["-windowed", "-ForceRes", f"-ResX={2*w}", f"-ResY={2*h}", f"-WinX={-w}", f"-WinY={y}"]

    def place(self, hwnd):
        if not hwnd or hwnd == self.source:
            return
        w, h, y = self.geometry
        handle = C.c_void_p(hwnd)
        r = (C.c_long * 4)()
        u.GetClientRect(handle, r)
        if r[2] < w or r[3] < h:
            return
        u.SetThreadDpiAwarenessContext.restype = C.c_void_p
        old = u.SetThreadDpiAwarenessContext(C.c_void_p(-4))
        try:
            u.SetWindowLongW(handle, -16, u.GetWindowLongW(handle, -16) & ~0x00cf0000)
            if not u.SetWindowPos(handle, None, -w, y, 2*w, 2*h, 0x34):
                raise OSError("Could not position the game window.")
            self.source = hwnd
            if not self.triple:
                return
            # The cabinet renders two columns. The fourth view stays directly
            # under the driver's screen for native touch. Show lower left at right.
            self.close_view()
            u.CreateWindowExW.restype = C.c_void_p
            self.window = C.c_void_p(u.CreateWindowExW(0x08000080, "Static", "", 0x80000000,
                                                       w, y, w, h, None, None, None, None))
            if not self.window.value:
                raise OSError("Could not open the right view.")
            dwm = C.windll.dwmapi
            self.thumb = C.c_void_p()
            check(dwm.DwmRegisterThumbnail(self.window, handle, C.byref(self.thumb)))
            props = struct.pack("<9iB3xii", 27, 0, 0, w, h, 0, h, w, 2*h, 255, 1, 1)
            check(dwm.DwmUpdateThumbnailProperties(self.thumb, C.create_string_buffer(props)))
            u.ShowWindow(self.window, 4)
        finally:
            if old:
                u.SetThreadDpiAwarenessContext(C.c_void_p(old))

    def close_view(self):
        if self.thumb:
            C.windll.dwmapi.DwmUnregisterThumbnail(self.thumb)
            self.thumb = None
        if self.window:
            u.DestroyWindow(self.window)
            self.window = None

    def close(self):
        self.close_view()
        if self.previous:
            try:
                restore(self.previous)
            except OSError:
                if self.guard:
                    self.guard.close()
                raise
            self.previous = None
            if self.guard:
                try:
                    self.guard.send_bytes(b"ok")
                except OSError:
                    pass
                self.guard.close()
                self.guard = None

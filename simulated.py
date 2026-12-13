"""Simulated train controllers, for the tests and the pictures of the screens. Each sends what the real one does, with
the numbers of github.com/MarcRiera/ddgo-pnp-controller."""
from __future__ import annotations

import mascon


def guid(vid: int, pid: int, crc: int = 0) -> str:
    return (b"\x03\x00" + crc.to_bytes(2, "little") + vid.to_bytes(2, "little") + b"\0\0"
            + pid.to_bytes(2, "little") + b"\0" * 6).hex()


class FakeJoy:
    """A joystick as pygame gives one."""

    def __init__(self, iid=1, name="Joystick", vid=0x1234, pid=0x5678, axes=2, buttons=8, hats=0, crc=0):
        self.iid, self.name, self.guid = iid, name, guid(vid, pid, crc)
        self.axes, self.buttons, self.hats = [0.0] * axes, [False] * buttons, [(0, 0)] * hats

    def get_instance_id(self): return self.iid
    def get_name(self): return self.name
    def get_guid(self): return self.guid
    def get_numaxes(self): return len(self.axes)
    def get_numbuttons(self): return len(self.buttons)
    def get_numhats(self): return len(self.hats)
    def get_axis(self, i): return self.axes[i]
    def get_button(self, i): return self.buttons[i]
    def get_hat(self, i): return self.hats[i]

    def byte(self, axis: int, value: int):
        """An axis as the controller's byte, through SDL's 16 bits."""
        self.axes[axis] = (value * 257 - 32768) / 32768

    def press(self, *buttons: int, down: bool = True):
        for b in buttons:
            self.buttons[b] = down

    def release(self):
        self.buttons = [False] * len(self.buttons)
        self.hats = [(0, 0)] * len(self.hats)


class Zuiki(FakeJoy):
    def set(self, power=0, brake=0):
        self.byte(1, mascon.ZUIKI_BRAKE[brake] if brake else mascon.ZUIKI_POWER[power])
        self.buttons[6] = brake == mascon.EMERGENCY  # ZL goes with emergency


class Dgoc(FakeJoy):
    def set(self, power=0, brake=0):
        self.byte(0, 0xFF if brake is None else mascon.DGOC_BRAKE[brake])
        self.byte(1, 0xFF if power is None else mascon.DGOC_POWER[power])


class Generic(FakeJoy):
    def set(self, power=0, brake=0):
        self.byte(0, mascon.GENERIC_BRAKE[brake])
        self.byte(1, mascon.GENERIC_POWER[power])


class Console(FakeJoy):
    def set(self, power=0, brake=0):
        p = next(k for k, v in mascon.POWER_BITS.items() if v == power)
        b = next(k for k, v in mascon.BRAKE_BITS.items() if v == brake)
        for i in range(10, 17):
            self.buttons[i] = False
        self.press(*(9 + i for i in b), *(13 + i for i in p))


def zuiki(iid=1, pid=0x00C1, vid=0x0F0D):
    js = Zuiki(iid, "One Handle MasCon for Nintendo Switch", vid, pid, axes=4, buttons=14, hats=1)
    js.byte(0, 128), js.byte(2, 128), js.byte(3, 128)
    js.set()
    return js


def dgoc44u(iid=1):
    js = Dgoc(iid, "電車でGO! コントローラ USB版", 0x0AE4, 0x0003, axes=2, buttons=6)
    js.set()
    return js


def generic(iid=1):
    js = Generic(iid, "Densha de Go! Plug & Play (Generic Train Controller mode)", 0x1209, 0xD500, axes=2, buttons=10)
    js.set()
    return js


def console(iid=1, kind="PS1", crc=0):
    js = Console(iid, f"Densha de Go! Plug & Play ({kind} Two Handle mode)", 0x1209, 0xD500, axes=2, buttons=17, crc=crc)
    js.set()
    if kind == "PS1":  # its pad is held up and down, so games know it isn't an ordinary one
        js.press(4, 5)
    return js

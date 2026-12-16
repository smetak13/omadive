import fcntl
import os
import struct
import time

UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_RELBIT = 0x40045566
UI_DEV_SETUP = 0x405C5503
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502

EV_SYN = 0x00
EV_KEY = 0x01
EV_REL = 0x02
SYN_REPORT = 0
REL_X = 0x00
REL_Y = 0x01
REL_HWHEEL = 0x06
REL_WHEEL = 0x08
BUS_USB = 0x03

BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}
WHEEL = {"up": (REL_WHEEL, 1), "down": (REL_WHEEL, -1), "left": (REL_HWHEEL, -1), "right": (REL_HWHEEL, 1)}
NO_ACCESS = (
    "Omadive has no access to the virtual mouse (/dev/uinput), so it cannot click, drag or scroll. "
    "Omadive has already shown the user how to allow it. Do the task without the mouse if the keyboard can, otherwise stop."
)


class PointerUnavailable(Exception):
    pass


class VirtualPointer:
    def __init__(self, path="/dev/uinput"):
        self.path = path
        self.fd = None

    def _open(self):
        try:
            self.fd = os.open(self.path, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as error:
            raise PointerUnavailable(NO_ACCESS) from error
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
        for code in BUTTONS.values():
            fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_REL)
        for code in (REL_X, REL_Y, REL_WHEEL, REL_HWHEEL):
            fcntl.ioctl(self.fd, UI_SET_RELBIT, code)
        setup = struct.pack("HHHH80sI", BUS_USB, 0x1209, 0x0D1E, 1, b"Omadive virtual pointer", 0)
        fcntl.ioctl(self.fd, UI_DEV_SETUP, setup)
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        time.sleep(0.3)

    def _emit(self, event_type, code, value):
        if self.fd is None:
            self._open()
        now = time.time()
        seconds = int(now)
        os.write(self.fd, struct.pack("llHHi", seconds, int((now - seconds) * 1_000_000), event_type, code, value))

    def _sync(self):
        self._emit(EV_SYN, SYN_REPORT, 0)

    def press(self, button):
        self._emit(EV_KEY, BUTTONS[button], 1)
        self._sync()

    def release(self, button):
        self._emit(EV_KEY, BUTTONS[button], 0)
        self._sync()

    def click(self, button):
        self.press(button)
        time.sleep(0.03)
        self.release(button)

    def scroll(self, direction, amount):
        axis, step = WHEEL[direction]
        for _ in range(amount):
            self._emit(EV_REL, axis, step)
            self._sync()
            time.sleep(0.02)

    def close(self):
        if self.fd is None:
            return
        fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        os.close(self.fd)

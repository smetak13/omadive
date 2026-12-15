import json
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass

MODIFIERS = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "shift": "shift",
    "alt": "alt",
    "altgr": "altgr",
    "super": "logo",
    "meta": "logo",
    "win": "logo",
    "cmd": "logo",
    "logo": "logo",
}

KEY_ALIASES = {
    "enter": "Return",
    "return": "Return",
    "esc": "Escape",
    "escape": "Escape",
    "tab": "Tab",
    "backspace": "BackSpace",
    "delete": "Delete",
    "del": "Delete",
    "space": "space",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "home": "Home",
    "end": "End",
    "pageup": "Page_Up",
    "pagedown": "Page_Down",
    "insert": "Insert",
}

FIRST_LOOK_SECONDS = 0.25
SETTLE_POLL_SECONDS = 0.2
SETTLE_LIMIT_SECONDS = 1.5


def wtype_args_for_keys(combo):
    parts = [part.strip() for part in combo.split("+") if part.strip()]
    if not parts:
        raise ValueError("empty key combination")
    *modifier_names, key = parts
    modifiers = []
    for name in modifier_names:
        if name.lower() not in MODIFIERS:
            raise ValueError(f"unknown modifier: {name}")
        modifiers.append(MODIFIERS[name.lower()])
    keysym = KEY_ALIASES.get(key.lower(), key)
    if re.fullmatch(r"[fF]\d{1,2}", keysym):
        keysym = keysym.upper()
    args = []
    for modifier in modifiers:
        args += ["-M", modifier]
    args += ["-k", keysym]
    for modifier in reversed(modifiers):
        args += ["-m", modifier]
    return args


def focused_monitor(monitors):
    for monitor in monitors:
        if monitor.get("focused"):
            return monitor
    return monitors[0]


@dataclass(frozen=True)
class Frame:
    monitor_name: str
    origin_x: int
    origin_y: int
    image_width: int
    image_height: int
    grim_scale: float

    @classmethod
    def for_monitor(cls, monitor, max_width):
        logical_width = monitor["width"] / monitor["scale"]
        logical_height = monitor["height"] / monitor["scale"]
        if monitor.get("transform", 0) % 2 == 1:
            logical_width, logical_height = logical_height, logical_width
        grim_scale = min(1.0, max_width / logical_width)
        return cls(
            monitor_name=monitor["name"],
            origin_x=monitor["x"],
            origin_y=monitor["y"],
            image_width=round(logical_width * grim_scale),
            image_height=round(logical_height * grim_scale),
            grim_scale=grim_scale,
        )

    def to_global(self, x, y):
        if not (0 <= x < self.image_width and 0 <= y < self.image_height):
            raise ValueError(f"point ({x}, {y}) is outside the {self.image_width}x{self.image_height} screenshot")
        return (
            self.origin_x + round(x / self.grim_scale),
            self.origin_y + round(y / self.grim_scale),
        )


def hyprctl_json(*args):
    output = subprocess.run(["hyprctl", "-j", *args], capture_output=True, text=True, check=True).stdout
    return json.loads(output)


def lua_string(value):
    level = 0
    while "]" + "=" * level + "]" in value:
        level += 1
    return "[" + "=" * level + "[" + value + "]" + "=" * level + "]"


def hyprctl_dispatch(expression):
    result = subprocess.run(["hyprctl", "dispatch", expression], capture_output=True, text=True)
    if result.returncode != 0 or result.stdout.strip() not in ("ok", ""):
        raise RuntimeError((result.stdout + result.stderr).strip())


DRAG_STEPS = 12


class Desktop:
    def __init__(self, pointer, max_width=1280):
        self.pointer = pointer
        self.max_width = max_width
        self.frame = None

    def screenshot(self):
        self.frame = Frame.for_monitor(focused_monitor(hyprctl_json("monitors")), self.max_width)
        image = subprocess.run(
            ["grim", "-o", self.frame.monitor_name, "-s", f"{self.frame.grim_scale:.4f}", "-t", "jpeg", "-q", "70", "-"],
            capture_output=True,
            check=True,
        ).stdout
        return self.frame, image

    def settled_screenshot(self):
        time.sleep(FIRST_LOOK_SECONDS)
        deadline = time.monotonic() + SETTLE_LIMIT_SECONDS
        frame, image = self.screenshot()
        while time.monotonic() < deadline:
            time.sleep(SETTLE_POLL_SECONDS)
            frame, latest = self.screenshot()
            if latest == image:
                break
            image = latest
        return frame, image

    def _global_point(self, x, y):
        if self.frame is None:
            raise ValueError("take a screenshot first, coordinates refer to the latest screenshot")
        return self.frame.to_global(x, y)

    def move(self, x, y):
        gx, gy = self._global_point(x, y)
        hyprctl_dispatch(f"hl.dsp.cursor.move({{x={gx},y={gy}}})")
        time.sleep(0.05)

    def click(self, x, y, button="left", count=1):
        self.move(x, y)
        for _ in range(count):
            self.pointer.click(button)
            time.sleep(0.08)

    def drag(self, x, y, to_x, to_y):
        self.move(x, y)
        self.pointer.press("left")
        time.sleep(0.1)
        for step in range(1, DRAG_STEPS + 1):
            self.move(x + (to_x - x) * step / DRAG_STEPS, y + (to_y - y) * step / DRAG_STEPS)
        time.sleep(0.1)
        self.pointer.release("left")

    def scroll(self, x, y, direction, amount):
        self.move(x, y)
        self.pointer.scroll(direction, amount)

    def type_text(self, text):
        subprocess.run(["wtype", "--", text], check=True)

    def press_keys(self, combo):
        subprocess.run(["wtype", *wtype_args_for_keys(combo)], check=True)

    def launch(self, command):
        hyprctl_dispatch(f"hl.dsp.exec_cmd({lua_string(command)})")

    def focus_window(self, address):
        if not re.fullmatch(r"0x[0-9a-fA-F]+", address):
            raise ValueError(f"not a window address: {address}")
        hyprctl_dispatch(f'hl.dsp.focus({{window="address:{address}"}})')

    def list_windows(self):
        windows = []
        for client in hyprctl_json("clients"):
            if not client.get("mapped", True):
                continue
            windows.append({
                "address": client["address"],
                "class": client.get("class", ""),
                "title": client.get("title", ""),
                "workspace": client.get("workspace", {}).get("name", ""),
                "focused": client.get("focusHistoryID") == 0,
            })
        return windows

    def run_command(self, command, timeout=60):
        with tempfile.TemporaryFile() as output:
            process = subprocess.Popen(["bash", "-lc", command], stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                return f"timed out after {timeout}s"
            output.seek(0)
            text = output.read().decode(errors="replace")[-8000:]
        return f"exit code {code}\n{text}"

import json
import os
import re
import subprocess
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from daemon.files import STATE_DIR
from daemon.sandbox import sandbox_argv
from daemon.setup import OCR_CODES
from daemon.vision import change_ratio, tile, video_keyframes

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

FIRST_LOOK_SECONDS = 0.15
SETTLE_POLL_SECONDS = 0.1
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

    def to_monitor(self, x, y, width=0, height=0):
        self.to_global(x, y)
        return tuple(round(value / self.grim_scale) for value in (x, y, width, height))

    def region_to_global(self, x, y, width, height):
        left, top = self.to_global(x, y)
        if width <= 0 or height <= 0 or x + width > self.image_width or y + height > self.image_height:
            raise ValueError(f"region {width}x{height} at ({x}, {y}) does not fit the {self.image_width}x{self.image_height} screenshot")
        return left, top, round(width / self.grim_scale), round(height / self.grim_scale)

    def to_global(self, x, y):
        if not (0 <= x < self.image_width and 0 <= y < self.image_height):
            raise ValueError(f"point ({x}, {y}) is outside the {self.image_width}x{self.image_height} screenshot")
        return (
            self.origin_x + round(x / self.grim_scale),
            self.origin_y + round(y / self.grim_scale),
        )


def ignore_box(area, monitor, capture, scale):
    name, origin_x, origin_y = monitor
    if area.get("monitor") != name:
        return None
    left = origin_x + area["x"] - capture[0]
    top = origin_y + area["y"] - capture[1]
    return (round(left * scale), round(top * scale), round((left + area["width"]) * scale), round((top + area["height"]) * scale))


WEB_APP_CLASS = re.compile(r"^(?:brave|chrome|chromium)-(.+?)__")
APP_SPELLINGS = {"whatsapp": "WhatsApp", "youtube": "YouTube", "github": "GitHub", "chatgpt": "ChatGPT", "linkedin": "LinkedIn"}


def app_name(window_class):
    web_app = WEB_APP_CLASS.match(window_class)
    if web_app:
        domain = web_app.group(1).split(".")
        word = domain[-2] if len(domain) > 1 else domain[0]
    else:
        word = window_class.split(".")[-1].removesuffix("-browser")
    return APP_SPELLINGS.get(word.lower(), word[:1].upper() + word[1:])


def focused_app():
    try:
        return app_name(hyprctl_json("activewindow").get("class", ""))
    except (OSError, subprocess.CalledProcessError, ValueError):
        return ""


ACCESSIBILITY_HELPER = Path(__file__).with_name("accessibility.py")
UI_ELEMENT_GONE = "That element is not from a find_ui in the focused window; call find_ui again."
INACCESSIBLE_APPS = STATE_DIR / "no-accessibility.json"


CERTAIN_MISSES = 3
CERTAIN_MISS_SPAN_SECONDS = 60
RECHECK_AFTER_SECONDS = 7 * 24 * 3600


def read_accessibility_misses():
    try:
        return json.loads(INACCESSIBLE_APPS.read_text())
    except FileNotFoundError:
        return {}


def write_accessibility_misses(misses):
    INACCESSIBLE_APPS.parent.mkdir(parents=True, exist_ok=True)
    INACCESSIBLE_APPS.write_text(json.dumps(misses, indent=1))


def surely_inaccessible(record):
    return record["count"] >= CERTAIN_MISSES and record["last"] - record["first"] >= CERTAIN_MISS_SPAN_SECONDS


def accessibility(*args):
    output = subprocess.run(["/usr/bin/python3", "-I", str(ACCESSIBILITY_HELPER), *args], capture_output=True, text=True, timeout=20, check=True).stdout
    reply = json.loads(output)
    if isinstance(reply, dict) and "error" in reply:
        raise ValueError(reply["error"])
    return reply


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


WORKSPACES_PER_MONITOR = 10


def check_address(address):
    if not re.fullmatch(r"0x[0-9a-fA-F]+", address):
        raise ValueError(f"not a window address: {address}")


def workspace_label(workspace):
    if workspace.get("id", 0) <= 0:
        return workspace.get("name", "")
    return str((workspace["id"] - 1) % WORKSPACES_PER_MONITOR + 1)


def describe_windows(clients, monitors, workspaces):
    monitor_names = {monitor["id"]: monitor["name"] for monitor in monitors}
    workspace_monitors = {workspace["name"]: workspace["monitor"] for workspace in workspaces}
    windows = []
    for client in clients:
        if not client.get("mapped", True):
            continue
        windows.append({
            "address": client["address"],
            "class": client.get("class", ""),
            "title": client.get("title", ""),
            "monitor": workspace_monitors.get(client.get("workspace", {}).get("name"), monitor_names.get(client.get("monitor"), "")),
            "workspace": workspace_label(client.get("workspace", {})),
            "focused": client.get("focusHistoryID") == 0,
        })
    return {
        "monitors": [{"name": m["name"], "description": m.get("description", ""), "focused": bool(m.get("focused"))} for m in monitors],
        "windows": windows,
    }


def check_workspace_number(number):
    if not 1 <= number <= WORKSPACES_PER_MONITOR:
        raise ValueError(f"workspace must be 1-{WORKSPACES_PER_MONITOR}, got {number}")


def move_window_expression(address, number, monitor):
    check_address(address)
    check_workspace_number(number)
    target = f"hl.get_monitor({lua_string(monitor)})" if monitor else "hl.get_active_monitor()"
    return (
        f"hl.dsp.window.move({{ workspace = tostring(o.workspaces.workspace_id({target}, {number})), "
        f'follow = false, window = "address:{address}" }})'
    )


def close_window_expression(address):
    check_address(address)
    return f'hl.dsp.window.close({{ window = "address:{address}" }})'


def show_workspace_expression(number, monitor):
    check_workspace_number(number)
    return f"o.workspaces.focus({number}, {lua_string(monitor)})" if monitor else f"o.workspaces.focus({number})"


DRAG_STEPS = 12


def orb_area(path=None):
    if path is None:
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if not runtime:
            return {}
        path = Path(runtime) / "omadive" / "orb.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def orb_monitor(path=None):
    return orb_area(path).get("monitor") or None

COMPARE_SCALE = 0.25
OCR_SCALE = 2
CHANGE_POLL_SECONDS = 0.2
TEXT_POLL_SECONDS = 1.0
CHANGE_THRESHOLD = 0.002
FILMSTRIP_FPS = 4
FILMSTRIP_SCALE = 0.27
FILMSTRIP_COLUMNS = 4


def _normalized(text):
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return " ".join("".join(character for character in decomposed if not unicodedata.combining(character)).split())


def text_matches(needle, haystack):
    return _normalized(needle) in _normalized(haystack)


def ocr_languages(language, installed):
    selected = OCR_CODES[language]
    return "eng" if selected == "eng" or selected not in installed else f"eng+{selected}"


class Desktop:
    def __init__(self, pointer, max_width=1280, ocr_language="eng", proxy=None):
        self.pointer = pointer
        self.proxy = proxy
        self.ocr_language = ocr_language
        self.max_width = max_width
        self.frame = None
        self.ui_names = {}
        self.ui_window = ""
        self.idle_waits = 0

    def screenshot(self):
        self.frame = Frame.for_monitor(focused_monitor(hyprctl_json("monitors")), self.max_width)
        image = subprocess.run(
            ["grim", "-o", self.frame.monitor_name, "-s", f"{self.frame.grim_scale:.4f}", "-t", "jpeg", "-q", "70", "-"],
            capture_output=True,
            check=True,
        ).stdout
        return self.frame, image

    def settled_screenshot(self):
        self.settle()
        return self.screenshot()

    def settle(self):
        time.sleep(FIRST_LOOK_SECONDS)
        target, origin = self._capture_args(None)
        ignore = self._orb_ignore_box(origin)
        deadline = time.monotonic() + SETTLE_LIMIT_SECONDS
        previous = self._grab(target, COMPARE_SCALE, "ppm")
        while time.monotonic() < deadline:
            time.sleep(SETTLE_POLL_SECONDS)
            latest = self._grab(target, COMPARE_SCALE, "ppm")
            if change_ratio(previous, latest, ignore) <= CHANGE_THRESHOLD:
                break
            previous = latest

    def ensure_frame(self):
        if self.frame is None:
            self.frame = Frame.for_monitor(focused_monitor(hyprctl_json("monitors")), self.max_width)
        return self.frame

    def _global_point(self, x, y):
        return self.ensure_frame().to_global(x, y)

    def move(self, x, y):
        gx, gy = self._global_point(x, y)
        hyprctl_dispatch(f"hl.dsp.cursor.move({{x={gx},y={gy}}})")
        time.sleep(0.05)

    def click(self, x, y, button="left", count=1):
        self.move(x, y)
        for _ in range(count):
            self.pointer.click(button)
            time.sleep(0.08)

    def _capture_args(self, region):
        if self.frame is None:
            self.screenshot()
        if region is None:
            monitor = hyprctl_json("monitors")
            current = next(m for m in monitor if m["name"] == self.frame.monitor_name)
            return ["-o", self.frame.monitor_name], (current["x"], current["y"])
        left, top, width, height = self.frame.region_to_global(region["x"], region["y"], region["width"], region["height"])
        return ["-g", f"{left},{top} {width}x{height}"], (left, top)

    def _grab(self, target, scale, kind):
        return subprocess.run(["grim", *target, "-s", str(scale), "-t", kind, "-"], capture_output=True, check=True).stdout

    def _orb_ignore_box(self, origin):
        area = orb_area()
        if not area:
            return None
        monitor = next(m for m in hyprctl_json("monitors") if m["name"] == self.frame.monitor_name)
        return ignore_box(area, (monitor["name"], monitor["x"], monitor["y"]), origin, COMPARE_SCALE)

    def read_text(self, region=None):
        target, _ = self._capture_args(region)
        image = self._grab(target, OCR_SCALE, "png")
        return subprocess.run(["tesseract", "stdin", "stdout", "--psm", "11", "-l", self.ocr_language], input=image, capture_output=True, check=True).stdout.decode(errors="replace")

    def wait_for_change(self, region=None, text=None, timeout=30):
        started = time.monotonic()
        deadline = started + timeout
        if text:
            while time.monotonic() < deadline:
                if text_matches(text, self.read_text(region)):
                    return f"'{text}' appeared after {time.monotonic() - started:.1f} s."
                time.sleep(TEXT_POLL_SECONDS)
            return f"'{text}' did not appear within {timeout} s."
        target, origin = self._capture_args(region)
        ignore = self._orb_ignore_box(origin)
        baseline = self._grab(target, COMPARE_SCALE, "ppm")
        while time.monotonic() < deadline:
            time.sleep(CHANGE_POLL_SECONDS)
            if change_ratio(baseline, self._grab(target, COMPARE_SCALE, "ppm"), ignore) > CHANGE_THRESHOLD:
                return f"The screen changed after {time.monotonic() - started:.1f} s."
        return f"Nothing changed within {timeout} s."

    def filmstrip(self, seconds):
        target, _ = self._capture_args(None)
        interval = 1 / FILMSTRIP_FPS
        with tempfile.TemporaryDirectory() as directory:
            frames = []
            started = time.monotonic()
            for index in range(round(seconds * FILMSTRIP_FPS)):
                time.sleep(max(0, started + index * interval - time.monotonic()))
                path = Path(directory) / f"{index:02d}.jpg"
                path.write_bytes(self._grab(target, FILMSTRIP_SCALE, "jpeg"))
                frames.append((f"{time.monotonic() - started:.2f} s", path))
            return tile(frames, FILMSTRIP_COLUMNS)

    def video_keyframes(self, source, start=0, end=None):
        with tempfile.TemporaryDirectory() as directory:
            return video_keyframes(source, Path(directory), start, end)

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

    def find_ui(self, query):
        window = hyprctl_json("activewindow")
        app = window.get("class", "")
        misses = read_accessibility_misses()
        now = time.time()
        if app in misses and surely_inaccessible(misses[app]) and now - misses[app]["last"] < RECHECK_AFTER_SECONDS:
            return []
        reply = accessibility("find", str(window.get("pid", 0)), query)
        if reply["accessible"]:
            if misses.pop(app, None) is not None:
                write_accessibility_misses(misses)
        else:
            record = misses.setdefault(app, {"count": 0, "first": now})
            record.update(count=record["count"] + 1, last=now)
            write_accessibility_misses(misses)
        if window.get("address") != self.ui_window:
            self.ui_names, self.ui_window = {}, window.get("address")
        self.ui_names.update((element["id"], element["name"]) for element in reply["elements"])
        return reply["elements"]

    def invoke_ui(self, element, value=None):
        if element not in self.ui_names or hyprctl_json("activewindow").get("address") != self.ui_window:
            raise ValueError(UI_ELEMENT_GONE)
        accessibility("invoke", element, self.ui_names[element], *([] if value is None else [value]))

    def window_layout(self):
        addresses = tuple(sorted(client["address"] for client in hyprctl_json("clients")))
        return addresses, hyprctl_json("activewindow").get("address", "")

    def type_text(self, text, replace=False):
        select_all = wtype_args_for_keys("ctrl+a") if replace else []
        subprocess.run(["wtype", *select_all, "--", text], check=True)

    def press_keys(self, combo):
        subprocess.run(["wtype", *wtype_args_for_keys(combo)], check=True)

    def launch(self, command):
        hyprctl_dispatch(f"hl.dsp.exec_cmd({lua_string(command)})")

    def focus_window(self, address):
        check_address(address)
        hyprctl_dispatch(f'hl.dsp.focus({{window="address:{address}"}})')

    def list_windows(self):
        return describe_windows(hyprctl_json("clients"), hyprctl_json("monitors"), hyprctl_json("workspaces"))

    def move_window(self, address, workspace, monitor=None):
        hyprctl_dispatch(move_window_expression(address, workspace, monitor or orb_monitor()))

    def close_window(self, address):
        hyprctl_dispatch(close_window_expression(address))

    def show_workspace(self, workspace, monitor=None):
        hyprctl_dispatch(show_workspace_expression(workspace, monitor or orb_monitor()))

    def run_command(self, command, timeout=60, sandboxed=False):
        return self.run_argv(sandbox_argv(command, self.proxy) if sandboxed else ["bash", "-lc", command], timeout)

    @staticmethod
    def run_argv(argv, timeout=60):
        with tempfile.TemporaryFile() as output:
            process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                return f"timed out after {timeout}s"
            output.seek(0)
            text = output.read().decode(errors="replace")[-8000:]
        return f"exit code {code}\n{text}"

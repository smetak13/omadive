import base64
import json
import os
import re
import shlex
import sys
from pathlib import Path
from urllib.parse import urlsplit

from daemon.apps import installed_app_lines
from daemon.files import edit_file, path_risk, read_file, read_risk, write_file
from daemon.pointer import PointerUnavailable
from daemon.safety import command_risk, desktop_argv
from daemon.sandbox import available as sandbox_available

SERVER_INFO = {"name": "omadive-desktop", "version": "0.1.0"}

POINT = {
    "x": {"type": "integer", "description": "X in pixels of the latest screenshot"},
    "y": {"type": "integer", "description": "Y in pixels of the latest screenshot"},
}


def schema(properties=None, required=()):
    return {"type": "object", "properties": properties or {}, "required": list(required), "additionalProperties": False}


REPLACE = {"type": "boolean", "description": "Replace the field's current content, e.g. a prefilled file name"}


TOOLS = [
    {
        "name": "screenshot",
        "description": "Capture the focused monitor. Coordinates for click and scroll refer to the latest screenshot.",
        "inputSchema": schema(),
    },
    {
        "name": "click",
        "description": "Click at a point of the latest screenshot. Returns a new screenshot after the screen settles.",
        "inputSchema": schema({
            **POINT,
            "button": {"type": "string", "enum": ["left", "right", "middle"]},
            "count": {"type": "integer", "minimum": 1, "maximum": 3, "description": "2 for a double click"},
        }, ["x", "y"]),
    },
    {
        "name": "drag",
        "description": "Press the left button at one point of the latest screenshot, move to another and release: for sliders, moving items, selecting a range or a timeline. Returns a new screenshot.",
        "inputSchema": schema({**POINT, "to_x": {"type": "integer"}, "to_y": {"type": "integer"}}, ["x", "y", "to_x", "to_y"]),
    },
    {
        "name": "scroll",
        "description": "Scroll at a point of the latest screenshot. Returns a new screenshot.",
        "inputSchema": schema({
            **POINT,
            "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
            "amount": {"type": "integer", "minimum": 1, "maximum": 20},
        }, ["x", "y", "direction"]),
    },
    {
        "name": "do_actions",
        "description": "Do several clicks, drags, scrolls, typing and key presses in a row, waiting for the screen to settle between them, and return one screenshot at the end. All coordinates refer to the latest screenshot, so use it when you already know every step from what you see, e.g. several moves in a game or filling a form.",
        "inputSchema": schema({
            "steps": {
                "type": "array",
                "minItems": 1,
                "maxItems": 10,
                "items": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["click", "drag", "scroll", "type_text", "press_keys"]},
                        **POINT,
                        "to_x": {"type": "integer"},
                        "to_y": {"type": "integer"},
                        "button": {"type": "string", "enum": ["left", "right", "middle"]},
                        "count": {"type": "integer", "minimum": 1, "maximum": 3},
                        "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                        "amount": {"type": "integer", "minimum": 1, "maximum": 20},
                        "text": {"type": "string"},
                        "replace": REPLACE,
                        "keys": {"type": "string"},
                    },
                    "required": ["action"],
                },
            },
        }, ["steps"]),
    },
    {
        "name": "draw_on_screen",
        "description": "Draw boxes, points and short labels over the screen, aligned with the latest screenshot, to show the user where something is or what parts of an app do. A mark with width and height is a box with its top-left corner at x, y; without them it is a point. The drawing stays until the user speaks or you act on the screen; an empty list clears it.",
        "inputSchema": schema({
            "marks": {
                "type": "array",
                "maxItems": 20,
                "items": {
                    "type": "object",
                    "properties": {
                        **POINT,
                        "width": {"type": "integer", "minimum": 1},
                        "height": {"type": "integer", "minimum": 1},
                        "label": {"type": "string", "description": "A few words, or a step number"},
                    },
                    "required": ["x", "y"],
                },
            },
        }, ["marks"]),
    },
    {
        "name": "type_text",
        "description": "Type text into the focused window. Returns a new screenshot.",
        "inputSchema": schema({"text": {"type": "string"}, "replace": REPLACE}, ["text"]),
    },
    {
        "name": "find_ui",
        "description": "Find menu items, buttons and fields of the focused app by name, also inside closed menus.",
        "inputSchema": schema({"query": {"type": "string"}}, ["query"]),
    },
    {
        "name": "invoke_ui",
        "description": "Use an element from find_ui: click it, or set a field to value. Returns a new screenshot.",
        "inputSchema": schema({"id": {"type": "string"}, "value": {"type": "string"}}, ["id"]),
    },
    {
        "name": "press_keys",
        "description": "Press a key combination such as 'ctrl+l', 'Return', 'super+space', 'alt+Tab'. Returns a new screenshot.",
        "inputSchema": schema({"keys": {"type": "string"}}, ["keys"]),
    },
    {
        "name": "launch_app",
        "description": "Start a GUI application detached from Omadive, e.g. 'gtk-launch org.gnome.Nautilus' or 'nautilus ~/Downloads'. gtk-launch with a catalog ID and omarchy-launch-browser with one URL start at once; any other command waits for the user's spoken approval. Returns a new screenshot.",
        "inputSchema": schema({"command": {"type": "string"}}, ["command"]),
    },
    {
        "name": "list_apps",
        "description": "List the installed apps: name, launch id in brackets, what it does. Start one with `gtk-launch <id>` through run_command.",
        "inputSchema": schema(),
    },
    {
        "name": "list_windows",
        "description": "List the monitors (name, make and model, focused) and the open windows with their address, class, title, monitor and workspace. Workspaces are numbered 1-10 on each monitor, as the user sees them in the bar.",
        "inputSchema": schema(),
    },
    {
        "name": "move_window",
        "description": "Move a window to workspace 1-10 of a monitor, numbered as the user sees it in the bar. monitor is a name from list_windows; leave it out for the monitor Omadive's orb is on. The view stays where it is. Returns a new screenshot.",
        "inputSchema": schema({"address": {"type": "string"}, "workspace": {"type": "integer"}, "monitor": {"type": "string"}}, ["address", "workspace"]),
    },
    {
        "name": "close_window",
        "description": "Close a window by the address from list_windows, as Super + W would: the app may still ask to save. Returns a new screenshot.",
        "inputSchema": schema({"address": {"type": "string"}}, ["address"]),
    },
    {
        "name": "show_workspace",
        "description": "Switch a monitor to its workspace 1-10, numbered as the user sees it in the bar. monitor is a name from list_windows; leave it out for the monitor Omadive's orb is on. Returns a new screenshot.",
        "inputSchema": schema({"workspace": {"type": "integer"}, "monitor": {"type": "string"}}, ["workspace"]),
    },
    {
        "name": "focus_window",
        "description": "Focus a window by the address from list_windows. Returns a new screenshot.",
        "inputSchema": schema({"address": {"type": "string"}}, ["address"]),
    },
    {
        "name": "run_command",
        "description": "Run a bash command and return its exit code and output; it is stopped after 60 s. For anything longer (rendering, converting, downloading, building) set background: you get a job id at once and are told when it finishes. Commands run in a sandbox: user folders and your working folder are writable, the rest is read-only or hidden, /tmp is private, there is no desktop session, and http(s) works for websites the user has approved (asked the first time). gtk-launch with a catalog ID, omarchy-launch-browser with one URL and hyprctl clients/monitors/activewindow run on the desktop. Set outside_sandbox only for what the sandbox blocks (sudo, installing, the desktop, ssh or git push keys, files elsewhere); the user is asked first.",
        "inputSchema": schema({
            "command": {"type": "string"},
            "background": {"type": "boolean"},
            "outside_sandbox": {"type": "boolean"},
            "label": {"type": "string", "description": "For background jobs: a few words in the user's language about what it does, shown next to the orb while it runs"},
        }, ["command"]),
    },
    {
        "name": "wait_for_change",
        "description": "Wait without spending model calls until the screen (or a region of the latest screenshot) changes, or until some text appears on it. Use instead of repeated screenshots while a page loads, an export runs or a dialog is expected. Returns what happened and a fresh screenshot.",
        "inputSchema": schema({
            "region": schema({"x": {"type": "integer"}, "y": {"type": "integer"}, "width": {"type": "integer"}, "height": {"type": "integer"}}, ["x", "y", "width", "height"]),
            "text": {"type": "string", "description": "Wait until this text is visible; case and accents are ignored"},
            "timeout": {"type": "integer", "minimum": 1, "maximum": 120, "description": "Seconds, default 30"},
        }),
    },
    {
        "name": "watch_screen",
        "description": "Record the screen for a few seconds and return the frames tiled into one timestamped image, 4 per second. Use to see motion: animations, transitions, playing video, whether something actually happened.",
        "inputSchema": schema({"seconds": {"type": "number", "minimum": 0.5, "maximum": 4}}, ["seconds"]),
    },
    {
        "name": "video_keyframes",
        "description": "Look through a video file or URL (YouTube and others via yt-dlp): returns timestamped grids of scene changes and regular samples, at most 24 frames. Use start and end (seconds) to look closer at a part. Then seek the player to the time you found.",
        "inputSchema": schema({"source": {"type": "string"}, "start": {"type": "number", "minimum": 0}, "end": {"type": "number", "minimum": 0}}, ["source"]),
    },
    {
        "name": "job_status",
        "description": "Show whether a background job is still running, with the end of its output.",
        "inputSchema": schema({"id": {"type": "integer"}}, ["id"]),
    },
    {
        "name": "read_file",
        "description": "Read a text file with numbered lines, up to 400 lines from offset.",
        "inputSchema": schema({"path": {"type": "string"}, "offset": {"type": "integer", "minimum": 1}, "limit": {"type": "integer", "minimum": 1}}, ["path"]),
    },
    {
        "name": "write_file",
        "description": "Create or overwrite a text file with the given content, creating folders as needed. Prefer it to shell redirection for writing code, documents and slides.",
        "inputSchema": schema({"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    },
    {
        "name": "edit_file",
        "description": "Replace a piece of text that occurs exactly once in a file. Read the file first and copy the text exactly.",
        "inputSchema": schema({"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}}, ["path", "old_text", "new_text"]),
    },
    {
        "name": "use_more_effort",
        "description": "Call this first, before anything else, when the request is complex: many steps, building a document, presentation or program, editing media. Then stop; the task continues at once with more thinking.",
        "inputSchema": schema(),
    },
    {
        "name": "ask_user",
        "description": "Show a short question next to the orb and wait for the user's spoken answer. Use only when you cannot continue without the user.",
        "inputSchema": schema({"question": {"type": "string"}}, ["question"]),
    },
    {
        "name": "tell_user",
        "description": "Show a short message next to the orb without waiting. Use only for an answer the user asked for or a problem you cannot solve.",
        "inputSchema": schema({"message": {"type": "string"}}, ["message"]),
    },
    {
        "name": "request_confirmation",
        "description": "Ask the user to confirm an action by voice before you do it: spending money, sending or posting anything, deleting data, changing accounts or settings. Returns whether they approved.",
        "inputSchema": schema({"action": {"type": "string", "description": "What exactly you will do, in one short sentence"}}, ["action"]),
    },
    {
        "name": "remember",
        "description": "Save a short note about how the user works, kept across sessions: which app they use for what, preferred websites, folders, tools. Never personal data, contacts, addresses, numbers or secrets.",
        "inputSchema": schema({
            "note": {"type": "string", "description": "e.g. 'Email app: Omamail'"},
            "script": {"type": "string", "description": "For an effect, conversion or command the user wants to reuse: the exact working command or script, saved to a file the note points to"},
        }, ["note"]),
    },
    {
        "name": "forget",
        "description": "Remove remembered notes that contain the given text, when they are outdated or the user asks.",
        "inputSchema": schema({"text": {"type": "string"}}, ["text"]),
    },
    {
        "name": "close_omadive",
        "description": "Close Omadive itself (the orb), when the user asks you to quit, close or turn yourself off.",
        "inputSchema": schema(),
    },
]


def text(value):
    return {"type": "text", "text": value}


def image(jpeg):
    return {"type": "image", "data": base64.b64encode(jpeg).decode("ascii"), "mimeType": "image/jpeg"}


UI_NOT_FOUND = "Nothing matching in the focused app's menus, buttons and fields. Use the screenshot instead."


def ui_line(element):
    line = f"[{element['id']}] {element['role']} \"{element['name']}\" in {element['place']}"
    if "value" in element:
        line += f", value {element['value']}"
    if not element["enabled"]:
        line += " (disabled)"
    return line


def screenshot_content(capture):
    frame, jpeg = capture
    return [text(f"Screenshot {frame.image_width}x{frame.image_height} of {frame.monitor_name}."), image(jpeg)]


def confirmed(hub, action, **details):
    answer = hub.request({"op": "confirm", "action": action, **details})
    return answer.get("approved") is True, answer.get("reply", "")


def guarded(hub, command, run, risk=None):
    risk = risk or command_risk(command)
    if risk:
        approved, reply = confirmed(hub, f"{risk[0].upper()}{risk[1:]}: {command}", risk=risk, command=command)
    else:
        approved, reply = confirmed(hub, command)
    if not approved:
        return [text(f"Not run: the user did not approve. They said: {reply!r}")]
    return run()


MAX_SLEEP_SECONDS = 2
SLEEP = re.compile(r"\bsleep\s+(\d+(?:\.\d+)?)")
SLEEP_REFUSED = (
    f"Not run: sleeping longer than {MAX_SLEEP_SECONDS} s is not allowed. To wait for the screen, call wait_for_change "
    "(with text or a region when you know what to expect); for long work, run it with background and end your turn."
)


def sleeps_too_long(command):
    return any(float(seconds) > MAX_SLEEP_SECONDS for seconds in SLEEP.findall(command))


SANDBOX_HINT = (
    "\n(This ran in Omadive's sandbox: only the user folders (Documents, Downloads, Music, Pictures, Videos, Desktop) "
    "and your working folder are writable, hidden files and private keys are protected, /tmp is private, the environment is minimal, "
    "only http(s) through the approval proxy reaches the internet "
    "and there is no access to the desktop session. If the sandbox caused the failure, "
    "run it again with outside_sandbox: true; the user is asked first.)"
)


WINDOWS_CHANGED = "Stopped after step {done} of {total}: a window opened, closed or took focus. Plan the remaining steps from this screenshot."


IDLE_WAIT_LIMIT = 2
LOOKING_TOOLS = ("wait_for_change", "screenshot", "watch_screen")
WAITED_ENOUGH = (
    "Not run: nothing changed in your last two waits and nothing is running. "
    "Act on the screen (e.g. confirm an open dialog with OK) or tell the user."
)


def nothing_happened(wait_outcome):
    return " within " in wait_outcome


STEP_ACTIONS = ("click", "drag", "scroll", "type_text", "press_keys")


def act(desktop, name, arguments):
    if name == "drag":
        desktop.drag(arguments["x"], arguments["y"], arguments["to_x"], arguments["to_y"])
    elif name == "click":
        desktop.click(arguments["x"], arguments["y"], arguments.get("button", "left"), arguments.get("count", 1))
    elif name == "scroll":
        desktop.scroll(arguments["x"], arguments["y"], arguments["direction"], arguments.get("amount", 3))
    elif name == "type_text":
        desktop.type_text(arguments["text"], arguments.get("replace", False))
    elif name == "press_keys":
        desktop.press_keys(arguments["keys"])


class HubJobs:
    def __init__(self, hub):
        self.hub = hub

    def start(self, command, label="", sandboxed=False):
        return self.hub.request({"op": "start_job", "command": command, "label": label, "sandboxed": sandboxed})["id"]

    def status(self, job_id):
        return self.hub.request({"op": "job_status", "id": job_id})["status"]


def refused_website(hub, argv):
    if Path(argv[0]).name != "omarchy-launch-browser":
        return None
    host = urlsplit(argv[1]).hostname
    if host and hub.request({"op": "approve_host", "host": host}).get("approved") is True:
        return None
    return [text(f"Not opened: the user did not approve the website {host}.")]


def run_command(desktop, hub, jobs, memory, arguments):
    command = arguments["command"]
    background = arguments.get("background")
    if not background and sleeps_too_long(command):
        return [text(SLEEP_REFUSED)]
    if not background:
        argv = desktop_argv(command, memory.path.parent / "apps.md")
        if argv:
            return refused_website(hub, argv) or [text(desktop.run_argv(argv))]
    sandboxed = sandbox_available() and not arguments.get("outside_sandbox")
    risk = command_risk(command)

    def run():
        if background:
            job_id = jobs.start(command, arguments.get("label", ""), sandboxed=sandboxed)
            return [text(f"Started job {job_id}. You will be told when it finishes.")]
        output = desktop.run_command(command, sandboxed=sandboxed)
        if sandboxed and not output.startswith("exit code 0\n"):
            output += SANDBOX_HINT
        return [text(output)]
    return guarded(hub, command, run, risk) if risk or not sandboxed else run()


def call_tool(desktop, hub, memory, jobs, name, arguments):
    if name not in LOOKING_TOOLS:
        desktop.idle_waits = 0
    if name == "screenshot":
        return screenshot_content(desktop.screenshot())
    if name == "ask_user":
        reply = hub.request({"op": "ask", "question": arguments["question"]}).get("reply", "")
        return [text(f"The user answered: {reply!r}" if reply else "The user did not answer.")]
    if name == "tell_user":
        hub.request({"op": "tell", "message": arguments["message"]})
        return [text("Shown to the user.")]
    if name == "request_confirmation":
        approved, reply = confirmed(hub, arguments["action"])
        return [text(f"{'The user approved' if approved else 'The user did not approve'}. They said: {reply!r}")]
    if name == "list_apps":
        return [text("\n".join(installed_app_lines(memory.path.parent / "apps.md")))]
    if name == "remember":
        memory.remember(arguments["note"], arguments.get("script", ""))
        return [text("Remembered.")]
    if name == "forget":
        return [text(f"Forgot {memory.forget(arguments['text'])} note(s).")]
    if name == "close_omadive":
        hub.request({"op": "quit"})
        return [text("Omadive is closing.")]
    if name == "draw_on_screen":
        frame = desktop.ensure_frame()
        marks = []
        for mark in arguments["marks"]:
            x, y, width, height = frame.to_monitor(mark["x"], mark["y"], mark.get("width", 0), mark.get("height", 0))
            marks.append({"x": x, "y": y, "width": width, "height": height, "label": mark.get("label", "")})
        hub.request({"op": "draw", "monitor": frame.monitor_name, "marks": marks})
        return [text(f"Drew {len(marks)} mark(s) on {frame.monitor_name}." if marks else "Cleared the drawing.")]
    if name == "list_windows":
        return [text(json.dumps(desktop.list_windows(), ensure_ascii=False))]
    if name == "find_ui":
        elements = desktop.find_ui(arguments["query"])
        return [text("\n".join(ui_line(element) for element in elements) if elements else UI_NOT_FOUND)]
    if name == "run_command":
        return run_command(desktop, hub, jobs, memory, arguments)
    if name == "job_status":
        return [text(jobs.status(arguments["id"]))]
    if name == "read_file":
        def read():
            return [text(read_file(arguments["path"], arguments.get("offset", 1), arguments.get("limit", 400)))]
        risk = read_risk(arguments["path"])
        return guarded(hub, f"read {arguments['path']}", read, risk) if risk else read()
    if name == "write_file":
        def write():
            write_file(arguments["path"], arguments["content"])
            return [text("Written.")]
        risk = path_risk(arguments["path"])
        return guarded(hub, f"write {arguments['path']}", write, risk) if risk else write()
    if name == "edit_file":
        def edit():
            edit_file(arguments["path"], arguments["old_text"], arguments["new_text"])
            return [text("Edited.")]
        risk = path_risk(arguments["path"])
        return guarded(hub, f"edit {arguments['path']}", edit, risk) if risk else edit()
    if name == "wait_for_change":
        if desktop.idle_waits >= IDLE_WAIT_LIMIT:
            return [text(WAITED_ENOUGH)]
        outcome = desktop.wait_for_change(arguments.get("region"), arguments.get("text"), arguments.get("timeout", 30))
        desktop.idle_waits = desktop.idle_waits + 1 if nothing_happened(outcome) else 0
        return [text(outcome), *screenshot_content(desktop.screenshot())]
    if name == "watch_screen":
        strip = desktop.filmstrip(arguments["seconds"])
        return [text("Frames left to right, top to bottom, labelled with seconds since the start."), image(strip)]
    if name == "video_keyframes":
        grids = desktop.video_keyframes(arguments["source"], arguments.get("start", 0), arguments.get("end"))
        return [text(f"{len(grids)} grid(s) of frames labelled with their time in the video (m:ss)."), *[image(grid) for grid in grids]]
    if name == "use_more_effort":
        hub.request({"op": "escalate"})
        return [text("Stop now without another tool call.")]
    if name == "launch_app":
        argv = desktop_argv(arguments["command"], memory.path.parent / "apps.md")
        def launch():
            desktop.launch(shlex.join(argv) if argv else arguments["command"])
            return screenshot_content(desktop.settled_screenshot())
        if not argv:
            return guarded(hub, arguments["command"], launch)
        return refused_website(hub, argv) or launch()
    if name == "do_actions":
        steps = arguments["steps"]
        layout = desktop.window_layout()
        for index, step in enumerate(steps):
            if index:
                desktop.settle()
                if desktop.window_layout() != layout:
                    return [text(WINDOWS_CHANGED.format(done=index, total=len(steps))), *screenshot_content(desktop.settled_screenshot())]
            if step.get("action") not in STEP_ACTIONS:
                raise ValueError(f"unknown step action: {step.get('action')}")
            act(desktop, step["action"], step)
        return screenshot_content(desktop.settled_screenshot())
    if name in STEP_ACTIONS:
        act(desktop, name, arguments)
    elif name == "invoke_ui":
        desktop.invoke_ui(arguments["id"], arguments.get("value"))
    elif name == "focus_window":
        desktop.focus_window(arguments["address"])
    elif name == "move_window":
        desktop.move_window(arguments["address"], arguments["workspace"], arguments.get("monitor"))
    elif name == "close_window":
        desktop.close_window(arguments["address"])
    elif name == "show_workspace":
        desktop.show_workspace(arguments["workspace"], arguments.get("monitor"))
    else:
        raise ValueError(f"unknown tool: {name}")
    return screenshot_content(desktop.settled_screenshot())


def with_user_messages(hub, content):
    messages = hub.request({"op": "inbox"}).get("messages", [])
    if not messages:
        return content
    spoken = " / ".join(messages)
    return [text(f"While you were working the user said: {spoken!r}. Take it into account now; it may change or replace the task."), *content]


def handle_message(desktop, hub, memory, jobs, message):
    method = message.get("method")
    if "id" not in message:
        return None
    if method == "initialize":
        result = {
            "protocolVersion": message.get("params", {}).get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = message.get("params", {})
        try:
            result = {"content": with_user_messages(hub, call_tool(desktop, hub, memory, jobs, params.get("name"), params.get("arguments") or {}))}
        except Exception as error:
            if isinstance(error, PointerUnavailable):
                hub.request({"op": "pointer_unavailable"})
            result = {"content": [text(f"{type(error).__name__}: {error}")], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": message["id"], "result": result}


def main():
    from daemon.desktop import Desktop, ocr_languages
    from daemon.hub import HubClient
    from daemon.memory import Memory
    from daemon.pointer import VirtualPointer
    from daemon.proxy import SOCKET_NAME
    from daemon.setup import installed_ocr_codes, read_config

    hub_path = os.environ.get("OMADIVE_HUB", "")
    proxy = str(Path(hub_path).parent / SOCKET_NAME) if hub_path else None
    desktop = Desktop(VirtualPointer(), ocr_language=ocr_languages(read_config().get("language", "en"), installed_ocr_codes()), proxy=proxy)
    hub = HubClient(hub_path)
    memory = Memory(Path(__file__).resolve().parent.parent / "memory" / "workflow.md")
    jobs = HubJobs(hub)
    for line in sys.stdin:
        if not line.strip():
            continue
        response = handle_message(desktop, hub, memory, jobs, json.loads(line))
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()

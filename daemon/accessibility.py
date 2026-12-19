import json
import sys

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi

MENU_ROLES = {"menu", "menu item", "check menu item", "radio menu item"}
FIELD_ROLES = {"spin button", "slider", "text", "entry", "password text"}
CONTROL_ROLES = {"push button", "button", "toggle button", "check box", "radio button", "combo box", "page tab", "link", "list item"}
WINDOW_ROLES = {"dialog", "frame", "window", "file chooser"}
SKIPPED_ROLES = {"table cell"}
MAX_RESULTS = 15
WINDOW_CHANGED = "The window changed; call find_ui again."


def application(pid):
    desktop = Atspi.get_desktop(0)
    for index in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(index)
        if app is not None and app.get_process_id() == pid:
            return app
    return None


def active_window(app):
    for index in range(app.get_child_count()):
        window = app.get_child_at_index(index)
        if window is not None and window.get_state_set().contains(Atspi.StateType.ACTIVE):
            return index, window
    return None, None


def normalized(name):
    return name.replace("_", "").replace("...", "").replace("…", "").strip().lower()


def label_of(node):
    name = node.get_name() or ""
    if name:
        return name
    for relation in node.get_relation_set() or []:
        if relation.get_relation_type() == Atspi.RelationType.LABELLED_BY and relation.get_n_targets():
            return (relation.get_target(0).get_name() or "").rstrip(":")
    return ""


def current_value(node, role):
    if role in ("spin button", "slider") and node.get_value_iface() is not None:
        return f"{node.get_current_value():g}"
    return None


def collect(node, path, menus, window, query, found):
    role = node.get_role_name()
    if role in SKIPPED_ROLES:
        return 0
    name = label_of(node)
    states = node.get_state_set()
    in_menu = role in MENU_ROLES
    wanted = in_menu or role in FIELD_ROLES or role in CONTROL_ROLES
    if wanted and name and query in normalized(name) and (in_menu or states.contains(Atspi.StateType.SHOWING)):
        element = {
            "id": ".".join(map(str, path)),
            "role": role,
            "name": name,
            "place": " › ".join(menus) if in_menu and menus else window,
            "enabled": states.contains(Atspi.StateType.SENSITIVE),
        }
        value = current_value(node, role)
        if value is not None:
            element["value"] = value
        found.append(element)
    if role == "menu" and name:
        menus = [*menus, name]
    if role in WINDOW_ROLES and name:
        window = name
    controls = int(wanted and bool(name))
    for index in range(node.get_child_count()):
        child = node.get_child_at_index(index)
        if child is not None:
            controls += collect(child, [*path, index], menus, window, query, found)
    return controls


def rank(element, query):
    name = normalized(element["name"])
    return (name != query, not name.startswith(query), not element["enabled"])


def find(pid, query):
    app = application(int(pid))
    index, window = (None, None) if app is None else active_window(app)
    if window is None:
        return {"elements": [], "accessible": False}
    found = []
    controls = collect(window, [index], [], app.get_name() or "", normalized(query), found)
    found.sort(key=lambda element: rank(element, normalized(query)))
    for element in found:
        element["id"] = f"{pid}:{element['id']}"
    return {"elements": found[:MAX_RESULTS], "accessible": controls > 0}


def resolve(element_id):
    pid, _, path = element_id.partition(":")
    app = application(int(pid))
    window_index, node = (None, None) if app is None else active_window(app)
    indexes = [int(part) for part in path.split(".") if part]
    if not indexes or indexes[0] != window_index:
        return None
    for index in indexes[1:]:
        if node is None or index >= node.get_child_count():
            return None
        node = node.get_child_at_index(index)
    return node


def invoke(element_id, name, value=None):
    node = resolve(element_id)
    if node is None or (name and label_of(node) != name):
        return {"error": WINDOW_CHANGED}
    if value is not None:
        if node.get_value_iface() is not None:
            node.set_current_value(float(value))
        elif node.get_editable_text_iface() is not None:
            node.set_text_contents(value)
        else:
            return {"error": "This element takes no value."}
        return {}
    actions = node.get_action_iface()
    if actions is None or actions.get_n_actions() == 0:
        return {"error": "This element cannot be used this way; click it on the screenshot."}
    actions.do_action(0)
    return {}


def main(argv):
    command, *args = argv
    reply = find(*args) if command == "find" else invoke(*args)
    print(json.dumps(reply, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])

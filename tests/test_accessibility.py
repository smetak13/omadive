import importlib
import sys
import types
import unittest
from unittest import mock


class FakeStates:
    def __init__(self, states):
        self.states = states

    def contains(self, state):
        return state in self.states


class FakeNode:
    def __init__(self, role, name="", text=None, children=(), pid=41, active=False):
        self.role = role
        self.name = name
        self.text = text
        self.children = list(children)
        self.pid = pid
        self.active = active
        self.actions = []

    def get_role_name(self):
        return self.role

    def get_name(self):
        return self.name

    def get_relation_set(self):
        return []

    def get_state_set(self):
        return FakeStates({"showing", "sensitive", *(["active"] if self.active else [])})

    def get_child_count(self):
        return len(self.children)

    def get_child_at_index(self, index):
        return self.children[index]

    def get_process_id(self):
        return self.pid

    def get_value_iface(self):
        return None

    def get_text_iface(self):
        return self if self.text is not None else None

    def get_action_iface(self):
        return self

    def get_n_actions(self):
        return 1

    def do_action(self, index):
        self.actions.append(index)


def fake_gi(desktop):
    atspi = types.SimpleNamespace(
        get_desktop=lambda index: desktop,
        StateType=types.SimpleNamespace(SHOWING="showing", SENSITIVE="sensitive", ACTIVE="active"),
        RelationType=types.SimpleNamespace(LABELLED_BY="labelled-by"),
        Text=types.SimpleNamespace(get_text=lambda node, start, end: node.text),
    )
    gi = types.ModuleType("gi")
    gi.require_version = lambda name, version: None
    repository = types.ModuleType("gi.repository")
    repository.Atspi = atspi
    gi.repository = repository
    return {"gi": gi, "gi.repository": repository}


def helper(*windows):
    desktop = FakeNode("desktop frame", children=[FakeNode("application", "app", children=list(windows))])
    with mock.patch.dict(sys.modules, fake_gi(desktop)):
        sys.modules.pop("daemon.accessibility", None)
        return importlib.import_module("daemon.accessibility")


class FindTest(unittest.TestCase):
    def test_find_leaves_out_the_contents_of_text_fields(self):
        fields = [FakeNode("text", "User name", text="simon"), FakeNode("password text", "Password", text="hunter2")]

        elements = helper(FakeNode("frame", "Login", children=fields, active=True)).find("41", "")["elements"]

        self.assertEqual([element.get("value") for element in elements], [None, None])

    def test_find_lists_only_controls_of_the_active_window_of_the_app(self):
        background = FakeNode("frame", "Mail", children=[FakeNode("push button", "Send")])
        focused = FakeNode("frame", "Notes", children=[FakeNode("push button", "Save")], active=True)

        elements = helper(background, focused).find("41", "")["elements"]

        self.assertEqual([(element["id"], element["name"]) for element in elements], [("41:1.0", "Save")])


class InvokeTest(unittest.TestCase):
    def test_invoke_uses_an_element_of_the_active_window(self):
        save = FakeNode("push button", "Save")
        accessibility = helper(FakeNode("frame", "Mail"), FakeNode("frame", "Notes", children=[save], active=True))

        reply = accessibility.invoke("41:1.0", "Save")

        self.assertEqual((reply, save.actions), ({}, [0]))

    def test_invoke_refuses_an_element_of_another_window_of_the_same_app(self):
        send = FakeNode("push button", "Send")
        accessibility = helper(FakeNode("frame", "Mail", children=[send]), FakeNode("frame", "Notes", active=True))

        reply = accessibility.invoke("41:0.0", "Send")

        self.assertEqual((reply, send.actions), ({"error": accessibility.WINDOW_CHANGED}, []))


if __name__ == "__main__":
    unittest.main()

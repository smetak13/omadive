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
    def __init__(self, role, name="", text=None, children=(), pid=41):
        self.role = role
        self.name = name
        self.text = text
        self.children = list(children)
        self.pid = pid

    def get_role_name(self):
        return self.role

    def get_name(self):
        return self.name

    def get_relation_set(self):
        return []

    def get_state_set(self):
        return FakeStates({"showing", "sensitive"})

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


def fake_gi(desktop):
    atspi = types.SimpleNamespace(
        get_desktop=lambda index: desktop,
        StateType=types.SimpleNamespace(SHOWING="showing", SENSITIVE="sensitive"),
        RelationType=types.SimpleNamespace(LABELLED_BY="labelled-by"),
        Text=types.SimpleNamespace(get_text=lambda node, start, end: node.text),
    )
    gi = types.ModuleType("gi")
    gi.require_version = lambda name, version: None
    repository = types.ModuleType("gi.repository")
    repository.Atspi = atspi
    gi.repository = repository
    return {"gi": gi, "gi.repository": repository}


class FindTest(unittest.TestCase):
    def find(self, *fields):
        app = FakeNode("application", "Login", children=[FakeNode("frame", "Login", children=list(fields))])
        desktop = FakeNode("desktop frame", children=[app])
        with mock.patch.dict(sys.modules, fake_gi(desktop)):
            sys.modules.pop("daemon.accessibility", None)
            accessibility = importlib.import_module("daemon.accessibility")
            return accessibility.find("41", "")["elements"]

    def test_find_leaves_out_the_contents_of_text_fields(self):
        elements = self.find(FakeNode("text", "User name", text="simon"), FakeNode("password text", "Password", text="hunter2"))

        self.assertEqual([element.get("value") for element in elements], [None, None])


if __name__ == "__main__":
    unittest.main()

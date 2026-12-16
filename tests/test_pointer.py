import tempfile
import unittest
from pathlib import Path

from daemon.pointer import PointerUnavailable, VirtualPointer


class VirtualPointerTest(unittest.TestCase):
    def test_creating_it_without_access_to_the_device_does_not_fail(self):
        VirtualPointer(path="/nonexistent/uinput")

    def test_clicking_without_access_raises_pointer_unavailable(self):
        pointer = VirtualPointer(path="/nonexistent/uinput")

        with self.assertRaises(PointerUnavailable):
            pointer.click("left")


if __name__ == "__main__":
    unittest.main()

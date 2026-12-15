import time
import unittest

from daemon.desktop import Desktop, Frame, focused_monitor, ignore_box, lua_string, ocr_languages, text_matches, wtype_args_for_keys


class WtypeArgsForKeysTest(unittest.TestCase):
    def test_single_key_is_pressed(self):
        args = wtype_args_for_keys("Return")

        self.assertEqual(args, ["-k", "Return"])

    def test_modifiers_wrap_the_key(self):
        args = wtype_args_for_keys("ctrl+shift+t")

        self.assertEqual(args, ["-M", "ctrl", "-M", "shift", "-k", "t", "-m", "shift", "-m", "ctrl"])

    def test_common_aliases_become_keysyms(self):
        args = wtype_args_for_keys("super+enter")

        self.assertEqual(args, ["-M", "logo", "-k", "Return", "-m", "logo"])

    def test_unknown_modifier_is_rejected(self):
        with self.assertRaises(ValueError):
            wtype_args_for_keys("hyper+a")


class FocusedMonitorTest(unittest.TestCase):
    def test_picks_the_focused_monitor(self):
        monitors = [
            {"name": "DP-1", "x": 0, "y": 0, "width": 2560, "height": 1440, "scale": 1, "focused": False, "transform": 0},
            {"name": "eDP-2", "x": 2560, "y": 0, "width": 2880, "height": 1800, "scale": 2, "focused": True, "transform": 0},
        ]

        monitor = focused_monitor(monitors)

        self.assertEqual(monitor["name"], "eDP-2")


class FrameTest(unittest.TestCase):
    def setUp(self):
        self.monitor = {"name": "eDP-2", "x": 2560, "y": 100, "width": 2880, "height": 1800, "scale": 2, "transform": 0}

    def test_logical_size_fits_without_downscaling(self):
        frame = Frame.for_monitor(self.monitor, max_width=1600)

        self.assertEqual((frame.image_width, frame.image_height, frame.grim_scale), (1440, 900, 1.0))

    def test_wide_monitor_is_downscaled_to_max_width(self):
        wide = {"name": "DP-1", "x": 0, "y": 0, "width": 3840, "height": 2160, "scale": 1, "transform": 0}

        frame = Frame.for_monitor(wide, max_width=1280)

        self.assertEqual((frame.image_width, frame.image_height), (1280, 720))

    def test_image_point_maps_to_global_layout_point(self):
        wide = {"name": "DP-1", "x": 1440, "y": 0, "width": 3840, "height": 2160, "scale": 1, "transform": 0}
        frame = Frame.for_monitor(wide, max_width=1280)

        point = frame.to_global(640, 360)

        self.assertEqual(point, (1440 + 1920, 1080))

    def test_point_outside_the_image_is_rejected(self):
        frame = Frame.for_monitor(self.monitor, max_width=1600)

        with self.assertRaises(ValueError):
            frame.to_global(1500, 10)

    def test_rotated_monitor_swaps_logical_size(self):
        rotated = dict(self.monitor, transform=1)

        frame = Frame.for_monitor(rotated, max_width=1600)

        self.assertEqual((frame.image_width, frame.image_height), (900, 1440))



class LuaStringTest(unittest.TestCase):
    def test_plain_text_uses_simple_long_brackets(self):
        self.assertEqual(lua_string("firefox --new-window"), "[[firefox --new-window]]")

    def test_text_containing_closing_brackets_gets_a_higher_level(self):
        self.assertEqual(lua_string("echo ]] done"), "[=[echo ]] done]=]")


class RunCommandTest(unittest.TestCase):
    def test_background_children_do_not_keep_the_command_waiting(self):
        started = time.monotonic()

        output = Desktop(pointer=None).run_command("(sleep 5 &) ; echo hi", timeout=4)

        self.assertLess(time.monotonic() - started, 2)
        self.assertIn("hi", output)


class RegionTest(unittest.TestCase):
    def test_region_maps_to_global_logical_geometry(self):
        frame = Frame("eDP-2", 100, 0, 720, 450, 0.5)

        self.assertEqual(frame.region_to_global(10, 20, 100, 50), (120, 40, 200, 100))

    def test_region_must_fit_the_screenshot(self):
        frame = Frame("eDP-2", 0, 0, 720, 450, 0.5)

        with self.assertRaises(ValueError):
            frame.region_to_global(700, 0, 100, 50)


class IgnoreBoxTest(unittest.TestCase):
    def test_orb_area_is_mapped_into_the_captured_frame(self):
        area = {"monitor": "eDP-2", "x": 1300, "y": 700, "width": 100, "height": 80}

        box = ignore_box(area, monitor=("eDP-2", 0, 0), capture=(1000, 600), scale=0.25)

        self.assertEqual(box, (75, 25, 100, 45))

    def test_orb_on_another_monitor_is_not_ignored(self):
        area = {"monitor": "HDMI-1", "x": 0, "y": 0, "width": 100, "height": 80}

        self.assertIsNone(ignore_box(area, monitor=("eDP-2", 0, 0), capture=(0, 0), scale=0.25))


class TextMatchesTest(unittest.TestCase):
    def test_ignores_case_spacing_and_accents(self):
        self.assertTrue(text_matches("Uloženo", "Soubor byl\nULOZENO do složky"))

    def test_missing_text_does_not_match(self):
        self.assertFalse(text_matches("Export done", "Exporting 40%"))


class OcrLanguagesTest(unittest.TestCase):
    def test_adds_the_selected_language_when_its_data_is_installed(self):
        self.assertEqual(ocr_languages("cs", installed={"eng", "ces"}), "eng+ces")

    def test_falls_back_to_english_without_the_data(self):
        self.assertEqual(ocr_languages("cs", installed={"eng"}), "eng")

    def test_english_is_read_once(self):
        self.assertEqual(ocr_languages("en", installed={"eng"}), "eng")


if __name__ == "__main__":
    unittest.main()

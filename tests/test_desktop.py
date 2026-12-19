import itertools
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from daemon.desktop import (
    app_name,
    Desktop, Frame, close_window_expression, describe_windows, orb_monitor, focused_monitor, ignore_box, lua_string, move_window_expression, ocr_languages,
    show_workspace_expression, text_matches, wtype_args_for_keys,
)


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


class TypeTextTest(unittest.TestCase):
    def test_replace_selects_and_types_in_one_wtype_call(self):
        desktop = Desktop(pointer=mock.Mock())

        with mock.patch("daemon.desktop.subprocess.run") as run:
            desktop.type_text("demo-edited.jpg", replace=True)

        run.assert_called_once_with(["wtype", "-M", "ctrl", "-k", "a", "-m", "ctrl", "--", "demo-edited.jpg"], check=True)


class AppNameTest(unittest.TestCase):
    def test_a_window_class_becomes_a_short_app_name(self):
        cases = [
            ("firefox", "Firefox"),
            ("brave-browser", "Brave"),
            ("com.mitchellh.ghostty", "Ghostty"),
            ("org.gnome.Nautilus", "Nautilus"),
            ("brave-web.whatsapp.com__-Default", "WhatsApp"),
            ("chrome-youtube.com__-Default", "YouTube"),
            ("", ""),
        ]
        for window_class, name in cases:
            self.assertEqual(app_name(window_class), name, window_class)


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


MONITORS = [
    {"id": 0, "name": "eDP-2", "description": "Samsung Display Corp. 0x4188", "focused": False},
    {"id": 1, "name": "HDMI-A-1", "description": "Dell Inc. DELL U2422H D9V2G83", "focused": True},
]


def client(address, workspace_id, monitor_id, workspace_name=None):
    return {
        "address": address, "class": "brave-browser", "title": "Tab", "mapped": True, "focusHistoryID": 3, "monitor": monitor_id,
        "workspace": {"id": workspace_id, "name": workspace_name or str(workspace_id)},
    }


class DescribeWindowsTest(unittest.TestCase):
    def test_lists_monitors_with_their_descriptions(self):
        result = describe_windows([], MONITORS, [])

        self.assertEqual(result["monitors"], [
            {"name": "eDP-2", "description": "Samsung Display Corp. 0x4188", "focused": False},
            {"name": "HDMI-A-1", "description": "Dell Inc. DELL U2422H D9V2G83", "focused": True},
        ])

    def test_workspace_is_numbered_per_monitor(self):
        result = describe_windows([client("0x1", 12, 1)], MONITORS, [{"id": 12, "name": "12", "monitor": "HDMI-A-1"}])

        self.assertEqual(result["windows"][0]["monitor"], "HDMI-A-1")
        self.assertEqual(result["windows"][0]["workspace"], "2")

    def test_special_workspace_keeps_its_name(self):
        result = describe_windows([client("0x1", -98, 1, "special:qconsole")], MONITORS, [])

        self.assertEqual(result["windows"][0]["workspace"], "special:qconsole")


    def test_monitor_comes_from_where_the_workspace_is(self):
        workspaces = [{"id": 3, "name": "3", "monitor": "HDMI-A-1"}]

        result = describe_windows([client("0x1", 3, 0)], MONITORS, workspaces)

        self.assertEqual(result["windows"][0]["monitor"], "HDMI-A-1")


class WorkspaceExpressionTest(unittest.TestCase):
    def test_move_targets_the_number_on_the_named_monitor(self):
        expression = move_window_expression("0xabc", 1, "HDMI-A-1")

        self.assertEqual(
            expression,
            'hl.dsp.window.move({ workspace = tostring(o.workspaces.workspace_id(hl.get_monitor([[HDMI-A-1]]), 1)), '
            'follow = false, window = "address:0xabc" })',
        )

    def test_move_without_a_monitor_uses_the_focused_one(self):
        self.assertIn("o.workspaces.workspace_id(hl.get_active_monitor(), 3)", move_window_expression("0xabc", 3, None))

    def test_move_rejects_a_number_outside_one_to_ten(self):
        with self.assertRaises(ValueError):
            move_window_expression("0xabc", 11, None)

    def test_move_rejects_a_malformed_address(self):
        with self.assertRaises(ValueError):
            move_window_expression("abc", 1, None)

    def test_close_targets_one_window_like_super_w(self):
        self.assertEqual(close_window_expression("0xabc"), 'hl.dsp.window.close({ window = "address:0xabc" })')

    def test_close_rejects_a_malformed_address(self):
        with self.assertRaises(ValueError):
            close_window_expression("0xabc }) os.execute(")

    def test_show_uses_omarchys_per_monitor_focus(self):
        self.assertEqual(show_workspace_expression(4, "eDP-2"), "o.workspaces.focus(4, [[eDP-2]])")
        self.assertEqual(show_workspace_expression(4, None), "o.workspaces.focus(4)")


class OrbMonitorTest(unittest.TestCase):
    def test_without_a_runtime_directory_the_orb_ignores_shared_files(self):
        with mock.patch.dict("os.environ", XDG_RUNTIME_DIR=""), mock.patch.object(Path, "read_text", return_value='{"monitor":"other"}'):
            monitor = orb_monitor()

        self.assertIsNone(monitor)

    def test_reads_the_monitor_the_orb_is_on(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "orb.json"
            path.write_text('{"monitor": "HDMI-A-1", "x": 1, "y": 2, "width": 3, "height": 4}')

            self.assertEqual(orb_monitor(path), "HDMI-A-1")

    def test_no_orb_means_no_monitor(self):
        self.assertIsNone(orb_monitor(Path("/nonexistent/orb.json")))

    def test_workspace_without_a_monitor_goes_to_the_orbs_monitor(self):
        desktop = Desktop(pointer=None)

        with mock.patch("daemon.desktop.orb_monitor", return_value="HDMI-A-1"), mock.patch("daemon.desktop.hyprctl_dispatch") as dispatch:
            desktop.show_workspace(1)

        dispatch.assert_called_once_with("o.workspaces.focus(1, [[HDMI-A-1]])")


class RunCommandTest(unittest.TestCase):
    def test_background_children_do_not_keep_the_command_waiting(self):
        started = time.monotonic()

        output = Desktop(pointer=None).run_command("(sleep 5 &) ; echo hi", timeout=4)

        self.assertLess(time.monotonic() - started, 2)
        self.assertIn("hi", output)


def ppm(width, height, pixels):
    return f"P6\n{width} {height}\n255\n".encode() + bytes(pixels)


class SettledScreenshotTest(unittest.TestCase):
    def test_the_spinning_orb_does_not_keep_the_screen_from_settling(self):
        desktop = Desktop(pointer=None)
        frames = itertools.count()
        orb_pixels = itertools.count()
        desktop.screenshot = lambda: (None, f"jpeg {next(frames)}".encode())
        desktop._capture_args = lambda region: (["-o", "eDP-2"], (0, 0))
        desktop._orb_ignore_box = lambda origin: (0, 0, 1, 1)
        desktop._grab = lambda target, scale, kind: ppm(2, 1, [next(orb_pixels) % 256] * 3 + [0, 0, 0])
        started = time.monotonic()

        with mock.patch("daemon.desktop.time.sleep"):
            desktop.settled_screenshot()

        self.assertLess(time.monotonic() - started, 0.5)


class FreshSessionClickTest(unittest.TestCase):
    def test_a_click_without_an_earlier_screenshot_uses_the_focused_monitor(self):
        monitors = [{"name": "HDMI-A-1", "x": 2880, "y": 0, "width": 1920, "height": 1080, "scale": 1, "focused": True, "transform": 0}]
        desktop = Desktop(pointer=mock.Mock())

        with mock.patch("daemon.desktop.hyprctl_json", return_value=monitors), \
                mock.patch("daemon.desktop.hyprctl_dispatch") as dispatch, \
                mock.patch("daemon.desktop.time.sleep"):
            desktop.click(640, 360)

        dispatch.assert_called_once_with("hl.dsp.cursor.move({x=3840,y=540})")


class WindowLayoutTest(unittest.TestCase):
    def test_layout_ignores_the_order_hyprland_lists_windows_in(self):
        replies = {"clients": [{"address": "0xb"}, {"address": "0xa"}], "activewindow": {"address": "0xb"}}
        desktop = Desktop(pointer=mock.Mock())

        with mock.patch("daemon.desktop.hyprctl_json", side_effect=lambda name: replies[name]):
            layout = desktop.window_layout()

        self.assertEqual(layout, (("0xa", "0xb"), "0xb"))


WEEK = 7 * 24 * 3600


class AccessibilityTest(unittest.TestCase):
    def helper_reply(self, payload):
        return mock.Mock(stdout=json.dumps(payload))

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.inaccessible = Path(self.directory.name) / "no-accessibility.json"
        patcher = mock.patch("daemon.desktop.INACCESSIBLE_APPS", self.inaccessible)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.directory.cleanup)

    def test_find_ui_asks_the_helper_about_the_focused_app(self):
        elements = [{"id": "41:0.6.9", "role": "menu item", "name": "Levels...", "place": "Colors", "enabled": True}]
        desktop = Desktop(pointer=mock.Mock())

        with mock.patch("daemon.desktop.hyprctl_json", return_value={"pid": 41, "class": "gimp"}), \
                mock.patch("daemon.desktop.subprocess.run", return_value=self.helper_reply({"elements": elements, "accessible": True})) as run:
            found = desktop.find_ui("levels")

        self.assertEqual(found, elements)
        self.assertEqual(run.call_args.args[0][-3:], ["find", "41", "levels"])

    def find_elements(self, desktop, elements, window=None):
        window = window or {"pid": 41, "class": "gimp", "address": "0xa"}
        with mock.patch("daemon.desktop.hyprctl_json", return_value=window), \
                mock.patch("daemon.desktop.subprocess.run", return_value=self.helper_reply({"elements": elements, "accessible": True})):
            desktop.find_ui("cancel")

    def invoke_in(self, desktop, element, reply, window=None):
        window = window or {"pid": 41, "class": "gimp", "address": "0xa"}
        with mock.patch("daemon.desktop.hyprctl_json", return_value=window), \
                mock.patch("daemon.desktop.subprocess.run", return_value=self.helper_reply(reply)) as run:
            desktop.invoke_ui(element)
        return run

    def test_invoke_ui_tells_the_helper_which_name_it_found_there(self):
        elements = [{"id": "41:1.0.4", "role": "button", "name": "Cancel", "place": "Canvas Size", "enabled": True}]
        desktop = Desktop(pointer=mock.Mock())
        self.find_elements(desktop, elements)

        run = self.invoke_in(desktop, "41:1.0.4", {})

        self.assertEqual(run.call_args.args[0][-3:], ["invoke", "41:1.0.4", "Cancel"])

    def test_invoke_ui_refuses_an_id_that_find_ui_did_not_return(self):
        desktop = Desktop(pointer=mock.Mock())
        self.find_elements(desktop, [{"id": "41:1.0.4", "role": "button", "name": "Cancel", "place": "Canvas Size", "enabled": True}])

        with mock.patch("daemon.desktop.hyprctl_json", return_value={"pid": 41, "class": "gimp", "address": "0xa"}), \
                mock.patch("daemon.desktop.subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "call find_ui again"):
                desktop.invoke_ui("41:1.0.5")

        self.assertFalse(run.called)

    def test_invoke_ui_refuses_an_element_found_in_a_window_that_lost_focus(self):
        desktop = Desktop(pointer=mock.Mock())
        self.find_elements(desktop, [{"id": "41:1.0.4", "role": "button", "name": "Cancel", "place": "Canvas Size", "enabled": True}])

        with self.assertRaisesRegex(ValueError, "call find_ui again"):
            self.invoke_in(desktop, "41:1.0.4", {}, window={"pid": 41, "class": "gimp", "address": "0xb"})

    def test_find_ui_in_another_window_forgets_the_earlier_results(self):
        desktop = Desktop(pointer=mock.Mock())
        self.find_elements(desktop, [{"id": "41:1.0.4", "role": "button", "name": "Cancel", "place": "Canvas Size", "enabled": True}])
        self.find_elements(desktop, [], window={"pid": 52, "class": "brave-browser", "address": "0xb"})

        with self.assertRaisesRegex(ValueError, "call find_ui again"):
            self.invoke_in(desktop, "41:1.0.4", {})

    def find_in(self, desktop, accessible, now):
        reply = self.helper_reply({"elements": [], "accessible": accessible})
        with mock.patch("daemon.desktop.hyprctl_json", return_value={"pid": 41, "class": "brave-browser"}), \
                mock.patch("daemon.desktop.subprocess.run", return_value=reply) as run, \
                mock.patch("daemon.desktop.time.time", return_value=now):
            desktop.find_ui("search")
        return run.called

    def test_find_ui_skips_an_app_that_exposed_nothing_three_times_over_a_minute(self):
        desktop = Desktop(pointer=mock.Mock())
        for now in (0, 30, 60):
            self.find_in(desktop, False, now)

        asked = self.find_in(desktop, False, 61)

        self.assertFalse(asked)

    def test_find_ui_asks_a_skipped_app_again_after_a_week(self):
        desktop = Desktop(pointer=mock.Mock())
        for now in (0, 30, 60):
            self.find_in(desktop, False, now)

        asked = self.find_in(desktop, False, 60 + WEEK)

        self.assertTrue(asked)

    def test_find_ui_skips_for_another_week_after_an_empty_recheck(self):
        desktop = Desktop(pointer=mock.Mock())
        for now in (0, 30, 60, 60 + WEEK):
            self.find_in(desktop, False, now)

        asked = self.find_in(desktop, False, 60 + WEEK + 1)

        self.assertFalse(asked)

    def test_find_ui_keeps_asking_when_the_misses_came_within_a_minute(self):
        desktop = Desktop(pointer=mock.Mock())
        for now in (0, 5, 10):
            self.find_in(desktop, False, now)

        asked = self.find_in(desktop, False, 11)

        self.assertTrue(asked)

    def test_find_ui_forgets_the_misses_once_the_app_exposes_controls(self):
        desktop = Desktop(pointer=mock.Mock())
        for now, accessible in ((0, False), (30, False), (40, True), (60, False)):
            self.find_in(desktop, accessible, now)

        asked = self.find_in(desktop, False, 61)

        self.assertTrue(asked)

    def test_invoke_ui_reports_the_helper_error(self):
        desktop = Desktop(pointer=mock.Mock())
        self.find_elements(desktop, [{"id": "41:0.6.9", "role": "menu item", "name": "Levels...", "place": "Colors", "enabled": True}])

        with self.assertRaisesRegex(ValueError, "call find_ui again"):
            self.invoke_in(desktop, "41:0.6.9", {"error": "The window changed; call find_ui again."})


class ToMonitorTest(unittest.TestCase):
    def test_screenshot_pixels_become_logical_pixels_on_the_monitor(self):
        frame = Frame("eDP-2", 2560, 0, 720, 450, 0.5)

        self.assertEqual(frame.to_monitor(100, 40, 30, 20), (200, 80, 60, 40))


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


class SandboxedCommandTest(unittest.TestCase):
    def test_a_sandboxed_command_reaches_the_network_through_the_proxy(self):
        desktop = Desktop(pointer=None, proxy="/run/user/1000/omadive-x/proxy.sock")

        with mock.patch("daemon.desktop.sandbox_argv", return_value=["true"]) as sandbox:
            desktop.run_command("curl https://example.com", sandboxed=True)

        sandbox.assert_called_once_with("curl https://example.com", "/run/user/1000/omadive-x/proxy.sock")

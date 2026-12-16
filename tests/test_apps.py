import tempfile
import unittest
from pathlib import Path

from daemon.apps import installed_app_lines, launch_ids, update_catalog


def desktop_file(directory, name, body):
    path = Path(directory) / f"{name}.desktop"
    path.write_text("[Desktop Entry]\nType=Application\n" + body)
    return path


class UpdateCatalogTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.apps = Path(self.temp.name) / "applications"
        self.apps.mkdir()
        self.catalog = Path(self.temp.name) / "apps.md"

    def tearDown(self):
        self.temp.cleanup()

    def lines(self):
        return [line for line in self.catalog.read_text().splitlines() if line.startswith("- ")]

    def test_lists_an_app_with_its_purpose(self):
        desktop_file(self.apps, "omamail", "Name=Omamail\nGenericName=Mail Client\nComment=Email client for Omarchy\nExec=omamail %U\n")

        update_catalog(self.catalog, [self.apps])

        self.assertEqual(self.lines(), ["- Omamail [omamail]: Mail Client; Email client for Omarchy"])

    def test_a_web_app_is_described_by_its_address(self):
        desktop_file(self.apps, "Google Maps", "Name=Google Maps\nExec=omarchy-launch-webapp https://maps.google.com\n")

        update_catalog(self.catalog, [self.apps])

        self.assertEqual(self.lines(), ["- Google Maps [Google Maps]: web app https://maps.google.com"])

    def test_hidden_entries_are_left_out(self):
        desktop_file(self.apps, "helper", "Name=Helper\nNoDisplay=true\nExec=helper\n")

        update_catalog(self.catalog, [self.apps])

        self.assertEqual(self.lines(), [])

    def test_existing_lines_are_kept_and_only_new_apps_are_added(self):
        desktop_file(self.apps, "omamail", "Name=Omamail\nExec=omamail\n")
        update_catalog(self.catalog, [self.apps])
        self.catalog.write_text(self.catalog.read_text().replace("- Omamail [omamail]:", "- Omamail [omamail]: the user's email app"))
        desktop_file(self.apps, "gimp", "Name=GIMP\nGenericName=Image Editor\nExec=gimp\n")

        update_catalog(self.catalog, [self.apps])

        self.assertEqual(self.lines(), ["- Omamail [omamail]: the user's email app", "- GIMP [gimp]: Image Editor"])

    def test_uninstalled_apps_are_dropped(self):
        path = desktop_file(self.apps, "gimp", "Name=GIMP\nExec=gimp\n")
        update_catalog(self.catalog, [self.apps])
        path.unlink()

        update_catalog(self.catalog, [self.apps])

        self.assertEqual(self.lines(), [])

    def test_the_first_directory_wins_for_the_same_app(self):
        system = Path(self.temp.name) / "system"
        system.mkdir()
        desktop_file(self.apps, "claude", "Name=Claude\nComment=Local copy\nExec=claude\n")
        desktop_file(system, "claude", "Name=Claude\nComment=System copy\nExec=claude\n")

        update_catalog(self.catalog, [self.apps, system])

        self.assertEqual(self.lines(), ["- Claude [claude]: Local copy"])



class InstalledAppLinesTest(unittest.TestCase):
    def test_reads_the_app_lines_of_the_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            catalog = Path(directory) / "apps.md"
            catalog.write_text("# Installed apps\n\nIntro text.\n\n- Omacut [omacut]: Video Trimmer\n- Omamail [omamail]: Mail Client\n")

            self.assertEqual(installed_app_lines(catalog), ["- Omacut [omacut]: Video Trimmer", "- Omamail [omamail]: Mail Client"])


class LaunchIdsTest(unittest.TestCase):
    def test_maps_each_app_name_to_its_launch_id_even_after_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            catalog = Path(directory) / "apps.md"
            catalog.write_text("# Installed apps\n\n- Google Maps [Google Maps]: web app\n- Files [org.gnome.Nautilus]: my edited note\n")

            ids = launch_ids(catalog)

        self.assertEqual(ids, {"Google Maps": "Google Maps", "Files": "org.gnome.Nautilus"})


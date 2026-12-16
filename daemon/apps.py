import os
import re
from pathlib import Path

HEADER = (
    "# Installed apps\n\n"
    "Apps on this computer, read from their .desktop files. Omadive adds newly installed apps and drops removed ones "
    "each time it starts; edit the descriptions freely. Start one with `gtk-launch <id>`, the id in brackets.\n\n"
)
LINE_ID = re.compile(r"^- .*? \[(.+?)\]:")
LINE_NAME_AND_ID = re.compile(r"^- (.+?) \[(.+?)\]:")
WEB_APP_URL = re.compile(r"omarchy-launch-webapp\s+\"?(\S+?)\"?(?:\s|$)")


def application_dirs():
    data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    data_dirs = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    flatpak = [Path.home() / ".local/share/flatpak/exports/share", Path("/var/lib/flatpak/exports/share")]
    return [base / "applications" for base in [data_home, *map(Path, data_dirs), *flatpak]]


def read_entry(path):
    entry = {}
    in_entry = False
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("["):
            in_entry = line.strip() == "[Desktop Entry]"
        elif in_entry and "=" in line:
            key, value = line.split("=", 1)
            entry.setdefault(key.strip(), value.strip())
    return entry


def describe(entry):
    name = entry.get("Name", "")
    parts = [entry.get("GenericName", "")]
    if entry.get("Comment", "") != name:
        parts.append(entry.get("Comment", ""))
    url = WEB_APP_URL.search(entry.get("Exec", ""))
    if url:
        parts.append(f"web app {url.group(1)}")
    return "; ".join(part for part in parts if part)


def installed_apps(directories):
    apps = {}
    for directory in directories:
        for path in sorted(Path(directory).glob("*.desktop")) if Path(directory).is_dir() else []:
            app_id = path.stem
            if app_id in apps:
                continue
            entry = read_entry(path)
            if entry.get("Type") != "Application" or "true" in (entry.get("NoDisplay"), entry.get("Hidden")) or not entry.get("Name"):
                apps[app_id] = None
                continue
            description = describe(entry)
            apps[app_id] = f"- {entry['Name']} [{app_id}]:" + (f" {description}" if description else "")
    return {app_id: line for app_id, line in apps.items() if line}


def update_catalog(path, directories=None):
    apps = installed_apps(directories or application_dirs())
    kept = []
    if path.exists():
        for line in path.read_text().splitlines():
            match = LINE_ID.match(line)
            if match and match.group(1) in apps:
                kept.append(line)
                del apps[match.group(1)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEADER + "".join(f"{line}\n" for line in kept + list(apps.values())))
    return path.read_text()



def installed_app_lines(catalog):
    return [line for line in catalog.read_text().splitlines() if line.startswith("- ")]


def launch_ids(catalog):
    return dict(match.groups() for line in installed_app_lines(catalog) if (match := LINE_NAME_AND_ID.match(line)))

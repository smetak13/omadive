import os
import re
from pathlib import Path

MAX_READ_LINES = 400
STATE_DIR = Path.home() / ".local" / "state" / "omadive"
OMADIVE_DIR = Path(__file__).resolve().parent.parent
PRIVATE_PATHS = (
    ".ssh", ".gnupg", ".password-store", ".local/share/keyrings", ".mozilla", ".config/BraveSoftware",
    ".config/chromium", ".config/google-chrome", ".config/gh", ".claude", ".claude.json", ".codex",
    ".aws", ".kube", ".docker", ".netrc", ".git-credentials",
)

USER_FOLDERS = {"DESKTOP": "Desktop", "DOWNLOAD": "Downloads", "DOCUMENTS": "Documents", "MUSIC": "Music", "PICTURES": "Pictures", "VIDEOS": "Videos"}
USER_DIRS_LINE = re.compile(r'^XDG_(\w+)_DIR="(.*)"$')


def user_folders():
    home = Path.home()
    folders = {key: home / name for key, name in USER_FOLDERS.items()}
    config = home / ".config" / "user-dirs.dirs"
    if config.is_file():
        for line in config.read_text().splitlines():
            match = USER_DIRS_LINE.match(line.strip())
            if match and match.group(1) in folders:
                folders[match.group(1)] = Path(match.group(2).replace("$HOME", str(home)))
    return sorted({
        folder.resolve() for folder in folders.values()
        if folder.resolve().is_relative_to(home) and folder.resolve() != home
        and not any(part.startswith(".") for part in folder.resolve().relative_to(home).parts)
    })


def _resolve(path):
    return Path(os.path.expanduser(path)).resolve()


def read_risk(path):
    resolved = _resolve(path)
    if any(resolved.is_relative_to((Path.home() / private).resolve()) for private in PRIVATE_PATHS):
        return "read private files"
    return None


def path_risk(path):
    resolved = _resolve(path)
    home = Path.home()
    if resolved.is_relative_to(OMADIVE_DIR):
        return "modify sensitive files"
    if not resolved.is_relative_to(home) and not resolved.is_relative_to("/tmp"):
        return "modify system files"
    if resolved.is_file() and (resolved.stat().st_nlink > 1 or os.access(resolved, os.X_OK)):
        return "modify sensitive files"
    for candidate in (Path(path).expanduser().absolute(), resolved):
        if candidate.is_relative_to(STATE_DIR):
            parts = candidate.relative_to(STATE_DIR).parts
        elif candidate.is_relative_to(home):
            parts = candidate.relative_to(home).parts
        else:
            continue
        if candidate.is_relative_to(home / "bin") or any(part.startswith(".") for part in parts):
            return "modify sensitive files"
    if resolved.is_relative_to(home) and not any(resolved.is_relative_to(folder) for folder in [*user_folders(), STATE_DIR]):
        return "modify files outside your user folders"
    return None


def read_file(path, offset=1, limit=MAX_READ_LINES):
    lines = _resolve(path).read_text(errors="replace").splitlines()
    shown = lines[offset - 1:offset - 1 + limit]
    numbered = "\n".join(f"{number}\t{line}" for number, line in enumerate(shown, start=offset))
    if offset - 1 + limit < len(lines):
        numbered += f"\n… the file has {len(lines)} lines; read on with offset {offset + limit}."
    return numbered


def write_file(path, content):
    resolved = _resolve(path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(content)


def edit_file(path, old, new):
    resolved = _resolve(path)
    content = resolved.read_text()
    count = content.count(old)
    if count != 1:
        raise ValueError(f"the text to replace occurs {count} times; it must occur exactly once")
    resolved.write_text(content.replace(old, new))

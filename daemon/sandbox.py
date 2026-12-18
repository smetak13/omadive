import os
import shutil
from pathlib import Path

from daemon.files import OMADIVE_DIR, PRIVATE_PATHS, STATE_DIR, user_folders

KEPT_VARIABLES = (
    "HOME", "USER", "LOGNAME", "PATH", "SHELL", "LANG", "LANGUAGE", "TERM", "TZ",
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CONFIG_DIRS", "XDG_DATA_DIRS",
)
SYSTEM_BUS = Path("/run/dbus")
EXECUTABLE = 0o111


def available():
    return shutil.which("bwrap") is not None


def _protected_entries(folder):
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for entry in entries:
        if entry.is_symlink():
            continue
        if entry.name.startswith(".") and (entry.is_dir() or entry.is_file()):
            yield Path(entry.path)
        elif entry.is_dir():
            yield from _protected_entries(entry.path)
        elif entry.is_file() and entry.stat().st_mode & EXECUTABLE:
            yield Path(entry.path)


def _environment():
    kept = {name: value for name, value in os.environ.items() if name in KEPT_VARIABLES or name.startswith("LC_")}
    kept["XDG_CACHE_HOME"] = "/tmp/cache"
    return [part for name, value in sorted(kept.items()) for part in ("--setenv", name, value)]


def _hide(path):
    if path.is_dir():
        return ["--tmpfs", str(path)]
    if path.exists():
        return ["--ro-bind", "/dev/null", str(path)]
    return []


def sandbox_argv(command):
    home = Path.home()
    argv = [
        "bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
        "--unshare-pid", "--unshare-ipc", "--new-session", "--die-with-parent",
    ]
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    for session in (Path(runtime) if runtime else None, SYSTEM_BUS):
        if session and session.is_dir():
            argv += ["--tmpfs", str(session)]
    argv += ["--ro-bind", str(home), str(home)]
    for folder in user_folders():
        if folder.is_dir():
            argv += ["--bind", str(folder), str(folder)]
            for protected in _protected_entries(folder):
                argv += ["--ro-bind", str(protected), str(protected)]
    if STATE_DIR.is_dir():
        argv += ["--bind", str(STATE_DIR), str(STATE_DIR)]
    argv += ["--ro-bind", str(OMADIVE_DIR), str(OMADIVE_DIR)]
    for relative in PRIVATE_PATHS:
        argv += _hide((home / relative).resolve())
    return [*argv, "--clearenv", *_environment(), "bash", "--noprofile", "--norc", "-c", command]

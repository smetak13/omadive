import re
import shlex
import shutil

from daemon.apps import launch_ids

COMMAND_START = r"(?:^|[\s;&|(`$])"
SESSION_PROCESSES = r"(?i:hyprland|quickshell|qs|systemd|sddm|uwsm|dbus|pipewire|wireplumber|xdg-desktop-portal\S*|login|Xwayland)\b"
SYSTEM_PATH = r"/(?:etc|usr|boot|var|opt|lib|lib64|bin|sbin|sys|proc|dev|root|srv)\b"

RISKS = [
    ("delete files", COMMAND_START + r"(?:rm|rmdir|shred|unlink|trash-put|trash)\b"),
    ("delete files", r"\bfind\b.*\s-delete\b"),
    ("delete files", r"\brsync\b.*--delete"),
    ("run with administrator rights", COMMAND_START + r"(?:sudo|pkexec|doas|su)\b"),
    ("modify system files", r">>?\s*(?!/dev/(?:null|stdout|stderr)\b)" + SYSTEM_PATH),
    ("modify system files", COMMAND_START + r"(?:tee|cp|mv|install|ln|truncate|sed\s+-i)\b[^;&|]*\s" + SYSTEM_PATH),
    ("change system services", r"\bsystemctl\b(?:\s+--\w+)*\s+(?!status|is-active|is-enabled|list-|show|cat)\w"),
    ("install or remove software", r"\b(?:pacman|yay|paru)\s+-[A-Za-z]*[SRU]"),
    ("install or remove software", r"\b(?:pip3?|pipx|npm|pnpm|bun|cargo|gem|flatpak|snap|uv)\s+(?:install|uninstall|remove|add|i)\b"),
    ("install or remove software", r"\bomarchy-[\w-]*(?:install|remove|update|reinstall)\b"),
    ("run a script from the internet", r"\b(?:curl|wget)\b[^|]*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b"),
    ("power off or restart the computer", COMMAND_START + r"(?:reboot|shutdown|poweroff|halt)\b"),
    ("overwrite a disk", r"\bdd\b.*\bof="),
    ("overwrite a disk", COMMAND_START + r"(?:mkfs(?:\.\w+)?|fdisk|parted|wipefs|sgdisk|cryptsetup)\b"),
    ("change permissions recursively", r"\b(?:chmod|chown)\s+-\w*R"),
    ("change scheduled jobs", COMMAND_START + r"crontab\b"),
    ("end the desktop session", COMMAND_START + r"(?:killall|pkill)\b[^;&|]*\s(?:-u\b|-?" + SESSION_PROCESSES + r")"),
    ("end the desktop session", COMMAND_START + r"kill\b[^;&|]*\s-?1\b"),
    ("publish or rewrite git history", r"\bgit\s+(?:push|reset\s+--hard|clean\s+-\w*f|rebase|filter-branch)"),
    ("act on GitHub", r"\bgh\s+(?:pr|issue|release|repo|gist)\s+(?:create|merge|delete|close|edit|comment|fork)"),
    ("connect to another machine", COMMAND_START + r"(?:ssh|scp|sftp)\b"),
]

NO_PHRASES = (
    "no", "nope", "nah", "don't", "dont", "do not", "cancel", "stop", "wait", "ne", "nedělej", "zruš", "zastav", "nech to",
    "nein", "non", "não", "nee", "nej", "nie", "нет", "ні", "hayır", "いいえ", "だめ", "不", "不要", "不是", "别", "아니요", "아니",
)
NO_WORDS_HEARD_AS = {"now", "know"}
YES_PHRASES = (
    "yes", "yeah", "yep", "yup", "ya", "yea", "yeh", "sure", "ok", "okay", "i confirm", "confirm", "confirmed", "do it", "go ahead",
    "go for it", "proceed", "approve", "approved", "ano", "jo", "jasně", "potvrzuji", "potvrzuju", "udělej to", "pokračuj",
    "ja", "sí", "si", "sì", "oui", "sim", "tak", "да", "так", "evet", "はい", "是", "是的", "好", "对", "可以", "네", "예",
)


def desktop_argv(command, catalog):
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    if not words or not shutil.which(words[0]):
        return None
    program, *args = words
    argv = [shutil.which(program), *args]
    if program == "omarchy-launch-browser" and len(args) == 1 and re.fullmatch(r"https?://[^\s'\"]+", args[0]):
        return argv
    if re.search(r"[;&|<>$`\n\r()*?\[\]{}]", command):
        return None
    if program == "gtk-launch" and len(args) == 1 and catalog.is_file() and args[0] in launch_ids(catalog).values():
        return argv
    if program == "hyprctl" and args[:-1] in ([], ["-j"]) and args[-1:] in (["clients"], ["monitors"], ["activewindow"]):
        return argv
    return None


def command_risk(command):
    for reason, pattern in RISKS:
        if re.search(pattern, command):
            return reason
    return None


def _starts_with_phrase(text, phrases):
    return any(re.match(re.escape(phrase) + r"(?:\W|$)", text) for phrase in phrases)


def reply_intent(reply):
    text = re.sub(r"^[\W_]+", "", reply.strip().lower())
    if re.sub(r"\W", "", text) in NO_WORDS_HEARD_AS:
        return "no"
    if _starts_with_phrase(text, NO_PHRASES) or re.search(r"\b(?:don't|do not|nedělej)\b", text):
        return "no"
    if _starts_with_phrase(text, YES_PHRASES):
        return "yes"
    return "other"

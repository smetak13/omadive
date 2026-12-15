import os
from pathlib import Path

MAX_READ_LINES = 400
SAFE_ROOTS = (Path.home(), Path("/tmp"))


def _resolve(path):
    return Path(os.path.expanduser(path)).resolve()


def path_risk(path):
    resolved = _resolve(path)
    if any(resolved.is_relative_to(root) for root in SAFE_ROOTS):
        return None
    return "modify system files"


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

import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

HOME = Path.home()
CONFIG_PATH = HOME / ".config" / "omadive" / "config.json"
EXTRA_PATH = [HOME / ".local" / "bin", HOME / ".local" / "state" / "omarchy" / "agent-accounts" / "bin"]
WHISPER_MODEL_PATH = HOME / ".local" / "share" / "omadive" / "ggml-small-q5_1.bin"
WHISPER_MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small-q5_1.bin"
WHISPER_MODEL_SHA256 = "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb"
BACKENDS = ("claude", "codex")
PREFERRED_CODEX_MODEL = "gpt-6.2-sol"
CLAUDE_MODELS = ("sonnet", "opus", "fable", "haiku")
LANGUAGES = {
    "en": "English",
    "cs": "Čeština",
    "de": "Deutsch",
    "es": "Español",
    "fr": "Français",
    "it": "Italiano",
    "nl": "Nederlands",
    "pl": "Polski",
    "pt": "Português",
    "sv": "Svenska",
    "tr": "Türkçe",
    "uk": "Українська",
    "ru": "Русский",
    "ja": "日本語",
    "ko": "한국어",
    "zh": "中文",
}
OCR_CODES = {
    "en": "eng", "cs": "ces", "de": "deu", "es": "spa", "fr": "fra", "it": "ita", "nl": "nld", "pl": "pol",
    "pt": "por", "sv": "swe", "tr": "tur", "uk": "ukr", "ru": "rus", "ja": "jpn", "ko": "kor", "zh": "chi_sim",
}
TESSDATA = Path("/usr/share/tessdata")
UINPUT = Path("/dev/uinput")
SETTINGS = {"backend": BACKENDS, "language": tuple(LANGUAGES), "sound": ("on", "off")}
STATUS_TIMEOUT_SECONDS = 10


def find(name):
    path = os.pathsep.join([os.environ.get("PATH", "")] + [str(extra) for extra in EXTRA_PATH])
    return shutil.which(name, path=path)


def claude_logged_in(code, output):
    try:
        return code == 0 and json.loads(output).get("loggedIn") is True
    except json.JSONDecodeError:
        return False


def codex_logged_in(code, output):
    return code == 0 and output.strip().startswith("Logged in")


def _run(command):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=STATUS_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return result.returncode, result.stdout + result.stderr


def provider_status():
    providers = {}
    for name, arguments, logged_in in [("claude", ["auth", "status"], claude_logged_in), ("codex", ["login", "status"], codex_logged_in)]:
        executable = find(name)
        providers[name] = {"installed": bool(executable), "loggedIn": bool(executable) and logged_in(*_run([executable, *arguments]))}
    return providers


def choose_backend(configured, providers):
    if configured:
        return configured
    return next((name for name in BACKENDS if providers[name]["loggedIn"]), BACKENDS[0])


def claude_models():
    return [{"id": model, "name": model.capitalize()} for model in CLAUDE_MODELS]


def codex_models(catalog):
    try:
        listed = [model for model in json.loads(catalog)["models"] if model.get("visibility") == "list"]
    except (ValueError, KeyError, TypeError):
        listed = []
    listed.sort(key=lambda model: (model["slug"] != PREFERRED_CODEX_MODEL, model.get("priority", 0)))
    return [{"id": model["slug"], "name": model.get("display_name") or model["slug"]} for model in listed]


def default_model(models):
    return models[0]["id"] if models else ""


def available_models(backend):
    if backend == "claude":
        return claude_models()
    executable = find("codex")
    return codex_models(_run([executable, "debug", "models"])[1] if executable else "")


def read_config(path=CONFIG_PATH):
    return json.loads(path.read_text()) if path.exists() else {}


def save_setting(path, key, value, models=()):
    if value not in (models if key == "model" else SETTINGS.get(key, ())):
        raise ValueError(f"{key} cannot be set to {value}")
    config = read_config(path)
    config[key] = value
    if key == "backend":
        config.pop("model", None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n")


def download_whisper_model(path=WHISPER_MODEL_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    digest = hashlib.sha256()
    with urllib.request.urlopen(WHISPER_MODEL_URL, timeout=60) as response, open(partial, "wb") as file:
        while chunk := response.read(1 << 20):
            digest.update(chunk)
            file.write(chunk)
    if digest.hexdigest() != WHISPER_MODEL_SHA256:
        partial.unlink()
        raise RuntimeError("the downloaded speech model failed its checksum")
    partial.rename(path)


def installed_ocr_codes():
    return {path.name.removesuffix(".traineddata") for path in TESSDATA.glob("*.traineddata")}


def pointer_allowed(path=UINPUT):
    return os.access(path, os.W_OK)


def status():
    config = read_config()
    providers = provider_status()
    ocr_code = OCR_CODES[config.get("language", "en")]
    backend = choose_backend(config.get("backend", ""), providers)
    models = available_models(backend)
    return {
        "providers": providers,
        "backend": backend,
        "model": config.get("model") or default_model(models),
        "models": models,
        "language": config.get("language", "en"),
        "sound": config.get("sound", "on"),
        "languages": [{"code": code, "name": name} for code, name in LANGUAGES.items()],
        "whisperInstalled": bool(shutil.which("whisper-server")),
        "pointerAllowed": pointer_allowed(),
        "ocrPackage": "" if ocr_code in installed_ocr_codes() else f"tesseract-data-{ocr_code}",
    }


def main():
    if sys.argv[1:2] == ["status"]:
        print(json.dumps(status(), ensure_ascii=False))
    elif sys.argv[1:2] == ["set"] and len(sys.argv) == 4:
        key, value = sys.argv[2], sys.argv[3]
        models = []
        if key == "model":
            models = [model["id"] for model in available_models(choose_backend(read_config().get("backend", ""), provider_status()))]
        save_setting(CONFIG_PATH, key, value, models)
    else:
        sys.exit("usage: python3 -m daemon.setup status | set <backend|language|model|sound> <value>")


if __name__ == "__main__":
    main()

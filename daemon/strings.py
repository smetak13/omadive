import json
from pathlib import Path

I18N = Path(__file__).resolve().parent.parent / "i18n"


def _catalog(code):
    path = I18N / f"{code}.json"
    return json.loads(path.read_text()) if path.exists() else {}


class Strings:
    def __init__(self, language):
        self.strings = {**_catalog("en"), **_catalog(language)}

    def t(self, key, *values):
        text = self.strings.get(key, key)
        for index, value in enumerate(values, start=1):
            text = text.replace(f"%{index}", str(value))
        return text

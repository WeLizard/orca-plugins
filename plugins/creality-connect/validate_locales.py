"""Locale validator for Creality Connect plugin."""

from __future__ import annotations

import json
import re
import string
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
CATALOG_DIR = ROOT / "creality_connect_locales"
ORCA_UI_LOCALES = {
    "ca", "cs", "de", "en", "es", "eu", "fr", "hu", "it", "ja", "ko",
    "lt", "nl", "pl", "pt_BR", "ru", "sv", "th", "tr", "uk", "vi",
    "zh_CN", "zh_TW",
}


def placeholders(val: str) -> set[str]:
    return {
        field_name
        for _, field_name, _, _ in string.Formatter().parse(val)
        if field_name
    }


def validate_catalogs(catalog_dir: Path = CATALOG_DIR) -> list[str]:
    errors: list[str] = []
    catalogs: dict[str, dict[str, str]] = {}

    for path in sorted(catalog_dir.glob("*.json")):
        locale = path.stem
        if locale not in ORCA_UI_LOCALES:
            errors.append(f"{path.name}: unsupported OrcaSlicer locale '{locale}'")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{path.name}: invalid UTF-8 JSON: {exc}")
            continue

        if not isinstance(data, dict) or not all(
            isinstance(k, str) and isinstance(v, str) and v.strip()
            for k, v in data.items()
        ):
            errors.append(f"{path.name}: all catalog keys and values must be non-empty strings")
            continue
        catalogs[locale] = data

    english = catalogs.get("en")
    if not english:
        return errors + ["en.json: canonical English catalog is required"]

    fault_numbers: dict[int, str] = {}
    for key in english:
        if not key.startswith("fault_message_"):
            continue
        match = re.fullmatch(r"fault_message_(?:([a-z]{2})([0-9]{4})|[1-9][0-9]{0,3})", key)
        if match is None or (match[2] is not None and int(match[2]) == 0):
            errors.append(f"en.json: invalid printer fault code '{key}'")
            continue
        if match[2] is None:
            continue
        number = int(match[2])
        if number in fault_numbers and f"fault_message_{number}" not in english:
            errors.append(f"en.json: printer key {number} matches both {fault_numbers[number]} and {key}")
        fault_numbers[number] = key

    for locale, catalog in catalogs.items():
        if locale == "en":
            continue
        missing = set(english) - set(catalog)
        extra = set(catalog) - set(english)
        if missing:
            errors.append(f"{locale}.json: missing keys: {', '.join(sorted(missing))}")
        if extra:
            errors.append(f"{locale}.json: extra keys: {', '.join(sorted(extra))}")
        for key in set(english) & set(catalog):
            expected = placeholders(english[key])
            actual = placeholders(catalog[key])
            if expected != actual:
                errors.append(
                    f"{locale}.json [{key}]: placeholder mismatch: expected {expected}, got {actual}"
                )

    return errors


def main() -> int:
    errors = validate_catalogs()
    if errors:
        for err in errors:
            print("ERROR:", err, file=sys.stderr)
        return 1
    print("All locale catalogs validated successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

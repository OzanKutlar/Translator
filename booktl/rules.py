"""Persistent, user-defined translation rules belonging to one book."""

import json
import os
import tempfile
import threading
from dataclasses import dataclass

RULES_FILENAME = "BookRules.json"
RULES_VERSION = 1
MAX_RULES = 50
MAX_RULE_CHARS = 1500
MAX_TOTAL_RULE_CHARS = 20000
MAX_FILE_CHARS = 200000

_file_lock = threading.RLock()


@dataclass(frozen=True)
class BookRule:
    text: str
    enabled: bool = True


def rules_path(book_dir: str) -> str:
    if not book_dir:
        raise ValueError("No book directory selected.")
    return os.path.join(book_dir, RULES_FILENAME)


def validate_text(text: str) -> str:
    """Return the cleaned instruction or raise ValueError."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("A rule cannot be empty.")
    cleaned = text.strip()
    if len(cleaned) > MAX_RULE_CHARS:
        raise ValueError(f"A rule cannot exceed {MAX_RULE_CHARS:,} characters.")
    return cleaned


def _validate_rules(items) -> list[BookRule]:
    if not isinstance(items, (list, tuple)):
        raise ValueError("Book rules must be a list.")
    if len(items) > MAX_RULES:
        raise ValueError(f"A book can have at most {MAX_RULES} rules.")
    result = []
    for item in items:
        if not isinstance(item, BookRule) or not isinstance(item.enabled, bool):
            raise ValueError("Invalid book rule.")
        result.append(BookRule(validate_text(item.text), item.enabled))
    if sum(len(rule.text) for rule in result) > MAX_TOTAL_RULE_CHARS:
        raise ValueError(f"Book rules cannot exceed {MAX_TOTAL_RULE_CHARS:,} characters in total.")
    return result


def _decode(data) -> list[BookRule]:
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != RULES_VERSION:
        raise ValueError("Unsupported BookRules.json format.")
    rows = data.get("rules")
    if not isinstance(rows, list) or len(rows) > MAX_RULES:
        raise ValueError("Invalid list of book rules.")
    items = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each book rule must be an object.")
        items.append(BookRule(row.get("text"), row.get("enabled", True)))
    return _validate_rules(items)


def load_rules(book_dir: str) -> list[BookRule]:
    """Read the book's rules. Missing files mean no rules; damaged files raise."""
    path = rules_path(book_dir)
    with _file_lock:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                raw = handle.read(MAX_FILE_CHARS + 1)
        except FileNotFoundError:
            return []
        except (OSError, UnicodeError) as error:
            raise ValueError(f"Could not read {RULES_FILENAME}: {error}") from error
    if len(raw) > MAX_FILE_CHARS:
        raise ValueError(f"{RULES_FILENAME} exceeds its maximum supported size.")
    try:
        return _decode(json.loads(raw))
    except ValueError as error:
        raise ValueError(f"Could not load {RULES_FILENAME}: {error}") from error


def save_rules(book_dir: str, items) -> None:
    """Validate and atomically replace the selected book's rules file."""
    path = rules_path(book_dir)
    validated = _validate_rules(items)
    payload = {
        "version": RULES_VERSION,
        "rules": [{"text": rule.text, "enabled": rule.enabled} for rule in validated],
    }
    with _file_lock:
        temp_path = None
        try:
            os.makedirs(book_dir, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=book_dir,
                                             prefix=".bookrules-", suffix=".tmp", delete=False) as handle:
                temp_path = handle.name
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(temp_path, path)
            temp_path = None
        finally:
            if temp_path is not None:
                try:
                    os.remove(temp_path)
                except FileNotFoundError:
                    pass


def add_rule(items, text: str) -> list[BookRule]:
    return _validate_rules([*_validate_rules(items), BookRule(validate_text(text))])


def _checked_index(items, index: int) -> list[BookRule]:
    result = _validate_rules(items)
    if type(index) is not int or not 0 <= index < len(result):
        raise ValueError("Invalid rule selection.")
    return result


def edit_rule(items, index: int, text: str) -> list[BookRule]:
    result = _checked_index(items, index)
    result[index] = BookRule(validate_text(text), result[index].enabled)
    return _validate_rules(result)


def toggle_rule(items, index: int) -> list[BookRule]:
    result = _checked_index(items, index)
    old = result[index]
    result[index] = BookRule(old.text, not old.enabled)
    return result


def delete_rule(items, index: int) -> list[BookRule]:
    result = _checked_index(items, index)
    del result[index]
    return result


def prompt_text(book_dir: str) -> str:
    """Active instructions in saved order; disabled rules are not sent."""
    if not book_dir:
        return ""
    active = [rule.text for rule in load_rules(book_dir) if rule.enabled]
    return "\n\n".join(f"{index}. {text}" for index, text in enumerate(active, start=1))


def prompt_block(book_dir: str) -> str:
    text = prompt_text(book_dir)
    if not text:
        return ""
    return (
        "=== BOOK RULES ===\n"
        "These are mandatory, user-defined instructions for this book. Apply them whenever relevant. "
        "They override conflicting default preferences about paragraph length, presentation, prose style "
        "and system-interface formatting, as well as conflicting STYLE GUIDE preferences. "
        "They do not override source fidelity, locked terms, character names, chapter numbering, "
        "source alignment, Translator's Notes requirements or the response schema. "
        "Do not apply a rule where its subject is absent.\n\n"
        "When translating, retain every original numeric paragraph marker exactly once and in order. "
        "If a rule requires splitting an original source paragraph, start its first English paragraph "
        "with the original numeric marker. Start each additional English paragraph belonging to that "
        "same source paragraph with the special continuation marker ⟦+⟧ after a blank line. "
        "Do not invent new numeric markers or repeat the original number. "
        "These continuation markers are removed automatically.\n\n"
        "For Markdown tables, place the numeric marker before the first line of the table, then write "
        "consecutive Markdown table lines without blank lines between rows. Keep source blocks separately "
        "aligned; never combine multiple numeric source markers into one marker. Preserve every value, "
        "label and detail.\n\n"
        "During paragraph repair, use ordinary blank lines inside the returned text field for any "
        "additional paragraphs; the application supplies continuation markers. During review, preserve "
        "rule-driven formatting, and fix clear rule violations without rewriting unrelated prose.\n\n"
        f"{text}\n=== END BOOK RULES ==="
    )

"""Recover character name renderings from existing aligned translations."""

import json
import os
import re
import tempfile
import threading
import unicodedata

from . import characters, knowledge, segments

CANDIDATES_FILENAME = "NameCandidates.json"
MAX_CANDIDATES = 20000
MAX_CANDIDATES_PER_CHAPTER = 50
MAX_REFERENCE_ROWS = 12
MAX_REFERENCE_CHARS = 4000
MAX_REFERENCE_ROW_CHARS = 650
MAX_ENGLISH_NAME = 100
MAX_CANDIDATE_FILE_CHARS = 8000000

_lock = threading.RLock()


def _path(book_dir: str) -> str:
    if not book_dir:
        raise ValueError("No book directory selected.")
    return os.path.join(book_dir, "Characters", CANDIDATES_FILENAME)


def valid_english_name(value) -> bool:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > MAX_ENGLISH_NAME:
        return False
    value = value.strip()
    if not all(char.isalpha() or char in " '-’.·" for char in value):
        return False
    return any(char.isalpha() and "LATIN" in unicodedata.name(char, "") for char in value)


def _load(book_dir: str) -> list[dict]:
    path = _path(book_dir)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = handle.read(MAX_CANDIDATE_FILE_CHARS + 1)
    except FileNotFoundError:
        return []
    if len(raw) > MAX_CANDIDATE_FILE_CHARS:
        raise ValueError("Character name candidates file exceeds its supported size.")
    data = json.loads(raw)
    if not isinstance(data, list) or len(data) > MAX_CANDIDATES:
        raise ValueError("Invalid character name candidates file.")
    for item in data:
        if not isinstance(item, dict) or not isinstance(item.get("chinese"), str) or not valid_english_name(item.get("english")):
            raise ValueError("Invalid stored character name candidate.")
        if type(item.get("chapter")) is not int or type(item.get("source_id")) is not int or type(item.get("verified")) is not bool:
            raise ValueError("Invalid stored character name candidate metadata.")
    return data


def _save(book_dir: str, items: list[dict]) -> None:
    path = _path(book_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=os.path.dirname(path), delete=False) as handle:
            temporary = handle.name
            json.dump(items, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None and os.path.exists(temporary):
            os.remove(temporary)


def candidates(book_dir: str) -> list[dict]:
    if not book_dir:
        return []
    with _lock:
        return _load(book_dir)


def _aligned_rows(book_dir: str, chapter: int, paragraphs: list[str]) -> list[tuple[int, str, str]]:
    data = segments.load_alignment(book_dir, chapter)
    zh, en = segments.alignment_texts(data)
    rows = []
    for source_id, paragraph in enumerate(paragraphs, start=1):
        if source_id >= len(zh) or zh[source_id] != paragraph:
            continue
        english = en.get(source_id, "")
        if english.strip():
            rows.append((source_id, paragraph, english[:MAX_REFERENCE_ROW_CHARS]))
    return rows


def _select_rows(rows: list, unresolved: list[str]) -> dict[int, str]:
    selected = {}
    covered = set()
    size = 0
    # First preserve one useful aligned English passage per known unresolved name,
    # then fill remaining space with ordinary aligned passages for new characters.
    priority = sorted(rows, key=lambda row: (-sum(name in row[1] for name in unresolved), row[0]))
    for stage in (priority, rows):
        for source_id, chinese, english in stage:
            if source_id in selected:
                continue
            hits = {name for name in unresolved if name in chinese}
            if stage is priority and unresolved and not (hits - covered):
                continue
            cost = len(english) + 30
            if size + cost > MAX_REFERENCE_CHARS:
                continue
            selected[source_id] = english
            covered.update(hits)
            size += cost
            if len(selected) >= MAX_REFERENCE_ROWS:
                return selected
    return selected


def prepare_context(book_dir: str, pages: dict) -> dict[int, dict[int, str]]:
    """Bounded existing English references, matched against the current raw source."""
    established = characters.name_map(book_dir)
    unresolved = [name for name, _, _, _ in knowledge.summaries(book_dir) if name not in established]
    result = {}
    for chapter, raw in sorted(pages.items()):
        if not isinstance(raw, str) or not raw.strip():
            continue
        paragraphs = list(segments.split_page(raw).body)
        paragraphs = [part for part in paragraphs if isinstance(part, str) and part.strip()]
        rows = _aligned_rows(book_dir, chapter, paragraphs)
        selected = _select_rows(rows, unresolved)
        if selected:
            result[chapter] = selected
    return result


def _exact_name(english: str, passage: str) -> bool:
    if not passage:
        return False
    return re.search(r"(?<!\w)" + re.escape(english) + r"(?!\w)", passage) is not None


def _candidate(item, chapter: int, paragraphs: list[str], english_rows: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    chinese = item.get("Chinese")
    english = item.get("English")
    source_id = item.get("SourceId")
    if not isinstance(chinese, str) or not 2 <= len(chinese.strip()) <= knowledge.MAX_NAME:
        return None
    chinese = chinese.strip()
    if not all(char not in chinese for char in ("\n", "\r", "\x00")):
        return None
    if not any("\u3400" <= char <= "\u9fff" for char in chinese):
        return None
    if not valid_english_name(english):
        return None
    english = english.strip()
    if type(source_id) is not int or not 1 <= source_id <= len(paragraphs):
        return None
    if chinese not in paragraphs[source_id - 1]:
        return None
    verified = _exact_name(english, english_rows.get(source_id, ""))
    return {"chinese": chinese, "english": english, "chapter": chapter, "source_id": source_id, "verified": verified}


def _key(item: dict) -> tuple:
    return (item["chinese"], item["english"], item["chapter"], item["source_id"], item["verified"])


def record(book_dir: str, chapter: int, paragraphs: list[str], english_rows: dict, items) -> int:
    """Persist validated name candidates without changing permanent name locks."""
    if not isinstance(items, list):
        return 0
    accepted = []
    for item in items[:MAX_CANDIDATES_PER_CHAPTER]:
        candidate = _candidate(item, chapter, paragraphs, english_rows)
        if candidate is not None:
            accepted.append(candidate)
    if not accepted:
        return 0
    with _lock:
        existing = _load(book_dir)
        seen = {_key(item) for item in existing}
        before = len(existing)
        for item in accepted:
            key = _key(item)
            if key not in seen:
                existing.append(item)
                seen.add(key)
        if len(existing) > MAX_CANDIDATES:
            raise ValueError("Character name candidate limit exceeded; existing candidates preserved.")
        if len(existing) != before:
            _save(book_dir, existing)
        return len(existing) - before


def _group(book_dir: str) -> dict[str, list[dict]]:
    grouped = {}
    for item in candidates(book_dir):
        grouped.setdefault(item["chinese"], []).append(item)
    return grouped


def labels(book_dir: str) -> dict[str, str]:
    result = {}
    for chinese, rows in _group(book_dir).items():
        verified = sorted({item["english"] for item in rows if item["verified"]})
        if len(verified) > 1:
            result[chinese] = "Conflict: " + " / ".join(verified[:3])
        elif len(verified) == 1:
            result[chinese] = "Recovered: " + verified[0]
        else:
            proposed = min(rows, key=lambda item: (item["chapter"], item["source_id"], item["english"]))
            result[chinese] = "Proposed: " + proposed["english"]
    return result


def register_recovered(book_dir: str) -> tuple[int, list[str]]:
    """Register unique recovered renderings after all concurrent scans finish.

    Never overwrite a lock, resolve a verified spelling conflict, or associate an
    alias automatically with an existing character profile.
    """
    established = characters.name_map(book_dir)
    actions = []
    warnings = []
    for chinese, rows in sorted(_group(book_dir).items()):
        if chinese in established:
            continue
        verified = sorted({item["english"] for item in rows if item["verified"]})
        if len(verified) > 1:
            warnings.append(f"{chinese}: conflicting recovered names: {' / '.join(verified)}")
            continue
        if len(verified) == 1:
            actions.append({"action": "AddChar", "Chinese": chinese, "English": verified[0],
                            "Description": "English name recovered from an existing aligned translation."})
    if not actions:
        return 0, warnings
    summary = characters.process_character_actions(book_dir, actions)
    warnings.extend(str(error) for error in summary.get("failed", []))
    return len(summary.get("added", [])), warnings


def register_confirmed(book_dir: str, chinese: str, english: str) -> tuple[bool, str]:
    """Explicit user confirmation of a character name or alias."""
    chinese = chinese.strip()
    english = english.strip()
    if not 2 <= len(chinese) <= knowledge.MAX_NAME or not valid_english_name(english):
        return False, "Invalid Chinese or English name."
    established = characters.name_map(book_dir)
    if chinese in established:
        if established[chinese] == english:
            return True, "Name is already registered."
        return False, f"{chinese} already maps to {established[chinese]}; existing lock preserved."
    known = {name for name, _, _, _ in knowledge.summaries(book_dir)} | set(_group(book_dir))
    if chinese not in known:
        return False, "No recorded character with that exact Chinese name."
    # An explicitly confirmed mapping may restore an orphaned Markdown profile
    # even when its previous Chinese-to-English mapping is missing.
    profile_path = os.path.join(book_dir, "Characters", characters._char_filename(english))
    existing_profile = os.path.isfile(profile_path)
    action = "AssosiateChar" if existing_profile or english in established.values() else "AddChar"
    summary = characters.process_character_actions(book_dir, [{"action": action, "Chinese": chinese, "English": english,
                                                               "Description": "Name confirmed by the user."}])
    if summary.get("failed"):
        return False, "; ".join(summary["failed"])
    if characters.name_map(book_dir).get(chinese) != english:
        return False, "Name was not registered. Existing character files were preserved."
    return True, f"Registered {chinese} as {english}."

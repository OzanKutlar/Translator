"""Source-supported character observations shared between concurrent batches.

Observations remain advisory. They never independently create character files,
change existing profiles or establish permanent aliases.
"""

import threading
from dataclasses import dataclass

from . import parsing, segments

ALLOWED_KINDS = frozenset(('pronoun', 'voice', 'address', 'relationship', 'alias'))
MAX_HINTS_PER_BATCH = 20
MAX_BOOK_HINTS = 1000
MAX_PROMPT_HINTS = 24
MAX_VALUE = 180
MAX_EVIDENCE = 180
MAX_NAME = 40
MAX_CONTEXT = 6000


@dataclass(frozen=True)
class Hint:
    chinese: str
    kind: str
    value: str
    evidence: str
    chapter: int
    batch: int


def _string(value, limit):
    if not isinstance(value, str):
        return ''
    clean = value.strip()
    if not clean or len(clean) > limit or '\n' in clean or '\r' in clean:
        return ''
    return clean


def _sources(entries):
    result = {}
    for entry in entries:
        if entry.chapter is None:
            continue
        parts = segments.split_page(entry.content)
        result[entry.chapter] = tuple(parts.body)
    return result


def _read_hint(item, sources, batch):
    if not isinstance(item, dict):
        return None
    name = _string(item.get('Chinese'), MAX_NAME)
    kind = _string(item.get('Kind'), 32).lower()
    value = _string(item.get('Value'), MAX_VALUE)
    quote = _string(item.get('Evidence'), MAX_EVIDENCE)
    chapter = item.get('Chapter')
    if isinstance(chapter, bool) or not isinstance(chapter, int):
        return None
    if chapter not in sources or len(name) < 2 or kind not in ALLOWED_KINDS:
        return None
    if not value or len(quote) < 4 or name not in quote:
        return None
    if not any(quote in paragraph for paragraph in sources[chapter]):
        return None
    return Hint(name, kind, value, quote, chapter, batch)


def parse_hints(raw, entries, batch):
    if not raw:
        return (), 0
    payload, error = parsing._load_payload(raw)
    if error or not isinstance(payload, dict):
        return (), 0
    items = payload.get('continuityHints', [])
    if not isinstance(items, list):
        return (), 1
    sources = _sources(entries)
    accepted = []
    rejected = max(0, len(items) - MAX_HINTS_PER_BATCH)
    seen = set()
    for item in items[:MAX_HINTS_PER_BATCH]:
        hint = _read_hint(item, sources, batch)
        if hint is None:
            rejected += 1
            continue
        key = (hint.chinese, hint.kind, hint.value, hint.chapter)
        if key not in seen:
            accepted.append(hint)
            seen.add(key)
    return tuple(accepted), rejected


def select(hints, entries):
    if not entries or any(e.chapter is None for e in entries):
        return ()
    first = min(e.chapter for e in entries)
    text = '\n'.join('\n'.join(segments.clean_raw(e.content)) for e in entries)
    eligible = [h for h in hints if h.chapter < first and h.chinese in text]
    eligible.sort(key=lambda h: (-h.chapter, h.batch, h.chinese, h.kind))
    result = []
    seen = set()
    for hint in eligible:
        key = (hint.chinese, hint.kind, hint.value.casefold())
        if key in seen:
            continue
        seen.add(key)
        result.append(hint)
        if len(result) >= MAX_PROMPT_HINTS:
            break
    return tuple(result)


def render(hints):
    if not hints:
        return ''
    lines = [
        '=== EARLIER CHARACTER EVIDENCE ===',
        'These are advisory observations from earlier Chinese chapters.',
        'Use the quotations to interpret recurring speech, names and forms of address.',
        'The current source and established character records remain authoritative.',
        'Do not introduce facts absent from the material you are translating.',
        'Do not create character actions solely because of these observations.',
    ]
    size = sum(len(line) + 1 for line in lines)
    for hint in hints:
        line = f'- Ch {hint.chapter} · {hint.chinese} · {hint.kind}: {hint.value} · Evidence: {hint.evidence}'
        if size + len(line) + 50 > MAX_CONTEXT:
            break
        lines.append(line)
        size += len(line) + 1
    lines.append('=== END EARLIER CHARACTER EVIDENCE ===')
    return '\n'.join(lines)


class ContinuityStore:
    def __init__(self):
        self._lock = threading.RLock()
        self._pending = {}
        self._confirmed = {}

    def publish(self, book, batch, hints):
        with self._lock:
            self._pending[(book, batch)] = tuple(hints[:MAX_HINTS_PER_BATCH])

    def context(self, book, batch, entries):
        with self._lock:
            hints = list(self._confirmed.get(book, ()))
            for (owner, previous), observations in self._pending.items():
                if owner == book and previous < batch:
                    hints.extend(observations)
        return render(select(hints, entries))

    def confirm(self, book, batch, chapters):
        saved = set(chapters or ())
        with self._lock:
            pending = self._pending.pop((book, batch), ())
            confirmed = list(self._confirmed.get(book, ()))
            confirmed.extend(h for h in pending if h.chapter in saved)
            unique = {}
            for hint in confirmed:
                key = (hint.chinese, hint.kind, hint.value.casefold(), hint.chapter)
                unique[key] = hint
            ordered = sorted(unique.values(), key=lambda h: (h.chapter, h.batch))
            self._confirmed[book] = tuple(ordered[-MAX_BOOK_HINTS:])

    def discard(self, book, batch):
        with self._lock:
            self._pending.pop((book, batch), None)

    def clear(self):
        with self._lock:
            self._pending.clear()
            self._confirmed.clear()

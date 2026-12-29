"""Book-local coordination of concurrent translation batches.

Scouts run concurrently. Publication follows claim order. Only relevant decisions
are copied into each prompt. Nothing here writes the permanent glossary.
"""

import threading
import time
from dataclasses import dataclass, field

from . import characters, glossary, segments, storage
from .cancel import ApiCancelled

MAX_PROPOSALS = 100
MAX_SHARED = 200
MAX_CONTEXT_CHARS = 3000
MAX_CONTEXT_PARAGRAPHS = 8
WAIT_INTERVAL = 0.25
MAX_WAIT_SECONDS = 14400


@dataclass(frozen=True)
class Decision:
    chinese: str
    english: str
    kind: str
    batch: int
    chapter: int | None = None


@dataclass
class _Slot:
    book: str
    chapters: tuple
    published: bool = False
    choices: dict = field(default_factory=dict)
    historical: set = field(default_factory=set)


def source_text(entries):
    return '\n'.join('\n'.join(segments.clean_raw(e.content)) for e in entries)


def permanent(book):
    result = {}
    for zh, en in characters.name_map(book).items():
        result[zh] = Decision(zh, en, 'character', 0)
    for zh, en in glossary.spelling_map(glossary.load_terms(book)).items():
        result[zh] = Decision(zh, en, 'term', 0)
    return result


def _field(value, maximum=120):
    if not isinstance(value, str):
        return ''
    value = ' '.join(value.split())
    return value if 0 < len(value) <= maximum else ''


def proposals(items, entries, batch):
    pages = [(e.chapter, '\n'.join(segments.clean_raw(e.content))) for e in entries]
    result = {}
    for item in (items or [])[:MAX_PROPOSALS]:
        if not isinstance(item, dict):
            continue
        zh = glossary.usable_key(item.get('Chinese'))
        en = _field(item.get('ProposedEnglish'))
        if not zh or not en or not any('\u3400' <= c <= '\u9fff' for c in zh):
            continue
        hits = [n for n, text in pages if zh in text]
        if not hits:
            continue
        first = min((n for n in hits if n is not None), default=None)
        kind = _field(item.get('Type'), 32).lower() or 'other'
        result.setdefault(zh, Decision(zh, en, kind, batch, first))
    return result


def relevant(choices, text, limit=MAX_SHARED):
    result = {}
    working = text
    for zh in sorted(choices, key=lambda z: (-len(z), z)):
        if not zh or zh not in working:
            continue
        result[zh] = choices[zh]
        working = working.replace(zh, '\x00' * len(zh))
        if limit and len(result) >= limit:
            break
    return result


def render(choices):
    if not choices:
        return ''
    lines = [
        '=== COORDINATED TRANSLATION DECISIONS ===',
        'Use these exact renderings for the indicated entities. They supersede your own scout proposals.',
        'Permanent LOCKED TERMS and established character names take precedence.',
        'Register a new term or character when appropriate, using this exact spelling.',
        'Do not infer identities, gender, relationships or future events from this list.',
        'A genuinely different meaning of the same Chinese expression must remain distinct.',
    ]
    for choice in choices.values():
        lines.append(f'- {choice.chinese} → {choice.english} ({choice.kind})')
    lines.append('=== END COORDINATED TRANSLATION DECISIONS ===')
    return '\n'.join(lines)


def preceding_context(book, entries):
    if not entries or any(type(entry.chapter) is not int or entry.chapter <= 0 for entry in entries):
        return ''
    first = min(entry.chapter for entry in entries)
    if first <= 1:
        return ''
    chapter = first - 1
    if any(e.chapter == chapter for e in entries):
        return ''
    try:
        raw = storage.load_scraped_page(book, chapter)
    except FileNotFoundError:
        return ''
    if not raw:
        return ''
    body = segments.split_page(raw).body
    excerpt = '\n'.join(body[-MAX_CONTEXT_PARAGRAPHS:])[-MAX_CONTEXT_CHARS:]
    if not excerpt.strip():
        return ''
    return (
        f'=== PRECEDING CHAPTER {chapter} — REFERENCE ONLY ===\n'
        'Use this passage only to resolve speakers, subjects and continuity. '
        'Never translate it, include it in the output or create actions solely from it.\n'
        f'{excerpt}\n=== END PRECEDING CHAPTER ==='
    )


class Coordinator:
    def __init__(self):
        self._condition = threading.Condition()
        self._slots = {}

    def register(self, batch, book, entries):
        with self._condition:
            if batch in self._slots:
                raise ValueError(f'Batch {batch} is already registered')
            self._slots[batch] = _Slot(book, tuple(e.chapter for e in entries))
            self._condition.notify_all()

    def contains(self, batch):
        with self._condition:
            return batch in self._slots

    def has_predecessor(self, batch):
        with self._condition:
            slot = self._slots.get(batch)
            return bool(slot and self._earlier(batch, slot.book))

    def _earlier_with_ids(self, batch, book):
        return [(k, self._slots[k]) for k in sorted(self._slots)
                if k < batch and self._slots[k].book == book]

    def _earlier(self, batch, book):
        return [slot for _bid, slot in self._earlier_with_ids(batch, book)]

    def _wait_step(self, batch, token, ready, deadline):
        if token.is_cancelled or batch not in self._slots:
            raise ApiCancelled('Coordination cancelled')
        slot = self._slots[batch]
        pairs = self._earlier_with_ids(batch, slot.book)
        earlier = [other for _bid, other in pairs]
        if ready(earlier):
            return slot, earlier, pairs, True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f'Coordination timed out for batch {batch}')
        return slot, earlier, pairs, remaining

    def _wait_locked(self, batch, token, ready, deadline):
        for _ in range(int(MAX_WAIT_SECONDS / WAIT_INTERVAL) + 2):
            slot, earlier, _pairs, state = self._wait_step(batch, token, ready, deadline)
            if state is True:
                return slot, earlier
            self._condition.wait(min(state, WAIT_INTERVAL))
        raise TimeoutError(f'Coordination timed out for batch {batch}')

    def _notify_if_waiting(self, batch, token, ready, describe, on_wait, deadline):
        if on_wait is None or describe is None:
            return
        with self._condition:
            _slot, _earlier, pairs, state = self._wait_step(batch, token, ready, deadline)
            if state is True:
                return
            notice = describe(pairs)
        if notice:
            on_wait(*notice)

    def _wait(self, batch, token, ready):
        deadline = time.monotonic() + MAX_WAIT_SECONDS
        return self._wait_locked(batch, token, ready, deadline)

    def publish(self, batch, entries, items, historical, token, on_wait=None):
        own = proposals(items, entries, batch)
        text = source_text(entries)
        history = set(historical or {})
        with self._condition:
            if token.is_cancelled or batch not in self._slots:
                raise ApiCancelled('Coordination cancelled')
            book = self._slots[batch].book
        pre_established = permanent(book)
        deadline = time.monotonic() + MAX_WAIT_SECONDS

        def publish_ready(old):
            return all(s.published for s in old)

        def describe_publish(pairs):
            waiting = tuple(bid for bid, other in pairs if not other.published)
            return ('publish', waiting, ()) if waiting else None

        self._notify_if_waiting(batch, token, publish_ready, describe_publish, on_wait, deadline)
        with self._condition:
            slot, earlier = self._wait_locked(batch, token, publish_ready, deadline)
            inherited = {}
            for other in earlier:
                for key, choice in other.choices.items():
                    if key in text:
                        inherited.setdefault(key, choice)
            slot.historical = history - set(pre_established)
            # An unresolved historical rendering must never be published as a
            # fresh proposal merely because a later scout suggested one.
            for other in earlier:
                for key in other.historical:
                    if key in text and key not in pre_established:
                        slot.historical.add(key)
            slot.choices = dict(inherited)
            for key, choice in own.items():
                if key not in slot.historical:
                    slot.choices.setdefault(key, choice)
            slot.published = True
            self._condition.notify_all()

        def historical_ready(old):
            return not any(
                key in text and key not in pre_established
                for other in old
                for key in other.historical
            )

        def describe_historical(pairs):
            batches = []
            terms = set()
            for bid, other in pairs:
                matched = [key for key in other.historical if key in text and key not in pre_established]
                if matched:
                    batches.append(bid)
                    terms.update(matched)
            return ('historical', tuple(batches), tuple(sorted(terms))) if batches else None

        self._notify_if_waiting(batch, token, historical_ready, describe_historical, on_wait, deadline)
        with self._condition:
            slot, _ = self._wait_locked(batch, token, historical_ready, deadline)
            choices = dict(slot.choices)
            unresolved = set(slot.historical)
            book = slot.book
        established = permanent(book)
        for key in unresolved:
            if key not in established:
                choices.pop(key, None)
        choices.update(established)
        selected = relevant(choices, text)
        with self._condition:
            if token.is_cancelled or batch not in self._slots:
                raise ApiCancelled('Coordination cancelled')
            self._slots[batch].choices = dict(selected)
            self._slots[batch].historical.difference_update(established)
            self._condition.notify_all()
        return selected

    def wait_commit(self, batch, token):
        with self._condition:
            slot, _ = self._wait(batch, token, lambda old: not old)
            return dict(slot.choices)

    def choices(self, batch):
        with self._condition:
            slot = self._slots.get(batch)
            return dict(slot.choices) if slot else {}

    def release(self, batch):
        with self._condition:
            self._slots.pop(batch, None)
            self._condition.notify_all()

    def snapshot(self, book):
        with self._condition:
            rows = []
            for batch, slot in sorted(self._slots.items()):
                if slot.book == book:
                    rows.append((batch, slot.published, tuple(slot.choices.values())))
            return rows

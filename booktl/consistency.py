"""Conservative validation of competing renderings before chapter persistence."""

import re
from dataclasses import dataclass, field

from . import coordination, glossary

MAX_CORRECTIONS = 100
MAX_EXAMPLES = 5
MAX_PARAGRAPH_FINDINGS = 30
MAX_ALTERNATIVES = 100


@dataclass
class Report:
    corrected: int = 0
    rejected: int = 0
    paragraph_drift: int = 0
    warnings: list = field(default_factory=list)
    findings: list = field(default_factory=list)

    def warn(self, message):
        if len(self.warnings) < MAX_EXAMPLES:
            self.warnings.append(message)


def _english(action):
    value = action.get('English')
    return value.strip() if isinstance(value, str) else ''


def _pattern(text):
    return re.compile(r'(?<![A-Za-z0-9])' + re.escape(text) + r'(?![A-Za-z0-9])')


def _safe_pair(old, new, choices, key):
    if not old or not new or len(old) < 3 or len(old) > 120:
        return False
    if any(c in old + new for c in ('\n', '\r', '⟦', '⟧', '[', ']', '*')):
        return False
    if old.casefold() == new.casefold():
        return True
    if len(old.split()) == 1 and not old[0].isupper():
        return False
    return not any(k != key and d.english.casefold() == old.casefold()
                   for k, d in choices.items())


def _replace_marked(work, marker, original, replacement):
    prefix = f'⟦{marker}⟧'
    lines = work.text.splitlines(keepends=True)
    positions = [i for i, line in enumerate(lines) if line.lstrip().startswith(prefix)]
    if len(positions) != 1:
        return False
    i = positions[0]
    line = lines[i]
    body = line.lstrip()[len(prefix):].strip()
    if body != original.strip() or not body:
        return False
    start = line.index(prefix) + len(prefix)
    pos = line.find(body, start)
    if pos < 0:
        return False
    lines[i] = line[:pos] + replacement + line[pos + len(body):]
    before = work.text
    work.text = ''.join(lines)
    work.refresh()
    after = work.parsed.paragraphs.get(marker, '')
    if after.strip() != replacement.strip():
        work.text = before
        work.refresh()
        return False
    return True


def _correct(works, key, old, new, choices, report):
    if not _safe_pair(old, new, choices, key):
        report.warn(f'{key}: check conflicting rendering {old!r} against {new!r}')
        return
    pattern = _pattern(old)
    for work in works:
        if work.parts is None or not work.parsed.marked:
            continue
        source = work.zh
        for marker, paragraph in list(work.parsed.paragraphs.items()):
            if report.corrected >= MAX_CORRECTIONS:
                report.warn('Correction limit reached; check remaining terminology drift')
                return
            if marker <= 0 or marker >= len(source) or key not in source[marker]:
                continue
            if key not in coordination.relevant(choices, source[marker], limit=0):
                continue
            if not pattern.search(paragraph):
                continue
            if source[marker].count(key) != 1 or len(pattern.findall(paragraph)) != 1:
                report.warn(f'{work.chapter_no} ⟦{marker}⟧: ambiguous occurrence of {old!r}')
                continue
            if new.casefold() in paragraph.casefold() and old.casefold() != new.casefold():
                report.warn(f'{work.chapter_no} ⟦{marker}⟧: both renderings present for {key}')
                continue
            replaced = pattern.sub(lambda _: new, paragraph, count=1)
            if _replace_marked(work, marker, paragraph, replaced):
                report.corrected += 1
            else:
                report.warn(f'{work.chapter_no} ⟦{marker}⟧: could not safely correct {key}')


def _filter(actions, expected, works, source, report, character=False):
    accepted = []
    for action in actions or []:
        if not isinstance(action, dict):
            continue
        kind = action.get('action')
        if kind not in ('AddTerm', 'AddChar', 'AliasTerm', 'AssosiateChar', 'AssociateTerm', 'AssosiateTerm'):
            accepted.append(action)
            continue
        key = glossary.usable_key(action.get('Chinese'))
        old = _english(action)
        if not key:
            if character:
                accepted.append(action)
            continue
        if source and key not in source:
            report.rejected += 1
            report.warn(f'Ignored unsupported registration {key!r}')
            continue
        choice = expected.get(key)
        if choice is None or not old or old == choice.english:
            accepted.append(action)
            continue
        report.rejected += 1
        if character != (choice.kind == 'character'):
            report.warn(f'{key}: conflicting character and glossary classifications')
            continue
        _correct(works, key, old, choice.english, expected, report)
        if any(choice.english in w.text and key in '\n'.join(w.zh) for w in works):
            fixed = dict(action)
            fixed['English'] = choice.english
            if kind == 'AddChar' and isinstance(fixed.get('Description'), str):
                fixed['Description'] = _pattern(old).sub(lambda _: choice.english, fixed['Description'])
            accepted.append(fixed)
        else:
            report.warn(f'{key}: rejected {old!r}; expected {choice.english!r}')
    return accepted


def _alternatives(candidates, expected):
    result = {}
    for item in (candidates or [])[:MAX_ALTERNATIVES]:
        if not isinstance(item, dict):
            continue
        zh = glossary.usable_key(item.get('Chinese'))
        en = item.get('ProposedEnglish')
        choice = expected.get(zh)
        if not choice or not isinstance(en, str):
            continue
        en = en.strip()
        if en and en != choice.english and len(en) <= 120:
            result.setdefault(zh, set()).add(en)
    return result


def _single_alternative(works, expected, alternatives, report):
    for key, options in alternatives.items():
        if len(options) != 1:
            continue
        choice = expected[key]
        old = next(iter(options))
        if choice.kind in ('character', 'convention'):
            continue
        if len(old.split()) < 2 or len(choice.english.split()) < 2:
            continue
        _correct(works, key, old, choice.english, expected, report)


def _inspect_paragraphs(work, expected, report):
    if work.parts is None or not work.parsed.marked:
        return
    source = work.zh
    applicable = coordination.relevant(expected, '\n'.join(source), limit=0)
    for marker, english in work.parsed.paragraphs.items():
        if marker <= 0 or marker >= len(source) or not english:
            continue
        matched = coordination.relevant(applicable, source[marker], limit=0)
        folded = english.casefold()
        for key, choice in matched.items():
            if choice.kind in ('character', 'convention'):
                continue
            if choice.english.casefold() in folded:
                continue
            report.paragraph_drift += 1
            if len(report.findings) < MAX_PARAGRAPH_FINDINGS:
                report.findings.append((work.chapter, marker, key, choice.english))


def reconcile(book, works, reply, provisional, candidates=None):
    report = Report()
    expected = dict(provisional or {})
    expected.update(coordination.permanent(book))
    source = '\n'.join('\n'.join(w.zh) for w in works if w.parts is not None)
    reply.term_actions = _filter(reply.term_actions, expected, works, source, report)
    reply.character_actions = _filter(reply.character_actions, expected, works, source, report, True)
    _single_alternative(works, expected, _alternatives(candidates, expected), report)
    for work in works:
        _inspect_paragraphs(work, expected, report)
    for chapter, marker, key, english in report.findings[:MAX_EXAMPLES]:
        report.warn(f'Chapter {chapter} ⟦{marker}⟧: verify {key} → {english}')
    return report

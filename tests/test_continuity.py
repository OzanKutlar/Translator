"""Evidence validation and chronological character context tests."""

import json
import unittest

from booktl import continuity
from booktl.workpool import PageEntry


def page(chapter, body='艾琳是我的妹妹。'):
    return PageEntry(chapter, chapter, f'Chapter {chapter}', f'第{chapter}章 测试\n{body}\n')


def response(chapter=10, evidence='艾琳是我的妹妹。'):
    return json.dumps({'candidateTerms': [], 'continuityHints': [
        {'Chinese': '艾琳', 'Kind': 'relationship', 'Value': 'The speaker identifies Irene as his younger sister.', 'Evidence': evidence, 'Chapter': chapter}
    ]}, ensure_ascii=False)


class ContinuityTests(unittest.TestCase):
    def test_supported_quote(self):
        hints, rejected = continuity.parse_hints(response(), [page(10)], 1)
        self.assertEqual(len(hints), 1)
        self.assertEqual(rejected, 0)

    def test_invented_quote_rejected(self):
        hints, rejected = continuity.parse_hints(response(evidence='艾琳是王国的公主。'), [page(10)], 1)
        self.assertEqual(hints, ())
        self.assertEqual(rejected, 1)

    def test_wrong_chapter_rejected(self):
        hints, rejected = continuity.parse_hints(response(chapter=99), [page(10)], 1)
        self.assertEqual(hints, ())
        self.assertEqual(rejected, 1)

    def test_future_information_excluded(self):
        hints, _ = continuity.parse_hints(response(), [page(10)], 1)
        self.assertEqual(continuity.select(hints, [page(9)]), ())
        self.assertEqual(continuity.select(hints, [page(10)]), ())
        self.assertEqual(len(continuity.select(hints, [page(11)])), 1)

    def test_unrelated_character_excluded(self):
        hints, _ = continuity.parse_hints(response(), [page(10)], 1)
        self.assertEqual(continuity.select(hints, [page(11, '张三走了进来。')]), ())

    def test_cancellation_releases_hints(self):
        store = continuity.ContinuityStore()
        hints, _ = continuity.parse_hints(response(), [page(10)], 1)
        store.publish('book', 1, hints)
        self.assertIn('艾琳', store.context('book', 2, [page(11)]))
        store.discard('book', 1)
        self.assertEqual(store.context('book', 2, [page(11)]), '')

    def test_confirmed_hints_are_book_specific(self):
        store = continuity.ContinuityStore()
        hints, _ = continuity.parse_hints(response(), [page(10)], 1)
        store.publish('book', 1, hints)
        store.confirm('book', 1, [10])
        self.assertIn('艾琳', store.context('book', 2, [page(11)]))
        self.assertEqual(store.context('another', 2, [page(11)]), '')

    def test_failed_chapter_does_not_confirm_evidence(self):
        store = continuity.ContinuityStore()
        hints, _ = continuity.parse_hints(response(), [page(10)], 1)
        store.publish('book', 1, hints)
        store.confirm('book', 1, [11])
        self.assertEqual(store.context('book', 2, [page(12)]), '')

    def test_unidentified_chapter_gets_no_hints(self):
        hints, _ = continuity.parse_hints(response(), [page(10)], 1)
        unknown = PageEntry(12, None, 'Unknown', '艾琳走了进来。')
        self.assertEqual(continuity.select(hints, [unknown]), ())


if __name__ == '__main__':
    unittest.main()

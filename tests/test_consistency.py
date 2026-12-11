"""Tests for source-aligned correction of competing terminology."""

import tempfile
import unittest

from booktl import consistency, coordination, glossary, parsing, qa, segments


class ConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.book = self.tmp.name
        self.choices = {'血魔印': coordination.Decision('血魔印', 'Blood Demon Seal', 'item', 1, 1)}

    def tearDown(self):
        self.tmp.cleanup()

    def work(self, zh='他解开了血魔印。', en='He released the Blood Fiend Mark.'):
        raw = '第2章 测试\n' + zh
        text = '⟦0⟧ # Chapter 2: Test\n\n⟦1⟧ ' + en + '\n\n[[Chapter 3]]'
        entry = {'chapterNo': 'Chapter 2', 'content': text, 'notes': []}
        work = qa.ChapterWork(entry, 2, text, segments.split_page(raw), [])
        work.refresh()
        return work

    def reply(self, zh='血魔印', en='Blood Fiend Mark'):
        return parsing.ParsedReply(chapters=[], term_actions=[{'action': 'AddTerm', 'Chinese': zh, 'English': en, 'Type': 'item'}])

    def test_exact_competing_rendering_is_corrected(self):
        work = self.work()
        reply = self.reply()
        report = consistency.reconcile(self.book, [work], reply, self.choices)
        self.assertEqual(report.corrected, 1)
        self.assertIn('Blood Demon Seal', work.text)
        self.assertNotIn('Blood Fiend Mark', work.text)
        self.assertEqual(reply.term_actions[0]['English'], 'Blood Demon Seal')
        self.assertIn('[[Chapter 3]]', work.text)
        self.assertIn('⟦1⟧', work.text)

    def test_unrelated_paragraph_is_not_changed(self):
        work = self.work('他站了起来。')
        before = work.text
        reply = self.reply()
        report = consistency.reconcile(self.book, [work], reply, self.choices)
        self.assertEqual(work.text, before)
        self.assertEqual(report.corrected, 0)
        self.assertEqual(reply.term_actions, [])

    def test_ambiguous_occurrences_are_not_rewritten(self):
        work = self.work(en='Blood Fiend Mark and Blood Fiend Mark.')
        before = work.text
        report = consistency.reconcile(self.book, [work], self.reply(), self.choices)
        self.assertEqual(work.text, before)
        self.assertTrue(report.warnings)

    def test_user_override_supersedes_provisional(self):
        glossary.add_user_term(self.book, '血魔印', 'Crimson Seal')
        work = self.work()
        consistency.reconcile(self.book, [work], self.reply(), self.choices)
        self.assertIn('Crimson Seal', work.text)

    def test_notes_are_preserved(self):
        work = self.work()
        note = {'kind': 'culture', 'text': '(TN: Original note.)', 'afterId': 1}
        work.notes.append(note)
        consistency.reconcile(self.book, [work], self.reply(), self.choices)
        self.assertEqual(work.notes, [note])

    def test_scout_alternative_corrected_without_registration(self):
        work = self.work()
        reply = parsing.ParsedReply(chapters=[])
        candidates = [{'Chinese': '血魔印', 'ProposedEnglish': 'Blood Fiend Mark', 'Type': 'item'}]
        report = consistency.reconcile(self.book, [work], reply, self.choices, candidates)
        self.assertEqual(report.corrected, 1)
        self.assertIn('Blood Demon Seal', work.text)

    def test_missing_rendering_reported_by_paragraph(self):
        work = self.work(en='He released the mysterious artifact.')
        reply = parsing.ParsedReply(chapters=[])
        report = consistency.reconcile(self.book, [work], reply, self.choices)
        self.assertEqual(report.paragraph_drift, 1)
        self.assertEqual(report.findings[0], (2, 1, '血魔印', 'Blood Demon Seal'))

    def test_correct_rendering_has_no_paragraph_drift(self):
        work = self.work(en='He released the Blood Demon Seal.')
        reply = parsing.ParsedReply(chapters=[])
        report = consistency.reconcile(self.book, [work], reply, self.choices)
        self.assertEqual(report.paragraph_drift, 0)

    def test_ambiguous_alternatives_are_not_guessed(self):
        work = self.work()
        before = work.text
        reply = parsing.ParsedReply(chapters=[])
        candidates = [
            {'Chinese': '血魔印', 'ProposedEnglish': 'Blood Fiend Mark'},
            {'Chinese': '血魔印', 'ProposedEnglish': 'Demonic Blood Imprint'},
        ]
        report = consistency.reconcile(self.book, [work], reply, self.choices, candidates)
        self.assertEqual(report.corrected, 0)
        self.assertEqual(work.text, before)

    def test_unsupported_registration_is_rejected(self):
        work = self.work()
        reply = self.reply('不存在的术语', 'Invented Term')
        report = consistency.reconcile(self.book, [work], reply, self.choices)
        self.assertEqual(report.rejected, 1)
        self.assertEqual(reply.term_actions, [])


if __name__ == '__main__':
    unittest.main()

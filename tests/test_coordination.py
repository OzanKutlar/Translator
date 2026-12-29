"""Regression tests for concurrent translation coordination."""

import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from booktl import characters, coordination, glossary, parsing, prompts
from booktl.cancel import ApiCancelled, CancelToken
from booktl.workpool import PageEntry


def page(n, term='血魔印'):
    return PageEntry(n, n, f'Chapter {n}', f'第{n}章 测试\n他拿出了{term}。\n')


def proposal(en, zh='血魔印', kind='item'):
    return {'Chinese': zh, 'ProposedEnglish': en, 'Type': kind}


class CoordinationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.book = self.tmp.name
        self.co = coordination.Coordinator()

    def tearDown(self):
        self.tmp.cleanup()

    def register(self, n, zh='血魔印'):
        self.co.register(n, self.book, [page(n, zh)])

    def send(self, n, en, token=None):
        return self.co.publish(n, [page(n)], [proposal(en)], {}, token or CancelToken())

    def test_reverse_scout_completion(self):
        for n in (1, 2, 3):
            self.register(n)
        with ThreadPoolExecutor(max_workers=3) as pool:
            last = pool.submit(self.send, 3, 'Blood Devil Imprint')
            middle = pool.submit(self.send, 2, 'Blood Fiend Mark')
            first = self.send(1, 'Blood Demon Seal')
            self.assertEqual(first['血魔印'].english, 'Blood Demon Seal')
            self.assertEqual(middle.result(timeout=3)['血魔印'].english, 'Blood Demon Seal')
            self.assertEqual(last.result(timeout=3)['血魔印'].english, 'Blood Demon Seal')

    def test_missed_candidate_is_inherited(self):
        self.register(1)
        self.register(2)
        self.send(1, 'Blood Demon Seal')
        result = self.co.publish(2, [page(2)], [], {}, CancelToken())
        self.assertEqual(result['血魔印'].english, 'Blood Demon Seal')

    def test_established_user_override_wins(self):
        self.register(1)
        self.register(2)
        self.send(1, 'Blood Demon Seal')
        ok, _ = glossary.add_user_term(self.book, '血魔印', 'Scarlet Seal')
        self.assertTrue(ok)
        self.assertEqual(self.send(2, 'Other')['血魔印'].english, 'Scarlet Seal')

    def test_prior_usage_does_not_lock_scout_guess(self):
        self.register(1)
        result = self.co.publish(1, [page(1)], [proposal('Wrong Guess')], {'血魔印': 1}, CancelToken())
        self.assertNotIn('血魔印', result)

    def test_historical_dependency_reloads_permanent_term(self):
        self.register(1)
        self.register(2)
        self.co.publish(1, [page(1)], [proposal('Wrong Guess')], {'血魔印': 1}, CancelToken())
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.send, 2, 'Another Guess')
            glossary.add_user_term(self.book, '血魔印', 'Recovered Name')
            self.co.release(1)
            self.assertEqual(future.result(timeout=3)['血魔印'].english, 'Recovered Name')

    def test_failure_unblocks_waiting_scout(self):
        self.register(1)
        self.register(2)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.send, 2, 'New Name')
            self.co.release(1)
            self.assertEqual(future.result(timeout=3)['血魔印'].english, 'New Name')

    def test_cancel_interrupts_wait(self):
        self.register(1)
        self.register(2)
        token = CancelToken()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.send, 2, 'Name', token)
            token.cancel()
            self.co.release(2)
            with self.assertRaises(ApiCancelled):
                future.result(timeout=3)

    def test_ordered_commit(self):
        self.register(1)
        self.register(2)
        self.send(1, 'Seal')
        self.send(2, 'Mark')
        started = threading.Event()
        def commit():
            started.set()
            return self.co.wait_commit(2, CancelToken())
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(commit)
            self.assertTrue(started.wait(2))
            self.assertFalse(future.done())
            self.co.release(1)
            self.assertEqual(future.result(timeout=3)['血魔印'].english, 'Seal')

    def test_no_permanent_scout_writes(self):
        self.register(1)
        self.send(1, 'Seal')
        self.co.release(1)
        self.assertFalse(os.path.exists(glossary.glossary_path(self.book)))
        self.assertEqual(self.co.snapshot(self.book), [])

    def test_unrelated_pages_do_not_receive_proposals(self):
        self.register(1)
        self.register(2, '其他名字')
        self.send(1, 'Seal')
        result = self.co.publish(2, [page(2, '其他名字')], [], {}, CancelToken())
        self.assertNotIn('血魔印', result)

    def test_expanded_scout(self):
        raw = json.dumps({'candidateTerms': [], 'candidateCharacters': [proposal('Irene', '艾琳')], 'candidateConventions': [proposal('Ding!', '叮咚')]})
        entries, error = parsing.parse_coordinated_scout(raw)
        self.assertIsNone(error)
        self.assertEqual([e['Type'] for e in entries], ['character', 'convention'])

    def test_followup_preserves_prefix(self):
        scout = prompts.build_scout_conversation(self.book, '血魔印', coordinated=True)
        reply = '{"candidateTerms":[]}'
        result = prompts.build_translation_followup(scout, reply, coordinated_context='SHARED CHOICE')
        self.assertEqual(result[:len(scout)], scout)
        self.assertIn('SHARED CHOICE', result[-1]['content'])
        self.assertLess(result[-1]['content'].index('SHARED CHOICE'), result[-1]['content'].index(prompts.TRANSLATE_NOW))

    def test_concurrent_character_additions_survive(self):
        def add(i):
            return characters.process_character_actions(self.book, [{'action': 'AddChar', 'Chinese': f'角色{i}', 'English': f'Person {i}', 'Description': 'Test'}])
        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(add, range(30)))
        self.assertTrue(all(not r['failed'] for r in outcomes))
        self.assertEqual(len(characters.load_characters(self.book)), 30)

    def test_conflicting_character_does_not_create_orphan(self):
        for name in ('Irene', 'Eileen'):
            characters.process_character_actions(self.book, [{'action': 'AddChar', 'Chinese': '艾琳', 'English': name}])
        self.assertEqual(characters.name_map(self.book)['艾琳'], 'Irene')
        self.assertFalse(os.path.exists(os.path.join(self.book, 'Characters', 'Eileen.md')))

    def test_corrupt_character_database_is_preserved(self):
        folder = os.path.join(self.book, 'Characters')
        os.makedirs(folder)
        path = os.path.join(folder, 'Characters.json')
        with open(path, 'w', encoding='utf-8') as stream:
            stream.write('broken')
        result = characters.process_character_actions(self.book, [{'action': 'AddChar', 'Chinese': '艾琳', 'English': 'Irene'}])
        self.assertTrue(result['failed'])
        with open(path, encoding='utf-8') as stream:
            self.assertEqual(stream.read(), 'broken')

    def test_on_wait_reports_publish_and_historical_waits(self): 
        self.register(1)
        self.register(2)
        notices = []
        publish_notified = threading.Event()
        historical_notified = threading.Event()

        def on_wait(reason, batches, terms):
            notices.append((reason, batches, terms))
            if reason == 'publish':
                publish_notified.set()
            elif reason == 'historical':
                historical_notified.set()

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                self.co.publish, 2, [page(2)], [proposal('Another Guess')], {}, CancelToken(), on_wait
            )
            self.assertTrue(publish_notified.wait(2))
            self.co.publish(1, [page(1)], [proposal('Wrong Guess')], {'血魔印': 1}, CancelToken())
            self.assertTrue(historical_notified.wait(2))
            glossary.add_user_term(self.book, '血魔印', 'Recovered Name')
            self.co.release(1)
            self.assertEqual(future.result(timeout=3)['血魔印'].english, 'Recovered Name')
        self.assertEqual(notices, [
            ('publish', (1,), ()),
            ('historical', (1,), ('血魔印',)),
        ])

    def test_pre_established_term_does_not_block_in_historical_wait(self):
        self.register(1)
        self.register(2)
        notices = []
        self.co.publish(1, [page(1)], [proposal('Wrong Guess')], {'血魔印': 1}, CancelToken())
        ok, _ = glossary.add_user_term(self.book, '血魔印', 'Locked Seal')
        self.assertTrue(ok)
        result = self.co.publish(
            2, [page(2)], [proposal('Another Guess')], {}, CancelToken(),
            lambda reason, batches, terms: notices.append((reason, batches, terms)),
        )
        self.assertEqual(result['血魔印'].english, 'Locked Seal')
        self.assertEqual(notices, [])


if __name__ == '__main__':
    unittest.main()

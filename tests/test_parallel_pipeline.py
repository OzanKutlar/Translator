"""Full pipeline integration tests using controlled concurrent API responses."""

import json
import os
import re
import tempfile
import threading
import time
import unittest

from booktl import glossary
from booktl.cancel import ApiCancelled
from booktl.client import ApiError
from booktl.config import Config
from booktl.pipeline import Pipeline


def raw_page(chapter):
    return f'第{chapter}章 测试\n他解开了血魔印。\n'


class ConcurrentClient:
    def __init__(self, block_first=False, fail_first=False, miss_scout=False):
        self.lock = threading.Lock()
        self.release = threading.Event()
        self.first_started = threading.Event()
        self.second_finished = threading.Event()
        self.later_started = threading.Event()
        self.block_first = block_first
        self.fail_first = fail_first
        self.miss_scout = miss_scout
        self.calls = []
        self.followups = {}

    def _wait_first(self, cancel):
        for _ in range(500):
            if cancel is not None and cancel.is_cancelled:
                raise ApiCancelled('Cancelled scripted translation')
            if self.release.wait(0.02):
                return
        raise ApiError('Test did not release first translation')

    def chat(self, cfg, messages, max_tokens=None, cancel=None, label=None):
        label = label or ''
        match = re.search(r'Batch #(\d+)', label)
        if not match:
            raise ApiError(f'Unexpected request: {label}')
        batch = int(match.group(1))
        with self.lock:
            self.calls.append(label)
        if 'Term query' in label:
            if batch == 1 and self.fail_first:
                raise ApiError('Intentional first scout failure')
            choice = 'Blood Demon Seal' if batch == 1 else 'Blood Fiend Mark'
            items = [] if self.miss_scout and batch > 1 else [
                {'Chinese': '血魔印', 'ProposedEnglish': choice, 'Type': 'item'}
            ]
            return json.dumps({'candidateTerms': items, 'candidateCharacters': [], 'candidateConventions': [], 'continuityHints': []}), {'total_tokens': 10}
        if 'Translation' not in label:
            raise ApiError(f'Unexpected request: {label}')
        with self.lock:
            self.followups[batch] = messages[-1]['content']
        if batch == 1:
            self.first_started.set()
            if self.block_first:
                self._wait_first(cancel)
        if batch >= 3:
            self.later_started.set()
        if cancel is not None and cancel.is_cancelled:
            raise ApiCancelled('Cancelled scripted translation')
        choice = 'Blood Demon Seal' if batch == 1 else 'Blood Fiend Mark'
        chapter = batch
        data = {
            'chapters': [{'chapterNo': f'Chapter {chapter}', 'content': f'⟦0⟧ # Chapter {chapter}: Test\n\n⟦1⟧ He released the {choice}.\n\n[[Chapter {chapter + 1}]]', 'notes': []}],
            'termActions': [{'action': 'AddTerm', 'Chinese': '血魔印', 'English': choice, 'Type': 'item'}],
            'characterActions': [], 'arcEnds': [], 'sourceFixes': [], 'continuity': [],
        }
        if batch == 2:
            self.second_finished.set()
        return json.dumps(data, ensure_ascii=False), {'total_tokens': 25}


class ParallelPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.book = self.tmp.name
        self.pipeline = None
        self.client = None

    def tearDown(self):
        if self.client is not None:
            self.client.release.set()
        if self.pipeline is not None:
            self.pipeline.shutdown(drain=True, timeout=10)
            for worker in list(self.pipeline._workers.values()):
                worker.join(timeout=3)
        self.tmp.cleanup()

    def start(self, count, workers=2, **options):
        cfg = Config()
        cfg.model = 'test-model'
        cfg.batch_size = 1
        cfg.concurrency = workers
        cfg.term_lookup = True
        cfg.coordination = True
        cfg.repair = True
        cfg.set_book(self.book, 'Concurrent Book')
        self.client = ConcurrentClient(**options)
        self.pipeline = Pipeline(cfg, self.client)
        for n in range(1, count + 1):
            entry = self.pipeline.pool.make_entry(n, f'Chapter {n}', raw_page(n))
            self.pipeline.pool.add([entry])
        self.pipeline.start()

    def wait_for(self, predicate, timeout=8):
        deadline = time.monotonic() + timeout
        for _ in range(1000):
            if predicate():
                return True
            if time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        return predicate()

    def chapter(self, n):
        with open(os.path.join(self.book, f'Chapter {n}.md'), encoding='utf-8') as stream:
            return stream.read()

    def test_out_of_order_result_is_buffered(self):
        self.start(4, block_first=True)
        self.assertTrue(self.client.first_started.wait(4))
        self.assertTrue(self.client.second_finished.wait(4))
        self.assertTrue(self.wait_for(lambda: self.pipeline.queue_counts()['waiting_commit'] > 0))
        self.assertFalse(os.path.exists(os.path.join(self.book, 'Chapter 2.md')))
        self.assertTrue(self.client.later_started.wait(4))
        self.client.release.set()
        self.assertTrue(self.pipeline.wait_until_idle(12))
        self.assertEqual(self.pipeline.counters['chapters_saved'], 4)
        self.assertEqual(self.pipeline.queue_counts()['waiting_commit'], 0)
        self.assertEqual(self.pipeline.coordination_view(), [])

    def test_later_prompts_receive_earlier_choice(self):
        self.start(3, workers=3, block_first=True)
        self.assertTrue(self.client.second_finished.wait(4))
        self.assertIn('Blood Demon Seal', self.client.followups[2])
        self.client.release.set()
        self.assertTrue(self.pipeline.wait_until_idle(12))
        self.assertEqual(glossary.spelling_map(glossary.load_terms(self.book))['血魔印'], 'Blood Demon Seal')
        for chapter in range(1, 4):
            text = self.chapter(chapter)
            self.assertIn('Blood Demon Seal', text)
            self.assertNotIn('Blood Fiend Mark', text)

    def test_scout_miss_reuses_existing_choice(self):
        self.start(2, block_first=True, miss_scout=True)
        self.assertTrue(self.client.second_finished.wait(4))
        self.assertIn('Blood Demon Seal', self.client.followups[2])
        self.client.release.set()
        self.assertTrue(self.pipeline.wait_until_idle(12))
        self.assertIn('Blood Demon Seal', self.chapter(2))

    def test_failure_releases_later_batches(self):
        self.start(4, workers=3, fail_first=True)
        self.assertTrue(self.pipeline.wait_until_idle(12))
        self.assertEqual(self.pipeline.counters['chapters_saved'], 3)
        self.assertIn('1', self.pipeline.problems()[1])
        self.assertEqual(self.pipeline.coordination_view(), [])

    def test_cancel_restores_buffered_and_running_pages(self):
        self.start(3, block_first=True)
        self.assertTrue(self.client.second_finished.wait(4))
        self.assertTrue(self.wait_for(lambda: self.pipeline.queue_counts()['waiting_commit'] >= 1))
        self.pipeline.set_auto_dispatch(False)
        self.pipeline.cancel()
        self.client.release.set()
        self.assertTrue(self.wait_for(lambda: self.pipeline.queue_counts()['in_flight_batches'] == 0))
        self.assertEqual(self.pipeline.queue_counts()['pending'], 3)
        self.assertEqual(self.pipeline.queue_counts()['waiting_commit'], 0)
        self.assertEqual(self.pipeline.coordination_view(), [])
        self.assertFalse(os.path.exists(os.path.join(self.book, 'Chapter 1.md')))
        self.assertFalse(os.path.exists(os.path.join(self.book, 'Chapter 2.md')))

    def test_user_override_during_translation_wins(self):
        self.start(2, block_first=True)
        self.assertTrue(self.client.second_finished.wait(4))
        ok, _ = glossary.add_user_term(self.book, '血魔印', 'Crimson Demon Seal')
        self.assertTrue(ok)
        self.client.release.set()
        self.assertTrue(self.pipeline.wait_until_idle(12))
        for chapter in (1, 2):
            self.assertIn('Crimson Demon Seal', self.chapter(chapter))

    def test_dynamic_concurrency(self):
        self.start(8, workers=2, block_first=True)
        self.assertTrue(self.client.first_started.wait(4))
        self.pipeline.set_concurrency(4)
        self.assertTrue(self.client.second_finished.wait(4))
        self.client.release.set()
        self.assertTrue(self.pipeline.wait_until_idle(15))
        self.assertEqual(self.pipeline.counters['chapters_saved'], 8)
        self.assertEqual(self.pipeline.counters['failures'], 0)

    def test_sixteen_workers_have_consistent_results(self):
        self.start(32, workers=16, block_first=True)
        self.assertTrue(self.client.first_started.wait(4))
        self.assertTrue(self.client.second_finished.wait(4))
        self.client.release.set()
        self.assertTrue(self.pipeline.wait_until_idle(25))
        self.assertEqual(self.pipeline.counters['chapters_saved'], 32)
        self.assertEqual(self.pipeline.counters['failures'], 0)
        self.assertEqual(self.pipeline.queue_counts()['waiting_commit'], 0)
        self.assertEqual(self.pipeline.coordination_view(), [])
        for chapter in range(1, 33):
            self.assertIn('Blood Demon Seal', self.chapter(chapter))


if __name__ == '__main__':
    unittest.main()

"""Batched historical character scanning and rejection diagnostics."""

import json
import re
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from booktl import knowledge, knowledge_scan


def raw_page(chapter):
    return f"第{chapter}章 测试\n林枫进入了第{chapter}座大厅。\n"


def source_line(chapter):
    return f"林枫进入了第{chapter}座大厅。"


def observation(chapter):
    return {
        "Chinese": "林枫",
        "Kind": "event",
        "Subject": "Arrival",
        "Value": f"Entered hall {chapter}.",
        "Evidence": source_line(chapter),
        "Chapter": chapter,
    }


class FakeClient:
    def __init__(self, split_first=False):
        self.calls = []
        self.lock = threading.Lock()
        self.split_first = split_first

    def chat(self, cfg, messages, cancel=None, label=None, max_tokens=None):
        chapters = tuple(int(number) for number in re.findall(r"^=== CHAPTER (\d+) ===$", messages[-1]["content"], re.MULTILINE))
        with self.lock:
            self.calls.append(chapters)
        if self.split_first and chapters == (1, 2):
            return '{"chapters": []}', {"total_tokens": 10}
        return json.dumps({"chapters": [
            {"chapter": chapter, "characterKnowledge": [observation(chapter)]}
            for chapter in chapters
        ]}, ensure_ascii=False), {"total_tokens": 10}


class PackingTests(unittest.TestCase):
    def test_twenty_five_chapters_use_three_batches(self):
        batches, skipped = knowledge_scan.pack_batches({n: raw_page(n) for n in range(1, 26)}, 10)
        self.assertEqual([len(batch) for batch in batches], [10, 10, 5])
        self.assertEqual(skipped, [])

    def test_batch_size_one_is_supported(self):
        batches, _ = knowledge_scan.pack_batches({n: raw_page(n) for n in range(1, 4)}, 1)
        self.assertEqual([len(batch) for batch in batches], [1, 1, 1])

    def test_source_character_budget_splits_batches(self):
        with patch.object(knowledge, "MAX_SCAN_CHARS", 100):
            batches, skipped = knowledge_scan.pack_batches({n: raw_page(n) for n in range(1, 4)}, 10)
        self.assertEqual([len(batch) for batch in batches], [1, 1, 1])
        self.assertEqual(skipped, [])

    def test_oversized_chapter_is_reported(self):
        with patch.object(knowledge, "MAX_SCAN_CHARS", 100):
            batches, skipped = knowledge_scan.pack_batches({1: raw_page(1) + "很长的文字" * 100}, 10)
        self.assertEqual(batches, [])
        self.assertEqual(skipped[0].chapter, 1)
        self.assertIn("exceeds", skipped[0].error)

    def test_worker_count_respects_configuration(self):
        self.assertEqual(knowledge_scan.worker_count(3, 5), 3)
        self.assertEqual(knowledge_scan.worker_count(3, 2), 2)
        self.assertEqual(knowledge_scan.worker_count(3, 0), 0)


class ReplyTests(unittest.TestCase):
    def test_empty_chapter_result_is_valid(self):
        raw = '{"chapters": [{"chapter": 1, "characterKnowledge": []}]}'
        self.assertEqual(knowledge_scan.parse_reply(raw, [1]), {1: knowledge_scan.ScanChapter([], [])})

    def test_name_candidates_are_retained(self):
        candidate = {"Chinese": "林枫", "English": "Lin Feng", "SourceId": 1}
        raw = json.dumps({"chapters": [{"chapter": 1, "characterKnowledge": [], "nameCandidates": [candidate]}]})
        reply = knowledge_scan.parse_reply(raw, [1])
        self.assertEqual(reply[1].name_candidates, [candidate])

    def test_missing_chapter_rejected(self):
        with self.assertRaises(knowledge_scan.InvalidScanReply):
            knowledge_scan.parse_reply('{"chapters": [{"chapter": 1, "characterKnowledge": []}]}', [1, 2])

    def test_duplicate_chapter_rejected(self):
        raw = '{"chapters": [{"chapter": 1, "characterKnowledge": []}, {"chapter": 1, "characterKnowledge": []}]}'
        with self.assertRaises(knowledge_scan.InvalidScanReply):
            knowledge_scan.parse_reply(raw, [1, 2])

    def test_unexpected_chapter_rejected(self):
        raw = '{"chapters": [{"chapter": 99, "characterKnowledge": []}]}'
        with self.assertRaises(knowledge_scan.InvalidScanReply):
            knowledge_scan.parse_reply(raw, [1])

    def test_batch_prompt_contains_explicit_chapter_boundaries(self):
        batches, _ = knowledge_scan.pack_batches({1: raw_page(1), 2: raw_page(2)}, 10)
        messages = knowledge_scan.build_messages(batches[0])
        self.assertIn("=== CHAPTER 1 ===", messages[-1]["content"])
        self.assertIn("=== CHAPTER 2 ===", messages[-1]["content"])
        self.assertIn("=== END CHAPTER 2 ===", messages[-1]["content"])
        self.assertIn("⟦1⟧ 林枫", messages[-1]["content"])

    def test_existing_english_reference_is_included(self):
        context = {1: {1: "Lin Feng entered the hall."}}
        batches, _ = knowledge_scan.pack_batches({1: raw_page(1)}, 10, context)
        messages = knowledge_scan.build_messages(batches[0], context)
        self.assertIn("EXISTING ENGLISH NAME REFERENCES", messages[-1]["content"])
        self.assertIn("⟦1⟧ EN: Lin Feng entered the hall.", messages[-1]["content"])


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.book = self._tmp.name
        self.cfg = SimpleNamespace(concurrency=3, batch_size=10)

    def tearDown(self):
        self._tmp.cleanup()

    def test_twenty_five_chapters_require_three_calls(self):
        client = FakeClient()
        batches, _ = knowledge_scan.pack_batches({n: raw_page(n) for n in range(1, 26)}, self.cfg.batch_size)
        usage = []
        results = knowledge_scan.run(client, self.cfg, self.book, batches, on_usage=usage.append)
        self.assertEqual(len(client.calls), 3)
        self.assertEqual(len(usage), 3)
        self.assertEqual(len(results), 25)
        self.assertEqual(sum(item.result.added for item in results), 25)
        self.assertEqual(len(knowledge.history(self.book, ["林枫"])), 25)

    def test_batches_can_run_concurrently(self):
        barrier = threading.Barrier(3, timeout=5)

        class ConcurrentClient(FakeClient):
            def chat(self, *args, **kwargs):
                barrier.wait()
                return super().chat(*args, **kwargs)

        client = ConcurrentClient()
        batches, _ = knowledge_scan.pack_batches({n: raw_page(n) for n in range(1, 4)}, 1)
        results = knowledge_scan.run(client, self.cfg, self.book, batches)
        self.assertEqual(len(client.calls), 3)
        self.assertTrue(all(item.result is not None for item in results))

    def test_only_malformed_batch_is_split(self):
        client = FakeClient(split_first=True)
        batches, _ = knowledge_scan.pack_batches({n: raw_page(n) for n in range(1, 5)}, 2)
        results = knowledge_scan.run(client, self.cfg, self.book, batches)
        self.assertCountEqual(client.calls, [(1, 2), (3, 4), (1,), (2,)])
        self.assertEqual(sum(item.result.added for item in results), 4)
        self.assertEqual(len(knowledge.history(self.book, ["林枫"])), 4)

    def test_rescan_deduplicates_existing_observations(self):
        client = FakeClient()
        batches, _ = knowledge_scan.pack_batches({1: raw_page(1), 2: raw_page(2)}, 10)
        knowledge_scan.run(client, self.cfg, self.book, batches)
        results = knowledge_scan.run(client, self.cfg, self.book, batches)
        self.assertEqual(sum(item.result.added for item in results), 0)
        self.assertEqual(sum(item.result.duplicates for item in results), 2)

    def test_observation_from_wrong_enclosing_chapter_is_rejected(self):
        class WrongChapterClient:
            def chat(self, cfg, messages, **kwargs):
                return json.dumps({"chapters": [{"chapter": 1, "characterKnowledge": [observation(2)]}]}), {}
        batches, _ = knowledge_scan.pack_batches({1: raw_page(1)}, 10)
        result = knowledge_scan.run(WrongChapterClient(), self.cfg, self.book, batches)[0].result
        self.assertEqual(result.rejected, 1)
        self.assertEqual(result.added, 0)
        self.assertIn(("Incorrect or missing chapter number", 1), result.reasons)

    def test_rejected_quote_has_specific_diagnostic(self):
        invalid = observation(1)
        invalid["Evidence"] = "林枫成为了皇帝。"
        result = knowledge.record(self.book, [invalid], {1: [source_line(1)]})
        self.assertEqual(result.rejected, 1)
        self.assertIn(("Evidence is not an exact quotation from the source chapter", 1), result.reasons)

    def test_rejection_reason_counts_are_aggregated(self):
        invalid = observation(1)
        invalid["Kind"] = "unsupported"
        result = knowledge.record(self.book, [invalid, invalid, observation(1)], {1: [source_line(1)]})
        self.assertEqual(result.added, 1)
        self.assertEqual(result.rejected, 2)
        self.assertEqual(result.reasons, (("Unsupported observation category", 2),))


if __name__ == "__main__":
    unittest.main()

"""Character knowledge persistence, evidence validation and chronological context tests."""

import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from booktl import characters, knowledge, parsing, prompts, review

CHINESE = "林枫"
SOURCE_1 = "林枫是林家的弟子。"
SOURCE_2 = "林枫突破到了筑基期。"
SOURCE_3 = "林枫拜入了青云宗。"


def observation(chapter=1, kind="affiliation", value="Member of the Lin Clan.", evidence=SOURCE_1, subject="Lin Clan"):
    return {
        "Chinese": CHINESE,
        "Kind": kind,
        "Subject": subject,
        "Value": value,
        "Evidence": evidence,
        "Chapter": chapter,
    }


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.book = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def _record(self, item=None):
        return knowledge.record(self.book, [item or observation()], {1: [SOURCE_1], 2: [SOURCE_2], 3: [SOURCE_3]})

    def test_missing_database_is_empty(self):
        self.assertEqual(knowledge.summaries(self.book), [])
        self.assertEqual(knowledge.history(self.book, [CHINESE]), [])
        self.assertFalse(os.path.exists(knowledge.knowledge_path(self.book)))

    def test_supported_observation_persists(self):
        result = self._record()
        self.assertEqual(result.added, 1)
        self.assertEqual(result.rejected, 0)
        entries = knowledge.history(self.book, [CHINESE])
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].chapter, 1)
        self.assertEqual(entries[0].evidence, SOURCE_1)

    def test_duplicate_observation_does_not_create_another_record(self):
        self._record()
        result = self._record()
        self.assertEqual(result.added, 0)
        self.assertEqual(result.duplicates, 1)
        self.assertEqual(len(knowledge.history(self.book, [CHINESE])), 1)

    def test_invented_evidence_rejected(self):
        result = self._record(observation(evidence="林枫是皇帝。"))
        self.assertEqual(result.rejected, 1)
        self.assertEqual(result.added, 0)
        self.assertFalse(os.path.exists(knowledge.knowledge_path(self.book)))

    def test_evidence_from_wrong_chapter_rejected(self):
        result = self._record(observation(chapter=2, evidence=SOURCE_1))
        self.assertEqual(result.rejected, 1)

    def test_evidence_without_character_name_rejected(self):
        item = observation(evidence="林家的弟子。")
        self.assertEqual(self._record(item).rejected, 1)

    def test_unknown_category_rejected(self):
        self.assertEqual(self._record(observation(kind="invented")).rejected, 1)

    def test_boolean_chapter_rejected(self):
        self.assertEqual(self._record(observation(chapter=True)).rejected, 1)

    def test_relationship_without_target_rejected(self):
        item = observation(kind="relationship", subject="")
        self.assertEqual(self._record(item).rejected, 1)

    def test_historical_snapshot_preserves_earlier_state(self):
        self._record()
        self._record(observation(chapter=2, kind="rank", value="Foundation Establishment", evidence=SOURCE_2, subject="Cultivation"))
        self._record(observation(chapter=3, value="Member of the Azure Cloud Sect.", evidence=SOURCE_3, subject="Sect"))
        snapshot = knowledge.history(self.book, [CHINESE], at=1)
        self.assertEqual(len(snapshot), 1)
        self.assertEqual(snapshot[0].value, "Member of the Lin Clan.")
        self.assertEqual(len(knowledge.history(self.book, [CHINESE])), 3)

    def test_prompt_uses_strictly_earlier_chapters(self):
        self._record()
        self._record(observation(chapter=3, value="Member of the Azure Cloud Sect.", evidence=SOURCE_3, subject="Sect"))
        context = knowledge.prompt_block(self.book, "林枫走了进来。", before=3)
        self.assertIn("Member of the Lin Clan.", context)
        self.assertNotIn("Azure Cloud Sect", context)
        self.assertIn("Azure Cloud Sect", knowledge.prompt_block(self.book, "林枫来了。", before=4))
        self.assertEqual(knowledge.prompt_block(self.book, "林枫来了。", before=1), "")

    def test_unknown_chapter_excludes_knowledge(self):
        self._record()
        self.assertIsNone(knowledge.earliest_chapter([10, None]))
        self.assertEqual(knowledge.prompt_block(self.book, "林枫来了。", before=None), "")

    def test_unrelated_character_excluded(self):
        self._record()
        self.assertEqual(knowledge.prompt_block(self.book, "张三走了进来。", before=2), "")

    def test_book_isolation(self):
        self._record()
        with tempfile.TemporaryDirectory() as other:
            self.assertEqual(knowledge.history(other, [CHINESE]), [])

    def test_parallel_observations_survive(self):
        def save(chapter):
            evidence = f"林枫获得了第{chapter}件宝物。"
            item = observation(chapter=chapter, kind="equipment", subject=f"Item {chapter}", value=f"Obtained item {chapter}.", evidence=evidence)
            return knowledge.record(self.book, [item], {chapter: [evidence]}).added
        with ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(save, range(1, 21)))
        self.assertEqual(sum(results), 20)
        self.assertEqual(len(knowledge.history(self.book, [CHINESE])), 20)

    def test_recording_does_not_modify_legacy_character_file(self):
        characters.process_character_actions(self.book, [{"action": "AddChar", "Chinese": CHINESE, "English": "Lin Feng", "Description": "Legacy description."}])
        path = os.path.join(self.book, "Characters", "Lin Feng.md")
        with open(path, "r", encoding="utf-8") as handle:
            original = handle.read()
        self._record()
        with open(path, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), original)

    def test_chapter_order_uses_earliest_not_first(self):
        self.assertEqual(knowledge.earliest_chapter([12, 5, 9]), 5)
        self.assertIsNone(knowledge.earliest_chapter([True, 5]))

    def test_scan_prompt_is_source_only(self):
        messages = knowledge.scan_messages(1, [SOURCE_1])
        self.assertIn("Authoritative chapter: 1", messages[-1]["content"])
        self.assertIn(SOURCE_1, messages[-1]["content"])
        self.assertIn("characterKnowledge", messages[0]["content"])


class KnowledgeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.book = self._tmp.name
        knowledge.record(self.book, [observation()], {1: [SOURCE_1]})
        knowledge.record(self.book, [observation(chapter=3, value="Future affiliation.", evidence=SOURCE_3)], {3: [SOURCE_3]})
        self.source = "⟦1⟧ 林枫走入大厅。"

    def tearDown(self):
        self._tmp.cleanup()

    def _assert_historical(self, messages):
        context = "\n".join(message["content"] for message in messages if message["role"] == "system")
        self.assertIn("HISTORICAL CHARACTER KNOWLEDGE", context)
        self.assertIn("Member of the Lin Clan.", context)
        self.assertNotIn("Future affiliation.", context)

    def test_translation_context(self):
        self._assert_historical(prompts.build_messages(self.book, self.source, chapter_numbers=[2]))

    def test_scout_context(self):
        for coordinated in (False, True):
            self._assert_historical(prompts.build_scout_conversation(self.book, self.source, coordinated=coordinated, chapter_numbers=[2]))

    def test_manual_context(self):
        result = prompts.build_manual_prompt(self.book, self.source, chapter_numbers=[2])
        self.assertIn("Member of the Lin Clan.", result)
        self.assertNotIn("Future affiliation.", result)

    def test_repair_context(self):
        self._assert_historical(prompts.build_repair_messages(self.book, "Translate missing paragraph.", self.source, chapter_numbers=[2]))

    def test_shared_review_context(self):
        result = prompts.book_context(self.book, self.source, chapter_numbers=[2])
        self.assertIn("Member of the Lin Clan.", result)
        self.assertNotIn("Future affiliation.", result)

    def test_undated_profile_is_not_sent_to_historical_prompt(self):
        characters.process_character_actions(self.book, [{"action": "AddChar", "Chinese": CHINESE, "English": "Lin Feng", "Description": "Secret identity revealed in Chapter 100."}])
        result = prompts.book_context(self.book, self.source, chapter_numbers=[2])
        self.assertIn("Lin Feng", result)
        self.assertNotIn("Secret identity revealed", result)

    def test_unknown_batch_chapter_omits_all_historical_knowledge(self):
        result = prompts.book_context(self.book, self.source, chapter_numbers=[2, None])
        self.assertNotIn("HISTORICAL CHARACTER KNOWLEDGE", result)

    def test_new_response_field_parses(self):
        reply = parsing.parse_reply(json.dumps({"chapters": [], "characterKnowledge": [observation()]}))
        self.assertIsNone(reply.error)
        self.assertEqual(reply.character_knowledge, [observation()])

    def test_old_response_remains_compatible(self):
        reply = parsing.parse_reply('{"chapters": [], "characterActions": []}')
        self.assertIsNone(reply.error)
        self.assertEqual(reply.character_knowledge, [])

    def test_invalid_response_field_becomes_empty(self):
        reply = parsing.parse_reply('{"chapters": [], "characterKnowledge": "invalid"}')
        self.assertIsNone(reply.error)
        self.assertEqual(reply.character_knowledge, [])


if __name__ == "__main__":
    unittest.main()

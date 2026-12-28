"""Tests for name recovery and paragraph-referenced character evidence."""

import os
import tempfile
import unittest

from booktl import character_names, characters, commands, knowledge, segments

CHINESE = "林枫"
SOURCE = "林枫进入了大厅。"
ENGLISH = "Lin Feng entered the hall."


def name_candidate(english="Lin Feng", source_id=1):
    return {"Chinese": CHINESE, "English": english, "SourceId": source_id}


def observation(source_id=1):
    return {"Chinese": CHINESE, "Kind": "event", "Subject": "Arrival", "Value": "Entered the hall.",
            "Chapter": 1, "SourceId": source_id}


class ParagraphEvidenceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.book = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_evidence_retrieved_from_source_paragraph(self):
        result = knowledge.record(self.book, [observation()], {1: [SOURCE]})
        self.assertEqual(result.added, 1)
        saved = knowledge.history(self.book, [CHINESE])[0]
        self.assertEqual(saved.evidence, SOURCE)

    def test_invalid_source_reference_rejected(self):
        result = knowledge.record(self.book, [observation(99)], {1: [SOURCE]})
        self.assertEqual(result.rejected, 1)
        self.assertIn(("Invalid source paragraph reference", 1), result.reasons)

    def test_boolean_reference_rejected(self):
        result = knowledge.record(self.book, [observation(True)], {1: [SOURCE]})
        self.assertEqual(result.rejected, 1)

    def test_name_must_occur_in_referenced_paragraph(self):
        result = knowledge.record(self.book, [observation()], {1: ["张三进入了大厅。"]})
        self.assertEqual(result.rejected, 1)
        self.assertIn(("Referenced paragraph does not contain the character name", 1), result.reasons)

    def test_legacy_exact_quotation_still_supported(self):
        item = observation()
        del item["SourceId"]
        item["Evidence"] = SOURCE
        self.assertEqual(knowledge.record(self.book, [item], {1: [SOURCE]}).added, 1)

    def test_incorrect_optional_quotation_uses_original_paragraph(self):
        item = observation()
        item["Evidence"] = "林枫进入了皇宫。"
        result = knowledge.record(self.book, [item], {1: [SOURCE]})
        self.assertEqual(result.added, 1)
        self.assertEqual(knowledge.history(self.book, [CHINESE])[0].evidence, SOURCE)


class CharacterNameTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.book = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_recovered_name_is_searchable_without_registration(self):
        character_names.record(self.book, 1, [SOURCE], {1: ENGLISH}, [name_candidate()])
        self.assertNotIn(CHINESE, characters.name_map(self.book))
        names, english = commands._character_names(self.book, "Lin Feng")
        self.assertEqual(names, [CHINESE])
        self.assertEqual(english, "Lin Feng")
        self.assertNotIn(CHINESE, characters.name_map(self.book))

    def test_proposed_name_supports_case_insensitive_lookup(self):
        character_names.record(self.book, 1, [SOURCE], {}, [name_candidate()])
        names, english = commands._character_names(self.book, "lin feng")
        self.assertEqual(names, [CHINESE])
        self.assertEqual(english, "Lin Feng")

    def test_proposed_name_supports_partial_lookup(self):
        character_names.record(self.book, 1, [SOURCE], {}, [name_candidate()])
        names, _ = commands._character_names(self.book, "Feng")
        self.assertEqual(names, [CHINESE])

    def test_confirmed_name_can_restore_existing_profile_mapping(self):
        folder = os.path.join(self.book, "Characters")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "Lin Feng.md")
        original = "# Lin Feng\n\nExisting character profile.\n"
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(original)
        character_names.record(self.book, 1, [SOURCE], {1: ENGLISH}, [name_candidate()])
        self.assertNotIn(CHINESE, characters.name_map(self.book))
        ok, message = character_names.register_confirmed(self.book, CHINESE, "Lin Feng")
        self.assertTrue(ok, message)
        self.assertEqual(characters.name_map(self.book)[CHINESE], "Lin Feng")
        with open(path, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), original)

    def test_ambiguous_unregistered_name_is_not_merged(self):
        character_names.record(self.book, 1, [SOURCE], {}, [name_candidate()])
        other = {"Chinese": "林峰", "English": "Lin Feng", "SourceId": 1}
        character_names.record(self.book, 2, ["林峰走了进来。"], {}, [other])
        names, english = commands._character_names(self.book, "Lin Feng")
        self.assertEqual(names, [])
        self.assertEqual(english, "")

    def test_verified_rendering_is_registered(self):
        character_names.record(self.book, 1, [SOURCE], {1: ENGLISH}, [name_candidate()])
        count, warnings = character_names.register_recovered(self.book)
        self.assertEqual(count, 1)
        self.assertEqual(warnings, [])
        self.assertEqual(characters.name_map(self.book)[CHINESE], "Lin Feng")

    def test_unverified_candidate_is_not_locked(self):
        character_names.record(self.book, 1, [SOURCE], {}, [name_candidate()])
        count, _ = character_names.register_recovered(self.book)
        self.assertEqual(count, 0)
        self.assertNotIn(CHINESE, characters.name_map(self.book))
        self.assertEqual(character_names.labels(self.book)[CHINESE], "Proposed: Lin Feng")

    def test_existing_name_lock_is_unchanged(self):
        characters.process_character_actions(self.book, [{"action": "AddChar", "Chinese": CHINESE, "English": "Established Name"}])
        character_names.record(self.book, 1, [SOURCE], {1: ENGLISH}, [name_candidate()])
        count, _ = character_names.register_recovered(self.book)
        self.assertEqual(count, 0)
        self.assertEqual(characters.name_map(self.book)[CHINESE], "Established Name")

    def test_conflicting_verified_names_require_confirmation(self):
        character_names.record(self.book, 1, [SOURCE], {1: ENGLISH}, [name_candidate()])
        character_names.record(self.book, 2, [SOURCE], {1: "Ling Feng entered the hall."}, [name_candidate("Ling Feng")])
        count, warnings = character_names.register_recovered(self.book)
        self.assertEqual(count, 0)
        self.assertTrue(warnings)
        self.assertIn("Conflict:", character_names.labels(self.book)[CHINESE])
        self.assertNotIn(CHINESE, characters.name_map(self.book))

    def test_manual_confirmation_registers_proposed_name(self):
        character_names.record(self.book, 1, [SOURCE], {}, [name_candidate()])
        ok, _ = character_names.register_confirmed(self.book, CHINESE, "Lin Feng")
        self.assertTrue(ok)
        self.assertEqual(characters.name_map(self.book)[CHINESE], "Lin Feng")

    def test_manual_confirmation_cannot_replace_lock(self):
        characters.process_character_actions(self.book, [{"action": "AddChar", "Chinese": CHINESE, "English": "Old Name"}])
        ok, _ = character_names.register_confirmed(self.book, CHINESE, "Lin Feng")
        self.assertFalse(ok)
        self.assertEqual(characters.name_map(self.book)[CHINESE], "Old Name")

    def test_candidate_wrong_source_reference_rejected(self):
        added = character_names.record(self.book, 1, [SOURCE], {}, [name_candidate(source_id=5)])
        self.assertEqual(added, 0)
        self.assertEqual(character_names.candidates(self.book), [])

    def test_candidate_deduplicated(self):
        self.assertEqual(character_names.record(self.book, 1, [SOURCE], {}, [name_candidate()]), 1)
        self.assertEqual(character_names.record(self.book, 1, [SOURCE], {}, [name_candidate()]), 0)

    def test_alignment_requires_matching_original_source(self):
        segments.save_alignment(self.book, 1, {"version": segments.ALIGN_VERSION, "chapter": 1,
                                "zh": ["第1章 测试", SOURCE], "en": {"1": ENGLISH}, "skips": {}, "notes": []})
        matching = {1: f"第1章 测试\n{SOURCE}\n"}
        context = character_names.prepare_context(self.book, matching)
        self.assertEqual(context[1][1], ENGLISH)
        changed = {1: "第1章 测试\n林枫离开了大厅。\n"}
        self.assertEqual(character_names.prepare_context(self.book, changed), {})


if __name__ == "__main__":
    unittest.main()

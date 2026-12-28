"""Tests for persistent per-book translation rules and prompt integration."""

import os
import tempfile
import unittest

from booktl import prompts, review, rules

PAGES = "⟦1⟧ 他打开了系统界面。"
PARAGRAPH_RULE = "Split paragraphs longer than three sentences into smaller paragraphs."
TABLE_RULE = "Format all System Interface texts as Markdown tables."
DISABLED_RULE = "This disabled instruction must never appear in the prompt."


class RuleStorageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.book = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_missing_file_has_no_rules(self):
        self.assertEqual(rules.load_rules(self.book), [])
        self.assertEqual(rules.prompt_text(self.book), "")
        self.assertFalse(os.path.exists(rules.rules_path(self.book)))

    def test_round_trip(self):
        expected = [rules.BookRule(PARAGRAPH_RULE), rules.BookRule(TABLE_RULE, False)]
        rules.save_rules(self.book, expected)
        self.assertEqual(rules.load_rules(self.book), expected)

    def test_book_isolation(self):
        second = os.path.join(self.book, "Another Book")
        os.makedirs(second)
        rules.save_rules(self.book, [rules.BookRule(TABLE_RULE)])
        self.assertEqual(rules.load_rules(second), [])
        rules.save_rules(second, [rules.BookRule(PARAGRAPH_RULE)])
        self.assertEqual(rules.prompt_text(self.book), f"1. {TABLE_RULE}")
        self.assertEqual(rules.prompt_text(second), f"1. {PARAGRAPH_RULE}")

    def test_add_edit_toggle_delete(self):
        initial = []
        added = rules.add_rule(initial, "  First rule.  ")
        self.assertEqual(initial, [])
        self.assertEqual(added, [rules.BookRule("First rule.")])
        disabled = rules.toggle_rule(added, 0)
        self.assertFalse(disabled[0].enabled)
        edited = rules.edit_rule(disabled, 0, TABLE_RULE)
        self.assertEqual(edited, [rules.BookRule(TABLE_RULE, False)])
        enabled = rules.toggle_rule(edited, 0)
        self.assertTrue(enabled[0].enabled)
        self.assertEqual(rules.delete_rule(enabled, 0), [])

    def test_invalid_rules_are_rejected(self):
        for value in (None, "", "   ", "x" * (rules.MAX_RULE_CHARS + 1)):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    rules.add_rule([], value)
        with self.assertRaises(ValueError):
            rules.toggle_rule([], 0)
        with self.assertRaises(ValueError):
            rules.edit_rule([rules.BookRule("Rule")], True, "Changed")
        with self.assertRaises(ValueError):
            rules.save_rules(self.book, [rules.BookRule("Rule", "yes")])

    def test_failed_validation_preserves_existing_file(self):
        original = [rules.BookRule(TABLE_RULE)]
        rules.save_rules(self.book, original)
        with self.assertRaises(ValueError):
            rules.save_rules(self.book, [rules.BookRule("")])
        self.assertEqual(rules.load_rules(self.book), original)

    def test_corrupt_file_is_not_silently_overwritten(self):
        path = rules.rules_path(self.book)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("invalid json")
        with self.assertRaises(ValueError):
            rules.load_rules(self.book)
        with open(path, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "invalid json")

    def test_disabled_rules_are_not_sent(self):
        rules.save_rules(self.book, [rules.BookRule(TABLE_RULE), rules.BookRule(DISABLED_RULE, False)])
        block = rules.prompt_block(self.book)
        self.assertIn(TABLE_RULE, block)
        self.assertNotIn(DISABLED_RULE, block)
        self.assertIn("=== BOOK RULES ===", block)

    def test_all_disabled_rules_produce_no_context_block(self):
        rules.save_rules(self.book, [rules.BookRule(TABLE_RULE, False)])
        self.assertEqual(rules.prompt_block(self.book), "")


class RulePromptTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.book = self._tmp.name
        rules.save_rules(self.book, [
            rules.BookRule(PARAGRAPH_RULE),
            rules.BookRule(TABLE_RULE),
            rules.BookRule(DISABLED_RULE, False),
        ])

    def tearDown(self):
        self._tmp.cleanup()

    def assert_rules(self, text):
        self.assertIn("=== BOOK RULES ===", text)
        self.assertIn(PARAGRAPH_RULE, text)
        self.assertIn(TABLE_RULE, text)
        self.assertNotIn(DISABLED_RULE, text)
        self.assertIn("⟦+⟧", text)

    def test_direct_translation(self):
        messages = prompts.build_messages(self.book, PAGES)
        self.assert_rules("\n".join(m["content"] for m in messages if m["role"] == "system"))
        self.assertNotIn(TABLE_RULE, messages[-1]["content"])

    def test_manual_translation(self):
        self.assert_rules(prompts.build_manual_prompt(self.book, PAGES))

    def test_scout_and_followup(self):
        for coordinated in (False, True):
            scout = prompts.build_scout_conversation(self.book, PAGES, coordinated=coordinated)
            followup = prompts.build_translation_followup(scout, '{"candidateTerms": []}')
            self.assertEqual(followup[:len(scout)], scout)
            text = "\n".join(m["content"] for m in followup if m["role"] == "system")
            self.assert_rules(text)
            self.assertEqual(text.count(TABLE_RULE), 1)

    def test_repair(self):
        messages = prompts.build_repair_messages(self.book, "Translate missing marker 1.", PAGES)
        self.assert_rules("\n".join(m["content"] for m in messages if m["role"] == "system"))

    def test_reviewer(self):
        messages = review.build_messages(self.book, [])
        self.assert_rules("\n".join(m["content"] for m in messages if m["role"] == "system"))

    def test_book_without_rules_does_not_add_section(self):
        with tempfile.TemporaryDirectory() as other:
            messages = prompts.build_messages(other, PAGES)
            text = "\n".join(m["content"] for m in messages)
            self.assertNotIn("=== BOOK RULES ===", text)
            self.assertNotIn(PARAGRAPH_RULE, text)


if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine import learning_bank, prepare, short_mode_bank
from engine.config import Settings
from engine.state import State


NEW_MODES = (
    "grammar_quiz",
    "fix_mistake",
    "phrasal_verbs",
    "prepositions",
    "dialogue",
)

TEXT_ONLY_MODES = (
    "grammar_quiz",
    "fix_mistake",
    "dialogue",
)


class ShortModeBankTests(unittest.TestCase):
    def test_original_and_new_modes_are_registered(self):
        modes = learning_bank.modes()
        for mode in ("object", "action", "vocabulary", "phrases"):
            self.assertIn(mode, modes)

        for mode in NEW_MODES:
            self.assertIn(mode, modes)

    def test_all_new_bank_items_validate(self):
        self.assertEqual(short_mode_bank.validate_bank(), [])

        for mode in NEW_MODES:
            items = short_mode_bank.items_for(mode, "mixed")
            self.assertTrue(items, f"{mode} has no items")

            ids = [item["id"] for item in items]
            self.assertEqual(len(ids), len(set(ids)), mode)

            for item in items:
                self.assertEqual(
                    short_mode_bank.validate_item(mode, item), [],
                    f"Invalid item: {mode}/{item.get('id')}",
                )

    def test_grammar_questions_have_three_distinct_options(self):
        for item in short_mode_bank.items_for("grammar_quiz", "mixed"):
            options = item["options"]
            self.assertEqual(len(options), 3)
            self.assertEqual(len(set(options)), 3)
            self.assertIn(item["correct_index"], (0, 1, 2))
            self.assertEqual(
                options[item["correct_index"]], item["answer"]
            )

    def test_text_only_modes_skip_pixabay_and_respect_history(self):
        for mode in TEXT_ONLY_MODES:
            with self.subTest(mode=mode):
                with tempfile.TemporaryDirectory() as tmp:
                    state = State(Path(tmp) / "state")
                    state.path.mkdir(parents=True)

                    items = short_mode_bank.items_for(mode, "mixed")
                    used_id = items[0]["id"]
                    bad_id = items[1]["id"]

                    used_file = state.p(f"used_items/{mode}.txt")
                    bad_file = state.p(f"bad_items/{mode}.txt")
                    used_file.parent.mkdir(parents=True, exist_ok=True)
                    bad_file.parent.mkdir(parents=True, exist_ok=True)
                    used_file.write_text(used_id + "\n", encoding="utf-8")
                    bad_file.write_text(bad_id + "\n", encoding="utf-8")

                    settings = Settings(words_per_video=1)

                    with patch.object(
                        prepare, "Pixabay",
                        side_effect=AssertionError(
                            "Pixabay must not be created for text-only modes"
                        ),
                    ):
                        result = prepare.build_candidates(
                            settings=settings,
                            state=state,
                            sid="test-session",
                            category=None,
                            mock=False,
                            mode=mode,
                            level="mixed",
                            total=2,
                        )

                    self.assertTrue(result["text_only"])
                    self.assertEqual(result["mode"], mode)
                    self.assertTrue(result["words"])

                    selected_ids = {
                        item["id"] for item in result["words"]
                    }
                    self.assertNotIn(used_id, selected_ids)
                    self.assertNotIn(bad_id, selected_ids)

                    for item in result["words"]:
                        self.assertNotIn("photos", item)


if __name__ == "__main__":
    unittest.main()

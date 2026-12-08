"""Pure functions added for subtitles, captions, SFX placement and custom scripts."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import (caption, config as C, errors as E, selection, short_build,  # noqa: E402
                    short_lesson as SL, short_mode_bank as BANK, short_render as SR,
                    short_timeline as ST)
from engine.state import State  # noqa: E402

SID = "20261208-1000-ab12"
LONG = {"explain": "Words like this do not change the meaning. It is a small habit that you can learn.",
        "tip": "Say the whole sentence aloud three times.",
        "common_mistake": "Learners often forget the final s.",
        "contrast": "I go, but she goes."}


def raw_items(mode, n=2):
    keys = ("id", "level", "correct_index") + tuple(BANK.SCRIPT_SCHEMA[mode]) + BANK.OPTIONAL_FIELDS
    return [{k: v for k, v in it.items() if k in keys} for it in BANK.items_for(mode, "mixed")[:n]]


def timeline(mode, items, images=None):
    steps = SL.plan_video(mode, items, C.Settings(), images or {})
    SL.check_plan(steps)
    return steps, ST.build_short_timeline(mode, steps, {c.key: 2.0 for s in steps for c in s.clips}, fps=60)


class ExtrasTests(unittest.TestCase):
    def test_optional_fields_make_steps_fit_and_keep_sounds_clear(self):
        for mode in BANK.modes():
            items = [{**it, **LONG} for it in BANK.items_for(mode, "mixed")[:2]]
            images = {items[0]["id"]: "x.png"} if mode == "phrasal_verbs" else {}
            steps, tl = timeline(mode, items, images)
            self.assertEqual(ST.validate_timeline(tl), [], mode)
            self.assertTrue(any(s.key == "tip" for s in steps), mode)
            if mode != "phrasal_verbs":
                SR.Scene(tl, C.THEMES[1], "@x").preflight()

    def test_photo_less_item_gets_a_card_in_the_same_layout(self):
        items = BANK.items_for("phrasal_verbs", "mixed")[:2]
        steps, _ = timeline("phrasal_verbs", items, {items[0]["id"]: "x.png"})
        blocks = {s.item: s.blocks[0] for s in steps if s.key == "term"}
        self.assertEqual((blocks[1]["type"], blocks[1]["path"]), ("image", ""))
        self.assertTrue(blocks[1]["card"])

    def test_subtitle_only_for_text_that_is_not_on_screen(self):
        steps = SL.plan_video("fix_mistake", BANK.items_for("fix_mistake", "mixed")[:1], C.Settings())
        subs = {c.key: SL.subtitle_for(s, c) for s in steps for c in s.clips}
        self.assertEqual((subs["intro"], subs["i0.wrong"], subs["i0.right"], subs["i0.ex"]), ("",) * 4)
        step = SL.StepSpec(0, "x", "content", [SL.panel("WHY", "Short.")])
        self.assertEqual(SL.subtitle_for(step, SL.ClipSpec("k", "Something else entirely.")),
                         "Something else entirely.")
        self.assertEqual(SL.conversational("It is not 'do not' here, do not."),
                         "It isn't 'do not' here, don't.")

    def test_caption(self):
        for mode in BANK.modes():
            cap = caption.build_caption(mode, BANK.items_for(mode, "mixed")[:3], "@me")
            self.assertTrue(cap["text"].isascii())
            self.assertIn("@me", cap["cta"])
            self.assertTrue(6 <= len(cap["hashtags"]) <= 8)

    def test_every_bank_item_is_a_valid_script_item(self):
        for mode in BANK.modes():
            for it in raw_items(mode, 999):
                self.assertEqual(BANK.load_script_items(mode, [it])[1], [], it["id"])

    def test_longest_dialogue_still_fits(self):
        turns = [{"speaker": "Receptionist", "text": ("would " * 20)[:90].strip()}] * 6
        items, errors = BANK.load_script_items("dialogue", [{"id": "c", "level": "A2", "scenario": "S",
                                                             "key_phrase": "K", "turns": turns}])
        self.assertEqual(errors, [])
        SR.Scene(timeline("dialogue", items)[1], C.THEMES[0], "@x").preflight()

    def test_script_selection_and_loading(self):
        item = dict(raw_items("grammar_quiz", 1)[0], id="custom_1")
        d = {"v": 2, "sid": SID, "mode": "grammar_quiz", "ids": ["custom_1"],
             "script": f"sessions/{SID}/script.json"}
        sel = selection.parse_selection_any(json.dumps(d), 3)
        with self.assertRaises(E.WCError):
            selection.parse_selection_any(json.dumps({**d, "script": "../x.json"}), 3)
        with tempfile.TemporaryDirectory() as tmp:
            st = State(Path(tmp) / "s")
            st.path.mkdir(parents=True)
            st.write_json(sel.script, {"mode": "grammar_quiz", "items": [item]})
            self.assertEqual(short_build.resolve_items(sel, st)[0]["word"], item["question"])
            st.write_json(sel.script, {"items": [{**item, "options": ["a"]}]})
            with self.assertRaises(E.WCError) as cm:
                short_build.resolve_items(sel, st)
            self.assertIn("options", cm.exception.detail)


if __name__ == "__main__":
    unittest.main()

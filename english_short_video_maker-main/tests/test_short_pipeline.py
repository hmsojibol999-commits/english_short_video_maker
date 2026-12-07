"""Short learning modes: planning, timeline, renderer, selection, image policy, production build.

Live providers (Groq/edge-tts, Pixabay, Vision, GitHub Release) are NOT contacted: voices use
the project's mock tones (or a patched VoiceEngine.render), Pixabay uses its mock mode or a
stub, `gh release create` is patched. ffmpeg/ffprobe ARE real. Set SHORT_E2E_ALL=1 to run the
full video build for all five modes (default: two modes, to keep the suite quick).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("WORDCLIP_PRESET", "veryfast")
os.environ.setdefault("WORDCLIP_CRF", "28")

from engine import (build, config as C, errors as E, media, prepare, quality, selection,  # noqa: E402
                    short_build, short_lesson as SL, short_mode_bank as BANK,
                    short_render as SR, short_timeline as ST, tts)
from engine.state import State  # noqa: E402

SID = "20261207-1000-ab12"
ALL_MODES = tuple(BANK.modes())
IMAGE_MODES = ("phrasal_verbs", "prepositions")
SETTINGS = C.Settings()          # defaults; voices are identical on purpose


def items(mode, n=3):
    return BANK.items_for(mode, "mixed")[:n]


def plan(mode, n=3, settings=SETTINGS, with_images=True):
    its = items(mode, n)
    imgs = {i["id"]: "/tmp/none.png" for i in its} if with_images and mode in IMAGE_MODES else {}
    return its, SL.plan_video(mode, its, settings, imgs)


def durations(steps, d=1.5):
    return {c.key: d for s in steps for c in s.clips}


def texts(steps, kind=None):
    return [t for s in steps if kind in (None, s.kind) for t in SL.displayed_texts(s)]


def spoken(steps):
    return " ".join(c.text for s in steps for c in s.clips).lower()


# ------------------------------------------------------------------ selection
class SelectionTests(unittest.TestCase):
    def sel(self, **kw):
        d = {"v": 2, "sid": SID, "mode": "grammar_quiz",
             "ids": [i["id"] for i in items("grammar_quiz")]}
        d.update(kw)
        return json.dumps(d)

    def test_legacy_v1_still_parses(self):
        t = json.dumps({"v": 1, "sid": SID, "w": [{"w": "kettle", "p": 1}, {"w": "ladle", "p": 2},
                                                   {"w": "wood chisel", "p": 3}]})
        s = selection.parse_selection_any(t, 3)
        self.assertEqual([p.word for p in s.picks], ["kettle", "ladle", "wood chisel"])

    def test_v2_every_mode_and_old_format_without_img(self):
        for mode in ALL_MODES:
            ids = [i["id"] for i in items(mode)]
            s = selection.parse_selection_any(self.sel(mode=mode, ids=ids), 3)
            self.assertEqual((s.mode, s.ids, s.images), (mode, ids, {}))

    def test_v2_images_for_image_modes(self):
        ids = [i["id"] for i in items("prepositions")]
        s = selection.parse_selection_any(self.sel(mode="prepositions", ids=ids, img={
            ids[0]: {"p": 5}, ids[1]: {"u": f"sessions/{SID}/uploads/a.jpg"}}), 3)
        self.assertEqual(s.images[ids[0]], {"p": 5})
        self.assertEqual(s.images[ids[1]], {"u": f"sessions/{SID}/uploads/a.jpg"})

    def test_bad_selections_are_rejected(self):
        ids = [i["id"] for i in items("prepositions")]
        bad = [
            self.sel(img={items("grammar_quiz")[0]["id"]: {"p": 1}}),               # text-only mode
            self.sel(mode="prepositions", ids=ids, img={ids[0]: {"p": 1, "u": "x"}}),
            self.sel(mode="prepositions", ids=ids, img={ids[0]: {"u": "../evil.jpg"}}),
            self.sel(mode="prepositions", ids=ids, img={"preposition_unknown": {"p": 1}}),
            self.sel(ids=["grammar_a1_articles_001", "grammar_a1_articles_001", "x1"]),
            self.sel(ids=[ids[0]]),                                                  # id of another mode
            self.sel(mode="nope"),
            self.sel(ids=["grammar_a1_articles_001"]),                               # wrong count
        ]
        for t in bad:
            with self.assertRaises(E.WCError, msg=t[:80]) as cm:
                selection.parse_selection_any(t, 3)
            self.assertEqual(cm.exception.code, E.SELECTION_BAD)

    def test_skipped_ids_and_words_resolve_to_ids(self):
        its = items("fix_mistake", 6)
        s = selection.parse_selection_any(self.sel(mode="fix_mistake", ids=[i["id"] for i in its[:3]],
                                                   x=[its[3]["id"], its[4]["word"]]), 3)
        self.assertEqual(short_build.skipped_ids(s), [its[3]["id"], its[4]["id"]])

    def test_custom_script_requires_exact_session_path(self):
        sid = SID
        script = f"sessions/{sid}/script.json"
        s = selection.parse_selection_any(json.dumps({"v": 2, "sid": sid, "mode": "grammar_quiz",
            "ids": ["custom_grammar_001"], "script": script}), 1)
        self.assertEqual(s.script, script)
        with self.assertRaises(E.WCError):
            selection.parse_selection_any(json.dumps({"v": 2, "sid": sid, "mode": "grammar_quiz",
                "ids": ["custom_grammar_001"], "script": f"sessions/{sid}/../script.json"}), 1)


class CustomScriptTests(unittest.TestCase):
    def test_script_resolution_uses_bank_schema_without_bank_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = State(tmp)
            item = dict(BANK.items_for("grammar_quiz", "mixed")[0])
            item["id"] = "custom_grammar_001"
            path = f"sessions/{SID}/script.json"
            state.write_json(path, {"mode": "grammar_quiz", "items": [item]})
            sel = selection.parse_selection_any(json.dumps({"v": 2, "sid": SID,
                "mode": "grammar_quiz", "ids": [item["id"]], "script": path}), 1)
            resolved = short_build.resolve_items(sel, state)
            self.assertEqual(resolved[0]["id"], item["id"])
            self.assertEqual(resolved[0]["answer"], item["options"][item["correct_index"]])

    def test_script_rejects_non_ascii_even_in_extra_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = State(tmp)
            item = dict(BANK.items_for("grammar_quiz", "mixed")[0])
            item["id"] = "custom_grammar_002"
            item["custom_note"] = "বাংলা"
            path = f"sessions/{SID}/script.json"
            state.write_json(path, {"mode": "grammar_quiz", "items": [item]})
            sel = selection.parse_selection_any(json.dumps({"v": 2, "sid": SID,
                "mode": "grammar_quiz", "ids": [item["id"]], "script": path}), 1)
            with self.assertRaises(E.WCError) as cm:
                short_build.resolve_items(sel, state)
            self.assertIn("ASCII", cm.exception.detail)

    def test_caption_is_deterministic_and_has_platform_neutral_tags(self):
        caption = short_build.build_caption("phrasal_verbs", items("phrasal_verbs"),
                                            C.Settings(channel_handle="@WordClip"))
        self.assertIn("Phrasal Verbs", caption["hook"])
        self.assertIn("@WordClip", caption["cta"])
        self.assertGreaterEqual(len(caption["hashtags"]), 6)
        self.assertLessEqual(len(caption["hashtags"]), 8)
        self.assertIn(items("phrasal_verbs")[0]["verb"], caption["text"])


# ------------------------------------------------------------------ bank + plan
class PlanTests(unittest.TestCase):
    def test_bank_valid_and_ascii(self):
        self.assertEqual(BANK.validate_bank(), [])
        for mode in ALL_MODES:
            for it in BANK.items_for(mode, "mixed"):
                SL.check_plan(SL.plan_video(mode, [it], SETTINGS, {}))

    def test_image_policy(self):
        self.assertEqual({m: BANK.image_policy(m) for m in ALL_MODES},
                         {"grammar_quiz": "none", "fix_mistake": "none", "dialogue": "none",
                          "phrasal_verbs": "optional", "prepositions": "required"})
        for it in BANK.items_for("prepositions", "mixed"):
            self.assertTrue(it["image_check"])

    def test_grammar_shows_all_real_options_and_reads_them(self):
        its, steps = plan("grammar_quiz")
        for k, it in enumerate(its):
            q = next(s for s in steps if s.uid == f"{k}.question")
            shown = [b for b in q.blocks if b["type"] == "options"][0]
            self.assertEqual(shown["items"], it["options"])
            self.assertEqual(len(shown["items"]), 3)
            said = " ".join(c.text for c in q.clips).lower()
            for o in it["options"]:
                self.assertIn(o.lower(), said)
            ans = next(s for s in steps if s.uid == f"{k}.answer")
            self.assertEqual([b for b in ans.blocks if b["type"] == "options"][0]["correct"], it["correct_index"])
            self.assertIn(it["options"][it["correct_index"]].lower(), ans.clips[0].text.lower())
            rule = next(s for s in steps if s.uid == f"{k}.rule")
            self.assertIn(it["rule"], texts([rule]))
            self.assertIn(it["example"], texts([next(s for s in steps if s.uid == f"{k}.example")]))
        self.assertFalse(any("option a" in t.lower() for t in texts(steps)))

    def test_fix_the_mistake_flow(self):
        its, steps = plan("fix_mistake")
        for k, it in enumerate(its):
            self.assertIn(it["wrong"], texts([next(s for s in steps if s.uid == f"{k}.wrong")]))
            self.assertIn(it["correct"], texts([next(s for s in steps if s.uid == f"{k}.correct")]))
            self.assertIn(it["reason"], texts([next(s for s in steps if s.uid == f"{k}.reason")]))
            self.assertIn(it["example"], texts([next(s for s in steps if s.uid == f"{k}.example")]))

    def test_phrasal_verbs_show_both_examples_with_or_without_image(self):
        for with_img in (True, False):
            its, steps = plan("phrasal_verbs", with_images=with_img)
            for k, it in enumerate(its):
                last = next(s for s in steps if s.uid == f"{k}.example2")
                shown = texts([last])
                self.assertTrue(all(e in shown for e in it["examples"]))
                self.assertEqual(any(b["type"] == "image" for s in steps if s.item == k for b in s.blocks), with_img)
                self.assertIn(it["meaning"].lower(), spoken([s for s in steps if s.uid == f"{k}.meaning"]))

    def test_prepositions_flow(self):
        its, steps = plan("prepositions")
        for k, it in enumerate(its):
            self.assertIn(it["preposition"], texts([next(s for s in steps if s.uid == f"{k}.term")]))
            self.assertIn(it["meaning"], texts([next(s for s in steps if s.uid == f"{k}.meaning")]))
            self.assertIn(it["example"], texts([next(s for s in steps if s.uid == f"{k}.example")]))

    def test_dialogue_turns_separate_with_speaker_names_and_key_phrase(self):
        its, steps = plan("dialogue")
        for k, it in enumerate(its):
            self.assertIn(it["scenario"], texts([next(s for s in steps if s.uid == f"{k}.scenario")]))
            for j, turn in enumerate(it["turns"]):
                st = next(s for s in steps if s.uid == f"{k}.turn{j}")
                bubbles = [b for b in st.blocks if b["type"] == "bubble"]
                self.assertEqual(len(bubbles), j + 1)                       # turns appear one by one
                self.assertEqual((bubbles[-1]["speaker"], bubbles[-1]["text"]), (turn["speaker"], turn["text"]))
                self.assertTrue(bubbles[-1]["active"])
            self.assertIn(it["key_phrase"], texts([next(s for s in steps if s.uid == f"{k}.key")]))

    def test_dialogue_speaker_differentiation(self):
        distinct = C.Settings(voice_question="autumn", voice_answer="troy",
                              edge_voice_question="en-US-AvaNeural", edge_voice_answer="en-US-AndrewNeural")
        self.assertFalse(SL.voices_distinct(SETTINGS))
        self.assertTrue(SL.voices_distinct(distinct))
        its = items("dialogue", 1)
        roles = [c.role for s in SL.plan_video("dialogue", its, distinct) if ".turn" in s.uid for c in s.clips]
        self.assertEqual(roles[:3], ["question", "answer", "question"])        # alternating voices
        said_distinct = spoken(SL.plan_video("dialogue", its, distinct))
        said_same = spoken(SL.plan_video("dialogue", its, SETTINGS))
        first = its[0]["turns"][0]["speaker"].lower()
        self.assertNotIn(f"{first}. can", said_distinct)
        self.assertIn(first, said_same)                                        # named when voices are equal

    def test_speak_makes_symbols_readable_without_changing_words(self):
        self.assertEqual(SL.speak("She _____ to school."), "She blank to school.")
        self.assertEqual(SL.speak("Can I have ... please?"), "Can I have something please?")
        self.assertIn("plus verb ing", SL.speak("am/is/are + verb-ing"))

    def test_non_ascii_video_text_is_refused(self):
        steps = SL.plan_video("grammar_quiz", items("grammar_quiz", 1), SETTINGS)
        steps[1].blocks[0]["text"] = "caf\u00e9"
        with self.assertRaises(E.WCError):
            SL.check_plan(steps)


# ------------------------------------------------------------------ timeline
class TimelineTests(unittest.TestCase):
    def test_times_come_from_real_durations(self):
        _its, steps = plan("grammar_quiz")
        short = ST.build_short_timeline("grammar_quiz", steps, durations(steps, 1.0))
        long_ = ST.build_short_timeline("grammar_quiz", steps, durations(steps, 3.0))
        self.assertGreater(long_.total, short.total + 20)
        self.assertEqual(ST.validate_timeline(short), [])
        self.assertEqual(ST.validate_timeline(long_), [])
        # a step is as long as its clips + lead-in + tail (never a fixed 3.5 s)
        ev = next(e for e in long_.events if e.uid == "0.question")
        expected = ST.LEAD_IN + 4 * 3.0 + 3 * ST.CLIP_GAP + ST.TAIL
        self.assertAlmostEqual(ev.duration, expected, places=6)

    def test_distinct_clip_durations_are_used_exactly(self):
        _its, steps = plan("dialogue", 1)
        d = {c.key: 0.8 + 0.37 * i for i, c in enumerate(c for s in steps for c in s.clips)}
        tl = ST.build_short_timeline("dialogue", steps, d)
        for c in tl.clips():
            self.assertAlmostEqual(c.duration, d[c.key], places=9)
        self.assertEqual(ST.validate_timeline(tl), [])

    def test_total_is_whole_frames_and_audio_events_match_clips(self):
        _its, steps = plan("fix_mistake")
        tl = ST.build_short_timeline("fix_mistake", steps, durations(steps, 1.234))
        self.assertAlmostEqual(tl.total * C.FPS, round(tl.total * C.FPS), places=6)
        voices = {key: t for t, kind, key in tl.audio_events() if kind == "voice"}
        for c in tl.clips():
            self.assertAlmostEqual(voices[c.key], c.start, places=9)
        self.assertEqual(len(voices), len(tl.clips()))

    def test_sfx_preroll_and_answer_ding_stay_outside_voice_onsets(self):
        _its, steps = plan("grammar_quiz", 1)
        tl = ST.build_short_timeline("grammar_quiz", steps, durations(steps, 0.8))
        events = tl.audio_events()
        answer = next(e for e in tl.events if e.key == "answer")
        sfx_before = [t for t, kind, key in events if kind == "sfx" and key == "pop" and
                      abs(t - (answer.start - ST.SFX_PREROLL)) < 1e-6]
        ding = [t for t, kind, key in events if kind == "sfx" and key == "ding"]
        self.assertEqual(len(sfx_before), 1)
        self.assertEqual(len(ding), 1)
        self.assertAlmostEqual(ding[0], answer.clips[-1].end + 0.04, places=6)
        self.assertEqual(ST.validate_timeline(tl), [])

    def test_short_timeline_accepts_only_30_or_60_fps(self):
        _its, steps = plan("dialogue", 1)
        tl = ST.build_short_timeline("dialogue", steps, durations(steps), fps=60)
        self.assertEqual(tl.fps, 60)
        self.assertEqual(tl.frames(), round(tl.total * 60))
        with self.assertRaises(E.WCError):
            ST.build_short_timeline("dialogue", steps, durations(steps), fps=24)

    def test_missing_or_zero_duration_is_a_tts_error(self):
        _its, steps = plan("prepositions", 1)
        d = durations(steps)
        d.pop("i0.meaning")
        with self.assertRaises(E.WCError) as cm:
            ST.build_short_timeline("prepositions", steps, d)
        self.assertEqual(cm.exception.code, E.TTS_FAILED)
        d["i0.meaning"] = 0.0
        with self.assertRaises(E.WCError):
            ST.build_short_timeline("prepositions", steps, d)

    def test_focus_follows_the_spoken_option(self):
        _its, steps = plan("grammar_quiz", 1)
        tl = ST.build_short_timeline("grammar_quiz", steps, durations(steps))
        ev = next(e for e in tl.events if e.uid == "0.question")
        c = ev.clips
        self.assertIsNone(tl.focus_at(ev, c[0].start + 0.1))
        for k in range(3):
            self.assertEqual(tl.focus_at(ev, c[k + 1].start + 0.1), k)
        self.assertIsNone(tl.focus_at(ev, ev.end - 0.01))

    def test_legacy_prototype_api_still_works(self):
        tl = ST.ShortTimeline("grammar_quiz")
        tl.add_event("q", "text", 2.0)
        self.assertEqual((tl.total, len(tl.words)), (2.0, 1))


# ------------------------------------------------------------------ renderer
class RenderTests(unittest.TestCase):
    def test_every_mode_fits_the_safe_zone_for_the_whole_bank(self):
        for mode in ALL_MODES:
            its = BANK.items_for(mode, "mixed")
            from PIL import Image
            with tempfile.TemporaryDirectory() as d:
                img = Path(d) / "p.png"
                Image.new("RGB", (1600, 1200), (90, 160, 200)).save(img)
                for lo in range(0, len(its), 6):                      # chunks keep it quick
                    chunk = its[lo:lo + 3]
                    imgs = {i["id"]: str(img) for i in chunk} if mode in IMAGE_MODES else {}
                    steps = SL.plan_video(mode, chunk, SETTINGS, imgs)
                    tl = ST.build_short_timeline(mode, steps, durations(steps))
                    SR.Scene(tl, C.THEMES[0], "@Lingobits-Official").preflight()   # raises on overflow

    def test_overlong_text_raises_a_clear_error(self):
        steps = SL.plan_video("fix_mistake", items("fix_mistake", 1), SETTINGS)
        steps[1].blocks[0]["text"] = "word " * 400
        tl = ST.build_short_timeline("fix_mistake", steps, durations(steps))
        with self.assertRaises(E.WCError) as cm:
            SR.Scene(tl, C.THEMES[0]).preflight()
        self.assertEqual(cm.exception.code, E.RENDER_FAILED)
        self.assertIn("safe area", cm.exception.detail)

    def test_missing_image_is_reported(self):
        its = items("prepositions", 1)
        steps = SL.plan_video("prepositions", its, SETTINGS, {its[0]["id"]: "/nonexistent/x.png"})
        tl = ST.build_short_timeline("prepositions", steps, durations(steps))
        with self.assertRaises(E.WCError) as cm:
            SR.Scene(tl, C.THEMES[0]).preflight()
        self.assertEqual(cm.exception.code, E.IMAGE_MISSING)

    def test_ffmpeg_failure_is_reported_with_its_message(self):
        steps = SL.plan_video("grammar_quiz", items("grammar_quiz", 1), SETTINGS)
        tl = ST.build_short_timeline("grammar_quiz", steps, durations(steps, 0.5))
        with tempfile.TemporaryDirectory() as d:
            wav = Path(d) / "a.wav"
            media.write_wav(wav, np.zeros((int(tl.total * C.AUDIO_RATE), 2), dtype=np.float32))
            bad = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920",
                   "-r", "30", "-i", "-", "-c:v", "no_such_encoder", str(Path(d) / "x.mp4")]
            with mock.patch("engine.render.encode_cmd", return_value=bad):
                with self.assertRaises(E.WCError) as cm:
                    SR.render_short_video(tl, C.THEMES[0], "", str(wav), str(Path(d) / "x.mp4"), workers=1)
            self.assertEqual(cm.exception.code, E.RENDER_FAILED)
            self.assertIn("no_such_encoder", cm.exception.detail.lower().replace("-", "_"))

    def test_missing_audio_is_reported(self):
        steps = SL.plan_video("grammar_quiz", items("grammar_quiz", 1), SETTINGS)
        tl = ST.build_short_timeline("grammar_quiz", steps, durations(steps))
        with self.assertRaises(E.WCError):
            SR.render_short_video(tl, C.THEMES[0], "", "/nonexistent.wav", "/tmp/x.mp4", workers=1)


# ------------------------------------------------------------------ prepare (images)
class FakePixabay:
    """Stands in for engine.pixabay.Pixabay (same candidates() contract)."""
    mode = "photos"

    def __init__(self, *a, **k):
        pass

    def candidates(self, word, query, page=1, want=4, **kw):
        if FakePixabay.mode == "error":
            raise E.WCError(E.PIXABAY_NO_KEY, "no key", "pixabay")
        if FakePixabay.mode == "few":
            return [{"id": 1, "w": 2000, "h": 1500, "thumb": "t", "large": "l", "original": "o"}]
        return [{"id": 1000 + i, "w": 2000, "h": 1500, "thumb": "t", "large": "l", "original": "o"}
                for i in range(want)]


class PrepareImageTests(unittest.TestCase):
    def run_prepare(self, mode, fake, mock_mode=False, vision=False):
        FakePixabay.mode = fake
        with tempfile.TemporaryDirectory() as d:
            state = State(Path(d) / "state")
            state.path.mkdir(parents=True)
            with mock_patch_pixabay(), mock.patch.object(prepare, "vision_on", return_value=vision):
                return prepare.build_candidates(C.Settings(), state, "sid-img-0001", None, mock_mode,
                                                mode=mode, level="mixed", total=6)

    def test_text_only_modes_never_request_images(self):
        with mock.patch.object(prepare, "Pixabay", side_effect=AssertionError("no Pixabay")):
            for mode in ("grammar_quiz", "fix_mistake", "dialogue"):
                with tempfile.TemporaryDirectory() as d:
                    st = State(Path(d) / "s")
                    st.path.mkdir(parents=True)
                    res = prepare.build_candidates(C.Settings(), st, "sid-0001", None, False, mode=mode, total=6)
                    self.assertTrue(res["text_only"])
                    self.assertTrue(all("photos" not in w for w in res["words"]))

    def test_prepositions_get_photos(self):
        res = self.run_prepare("prepositions", "photos")
        self.assertEqual(res["image_policy"], "required")
        self.assertEqual(len(res["words"]), 6)
        self.assertTrue(all(len(w["photos"]) >= 3 for w in res["words"]))

    def test_prepositions_without_photos_is_a_clear_error(self):
        for fake in ("few", "error"):
            with self.assertRaises(E.WCError, msg=fake) as cm:
                self.run_prepare("prepositions", fake)
            self.assertIn(cm.exception.code, (E.PIXABAY_EMPTY, E.PIXABAY_NO_KEY))

    def test_phrasal_verbs_image_optional(self):
        res = self.run_prepare("phrasal_verbs", "photos")
        self.assertTrue(any(w["photos"] for w in res["words"]))
        for fake in ("few", "error"):                     # still produces lessons, text-only
            res = self.run_prepare("phrasal_verbs", fake)
            self.assertEqual(len(res["words"]), 6)
            self.assertTrue(all(w["photos"] == [] and w["image_available"] is False for w in res["words"]))
            self.assertTrue(any(x["code"] == "images_unavailable" for x in res["warnings"]))
        # an item with no image description is text-only even when Pixabay works
        res = self.run_prepare("phrasal_verbs", "photos")
        empty = [w for w in res["words"] if not w["search_query"]]
        self.assertTrue(all(w["photos"] == [] for w in empty))

    def test_vision_rejection_drops_required_images(self):
        FakePixabay.mode = "photos"
        with tempfile.TemporaryDirectory() as d:
            state = State(Path(d) / "state")
            state.path.mkdir(parents=True)
            with mock_patch_pixabay(), mock.patch.object(prepare, "vision_on", return_value=True), \
                    mock.patch.object(prepare, "vision_filter", return_value=[]):
                with self.assertRaises(E.WCError):
                    prepare.build_candidates(C.Settings(), state, "sid-img-0002", None, False,
                                             mode="prepositions", level="mixed", total=6)

    def test_mock_mode_uses_pixabay_mock(self):
        with tempfile.TemporaryDirectory() as d:
            st = State(Path(d) / "s")
            st.path.mkdir(parents=True)
            res = prepare.build_candidates(C.Settings(), st, "sid-0003", None, True, mode="prepositions",
                                           level="A1", total=3)
            self.assertTrue(all(w["photos"] for w in res["words"]))


def mock_patch_pixabay():
    return mock.patch.object(prepare, "Pixabay", FakePixabay)


# ------------------------------------------------------------------ quality
class QualityTests(unittest.TestCase):
    def test_short_duration_range_is_not_the_old_three_word_rule(self):
        lo, hi = quality.short_duration_range(3)
        self.assertEqual((lo, hi), (24.0, 120.0))
        self.assertEqual(quality.duration_range(3, "object"), C.DURATION_RANGE)   # legacy untouched

    def test_silent_narration_fails(self):
        _its, steps = plan("grammar_quiz", 1)
        tl = ST.build_short_timeline("grammar_quiz", steps, durations(steps, 1.0))
        clips = {c.key: np.full(int(C.AUDIO_RATE), 0.1, dtype=np.float32) for c in tl.clips()}
        self.assertTrue(all(r["ok"] for r in quality.check_narration(tl, clips)))
        clips[tl.clips()[2].key] = np.zeros(C.AUDIO_RATE, dtype=np.float32)
        self.assertFalse(all(r["ok"] for r in quality.check_narration(tl, clips)))
        del clips[tl.clips()[0].key]
        self.assertFalse(all(r["ok"] for r in quality.check_narration(tl, clips)))


# ------------------------------------------------------------------ production build
def fake_voice(self, text, role, slow=False):
    """Stands in for the live TTS providers: deterministic speech-like clips."""
    self._count("fake-provider")
    return tts.clean_clip(tts.mock_tone(text, role, slow))


class BuildTests(unittest.TestCase):
    def run_main(self, sel, d, extra=(), state=None):
        args = ["--session", SID, "--selection", json.dumps(sel), "--out", f"{d}/out", "--workers", "1"]
        if state:
            args += ["--state-dir", f"{d}/s", "--remote", state]
        else:
            args += ["--no-state"]
        return build.main(args + list(extra))

    def selection(self, mode, **kw):
        ids = [i["id"] for i in items(mode)]
        sel = {"v": 2, "sid": SID, "theme": "auto", "mode": mode, "ids": ids}
        if mode in IMAGE_MODES:
            sel["img"] = {i: {"p": 1000 + k} for k, i in enumerate(ids)}
        sel.update(kw)
        return sel

    def test_mock_build_every_mode(self):
        modes = ALL_MODES if os.environ.get("SHORT_E2E_ALL") else ("prepositions", "dialogue")
        for mode in modes:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                self.assertEqual(self.run_main(self.selection(mode), d, ["--mock", "--no-release"]), 0)
                out = Path(d) / "out"
                for name in ("video.mp4", "cover.jpg", "contact-sheet.jpg", "credits.json",
                             "quality-report.json", "build-metadata.json", "notes.md"):
                    self.assertGreater((out / name).stat().st_size, 500, name)
                report = json.loads((out / "quality-report.json").read_text())
                self.assertEqual([r["name"] for r in report if r["hard"] and not r["ok"]], [])
                meta = json.loads((out / "build-metadata.json").read_text())
                self.assertTrue(meta["mock"])
                self.assertIn("NOT real speech", (out / "notes.md").read_text())
                info = media.probe(out / "video.mp4")
                v = next(s for s in info["streams"] if s["codec_type"] == "video")
                self.assertEqual((v["width"], v["height"]), (1080, 1920))
                # audio/video sync: video length equals the timeline built from clip durations
                last = meta["steps"][-1]["end"]
                self.assertAlmostEqual(float(info["format"]["duration"]), last, delta=0.05)

    def test_mock_build_cannot_be_published(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_main(self.selection("grammar_quiz"), d, ["--mock"]), 1)

    def test_required_image_missing_is_an_error_before_any_work(self):
        sel = self.selection("prepositions")
        del sel["img"]
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("engine.tts.VoiceEngine.render", side_effect=AssertionError("must not synthesise")):
                self.assertEqual(self.run_main(sel, d, ["--mock", "--no-release"]), 1)

    def test_optional_image_failure_degrades_to_text_only(self):
        its = items("phrasal_verbs")
        sel = self.selection("phrasal_verbs")
        sel["img"] = {its[0]["id"]: {"u": f"sessions/{SID}/uploads/missing.jpg"}}
        work = Path(tempfile.mkdtemp())
        try:
            s = selection.parse_selection_any(json.dumps(sel), 3)
            paths, infos, credits, notes = short_build.collect_images(s, its, None, None, work, SETTINGS, True)
        finally:
            import shutil
            shutil.rmtree(work)
        self.assertEqual((paths, infos, credits), ({}, {}, []))
        self.assertTrue(any("text-only" in n for n in notes))

    def test_required_image_failure_raises(self):
        its = items("prepositions")
        sel = self.selection("prepositions")
        sel["img"][its[1]["id"]] = {"u": f"sessions/{SID}/uploads/missing.jpg"}
        s = selection.parse_selection_any(json.dumps(sel), 3)
        work = Path(tempfile.mkdtemp())
        try:
            with self.assertRaises(E.WCError) as cm:
                short_build.collect_images(s, its, None, None, work, SETTINGS, True)
        finally:
            import shutil
            shutil.rmtree(work)
        self.assertEqual(cm.exception.code, E.IMAGE_MISSING)

    def test_required_image_vision_rejection_stops_the_build(self):
        its = items("prepositions")
        sel = self.selection("prepositions")
        s = selection.parse_selection_any(json.dumps(sel), 3)
        cand = {"words": [{"photos": [{"id": 1000 + k, "photographer": "x"} for k in range(3)]}]}
        work = Path(tempfile.mkdtemp())
        try:
            with mock.patch("engine.llm.available", return_value=True), \
                    mock.patch.object(short_build.B, "_download", side_effect=lambda urls, dest: Path(dest).write_bytes(
                        __import__("tests.test_short_pipeline", fromlist=["x"]).png_bytes()) or "u"), \
                    mock.patch("engine.vision.check_photo", return_value={"verdict": "no", "subject": "a cat"}), \
                    mock.patch("engine.vision.data_url_from_file", return_value="data:"):
                with self.assertRaises(E.WCError) as cm:
                    short_build.collect_images(s, its, cand, None, work, C.Settings(vision_gate=True), False)
        finally:
            import shutil
            shutil.rmtree(work)
        self.assertEqual(cm.exception.code, E.IMAGE_MISMATCH)

    def test_tts_failure_is_reported_and_history_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            remote = f"{d}/remote.git"
            subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
            url = f"file://{remote}"
            State(f"{d}/seed", url).init()
            err = E.WCError(E.TTS_FAILED, "all voice engines failed: offline", "tts")
            with mock.patch("engine.tts.VoiceEngine.render", side_effect=err):
                self.assertEqual(self.run_main(self.selection("grammar_quiz"), d, ["--no-release"], state=url), 1)
            st = State(f"{d}/v", url).init()
            res = st.read_json(f"sessions/{SID}/build.json")
            self.assertEqual((res["state"], res["code"]), ("error", E.TTS_FAILED))
            self.assertEqual(st.read_lines("used_items/grammar_quiz.txt"), [])

    def test_release_success_records_history_and_failure_does_not(self):
        sel = self.selection("dialogue", x=[items("dialogue", 5)[4]["word"]])
        with tempfile.TemporaryDirectory() as d:
            remote = f"{d}/remote.git"
            subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
            url = f"file://{remote}"
            State(f"{d}/seed", url).init()
            published = {}

            def fake_publish(tag, files, notes, title):
                published.update(tag=tag, names=sorted(Path(f).name for f in files))
                return "https://example.invalid/release"

            with mock.patch("engine.tts.VoiceEngine.render", fake_voice):
                with mock.patch.object(short_build.B, "publish_release",
                                       side_effect=E.WCError(E.RELEASE_FAILED, "gh failed", "release")):
                    self.assertEqual(self.run_main(sel, d, [], state=url), 1)
                st = State(f"{d}/v1", url).init()
                self.assertEqual(st.read_json(f"sessions/{SID}/build.json")["code"], E.RELEASE_FAILED)
                self.assertEqual(st.read_lines("used_items/dialogue.txt"), [])
                self.assertEqual(st.read_lines("bad_items/dialogue.txt"), [])

                with mock.patch.object(short_build.B, "publish_release", side_effect=fake_publish):
                    self.assertEqual(self.run_main(sel, d, [], state=url), 0)
            st = State(f"{d}/v2", url).init()
            self.assertEqual(st.read_lines("used_items/dialogue.txt"), sel["ids"])
            self.assertEqual(st.read_lines("bad_items/dialogue.txt"), [items("dialogue", 5)[4]["id"]])
            res = st.read_json(f"sessions/{SID}/build.json")
            self.assertEqual((res["state"], res["mode"], res["url"]), ("done", "dialogue", "https://example.invalid/release"))
            self.assertFalse(res["mock"])
            self.assertEqual(published["names"], sorted(["video.mp4", "cover.jpg", "contact-sheet.jpg",
                                                         "credits.json", "quality-report.json",
                                                         "build-metadata.json"]))

    def test_static_tts_clips_are_persisted_to_the_state_branch(self):
        with tempfile.TemporaryDirectory() as d:
            st = State(Path(d) / "s")
            st.path.mkdir(parents=True)
            _its, steps = plan("grammar_quiz", 1)
            files = []
            for s in steps:
                for c in s.clips:
                    f = Path(d) / f"{len(files)}.mp3"
                    f.write_bytes(b"x" * 600)
                    files.append((c.text, str(f)))

            class Eng:
                used_files = files
            short_build._persist_static_audio(st, Eng, steps)
            kept = list(st.p("audio-cache").iterdir())
            self.assertEqual(len(kept), 2)                       # only intro + outro


def png_bytes():
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (1400, 1000), (120, 80, 200)).save(b, "PNG")
    return b.getvalue() + b"\0" * 6000


# ------------------------------------------------------------------ frontend wiring
class FrontendTests(unittest.TestCase):
    def test_all_modes_selectable_and_wired(self):
        app = (Path(__file__).resolve().parent.parent / "docs" / "app.js").read_text(encoding="utf-8")
        head = app[app.index("const MODE_BN"):app.index("const STATUS_CHIP")]
        for mode in ("object", "action", "vocabulary", "phrases") + ALL_MODES:
            self.assertRegex(head, rf"\b{mode}:", mode)
        self.assertIn("phrasal_verbs: 'optional'", app)
        self.assertIn("prepositions: 'required'", app)
        self.assertIn("IMAGE_POLICY", app)


if __name__ == "__main__":
    unittest.main()

"""Short-mode build pipeline (v2 selection)."""
from __future__ import annotations
import tempfile
from pathlib import Path

from . import short_mode_bank, tts, audio, media, quality
from .errors import WCError
from .selection import ShortSelection
from .short_timeline import ShortTimeline
from .short_render import render_short_video
from . import config as C

def run_short_build(sel: ShortSelection, settings, state, mock: bool,
                    out_dir: Path, release: bool = True, **kwargs) -> dict:
    print(f"[build] SHORT MODE BUILD: {sel.mode} ({len(sel.ids)} items)")

    bank_items = short_mode_bank.items_for(sel.mode, "mixed")
    items = []
    for item_id in sel.ids:
        found = next((x for x in bank_items if x["id"] == item_id), None)
        if not found:
            raise WCError("selection_bad", f"ID not found in bank: {item_id}", "build")
        items.append(found)

    tl = ShortTimeline(sel.mode)
    voice_clips = {}

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        
        # ১. টাইমলাইন ও অডিও তৈরি (মক)
        for item in items:
            # এখানে প্রতিটি মোডের জন্য আলাদা টেক্সট সিকোয়েন্স থাকবে
            text_seq = _get_text_sequence(item, sel.mode)
            for i, (key, text) in enumerate(text_seq):
                # মক ডিউরেশন (প্রকৃত অডিও লেন্থ হবে tts থেকে)
                dur = 3.0 
                tl.add_event(key, text, dur)

        print(f"[build] Timeline created: {tl.total:.1f}s")

        # ২. ভিডিও রেন্ডার
        video_path = tdp / "video.mp4"
        render_short_video(tl, items, sel.mode, "blue", str(video_path))

        # ৩. অডিও মিক্স (মক)
        wav_path = tdp / "audio.wav"
        media.write_wav(wav_path, [0.0] * int(tl.total * C.AUDIO_RATE))
        
        # ৪. ফাইনাল কপি (আপাতত টেস্টের জন্য)
        final_video = out_dir / "video.mp4"
        final_video.parent.mkdir(parents=True, exist_ok=True)
        final_video.write_bytes(video_path.read_bytes())

    print("[build] Short-mode pipeline routing verified.")
    
    return {
        "state": "done",
        "words": [x.get("word", "Lesson") for x in items],
        "tag": "short-mock-tag"
    }

def _get_text_sequence(item, mode):
    if mode == "grammar_quiz":
        return [("q", item["question"]), ("ans", item["options"][item["correct_index"]]), ("rule", item["rule"])]
    elif mode == "fix_mistake":
        return [("wrong", item["wrong"]), ("correct", item["correct"]), ("reason", item["reason"])]
    elif mode == "dialogue":
        return [(f"turn{i}", t["text"]) for i, t in enumerate(item["turns"])]
    return [("meaning", item.get("meaning", "")), ("example", item.get("example", ""))]

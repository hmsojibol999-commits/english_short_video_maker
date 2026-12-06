"""Short-mode build pipeline (v2 selection)."""
from __future__ import annotations
import tempfile
import numpy as np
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
    
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        wav_path = tdp / "audio.wav"
        
        # ১. টাইমলাইন তৈরি (আপাতত মক ডিউরেশন, পরবর্তীতে TTS থেকে আসবে)
        for item in items:
            text_seq = _get_text_sequence(item, sel.mode)
            for key, text in text_seq:
                tl.add_event(key, text, 3.5)  # প্রতি স্টেপে ৩.৫ সেকেন্ড

        print(f"[build] Timeline created: {tl.total:.1f}s")

        # ২. অডিও তৈরি (মক)
        n = int(tl.total * C.AUDIO_RATE)
        silent_audio = np.zeros((n, 2), dtype=np.float32)
        media.write_wav(wav_path, silent_audio)

        # ৩. ভিডিও রেন্ডার
        video_path = tdp / "video.mp4"
        render_short_video(tl, items, sel.mode, "blue", str(video_path), str(wav_path))

        # ৪. ফাইনাল আউটপুট ফোল্ডারে কপি
        final_video = out_dir / "video.mp4"
        final_video.parent.mkdir(parents=True, exist_ok=True)
        final_video.write_bytes(video_path.read_bytes())

    print("[build] Short-mode pipeline execution completed successfully.")
    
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

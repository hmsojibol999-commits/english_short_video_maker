"""Production build for the five short learning modes (selection v2).

Uses the SAME engines as the photo modes: tts.VoiceEngine (Groq -> edge-tts, cache,
clean-up), audio.master_mix (voice polish, music, ducking, fades, loudness), the shared
ffmpeg encoder settings, Pixabay/Vision for photos, State for history and
build.publish_release for GitHub Releases. Nothing is faked: durations come from the
generated voice clips; a TTS failure stops the build with a clear error.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import tempfile
import time
from pathlib import Path

import numpy as np

from . import audio as A
from . import build as B          # shared helpers: _download, extract_frame, publish_release
from . import config as C
from . import errors as E
from . import llm, media, quality, sfx
from . import short_lesson as SL
from . import short_mode_bank as bank
from . import short_render as SR
from . import short_timeline as ST
from . import tts
from . import vision as V
from .mock import mock_photo
from .selection import ShortSelection
from .state import State
from .words import normalize



def log(msg: str) -> None:
    print(f"[build] {msg}", flush=True)


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _prepare_item(mode: str, source: dict) -> dict:
    """Apply the same render-facing fields that short_mode_bank.items_for adds."""
    item = dict(source)
    item["mode"] = mode
    item["type"] = mode
    item["category"] = item.get("topic", mode)
    item["search_query"] = item.get("image_query", "")
    item["image_check"] = item.get("image_query", "") if bank.image_policy(mode) != "none" else ""
    if mode == "grammar_quiz":
        item["word"] = item["question"]
        item["answer"] = item["options"][item["correct_index"]]
        item["label"] = item["answer"]
    elif mode == "fix_mistake":
        item["word"] = item["wrong"]
        item["question"] = "Find the mistake:"
        item["answer"] = item["correct"]
        item["label"] = item["correct"]
    elif mode == "phrasal_verbs":
        item["word"] = item["verb"] + " " + item["particle"]
        item["question"] = "What does this phrasal verb mean?"
        item["answer"] = item["meaning"]
        item["label"] = item["word"]
    elif mode == "prepositions":
        item["word"] = item["preposition"]
        item["question"] = "Choose the correct preposition:"
        item["answer"] = item["preposition"]
        item["label"] = item["preposition"]
    else:
        item["word"] = item["scenario"]
        item["question"] = item["scenario"]
        item["answer"] = " ".join(turn["text"] for turn in item["turns"])
        item["label"] = item["scenario"]
    item["image_policy"] = bank.image_policy(mode)
    item["slow_text"] = item["word"]
    item["spelling"] = item["word"]
    return item


def _all_script_text_ascii(value) -> bool:
    """Validate every script string (including nested keys/metadata) as ASCII."""
    if isinstance(value, str):
        return value.isascii()
    if isinstance(value, list):
        return all(_all_script_text_ascii(item) for item in value)
    if isinstance(value, dict):
        return all(_all_script_text_ascii(key) and _all_script_text_ascii(item)
                   for key, item in value.items())
    return True


def resolve_items(sel: ShortSelection, state: State | None = None) -> list:
    if not sel.script:
        by_id = {x["id"]: x for x in bank.items_for(sel.mode, "mixed")}
        items = []
        for item_id in sel.ids:
            if item_id not in by_id:
                raise E.WCError(E.SELECTION_BAD, f"ID not found in bank: {item_id}", "build")
            items.append(by_id[item_id])
        return items

    if state is None:
        raise E.WCError(E.SELECTION_BAD, "custom script requires the state branch", "selection")
    if sel.script != f"sessions/{sel.sid}/script.json":
        raise E.WCError(E.SELECTION_BAD, "custom script path must be sessions/<sid>/script.json", "selection")
    script_path = state.p(sel.script)
    if not script_path.is_file():
        raise E.WCError(E.SELECTION_BAD, f"custom script file not found: {sel.script}", "selection")
    try:
        if script_path.stat().st_size > 512_000:
            raise E.WCError(E.SELECTION_BAD, "custom script is too large (max 500 KB)", "selection")
        payload = json.loads(script_path.read_text(encoding="utf-8"))
    except E.WCError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as ex:
        raise E.WCError(E.SELECTION_BAD, f"cannot read custom script JSON: {ex}", "selection")
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise E.WCError(E.SELECTION_BAD, "custom script must be an object with an items array", "selection")
    if payload.get("mode") not in (None, sel.mode):
        raise E.WCError(E.SELECTION_BAD, f"custom script mode does not match selection mode {sel.mode}", "selection")
    if not _all_script_text_ascii(payload):
        raise E.WCError(E.SELECTION_BAD, "custom script must contain ASCII text only", "selection")
    raw_items = payload["items"]
    if len(raw_items) != len(sel.ids):
        raise E.WCError(E.SELECTION_BAD, f"custom script has {len(raw_items)} items; selection has {len(sel.ids)}", "selection")
    items = []
    for index, (raw, selected_id) in enumerate(zip(raw_items, sel.ids), 1):
        if not isinstance(raw, dict):
            raise E.WCError(E.SELECTION_BAD, f"custom script item {index} must be an object", "selection")
        item_id = raw.get("id")
        if item_id != selected_id:
            raise E.WCError(E.SELECTION_BAD,
                            f"custom script item {index} ID mismatch: expected {selected_id}, got {item_id}", "selection")
        errors = bank.validate_item(sel.mode, raw)
        if errors:
            raise E.WCError(E.SELECTION_BAD,
                            f"custom script item {index} ({selected_id}): " + "; ".join(errors), "selection")
        items.append(_prepare_item(sel.mode, raw))
    return items


# ------------------------------------------------------------------ images
def collect_images(sel: ShortSelection, items: list, cand: dict | None, state, workdir: Path,
                   settings, mock: bool) -> tuple:
    """Return (paths {item id: png}, infos {item id: info}, credits list, notes list).

    required (prepositions): a missing/unreadable/rejected image stops the build.
    optional (phrasal_verbs): the lesson is built text-only and a note says why.
    text-only modes never download anything."""
    from . import render as R
    from .pixabay import Pixabay
    policy = bank.image_policy(sel.mode)
    paths, infos, credits, notes = {}, {}, [], []
    if policy == "none":
        return paths, infos, credits, notes
    by_pid = {}
    for w in (cand or {}).get("words", []):
        for p in w.get("photos", []):
            by_pid[p["id"]] = p
    for i, item in enumerate(items):
        pick = (sel.images or {}).get(item["id"])
        if not pick:
            if policy == "required":
                raise E.WCError(E.IMAGE_MISSING, f"{item['word']}: this mode needs an image for every "
                                f"item, but none was selected", "download")
            notes.append(f"no image for '{item['word']}': text-only lesson")
            continue
        raw = workdir / f"raw{i}.img"
        credit = {"item": item["id"], "word": item["word"]}
        try:
            if "u" in pick:
                if state is None:
                    raise E.WCError(E.IMAGE_MISSING, "uploads need the state branch", "download")
                src = state.p(pick["u"])
                if not src.exists():
                    raise E.WCError(E.IMAGE_MISSING, f"uploaded image missing: {pick['u']}", "download")
                shutil.copyfile(src, raw)
                credit.update(credit="User-supplied image", license="provided by the channel owner")
            else:
                pid, meta = pick["p"], by_pid.get(pick["p"])
                if mock:
                    mock_photo(pid or 1, item["word"]).save(raw, "JPEG", quality=92)
                else:
                    if meta is None:
                        raise E.WCError(E.SELECTION_BAD, f"photo {pid} not in candidates.json", "download")
                    try:
                        B._download([meta.get("original"), meta.get("large")], raw)
                    except E.WCError as first:       # Pixabay links expire: ask for fresh ones once
                        try:
                            fresh = Pixabay(cache_dir=state.p("pixabay-cache") if state else None).by_id(pid)
                        except E.WCError:
                            fresh = None
                        if not fresh:
                            raise first
                        meta = {**meta, "original": fresh["original"], "large": fresh["large"]}
                        B._download([meta.get("original"), meta.get("large")], raw)
                credit.update(pixabay_id=pid, photographer=(meta or {}).get("photographer", "Mock Photographer"),
                              photographer_url=(meta or {}).get("photographer_url", ""),
                              photo_url=(meta or {}).get("url", ""), source="Pixabay",
                              license="https://pixabay.com/service/license-summary/")
            try:
                info = R.prep_image(raw, workdir / f"work{i}.png")
            except Exception as ex:                      # noqa: BLE001
                raise E.WCError(E.IMAGE_MISSING, f"cannot read image for {item['word']}: {ex}", "download")
            # vision gate (Pixabay photos only; never blocks when the model is unavailable/unsure)
            if "u" not in pick and not mock and getattr(settings, "vision_gate", True) and llm.available():
                res = V.check_photo(item.get("image_check") or item["word"],
                                    V.data_url_from_file(workdir / f"work{i}.png"), settings.vision_model)
                credit["vision"] = res["verdict"]
                log(f"   vision {item['id']}: {res['verdict']} ({res.get('subject', '')})")
                if res["verdict"] == "no":
                    raise E.WCError(E.IMAGE_MISMATCH,
                                    f"{item['word']} (photo shows: {res.get('subject') or 'something else'})",
                                    "vision")
                if res["verdict"] == "unsure":
                    notes.append(f"vision check unsure for '{item['word']}': review the photo yourself")
            # display copy: larger than the legacy work image because the photo is shown still
            from PIL import Image, ImageOps
            im = ImageOps.exif_transpose(Image.open(raw)).convert("RGB")
            if max(im.size) > 1800:
                k = 1800 / max(im.size)
                im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
            show = workdir / f"show{i}.png"
            im.save(show, "PNG", compress_level=1)
        except E.WCError as ex:
            if policy == "required":
                raise
            notes.append(f"image skipped for '{item['word']}' ({ex.code}: {ex.detail[:120]}): text-only lesson")
            log(f"   optional image dropped for {item['id']}: {ex.code}")
            continue
        credit["resolution"] = f"{info['width']}x{info['height']}"
        credit["upscaled_flag"] = bool(info["upscaled"] or info["upscaled_at_zoom"])
        paths[item["id"]] = str(show)
        infos[item["id"]] = info
        credits.append(credit)
    # Optional phrasal-verb imagery is all-or-nothing so the same video never mixes
    # photo-card and text-card layouts between items.
    if policy == "optional" and not paths and items:
        notes.append("optional image layout fallback: using text-only layout because no usable photos were selected")
    if policy == "optional" and paths and len(paths) != len(items):
        missing = [item.get("word", item["id"]) for item in items if item["id"] not in paths]
        notes.append("optional image layout fallback: photos were disabled for every item because "
                     "at least one item had no usable image (" + ", ".join(missing) + ")")
        log("   optional image layout fallback: using text-only layout for the whole video")
        return {}, {}, [], notes
    return paths, infos, credits, notes


# ------------------------------------------------------------------ voices
def render_clips(engine: tts.VoiceEngine, steps: list) -> dict:
    """One real voice clip per ClipSpec. A failure raises WCError(tts_failed)."""
    clips = {}
    for st in steps:
        for c in st.clips:
            x = engine.render(c.text, c.role, slow=c.slow)
            if len(x) < int(0.15 * C.AUDIO_RATE):
                raise E.WCError(E.TTS_FAILED, f"voice returned no usable audio for: {c.text!r}", "tts")
            clips[c.key] = x
    return clips


def mix_audio(tl: ST.ShortTimeline, clips: dict, settings) -> tuple:
    """Place the clips and effects on the timeline and run the shared master mix."""
    n = int(round(tl.total * C.AUDIO_RATE))
    voice = np.zeros(n, dtype=np.float32)
    fx = np.zeros(n, dtype=np.float32)
    effects = sfx.make_all()
    for t, kind, key in tl.audio_events():
        if kind == "voice":
            A.place(voice, clips[key], t, A.VOICE_GAIN)
        else:
            A.place(fx, effects[key], t, A.SFX_GAIN[key])
    music_dir = C.MUSIC_DIR if any(C.MUSIC_DIR.glob("*.mp3")) else None
    return A.master_mix(voice, fx, tl.total, settings, music_dir)


# ------------------------------------------------------------------ outputs
def make_contact_sheet(video: Path, tl: ST.ShortTimeline, out: Path, workdir: Path) -> None:
    from PIL import Image
    thumbs = []
    for k, (_label, t) in enumerate(tl.key_times()):
        fp = workdir / f"ks{k}.jpg"
        B.extract_frame(video, min(t, tl.total - 0.1), fp)
        thumbs.append(Image.open(fp).convert("RGB").resize((216, 384), Image.LANCZOS))
    cols = 8
    rows = (len(thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * 216, rows * 384), (20, 20, 24))
    for i, im in enumerate(thumbs):
        sheet.paste(im, ((i % cols) * 216, (i // cols) * 384))
    sheet.save(out, "JPEG", quality=88)


def build_caption(mode: str, items: list, settings) -> dict:
    """Deterministic, platform-neutral post caption built from the selected lesson items."""
    hook_lines = SL.hook_lines(mode, len(items))
    hook = " ".join(hook_lines)
    points = []
    for item in items:
        if mode == "grammar_quiz":
            points.extend([f"Grammar: {item['question']}",
                           f"Correct answer: {item['options'][item['correct_index']]} - {item['rule']}"])
        elif mode == "fix_mistake":
            points.extend([f"Fix it: {item['wrong']} -> {item['correct']}", item["reason"]])
        elif mode == "phrasal_verbs":
            points.extend([f"{item['verb']} {item['particle']}: {item['meaning']}", item["examples"][0]])
        elif mode == "prepositions":
            points.extend([f"{item['preposition']}: {item['meaning']}", item["example"]])
        elif mode == "dialogue":
            points.extend([f"{item['scenario']}: {item['key_phrase']}", item["turns"][0]["text"]])
    unique = []
    for point in points:
        clean = " ".join(str(point).split())
        if clean and clean not in unique:
            unique.append(clean)
        if len(unique) == 3:
            break
    while len(unique) < 2:
        unique.append("Practice the examples aloud and use them in a real conversation.")
    handle = str(getattr(settings, "channel_handle", "") or "").strip()
    cta = f"Follow {handle if handle.startswith('@') else '@' + handle} for more short English lessons." if handle else           "Follow for more short English lessons, and comment with your answer."
    mode_tags = {
        "grammar_quiz": "#EnglishGrammar #GrammarQuiz",
        "fix_mistake": "#EnglishGrammar #FixTheMistake",
        "phrasal_verbs": "#PhrasalVerbs #EnglishVocabulary",
        "prepositions": "#EnglishGrammar #Prepositions",
        "dialogue": "#SpokenEnglish #DailyDialogue",
    }[mode]
    hashtags = ["#LearnEnglish", *mode_tags.split(), "#SpeakEnglish", "#EnglishTips", "#DailyEnglish"]
    caption = hook + "\n\nWhat you'll learn:\n" + "\n".join(f"- {p}" for p in unique)
    caption += "\n\n" + cta + "\n\n" + " ".join(hashtags[:8])
    return {"hook": hook, "learning_points": unique, "cta": cta,
            "hashtags": hashtags[:8], "text": caption}


def release_notes(tag: str, sel: ShortSelection, items: list, theme: dict, credits: list,
                  engine: tts.VoiceEngine, checks: list, notes: list, mock: bool,
                  caption: dict | None = None) -> str:
    title = bank.modes()[sel.mode]
    lines = [f"# WordClip {title} video {tag}", "", f"Mode: {title}",
             "Items: " + ", ".join(it["word"] for it in items), "",
             f"Theme: {theme['name']}  |  Voices: {engine.engines_summary()}"]
    if engine.fallback_notes:
        lines += ["", "Voice notes:"] + [f"- {n}" for n in engine.fallback_notes]
    lines += ["", "## Sources and credits",
              ("Lesson text: user-provided custom script." if sel.script else
               "Lesson text: original content from the project's built-in lesson bank.")]
    if credits:
        lines.append("Photos provided by [Pixabay](https://pixabay.com).")
        for c in credits:
            if c.get("photographer"):
                lines.append(f"- {c['word']}: [{c['photographer']}]({c.get('photographer_url', '')}) on Pixabay"
                             + (f" ([photo]({c['photo_url']}))" if c.get("photo_url") else ""))
            else:
                lines.append(f"- {c['word']}: {c.get('credit', '')}")
    if notes:
        lines += ["", "## Notes"] + [f"- {n}" for n in notes]
    if caption:
        lines += ["", "## Ready-to-post caption", "", "```text", caption["text"], "```"]
        lines.append("Caption files are attached as caption.txt and caption.json.")
    lines += ["", "## Quality checks"]
    lines += [f"- {'PASS' if r['ok'] else 'FAIL'}: {r['name']} ({r['detail']})" for r in checks]
    if mock:
        lines += ["", "MOCK BUILD: synthetic tones, NOT real speech. Not for publishing."]
    return "\n".join(lines) + "\n"


def skipped_ids(sel: ShortSelection) -> list:
    """Skipped entries may be item ids or (v1-style) words; return the matching item ids."""
    if not sel.skipped:
        return []
    ids = {x["id"]: x for x in bank.items_for(sel.mode, "mixed")}
    by_word = {normalize(x["word"]): x["id"] for x in ids.values()}
    out = []
    for s in sel.skipped:
        i = s if s in ids else by_word.get(normalize(s))
        if i and i not in out:
            out.append(i)
    return out


def _persist_static_audio(state: State, engine, steps: list) -> None:
    """Keep the intro/outro clips (same text every video) on the state branch so later builds
    reuse them. Lesson clips are never stored: every item is used once."""
    static = {c.text for st in steps if st.kind in ("intro", "outro") for c in st.clips}
    ac = state.p("audio-cache")
    ac.mkdir(exist_ok=True)
    for text, path in engine.used_files:
        if text in static and Path(path).exists():
            shutil.copyfile(path, ac / Path(path).name)


def persist_history(state: State, sel: ShortSelection, items: list, result: dict,
                    engine: tts.VoiceEngine, steps: list) -> None:
    """After a successful build ONLY: used/skipped history, static TTS cache, build.json."""
    state.append_lines(f"used_items/{sel.mode}.txt", [x["id"] for x in items])
    skipped = [i for i in skipped_ids(sel) if i not in sel.ids]
    if skipped:
        state.append_lines(f"bad_items/{sel.mode}.txt", skipped)
    _persist_static_audio(state, engine, steps)
    state.write_json(f"sessions/{sel.sid}/build.json", result)
    state.commit_push(f"build {sel.sid} {result['tag']}")


# ------------------------------------------------------------------ main entry
def run_short_build(sel: ShortSelection, settings, state: State | None, mock: bool, out_dir: Path,
                    release: bool = True, workers: int | None = None, **_ignored) -> dict:
    log(f"SHORT MODE BUILD: {sel.mode} ({len(sel.ids)} items)")
    if mock and release:
        raise E.WCError(E.RELEASE_FAILED, "mock builds use synthetic tones and cannot be published; "
                        "use --no-release with --mock", "release")
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="wordclip-short-"))
    t0 = time.time()
    try:
        items = resolve_items(sel, state)
        cand = state.read_json(f"sessions/{sel.sid}/candidates.json") if state else None
        log("1/6 images")
        images, infos, credits, notes = collect_images(sel, items, cand, state, work, settings, mock)

        log("2/6 voices")
        steps = SL.plan_video(sel.mode, items, settings, images)
        SL.check_plan(steps)
        cache = work / "audio-cache"
        if state and state.p("audio-cache").exists():
            shutil.copytree(state.p("audio-cache"), cache, dirs_exist_ok=True)
        engine = tts.VoiceEngine(settings, cache, mock=mock)
        clips = render_clips(engine, steps)
        log(f"voice engines: {engine.engines_summary()}")
        tl = ST.build_short_timeline(sel.mode, steps,
                                     {k: len(v) / C.AUDIO_RATE for k, v in clips.items()},
                                     fps=getattr(settings, "short_fps", 30))
        problems = ST.validate_timeline(tl)
        if problems:
            raise E.WCError(E.RENDER_FAILED, "timeline inconsistent: " + "; ".join(problems), "timeline")
        theme = C.pick_theme(sel.sid, None if sel.theme == "auto" else sel.theme)
        if settings.theme not in ("auto", "") and sel.theme == "auto":
            theme = C.pick_theme(sel.sid, settings.theme)
        log(f"theme={theme['name']} duration={tl.total:.2f}s frames={tl.frames()} steps={len(tl.events)}")

        log("3/6 audio mix")
        stereo, ainfo = mix_audio(tl, clips, settings)
        wav = work / "mix.wav"
        media.write_wav(wav, stereo)

        log("4/6 rendering frames")
        video = out_dir / "video.mp4"
        SR.render_short_video(tl, theme, settings.channel_handle, str(wav), str(video), workers=workers,
                              progress=lambda i, n: log(f"   frame {i}/{n}"))

        log("5/6 quality gates + extras")
        cover = out_dir / "cover.jpg"
        B.extract_frame(video, tl.cover_time(), cover)
        sheet = out_dir / "contact-sheet.jpg"
        make_contact_sheet(video, tl, sheet, work)
        credits_path = out_dir / "credits.json"
        caption = build_caption(sel.mode, items, settings)
        caption_text = out_dir / "caption.txt"
        caption_text.write_text(caption["text"] + "\n", encoding="utf-8")
        caption_json = out_dir / "caption.json"
        caption_json.write_text(json.dumps(caption, ensure_ascii=True, indent=1), encoding="utf-8")
        credits_path.write_text(json.dumps(
            {"generated": _now(), "mode": sel.mode, "mode_title": bank.modes()[sel.mode],
             "lesson_source": "user-provided custom script" if sel.script else "built-in lesson bank (original text)",
             "text_license": "User-provided script text." if sel.script else
                            "Lesson text is original project content; no third-party text is used.",
             "voice_note": "Narration is generated by the configured TTS providers (Groq Orpheus, "
                           "fallback edge-tts); no recorded human voices are used.",
             "music": "assets/music/lingobits_loop.mp3 (made by the project, royalty-free)",
             "mock": bool(mock), "notes": notes,
             "photos_source": "Pixabay (https://pixabay.com)" if credits else "none (text-only video)",
             "items": [x["id"] for x in items], "credits": credits,
             "voice_engines": engine.engines_used}, ensure_ascii=False, indent=1), encoding="utf-8")
        displayed = [t for st in steps for t in SL.displayed_texts(st)]
        checks = quality.check_short_video(
            video, sel.mode, sel.ids, infos, tl.total, tl=tl, clips=clips,
            required_images=bank.image_policy(sel.mode) == "required", displayed=displayed, mock=mock)
        checks += quality.check_assets({"video.mp4": video, "cover.jpg": cover,
                                        "contact-sheet.jpg": sheet})
        checks += quality.check_assets({"credits.json": credits_path}, min_size=20)   # tiny for text-only
        checks += quality.check_assets({"caption.txt": caption_text, "caption.json": caption_json}, min_size=20)
        if sel.mode == "phrasal_verbs":
            fallback = [n for n in notes if "image" in n.lower() and "fallback" in n.lower()]
            checks.append({"name": "optional image layout fallback", "ok": True,
                           "detail": "; ".join(fallback) if fallback else
                                     ("all items use photo cards" if images else "all items use text-only cards"),
                           "hard": False})
        checks.append(quality.check_frame_not_blank(cover))
        report = out_dir / "quality-report.json"
        report.write_text(json.dumps(checks, indent=1), encoding="utf-8")
        for r in checks:
            log(f"   {'PASS' if r['ok'] else 'FAIL'} {r['name']}: {r['detail']}")
        quality.assert_all(checks)

        tag = "video-" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
        notes_path = out_dir / "notes.md"
        notes_path.write_text(release_notes(tag, sel, items, theme, credits, engine, checks, notes, mock,
                                            caption=caption), encoding="utf-8")
        result = {"state": "done", "tag": tag, "mode": sel.mode, "level": "",
                  "words": [x["word"] for x in items], "item_ids": [x["id"] for x in items],
                  "theme": theme["name"], "fps": tl.fps, "voices": engine.engines_used, "mock": bool(mock),
                  "duration": round(tl.total, 2), "images": sorted(images), "notes": notes,
                  "caption_text": caption["text"], "caption": caption,
                  "seconds": round(time.time() - t0), "at": _now(),
                  "flagged": [c["word"] for c in credits if c.get("upscaled_flag")]}
        meta = out_dir / "build-metadata.json"
        meta.write_text(json.dumps({**result, "steps": [
            {"uid": e.uid, "start": round(e.start, 3), "end": round(e.end, 3),
             "clips": [{"key": c.key, "start": round(c.start, 3), "duration": round(c.duration, 3),
                        "text": c.text} for c in e.clips]} for e in tl.events],
            "audio": {"music": ainfo.get("music"), "peak": round(float(ainfo.get("peak", 0)), 4)}},
            indent=1), encoding="utf-8")
        if release:
            log("6/6 publishing release " + tag)
            result["url"] = B.publish_release(
                tag, [video, cover, sheet, credits_path, report, meta, caption_text, caption_json], notes_path,
                f"WordClip {bank.modes()[sel.mode]}: " + ", ".join(result["words"]))
        if state and not mock and not sel.script:
            persist_history(state, sel, items, result, engine, steps)
        elif state:
            if sel.script and not mock:
                _persist_static_audio(state, engine, steps)
            state.write_json(f"sessions/{sel.sid}/build.json", result)
            state.commit_push(("custom script build " if sel.script and not mock else "mock build ") + sel.sid)
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)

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
from . import caption as CAP
from . import config as C
from . import errors as E
from . import enrich, llm, media, quality, sfx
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


MAX_SCRIPT_BYTES = 40000


def script_items(sel: ShortSelection, state) -> list:
    """Items of a user-written script on the state branch, validated like bank items."""
    def bad(msg):
        raise E.WCError(E.SELECTION_BAD, f"script: {msg}", "build")
    if state is None:
        bad("a custom script needs the state branch")
    path = state.p(sel.script)
    if path.is_symlink() or not path.is_file():
        bad(f"file not found: {sel.script}")
    if path.stat().st_size > MAX_SCRIPT_BYTES:
        bad("file is too large")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as ex:
        bad(f"not valid JSON: {ex}")
    if isinstance(data, dict):
        if data.get("mode", sel.mode) != sel.mode:
            bad(f"written for mode {data.get('mode')!r}, not {sel.mode!r}")
        data = data.get("items")
    items, errors = bank.load_script_items(sel.mode, data)
    if errors:
        bad("; ".join(errors[:5]))
    return items


def resolve_items(sel: ShortSelection, state=None) -> list:
    if sel.script:
        by_id = {x["id"]: x for x in script_items(sel, state)}
        missing = [i for i in sel.ids if i not in by_id]
        if missing:
            raise E.WCError(E.SELECTION_BAD, f"ID not found in script: {missing[0]}", "build")
        return [by_id[i] for i in sel.ids]
    by_id = {x["id"]: x for x in bank.items_for(sel.mode, "mixed")}
    items = []
    for item_id in sel.ids:
        if item_id not in by_id:
            raise E.WCError(E.SELECTION_BAD, f"ID not found in bank: {item_id}", "build")
        items.append(by_id[item_id])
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
            if policy == "required" and not sel.script:      # scripts get the animated picture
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
    return paths, infos, credits, notes


# ------------------------------------------------------------------ voices
def render_clips(engine: tts.VoiceEngine, steps: list) -> dict:
    """One real voice clip per ClipSpec. A failure raises WCError(tts_failed)."""
    clips = {}
    for st in steps:
        for c in st.clips:
            engine.style = c.style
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
    effects = {**sfx.make_all(), "correct": sfx.correct(), **{k: fn() for k, fn in sfx.SHORT_EXTRA.items()}}
    for t, kind, key in tl.audio_events():
        if kind == "voice":
            A.place(voice, clips[key], t, A.VOICE_GAIN)
        else:
            A.place(fx, effects[key], t, A.SFX_GAIN[key])
    tl.envelope = voice_envelope(voice, tl.fps)            # drives the presenter's mouth
    music_dir = C.MUSIC_DIR if any(C.MUSIC_DIR.glob("*.mp3")) else None
    return A.master_mix(voice, fx, tl.total, settings, music_dir)


def voice_envelope(voice: np.ndarray, fps: int) -> list:
    """Per video frame voice loudness 0..1."""
    hop = C.AUDIO_RATE // fps
    n = len(voice) // hop
    if n == 0:
        return []
    rms = np.sqrt((voice[: n * hop].reshape(n, hop) ** 2).mean(axis=1))
    top = float(np.percentile(rms, 95)) or 1.0
    return [round(float(min(1.0, v / top)), 3) for v in rms]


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


def release_notes(tag: str, sel: ShortSelection, items: list, theme: dict, credits: list,
                  engine: tts.VoiceEngine, checks: list, notes: list, mock: bool,
                  caption: str = "") -> str:
    title = bank.modes()[sel.mode]
    lines = [f"# WordClip {title} video {tag}", "", f"Mode: {title}",
             "Items: " + ", ".join(it["word"] for it in items), "",
             f"Theme: {theme['name']}  |  Voices: {engine.engines_summary()}"]
    if engine.fallback_notes:
        lines += ["", "Voice notes:"] + [f"- {n}" for n in engine.fallback_notes]
    lines += ["", "## Sources and credits",
              "Lesson text: custom script supplied by the channel owner." if sel.script else
              "Lesson text: original content from the project's built-in lesson bank."]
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
    lines += ["", "## Quality checks"]
    lines += [f"- {'PASS' if r['ok'] else 'FAIL'}: {r['name']} ({r['detail']})" for r in checks]
    if caption:
        lines += ["", "## Caption (copy and paste)", "```", caption.rstrip(), "```"]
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
        items, ai_notes = enrich.enrich(sel.mode, items, settings, mock)
        log("1/6 images")
        images, infos, credits, notes = collect_images(sel, items, cand, state, work, settings, mock)
        if sel.mode == "phrasal_verbs" and images:     # the others get a drawn card, not a bare layout
            notes = [n.replace("text-only lesson", "drawn keyword card used") for n in notes]

        notes += ai_notes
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
                                     fps=settings.fps, subtitles=settings.subtitles)
        tl.mascot = bool(getattr(settings, "mascot", True))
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
        credits_path.write_text(json.dumps(
            {"generated": _now(), "mode": sel.mode, "mode_title": bank.modes()[sel.mode],
             "lesson_source": "custom script" if sel.script else "built-in lesson bank (original text)",
             "text_license": "Script text was supplied by the channel owner." if sel.script else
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
            required_images=bank.image_policy(sel.mode) == "required" and not sel.script, displayed=displayed, mock=mock)
        checks += quality.check_assets({"video.mp4": video, "cover.jpg": cover,
                                        "contact-sheet.jpg": sheet})
        checks += quality.check_assets({"credits.json": credits_path}, min_size=20)   # tiny for text-only
        checks.append(quality.check_frame_not_blank(cover))
        cards = [b["card"] for st in steps if st.uid.endswith(".term") for b in st.blocks
                 if b["type"] == "image" and not b["path"]]
        if sel.mode == "phrasal_verbs":
            checks.append(quality._ok("photo layout consistent", True,
                                      ("drawn keyword card used for: " + ", ".join(cards)) if cards
                                      else ("photos" if images else "text-only layout"), hard=False))
        report = out_dir / "quality-report.json"
        report.write_text(json.dumps(checks, indent=1), encoding="utf-8")
        for r in checks:
            log(f"   {'PASS' if r['ok'] else 'FAIL'} {r['name']}: {r['detail']}")
        quality.assert_all(checks)

        cap = CAP.build_caption(sel.mode, items, settings.channel_handle)
        cap_txt, cap_json = out_dir / "caption.txt", out_dir / "caption.json"
        cap_txt.write_text(cap["text"], encoding="utf-8")
        cap_json.write_text(json.dumps(cap, indent=1), encoding="utf-8")
        tag = "video-" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
        notes_path = out_dir / "notes.md"
        notes_path.write_text(release_notes(tag, sel, items, theme, credits, engine, checks, notes, mock,
                                            cap["text"]),
                              encoding="utf-8")
        result = {"state": "done", "tag": tag, "mode": sel.mode, "level": "",
                  "words": [x["word"] for x in items], "item_ids": [x["id"] for x in items],
                  "theme": theme["name"], "voices": engine.engines_used, "mock": bool(mock),
                  "duration": round(tl.total, 2), "images": sorted(images), "notes": notes,
                  "seconds": round(time.time() - t0), "at": _now(), "caption": cap["text"],
                  "custom_script": bool(sel.script),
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
                tag, [video, cover, sheet, credits_path, report, meta, cap_txt, cap_json],
                notes_path,
                f"WordClip {bank.modes()[sel.mode]}: " + ", ".join(result["words"]))
        if state and not mock and not sel.script:      # custom scripts never touch bank history
            persist_history(state, sel, items, result, engine, steps)
        elif state:
            state.write_json(f"sessions/{sel.sid}/build.json", result)
            state.commit_push(f"{'mock' if mock else 'custom'} build {sel.sid}")
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)

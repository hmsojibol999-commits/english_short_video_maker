# CHANGELOG - short learning modes

- engine/short_build.py: real TTS, clip-length timeline, shared audio master mix and encoder, images (none/optional/required) with Vision gate, cover, contact sheet, credits, quality report, build metadata, notes, optional Release, history after success, static TTS cache persistence.
- engine/short_lesson.py (new): lesson plans for the five modes (displayed blocks + narration).
- engine/short_timeline.py: timeline from real audio durations (legacy add_event kept).
- engine/short_render.py: full layouts (real options, speaker names, term/meaning/examples, photo card), safe-zone preflight, ffmpeg errors reported.
- engine/audio.py: `master_mix` extracted from `build_mix` (shared).
- engine/quality.py: short-mode gate (`check_short_video`, `check_narration`, `short_duration_range`); `check_assets(min_size)`.
- engine/prepare.py: `build_image_mode_candidates` (phrasal optional, prepositions required).
- engine/selection.py: v2 `img`, item count check, skipped ids.
- engine/short_mode_bank.py: `image_policy`, `image_check` for image modes.
- docs/app.js, docs/core.js, docs/sw.js, workflows/prepare.yml (both copies), tests/test_short_pipeline.py, tests/test_core.js: five-mode UI, `img` selection format and tests (present at hand-over; reviewed, not re-written).
- README.md, HANDOFF.md, ARCHITECTURE.md, CHANGELOG.md, TEST_REPORT.md.
## Short modes: subtitles, sound timing, visual polish, captions, custom scripts (2026-12-08)

- Subtitle pill for narration that is not already on screen (`subtitles` in config.yaml).
- Sound effects start before the reveal and are checked against voice onsets; soft "correct" ding in quiz modes.
- Explanations: sentence-level clips, contractions, slower rate, pauses, Orpheus direction (`explain_*`).
  Narration is still synthetic text-to-speech.
- Optional item fields: `explain`, `tip`, `common_mistake`, `contrast`.
- Phrasal verbs: photo-less items get a drawn keyword card; logged in the quality report.
- `fps: 30 | 60` for short modes. Output stays 1080x1920.
- Animated cards, word reveal, verb/particle colours, strike-and-replace, arrows, confetti, Ken Burns.
- `caption.txt` / `caption.json` as release assets, in the notes and in the app (Copy caption).
- Custom script mode in the app (`sessions/<sid>/script.json`); no bank history is written.
- Better AI prompt (asks for a code block with a copy button); tolerant script parsing.
- Fix: long dialogues and items with optional fields no longer fail the layout or duration checks.
- Fix: the audio mixer could crash when the music bed was one sample short.


## Motion upgrade
- Presenter character (engine/mascot.py): lip-sync to the real voice, poses and reaction badges. `mascot: false` hides it.
- Animated position pictures for prepositions (engine/diagram.py) - used when no photo is given.
- Intro, "For example", answers and key phrases are separate voice clips with real pauses.
- Longer reading time, breathing room between items, pop-overshoot entrances, voice-synced text reveal.
- New sounds: click, bubble, riser; sounds for every new card. Default fps 60.
- AI helper (engine/enrich.py, `ai_enrich`): opening line + missing tips, never edits the lesson.
- Custom scripts: photos optional; new fields `memory_trick`, `hook`; much stronger copy-prompt.

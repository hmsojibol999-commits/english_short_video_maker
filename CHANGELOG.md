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

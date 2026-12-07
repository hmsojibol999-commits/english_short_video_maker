# HANDOFF — WordClip Studio learning modes update

## Project state

This updates the existing WordClip Studio codebase; it does not create a separate application. The update is pushed to branch `work/learning-modes-auto-images` and proposed in Pull Request #1. It has not yet been merged into `main` or deployed to the live GitHub Pages app. Existing rendering, Pixabay integration, vision checks, TTS fallback, release publishing, settings and manual photo tools are retained.

## Product behavior

The Home page now supports four separate learning modes:

1. `object` — Object Learning, with object naming question and target-word spelling.
2. `action` — Action Learning, with an action question and a complete present-continuous sentence.
3. `vocabulary` — Useful Vocabulary, with a meaning and example.
4. `phrases` — Everyday Phrases, with a practical conversational prompt and response.

Each mode supports `A1`, `A2`, `B1`, and `mixed` levels. The word bank is bundled in `engine/learning_bank.py`; data records include stable item ID, mode, level, image query/check target, question, spoken answer, slow target pronunciation, display label, spelling, Bengali meaning and example where applicable.

Automatic mode is the default. After Prepare returns candidates, `docs/app.js` selects the first photo from each candidate's ranked list and dispatches Build. The unchecked Manual review option preserves the existing screen for choosing/changing candidate photos. Object-topic filtering only applies to Object Learning.

## Word history

After a successful build only:

- `used_items/object.txt`
- `used_items/action.txt`
- `used_items/vocabulary.txt`
- `used_items/phrases.txt`

Skipped items are recorded separately under `bad_items/<mode>.txt`. Object mode also reads/writes legacy `used_words.txt` and `bad_words.txt` for compatibility with the earlier project. Build failures do not append used IDs.

## Pixabay behavior

- Pixabay remains the only stock-image provider.
- Search metadata responses are stored in `pixabay-cache/` on the `state` branch and reused for the required 24-hour cache window. The cache envelope stores `cached_at` explicitly, so a Git checkout cannot reset the cache age through file modification times.
- Cache stores metadata/URLs, not image bytes or API keys.
- The app does not pre-download the vocabulary bank or retain a permanent image bank.
- Build downloads selected image files into a temporary work directory; the directory is deleted after completion.
- Existing creator attribution and photo-page links remain in `credits.json` and Release notes.
- Candidate ranking keeps the person penalty for object searches but does not penalize people when the requested target itself is a person/action scenario.

Review the current official Pixabay API documentation before changing request rates, caching or image handling: https://pixabay.com/api/docs/ .

## Video / audio pipeline

`engine/render.WordRes` now carries separate question, answer text, slow pronunciation target, answer label, optional subtitle, spelling target, vision target and mode. Existing four-positional-argument WordRes construction remains compatible.

`engine/build.make_clips` renders the item-specific question, full answer and slow pronunciation separately. `engine/draw.build_label` can show a multi-line answer and optional meaning. `engine.render.Scene` uses a learning-mode heading. The countdown, answer reveal animation, spelling and visual sparkles remain. The answer-reveal `chime` and `sparkle` audio events were removed so they no longer overlap the first answer pronunciation; their visual counterparts and other SFX remain.

## AI word generator

The former AI word-generation path is preserved in `engine/words.py` and `engine/prepare.py`. It is disabled by default through `allow_ai_word_generation: false`. If explicitly enabled, it is only an Object Learning fallback. The four mode banks remain independent; the Action/Vocabulary/Phrases banks do not invoke AI word generation.

Vision AI remains a separate optional function for checking photo relevance and deciding arrow placement. If vision credentials/model are unavailable, the current pipeline continues with Pixabay's metadata ranking and emits a warning; an automatic run may therefore choose a less reliable visual match. Manual review should be used when image quality is uncertain.

## GitHub Actions inputs

Both workflow copies (`.github/workflows/prepare.yml` and `github-workflows/prepare.yml`) have `mode` and `level` inputs in addition to category/refill inputs. The Home UI sends the mode and level. Refill reads those values from the session's saved `candidates.json`, so it keeps the existing mode/level.

## Important files changed

- Added `engine/learning_bank.py`.
- Added `tests/test_learning_modes.py`.
- Updated `engine/prepare.py`, `engine/build.py`, `engine/render.py`, `engine/draw.py`, `engine/config.py`, `engine/pixabay.py`, `engine/vision.py`, `engine/timeline.py`, `engine/errors.py`.
- Updated `docs/app.js`, `docs/core.js`, workflows, tests and `config.yaml`.
- Added `.github/workflows/ci.yml` to run Python tests and JavaScript checks on PRs and feature-branch pushes.
- Added `README.md`, `.env.example` and this file.

## Local checks run

Run these commands in the repository root:

```bash
python -m py_compile engine/*.py
node --check docs/app.js
node --check docs/core.js
python -m unittest discover -s tests -p 'test_learning_modes.py' -v
python -m unittest discover -s tests -p 'test_v6.py' -v
python -m unittest discover -s tests -p 'test_engine.py' -k TimelineTests -v
python -m unittest discover -s tests -p 'test_engine.py' -k PrepareFlowTests -v
python -m unittest discover -s tests -p 'test_engine.py' -k WordBankTests -v
python -m unittest discover -s tests -p 'test_engine.py' -k PixabayTests -v
node --test tests/test_core.js
```

Local verification on the user's Android/Termux environment (Python 3.13) completed successfully: the full test suite reported 181 tests passed; `python -m py_compile engine/*.py`, `node --check docs/app.js`, `node --check docs/core.js`, and `git diff --check` also passed. The added GitHub Actions CI workflow repeats the automated checks on the pull request. A real Pixabay search, actual Cloudflare/Groq/edge-tts calls, a live Prepare/Build Actions run, and a published three-item MP4 Release have not yet been verified; those are the remaining end-to-end checks after merge and deployment.

## Known limitations / follow-up review

- Current bundled bank size: Object 211 (A1 79 / A2 108 / B1 24), Action 64 (28 / 25 / 11), Useful Vocabulary 49 (18 / 20 / 11), Everyday Phrases 42 (16 / 16 / 10). The old word bank remains archived; only a small explicit allowlist of practical legacy objects is served. Add content in `_OBJECTS`, `_ACTIONS`, `_VOCAB` and `_PHRASES` in `engine/learning_bank.py`, preserving unique IDs within each mode. CEFR assignments are practical learning estimates, not official exam-list certification.
- The existing renderer is still a question/countdown/answer/spelling format. It adapts text and pronunciation per mode; Useful Vocabulary speaks its example sentence as part of the answer, while the video remains one scene per item rather than a multi-scene dialogue.
- Automatic image mode uses the first candidate after ranking/optional vision filtering. Manual review is safer if the vision provider is unavailable or the action is visually ambiguous.
- Do not change `words_per_video` casually; quality/layout tests and default UI are designed around three items.
- The old legacy Prepare path remains for regression compatibility. Normal UI calls the new mode-aware path explicitly.


---

# HANDOFF - short learning modes (Grammar Quiz, Fix the Mistake, Phrasal Verbs, Prepositions, Daily Dialogue)

## What changed
- `engine/short_build.py` rewritten: real TTS (`tts.VoiceEngine`), clip-length timeline, shared `audio.master_mix`, shared encoder (`render.encode_cmd`), image collection with Vision gate, cover / contact sheet / credits / quality report / build metadata / notes, optional `gh release`, history only after success.
- `engine/short_lesson.py` (new): pure lesson plans = what is displayed + what is spoken per step. `engine/short_timeline.py` rewritten (old `add_event` API kept). `engine/short_render.py` rewritten (auto-fit layouts, safe-zone preflight, ffmpeg stderr captured, errors as `WCError`).
- `engine/audio.py`: tail of `build_mix` extracted into `master_mix` (behaviour of photo modes unchanged).
- `engine/quality.py`: shared `_stream_checks`; new `check_short_video`, `check_narration`, `short_duration_range`. `check_video` results are unchanged.
- `engine/prepare.py`: `build_image_mode_candidates` (phrasal optional / prepositions required). `engine/selection.py`: v2 `img` map, expected item count, skipped ids. `engine/short_mode_bank.py`: `image_policy`, `image_check` for image modes.
- Frontend (`docs/app.js`, `docs/core.js`, `docs/sw.js`) and workflow descriptions already contained the five-mode UI wiring and the `img` selection format when this work was finished; they were reviewed against the engine contract and left as they were. `tests/test_short_pipeline.py` and `tests/test_core.js` already covered them.

## Behaviour notes
- Silent time: `LEAD_IN`, `CLIP_GAP`, `TAIL` in `short_timeline.py` and `THINK_SEC` in `short_lesson.py`. Everything else is real audio length.
- Duration gate for short modes: `6*n+6` .. `30*n+10` seconds (3 items: 24-100 s). The photo modes keep their old ranges.
- Reveal sounds are short pops/ticks/whoosh so they never cover the voice.
- Mock builds never record history and refuse `--release`.
- `...` in a key phrase is spoken as "something"; `_____` as "blank".

## Not verified against live services
Real Groq/edge-tts speech, live Pixabay search, Cloudflare/Groq Vision, a real `gh release create`, and the browser UI were NOT exercised. Run Prepare and Build once per mode from the app after deploying; check the quality report and the voice of the first dialogue.

## Known limitations / future work
- Long phrasal verbs with photo and two long examples shrink text to ~55 % (still legible); very long new bank items are rejected at render time with a clear error rather than overflowing.
- Photos are static (no Ken Burns / arrow) in the short modes.
- Bank sizes are about 24 items per mode; add more in `engine/short_mode_bank.py` (ASCII text only).

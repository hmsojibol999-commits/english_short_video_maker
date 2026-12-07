# TEST REPORT

Environment: Linux, Python 3.12, ffmpeg with libx264/aac/loudnorm, Node. Run before packaging.

Executed and passed
- `python -m py_compile engine/*.py`
- `node --check docs/app.js`, `node --check docs/core.js`; `node --test tests/test_core.js`: 14 pass, 0 fail
- tests.test_engine (92), test_learning_modes (22), test_short_mode_bank (4), test_v6 (26), test_vision_social (38), test_build_flow (6): all OK
- tests.test_short_pipeline (44): all OK (selection, plans, timeline, renderer errors, image policies, quality, mock builds, TTS failure, release/history, TTS cache, frontend wiring)
- Manual smoke builds with `--mock --no-state --no-release`: grammar_quiz, prepositions, dialogue produced all outputs; hard quality gates passed (only the soft "mock tones" flag fails, by design). Preset `veryfast` was used for speed; the production preset is `slow`.

Failed: none in the final run (an early smoke run failed `credits.json` size for text-only builds and `profile High` under a forced `ultrafast` preset; the first was a real bug and was fixed, the second was my test environment).

Not executed (no credentials / network): real Groq and edge-tts speech, Pixabay, Cloudflare/Groq Vision, `gh release create`, GitHub Actions run, GitHub Pages UI in a browser, Android Termux.

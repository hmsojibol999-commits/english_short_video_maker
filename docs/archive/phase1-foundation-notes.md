# Historical Phase 1 Foundation Notes

These notes describe the initial foundation before the later production implementation. They are retained for project history.

## Phase 1 short modes — foundation started

Branch: `phase1-short-modes`

### Added foundation
- `engine/short_mode_bank.py` is the independent content bank for:
  - `grammar_quiz`
  - `fix_mistake`
  - `phrasal_verbs`
  - `prepositions`
  - `dialogue`
- Stable IDs and CEFR levels are defined for starter content.
- Validation checks required fields, unique IDs, ASCII-only video text,
  three grammar options, one selected correct answer, two phrasal-verb
  examples, and dialogue turn structure.
- Text-only and image-optional/image-required mode classifications are defined.
- Legacy `learning_bank.py` and the existing image-based build pipeline
  have not been changed.

### Current limitation
This is the initial schema and starter bank, not the completed content release.
Each new mode still needs expansion to at least 150 reviewed items before
the Phase 1 content target is complete.

### Next implementation steps
1. Expand and review all five banks.
2. Integrate new mode names without changing legacy mode behavior.
3. Add image-free preparation and selection handling for text-only modes.
4. Add dedicated rendering/timeline templates for all five modes.
5. Integrate the Bengali app UI mode picker and manual-image behavior.
6. Add tests and update both mirrored GitHub Actions workflow directories.
7. Run the full CI suite before merging.


### Step 3 — short-mode foundation tests

Status: PASS — 4 focused tests.

Added `tests/test_short_mode_bank.py`.

Verified:
- Original four learning modes remain registered.
- All five new starter banks pass current structural validation.
- Starter item IDs are unique within each new mode.
- Grammar quiz items have exactly three distinct options and a valid correct answer.
- `grammar_quiz`, `fix_mistake`, and `dialogue` use the text-only preparation path.
- Text-only preparation does not instantiate Pixabay.
- Used and bad item histories are read from separate per-mode files.
- Tests use temporary state directories and do not modify real user history.

Command:
`python -m unittest tests.test_short_mode_bank -v`

Result: 4 tests passed.

Environment limitations:
- Full existing suite remains unverified because Pillow (`PIL`) is missing in Termux.
- JavaScript checks remain unverified locally because Node.js is not installed.
- These checks must run in GitHub Actions before release.

Remaining:
- New banks currently contain only 3 starter items per mode, not the required 150.
- No complete text-only video build/render path exists yet.
- Image-capable modes still need their own preparation and rendering integration.

# tests/: the automated tests

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

**Totals:** 465 files, 118,951 lines. The tests never need a microphone, speakers or a real API key. Run them with `python -m pytest`.

**Over 200 lines:** 235 test files are over 200 lines (230 Python test files and 5 JavaScript harnesses). The 200-line rule is for code files, so these are counted here and not listed one by one.

## Folder tree

| Folder | What it holds | Files | Lines |
| --- | --- | --- | --- |
| `tests/` | The Python tests (`test_*.py`), shared fakes and helpers, and the JavaScript harnesses that test the face and phone pages | 451 | 118,634 |
| `tests/data/` | Sample input data for tests | 0 (only a subfolder) | 0 |
| `tests/data/youtube/` | A sample video script | 1 | 9 |
| `tests/fixtures/` | Saved answers the tests replay instead of calling real services; two saved hand-tracking frames | 2 | 2 |
| `tests/fixtures/github/` | Saved code host API answers (checks, searches, PRs, reviews) | 5 | 132 |
| `tests/fixtures/hq_parity/` | Saved HQ dashboard data, events and history, to check the page shows the same as the scripts | 3 | 150 |
| `tests/fixtures/publish/` | Saved store pages (a normal page and a captcha page) | 2 | 20 |
| `tests/fixtures/youtube/` | A tiny sample script | 1 | 4 |

## What is in tests/

- **425 Python files (115,132 lines).** One `test_<area>.py` per module or feature, named after what it tests: for example `test_assistant.py`, `test_config.py`, `test_server.py`, `test_skill_<skill>.py` for each voice skill, `test_youtube_<part>.py`, `test_office_<tool>.py` and `test_office_pc_<guard>.py` for the office scripts.
- **Shared helpers (Python):** `conftest.py` (139, shared pytest setup), `fakes.py` (193, fake audio, brain and server parts), `browser_fakes.py` (146), `bare_env.py` (16), `long_helpers.py` (125), `office_selfcheck_helpers.py` (192), `route_walk.py` (40), `hq_files.py` (32), `web_files.py` (42), `timing.py` (4).
- **26 JavaScript harnesses (3,502 lines):** `*_harness.js` files, plus `hand_shapes.js` and `hq_files.js`. Python tests run them with Node to check the face, the cards, HQ and the phone pages without a browser.

## How the tests line up with the code

- `arvex/` modules: tested by `test_<module>.py`, and the skills by `test_skill_<name>.py`.
- `web/` pages: tested by `test_web_*.py`, `test_phone_*_js.py` and `test_face_*_js.py` through the harnesses.
- `scripts/`: tested by `test_office_*.py`, `test_office_pc_*.py`, `test_merge_queue.py`, `test_gitea_gh.py` and others named after the script.
- Splits: `test_startup_split.py`, `test_web_split.py`, `test_hq_jobs_split.py` and `test_office_manager_exports.py` check that split files still expose the same names.

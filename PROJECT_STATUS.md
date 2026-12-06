# VisionBench 2.0 — Project Status

## Architecture & Environment Notes
- Built as a zero-install Python 3.9+ stdlib + SQLite + macOS `sips` web application inside `app/`, preserving all unrelated root hackathon files (`server.py`, `factory/`, `models/`, `verifier/`, `static/`, `tests/`, `generated_dataset/`, `saved_models/`).
- Node.js, `npm`, `npx`, Playwright, and Pillow are **not installed** in this environment.
- Designed and implemented against all 16 Figma frames in page **VisionBench 2.0 / Build** (`NR7f8QAjTpNFEc7WlLohf7`), using Figma `get_design_context` specs and the `01 Overview` screenshot (`260px` sidebar, `290px` content origin, `40px` right margin, `20px` gaps, `26px` card radii, `48px` pill buttons, Inter typography, pale blue/mint/peach gradients, pure white image canvases).

## Verified (Observed Automated Checks)
- **Syntax & Compilation**: `python3 -m py_compile app/server.py app/vb/*.py app/tests/test_core.py` exits `0`.
- **Database Migration**: `store.init()` migrated the existing `app/data/visionbench.db` cleanly without data loss (`10` existing items preserved).
- **Unit, Integration & HTTP Router E2E Suite (`python3 app/tests/test_core.py`) — 35 / 35 tests passing in 39.319s**:
  - **Scorer**: 8/8 expected; Q5→May yields 7/8; simulated timeout surfaces technical failure and 7/8 coverage; 0 completed returns `None` accuracy; exact whole-answer matching (rejects substrings like `"Marching"` / `"It is March"`); decimal tolerance; units (`75 orders`, `42.5%`, `$100`); `yes_no` & `multiple_choice` letter/text matching; MAE across parseable numeric values.
  - **Charts (`chart-2.0`)**: Full B2 workflow (`May` 75 > 74 verified → Atlas returns `March` mismatch → edit March to `80` re-renders, invalidates old approval, updates answer to `March`, re-verifies); all 5 chart types (`line`, `bar`, `grouped_bar`, `pie`, `scatter`) generated and independently pixel-recomputed; negative values supported on `line`/`bar`/`grouped_bar`/`scatter` and rejected on `pie`; duplicate maxima, non-monotonic trends, clipped labels, malformed CSVs, missing values, and tampered images rejected; 25 random valid CSVs verified.
  - **Scenes (`scene-2.0`)**: Seed `0482` reproducible with 3 blue spheres, 2 purple spheres, 2 orange squares; 1,000 seeded scenes generated and geometry-checked with 100 full pixel recounts (`19.1s`).
  - **Uploads & Provider Boundary**: Real JPEG decode validation via `/usr/bin/sips` + corrupt upload rejection; PNG `tEXt` metadata chunk injection stripped cleanly before provider boundary; outbound payload spy for Gemini and OpenAI confirms only stripped image pixels, question, and instruction are sent (no keys, filenames, CSVs, annotations, or expected answers); unavailable live providers raise `unavailable` with zero silent mock fallback.
  - **Datasets, Benchmarks, Stress Lab, Human vs AI, Restart**: Frozen dataset versioning (`Visual basics / v1`), question cloning, bulk CSV question import, scanned-chart human-review requirement, Atlas 7/8 & Nova 6/8 (3 failures across 16 responses), timeout fault + immutable retry run, Stress Lab legibility check, Human vs AI lock-before-reveal, SQLite restart persistence, and full `server.route(...)` E2E coverage across all endpoints including private fixture path isolation.
- **JavaScript Syntax & 16-Route Render Smoke Check (`/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc`)**:
  - `app/static/app.js` parsed with zero syntax errors.
  - All 16 `PAGES[route]` renderers (`overview`, `task-factory`, `image-studio`, `chart-builder`, `dataset-library`, `question-builder`, `verification`, `playground`, `benchmark`, `comparison`, `failures`, `history`, `stress`, `human-vs-ai`, `settings`, `docs`) executed under a DOM/`fetch` harness with zero JS runtime exceptions.
- **Live Server Daemon**: Running in background at `http://127.0.0.1:8091` (`task-177`).

## Simulated Only
- All **Atlas** (7/8) and **Nova** (6/8) evaluation outputs come from `app/fixtures/private/simulated-responses.json` (or explicit seeded simulation for unseen tasks), are labelled **Simulated**, and are excluded from live metrics.

## Untested / Blocked in This Environment
- **Live Gemini & OpenAI API requests**: `GEMINI_API_KEY` and `OPENAI_API_KEY` are not configured (`app/.env` has no keys), so live network inference could not be executed. To test live calls, copy `app/.env.example` to `app/.env`, add your keys, and restart the server.
- **Live Chrome / Playwright Visual Screenshots & Responsive DOM Inspection**: Delegated to the `browser` subagent, which reported `chrome_devtools` MCP could not load because `"npx"` (Node.js) is not installed on this machine, and Playwright/Node are unavailable. As a result, live 1440×960 screenshots and 1280×800 / 1024×768 / 390×844 browser viewport renders were **not** captured automatically; visual layout was aligned to the Figma design specs and verified via CSS media queries + `jsc` 16-route execution instead.
- **Root-level hackathon test suite (`tests/test_pipeline.py`)**: Unmodified; `test_http_server_endpoints` cannot open local sockets inside the sandbox (`PermissionError: [Errno 1] Operation not permitted`).

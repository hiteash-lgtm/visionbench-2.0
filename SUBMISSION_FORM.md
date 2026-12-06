# Innodata AI Hackathon — Submission Portal Copy & Demo Script

All text fields below are verified to stay strictly within the portal's `1024`-character limit.

---

## 1. Challenges *
Select: **`Track 2: Visual Problem & Model Evaluation`**

---

## 2. Prototype Brief * (paste verbatim)

> VisionBench 2.0 is a deterministic visual AI evaluation workbench that eliminates benchmark contamination and LLM-as-a-judge circularity. It combines three pixel-verified visual task factories—parametric seeded scenes (object counting and spatial reasoning), a 5-type CSV/random chart engine (line, bar, grouped bar, pie, scatter with negative axes), and an Image Studio for human-annotated photos—with a Visual Stress Lab that perturbs contrast, brightness, blur, or noise one variable at a time. Every task computes ground truth before rendering and re-verifies answers directly from PNG pixels; any edit invalidates prior approvals. Models receive only metadata-stripped pixels and the question over a stateless API boundary, scored by exact normalised matching, tolerances, and MAE. In live Gemini testing (16 verified tasks), VisionBench caught a fixture ground-truth defect and benchmarked gemini-3.5-flash-lite (100%, 1.6s) vs gemini-3.1-flash-lite (100%, 4.1s).

---

## 3. Technology Stack being used * (paste verbatim)

> Python 3.9+ / 3.11 Standard Library (http.server, sqlite3 WAL, urllib, zlib, struct), Vanilla HTML5, CSS3, ES2020 JavaScript, Pure-Python PNG Rasterizer & Pixel Validator, Google Gemini Multimodal REST API (gemini-3.5-flash-lite, gemini-3.5-flash, gemini-3.1-flash-lite), OpenAI Vision API Adapter, macOS sips Image Decoder & Metadata Stripper, unittest + 10-Mutant Mutation Test Suite, JavaScriptCore (jsc), Headless Chrome, Docker (python:3.11-slim).

---

## 4. GitHub Public Repository Link *
*(Run `gh repo create visionbench-2.0 --public --source=. --remote=origin --push` inside `app/` and paste the resulting `https://github.com/<your-username>/visionbench-2.0` URL.)*

---

## 5. Upload your solution deck *
Upload **`VisionBench_2.0_Solution_Deck.pdf`** (saved on your Desktop and in `app/`, verified `< 5 MB`).

---

## 6. Walkthrough Demo Video Script (3–4 Minutes · QuickTime `Cmd+Shift+5` or Loom)

Start the server (`python3 app/server.py`) and open `http://127.0.0.1:8090`:

1. **[0:00–0:35] Overview & Live Gemini Status (`#overview`)**
   - Point out the clean 16-screen workspace, the green **Live: Google Gemini (`gemini-3.5-flash-lite`)** status pill, and strict separation between **Live runs** and **Simulated runs**.
2. **[0:35–1:15] Chart Builder + Approval Invalidation (`#chart-builder` → `#verification`)**
   - Click **Load B2.csv** → **Map columns & options** → **Render chart** (line graph, Highest). Point out the answer **May** (`75` vs `74`).
   - Open **Verification Studio**, click **Run verification** (show all 3 independent source + pixel checks pass) → **Approve & lock**.
   - Edit `March` from `74` to `80` in Chart Builder → show instant re-render, automatic approval invalidation, and new answer **March**.
3. **[1:15–1:45] Playground & Stripped-Pixel Boundary (`#playground`)**
   - Select **Q7 B2**, inspect the **What the model sees** panel (confirming zero filenames, CSVs, or expected keys cross the boundary), run **Google Gemini (live)** (`May` -> **Correct**) and **Atlas (simulated)** (`March` -> **Incorrect**, clearly labelled `Simulated`).
4. **[1:45–2:20] Task Factory & Image Studio (`#task-factory` → `#image-studio`)**
   - Open **Task Factory**, click **Preset 0482** to generate the 3 blue spheres / 2 purple spheres / 2 orange squares scene with pre-render ground truth + pixel recount.
   - Open **Image Studio** to show zoom, bounding-box overlays saved separately from image pixels, and human-reviewed region counting.
5. **[2:20–3:10] Benchmark Studio, Model Comparison, Failure Analysis & Stress Lab (`#benchmark` → `#comparison` → `#failures` → `#stress`)**
   - Run **Calculate plan** (confirming live request count and explicit charge confirmation) and show **Model Comparison** (`87.5%` vs `75%` baseline / live Gemini results), **Failure Analysis** (observed numeric/label diffs + `View source`), **Test History** CSV/JSON export, and **Visual Stress Lab** (single-variable contrast perturbation + automatic legibility flagging).
6. **[3:10–3:30] Wrap-up (`#settings` & terminal)**
   - Briefly show **Settings** (keys stored safely in `.env`, never in browser) and run `python3 app/tests/test_mutations.py` (`10/10` mutants killed) in terminal.

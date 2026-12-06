# VisionBench 2.0 — Technical Explanation (Innodata AI Hackathon · Track 2)

## 1. Problem Statement & Practical Impact

Visual AI models are routinely evaluated on static, memorized public datasets or scored with another LLM ("LLM-as-a-judge"), causing three systemic failures:
1. **Benchmark Contamination & Unverified Ground Truth**: Scraped charts and images often carry mislabeled answers or leaked filenames/EXIF metadata.
2. **Substring & Formatting Gaming**: Loose evaluators mark `"It might be March or May"` correct for `"May"`, hiding reasoning errors.
3. **Silent Mock Fallbacks & Mixed Telemetry**: Evaluation harnesses that mix simulated runs with live APIs or hide API errors distort model comparisons.

**VisionBench 2.0** solves this by pairing **deterministic, pixel-verified task generation** with a **strict stripped-pixel provider boundary**, **revision-locked approval gates**, and **immutable run history**.

---

## 2. System Architecture

```mermaid
flowchart LR
    subgraph Generators["Task Creation & Provenance"]
        TF["Task Factory<br/>(Seeded Scenes)"]
        CB["Chart Builder<br/>(5 Chart Types + CSV)"]
        IS["Image Studio<br/>(Human Region Labels)"]
    end

    subgraph Verifier["Deterministic Verification Gate"]
        V["Pixel Recount &<br/>Independent Value Recovery"]
        DB[("SQLite WAL<br/>Versioned Snapshots")]
    end

    subgraph Boundary["Stripped-Pixel Provider Boundary"]
        MS["Metadata Stripper<br/>(No EXIF/tEXt/Filenames/Keys)"]
        GEM["Live Gemini REST<br/>(3.5 / 3.1 Flash)"]
        OAI["Live OpenAI REST"]
        SIM["Offline Simulators<br/>(Atlas / Nova)"]
    end

    TF --> V
    CB --> V
    IS --> V
    V -->|Approve & Hash Lock| DB
    DB --> MS
    MS --> GEM
    MS --> OAI
    DB -.->|Marked Simulated| SIM
    GEM --> SC["Exact Normalised Scorer<br/>(No Substring / No LLM Judge)"]
    OAI --> SC
    SIM --> SC
    SC --> DB
```

---

## 3. End-to-End Evaluation Process Flow

```mermaid
flowchart TD
    A["1. Generate / Import Visual<br/>(Scene seed, CSV chart, or uploaded photo)"] --> B["2. Compute Truth Before Render<br/>(Reject ties, clipped labels, missing CSVs)"]
    B --> C["3. Independent Pixel Verification<br/>(Re-read values/blobs from PNG pixels)"]
    C --> D["4. Approve Snapshot Revision<br/>(Any edit invalidates earlier approval)"]
    D --> E["5. Strip PNG/JPEG Metadata & Send Pixels + Question Only"]
    E --> F["6. Exact Normalised Scoring + MAE + Failure Grouping"]
```

---

## 4. Key Design Decisions & Assumptions

1. **Zero-Dependency Python Standard Library + SQLite Stack**:
   - Built entirely on Python 3.9+ standard library (`http.server`, `sqlite3`, `urllib.request`, `zlib`, `struct`), vanilla HTML/CSS/ES2020 JS, and macOS `/usr/bin/sips` (with pure-Python fallback inside Linux/Docker containers).
   - **Why**: Eliminates fragile `npm`/`pip` dependency trees, boots cleanly inside `python:3.11-slim` Docker containers, and gives pixel-level control over PNG chunk stripping and rendering.
2. **Dual-Check Verification (Source Data + Pixel Recomputation)**:
   - Every chart (`line`, `bar`, `grouped_bar`, `pie`, `scatter`) computes its answer from source CSV data *and* independently recovers values from the rendered PNG pixels (`charts.validate_render` + `recompute_from_pixels`).
   - Every seeded scene (`scenes.py`) computes count/colour/spatial answers *before* rendering and independently recounts connected colour blobs from pixels (`scenes.validate_scene_render`).
   - Uploaded photos and scanned charts (`Image Studio`) **never** claim automatic truth—they require human-drawn reviewed regions or human-entered answers.
3. **Strict Outbound Provider Boundary (`vb/providers.py`)**:
   - `build_payload()` runs `raster.strip_image_metadata()` to strip all ancillary PNG chunks (`tEXt`, `zTXt`, `iTXt`, `eXIf`, `tIME`) and JPEG EXIF/COM markers.
   - Outbound JSON contains **only** `image_b64`, `mime`, `question`, and a one-line answer instruction. Filenames, CSVs, bounding-box annotations, expected keys, and history never cross the boundary.
   - Live errors (`HTTP 4xx/5xx`, timeouts, missing keys) raise `ProviderError` explicitly and **never** fall back to mocks.
4. **Honest Metrics & Immutable History**:
   - Accuracy is `correct / completed` (invalid answers count as wrong; timeouts, provider errors, and skipped items are reported separately as coverage).
   - Model Comparison restricts scoring strictly to **matched tasks** completed by both models.
   - Simulated runs (`Atlas`, `Nova`) are tagged `simulated = 1` and excluded from live metrics.

---

## 5. Task Variation Strategy

- **Parametric Seeded Scenes (`scene-2.0`)**: Vary seed, difficulty (`easy`/`medium`/`hard`), object count (`2–14`), 2–6 colour palettes, shaded spheres vs. squares, and question focus (per-colour/shape counts, most frequent colour, leftmost/rightmost spatial reasoning). Validated across **1,000 generated scenes** (100 full pixel recounts, 0 overlaps).
- **Five Chart Families + Negative Axes (`chart-2.0`)**: `line`, `bar`, `grouped_bar`, `pie`, and `scatter` with arbitrary CSVs or seeded random generation, supporting `max_label`, `min_label`, `abs_diff`, `total`, `trend`, `share_pct`, and `series_max`, while rejecting ambiguous ties and clipped/overlapping labels.
- **Single-Variable Visual Stress Lab**: Perturbs **exactly one variable** at a time (`contrast`, `brightness`, `blur`, or `noise`), automatically flags chart renders that drop below pixel legibility or alter the pixel-recovered answer, and keeps reviewer overlays out of model inputs.

---

## 6. Documented Manual Fixes & Engineering Hardening

1. **Live Gemini Model Lifecycle Fix (`vb/providers.py`)**: Live API probes showed legacy `gemini-2.5-flash` and `gemini-2.0-flash` returned `HTTP 404`; updated `SUPPORTED_MODELS["gemini"]` to verified working models (`gemini-3.5-flash-lite`, `gemini-3.5-flash`, `gemini-3.1-flash-lite`).
2. **macOS LibreSSL TLS Verification Fix (`vb/providers.py`)**: Python 3.9 on macOS raised `CERTIFICATE_VERIFY_FAILED` against Google APIs; added `_ssl_context()` merging system `/etc/ssl/cert.pem` while preserving full TLS verification.
3. **Gemini Thinking-Part & Safety Handling (`vb/providers.py`)**: Filtered `thought: true` response parts and surfaced `finishReason` errors clearly.
4. **Fixture `A2.png` Square Count Fix (`vb/fixtures.py`)**: Live Gemini (`gemini-3.5-flash-lite` & `3.1-flash-lite`) accurately counted `4` squares on the initial recreated `A2.png` where the acceptance key expected `3`; removed the extra 4th square from `A2` so visual ground truth matches the `3`-square key (`16/16` live pass).
5. **Startup Fixture Hash Caching (`vb/fixtures.py`)**: Added `private/.build-meta.json` digest verification so `store.init()` skips redundant PNG re-renders (`~0.0016s` startup).
6. **Secret Hygiene Migration**: Moved user's `GEMINI_API_KEY` out of `app/.env.example` into gitignored `app/.env` and restored `app/.env.example` to empty placeholders.

---

## 7. Reused Components, Tools & AI Models Disclosure

Per Innodata AI Hackathon guidelines, all tools and models used in building and running VisionBench 2.0 are declared below:
- **Design & Prototyping**: Figma (`VisionBench 2.0 / Build` 16-screen design specification)
- **Coding Assistant**: Google Antigravity IDE + Gemini models (`Gemini 4 Neon` / `Gemini 4 Hydrogen`) used for scaffolding, UI/UX alignment, test authoring, and swarm coordination
- **Evaluated Vision Models**: Google `gemini-3.5-flash-lite` and `gemini-3.1-flash-lite` (via Google Gemini `generateContent` v1beta REST API), plus optional OpenAI `gpt-4o-mini`/`gpt-4o` adapter and offline scripted simulators (`Atlas`, `Nova`)
- **Runtime & Validation**: Python 3.9.6 / 3.11 stdlib, SQLite3, Google Chrome Headless, Apple JavaScriptCore (`jsc`), macOS `sips`, Docker (`python:3.11-slim`).

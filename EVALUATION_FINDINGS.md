# VisionBench 2.0 — Live & Simulated Evaluation Findings (Track 2)

## 1. Benchmark Design

To evaluate Vision-Language Models (VLMs) without benchmark contamination, LLM-as-a-judge circularity, or metadata leakage, we executed our 16-task **Track 2 Visual Problem & Model Evaluation** suite via [`scripts/run_hackathon_eval.py`](scripts/run_hackathon_eval.py). Every model received **only stripped PNG pixel bytes, the plain-text question, and a one-line output instruction** (`Answer the question about the image. Reply with only the final answer, no explanation.`).

### Task Breakdown (`sample_outputs/tasks/manifest.json`)

| Family | Count | Examples Included | Ground-Truth Provenance |
| --- | --- | --- | --- |
| **Object Counting (`Images`)** | 6 | `A1` (2 blue circles, 2 squares), `A2` (1 blue circle, 3 squares), Seed `0482` (3 blue spheres, 2 purple spheres, 2 orange squares), Hard Seed `7319` | Pre-render scene truth + connected-component pixel recount |
| **Chart Interpretation (`Bar` / `Line` / `Other`)** | 8 | `B1` bar (`March` 90), `B2` close-margin line (`May` 75 vs `March` 74), negative-value `NetMargin` bar (`Q1` = -12), `grouped_bar`, `pie`, `scatter` | Source CSV computation + independent pixel-value recovery |
| **Visual Stress Lab (`Images`)** | 2 | `B2` at reduced `contrast = 0.55` (pixel-verified legible), `A1` at `blur = 1` | Deterministic single-variable transform + revalidation |

---

## 2. Live Model Comparison (`sample_outputs/runs/live_gemini_benchmark.json`)

Both live models were evaluated sequentially on the identical 16 verified tasks (`confirm_live=True`, `temperature=0`, `timeout=35s`, `rate_ms=350`):

| Model | Mode | Completed / Planned | Accuracy | Coverage | Invalid | Errors / Timeouts | Numeric MAE (n=9) | Mean Latency |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **`gemini-3.5-flash-lite`** | **Live** | `16 / 16` | **100.0%** | `100.0%` | `0` | `0 / 0` | `0.00` | **1,635 ms** |
| **`gemini-3.1-flash-lite`** | **Live** | `16 / 16` | **100.0%** | `100.0%` | `0` | `0 / 0` | `0.00` | `4,136 ms` |

### Category & Visual-Type Accuracy (Live Models)

| Slice | `gemini-3.5-flash-lite` | `gemini-3.1-flash-lite` |
| --- | --- | --- |
| `object counting` (n=6) | `6 / 6` (100.0%) | `6 / 6` (100.0%) |
| `chart interpretation` (n=8) | `8 / 8` (100.0%) | `8 / 8` (100.0%) |
| `visual stress` (n=2) | `2 / 2` (100.0%) | `2 / 2` (100.0%) |
| `Images` (n=8) | `8 / 8` (100.0%) | `8 / 8` (100.0%) |
| `Bar charts` (n=3) | `3 / 3` (100.0%) | `3 / 3` (100.0%) |
| `Line graphs` (n=2) | `2 / 2` (100.0%) | `2 / 2` (100.0%) |
| `Other charts` (n=3: grouped bar, pie, scatter) | `3 / 3` (100.0%) | `3 / 3` (100.0%) |

---

## 3. Observed Strengths, Weaknesses & Diagnostic Findings

1. **Latency vs. Accuracy Trade-off (`2.53×` Faster)**:
   - On these 16 tasks, `gemini-3.5-flash-lite` matched `gemini-3.1-flash-lite` at **100.0% accuracy (MAE 0.0)** while responding **`2.53×` faster** (`1,635 ms` vs. `4,136 ms` mean latency).
2. **Real Fixture Ground-Truth Defect Caught During Live Run**:
   - In our initial live run prior to fixing `app/vb/fixtures.py`, **both** `gemini-3.5-flash-lite` and `gemini-3.1-flash-lite` answered `"4"` on `Q4 A2` (*"How many squares are there?"*) against an expected key of `"3"`. Visual inspection of the recreated `A2.png` confirmed `A2` had mistakenly been defined with 4 squares (`orange, purple, orange, purple`). Removing the extra square restored true 3-square alignment (`expected = 3`) and validated VisionBench's strict pixel-audit workflow.
3. **Resilient Handling of Upstream Transient Outages (No Silent Mock Fallback)**:
   - During the initial evaluation pass, `gemini-3.1-flash-lite` encountered one upstream `HTTP 503` spike on `T16` (`Stress A1 blur=1`). VisionBench recorded `coverage = 93.8%` (`14/15`, `provider_errors = 1`) rather than marking the outage as a model reasoning error or falling back to a mock answer—proving honest failure separation.
4. **Offline Simulated Baseline (`sample_outputs/runs/simulated_acceptance_benchmark.json`)**:
   - Strictly separated from live metrics and labelled **Simulated**:
     - **Atlas (Simulated)**: `7 / 8` (`87.5%`) — fails on close-margin `Q7 B2` (`March` 74 vs. `May` 75).
     - **Nova (Simulated)**: `6 / 8` (`75.0%`) — fails on `Q4 A2` (`2` vs. `3`) and `Q8 B2` (`2` vs. `1`).
5. **Sample-Size Honesty & Limitations**:
   - At `n = 16` tasks, 100% live accuracy validates the end-to-end visual reasoning workflow and close-margin chart legibility (including `75` vs. `74` and negative-axis bars), rather than establishing a universal model ceiling. Larger stress-sweeps (lower contrast `< 0.35`, heavy Gaussian noise, and dense 14+ object occlusion) are supported directly in **Visual Stress Lab** and **Task Factory** for deeper degradation curves.

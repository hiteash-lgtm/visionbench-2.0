# VisionBench 2.0 — Innodata AI Hackathon (Track 2)

Deterministic visual AI evaluation workbench: generate pixel-verified scenes and 5-type charts, annotate uploaded images, strip all metadata at the model boundary, and compare live Gemini models against exact ground truth without LLM-as-a-judge circularity.

## Quick Start (Local & Docker)

### Local (Zero Dependencies — Python 3.9+ Standard Library)
```bash
./start.sh                       # http://127.0.0.1:8090
# or:
PORT=8090 python3 server.py
```

### Docker (Standardized Container)
```bash
docker build -t visionbench-2.0 .
docker run --rm -p 8090:8090 visionbench-2.0
# With optional live Gemini key:
docker run --rm -p 8090:8090 --env-file .env visionbench-2.0
```

## Live Model Setup (Optional)

1. Copy `.env.example` to `.env` (`.env` is gitignored and never committed).
2. Set `GEMINI_API_KEY` (and optionally `OPENAI_API_KEY` or `GEMINI_MODEL`).
3. Restart the server. Supported live Gemini models: `gemini-3.5-flash-lite` (default), `gemini-3.5-flash`, `gemini-3.1-flash-lite`.
4. Without API keys, **Atlas** and **Nova** run offline scripted simulations (labelled **Simulated** and excluded from live metrics), while all generation, annotation, deterministic verification, and Human-vs-AI workflows run offline.

## Verification & Mutation Testing

```bash
python3 -m py_compile server.py vb/*.py tests/*.py scripts/*.py
python3 tests/test_core.py       # 35 unit, 1,000-scene, pixel-validation, and HTTP E2E tests
python3 tests/test_mutations.py  # 10 deliberate mutant tests (100% kill rate)
python3 scripts/run_hackathon_eval.py  # Live multi-model Track 2 benchmark (requires GEMINI_API_KEY)
```

## Hackathon Deliverables Index

| Deliverable | File |
| --- | --- |
| **Runnable Source & Docker** | [`server.py`](server.py), [`vb/`](vb), [`static/`](static), [`Dockerfile`](Dockerfile), [`docker-compose.yml`](docker-compose.yml) |
| **Sample Outputs (16 Tasks + Live & Simulated Runs)** | [`sample_outputs/tasks/`](sample_outputs/tasks), [`sample_outputs/runs/`](sample_outputs/runs) |
| **Model Evaluation Findings (Track 2)** | [`EVALUATION_FINDINGS.md`](EVALUATION_FINDINGS.md) |
| **Validation & Mutation Test Logs** | [`validation_evidence/`](validation_evidence), [`tests/test_mutations.py`](tests/test_mutations.py) |
| **Technical Explanation & Tool Disclosure** | [`TECHNICAL_EXPLANATION.md`](TECHNICAL_EXPLANATION.md) |
| **Submission Form Copy & Demo Script** | [`SUBMISSION_FORM.md`](SUBMISSION_FORM.md), [`DEMO.md`](DEMO.md) |
| **11-Slide Solution Deck PDF (< 5 MB)** | [`VisionBench_2.0_Solution_Deck.pdf`](VisionBench_2.0_Solution_Deck.pdf) |

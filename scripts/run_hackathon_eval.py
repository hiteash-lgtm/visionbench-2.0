"""Reproducible Track 2 evaluation script: generates 16 verified tasks, runs live Gemini models
through the stripped-pixel provider boundary, and exports immutable sample_outputs/."""
import base64
import csv
import io
import json
import os
import sys
import tempfile
import time

APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TEMP_DB = os.path.join(tempfile.mkdtemp(), "hackathon_eval.db")
os.environ["VB_DB"] = TEMP_DB
sys.path.insert(0, APP_DIR)

import server  # noqa: E402
from vb import charts, extras, providers, scenes, scoring, store  # noqa: E402


def wait_run(rid, timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = store.get_run(rid)
        if r["status"] != "running":
            return r
        time.sleep(0.2)
    raise TimeoutError(f"Run {rid} did not finish within {timeout}s")


def verify_and_approve(item_id):
    rep = store.verify(item_id)
    assert rep["ok"], f"Item {item_id} failed verification: {rep}"
    return store.approve(item_id)


def build_benchmark_items():
    store.import_fixtures("Visual basics")
    vb_items = sorted(store.list_items(dataset="Visual basics"), key=lambda x: x["id"])

    ds = "Track2 Extended"
    store.create_dataset(ds, "Diverse generated charts, seeded scenes, and visual stress perturbations")
    extra_items = []

    # 2 seeded scenes (0482 counting + hard spatial reasoning)
    s1 = store.make_scene_item("0482", "easy", ["blue", "purple", "orange"], "0482", 0, ds)
    extra_items.append(verify_and_approve(s1["id"]))
    s2 = store.make_scene_item("7319", "hard", ["blue", "purple", "orange", "red"], None, 3, ds)
    # Pick a spatial leftmost/rightmost question if available
    spatial = [q for q in (s2.get("suggestions") or []) if q.get("kind") == "position"]
    if spatial:
        store.set_question(s2["id"], spatial[0]["question"], spatial[0]["answer"], category="spatial reasoning")
    extra_items.append(verify_and_approve(s2["id"]))

    # 4 advanced charts: negative-value bar, grouped_bar, pie, scatter
    c_neg = store.make_chart_item(
        "Quarter,NetMargin\nQ1,-12\nQ2,18\nQ3,27\nQ4,-4\n",
        "Quarter", "NetMargin", "bar", "Quarterly Net Margin", "min_label", {}, ds,
    )
    extra_items.append(verify_and_approve(c_neg["id"]))

    c_grp = store.make_chart_item(
        "Region,Online,Retail\nNorth,42,38\nSouth,61,54\nEast,49,68\nWest,55,44\n",
        "Region", "Online", "grouped_bar", "Sales by Channel", "max_label", {"series": 1}, ds,
        value_cols=["Online", "Retail"],
    )
    extra_items.append(verify_and_approve(c_grp["id"]))

    c_pie = store.make_chart_item(
        "Segment,Share\nCloud,44\nEdge,26\nMobile,19\nLegacy,11\n",
        "Segment", "Share", "pie", "Workload Share", "max_label", {}, ds,
    )
    extra_items.append(verify_and_approve(c_pie["id"]))

    c_sct = store.make_chart_item(
        "Batch,Latency,Throughput\nB1,12,45\nB2,24,78\nB3,35,62\nB4,48,91\n",
        "Latency", "Throughput", "scatter", "Throughput vs Latency", "max_label", {}, ds,
        point_label_col="Batch",
    )
    extra_items.append(verify_and_approve(c_sct["id"]))

    # 2 legible Visual Stress Lab perturbations (contrast=0.55 on B2 line, blur=1 on A1 shapes)
    b2_item = next(i for i in vb_items if "Q7" in i["label"])
    b2_full = store.get_item(b2_item["id"], True)
    alt_b2 = extras.apply(base64.b64decode(b2_full["image_b64"]), "contrast", 0.55)
    prev_b2 = extras.stress_preview(b2_item["id"], "contrast", 0.55)
    assert prev_b2["legible"], f"B2 contrast=0.55 unexpectedly illegible: {prev_b2}"
    st1 = store.upload_image(base64.b64encode(alt_b2).decode(), ds, "Stress B2 contrast=0.55")
    store.resolve_upload(st1["id"], b2_item["question"], "human", answer=b2_item["expected"], category="visual stress")
    extra_items.append(verify_and_approve(st1["id"]))

    a1_item = next(i for i in vb_items if "Q1" in i["label"])
    a1_full = store.get_item(a1_item["id"], True)
    alt_a1 = extras.apply(base64.b64decode(a1_full["image_b64"]), "blur", 1)
    st2 = store.upload_image(base64.b64encode(alt_a1).decode(), ds, "Stress A1 blur=1")
    store.resolve_upload(st2["id"], a1_item["question"], "human", answer=a1_item["expected"], category="visual stress")
    extra_items.append(verify_and_approve(st2["id"]))

    return vb_items + extra_items


def export_outputs(all_items, live_runs, sim_run):
    out_tasks = os.path.join(APP_DIR, "sample_outputs", "tasks")
    out_runs = os.path.join(APP_DIR, "sample_outputs", "runs")
    os.makedirs(out_tasks, exist_ok=True)
    os.makedirs(out_runs, exist_ok=True)

    manifest = []
    for idx, it in enumerate(all_items, start=1):
        full = store.get_item(it["id"], True)
        tid = f"T{idx:02d}"
        png_name = f"{tid}_{full['kind']}.png"
        with open(os.path.join(out_tasks, png_name), "wb") as f:
            f.write(base64.b64decode(full["image_b64"]))
        manifest.append({
            "task_id": tid,
            "item_id": full["id"],
            "dataset": full["dataset"],
            "label": full["label"],
            "kind": full["kind"],
            "category": full["category"],
            "visual_type": full["visual_type"],
            "question": full["question"],
            "expected": full["expected"],
            "answer_format": full["answer_format"],
            "provenance_rule": (full.get("provenance") or {}).get("rule", ""),
            "image_file": png_name,
            "image_hash": full["image_hash"],
        })
    with open(os.path.join(out_tasks, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)

    # Combine live Gemini runs into a single comparative artifact
    combined_results = []
    summaries = {}
    for model_id, r in live_runs:
        summaries[model_id] = r["summaries"]["gemini"]
        for row in r["results"]:
            clean_row = dict(row)
            clean_row["model_id"] = model_id
            combined_results.append(clean_row)

    live_payload = {
        "benchmark": "VisionBench 2.0 Track 2 Live Gemini Evaluation",
        "simulated": False,
        "task_count": len(all_items),
        "models": [m for m, _ in live_runs],
        "summaries": summaries,
        "results": combined_results,
    }
    with open(os.path.join(out_runs, "live_gemini_benchmark.json"), "w") as f:
        json.dump(live_payload, f, indent=2)

    cols = [
        "model_id", "item_id", "image_hash", "prompt", "raw", "normalised",
        "expected", "category", "visual_type", "status", "verdict", "latency_ms", "error", "simulated",
    ]
    with open(os.path.join(out_runs, "live_gemini_benchmark.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for row in combined_results:
            w.writerow([row.get(c) for c in cols])

    # Export simulated acceptance baseline clearly marked Simulated
    sim_payload = {
        "benchmark": "Visual basics Simulated Acceptance Baseline (Offline)",
        "simulated": True,
        "models": sim_run["models"],
        "summaries": sim_run["summaries"],
        "comparison": store.compare(sim_run["id"], "atlas", "nova"),
        "failures": store.failures(sim_run["id"]),
        "results": sim_run["results"],
    }
    with open(os.path.join(out_runs, "simulated_acceptance_benchmark.json"), "w") as f:
        json.dump(sim_payload, f, indent=2)
    with open(os.path.join(out_runs, "simulated_acceptance_benchmark.csv"), "w") as f:
        f.write(store.run_csv(sim_run["id"]))


def main():
    server.load_env()
    store.init()
    st = providers.status("gemini")
    assert st["ready"], "GEMINI_API_KEY is not loaded from app/.env"
    print(f"Live Gemini ready (default={st['model']}, supported={st['supported_models']})")

    all_items = build_benchmark_items()
    item_ids = [i["id"] for i in all_items]
    print(f"Prepared {len(all_items)} verified Track 2 benchmark tasks.")

    # Run simulated baseline on Visual basics v1
    v1 = store.list_dataset_versions("Visual basics")[0]
    sim_rid = store.start_run([], ["atlas", "nova"], "Visual basics (Simulated)", rate_ms=0, dataset_version_id=v1["id"])
    sim_run = wait_run(sim_rid)
    print("Simulated baseline:", {m: f"{s['correct']}/{s['completed']}" for m, s in sim_run["summaries"].items()})

    # Run live Gemini models sequentially on identical verified snapshot
    live_models = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    live_runs = []
    for mid in live_models:
        providers.set_model_override("gemini", mid)
        rid = store.start_run(
            item_ids, ["gemini"], f"Live Track 2 ({mid})",
            concurrency=2, timeout=35, confirm_live=True, rate_ms=350,
        )
        r = wait_run(rid, timeout=180)
        s = r["summaries"]["gemini"]
        print(
            f"Live {mid}: correct={s['correct']}/{s['completed']} "
            f"({(s['accuracy'] or 0)*100:.1f}%), coverage={s['coverage']*100:.1f}%, "
            f"timeouts={s['timeouts']}, errors={s['provider_errors']}, "
            f"mean_ms={round(s['mean_latency_ms'] or 0)}, mae={s['mae']}"
        )
        live_runs.append((mid, r))

    export_outputs(all_items, live_runs, sim_run)
    print("Exported sample_outputs/tasks and sample_outputs/runs successfully.")


if __name__ == "__main__":
    main()

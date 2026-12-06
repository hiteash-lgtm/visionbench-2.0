"""Acceptance fixtures (server-side only, never statically served)."""
import csv
import hashlib
import json
import os
from . import charts, scenes
from .providers import image_hash
from .scenes import render_scene

DIR = os.path.join(os.path.dirname(__file__), "..", "fixtures")
MONTHS = ["January", "February", "March", "April", "May"]
B1 = [40, 65, 90, 55, 75]
B2 = [40, 65, 74, 55, 75]


def shape(color, kind, x, y, r=28):
    return {"color": color, "kind": kind, "x": x, "y": y, "r": r}


A1 = {"shapes": [
    shape("blue", "circle", 110, 90),
    shape("blue", "circle", 530, 90),
    shape("orange", "square", 200, 330),
    shape("purple", "square", 440, 340),
]}
A2 = {"shapes": [
    shape("blue", "circle", 120, 100),
    shape("orange", "square", 320, 90),
    shape("purple", "square", 200, 330),
    shape("orange", "square", 330, 380),
]}


def chart_spec(vals, ctype="line"):
    return {
        "type": ctype,
        "title": "Monthly orders",
        "x_name": "Month",
        "y_name": "Orders",
        "labels": MONTHS,
        "values": vals,
    }


def tasks():
    """Return list of (qid, img_name, png_bytes, question, expected, category, spec_or_none, qkind, qparams)."""
    b1_spec = chart_spec(B1, "bar")
    b2_spec = chart_spec(B2, "line")
    b1_png, b1_layout = charts.render(b1_spec)
    b2_png, b2_layout = charts.render(b2_spec)
    b1_spec_full = dict(b1_spec, _layout=b1_layout)
    b2_spec_full = dict(b2_spec, _layout=b2_layout)
    png = {"A1": render_scene(A1), "A2": render_scene(A2), "B1": b1_png, "B2": b2_png}
    peak = "Which month had the most orders?"
    diff = "What is the absolute difference in orders between March and May?"
    qdiff = {"kind": "abs_diff", "a": "March", "b": "May"}
    qmax = {"kind": "max_label"}
    return [
        ("Q1", "A1", png["A1"], "How many blue circles are there?", "2", "object counting", None, "count", {"image": "A1"}),
        ("Q2", "A1", png["A1"], "How many squares are there?", "2", "object counting", None, "count", {"image": "A1"}),
        ("Q3", "A2", png["A2"], "How many blue circles are there?", "1", "object counting", None, "count", {"image": "A2"}),
        ("Q4", "A2", png["A2"], "How many squares are there?", "3", "object counting", None, "count", {"image": "A2"}),
        ("Q5", "B1", png["B1"], peak, "March", "chart interpretation", b1_spec_full, "max_label", qmax),
        ("Q6", "B1", png["B1"], diff, "15", "chart interpretation", b1_spec_full, "abs_diff", qdiff),
        ("Q7", "B2", png["B2"], peak, "May", "chart interpretation", b2_spec_full, "max_label", qmax),
        ("Q8", "B2", png["B2"], diff, "1", "chart interpretation", b2_spec_full, "abs_diff", qdiff),
    ]


def _spec_digest():
    payload = json.dumps({"months": MONTHS, "b1": B1, "b2": B2, "a1": A1, "a2": A2}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def _is_up_to_date(priv):
    meta_path = os.path.join(priv, ".build-meta.json")
    sim_path = os.path.join(priv, "simulated-responses.json")
    required = [
        os.path.join(DIR, "questions.csv"),
        os.path.join(priv, "answer-key.csv"),
        os.path.join(priv, "B1.csv"),
        os.path.join(priv, "B2.csv"),
        sim_path,
        meta_path,
    ] + [os.path.join(priv, "images", f"{img}.png") for img in ("A1", "A2", "B1", "B2")]
    if not all(os.path.isfile(p) for p in required):
        return False
    try:
        with open(meta_path) as f:
            meta = json.load(f)
        if (
            meta.get("charts_version") != charts.GENERATOR_VERSION
            or meta.get("scenes_version") != scenes.GEN_VERSION
            or meta.get("spec_hash") != _spec_digest()
        ):
            return False
        img_hashes = meta.get("image_hashes") or {}
        questions = meta.get("questions") or []
        if set(img_hashes) != {"A1", "A2", "B1", "B2"} or len(questions) != 8:
            return False
        with open(sim_path) as f:
            existing = json.load(f)
        for img in ("A1", "A2", "B1", "B2"):
            with open(os.path.join(priv, "images", f"{img}.png"), "rb") as f:
                if image_hash(f.read()) != img_hashes[img]:
                    return False
        atlas = existing.get("atlas", {})
        nova = existing.get("nova", {})
        for img, q in questions:
            k = img_hashes[img] + "|" + q
            if k not in atlas or k not in nova:
                return False
        return True
    except Exception:
        return False


def build(force=False):
    priv = os.path.join(DIR, "private")
    os.makedirs(os.path.join(priv, "images"), exist_ok=True)
    sim_path = os.path.join(priv, "simulated-responses.json")
    meta_path = os.path.join(priv, ".build-meta.json")
    if not force and _is_up_to_date(priv):
        return
    t = tasks()
    with open(os.path.join(DIR, "questions.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "image", "question", "category"])
        for qid, img, _, q, _, cat, *_ in t:
            w.writerow([qid, img + ".png", q, cat])
    with open(os.path.join(priv, "answer-key.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "expected"])
        for qid, _, _, _, e, *_ in t:
            w.writerow([qid, e])
    for name, vals in (("B1", B1), ("B2", B2)):
        with open(os.path.join(priv, name + ".csv"), "w") as f:
            f.write("Month,Orders\n" + "\n".join(f"{m},{v}" for m, v in zip(MONTHS, vals)) + "\n")
    img_hashes = {}
    for _, img, png, *_ in t:
        if img not in img_hashes:
            img_hashes[img] = image_hash(png)
            with open(os.path.join(priv, "images", img + ".png"), "wb") as f:
                f.write(png)
    # Scripted simulation:
    # Atlas: 7/8 (wrong only on Q7 B2 peak month -> answers March instead of May)
    # Nova:  6/8 (wrong on Q4 A2 squares -> 2 instead of 3, and Q8 B2 difference -> 2 instead of 1)
    # Total: 3 failures across 16 responses.
    right = {qid: e for qid, _, _, _, e, *_ in t}
    atlas, nova = dict(right), dict(right)
    atlas["Q7"] = "March"
    nova["Q4"] = "2"
    nova["Q8"] = "2"
    sim = {"atlas": {}, "nova": {}}
    for qid, img, _, q, *_ in t:
        k = img_hashes[img] + "|" + q
        sim["atlas"][k], sim["nova"][k] = atlas[qid], nova[qid]
    with open(sim_path, "w") as f:
        json.dump(sim, f, indent=1)
    meta = {
        "charts_version": charts.GENERATOR_VERSION,
        "scenes_version": scenes.GEN_VERSION,
        "spec_hash": _spec_digest(),
        "image_hashes": img_hashes,
        "questions": [[img, q] for _, img, _, q, *_ in t],
    }
    with open(meta_path, "w") as f:
        json.dump(meta, f, indent=1)

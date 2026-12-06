"""SQLite persistence, schema migrations and domain operations."""
import base64
import csv
import io
import json
import math
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from . import charts, fixtures, providers, raster, scenes, scoring

DB_PATH = os.environ.get("VB_DB", os.path.join(os.path.dirname(__file__), "..", "data", "visionbench.db"))
MAX_UPLOAD = 8 * 1024 * 1024
MAX_DIM = 6000
_LOCK = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 dataset TEXT DEFAULT 'My dataset',
 kind TEXT,
 category TEXT,
 spec_json TEXT,
 scene_json TEXT,
 image BLOB,
 mime TEXT,
 image_hash TEXT,
 question TEXT,
 qkind TEXT,
 qparams_json TEXT DEFAULT '{}',
 expected TEXT,
 provenance_json TEXT DEFAULT '{}',
 status TEXT DEFAULT 'draft',
 revision INTEGER DEFAULT 1,
 flagged INTEGER DEFAULT 0,
 tolerance REAL DEFAULT 0,
 label TEXT,
 simulated INTEGER DEFAULT 0,
 answer_format TEXT DEFAULT 'label',
 choices_json TEXT DEFAULT '[]',
 unit TEXT DEFAULT '',
 difficulty TEXT DEFAULT 'easy',
 visual_type TEXT DEFAULT 'Images',
 is_scanned_chart INTEGER DEFAULT 0,
 created REAL,
 updated REAL
);
CREATE TABLE IF NOT EXISTS verifications(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 item_id INTEGER,
 revision INTEGER,
 image_hash TEXT,
 ok INTEGER,
 computed TEXT,
 pixel_answer TEXT,
 report_json TEXT,
 approved INTEGER DEFAULT 0,
 valid INTEGER DEFAULT 1,
 reason TEXT,
 ts REAL
);
CREATE TABLE IF NOT EXISTS annotations(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 item_id INTEGER,
 x REAL,
 y REAL,
 w REAL,
 h REAL,
 label TEXT,
 reviewed INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS datasets(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 name TEXT UNIQUE,
 description TEXT DEFAULT '',
 created REAL
);
CREATE TABLE IF NOT EXISTS dataset_versions(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 dataset TEXT,
 version INTEGER,
 label TEXT,
 snapshot_json TEXT,
 created REAL
);
CREATE TABLE IF NOT EXISTS runs(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 label TEXT,
 snapshot_json TEXT,
 models_json TEXT,
 simulated INTEGER,
 status TEXT,
 planned INTEGER,
 created REAL,
 finished REAL,
 config_json TEXT
);
CREATE TABLE IF NOT EXISTS results(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 run_id INTEGER,
 item_id INTEGER,
 model TEXT,
 image_hash TEXT,
 source_revision INTEGER,
 seed TEXT,
 model_version TEXT,
 prompt TEXT,
 raw TEXT,
 normalised TEXT,
 expected TEXT,
 rule TEXT,
 category TEXT,
 visual_type TEXT DEFAULT 'Images',
 unit TEXT DEFAULT '',
 status TEXT,
 verdict TEXT,
 parsed TEXT,
 latency_ms INTEGER,
 ts REAL,
 error TEXT,
 simulated INTEGER
);
CREATE TABLE IF NOT EXISTS hva(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 model TEXT,
 items_json TEXT,
 state_json TEXT,
 created REAL
);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
"""

_MIGRATIONS = {
    "items": [
        ("answer_format", "TEXT DEFAULT 'label'"),
        ("choices_json", "TEXT DEFAULT '[]'"),
        ("unit", "TEXT DEFAULT ''"),
        ("difficulty", "TEXT DEFAULT 'easy'"),
        ("visual_type", "TEXT DEFAULT 'Images'"),
        ("is_scanned_chart", "INTEGER DEFAULT 0"),
    ],
    "results": [
        ("visual_type", "TEXT DEFAULT 'Images'"),
        ("unit", "TEXT DEFAULT ''"),
    ],
}


def db():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c


@contextmanager
def _conn():
    c = db()
    try:
        with c:
            yield c
    finally:
        c.close()


def init():
    with _LOCK, _conn() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        for tbl, cols in _MIGRATIONS.items():
            existing = {r[1] for r in c.execute(f"PRAGMA table_info({tbl})").fetchall()}
            for cname, cdef in cols:
                if cname not in existing:
                    c.execute(f"ALTER TABLE {tbl} ADD COLUMN {cname} {cdef}")
        # Ensure datasets table has rows for any existing item datasets
        for r in c.execute("SELECT DISTINCT dataset FROM items WHERE dataset IS NOT NULL").fetchall():
            c.execute("INSERT OR IGNORE INTO datasets(name, description, created) VALUES(?,?,?)", (r[0], "", _now()))
        # Mark leftover running runs from previous process lifecycle as interrupted (partial results stay intact)
        c.execute("UPDATE runs SET status='interrupted', finished=? WHERE status='running'", (_now(),))
    fixtures.build()
    for p in ("gemini", "openai"):
        m = get_setting(f"{p}_model")
        if m:
            providers.set_model_override(p, m)


def q(sql, args=(), one=False):
    with _conn() as c:
        rows = [dict(r) for r in c.execute(sql, args).fetchall()]
    return (rows[0] if rows else None) if one else rows


def x(sql, args=()):
    with _LOCK, _conn() as c:
        cur = c.execute(sql, args)
        return cur.lastrowid


def b64(b):
    return base64.b64encode(b).decode()


class Reject(ValueError):
    pass


def _visual_type_for_chart(chart_type):
    if chart_type == "line":
        return "Line graphs"
    if chart_type == "bar":
        return "Bar charts"
    return "Other charts"


def _infer_format(expected, qkind=""):
    if qkind in ("trend",) or str(expected).lower() in ("yes", "no"):
        if str(expected).lower() in ("yes", "no"):
            return "yes_no"
    if scoring.parse_number(expected) is not None:
        return "number"
    return "label"


# ---------------------------------------------------------------- items
def public_item(r, with_image=False):
    r = dict(r)
    img = r.pop("image", None)
    for k in ("spec_json", "scene_json", "qparams_json", "provenance_json", "choices_json"):
        v = r.pop(k, None)
        try:
            r[k[:-5]] = json.loads(v) if v else ([] if k == "choices_json" else None)
        except ValueError:
            r[k[:-5]] = [] if k == "choices_json" else None
    if with_image and img:
        r["image_b64"] = b64(img)
    r["has_image"] = bool(img)
    r["thumb_url"] = f"/api/items/{r['id']}/image"
    return r


def get_item(i, with_image=False):
    r = q("SELECT * FROM items WHERE id=?", (i,), one=True)
    if not r:
        raise Reject("Item not found.")
    it = public_item(r, with_image)
    if it["kind"] == "chart" and it.get("spec"):
        it["suggestions"] = charts.suggest_questions(it["spec"])
    elif it["kind"] == "scene" and it.get("scene"):
        it["suggestions"] = scenes.scene_answers(it["scene"])
    else:
        it["suggestions"] = []
    return it


def _now():
    return time.time()


def _ensure_dataset(name):
    name = (name or "My dataset").strip() or "My dataset"
    x("INSERT OR IGNORE INTO datasets(name, description, created) VALUES(?,?,?)", (name, "", _now()))
    return name


def _store_item(kind, category, spec, scene, png, question, qkind, qparams, expected, prov, label, dataset,
                simulated=0, status="draft", answer_format=None, choices=None, unit="", difficulty="easy",
                visual_type="Images", is_scanned_chart=0, mime="image/png"):
    dataset = _ensure_dataset(dataset)
    af = answer_format or _infer_format(expected, qkind)
    return x(
        "INSERT INTO items(dataset,kind,category,spec_json,scene_json,image,mime,image_hash,question,qkind,"
        "qparams_json,expected,provenance_json,status,label,created,updated,simulated,answer_format,choices_json,"
        "unit,difficulty,visual_type,is_scanned_chart) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            dataset, kind, category,
            json.dumps(spec) if spec else None,
            json.dumps(scene) if scene else None,
            png, mime, providers.image_hash(png),
            question, qkind, json.dumps(qparams or {}),
            expected, json.dumps(prov or {}),
            status, label, _now(), _now(), simulated,
            af, json.dumps(choices or []), unit or "", difficulty or "easy", visual_type or "Images", int(is_scanned_chart),
        ),
    )


def import_csv_preview(text):
    try:
        header, data = charts.parse_csv(text)
    except charts.ChartError as e:
        raise Reject(str(e))
    return {"header": header, "rows": data[:50], "row_count": len(data)}


def make_chart_item(csv_text, label_col, value_col, chart_type, title, qkind, qparams, dataset="My dataset",
                    value_cols=None, point_label_col=None):
    try:
        header, data = charts.parse_csv(csv_text)
        spec = charts.build_spec(header, data, label_col, value_col, chart_type, title,
                                 value_cols=value_cols, point_label_col=point_label_col)
    except charts.ChartError as e:
        raise Reject(str(e))
    qp = dict(qparams or {}, kind=qkind)
    try:
        ans, prov = charts.compute_answer(spec, qp)
        png, layout = charts.render(spec)
    except charts.ChartError as e:
        raise Reject(str(e))
    prov["generator"] = charts.GENERATOR_VERSION
    prov["layout"] = layout
    vtype = _visual_type_for_chart(spec["type"])
    af = "number" if scoring.parse_number(ans) is not None else "label"
    unit = "%" if qkind == "share_pct" else ""
    iid = _store_item(
        "chart", "chart interpretation", spec, None, png,
        charts.question_text(spec, qp), qkind, qp, ans, prov,
        spec["title"] or "Chart", dataset, answer_format=af, unit=unit, visual_type=vtype,
    )
    return get_item(iid, True)


def edit_chart_cell(item_id, row, label=None, value=None, series=0, chart_type=None):
    it = get_item(item_id)
    if it["kind"] != "chart":
        raise Reject("Only chart items have editable data.")
    spec = dict(it["spec"])
    if chart_type and chart_type in charts.CHART_TYPES and chart_type != spec.get("type"):
        if chart_type == "pie":
            if any(v <= 0 for v in spec["values"]):
                raise Reject("Pie charts require positive values (> 0).")
            if len(spec["labels"]) > 6:
                raise Reject("Pie charts support at most 6 slices for clean readability.")
        if chart_type == "grouped_bar" and "series_values" not in spec:
            raise Reject("Grouped bar requires at least 2 numeric series.")
        if chart_type == "scatter" and "x_values" not in spec:
            raise Reject("Scatter plots require numeric X and Y columns.")
        spec["type"] = chart_type
    if row is not None and row >= 0:
        if not (0 <= row < len(spec["labels"])):
            raise Reject("Row out of range.")
        if label is not None:
            if not str(label).strip():
                raise Reject("Label cannot be blank.")
            spec["labels"][row] = str(label).strip()
        if value is not None:
            try:
                v = float(str(value).replace(",", ""))
            except (TypeError, ValueError):
                raise Reject("Value must be a number.")
            if not math.isfinite(v):
                raise Reject("Value must be a finite number.")
            if spec.get("type") == "pie" and v <= 0:
                raise Reject("Pie chart values must be positive.")
            num_v = int(v) if abs(v - round(v)) < 1e-9 else v
            if spec.get("type") == "grouped_bar":
                si = int(series or 0)
                if not (0 <= si < len(spec["series_values"])):
                    raise Reject("Series index out of range.")
                spec["series_values"][si][row] = num_v
                if si == 0:
                    spec["values"][row] = num_v
            else:
                spec["values"][row] = num_v
    qp = it["qparams"]
    if qp.get("kind") == "abs_diff" and (qp.get("a") not in spec["labels"] or qp.get("b") not in spec["labels"]):
        raise Reject("Question refers to a label that no longer exists.")
    if qp.get("kind") == "share_pct" and qp.get("a") and qp["a"] not in spec["labels"]:
        raise Reject("Question refers to a slice label that no longer exists.")
    if len(set(spec["labels"])) != len(spec["labels"]):
        raise Reject("Duplicate labels make answers ambiguous.")
    if spec.get("type") == "scatter" and len(set(zip(spec["x_values"], spec["values"]))) != len(spec["values"]):
        raise Reject("Duplicate (x, y) coordinates make points overlap.")
    try:
        ans, prov = charts.compute_answer(spec, qp)
        png, layout = charts.render(spec)
    except charts.ChartError as e:
        raise Reject(str(e))
    prov["generator"] = charts.GENERATOR_VERSION
    prov["layout"] = layout
    vtype = _visual_type_for_chart(spec["type"])
    _bump(
        item_id,
        "Chart data was edited.",
        spec_json=json.dumps(spec),
        image=png,
        image_hash=providers.image_hash(png),
        expected=ans,
        provenance_json=json.dumps(prov),
        question=charts.question_text(spec, qp),
        visual_type=vtype,
    )
    return get_item(item_id, True)


def _bump(item_id, reason, **cols):
    """Any change to visual/question/annotation/key: bump revision, invalidate approvals, back to draft."""
    sets = ",".join(f"{k}=?" for k in cols)
    x(
        f"UPDATE items SET {sets + ',' if sets else ''} revision=revision+1, status='draft', updated=? WHERE id=?",
        tuple(cols.values()) + (_now(), item_id),
    )
    x("UPDATE verifications SET valid=0, reason=? WHERE item_id=? AND valid=1", (reason, item_id))


def set_question(item_id, question, expected=None, tolerance=None, category=None, answer_format=None,
                 choices=None, unit=None, difficulty=None, qkind=None, qparams=None):
    it = get_item(item_id)
    if not question or not question.strip():
        raise Reject("Question cannot be blank.")
    cols = {"question": question.strip()}
    if expected is not None:
        exp_s = str(expected).strip()
        cols["expected"] = exp_s if exp_s != "" else None
        prov = it["provenance"] or {}
        prov["rule"] = "answer edited by a person"
        prov["human_reviewed"] = True
        cols["provenance_json"] = json.dumps(prov)
    if tolerance is not None and str(tolerance).strip() != "":
        try:
            tol_v = float(tolerance)
        except (TypeError, ValueError):
            raise Reject("Tolerance must be a number.")
        if not math.isfinite(tol_v) or tol_v < 0:
            raise Reject("Tolerance must be a non-negative finite number.")
        cols["tolerance"] = tol_v
    if category:
        cols["category"] = category
    if answer_format in ("number", "label", "yes_no", "multiple_choice"):
        cols["answer_format"] = answer_format
    if choices is not None:
        cols["choices_json"] = json.dumps([str(c).strip() for c in choices if str(c).strip()])
    if unit is not None:
        cols["unit"] = str(unit).strip()
    if difficulty in ("easy", "medium", "hard"):
        cols["difficulty"] = difficulty
    if qkind:
        cols["qkind"] = qkind
    if qparams is not None:
        cols["qparams_json"] = json.dumps(qparams)
    _bump(item_id, "Question or answer key was edited.", **cols)
    return get_item(item_id)


def clone_question_for_visual(item_id, question, expected="", category=None, answer_format="label",
                              choices=None, unit="", tolerance=0.0, qkind=None, qparams=None):
    """Create another question attached to the same visual (copying image/spec/scene/annotations)."""
    it = get_item(item_id, True)
    if not question or not question.strip():
        raise Reject("Question cannot be blank.")
    png = base64.b64decode(it["image_b64"])
    prov = dict(it["provenance"] or {})
    prov["rule"] = "added question on existing visual"
    if it["kind"] == "upload":
        prov["human_reviewed"] = bool(str(expected).strip())
    new_id = _store_item(
        it["kind"], category or it["category"], it["spec"], it["scene"], png,
        question.strip(), qkind or it["qkind"], qparams if qparams is not None else it["qparams"],
        str(expected).strip() if str(expected).strip() else None,
        prov, it["label"], it["dataset"],
        simulated=it["simulated"],
        status="draft" if str(expected).strip() else "needs_review",
        answer_format=answer_format, choices=choices or [], unit=unit,
        difficulty=it["difficulty"], visual_type=it["visual_type"],
        is_scanned_chart=it["is_scanned_chart"], mime=it["mime"],
    )
    if tolerance:
        tol_v = float(tolerance)
        if not math.isfinite(tol_v) or tol_v < 0:
            raise Reject("Tolerance must be a non-negative finite number.")
        x("UPDATE items SET tolerance=? WHERE id=?", (tol_v, new_id))
    for ann in annotations(item_id):
        x("INSERT INTO annotations(item_id,x,y,w,h,label) VALUES(?,?,?,?,?,?)",
          (new_id, ann["x"], ann["y"], ann["w"], ann["h"], ann["label"]))
    return get_item(new_id, True)


def make_scene_item(seed, difficulty, palette, preset, which, dataset="My dataset", count=None):
    try:
        sc = scenes.make_scene(seed, difficulty, palette, preset, count=count)
    except ValueError as e:
        raise Reject(str(e))
    qs = scenes.scene_answers(sc)
    if not qs:
        raise Reject("No unambiguous question for this scene.")
    qa = qs[min(which, len(qs) - 1)]
    png = scenes.render_scene(sc)
    rep = scenes.validate_scene_render(sc, png)
    if not rep["ok"]:
        raise Reject("Rendered scene failed validation: " + "; ".join(rep["problems"]))
    prov = {
        "rule": "computed from scene before rendering",
        "generator": sc["generator"],
        "seed": sc["seed"],
        "validation": rep,
    }
    af = "number" if qa["kind"] == "count" else "label"
    iid = _store_item(
        "scene", qa["category"], None, sc, png, qa["question"], qa["kind"],
        {"all_questions": qs}, qa["answer"], prov, f"Scene {sc['seed']}", dataset,
        answer_format=af, difficulty=difficulty, visual_type="Images",
    )
    return get_item(iid, True)


def upload_image(data_b64, dataset="My dataset", label="Uploaded image", is_scanned_chart=False):
    if isinstance(data_b64, str) and data_b64.startswith("data:") and "," in data_b64:
        data_b64 = data_b64.split(",", 1)[1]
    try:
        raw = base64.b64decode(data_b64, validate=True)
    except Exception:
        raise Reject("Upload was not valid image data.")
    if not raw:
        raise Reject("Upload was empty.")
    if len(raw) > MAX_UPLOAD:
        raise Reject(f"Image is larger than {MAX_UPLOAD // 1048576} MB.")
    try:
        kind, w, h = raster.validate_image_bytes(raw)
    except ValueError as e:
        raise Reject(str(e))
    if w < 16 or h < 16 or w > MAX_DIM or h > MAX_DIM:
        raise Reject(f"Decoded size {w}x{h} is outside the allowed range (16-{MAX_DIM}px).")
    dataset = _ensure_dataset(dataset)
    cat = "chart interpretation" if is_scanned_chart else "object counting"
    iid = x(
        "INSERT INTO items(dataset,kind,category,image,mime,image_hash,question,qkind,expected,provenance_json,"
        "status,label,visual_type,is_scanned_chart,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            dataset, "upload", cat, raw, "image/" + kind, providers.image_hash(raw), "",
            "count", None, json.dumps({"rule": "needs human review", "size": [w, h]}),
            "needs_review", label or "Uploaded image", "Images", int(bool(is_scanned_chart)), _now(), _now(),
        ),
    )
    return get_item(iid, True)


def replace_image(item_id, data_b64):
    it = get_item(item_id)
    if it["kind"] != "upload":
        raise Reject("Only uploaded images can be replaced.")
    new = upload_image(data_b64, it["dataset"], it["label"], bool(it.get("is_scanned_chart")))
    raw = base64.b64decode(new["image_b64"])
    x("DELETE FROM items WHERE id=?", (new["id"],))
    x("DELETE FROM annotations WHERE item_id=?", (item_id,))
    prov = dict(it["provenance"] or {})
    prov["size"] = new["provenance"]["size"]
    prov["human_reviewed"] = False
    prov["rule"] = "needs human review"
    _bump(
        item_id,
        "Image was replaced.",
        image=raw,
        mime=new["mime"],
        image_hash=providers.image_hash(raw),
        expected=None,
        provenance_json=json.dumps(prov),
    )
    x("UPDATE items SET status='needs_review' WHERE id=?", (item_id,))
    return get_item(item_id, True)


def annotations(item_id):
    return q("SELECT id,x,y,w,h,label FROM annotations WHERE item_id=? ORDER BY id", (item_id,))


def save_annotations(item_id, boxes):
    it = get_item(item_id)
    if it["kind"] != "upload":
        raise Reject("Annotations apply to uploaded images.")
    if not isinstance(boxes, list):
        raise Reject("Annotations must be a list of rectangles.")
    size = (it["provenance"] or {}).get("size") or [0, 0]
    clean = []
    for b in boxes:
        try:
            bx, by, bw, bh = (float(b[k]) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError):
            raise Reject("Each rectangle needs numeric x, y, w, h.")
        if not all(math.isfinite(v) for v in (bx, by, bw, bh)):
            raise Reject("Rectangle coordinates must be finite numbers.")
        if bw < 2 or bh < 2 or bx < 0 or by < 0 or bx + bw > size[0] + 0.5 or by + bh > size[1] + 0.5:
            raise Reject("A rectangle falls outside the image or is too small.")
        clean.append((bx, by, bw, bh, str(b.get("label", "")).strip()))
    with _LOCK, _conn() as c:
        c.execute("DELETE FROM annotations WHERE item_id=?", (item_id,))
        c.executemany(
            "INSERT INTO annotations(item_id,x,y,w,h,label) VALUES(?,?,?,?,?,?)",
            [(item_id,) + t for t in clean],
        )
    prov = dict(it["provenance"] or {})
    prov["human_reviewed"] = False
    _bump(item_id, "Annotations changed.", provenance_json=json.dumps(prov))
    x("UPDATE items SET status='needs_review', expected=NULL WHERE id=?", (item_id,))
    return annotations(item_id)


def resolve_upload(item_id, question, mode, label=None, answer=None, category=None, is_scanned_chart=None):
    """Resolve an uploaded image's answer: count reviewed labelled regions OR a human-entered answer."""
    it = get_item(item_id)
    if it["kind"] != "upload":
        raise Reject("Not an uploaded image.")
    if not question or not question.strip():
        raise Reject("Enter a question first.")
    if mode == "count_regions":
        if not label:
            raise Reject("Choose the region label to count.")
        n = sum(1 for a in annotations(item_id) if a["label"].lower() == label.lower())
        if n == 0:
            raise Reject(f"No reviewed regions labelled '{label}'. Draw and label regions first.")
        ans, rule = str(n), f"count of {n} human-reviewed regions labelled '{label}'"
        af = "number"
    elif mode == "human":
        if answer is None or not str(answer).strip():
            raise Reject("Enter the answer you have checked by eye.")
        ans, rule = str(answer).strip(), "answer entered by a person"
        af = _infer_format(ans)
    else:
        raise Reject("Unknown mode.")
    prov = dict(it["provenance"] or {})
    prov["rule"] = rule
    prov["human_reviewed"] = True
    cols = {
        "question": question.strip(),
        "expected": ans,
        "provenance_json": json.dumps(prov),
        "answer_format": af,
    }
    if category:
        cols["category"] = category
    if is_scanned_chart is not None:
        cols["is_scanned_chart"] = int(bool(is_scanned_chart))
        if is_scanned_chart:
            prov["rule"] += " (scanned chart — human reviewed)"
            cols["provenance_json"] = json.dumps(prov)
    _bump(item_id, "Question or answer key was edited.", **cols)
    x("UPDATE items SET status='draft' WHERE id=?", (item_id,))
    return get_item(item_id)


def flag(item_id, on=True):
    x("UPDATE items SET flagged=?, status=CASE WHEN ?=1 THEN 'flagged' ELSE 'draft' END WHERE id=?",
      (1 if on else 0, 1 if on else 0, item_id))
    if on:
        x("UPDATE verifications SET valid=0, reason='Flagged by a reviewer.' WHERE item_id=? AND valid=1", (item_id,))
    return get_item(item_id)


# ---------------------------------------------------------------- verification
def verify(item_id):
    """Run independent checks. Does NOT approve. Returns report."""
    it = get_item(item_id, True)
    png = base64.b64decode(it["image_b64"])
    rep = {"checks": [], "ok": False}
    if it["kind"] == "chart":
        spec = it["spec"]
        if not spec:
            rep["checks"].append({"name": "Chart specification exists", "ok": False, "detail": "Missing chart specification."})
            return _save_verify(it, rep, None, None)
        try:
            computed, prov = charts.compute_answer(spec, it["qparams"])
            layout = (it["provenance"] or {}).get("layout") or charts.render(spec)[1]
        except charts.ChartError as e:
            rep["checks"].append({"name": "Answer is unambiguous", "ok": False, "detail": str(e)})
            return _save_verify(it, rep, None, None)
        rep["checks"].append({"name": "Answer computed from source data", "ok": True, "detail": f"{computed}"})
        v = charts.validate_render(spec, png, layout)
        rep["checks"].append({
            "name": "Rendered image: bounds, visible labels, marks match data",
            "ok": v["ok"],
            "detail": "; ".join(v["problems"]) or f"values read from pixels: {v['recovered']}",
        })
        pix = charts.recompute_from_pixels(spec, v["recovered"], it["qparams"], v.get("recovered_series"))
        rep["checks"].append({
            "name": "Answer recomputed from the picture alone",
            "ok": pix == computed,
            "detail": f"picture says {pix}",
        })
        rep["evidence"] = prov.get("evidence")
        match_key = scoring.score_answer(
            it["expected"] or "", computed, it["tolerance"] or 0,
            it["answer_format"], it["unit"], it.get("choices"),
        )["correct"]
        if not match_key:
            rep["checks"].append({
                "name": "Stored key matches computed answer",
                "ok": False,
                "detail": f"key {it['expected']} vs computed {computed}",
            })
        rep["ok"] = all(c["ok"] for c in rep["checks"]) and match_key
        return _save_verify(it, rep, computed, pix)

    if it["kind"] == "scene":
        sc = it["scene"]
        if not sc:
            rep["checks"].append({"name": "Scene description exists", "ok": False, "detail": "Missing scene specification."})
            return _save_verify(it, rep, None, None)
        v = scenes.validate_scene_render(sc, png)
        ans = {a["question"]: a["answer"] for a in scenes.scene_answers(sc)}.get(it["question"])
        rep["checks"] = [
            {"name": "Pixel recount of shapes matches scene", "ok": v["ok"],
             "detail": "; ".join(v["problems"]) or str(v["recount"])},
            {"name": "Stored key matches answer computed from scene", "ok": ans == it["expected"],
             "detail": f"scene says {ans}"},
        ]
        rep["ok"] = all(c["ok"] for c in rep["checks"])
        return _save_verify(it, rep, ans, None)

    # uploads / fixtures: human provenance only (never auto-trusted)
    human = bool(it["expected"]) and bool((it["provenance"] or {}).get("human_reviewed") or it["kind"] == "fixture")
    detail = (it["provenance"] or {}).get("rule") if human else (
        "No reviewed answer yet. Uploaded photos and scanned charts never get an automatic answer."
    )
    rep["checks"] = [{"name": "Answer has a human-reviewed source", "ok": human, "detail": detail}]
    rep["ok"] = human
    return _save_verify(it, rep, it["expected"], None)


def _save_verify(it, rep, computed, pix):
    x("UPDATE verifications SET valid=0, reason='Superseded by a newer check.' WHERE item_id=? AND approved=0 AND valid=1",
      (it["id"],))
    vid = x(
        "INSERT INTO verifications(item_id,revision,image_hash,ok,computed,pixel_answer,report_json,ts) VALUES(?,?,?,?,?,?,?,?)",
        (it["id"], it["revision"], it["image_hash"], 1 if rep["ok"] else 0, computed, pix, json.dumps(rep), _now()),
    )
    rep["verification_id"] = vid
    rep["revision"] = it["revision"]
    return rep


def approve(item_id):
    it = get_item(item_id)
    last = q("SELECT * FROM verifications WHERE item_id=? AND approved=0 AND valid=1 ORDER BY id DESC LIMIT 1",
             (item_id,), one=True)
    if not last or not last["ok"] or last["revision"] != it["revision"] or last["image_hash"] != it["image_hash"]:
        raise Reject("Run verification again: there is no passing check for the current picture, question and answer.")
    x(
        "INSERT INTO verifications(item_id,revision,image_hash,ok,computed,pixel_answer,report_json,approved,valid,ts) "
        "VALUES(?,?,?,?,?,?,?,1,1,?)",
        (item_id, it["revision"], it["image_hash"], 1, last["computed"], last["pixel_answer"], last["report_json"], _now()),
    )
    x("UPDATE items SET status='verified', flagged=0 WHERE id=?", (item_id,))
    return get_item(item_id)


def approval_info(item_id):
    return q("SELECT id,revision,approved,valid,reason,ok,ts FROM verifications WHERE item_id=? ORDER BY id DESC LIMIT 10",
             (item_id,))


def list_items(search="", category="", status="", dataset="", difficulty=""):
    sql, args = "SELECT * FROM items WHERE 1=1", []
    if search:
        sql += " AND (question LIKE ? OR label LIKE ? OR expected LIKE ?)"
        args += [f"%{search}%"] * 3
    if category:
        sql += " AND category=?"
        args.append(category)
    if status:
        sql += " AND status=?"
        args.append(status)
    if dataset:
        sql += " AND dataset=?"
        args.append(dataset)
    if difficulty:
        sql += " AND difficulty=?"
        args.append(difficulty)
    return [public_item(r) for r in q(sql + " ORDER BY id DESC", args)]


def create_dataset(name, description=""):
    name = (name or "").strip()
    if not name:
        raise Reject("Dataset name cannot be blank.")
    x("INSERT OR IGNORE INTO datasets(name, description, created) VALUES(?,?,?)", (name, description or "", _now()))
    if description:
        x("UPDATE datasets SET description=? WHERE name=?", (description, name))
    return datasets()


def list_dataset_versions(dataset=None):
    if dataset:
        rows = q("SELECT id,dataset,version,label,snapshot_json,created FROM dataset_versions WHERE dataset=? ORDER BY version DESC",
                 (dataset,))
    else:
        rows = q("SELECT id,dataset,version,label,snapshot_json,created FROM dataset_versions ORDER BY id DESC")
    for r in rows:
        snap = json.loads(r.pop("snapshot_json") or "[]")
        r["item_ids"] = [s["id"] for s in snap]
        r["count"] = len(snap)
    return rows


def create_dataset_version(dataset, label=""):
    ds_name = (dataset or "").strip()
    if not ds_name:
        raise Reject("Choose a dataset first.")
    items = [i for i in list_items(dataset=ds_name, status="verified")
             if i["expected"] is not None and str(i["expected"]).strip() != ""]
    if not items:
        raise Reject(f"No verified questions in '{ds_name}' to freeze into a version.")
    last = q("SELECT MAX(version) v FROM dataset_versions WHERE dataset=?", (ds_name,), one=True)
    ver = (last["v"] or 0) + 1
    snap = [{k: i[k] for k in ("id", "image_hash", "question", "expected", "category", "tolerance",
                                "revision", "answer_format", "choices", "unit", "visual_type", "difficulty")}
            for i in items]
    vid = x("INSERT INTO dataset_versions(dataset,version,label,snapshot_json,created) VALUES(?,?,?,?,?)",
            (ds_name, ver, label or f"v{ver}", json.dumps(snap), _now()))
    return {"id": vid, "dataset": ds_name, "version": ver, "label": label or f"v{ver}", "count": len(snap)}


def datasets():
    ds_rows = q("SELECT name, description, created FROM datasets ORDER BY id ASC")
    counts = {r["dataset"]: r for r in q("SELECT dataset, COUNT(*) n, SUM(status='verified') verified, COUNT(DISTINCT image_hash) visuals FROM items GROUP BY dataset")}
    vers = list_dataset_versions()
    out = []
    seen = set()
    for d in ds_rows:
        nm = d["name"]
        seen.add(nm)
        c = counts.get(nm, {})
        out.append({
            "dataset": nm,
            "description": d["description"] or "",
            "n": c.get("n", 0),
            "verified": c.get("verified") or 0,
            "visuals": c.get("visuals") or 0,
            "versions": [v for v in vers if v["dataset"] == nm],
        })
    for nm, c in counts.items():
        if nm not in seen:
            out.append({
                "dataset": nm, "description": "", "n": c["n"], "verified": c["verified"] or 0,
                "visuals": c["visuals"] or 0, "versions": [v for v in vers if v["dataset"] == nm],
            })
    return out


def import_bulk_questions(csv_text, dataset="My dataset"):
    """Import questions CSV referencing existing visuals in the dataset (never auto-verifies)."""
    try:
        header, data = charts.parse_csv(csv_text)
    except charts.ChartError as e:
        raise Reject(str(e))
    low = {h.lower(): idx for idx, h in enumerate(header)}
    if "question" not in low:
        raise Reject("CSV must include a 'question' column.")
    qi = low["question"]
    ii = low.get("image")
    ci = low.get("category")
    ei = low.get("expected")
    fi = low.get("answer_format")
    ui = low.get("unit")
    existing = list_items(dataset=dataset)
    by_label = {}
    for it in existing:
        if it.get("label"):
            by_label[it["label"].lower()] = it
        if it["qparams"] and it["qparams"].get("image"):
            by_label[(it["qparams"]["image"] + ".png").lower()] = it
            by_label[it["qparams"]["image"].lower()] = it
    created = []
    missing = []
    for row in data:
        qtxt = row[qi].strip()
        if not qtxt:
            continue
        img_ref = row[ii].strip().lower() if ii is not None else ""
        base = by_label.get(img_ref) or (existing[0] if not img_ref and existing else None)
        if not base:
            missing.append(row[ii] if ii is not None else "(no image)")
            continue
        exp = row[ei].strip() if ei is not None and row[ei].strip() else ""
        cat = row[ci].strip() if ci is not None and row[ci].strip() else base["category"]
        af = row[fi].strip() if fi is not None and row[fi].strip() in ("number", "label", "yes_no", "multiple_choice") else (
            _infer_format(exp) if exp else "label"
        )
        unit = row[ui].strip() if ui is not None else ""
        new_it = clone_question_for_visual(base["id"], qtxt, exp, category=cat, answer_format=af, unit=unit)
        created.append(new_it["id"])
    return {"created": len(created), "item_ids": created, "missing_images": missing}


def import_fixtures(dataset="Visual basics"):
    """Imports the 8 acceptance questions as Visual basics (v1)."""
    if q("SELECT 1 FROM items WHERE dataset=?", (dataset,), one=True):
        raise Reject(f"The '{dataset}' acceptance set is already imported.")
    create_dataset(dataset, "Acceptance set: A1/A2 shapes, B1 bar chart, B2 line graph")
    for qid, img, png, qu, exp, cat, spec, qkind, qp in fixtures.tasks():
        if spec is not None:
            spec = dict(spec)
            layout = spec.pop("_layout")
            _, prov = charts.compute_answer(spec, qp)
            prov["generator"] = charts.GENERATOR_VERSION
            prov["layout"] = layout
            prov["source_csv"] = f"{img}.csv"
            kind = "chart"
            vtype = _visual_type_for_chart(spec["type"])
            af = _infer_format(exp, qkind)
            iid = _store_item(
                kind, cat, spec, None, png, qu, qkind, qp, exp, prov,
                f"{qid} {img}", dataset, status="verified", answer_format=af, visual_type=vtype,
            )
        else:
            kind = "fixture"
            iid = _store_item(
                kind, cat, None, None, png, qu, qkind, dict(qp, task=qid, image=img), exp,
                {"rule": "reviewed labels (acceptance fixture)", "human_reviewed": True},
                f"{qid} {img}", dataset, status="verified", answer_format="number", visual_type="Images",
            )
            if img == "A1":
                x("INSERT INTO annotations(item_id,x,y,w,h,label) VALUES(?,?,?,?,?,?)", (iid, 82, 62, 56, 56, "blue circle"))
                x("INSERT INTO annotations(item_id,x,y,w,h,label) VALUES(?,?,?,?,?,?)", (iid, 502, 62, 56, 56, "blue circle"))
        x("INSERT INTO verifications(item_id,revision,image_hash,ok,computed,approved,valid,report_json,ts) VALUES(?,1,?,1,?,1,1,'{}',?)",
          (iid, providers.image_hash(png), exp, _now()))
    create_dataset_version(dataset, "v1")
    return datasets()


# ---------------------------------------------------------------- single asks (playground)
def play(item_id, model, seed=None, timeout=None):
    if model not in providers.MODELS:
        raise Reject(f"Unknown model {model}.")
    it = get_item(item_id, True)
    png = base64.b64decode(it["image_b64"])
    if not it["question"]:
        raise Reject("This item has no question yet.")
    t_sec = int(timeout if timeout is not None else (get_setting("timeout", 30) or 30))
    model_version = providers.status(model).get("model")
    try:
        raw, ms, sim = providers.ask(model, png, it["mime"], it["question"], t_sec, seed)
    except providers.ProviderError as e:
        return {
            "ok": False,
            "kind": e.kind,
            "message": str(e),
            "simulated": providers.MODELS[model]["provider"] == "simulation",
            "model": model,
            "model_version": model_version,
        }
    out = {
        "ok": True,
        "raw": raw,
        "latency_ms": ms,
        "simulated": sim,
        "normalised": scoring.normalise(raw),
        "model": model,
        "model_version": model_version,
    }
    resolved = it["status"] == "verified" and it["expected"] is not None
    out["scored"] = resolved
    if resolved:
        out["expected"] = it["expected"]
        out["score"] = scoring.score_answer(
            it["expected"], raw, it["tolerance"] or 0,
            it.get("answer_format", "label"), it.get("unit", ""), it.get("choices"),
        )
        out["provenance"] = it["provenance"]
    return out


# ---------------------------------------------------------------- runs
_RUNS = {}  # run_id -> {"cancel": Event}


def plan_run(item_ids, models, dataset_version_id=None, category="", difficulty=""):
    if dataset_version_id:
        dv = q("SELECT * FROM dataset_versions WHERE id=?", (int(dataset_version_id),), one=True)
        if not dv:
            raise Reject("Dataset version not found.")
        snap_items = json.loads(dv["snapshot_json"])
        items = []
        for s in snap_items:
            cur = get_item(s["id"])
            # Use frozen revision fields from the version snapshot
            merged = dict(cur, **s)
            items.append(merged)
    else:
        items = [get_item(i) for i in item_ids]

    if category:
        items = [i for i in items if i["category"] == category]
    if difficulty:
        items = [i for i in items if i.get("difficulty", "easy") == difficulty]

    ok = [i for i in items if (dataset_version_id or i["status"] == "verified") and i["expected"] is not None]
    skipped = [i["id"] for i in items if i not in ok]
    seen, uniq = set(), []
    for i in ok:
        k = (i["image_hash"], i["question"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(i)
    live = [m for m in models if providers.MODELS[m]["provider"] != "simulation"]
    return {
        "items": uniq,
        "skipped_unverified": skipped,
        "duplicates": len(ok) - len(uniq),
        "models": models,
        "planned_calls": len(uniq) * len(models),
        "live_calls": len(uniq) * len(live),
        "live_models": live,
    }


def start_run(item_ids, models, label="", concurrency=2, timeout=30, confirm_live=False, seed=None,
              faults=None, rate_ms=300, dataset_version_id=None, category="", difficulty=""):
    if not models:
        raise Reject("Pick at least one model.")
    models = list(dict.fromkeys(models))
    for m in models:
        if m not in providers.MODELS:
            raise Reject(f"Unknown model {m}.")
    concurrency = max(1, min(int(concurrency or 2), 8))
    timeout = max(1, min(int(timeout or 30), 300))
    rate_ms = max(0, int(rate_ms if rate_ms is not None else 300))
    p = plan_run(item_ids, models, dataset_version_id=dataset_version_id, category=category, difficulty=difficulty)
    if not p["items"]:
        raise Reject("No verified, unresolved-free items to run. Approve items in Verification Studio first.")
    if p["live_calls"] and not confirm_live:
        raise Reject(f"This run makes {p['live_calls']} billable live requests. Confirm to continue.")
    for m in p["live_models"]:
        s = providers.status(m)
        if not s["ready"]:
            raise Reject(s["detail"])
    snapshot = [{
        k: i.get(k)
        for k in ("id", "image_hash", "question", "expected", "category", "tolerance", "revision",
                  "answer_format", "choices", "unit", "visual_type", "difficulty", "label", "dataset")
    } for i in p["items"]]
    simulated = 1 if not p["live_models"] else 0
    rid = x(
        "INSERT INTO runs(label,snapshot_json,models_json,simulated,status,planned,created,config_json) VALUES(?,?,?,?,?,?,?,?)",
        (
            label or "Run",
            json.dumps(snapshot),
            json.dumps(models),
            simulated,
            "running",
            p["planned_calls"],
            _now(),
            json.dumps({
                "concurrency": concurrency,
                "timeout": timeout,
                "seed": seed,
                "faults": faults or {},
                "rate_ms": rate_ms,
                "dataset_version_id": dataset_version_id,
            }),
        ),
    )
    ev = threading.Event()
    _RUNS[rid] = {"cancel": ev}
    tasks = [(it, m) for it in snapshot for m in models]
    threading.Thread(
        target=_execute,
        args=(rid, tasks, ev, concurrency, timeout, seed, faults or {}, rate_ms),
        daemon=True,
    ).start()
    return rid


_RATE = {}


def _one(rid, it, model, ev, timeout, seed, faults, rate_ms):
    is_sim = providers.MODELS[model]["provider"] == "simulation"
    rec = {
        "run_id": rid,
        "item_id": it["id"],
        "model": model,
        "image_hash": it["image_hash"],
        "source_revision": it["revision"],
        "seed": str(seed) if seed is not None else None,
        "model_version": None if is_sim else providers.status(model).get("model"),
        "prompt": it["question"] + "\n" + providers.INSTRUCTION,
        "raw": None,
        "normalised": None,
        "expected": it["expected"],
        "rule": "exact normalised match",
        "category": it["category"],
        "visual_type": it.get("visual_type") or "Images",
        "unit": it.get("unit") or "",
        "status": "skipped",
        "verdict": None,
        "parsed": None,
        "latency_ms": 0,
        "ts": _now(),
        "error": None,
        "simulated": 1 if is_sim else 0,
    }
    try:
        if ev.is_set():
            return
        item = q("SELECT image,mime FROM items WHERE id=?", (it["id"],), one=True)
        if not item or not item.get("image"):
            rec.update(status="error", error="Source visual no longer exists.")
            return
        if not is_sim and rate_ms > 0:
            with _LOCK:
                wait = _RATE.get(model, 0) + rate_ms / 1000 - time.time()
                _RATE[model] = max(time.time(), _RATE.get(model, 0) + rate_ms / 1000)
            if wait > 0:
                ev.wait(wait)
            if ev.is_set():
                return
        if faults.get(str(it["id"])) == "timeout" and rec["simulated"]:
            raise providers.ProviderError("timeout", f"Simulated timeout after {timeout}s.")
        raw, ms, _ = providers.ask(model, item["image"], item["mime"], it["question"], timeout, seed)
        sc = scoring.score_answer(
            it["expected"], raw, it.get("tolerance") or 0,
            it.get("answer_format", "label"), it.get("unit", ""), it.get("choices"),
        )
        rec.update(
            raw=raw,
            normalised=scoring.normalise(raw),
            status="completed",
            verdict=sc["verdict"],
            parsed=json.dumps(sc["parsed"]),
            latency_ms=ms,
        )
    except providers.ProviderError as e:
        rec.update(
            status="timeout" if e.kind == "timeout" else ("skipped" if e.kind == "unavailable" else "error"),
            error=str(e),
        )
    except Exception as e:
        rec.update(status="error", error=f"Evaluation error: {e}")
    finally:
        rec["ts"] = _now()
        _save_result(rec)


def _save_result(rec):
    cols = ",".join(rec)
    x(f"INSERT INTO results({cols}) VALUES({','.join('?' * len(rec))})", tuple(rec.values()))


def _execute(rid, tasks, ev, conc, timeout, seed, faults, rate_ms):
    try:
        with ThreadPoolExecutor(max_workers=max(1, min(int(conc), 8))) as ex:
            list(ex.map(lambda t: _one(rid, t[0], t[1], ev, timeout, seed, faults, rate_ms), tasks))
    finally:
        x("UPDATE runs SET status=?, finished=? WHERE id=?",
          ("cancelled" if ev.is_set() else "finished", _now(), rid))
        _RUNS.pop(rid, None)


def cancel_run(rid):
    r = _RUNS.get(rid)
    if not r:
        raise Reject("Run is not active.")
    r["cancel"].set()


def retry_failed(rid):
    """Retry timeouts/errors/skipped as new rows in a NEW run linked by label; history stays immutable."""
    run = get_run(rid)
    bad = [r for r in run["results"] if r["status"] in ("timeout", "error", "skipped")]
    if not bad:
        raise Reject("Nothing to retry.")
    snap = {s["id"]: s for s in run["snapshot"]}
    retry_models = sorted({b["model"] for b in bad})
    for m in retry_models:
        if m not in providers.MODELS:
            raise Reject(f"Unknown model {m}.")
        if providers.MODELS[m]["provider"] != "simulation":
            st = providers.status(m)
            if not st["ready"]:
                raise Reject(st["detail"])
    uniq_snap, seen_ids = [], set()
    planned_by_model = {}
    for b in bad:
        planned_by_model[b["model"]] = planned_by_model.get(b["model"], 0) + 1
        if b["item_id"] not in seen_ids and b["item_id"] in snap:
            seen_ids.add(b["item_id"])
            uniq_snap.append(snap[b["item_id"]])
    simulated = 1 if all(providers.MODELS[m]["provider"] == "simulation" for m in retry_models) else 0
    cfg = run["config"]
    ev = threading.Event()
    new = x(
        "INSERT INTO runs(label,snapshot_json,models_json,simulated,status,planned,created,config_json) VALUES(?,?,?,?,?,?,?,?)",
        (
            f"Retry of run {rid}",
            json.dumps(uniq_snap),
            json.dumps(retry_models),
            simulated,
            "running",
            len(bad),
            _now(),
            json.dumps(dict(cfg, faults={}, planned_by_model=planned_by_model)),
        ),
    )
    _RUNS[new] = {"cancel": ev}
    tasks = [(snap[b["item_id"]], b["model"]) for b in bad if b["item_id"] in snap]
    threading.Thread(
        target=_execute,
        args=(new, tasks, ev, cfg.get("concurrency", 2), cfg.get("timeout", 30), cfg.get("seed"), {}, cfg.get("rate_ms", 300)),
        daemon=True,
    ).start()
    return new


def _is_sim_model(m):
    return providers.MODELS.get(m, {}).get("provider") == "simulation"


def get_run(rid):
    r = q("SELECT * FROM runs WHERE id=?", (rid,), one=True)
    if not r:
        raise Reject("Run not found.")
    res = q("SELECT * FROM results WHERE run_id=? ORDER BY id", (rid,))
    snap = json.loads(r["snapshot_json"])
    models = json.loads(r["models_json"])
    cfg = json.loads(r["config_json"] or "{}")
    planned_by_model = cfg.get("planned_by_model") or {}
    live_models = [m for m in models if not _is_sim_model(m)]
    sim_models = [m for m in models if _is_sim_model(m)]
    out = {
        "id": rid,
        "label": r["label"],
        "status": r["status"],
        "simulated": bool(r["simulated"]),
        "live_models": live_models,
        "simulated_models": sim_models,
        "mixed": bool(live_models and sim_models),
        "planned": r["planned"],
        "created": r["created"],
        "finished": r["finished"],
        "snapshot": snap,
        "models": models,
        "results": res,
        "config": cfg,
        "done": len(res),
    }
    for x_ in res:
        try:
            x_["parsed"] = json.loads(x_["parsed"]) if x_["parsed"] is not None else None
        except ValueError:
            pass
    out["summaries"] = {}
    for m in models:
        s = scoring.summarise([x_ for x_ in res if x_["model"] == m], planned=planned_by_model.get(m, len(snap)))
        s["simulated"] = _is_sim_model(m)
        out["summaries"][m] = s
    out["live_summary"] = (
        scoring.summarise(
            [x_ for x_ in res if not x_.get("simulated")],
            planned=sum(planned_by_model.get(m, len(snap)) for m in live_models),
        )
        if live_models else None
    )
    out["simulated_summary"] = (
        scoring.summarise(
            [x_ for x_ in res if x_.get("simulated")],
            planned=sum(planned_by_model.get(m, len(snap)) for m in sim_models),
        )
        if sim_models else None
    )
    return out


def list_runs():
    rows = q("SELECT id,label,status,simulated,planned,created,models_json,snapshot_json,config_json FROM runs ORDER BY id DESC")
    for r in rows:
        r["simulated"] = bool(r["simulated"])
        r["models"] = json.loads(r.pop("models_json"))
        snap = json.loads(r.pop("snapshot_json") or "[]")
        cfg = json.loads(r.pop("config_json") or "{}")
        planned_by_model = cfg.get("planned_by_model") or {}
        r["live_models"] = [m for m in r["models"] if not _is_sim_model(m)]
        r["simulated_models"] = [m for m in r["models"] if _is_sim_model(m)]
        r["mixed"] = bool(r["live_models"] and r["simulated_models"])
        r["item_count"] = len(snap)
        r["dataset"] = snap[0].get("dataset", "") if snap else ""
        res = q("SELECT model, status, verdict, latency_ms, simulated FROM results WHERE run_id=?", (r["id"],))
        r["done"] = len(res)
        r["model_stats"] = {}
        for m in r["models"]:
            mr = [x_ for x_ in res if x_["model"] == m]
            comp = [x_ for x_ in mr if x_["status"] == "completed"]
            corr = sum(1 for x_ in comp if x_["verdict"] == "correct")
            r["model_stats"][m] = {
                "simulated": _is_sim_model(m),
                "completed": len(comp),
                "planned": planned_by_model.get(m, len(snap)),
                "correct": corr,
                "accuracy": (corr / len(comp)) if comp else None,
                "mean_ms": round(sum(x_["latency_ms"] for x_ in comp) / len(comp)) if comp else None,
            }
        live_comp = [x_ for x_ in res if not x_.get("simulated") and x_["status"] == "completed"]
        live_corr = sum(1 for x_ in live_comp if x_["verdict"] == "correct")
        r["live_accuracy"] = (live_corr / len(live_comp)) if live_comp else None
    return rows


def run_csv(rid):
    run = get_run(rid)
    cols = [
        "run_id", "item_id", "model", "simulated", "image_hash", "source_revision", "seed",
        "model_version", "prompt", "raw", "normalised", "expected", "rule", "category",
        "visual_type", "status", "verdict", "latency_ms", "ts", "error",
    ]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in run["results"]:
        w.writerow([r.get(c) for c in cols])
    return buf.getvalue()


def compare(rid, a, b):
    """Only matched tasks: items where both models completed."""
    run = get_run(rid)
    if a == b:
        raise Reject("Pick two different models to compare.")
    if a not in run["models"] or b not in run["models"]:
        raise Reject("Selected models were not part of this run.")
    by = {}
    for r in run["results"]:
        by.setdefault(r["item_id"], {})[r["model"]] = r
    matched = {
        i: v for i, v in by.items()
        if a in v and b in v and v[a]["status"] == "completed" and v[b]["status"] == "completed"
    }
    rows = []
    for i, v in matched.items():
        snap_item = next((s for s in run["snapshot"] if s["id"] == i), {})
        rows.append({
            "item_id": i,
            "question": snap_item.get("question", ""),
            "visual_type": snap_item.get("visual_type", "Images"),
            "category": snap_item.get("category", ""),
            "expected": v[a]["expected"],
            a: v[a]["raw"],
            b: v[b]["raw"],
            a + "_verdict": v[a]["verdict"],
            b + "_verdict": v[b]["verdict"],
        })

    def acc(m):
        n = len(rows)
        return (sum(1 for r in rows if r[m + "_verdict"] == "correct") / n) if n else None

    vtypes = {}
    for r in rows:
        vt = r["visual_type"]
        vtypes.setdefault(vt, []).append(r)
    by_vtype = {
        vt: {
            "count": len(vr),
            a: sum(1 for x_ in vr if x_[a + "_verdict"] == "correct") / len(vr),
            b: sum(1 for x_ in vr if x_[b + "_verdict"] == "correct") / len(vr),
        }
        for vt, vr in vtypes.items()
    }
    a_sim, b_sim = _is_sim_model(a), _is_sim_model(b)
    return {
        "matched": len(rows),
        "excluded": len(by) - len(rows),
        a: acc(a),
        b: acc(b),
        a + "_simulated": a_sim,
        b + "_simulated": b_sim,
        "mixed_modes": a_sim != b_sim,
        "by_visual_type": by_vtype,
        "rows": rows,
        "differences": [r for r in rows if r[a + "_verdict"] != r[b + "_verdict"]],
    }


def failures(rid):
    """Group wrong answers by OBSERVED difference between response and key (no claims about internal reasoning)."""
    run = get_run(rid)
    snap_by_id = {s["id"]: s for s in run["snapshot"]}
    groups = {}
    for r in run["results"]:
        if r["status"] != "completed" or r["verdict"] == "correct":
            continue
        e, g = scoring.parse_number(r["expected"], r.get("unit", "")), scoring.parse_number(r["raw"], r.get("unit", ""))
        if r["verdict"] == "invalid":
            k = "Response could not be read as an answer"
            short = "Invalid response"
        elif e is not None and g is not None:
            d = g - e
            k = f"Number too high by {charts.fmt_num(d)}" if d > 0 else f"Number too low by {charts.fmt_num(-d)}"
            short = f"Overcount by {charts.fmt_num(d)}" if d > 0 else f"Undercount by {charts.fmt_num(-d)}"
        else:
            k = "Different label than the key"
            short = "Wrong label"
        it = q("SELECT id,kind,label,dataset,spec_json,provenance_json FROM items WHERE id=?", (r["item_id"],), one=True)
        spec = json.loads(it["spec_json"]) if it and it["spec_json"] else None
        prov = json.loads(it["provenance_json"]) if it and it["provenance_json"] else {}
        s_item = snap_by_id.get(r["item_id"], {})
        case = {
            "item_id": r["item_id"],
            "model": r["model"],
            "simulated": bool(r.get("simulated")),
            "expected": r["expected"],
            "response": r["raw"],
            "category": r["category"],
            "question": s_item.get("question", ""),
            "visual_label": (it or {}).get("label") or f"Item #{r['item_id']}",
            "dataset": (it or {}).get("dataset") or "",
            "kind": (it or {}).get("kind") or "",
            "image_url": f"/api/items/{r['item_id']}/image",
            "difference": k,
            "short_diff": short,
            "source_rows": (
                [{"label": l, "value": v} for l, v in zip(spec["labels"], spec["values"])]
                if spec and "labels" in spec and "values" in spec
                else []
            ),
            "rule": prov.get("rule", ""),
        }
        groups.setdefault(k, []).append(case)
    other = [r for r in run["results"] if r["status"] in ("timeout", "error", "skipped")]
    return {
        "groups": [{"difference": k, "cases": v} for k, v in groups.items()],
        "technical": [
            {"item_id": r["item_id"], "model": r["model"], "simulated": bool(r.get("simulated")), "status": r["status"], "error": r["error"]}
            for r in other
        ],
    }


# ---------------------------------------------------------------- settings
def get_setting(k, default=None):
    r = q("SELECT v FROM settings WHERE k=?", (k,), one=True)
    return json.loads(r["v"]) if r else default


def set_setting(k, v):
    x("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))
    if k in ("gemini_model", "openai_model"):
        providers.set_model_override(k.split("_")[0], v)

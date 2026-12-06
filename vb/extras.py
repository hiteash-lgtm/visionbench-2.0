"""Visual Stress Lab and Human-vs-AI helpers."""
import base64
import json
import random
import time

from . import charts, providers, raster, scoring, store
from .raster import Canvas, decode_png

VARS = {"contrast": (0.1, 1.0), "brightness": (-120, 120), "blur": (0, 6), "noise": (0, 80)}


def _clamp(v):
    return 0 if v < 0 else 255 if v > 255 else int(v)


def _blur(rows, w, h, r):
    r = int(r)
    if r <= 0:
        return rows

    def box(lines, width):
        out = []
        for ln in lines:
            pre = [0] * (width + 1)
            res = bytearray(width * 3)
            for ch in range(3):
                acc = 0
                for i in range(width):
                    acc += ln[i * 3 + ch]
                    pre[i + 1] = acc
                for i in range(width):
                    a, b = max(0, i - r), min(width, i + r + 1)
                    res[i * 3 + ch] = (pre[b] - pre[a]) // (b - a)
            out.append(bytes(res))
        return out

    rows = box(rows, w)
    cols = [bytes(b for y in range(h) for b in rows[y][x * 3:x * 3 + 3]) for x in range(w)]
    cols = box(cols, h)
    return [bytes(b for x in range(w) for b in cols[x][y * 3:y * 3 + 3]) for y in range(h)]


def apply(png, variable, amount, seed=1):
    """Change exactly ONE variable. Returns new PNG bytes."""
    if variable not in VARS:
        raise store.Reject("Pick one of: " + ", ".join(VARS))
    lo, hi = VARS[variable]
    if not (lo <= amount <= hi):
        raise store.Reject(f"{variable} must be between {lo} and {hi}.")
    w, h, rows = decode_png(png)
    if variable == "blur":
        rows = _blur(rows, w, h, amount)
    else:
        rng = random.Random(seed)
        out = []
        for r in rows:
            if variable == "contrast":
                out.append(bytes(_clamp(128 + (v - 128) * amount) for v in r))
            elif variable == "brightness":
                out.append(bytes(_clamp(v + amount) for v in r))
            else:
                out.append(bytes(_clamp(v + rng.gauss(0, amount)) for v in r))
        rows = out
    c = Canvas(w, h)
    c.px = bytearray(b"".join(rows))
    return c.to_png()


def _ensure_png_bytes(raw_bytes, mime="image/png"):
    if mime == "image/png":
        try:
            decode_png(raw_bytes)
            return raw_bytes
        except ValueError:
            pass
    try:
        clean_bytes, clean_mime = raster.strip_image_metadata(raw_bytes, mime)
        if clean_mime == "image/png":
            decode_png(clean_bytes)
            return clean_bytes
    except ValueError:
        pass
    raise store.Reject("This image format could not be decoded for pixel stress testing.")


def stress_preview(item_id, variable, amount):
    it = store.get_item(item_id, True)
    orig = _ensure_png_bytes(base64.b64decode(it["image_b64"]), it.get("mime", "image/png"))
    alt = apply(orig, variable, float(amount))
    legible, notes = True, []
    if it["kind"] == "chart":
        spec = it["spec"]
        layout = (it["provenance"] or {}).get("layout") or charts.render(spec)[1]
        v = charts.validate_render(spec, alt, layout, tol=70)
        if not v["ok"]:
            legible = False
            notes = v["problems"][:4]
        else:
            pix = charts.recompute_from_pixels(spec, v["recovered"], it["qparams"], v.get("recovered_series"))
            if pix != it["expected"]:
                notes.append(f"The answer read from the altered picture is now {pix}; revalidate before scoring.")
                legible = False
    else:
        notes.append("Legibility checks are automatic for generated charts only; review uploaded/scene images by eye.")
    return {
        "variable": variable,
        "amount": amount,
        "alt_b64": base64.b64encode(alt).decode(),
        "legible": legible,
        "notes": notes,
        "overlay_in_model_input": False,
    }


def stress_pair(item_id, variable, amount, model, seed=None):
    if model not in providers.MODELS:
        raise store.Reject(f"Unknown model {model}.")
    it = store.get_item(item_id, True)
    if it["status"] != "verified":
        raise store.Reject("Only verified items can be scored.")
    if not it.get("question") or it.get("expected") is None:
        raise store.Reject("Item must have a question and verified answer.")
    orig = base64.b64decode(it["image_b64"])
    prev = stress_preview(item_id, variable, amount)
    if not prev["legible"]:
        raise store.Reject("The altered image is flagged illegible or changes the answer, so it is not scored. " + " ".join(prev["notes"]))
    alt = base64.b64decode(prev["alt_b64"])
    timeout = int(store.get_setting("timeout", 30) or 30)
    model_version = providers.status(model).get("model")
    res = {}
    for name, img, mime in (("original", orig, it.get("mime", "image/png")), ("altered", alt, "image/png")):
        try:
            raw, ms, sim = providers.ask(model, img, mime, it["question"], timeout, seed)
            sc = scoring.score_answer(
                it["expected"], raw, it["tolerance"] or 0,
                it.get("answer_format", "label"), it.get("unit", ""), it.get("choices"),
            )
            res[name] = {
                "raw": raw,
                "verdict": sc["verdict"],
                "simulated": sim,
                "latency_ms": ms,
                "model_version": model_version,
            }
        except providers.ProviderError as e:
            res[name] = {"error": str(e), "kind": e.kind, "simulated": providers.MODELS[model]["provider"] == "simulation"}
    return res


# --- Human vs AI
def hva_start(item_ids, model, seed=None):
    if model != "human-only":
        if model not in providers.MODELS:
            raise store.Reject(f"Unknown model {model}.")
        st = providers.status(model)
        if not st["ready"]:
            raise store.Reject(st["detail"])
    items = [store.get_item(i) for i in item_ids]
    ok = [i for i in items if i["status"] == "verified" and i.get("expected") is not None]
    if not ok:
        raise store.Reject("Pick at least one verified item.")
    state = {"idx": 0, "answers": [], "model": model, "seed": seed, "started_at": time.time()}
    return store.x(
        "INSERT INTO hva(model,items_json,state_json,created) VALUES(?,?,?,?)",
        (model, json.dumps([i["id"] for i in ok]), json.dumps(state), time.time()),
    )


def hva_get(hid):
    r = store.q("SELECT * FROM hva WHERE id=?", (hid,), one=True)
    if not r:
        raise store.Reject("Session not found.")
    ids, st = json.loads(r["items_json"]), json.loads(r["state_json"])
    out = {
        "id": hid,
        "model": r["model"],
        "total": len(ids),
        "answers": st["answers"],
        "idx": st["idx"],
        "done": st["idx"] >= len(ids),
        "started_at": st.get("started_at", r["created"]),
    }
    revealed = [a for a in st["answers"] if a.get("revealed")]
    out["human_score"] = sum(1 for a in revealed if a["human_correct"])
    out["model_score"] = sum(1 for a in revealed if a["model_correct"])
    if not out["done"]:
        it = store.get_item(ids[st["idx"]])
        # Never expose expected/model answers before lock + reveal
        out["current"] = {
            "item_id": it["id"],
            "question": it["question"],
            "image_url": f"/api/items/{it['id']}/image",
            "dataset": it["dataset"],
            "label": it["label"],
            "answer_format": it.get("answer_format", "label"),
            "choices": it.get("choices", []),
        }
        out["locked"] = len(st["answers"]) > st["idx"]
    return out


def hva_answer(hid, answer):
    r = store.q("SELECT * FROM hva WHERE id=?", (hid,), one=True)
    if not r:
        raise store.Reject("Session not found.")
    ids, st = json.loads(r["items_json"]), json.loads(r["state_json"])
    if st["idx"] >= len(ids):
        raise store.Reject("Session is finished.")
    if len(st["answers"]) > st["idx"]:
        raise store.Reject("Answer is locked.")
    if not str(answer).strip():
        raise Reject_msg()
    it = store.get_item(ids[st["idx"]], True)
    mr = {"raw": None, "error": None, "latency_ms": None}
    if r["model"] != "human-only":
        timeout = int(store.get_setting("timeout", 30) or 30)
        try:
            raw, ms, _ = providers.ask(r["model"], base64.b64decode(it["image_b64"]), it["mime"], it["question"], timeout, st.get("seed"))
            mr["raw"] = raw
            mr["latency_ms"] = ms
        except providers.ProviderError as e:
            mr["error"] = str(e)
    h_ok = scoring.score_answer(
        it["expected"], answer, it["tolerance"] or 0,
        it.get("answer_format", "label"), it.get("unit", ""), it.get("choices"),
    )["correct"]
    m_ok = mr["raw"] is not None and scoring.score_answer(
        it["expected"], mr["raw"], it["tolerance"] or 0,
        it.get("answer_format", "label"), it.get("unit", ""), it.get("choices"),
    )["correct"]
    entry = {
        "item_id": it["id"],
        "question": it["question"],
        "human": str(answer).strip(),
        "model_raw": mr["raw"],
        "model_error": mr["error"],
        "model_latency_ms": mr["latency_ms"],
        "simulated": (r["model"] != "human-only" and providers.MODELS.get(r["model"], {}).get("provider") == "simulation"),
        "human_correct": h_ok,
        "model_correct": m_ok,
        "expected": it["expected"],
        "revealed": False,
    }
    with store._LOCK:
        fresh = store.q("SELECT state_json FROM hva WHERE id=?", (hid,), one=True)
        if not fresh:
            raise store.Reject("Session not found.")
        cur_st = json.loads(fresh["state_json"])
        if cur_st["idx"] >= len(ids):
            raise store.Reject("Session is finished.")
        if len(cur_st["answers"]) > cur_st["idx"]:
            raise store.Reject("Answer is locked.")
        cur_st["answers"].append(entry)
        store.x("UPDATE hva SET state_json=? WHERE id=?", (json.dumps(cur_st), hid))
    return {"locked": True}


def Reject_msg():
    raise store.Reject("Type or choose an answer to lock it.")


def hva_reveal(hid):
    r = store.q("SELECT * FROM hva WHERE id=?", (hid,), one=True)
    if not r:
        raise store.Reject("Session not found.")
    st = json.loads(r["state_json"])
    ids = json.loads(r["items_json"])
    if len(st["answers"]) <= st["idx"]:
        raise store.Reject("Lock your answer before revealing.")
    a = st["answers"][st["idx"]]
    a["revealed"] = True
    st["idx"] += 1
    store.x("UPDATE hva SET state_json=? WHERE id=?", (json.dumps(st), hid))
    return {"reveal": a, "finished": st["idx"] >= len(ids)}

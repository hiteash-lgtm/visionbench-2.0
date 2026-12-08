"""VisionBench local server (Python stdlib). Run: python3 app/server.py  ->  http://127.0.0.1:8090"""
import json
import os
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vb import charts, extras, fixtures, providers, scenes, store  # noqa: E402

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8090"))
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png"}


def load_env():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln or ln.startswith("#") or "=" not in ln:
                    continue
                if ln.startswith("export "):
                    ln = ln[7:].strip()
                k, v = ln.split("=", 1)
                key = k.strip()
                val = v.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                    val = val[1:-1].strip()
                if key and val and not os.environ.get(key, "").strip():
                    os.environ[key] = val


def route(method, path, qs, body):
    P = path.strip("/").split("/")
    g = lambda k, d=None: body.get(k, d)  # noqa: E731

    if P[:2] == ["api", "status"]:
        return {
            "models": [providers.status(m) for m in providers.MODELS],
            "db": "ok",
            "generator": charts.GENERATOR_VERSION,
            "scene_generator": scenes.GEN_VERSION,
        }

    if P[:2] == ["api", "fixtures"] and len(P) == 3 and P[2] == "b2-csv":
        b2_path = os.path.join(fixtures.DIR, "private", "B2.csv")
        if not os.path.isfile(b2_path):
            fixtures.build()
        with open(b2_path) as f:
            return {"filename": "B2.csv", "csv": f.read()}

    if P[:2] == ["api", "csv-preview"]:
        return store.import_csv_preview(g("csv", ""))

    if P[:2] == ["api", "chart"]:
        if len(P) > 2 and P[2] == "random" and method == "POST":
            rc = charts.generate_random_csv(g("chart_type", "line"), g("seed"))
            try:
                it = store.make_chart_item(
                    rc["csv"], rc["label_col"], rc["value_col"], rc["chart_type"],
                    g("title", ""), g("qkind", rc["qkind"]), g("qparams", {}),
                    g("dataset", "My dataset"), value_cols=rc.get("value_cols"),
                    point_label_col=rc.get("point_label_col"),
                )
                it["source_csv"] = rc["csv"]
                return it
            except charts.ChartError as e:
                raise store.Reject(str(e))
        if method == "POST":
            try:
                return store.make_chart_item(
                    g("csv", ""), g("label_col"), g("value_col"), g("chart_type", "line"),
                    g("title", ""), g("qkind", "max_label"), g("qparams", {}),
                    g("dataset", "My dataset"), value_cols=g("value_cols"),
                    point_label_col=g("point_label_col"),
                )
            except charts.ChartError as e:
                raise store.Reject(str(e))

    if P[:2] == ["api", "scene"] and method == "POST":
        cnt = g("count")
        return store.make_scene_item(
            g("seed", "0482"), g("difficulty", "easy"), g("palette"),
            g("preset"), int(g("which", 0)), g("dataset", "My dataset"),
            count=int(cnt) if cnt is not None and str(cnt).strip() != "" else None,
        )

    if P[:2] == ["api", "upload"] and method == "POST":
        return store.upload_image(
            g("data", ""), g("dataset", "My dataset"),
            g("label", "Uploaded image"), bool(g("is_scanned_chart", False)),
        )

    if P[:2] == ["api", "items"]:
        if len(P) == 2 and method == "GET":
            f = lambda k: qs.get(k, [""])[0]  # noqa: E731
            return store.list_items(f("search"), f("category"), f("status"), f("dataset"), f("difficulty"))
        iid = int(P[2])
        act = P[3] if len(P) > 3 else None
        if act is None:
            return store.get_item(iid, True)
        if act == "image":
            r = store.q("SELECT image,mime FROM items WHERE id=?", (iid,), one=True)
            if not r:
                raise store.Reject("Not found.")
            return ("raw", r["mime"], r["image"])
        if act == "cell":
            return store.edit_chart_cell(
                iid, int(g("row")) if g("row") is not None else None,
                g("label"), g("value"), int(g("series", 0)), g("chart_type"),
            )
        if act == "question":
            return store.set_question(
                iid, g("question", ""), g("expected"), g("tolerance"),
                g("category"), g("answer_format"), g("choices"), g("unit"), g("difficulty"),
                g("qkind"), g("qparams"),
            )
        if act == "clone-question":
            return store.clone_question_for_visual(
                iid, g("question", ""), g("expected", ""), g("category"),
                g("answer_format", "label"), g("choices"), g("unit", ""), float(g("tolerance") or 0),
                g("qkind"), g("qparams"),
            )
        if act == "annotations":
            return store.annotations(iid) if method == "GET" else store.save_annotations(iid, g("boxes", []))
        if act == "resolve":
            return store.resolve_upload(
                iid, g("question", ""), g("mode"), g("label"), g("answer"),
                g("category"), g("is_scanned_chart"),
            )
        if act == "replace":
            return store.replace_image(iid, g("data", ""))
        if act == "verify":
            return store.verify(iid)
        if act == "approve":
            return store.approve(iid)
        if act == "flag":
            return store.flag(iid, bool(g("on", True)))
        if act == "history":
            return store.approval_info(iid)
        if act == "play":
            t = max(5, min(120, int(g("timeout") or store.get_setting("timeout", 30) or 30)))
            return store.play(iid, g("model"), g("seed"), timeout=t)
        if act == "stress":
            if g("score"):
                return extras.stress_pair(iid, g("variable"), float(g("amount")), g("model"), g("seed"))
            return extras.stress_preview(iid, g("variable"), float(g("amount")))

    if P[:2] == ["api", "datasets"]:
        if method == "POST" and len(P) > 2 and P[2] == "import-acceptance":
            return store.import_fixtures(g("dataset", "Visual basics"))
        if method == "POST" and len(P) > 2 and P[2] == "import-csv":
            return store.import_bulk_questions(g("csv", ""), g("dataset", "My dataset"))
        if len(P) > 2 and P[2] == "versions":
            if method == "POST":
                return store.create_dataset_version(g("dataset", ""), g("label", ""))
            return store.list_dataset_versions(qs.get("dataset", [None])[0])
        if method == "POST":
            return store.create_dataset(g("name", ""), g("description", ""))
        return store.datasets()

    if P[:2] == ["api", "runs"]:
        if len(P) == 2:
            if method == "GET":
                return store.list_runs()
            return {
                "id": store.start_run(
                    g("item_ids", []), g("models", []), g("label", ""),
                    int(g("concurrency", 2)), int(g("timeout", 30)),
                    bool(g("confirm_live")), g("seed"), g("faults"),
                    dataset_version_id=g("dataset_version_id"),
                    category=g("category", ""), difficulty=g("difficulty", ""),
                )
            }
        if P[2] == "plan":
            p = store.plan_run(
                g("item_ids", []), g("models", []),
                dataset_version_id=g("dataset_version_id"),
                category=g("category", ""), difficulty=g("difficulty", ""),
            )
            p["items"] = [{"id": i["id"], "question": i["question"], "label": i.get("label", ""),
                           "provenance_rule": (i.get("provenance") or {}).get("rule", ""),
                           "category": i["category"], "visual_type": i.get("visual_type", "Images")} for i in p["items"]]
            return p
        rid = int(P[2])
        act = P[3] if len(P) > 3 else None
        if act is None:
            return store.get_run(rid)
        if act == "cancel":
            store.cancel_run(rid)
            return {"cancelled": True}
        if act == "retry":
            return {"id": store.retry_failed(rid)}
        if act == "csv":
            return ("raw", "text/csv", store.run_csv(rid).encode(), f"visionbench-run-{rid}.csv")
        if act == "json":
            return ("raw", "application/json", json.dumps(store.get_run(rid), indent=1).encode(), f"visionbench-run-{rid}.json")
        if act == "compare":
            return store.compare(rid, qs["a"][0], qs["b"][0])
        if act == "failures":
            return store.failures(rid)

    if P[:2] == ["api", "hva"]:
        if len(P) == 2:
            return {"id": extras.hva_start(g("item_ids", []), g("model", "human-only"), g("seed"))}
        hid = int(P[2])
        act = P[3] if len(P) > 3 else None
        if act is None:
            return extras.hva_get(hid)
        if act == "answer":
            return extras.hva_answer(hid, g("answer", ""))
        if act == "reveal":
            return extras.hva_reveal(hid)

    if P[:2] == ["api", "providers"] and len(P) == 4 and P[3] == "test" and method == "POST":
        return providers.test_connection(P[2])

    if P[:2] == ["api", "settings"]:
        if method == "POST":
            if "settings" in body and isinstance(body["settings"], dict):
                for k, v in body["settings"].items():
                    store.set_setting(k, v)
            elif g("key"):
                store.set_setting(g("key"), g("value"))
        return {
            "concurrency": store.get_setting("concurrency", 2),
            "timeout": store.get_setting("timeout", 30),
            "run_mode": store.get_setting("run_mode", "simulated"),
            "default_difficulty": store.get_setting("default_difficulty", "easy"),
            "tasks_per_benchmark": store.get_setting("tasks_per_benchmark", 8),
            "export_format": store.get_setting("export_format", "CSV"),
            "gemini_model": providers.active_model("gemini"),
            "openai_model": providers.active_model("openai"),
        }

    raise store.Reject("Unknown endpoint.")


class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *a):  # request lines only; bodies and headers (which can carry keys) are never logged
        sys.stderr.write("%s %s\n" % (self.command, self.path.split("?")[0]))

    def _send(self, code, data, ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _handle(self, method):
        u = urlparse(self.path)
        if u.path.startswith("/api/"):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                r = route(method, u.path, parse_qs(u.query), body)
                if isinstance(r, tuple):
                    extra = {"Content-Disposition": f'attachment; filename="{r[3]}"'} if len(r) > 3 else None
                    return self._send(200, r[2], r[1], extra)
                return self._send(200, json.dumps(r).encode())
            except (store.Reject, providers.ProviderError) as e:
                return self._send(400, json.dumps({"error": str(e)}).encode())
            except (KeyError, ValueError, TypeError) as e:
                return self._send(400, json.dumps({"error": f"Bad request: {e}"}).encode())
            except Exception:
                traceback.print_exc()
                return self._send(500, json.dumps({"error": "Unexpected server error. See the server log."}).encode())
        rel = "index.html" if not os.path.splitext(u.path)[1] else u.path.lstrip("/")
        full = os.path.realpath(os.path.join(STATIC, rel))
        if not full.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(full):
            return self._send(404, b"Not found", "text/plain")
        with open(full, "rb") as f:
            self._send(200, f.read(), MIME.get(os.path.splitext(full)[1], "application/octet-stream"))

    def do_GET(self):
        self._handle("GET")

    def do_HEAD(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def _verify_and_approve(item_id):
    rep = store.verify(item_id)
    if rep.get("ok"):
        store.approve(item_id)
    return item_id


def bootstrap_demo_data():
    """Populate verified starter items and a baseline simulated run on fresh cloud databases."""
    if os.environ.get("VB_AUTO_SEED", "1") == "0":
        return
    try:
        cnt = store.q("SELECT COUNT(*) AS n FROM items", one=True)
        if cnt and cnt["n"] > 0:
            return
        store.import_fixtures("Visual basics")
        vb_ids = [r["id"] for r in store.list_items(dataset="Visual basics")]
        ds = "Track2 Showcase"
        store.create_dataset(ds, "Pre-verified seeded scene and advanced charts ready for evaluation")
        s1 = store.make_scene_item("0482", "easy", ["blue", "purple", "orange"], "0482", 0, ds)
        _verify_and_approve(s1["id"])
        c_grp = store.make_chart_item(
            "Region,Online,Retail\nNorth,42,38\nSouth,61,54\nEast,49,68\nWest,55,44\n",
            "Region", "Online", "grouped_bar", "Sales by Channel", "max_label", {"series": 1}, ds,
            value_cols=["Online", "Retail"],
        )
        _verify_and_approve(c_grp["id"])
        c_neg = store.make_chart_item(
            "Quarter,NetMargin\nQ1,-12\nQ2,18\nQ3,27\nQ4,-4\n",
            "Quarter", "NetMargin", "bar", "Quarterly Net Margin", "min_label", {}, ds,
        )
        _verify_and_approve(c_neg["id"])
        if vb_ids:
            rid = store.start_run(vb_ids, ["atlas", "nova"], "Simulated Baseline (Visual basics)", 2, 15, False)
            t0 = time.time()
            while time.time() - t0 < 10:
                if (store.get_run(rid) or {}).get("status") != "running":
                    break
                time.sleep(0.1)
    except Exception as exc:
        sys.stderr.write(f"bootstrap_demo_data skipped: {exc}\n")


def main():
    load_env()
    store.init()
    bootstrap_demo_data()
    srv = ThreadingHTTPServer((HOST, PORT), H)
    print(f"VisionBench running at http://{HOST}:{PORT}")
    srv.serve_forever()


if __name__ == "__main__":
    main()

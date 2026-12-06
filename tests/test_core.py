"""Comprehensive VisionBench 2.0 automated test suite."""
import base64
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zlib

os.environ["VB_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from vb import charts, extras, fixtures, providers, raster, scenes, scoring, store  # noqa: E402
from vb.raster import Canvas  # noqa: E402

store.init()
EXPECT = ["2", "2", "1", "3", "March", "15", "May", "1"]


def run_to_end(rid, timeout=30):
    t = time.time()
    while time.time() - t < timeout:
        r = store.get_run(rid)
        if r["status"] != "running":
            return r
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def recs(responses, status=None):
    return [
        {
            "status": status or "completed",
            "verdict": scoring.score_answer(e, r)["verdict"],
            "category": "c",
            "visual_type": "Images",
            "latency_ms": 100,
            "expected": e,
            "parsed": scoring.score_answer(e, r)["parsed"],
        }
        for e, r in zip(EXPECT, responses)
    ]


class Scorer(unittest.TestCase):
    def test_8_of_8(self):
        s = scoring.summarise(recs(EXPECT))
        self.assertEqual((s["correct"], s["completed"]), (8, 8))

    def test_7_of_8_q5_may(self):
        r = list(EXPECT)
        r[4] = "May"
        s = scoring.summarise(recs(r))
        self.assertEqual(s["correct"], 7)

    def test_timeout_visible(self):
        rr = recs(EXPECT)
        rr[2] = {"status": "timeout", "verdict": None, "category": "c", "visual_type": "Images",
                 "latency_ms": 0, "expected": "1", "parsed": None}
        s = scoring.summarise(rr)
        self.assertEqual((s["timeouts"], s["completed"], s["correct"]), (1, 7, 7))
        self.assertAlmostEqual(s["coverage"], 7 / 8)
        self.assertAlmostEqual(s["accuracy"], 1.0)

    def test_no_completed_no_score(self):
        s = scoring.summarise([{"status": "error", "verdict": None, "category": "c", "latency_ms": 0,
                                "expected": "1", "parsed": None}])
        self.assertIsNone(s["accuracy"])

    def test_exact_not_substring(self):
        self.assertFalse(scoring.score_answer("March", "Marching")["correct"])
        self.assertFalse(scoring.score_answer("March", "It is March")["correct"])
        self.assertTrue(scoring.score_answer("March", " march. ")["correct"])
        self.assertTrue(scoring.score_answer("2", "two")["correct"])
        self.assertTrue(scoring.score_answer("15", "fifteen")["correct"])
        self.assertEqual(scoring.score_answer("2", "")["verdict"], "invalid")
        self.assertEqual(scoring.score_answer("2", "lots")["verdict"], "invalid")

    def test_units_yes_no_multiple_choice_and_tolerance(self):
        self.assertTrue(scoring.score_answer("75", "75 orders", unit="orders")["correct"])
        self.assertTrue(scoring.score_answer("42.5", "42.5%", unit="%")["correct"])
        self.assertTrue(scoring.score_answer("100", "$100", unit="$")["correct"])
        self.assertFalse(scoring.score_answer("75", "It is 75 orders", unit="orders")["correct"])
        self.assertTrue(scoring.score_answer("yes", "True", answer_format="yes_no")["correct"])
        self.assertEqual(scoring.score_answer("yes", "maybe", answer_format="yes_no")["verdict"], "invalid")
        self.assertTrue(scoring.score_answer("March", "B", answer_format="multiple_choice",
                                             choices=["January", "March", "May"])["correct"])
        self.assertTrue(scoring.score_answer("0.3", "0.30001", 0.001)["correct"])
        self.assertFalse(scoring.score_answer("0.3", "0.31", 0.001)["correct"])
        self.assertTrue(scoring.score_answer("1000", "1,000")["correct"])

    def test_mae(self):
        s = scoring.summarise([
            {"status": "completed", "verdict": "wrong", "category": "c", "latency_ms": 1, "expected": "10", "parsed": 12.0},
            {"status": "completed", "verdict": "correct", "category": "c", "latency_ms": 1, "expected": "10", "parsed": 10.0},
        ])
        self.assertEqual(s["mae"], 1.0)
        self.assertEqual(s["mae_n"], 2)


class Charts(unittest.TestCase):
    CSV = "Month,Orders\nJanuary,40\nFebruary,65\nMarch,74\nApril,55\nMay,75\n"

    def test_b2_full_workflow(self):
        it = store.make_chart_item(self.CSV, "Month", "Orders", "line", "Monthly orders", "max_label", {})
        self.assertEqual(it["expected"], "May")
        v = store.verify(it["id"])
        self.assertTrue(v["ok"], v)
        store.approve(it["id"])
        self.assertEqual(store.get_item(it["id"])["status"], "verified")
        # simulation Atlas says March -> mismatch is visible
        png = fixtures.tasks()[6][2]
        raw, _, sim = providers.ask("atlas", png, "image/png", "Which month had the most orders?")
        self.assertTrue(sim)
        self.assertEqual(raw, "March")
        self.assertFalse(scoring.score_answer("May", raw)["correct"])
        # edit March to 80: approval invalidated, answer becomes March
        old_hash = it["image_hash"]
        it2 = store.edit_chart_cell(it["id"], 2, value=80)
        self.assertEqual(it2["expected"], "March")
        self.assertNotEqual(it2["image_hash"], old_hash)
        self.assertEqual(it2["status"], "draft")
        with self.assertRaises(store.Reject):
            store.approve(it["id"])
        v2 = store.verify(it["id"])
        self.assertTrue(v2["ok"], v2)
        store.approve(it["id"])
        self.assertTrue(any(h["valid"] == 0 for h in store.approval_info(it["id"])))

    def test_all_five_chart_types_and_pixel_recompute(self):
        for ctype in charts.CHART_TYPES:
            rc = charts.generate_random_csv(ctype, seed=101)
            it = store.make_chart_item(
                rc["csv"], rc["label_col"], rc["value_col"], ctype, "", rc["qkind"], {},
                value_cols=rc.get("value_cols"), point_label_col=rc.get("point_label_col"),
            )
            rep = store.verify(it["id"])
            self.assertTrue(rep["ok"], (ctype, rep))
            store.approve(it["id"])
            self.assertEqual(store.get_item(it["id"])["status"], "verified")

    def test_negative_values_supported_except_pie(self):
        it = store.make_chart_item("Month,Delta\nJan,-15\nFeb,5\nMar,20\nApr,-3\n", "Month", "Delta", "bar", "", "min_label", {})
        self.assertEqual(it["expected"], "Jan")
        self.assertTrue(store.verify(it["id"])["ok"])
        with self.assertRaises(store.Reject):
            store.make_chart_item("Seg,Val\nA,-5\nB,10\n", "Seg", "Val", "pie", "", "max_label", {})

    def test_duplicate_maxima_rejected(self):
        with self.assertRaises(store.Reject):
            store.make_chart_item("M,V\na,5\nb,5\nc,1\n", "M", "V", "bar", "", "max_label", {})

    def test_malformed_and_missing(self):
        for bad in ("M,V\na,1\nb\n", "M,V\na,1\nb,\n", "M,V\na,x\nb,2\n", "M,V\na,1\n", "M,M\na,1\nb,2\n"):
            with self.assertRaises(charts.ChartError, msg=bad):
                h, d = charts.parse_csv(bad)
                charts.build_spec(h, d, h[0], h[-1], "line")

    def test_clipped_labels_rejected(self):
        spec = {"type": "bar", "title": "t", "x_name": "x", "y_name": "y",
                "labels": ["A" * 40, "B" * 40, "C" * 40], "values": [1, 2, 3]}
        with self.assertRaises(charts.ChartError):
            charts.render(spec)

    def test_trend_ambiguous_rejected(self):
        spec = {"type": "line", "title": "t", "x_name": "x", "y_name": "y",
                "labels": ["a", "b", "c"], "values": [1, 3, 2]}
        with self.assertRaises(charts.ChartError):
            charts.compute_answer(spec, {"kind": "trend"})

    def test_bar_and_decimal_validation(self):
        spec = {"type": "bar", "title": "t", "x_name": "x", "y_name": "y",
                "labels": ["a", "b", "c"], "values": [1.5, 2.25, 0.5]}
        png, layout = charts.render(spec)
        self.assertTrue(charts.validate_render(spec, png, layout)["ok"])

    def test_tampered_image_fails_validation(self):
        spec = {"type": "line", "title": "t", "x_name": "x", "y_name": "y",
                "labels": ["a", "b", "c"], "values": [10, 30, 20]}
        png, layout = charts.render(spec)
        bad = dict(spec, values=[10, 5, 20])
        self.assertFalse(charts.validate_render(bad, png, layout)["ok"])

    def test_random_valid_csvs(self):
        import random
        rng = random.Random(7)
        for _ in range(25):
            n = rng.randint(3, 7)
            vals = rng.sample(range(5, 500), n)
            labels = [f"P{i}" for i in range(n)]
            text = "Name,Qty\n" + "\n".join(f"{a},{b}" for a, b in zip(labels, vals))
            it = store.make_chart_item(text, "Name", "Qty", rng.choice(["line", "bar"]), "", "max_label", {})
            self.assertEqual(it["expected"], labels[vals.index(max(vals))])
            self.assertTrue(store.verify(it["id"])["ok"], text)


class Scenes(unittest.TestCase):
    def test_seed_0482_reproducible(self):
        a = scenes.make_scene("0482", preset="0482")
        b = scenes.make_scene("0482", preset="0482")
        self.assertEqual(a, b)
        self.assertEqual(scenes.render_scene(a), scenes.render_scene(b))
        cnt = {}
        for s in a["shapes"]:
            cnt[(s["color"], s["kind"])] = cnt.get((s["color"], s["kind"]), 0) + 1
        self.assertEqual(cnt, {("blue", "sphere"): 3, ("purple", "sphere"): 2, ("orange", "square"): 2})
        self.assertTrue(scenes.validate_scene_render(a, scenes.render_scene(a))["ok"])

    def test_1000_seeded_examples(self):
        t0 = time.time()
        bad = 0
        for i in range(1000):
            diff = ["easy", "medium", "hard"][i % 3]
            pal = ["blue", "purple", "orange", "green"][: 2 + i % 3]
            sc = scenes.make_scene(str(i), diff, pal)
            qs = scenes.scene_answers(sc)
            self.assertTrue(qs)
            for s in sc["shapes"]:
                self.assertTrue(s["x"] - s["r"] >= 0 and s["x"] + s["r"] < scenes.SW and s["y"] - s["r"] >= 0 and s["y"] + s["r"] < scenes.SH)
            for a in range(len(sc["shapes"])):
                for b in range(a + 1, len(sc["shapes"])):
                    p, q = sc["shapes"][a], sc["shapes"][b]
                    if (p["x"] - q["x"]) ** 2 + (p["y"] - q["y"]) ** 2 <= (p["r"] + q["r"]) ** 2:
                        bad += 1
            if i % 10 == 0:
                self.assertTrue(scenes.validate_scene_render(sc, scenes.render_scene(sc))["ok"], i)
            self.assertEqual(sc, scenes.make_scene(str(i), diff, pal))
        self.assertEqual(bad, 0)
        print(f"1000 scenes: generated+geometry-checked, 100 pixel-recounted, {time.time() - t0:.1f}s")


class ProviderAndUploads(unittest.TestCase):
    def test_payload_strips_png_text_metadata(self):
        png = Canvas(32, 32).to_png()
        def chunk(t, d):
            b = t + d
            return struct.pack(">I", len(d)) + b + struct.pack(">I", zlib.crc32(b) & 0xFFFFFFFF)
        dirty = png[:-12] + chunk(b"tEXt", b"Comment\x00expected=May;filename=B2.csv") + png[-12:]
        p = providers.build_payload(dirty, "image/png", "Q?")
        self.assertEqual(set(p), {"image_b64", "mime", "question", "instruction"})
        out_png = base64.b64decode(p["image_b64"])
        self.assertNotIn(b"B2.csv", out_png)
        self.assertNotIn(b"expected", out_png)
        self.assertEqual(out_png, png)

    def test_outbound_spy_gemini_openai(self):
        os.environ["GEMINI_API_KEY"] = "k1"
        os.environ["OPENAI_API_KEY"] = "k2"
        seen = []

        def spy(url, headers, body, timeout):
            seen.append(json.dumps(body))
            return {"candidates": [{"content": {"parts": [{"text": "2"}]}}], "output_text": "2"}

        png = Canvas(24, 24).to_png()
        for name in ("gemini", "openai"):
            providers.ask(name, png, "image/png", "How many?", transport=spy)
        b64_png = base64.b64encode(png).decode()
        for s in seen:
            for forbidden in ("expected", "answer-key", ".csv", "annotation", "B2", "Orders by", "/Users", "revision", "dataset", "k1", "k2"):
                self.assertNotIn(forbidden.lower(), s.lower().replace(b64_png.lower(), ""))
            self.assertIn(b64_png, s)
        del os.environ["GEMINI_API_KEY"], os.environ["OPENAI_API_KEY"]

    def test_unavailable_live_no_silent_mock(self):
        os.environ.pop("GEMINI_API_KEY", None)
        with self.assertRaises(providers.ProviderError) as c:
            providers.ask("gemini", Canvas(16, 16).to_png(), "image/png", "q")
        self.assertEqual(c.exception.kind, "unavailable")

    def test_unseen_task_unavailable_without_seed(self):
        with self.assertRaises(providers.ProviderError):
            providers.ask("atlas", Canvas(32, 32).to_png(), "image/png", "Unseen?")

    def test_jpeg_and_corrupt_upload_validation(self):
        with self.assertRaises(store.Reject):
            store.upload_image(base64.b64encode(b"GIF89a....").decode())
        with self.assertRaises(store.Reject):
            store.upload_image(base64.b64encode(b"\xff\xd8\xff\xe0corrupt-jpeg").decode())
        # Valid JPEG created via sips
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "a.png")
            jpg = os.path.join(td, "a.jpg")
            with open(src, "wb") as f:
                f.write(Canvas(40, 40).to_png())
            r = subprocess.run(["/usr/bin/sips", "-s", "format", "jpeg", src, "--out", jpg], capture_output=True)
            self.assertEqual(r.returncode, 0)
            with open(jpg, "rb") as f:
                up = store.upload_image(base64.b64encode(f.read()).decode())
            self.assertEqual(up["mime"], "image/jpeg")
            self.assertEqual(up["provenance"]["size"], [40, 40])


class Benchmark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        store.import_fixtures("Visual basics")
        cls.ids = [i["id"] for i in sorted(store.list_items(dataset="Visual basics"), key=lambda i: i["label"])]

    def test_simulated_scores_and_three_failures(self):
        rid = store.start_run(self.ids, ["atlas", "nova"], "acceptance", rate_ms=0)
        r = run_to_end(rid)
        s = r["summaries"]
        self.assertEqual((s["atlas"]["correct"], s["atlas"]["completed"]), (7, 8))
        self.assertEqual((s["nova"]["correct"], s["nova"]["completed"]), (6, 8))
        fails = [x for x in r["results"] if x["verdict"] != "correct"]
        self.assertEqual(len(fails), 3)
        self.assertEqual(len(r["results"]), 16)
        self.assertTrue(r["simulated"])
        self.assertIn("raw", store.run_csv(rid).splitlines()[0])
        cmp_ = store.compare(rid, "atlas", "nova")
        self.assertEqual(cmp_["matched"], 8)
        self.assertTrue(len(store.failures(rid)["groups"]) >= 1)

    def test_timeout_fault_and_retry(self):
        rid = store.start_run(self.ids, ["atlas"], "fault", faults={str(self.ids[2]): "timeout"}, rate_ms=0)
        r = run_to_end(rid)
        s = r["summaries"]["atlas"]
        self.assertEqual((s["timeouts"], s["completed"], s["planned"]), (1, 7, 8))
        self.assertAlmostEqual(s["coverage"], 7 / 8)
        rid2 = store.retry_failed(rid)
        r2 = run_to_end(rid2)
        self.assertEqual(r2["summaries"]["atlas"]["completed"], 1)
        self.assertEqual(len(store.get_run(rid)["results"]), 8)  # history unchanged

    def test_dataset_versioning_clone_and_bulk_import(self):
        vers = store.list_dataset_versions("Visual basics")
        self.assertTrue(len(vers) >= 1)
        dv_id = vers[0]["id"]
        # Clone a question on B2
        b2 = next(i for i in store.list_items(dataset="Visual basics") if "Q7" in i["label"])
        cloned = store.clone_question_for_visual(
            b2["id"], "What is the total orders across all months?", "309",
            answer_format="number", qkind="total", qparams={"kind": "total"},
        )
        self.assertEqual(cloned["status"], "draft")
        self.assertTrue(store.verify(cloned["id"])["ok"])
        store.approve(cloned["id"])
        # Frozen v1 snapshot still runs exactly 8 items even after adding a 9th verified item
        p = store.plan_run([], ["atlas"], dataset_version_id=dv_id)
        self.assertEqual(len(p["items"]), 8)
        # Bulk CSV import creates draft items linked to existing image
        res = store.import_bulk_questions("image,question,category,expected\nA1.png,Is there a blue circle?,object counting,yes\n", "Visual basics")
        self.assertEqual(res["created"], 1)

    def test_live_requires_confirmation_and_connection(self):
        os.environ.pop("OPENAI_API_KEY", None)
        with self.assertRaises(store.Reject):
            store.start_run(self.ids, ["openai"], "x")
        with self.assertRaises(store.Reject) as c:
            store.start_run(self.ids, ["openai"], "x", confirm_live=True)
        self.assertIn("OPENAI_API_KEY", str(c.exception))

    def test_unresolved_and_scanned_chart_require_human_review(self):
        up = store.upload_image(base64.b64encode(Canvas(40, 40).to_png()).decode(), is_scanned_chart=True)
        self.assertEqual(up["status"], "needs_review")
        self.assertEqual(store.plan_run([up["id"]], ["atlas"])["planned_calls"], 0)
        with self.assertRaises(store.Reject):
            store.start_run([up["id"]], ["atlas"])
        self.assertFalse(store.verify(up["id"])["ok"])

    def test_annotation_flow_and_invalidation(self):
        up = store.upload_image(base64.b64encode(Canvas(100, 80).to_png()).decode())
        boxes = [{"x": 5, "y": 5, "w": 20, "h": 20, "label": "blue circle"},
                 {"x": 60, "y": 5, "w": 20, "h": 20, "label": "blue circle"}]
        store.save_annotations(up["id"], boxes)
        with self.assertRaises(store.Reject):
            store.save_annotations(up["id"], [{"x": 90, "y": 5, "w": 50, "h": 20, "label": "x"}])
        store.save_annotations(up["id"], boxes)
        it = store.resolve_upload(up["id"], "How many blue circles?", "count_regions", "blue circle")
        self.assertEqual(it["expected"], "2")
        self.assertTrue(store.verify(up["id"])["ok"])
        store.approve(up["id"])
        self.assertEqual(store.get_item(up["id"])["status"], "verified")
        store.save_annotations(up["id"], [])
        self.assertEqual(store.get_item(up["id"])["status"], "needs_review")

    def test_stale_approval_after_question_edit(self):
        i = self.ids[0]
        store.set_question(i, "How many blue circles are there?")
        self.assertEqual(store.get_item(i)["status"], "draft")
        self.assertTrue(store.verify(i)["ok"])
        store.approve(i)
        self.assertEqual(store.get_item(i)["status"], "verified")

    def test_stress_and_hva(self):
        it = store.make_chart_item(Charts.CSV, "Month", "Orders", "line", "t", "max_label", {})
        store.verify(it["id"])
        store.approve(it["id"])
        p = extras.stress_preview(it["id"], "brightness", 20)
        self.assertTrue(p["legible"])
        p = extras.stress_preview(it["id"], "contrast", 0.1)
        self.assertFalse(p["legible"])
        h = extras.hva_start([it["id"]], "human-only")
        self.assertNotIn("expected", str(extras.hva_get(h)["current"]))
        with self.assertRaises(store.Reject):
            extras.hva_reveal(h)
        extras.hva_answer(h, "May")
        with self.assertRaises(store.Reject):
            extras.hva_answer(h, "March")
        r = extras.hva_reveal(h)
        self.assertTrue(r["reveal"]["human_correct"])


class Restart(unittest.TestCase):
    def test_state_after_restart(self):
        import importlib
        n = len(store.list_items())
        importlib.reload(store)
        store.init()
        self.assertEqual(len(store.list_items()), n)
        self.assertGreaterEqual(len(store.list_runs()), 0)


class ServerRoutesE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import server as app_server
        cls.srv = app_server

    def call(self, method, path, body=None, qs=None):
        return self.srv.route(method, path, qs or {}, body or {})

    def test_b2_chart_and_all_routes_e2e(self):
        st = self.call("GET", "/api/status")
        self.assertEqual(st["db"], "ok")
        self.assertEqual(len(st["models"]), 4)

        # B2 CSV -> chart -> verify -> approve -> Playground Atlas -> edit March=80
        b2 = self.call("GET", "/api/fixtures/b2-csv")
        self.assertEqual(b2["filename"], "B2.csv")
        prev = self.call("POST", "/api/csv-preview", {"csv": b2["csv"]})
        self.assertEqual(prev["row_count"], 5)
        ch = self.call("POST", "/api/chart", {
            "csv": b2["csv"], "label_col": "Month", "value_col": "Orders",
            "chart_type": "line", "title": "Monthly orders", "qkind": "max_label", "qparams": {},
        })
        self.assertEqual(ch["expected"], "May")
        vf = self.call("POST", f"/api/items/{ch['id']}/verify", {})
        self.assertTrue(vf["ok"])
        ap = self.call("POST", f"/api/items/{ch['id']}/approve", {})
        self.assertEqual(ap["status"], "verified")
        pl = self.call("POST", f"/api/items/{ch['id']}/play", {"model": "atlas"})
        self.assertTrue(pl["ok"])
        self.assertTrue(pl["simulated"])
        self.assertEqual(pl["raw"], "March")
        self.assertEqual(pl["score"]["verdict"], "wrong")
        self.assertEqual(len(pl["provenance"]["evidence"]), 5)

        edited = self.call("POST", f"/api/items/{ch['id']}/cell", {"row": 2, "value": 80})
        self.assertEqual(edited["expected"], "March")
        self.assertEqual(edited["status"], "draft")
        self.assertTrue(self.call("POST", f"/api/items/{ch['id']}/verify", {})["ok"])
        self.assertEqual(self.call("POST", f"/api/items/{ch['id']}/approve", {})["status"], "verified")

    def test_random_charts_scenes_uploads_datasets_runs_hva_settings(self):
        # All 5 chart types via /api/chart/random
        for ct in charts.CHART_TYPES:
            rc = self.call("POST", "/api/chart/random", {"chart_type": ct})
            self.assertEqual(rc["spec"]["type"], ct)

        # Scene 0482
        sc = self.call("POST", "/api/scene", {"seed": "0482", "preset": "0482", "difficulty": "easy"})
        self.assertEqual(sc["expected"], "3")

        # Upload -> annotations -> resolve
        png_b64 = base64.b64encode(Canvas(120, 80).to_png()).decode()
        up = self.call("POST", "/api/upload", {"data": png_b64, "label": "A1-test.png"})
        self.call("POST", f"/api/items/{up['id']}/annotations", {
            "boxes": [{"x": 10, "y": 10, "w": 20, "h": 20, "label": "blue circle"}],
        })
        res = self.call("POST", f"/api/items/{up['id']}/resolve", {
            "question": "How many blue circles?", "mode": "count_regions", "label": "blue circle",
        })
        self.assertEqual(res["expected"], "1")

        # Datasets, versions, clone, bulk import
        self.call("POST", "/api/datasets", {"name": "RouteDS", "description": "e2e"})
        ch = self.call("POST", "/api/chart/random", {"chart_type": "bar", "dataset": "RouteDS"})
        self.call("POST", f"/api/items/{ch['id']}/verify", {})
        self.call("POST", f"/api/items/{ch['id']}/approve", {})
        ver = self.call("POST", "/api/datasets/versions", {"dataset": "RouteDS", "label": "v1"})
        self.assertEqual(ver["count"], 1)
        cloned = self.call("POST", f"/api/items/{ch['id']}/clone-question", {
            "question": "Total sales?", "expected": ch["expected"], "answer_format": "label",
        })
        self.assertNotEqual(cloned["id"], ch["id"])
        imp = self.call("POST", "/api/datasets/import-csv", {
            "csv": "question,category,expected\nIs it a bar chart?,chart interpretation,yes\n",
            "dataset": "RouteDS",
        })
        self.assertEqual(imp["created"], 1)

        # Benchmark run on frozen Visual basics v1 -> compare -> failures -> CSV/JSON export
        v1 = self.call("GET", "/api/datasets/versions", qs={"dataset": ["Visual basics"]})[0]
        plan = self.call("POST", "/api/runs/plan", {"item_ids": [], "models": ["atlas", "nova"], "dataset_version_id": v1["id"]})
        self.assertEqual(plan["planned_calls"], 16)
        rid = self.call("POST", "/api/runs", {"item_ids": [], "models": ["atlas", "nova"], "label": "E2E", "dataset_version_id": v1["id"]})["id"]
        run = run_to_end(rid)
        cmp_ = self.call("GET", f"/api/runs/{rid}/compare", qs={"a": ["atlas"], "b": ["nova"]})
        self.assertEqual(cmp_["matched"], 8)
        self.assertAlmostEqual(cmp_["atlas"], 7 / 8)
        self.assertAlmostEqual(cmp_["nova"], 6 / 8)
        fails = self.call("GET", f"/api/runs/{rid}/failures")
        self.assertEqual(sum(len(g["cases"]) for g in fails["groups"]), 3)
        csv_raw = self.call("GET", f"/api/runs/{rid}/csv")
        json_raw = self.call("GET", f"/api/runs/{rid}/json")
        self.assertEqual(csv_raw[0], "raw")
        self.assertEqual(json_raw[0], "raw")

        # Stress preview & HvA
        sp = self.call("POST", f"/api/items/{ch['id']}/stress", {"variable": "brightness", "amount": 20})
        self.assertTrue("alt_b64" in sp)
        hid = self.call("POST", "/api/hva", {"item_ids": [ch["id"]], "model": "human-only"})["id"]
        self.call("POST", f"/api/hva/{hid}/answer", {"answer": ch["expected"]})
        rev = self.call("POST", f"/api/hva/{hid}/reveal", {})
        self.assertTrue(rev["reveal"]["human_correct"])

        # Provider connection test (unavailable key -> clear error, no mock) & settings persistence
        os.environ.pop("GEMINI_API_KEY", None)
        pt = self.call("POST", "/api/providers/gemini/test", {})
        self.assertFalse(pt["ok"])
        self.assertIn("GEMINI_API_KEY", pt["message"])
        self.call("POST", "/api/settings", {"settings": {"concurrency": 3, "export_format": "JSON"}})
        cfg = self.call("GET", "/api/settings")
        self.assertEqual(cfg["concurrency"], 3)
        self.assertEqual(cfg["export_format"], "JSON")

        # Private fixtures path stays strictly outside static root
        static_root = os.path.realpath(self.srv.STATIC)
        priv_file = os.path.realpath(os.path.join(fixtures.DIR, "private", "answer-key.csv"))
        self.assertFalse(priv_file.startswith(static_root + os.sep))


if __name__ == "__main__":
    unittest.main(verbosity=2)

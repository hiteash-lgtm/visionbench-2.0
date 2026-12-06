"""Mutation testing suite: injects 10 deliberate defects to prove verifiers, scorer,
metadata stripper, and approval guards catch broken or tampered behaviour (100% kill rate)."""
import base64
import os
import struct
import sys
import tempfile
import unittest
import zlib

os.environ["VB_DB"] = os.path.join(tempfile.mkdtemp(), "mut.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from vb import charts, providers, scenes, scoring, store  # noqa: E402
from vb.raster import Canvas, decode_png  # noqa: E402

store.init()


class MutationTests(unittest.TestCase):
    def test_mutant_01_chart_pixel_tampering(self):
        """Mutant: swap peak point pixels in rendered PNG so March looks higher than May."""
        spec = {
            "type": "line",
            "title": "Monthly orders",
            "x_name": "Month",
            "y_name": "Orders",
            "labels": ["January", "February", "March", "April", "May"],
            "values": [40, 65, 74, 55, 75],
        }
        png, layout = charts.render(spec)
        w, h, rows = decode_png(png)
        c = Canvas(w, h)
        c.px = bytearray(b"".join(rows))
        # Paint white over May's marker and draw a fake marker higher up at March's column
        may_pt = layout["points"][4]
        mar_pt = layout["points"][2]
        c.circle(may_pt["cx"], may_pt["y"], 12, (255, 255, 255))
        c.circle(mar_pt["cx"], charts.PY0 + 5, 8, charts.MARK)
        tampered_png = c.to_png()
        rep = charts.validate_render(spec, tampered_png, layout)
        self.assertFalse(rep["ok"], "Mutant survived: tampered chart pixels were not detected")

    def test_mutant_02_clipped_and_overlapping_labels(self):
        """Mutant: long colliding x-axis labels must be rejected by chart renderer."""
        spec = {
            "type": "bar",
            "title": "Clipped Labels",
            "x_name": "Category",
            "y_name": "Count",
            "labels": ["VeryLongLabelAlphaOne", "VeryLongLabelBetaTwo", "VeryLongLabelGammaThree"],
            "values": [10, 20, 30],
        }
        with self.assertRaises(charts.ChartError):
            charts.render(spec)

    def test_mutant_03_duplicate_maxima_tie(self):
        """Mutant: two labels tied for highest value must be rejected for single-answer questions."""
        spec = {
            "type": "line",
            "title": "Tied Peaks",
            "x_name": "Month",
            "y_name": "Orders",
            "labels": ["Jan", "Feb", "Mar"],
            "values": [40, 80, 80],
        }
        with self.assertRaises(charts.ChartError):
            charts.compute_answer(spec, {"kind": "max_label"})

    def test_mutant_04_scene_dropped_or_recolored_object(self):
        """Mutant: erase one blue sphere in the rendered scene PNG and confirm pixel recount catches it."""
        sc = scenes.make_scene("0482", preset="0482")
        png = scenes.render_scene(sc)
        w, h, rows = decode_png(png)
        c = Canvas(w, h)
        c.px = bytearray(b"".join(rows))
        blue_sphere = next(s for s in sc["shapes"] if s["color"] == "blue")
        c.circle(blue_sphere["x"], blue_sphere["y"], blue_sphere["r"] + 3, (255, 255, 255))
        rep = scenes.validate_scene_render(sc, c.to_png())
        self.assertFalse(rep["ok"], "Mutant survived: dropped sphere was not detected by pixel recount")

    def test_mutant_05_scorer_substring_exploit(self):
        """Mutant: conversational or substring-padded answers must NEVER score as correct."""
        for bad_resp in ("It is March", "Marching", "March (74)", "Answer: March"):
            res = scoring.score_answer("March", bad_resp)
            self.assertFalse(res["correct"], f"Mutant survived: substring response '{bad_resp}' scored correct")

    def test_mutant_06_scorer_tolerance_and_unit_violation(self):
        """Mutant: off-by-epsilon beyond declared tolerance or mismatched units must fail."""
        self.assertFalse(scoring.score_answer("10.0", "10.05", tolerance=0.01)["correct"])
        self.assertFalse(scoring.score_answer("75", "75 apples", unit="orders")["correct"])

    def test_mutant_07_png_metadata_and_answer_leakage(self):
        """Mutant: inject secret expected answer + CSV filename into PNG tEXt chunk and ensure stripped."""
        png = Canvas(32, 32).to_png()
        payload_txt = b"Comment\x00expected=May;filename=B2.csv;answer-key=75"
        body = b"tEXt" + payload_txt
        chunk = struct.pack(">I", len(payload_txt)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
        dirty_png = png[:-12] + chunk + png[-12:]
        out = providers.build_payload(dirty_png, "image/png", "Which month had the most orders?")
        cleaned = base64.b64decode(out["image_b64"])
        for leak in (b"expected=May", b"B2.csv", b"answer-key"):
            self.assertNotIn(leak, cleaned, f"Mutant survived: {leak!r} leaked through provider boundary")

    def test_mutant_08_stale_approval_bypass(self):
        """Mutant: editing a verified chart cell must invalidate old approval and block approve()."""
        it = store.make_chart_item(
            "Month,Orders\nJanuary,40\nFebruary,65\nMarch,74\nApril,55\nMay,75\n",
            "Month", "Orders", "line", "Monthly orders", "max_label", {},
        )
        self.assertTrue(store.verify(it["id"])["ok"])
        store.approve(it["id"])
        store.edit_chart_cell(it["id"], 2, value=80)
        with self.assertRaises(store.Reject):
            store.approve(it["id"])

    def test_mutant_09_unverified_upload_benchmark_bypass(self):
        """Mutant: attempting to run a benchmark on an unreviewed uploaded photo must be rejected."""
        up = store.upload_image(base64.b64encode(Canvas(48, 48).to_png()).decode(), is_scanned_chart=True)
        with self.assertRaises(store.Reject):
            store.start_run([up["id"]], ["atlas"], "bypass-attempt")

    def test_mutant_10_live_provider_error_no_silent_mock(self):
        """Mutant: HTTP 500 or network failure on live provider must raise ProviderError, never mock."""
        os.environ["GEMINI_API_KEY"] = "dummy-test-key"

        def failing_transport(url, headers, body, timeout):
            raise providers.ProviderError("error", "HTTP 500: simulated upstream outage")

        try:
            with self.assertRaises(providers.ProviderError):
                providers.ask("gemini", Canvas(24, 24).to_png(), "image/png", "Count shapes?", transport=failing_transport)
        finally:
            os.environ.pop("GEMINI_API_KEY", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Chart specs: CSV parsing, answer computation from data, rendering (line, bar, grouped_bar, pie, scatter) and independent pixel validation."""
import csv
import io
import math
import random
from .raster import Canvas, decode_png

W, H = 960, 640
PX0, PX1, PY0, PY1 = 120, 910, 110, 520  # plot rect
INK, MUTED, GRID = (24, 38, 55), (82, 102, 123), (228, 235, 243)
MARK = (9, 106, 224)
LINE = (140, 185, 240)
ZERO_LINE = (130, 148, 168)
SERIES_COLORS = [
    (9, 106, 224),    # #096AE0 blue
    (150, 116, 233),  # #9674E9 purple
    (16, 185, 129),   # #10B981 green
    (245, 158, 11),   # #F59E0B amber
    (239, 68, 68),    # #EF4444 coral red
    (20, 184, 166),   # #14B8A6 teal
]
CHART_TYPES = ("line", "bar", "grouped_bar", "pie", "scatter")
QUESTION_KINDS = ["max_label", "min_label", "abs_diff", "total", "trend", "share_pct", "series_max"]
GENERATOR_VERSION = "chart-2.0"


class ChartError(ValueError):
    pass


def fmt_num(v):
    if isinstance(v, bool):
        return str(v)
    fv = float(v)
    if abs(fv - round(fv)) < 1e-9:
        return str(int(round(fv)))
    return f"{fv:.6f}".rstrip("0").rstrip(".")


def parse_csv(text):
    rows = list(csv.reader(io.StringIO((text or "").strip("\ufeff"))))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise ChartError("CSV needs a header row and at least one data row.")
    header = [h.strip() for h in rows[0]]
    if len(set(header)) != len(header) or "" in header:
        raise ChartError("CSV header has blank or duplicate column names.")
    data = []
    for n, r in enumerate(rows[1:], start=2):
        if len(r) != len(header):
            raise ChartError(f"Malformed CSV: row {n} has {len(r)} fields, expected {len(header)}.")
        data.append([c.strip() for c in r])
    return header, data


def _parse_num(raw, row_num, label):
    if raw == "":
        raise ChartError(f"Row {row_num}: missing value for '{label}'.")
    try:
        v = float(raw.replace(",", ""))
    except ValueError:
        raise ChartError(f"Row {row_num}: '{raw}' is not a number.")
    if not math.isfinite(v):
        raise ChartError(f"Row {row_num}: value is not finite.")
    return int(v) if abs(v - round(v)) < 1e-9 else v


def _default_title(label_col, value_col, chart_type, value_cols=None):
    if label_col.lower() == "month" and value_col.lower() == "orders" and chart_type in ("line", "bar"):
        return "Monthly orders"
    if chart_type == "grouped_bar" and value_cols:
        return f"{', '.join(value_cols)} by {label_col}"
    if chart_type == "scatter":
        return f"{value_col} vs {label_col}"
    return f"{value_col} by {label_col}"


def build_spec(header, data, label_col, value_col, chart_type="line", title="", value_cols=None, point_label_col=None):
    if chart_type not in CHART_TYPES:
        raise ChartError(f"Supported chart types: {', '.join(CHART_TYPES)}.")
    if label_col not in header:
        raise ChartError("Mapped label/x column not found in CSV.")

    if chart_type == "grouped_bar":
        if value_cols is None:
            if isinstance(value_col, str) and "," in value_col:
                value_cols = [c.strip() for c in value_col.split(",") if c.strip()]
            elif value_col in header:
                # Use value_col plus other numeric columns (up to 4 series)
                other_num = []
                for h in header:
                    if h in (label_col, value_col):
                        continue
                    idx = header.index(h)
                    try:
                        for r in data:
                            float(r[idx].replace(",", ""))
                        other_num.append(h)
                    except ValueError:
                        pass
                value_cols = [value_col] + other_num[:3]
            else:
                value_cols = []
        if len(value_cols) < 2 or len(value_cols) > 4:
            raise ChartError("Grouped bar chart needs 2 to 4 numeric series columns.")
        for vc in value_cols:
            if vc not in header or vc == label_col:
                raise ChartError(f"Invalid series column '{vc}'.")
        li = header.index(label_col)
        vis = [header.index(vc) for vc in value_cols]
        labels = []
        series_values = [[] for _ in value_cols]
        for n, r in enumerate(data, start=2):
            lab = r[li]
            if not lab:
                raise ChartError(f"Row {n}: missing label.")
            labels.append(lab)
            for si, vi in enumerate(vis):
                series_values[si].append(_parse_num(r[vi], n, f"{lab}/{value_cols[si]}"))
        if len(labels) < 2:
            raise ChartError("Need at least two data points.")
        if len(set(labels)) != len(labels):
            raise ChartError("Duplicate labels make answers ambiguous.")
        return {
            "type": "grouped_bar",
            "title": title or _default_title(label_col, value_cols[0], chart_type, value_cols),
            "x_name": label_col,
            "y_name": value_cols[0],
            "labels": labels,
            "values": series_values[0],
            "series": list(value_cols),
            "series_values": series_values,
        }

    if value_col not in header:
        raise ChartError("Mapped value/y column not found in CSV.")
    if label_col == value_col:
        raise ChartError("Label and value columns must differ.")
    li, vi = header.index(label_col), header.index(value_col)

    if chart_type == "scatter":
        pli = header.index(point_label_col) if (point_label_col and point_label_col in header and point_label_col not in (label_col, value_col)) else None
        if pli is None:
            # auto-detect a non-numeric column as point label if available
            for idx, h in enumerate(header):
                if idx in (li, vi):
                    continue
                try:
                    float(data[0][idx].replace(",", ""))
                except ValueError:
                    pli = idx
                    break
        xs, ys, pt_labels = [], [], []
        for n, r in enumerate(data, start=2):
            plab = r[pli] if pli is not None else f"P{n - 1}"
            if not plab:
                raise ChartError(f"Row {n}: missing point label.")
            xv = _parse_num(r[li], n, plab)
            yv = _parse_num(r[vi], n, plab)
            pt_labels.append(plab)
            xs.append(xv)
            ys.append(yv)
        if len(xs) < 2:
            raise ChartError("Scatter plot needs at least two points.")
        if len(set(pt_labels)) != len(pt_labels):
            raise ChartError("Duplicate point labels make answers ambiguous.")
        if len(set(zip(xs, ys))) != len(xs):
            raise ChartError("Duplicate (x, y) coordinates make points overlap.")
        return {
            "type": "scatter",
            "title": title or _default_title(label_col, value_col, "scatter"),
            "x_name": label_col,
            "y_name": value_col,
            "labels": pt_labels,
            "x_values": xs,
            "values": ys,
        }

    # line, bar, pie
    labels, values = [], []
    for n, r in enumerate(data, start=2):
        lab = r[li]
        if not lab:
            raise ChartError(f"Row {n}: missing label.")
        v = _parse_num(r[vi], n, lab)
        if chart_type == "pie" and v <= 0:
            raise ChartError(f"Row {n}: pie charts require positive values (> 0).")
        labels.append(lab)
        values.append(v)
    if len(labels) < 2:
        raise ChartError("Need at least two data points.")
    if len(set(labels)) != len(labels):
        raise ChartError("Duplicate labels make answers ambiguous.")
    if chart_type == "pie" and len(labels) > 6:
        raise ChartError("Pie charts support at most 6 slices for clean readability.")
    return {
        "type": chart_type,
        "title": title or _default_title(label_col, value_col, chart_type),
        "x_name": label_col,
        "y_name": value_col,
        "labels": labels,
        "values": values,
    }


def _series_for_q(spec, q):
    if spec.get("type") == "grouped_bar":
        si = int(q.get("series", 0))
        if si < 0 or si >= len(spec["series"]):
            raise ChartError("Selected series index out of range.")
        return spec["series"][si], spec["series_values"][si]
    return spec["y_name"], spec["values"]


def compute_answer(spec, q):
    """Return (answer, provenance dict). Raises ChartError if no single clearly readable answer."""
    labels = spec["labels"]
    ctype = spec.get("type", "line")
    kind = q["kind"]
    sname, vals = _series_for_q(spec, q)

    if kind in ("max_label", "min_label"):
        target = max(vals) if kind == "max_label" else min(vals)
        idx = [i for i, v in enumerate(vals) if v == target]
        if len(idx) != 1:
            raise ChartError(f"Ambiguous: {len(idx)} points tie for the {'highest' if kind == 'max_label' else 'lowest'} value ({target}).")
        i = idx[0]
        return labels[i], {
            "rule": f"{'maximum' if kind == 'max_label' else 'minimum'} of {sname}",
            "evidence": [{"label": l, "value": v} for l, v in zip(labels, vals)],
            "winner": labels[i],
        }

    if kind == "abs_diff":
        a, b = q.get("a"), q.get("b")
        if a not in labels or b not in labels or a == b:
            raise ChartError("Difference needs two different existing labels.")
        va, vb = vals[labels.index(a)], vals[labels.index(b)]
        d = abs(va - vb)
        return fmt_num(d), {"rule": f"|{a} - {b}| ({sname})", "evidence": [{"label": a, "value": va}, {"label": b, "value": vb}]}

    if kind == "total":
        tot = sum(vals)
        return fmt_num(tot), {"rule": f"sum of {sname}", "evidence": [{"label": l, "value": v} for l, v in zip(labels, vals)]}

    if kind == "trend":
        if ctype == "scatter":
            xs = spec["x_values"]
            if len(set(xs)) != len(xs):
                raise ChartError("Ambiguous: duplicate x values prevent a single monotonic trend.")
            ordered = [y for _, y in sorted(zip(xs, vals))]
        else:
            ordered = vals
        diffs = [y - x for x, y in zip(ordered, ordered[1:])]
        if all(d > 0 for d in diffs):
            ans = "increasing"
        elif all(d < 0 for d in diffs):
            ans = "decreasing"
        else:
            raise ChartError("Ambiguous: the series is not monotonic, so there is no single trend answer.")
        return ans, {"rule": "strictly monotonic series", "evidence": [{"label": l, "value": v} for l, v in zip(labels, vals)]}

    if kind == "share_pct":
        a = q.get("a") or labels[0]
        if a not in labels:
            raise ChartError("Pick an existing slice label for percentage share.")
        tot = sum(vals)
        if tot <= 0:
            raise ChartError("Total must be positive for percentage share.")
        pct_val = round(vals[labels.index(a)] / tot * 100.0, 1)
        return fmt_num(pct_val), {"rule": f"percentage share of {a}", "evidence": [{"label": l, "value": v} for l, v in zip(labels, vals)]}

    if kind == "series_max":
        if ctype != "grouped_bar":
            raise ChartError("Series comparison applies to grouped bar charts.")
        totals = [sum(sv) for sv in spec["series_values"]]
        top = max(totals)
        idx = [i for i, t in enumerate(totals) if t == top]
        if len(idx) != 1:
            raise ChartError("Ambiguous: series tie for the highest total.")
        return spec["series"][idx[0]], {
            "rule": "highest total across series",
            "evidence": [{"label": s, "value": t} for s, t in zip(spec["series"], totals)],
        }

    raise ChartError(f"Unknown question kind '{kind}'.")


def question_text(spec, q):
    k = q["kind"]
    ctype = spec.get("type", "line")
    sname, _ = _series_for_q(spec, q)
    x_low = spec["x_name"].lower()
    y_low = sname.lower()
    if k == "max_label":
        if ctype == "scatter":
            return f"Which point has the highest {y_low}?"
        if x_low == "month" and y_low == "orders" and ctype in ("line", "bar"):
            return "Which month had the most orders?"
        return f"Which {x_low} had the highest {y_low}?"
    if k == "min_label":
        if ctype == "scatter":
            return f"Which point has the lowest {y_low}?"
        return f"Which {x_low} had the lowest {y_low}?"
    if k == "abs_diff":
        return f"What is the absolute difference in {y_low} between {q['a']} and {q['b']}?"
    if k == "total":
        if ctype == "scatter":
            return f"What is the total {y_low} across all points?"
        return f"What is the total {y_low} across all {x_low}s?"
    if k == "trend":
        return f"Is {y_low} increasing or decreasing across {x_low}s?"
    if k == "share_pct":
        a = q.get("a") or spec["labels"][0]
        return f"What percentage of total {y_low} is {a}?"
    if k == "series_max":
        return f"Which series has the highest total {y_low}?"
    return f"What is the answer for {spec['title']}?"


def suggest_questions(spec):
    """Return a list of unambiguous candidate questions derived deterministically from spec."""
    out = []
    labels = spec["labels"]
    candidates = [{"kind": "max_label"}, {"kind": "min_label"}]
    if len(labels) >= 2:
        candidates.append({"kind": "abs_diff", "a": labels[0], "b": labels[-1]})
        if len(labels) >= 5:
            candidates.append({"kind": "abs_diff", "a": labels[2], "b": labels[-1]})
    candidates.append({"kind": "total"})
    candidates.append({"kind": "trend"})
    if spec.get("type") == "pie":
        candidates.append({"kind": "share_pct", "a": labels[0]})
    if spec.get("type") == "grouped_bar":
        candidates.append({"kind": "series_max"})
    seen_q = set()
    for qp in candidates:
        try:
            ans, _ = compute_answer(spec, qp)
            qt = question_text(spec, qp)
            if qt not in seen_q:
                seen_q.add(qt)
                out.append({"question": qt, "answer": ans, "qkind": qp["kind"], "qparams": qp})
        except ChartError:
            continue
    return out


def _nice_step(span):
    if span <= 0:
        return 2.0
    raw = span / 5.0
    e = 10 ** math.floor(math.log10(raw))
    for m in (1, 1.5, 2, 2.5, 5, 10):
        if raw <= m * e:
            return m * e
    return 10 * e


def _nice_bounds(vals):
    mn, mx = min(vals), max(vals)
    lo = min(0.0, mn * 1.12 if mn < 0 else 0.0)
    hi = max(0.0, mx * 1.15 if mx > 0 else 0.0)
    if lo == 0 and hi == 0:
        return 0.0, 10.0, 2.0
    step = _nice_step(hi - lo)
    ymin = math.floor(lo / step) * step if lo < 0 else 0.0
    ymax = math.ceil(hi / step) * step if hi > 0 else 0.0
    if ymax - ymin < step:
        ymax = ymin + step * 5
    # Snap to clean 5-6 grid steps
    n_steps = max(2, min(6, round((ymax - ymin) / step)))
    ymax = ymin + n_steps * step
    return ymin, ymax, step


def render(spec):
    """Render spec to PNG. Returns (png_bytes, layout)."""
    ctype = spec.get("type", "line")
    if ctype == "pie":
        return _render_pie(spec)
    if ctype == "scatter":
        return _render_scatter(spec)
    if ctype == "grouped_bar":
        return _render_grouped_bar(spec)
    return _render_line_or_bar(spec)


def _y_to_px(v, ymin, ymax):
    return PY1 - (PY1 - PY0) * (v - ymin) / (ymax - ymin)


def _draw_axes_grid(c, ymin, ymax, step, title, x_name, y_name):
    c.text(PX0, 34, title, INK, 3)
    steps = max(1, round((ymax - ymin) / step))
    for k in range(steps + 1):
        v = ymin + step * k
        y = _y_to_px(v, ymin, ymax)
        col = ZERO_LINE if abs(v) < 1e-9 and ymin < 0 else GRID
        thick = 2 if abs(v) < 1e-9 and ymin < 0 else 1
        c.line(PX0, y, PX1, y, col, thick)
        s = fmt_num(v)
        tw, _ = c.text_size(s, 2)
        c.text(max(8, PX0 - 12 - tw), round(y) - 8, s, MUTED, 2)
    c.line(PX0, PY1, PX1, PY1, MUTED, 2)
    c.line(PX0, PY0, PX0, PY1, MUTED, 2)
    c.text(PX0, PY1 + 56, x_name, MUTED, 2)
    c.text(14, PY0 - 40, y_name, MUTED, 2)


def _render_line_or_bar(spec):
    labels, vals = spec["labels"], spec["values"]
    n = len(labels)
    c = Canvas(W, H)
    ymin, ymax, step = _nice_bounds(vals)
    zero_y = _y_to_px(0.0, ymin, ymax)
    layout = {"type": spec["type"], "ymin": ymin, "ymax": ymax, "zero_y": zero_y, "plot": [PX0, PY0, PX1, PY1],
              "label_boxes": [], "points": []}
    _draw_axes_grid(c, ymin, ymax, step, spec["title"], spec["x_name"], spec["y_name"])

    slot = (PX1 - PX0) / n
    pts = []
    for i, (lab, v) in enumerate(zip(labels, vals)):
        cx = PX0 + slot * (i + 0.5)
        y = _y_to_px(v, ymin, ymax)
        pts.append((cx, y))
        tw, th = c.text_size(lab, 2)
        if tw > slot - 8:
            raise ChartError(f"Label '{lab}' would be clipped; shorten labels or use fewer points.")
        box = [round(cx - tw / 2), PY1 + 16, round(cx - tw / 2) + tw, PY1 + 16 + th]
        c.text(box[0], box[1], lab, INK, 2)
        layout["label_boxes"].append(box)

    if spec["type"] == "line":
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            c.line(x0, y0, x1, y1, LINE, 4)

    for i, ((cx, y), v) in enumerate(zip(pts, vals)):
        if spec["type"] == "line":
            c.circle(cx, y, 8, MARK)
            val_y = round(y) - 28 if v >= 0 else round(y) + 14
        else:
            bw = min(slot * 0.52, 90)
            if v >= 0:
                y_bot = round(zero_y) - 1
                y_top = min(round(y), y_bot - 1 if v == 0 else y_bot)
            else:
                y_top = round(zero_y) + 1
                y_bot = max(round(y), y_top)
            c.rect(round(cx - bw / 2), y_top, round(cx + bw / 2), y_bot, MARK)
            val_y = y_top - 24 if v >= 0 else y_bot + 8
        s = fmt_num(v)
        tw, _ = c.text_size(s, 2)
        c.text(round(cx - tw / 2), max(PY0 - 20, min(PY1 - 18, val_y)), s, INK, 2)
        layout["points"].append({"cx": cx, "y": y, "value": v})
    return c.to_png(), layout


def _render_grouped_bar(spec):
    labels = spec["labels"]
    series = spec["series"]
    svals = spec["series_values"]
    n, m = len(labels), len(series)
    all_v = [v for sv in svals for v in sv]
    ymin, ymax, step = _nice_bounds(all_v)
    zero_y = _y_to_px(0.0, ymin, ymax)
    c = Canvas(W, H)
    layout = {"type": "grouped_bar", "ymin": ymin, "ymax": ymax, "zero_y": zero_y, "plot": [PX0, PY0, PX1, PY1],
              "label_boxes": [], "bars": []}
    _draw_axes_grid(c, ymin, ymax, step, spec["title"], spec["x_name"], f"{m} series")

    # Legend at top-right
    lx = PX1 - sum(c.text_size(s, 2)[0] + 38 for s in series)
    lx = max(PX0, lx)
    for si, sname in enumerate(series):
        col = SERIES_COLORS[si % len(SERIES_COLORS)]
        c.rect(lx, 74, lx + 14, 88, col)
        c.text(lx + 20, 73, sname, INK, 2)
        lx += c.text_size(sname, 2)[0] + 38

    slot = (PX1 - PX0) / n
    group_w = slot * 0.76
    bw = max(10, (group_w - (m - 1) * 4) / m)
    for i, lab in enumerate(labels):
        gx = PX0 + slot * (i + 0.5) - group_w / 2
        tw, th = c.text_size(lab, 2)
        if tw > slot - 6:
            raise ChartError(f"Label '{lab}' would be clipped; shorten labels or use fewer points.")
        cx_lab = PX0 + slot * (i + 0.5)
        box = [round(cx_lab - tw / 2), PY1 + 16, round(cx_lab - tw / 2) + tw, PY1 + 16 + th]
        c.text(box[0], box[1], lab, INK, 2)
        layout["label_boxes"].append(box)
        for si in range(m):
            v = svals[si][i]
            col = SERIES_COLORS[si % len(SERIES_COLORS)]
            bx0 = round(gx + si * (bw + 4))
            bx1 = round(bx0 + bw)
            bcx = (bx0 + bx1) / 2
            y = _y_to_px(v, ymin, ymax)
            if v >= 0:
                y_bot = round(zero_y) - 1
                y_top = min(round(y), y_bot - 1 if v == 0 else y_bot)
            else:
                y_top = round(zero_y) + 1
                y_bot = max(round(y), y_top)
            c.rect(bx0, y_top, bx1, y_bot, col)
            s_txt = fmt_num(v)
            stw, _ = c.text_size(s_txt, 1)
            vy = y_top - 12 if v >= 0 else y_bot + 4
            c.text(round(bcx - stw / 2), max(PY0 - 14, min(PY1 - 10, vy)), s_txt, INK, 1)
            layout["bars"].append({"series_idx": si, "item_idx": i, "cx": bcx, "y": y, "value": v, "color": list(col)})
    return c.to_png(), layout


def _render_pie(spec):
    labels, vals = spec["labels"], spec["values"]
    if len(labels) > 6:
        raise ChartError("Pie charts support at most 6 slices for clean readability.")
    tot = sum(vals)
    if tot <= 0:
        raise ChartError("Pie chart values must sum to a positive number.")
    for lab, v in zip(labels, vals):
        if v / tot < 0.03:
            raise ChartError(f"Slice '{lab}' is too small ({v / tot * 100:.1f}%) to read reliably on a pie chart.")
    c = Canvas(W, H)
    c.text(80, 36, spec["title"], INK, 3)
    cx, cy, r = 340, 345, 195
    angle = 0.0
    slices = []
    label_boxes = []
    for i, (lab, v) in enumerate(zip(labels, vals)):
        col = SERIES_COLORS[i % len(SERIES_COLORS)]
        sweep = 360.0 * v / tot
        c.pie_slice(cx, cy, r, angle, angle + sweep, col)
        slices.append({"label": lab, "value": v, "frac": v / tot, "color": list(col), "start": angle, "end": angle + sweep})
        angle += sweep
        # Crisp right legend
        ly = 155 + i * 62
        c.rect(610, ly, 634, ly + 24, col)
        txt = f"{lab}: {fmt_num(v)} ({v / tot * 100:.1f}%)"
        tw, th = c.text_size(txt, 2)
        if 648 + tw >= W - 10:
            raise ChartError(f"Legend label '{lab}' would clip off canvas.")
        c.text(648, ly + 4, txt, INK, 2)
        label_boxes.append([648, ly + 4, 648 + tw, ly + 4 + th])
    layout = {"type": "pie", "cx": cx, "cy": cy, "r": r, "total": tot, "slices": slices, "label_boxes": label_boxes}
    return c.to_png(), layout


def _render_scatter(spec):
    labels = spec["labels"]
    xs, ys = spec["x_values"], spec["values"]
    xmin, xmax, xstep = _nice_bounds(xs)
    if min(xs) >= 0 and xmin == 0 and max(xs) > 0 and min(xs) > max(xs) * 0.25:
        # Keep 0 origin unless negative; nice bounds from 0 is clear and unambiguous
        pass
    ymin, ymax, ystep = _nice_bounds(ys)
    c = Canvas(W, H)
    _draw_axes_grid(c, ymin, ymax, ystep, spec["title"], spec["x_name"], spec["y_name"])

    # Vertical gridlines & x ticks
    xsteps = max(1, round((xmax - xmin) / xstep))
    for k in range(xsteps + 1):
        xv = xmin + xstep * k
        px = PX0 + (PX1 - PX0) * (xv - xmin) / (xmax - xmin)
        c.line(px, PY0, px, PY1, ZERO_LINE if abs(xv) < 1e-9 and xmin < 0 else GRID, 1)
        s = fmt_num(xv)
        tw, _ = c.text_size(s, 2)
        c.text(round(px - tw / 2), PY1 + 16, s, MUTED, 2)

    pts = []
    label_boxes = []
    for lab, xv, yv in zip(labels, xs, ys):
        px = PX0 + (PX1 - PX0) * (xv - xmin) / (xmax - xmin)
        py = _y_to_px(yv, ymin, ymax)
        for p in pts:
            if (px - p["cx"]) ** 2 + (py - p["cy"]) ** 2 < 24 * 24:
                raise ChartError(f"Scatter point '{lab}' overlaps another point; adjust scale or reduce points.")
        c.circle(px, py, 8, MARK)
        txt = f"{lab} ({fmt_num(xv)},{fmt_num(yv)})"
        tw, th = c.text_size(txt, 1)
        lx = max(PX0 + 4, min(PX1 - tw - 4, round(px - tw / 2)))
        ly = round(py) - 20 if py - 24 >= PY0 else round(py) + 12
        box = [lx, ly, lx + tw, ly + th]
        for ob in label_boxes:
            if not (box[2] < ob[0] or box[0] > ob[2] or box[3] < ob[1] or box[1] > ob[3]):
                ly = round(py) + 12
                box = [lx, ly, lx + tw, ly + th]
        c.text(box[0], box[1], txt, INK, 1)
        label_boxes.append(box)
        pts.append({"cx": px, "cy": py, "x": xv, "y": yv, "label": lab})
    layout = {"type": "scatter", "xmin": xmin, "xmax": xmax, "ymin": ymin, "ymax": ymax,
              "plot": [PX0, PY0, PX1, PY1], "points": pts, "label_boxes": label_boxes}
    return c.to_png(), layout


def _near(px, target, tol):
    if tol == 0:
        return px == bytes(target)
    return sum((a - b) ** 2 for a, b in zip(px, target)) <= tol * tol


def _check_labels(rows, w, h, labels, boxes):
    problems = []
    if len(boxes) != len(labels):
        problems.append("label count differs from data count")
        return problems
    for lab, b in zip(labels, boxes):
        if b[0] < 0 or b[2] >= w or b[1] < 0 or b[3] >= h:
            problems.append(f"label '{lab}' outside canvas")
            continue
        ink = sum(1 for y in range(b[1], b[3] + 1) for x in range(b[0], b[2] + 1)
                  if sum(rows[y][x * 3:x * 3 + 3]) < 700)
        if ink < 4:
            problems.append(f"label '{lab}' not visible")
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            if not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1]):
                problems.append("labels overlap")
                return problems
    return problems


def _recover_vertical_value(rows, cx, col, ymin, ymax, zero_y, is_line, tol):
    cx = int(cx)
    ys = []
    for y in range(PY0 - 14, PY1 + 14):
        if not (0 <= y < H):
            continue
        r = rows[y]
        if sum(1 for x in range(cx - 3, cx + 4) if 0 <= x < W and _near(r[x * 3:x * 3 + 3], col, tol)) >= 4:
            ys.append(y)
    if not ys:
        return None
    if is_line:
        centre = (ys[0] + ys[-1]) / 2.0
    else:
        top, bot = ys[0], ys[-1]
        if abs(top - zero_y) >= abs(bot - zero_y):
            centre = top
        else:
            centre = bot
    return ymin + (PY1 - centre) / (PY1 - PY0) * (ymax - ymin)


def validate_render(spec, png, layout, tol=0):
    """Independent checks on the rendered PNG across all 5 chart types."""
    w, h, rows = decode_png(png)
    problems = []
    if (w, h) != (W, H):
        problems.append(f"unexpected size {w}x{h}")
    ctype = spec.get("type", "line")
    problems.extend(_check_labels(rows, w, h, spec["labels"], layout.get("label_boxes", [])))

    if ctype in ("line", "bar"):
        ymin, ymax = layout.get("ymin", 0.0), layout["ymax"]
        zero_y = layout.get("zero_y", PY1)
        recovered = []
        for i, p in enumerate(layout["points"]):
            v = _recover_vertical_value(rows, p["cx"], MARK, ymin, ymax, zero_y, ctype == "line", tol)
            if v is None:
                problems.append(f"no data mark found for '{spec['labels'][i]}'")
                recovered.append(None)
                continue
            recovered.append(round(v, 3))
            if abs(v - spec["values"][i]) > max(0.02 * (ymax - ymin), 0.5):
                problems.append(f"rendered value for '{spec['labels'][i]}' reads {v:.1f}, expected {spec['values'][i]}")
        return {"ok": not problems, "problems": problems, "recovered": recovered}

    if ctype == "grouped_bar":
        ymin, ymax, zero_y = layout["ymin"], layout["ymax"], layout["zero_y"]
        m = len(spec["series"])
        n = len(spec["labels"])
        rec_series = [[None] * n for _ in range(m)]
        for b in layout["bars"]:
            si, ii = b["series_idx"], b["item_idx"]
            col = tuple(b["color"])
            v = _recover_vertical_value(rows, b["cx"], col, ymin, ymax, zero_y, False, tol)
            if v is None:
                problems.append(f"no bar found for '{spec['series'][si]}' / '{spec['labels'][ii]}'")
                continue
            rec_series[si][ii] = round(v, 3)
            if abs(v - spec["series_values"][si][ii]) > max(0.025 * (ymax - ymin), 0.6):
                problems.append(f"bar value mismatch at {spec['labels'][ii]} ({v:.1f} vs {spec['series_values'][si][ii]})")
        return {"ok": not problems, "problems": problems, "recovered": rec_series[0], "recovered_series": rec_series}

    if ctype == "pie":
        cx, cy, r, tot = layout["cx"], layout["cy"], layout["r"], layout["total"]
        counts = [0] * len(layout["slices"])
        colors = [bytes(s["color"]) for s in layout["slices"]]
        rr = r * r
        total_px = 0
        for y in range(cy - r, cy + r + 1, 2):
            row = rows[y]
            for x in range(cx - r, cx + r + 1, 2):
                if (x - cx) ** 2 + (y - cy) ** 2 <= rr:
                    px = row[x * 3:x * 3 + 3]
                    for idx, col in enumerate(colors):
                        if tol == 0 and px == col:
                            counts[idx] += 1
                            total_px += 1
                            break
                        if tol > 0 and _near(px, layout["slices"][idx]["color"], tol):
                            counts[idx] += 1
                            total_px += 1
                            break
        recovered = []
        if total_px < 100:
            problems.append("pie chart is not visible in pixels")
            recovered = [None] * len(spec["values"])
        else:
            for idx, (s, cnt) in enumerate(zip(layout["slices"], counts)):
                if cnt == 0:
                    problems.append(f"slice '{s['label']}' has zero visible pixels")
                    recovered.append(None)
                    continue
                v_rec = round((cnt / total_px) * tot, 3)
                recovered.append(v_rec)
                if abs(cnt / total_px - s["frac"]) > 0.03:
                    problems.append(f"slice '{s['label']}' area {cnt / total_px * 100:.1f}% differs from {s['frac'] * 100:.1f}%")
        return {"ok": not problems, "problems": problems, "recovered": recovered}

    # scatter
    xmin, xmax, ymin, ymax = layout["xmin"], layout["xmax"], layout["ymin"], layout["ymax"]
    recovered = []
    for p in layout["points"]:
        cx0, cy0 = round(p["cx"]), round(p["cy"])
        xs_hit, ys_hit = [], []
        for y in range(max(0, cy0 - 10), min(H, cy0 + 11)):
            row = rows[y]
            for x in range(max(0, cx0 - 10), min(W, cx0 + 11)):
                if _near(row[x * 3:x * 3 + 3], MARK, tol):
                    xs_hit.append(x)
                    ys_hit.append(y)
        if len(xs_hit) < 12:
            problems.append(f"scatter marker missing for '{p['label']}'")
            recovered.append(None)
            continue
        mx = sum(xs_hit) / len(xs_hit)
        my = sum(ys_hit) / len(ys_hit)
        yv = ymin + (PY1 - my) / (PY1 - PY0) * (ymax - ymin)
        xv = xmin + (mx - PX0) / (PX1 - PX0) * (xmax - xmin)
        recovered.append(round(yv, 3))
        if abs(yv - p["y"]) > max(0.03 * (ymax - ymin), 0.6) or abs(xv - p["x"]) > max(0.03 * (xmax - xmin), 0.6):
            problems.append(f"scatter point '{p['label']}' position mismatch")
    return {"ok": not problems, "problems": problems, "recovered": recovered}


def recompute_from_pixels(spec, recovered, q, recovered_series=None):
    """Answer recomputed from values read off the picture (independent of generator data)."""
    ctype = spec.get("type", "line")
    if ctype == "grouped_bar":
        if not recovered_series or any(any(v is None for v in sv) for sv in recovered_series):
            return None
        ints = all(float(v) == int(v) for sv in spec["series_values"] for v in sv)
        shadow = dict(spec, series_values=[[round(v) if ints else v for v in sv] for sv in recovered_series])
        shadow["values"] = shadow["series_values"][0]
        try:
            return compute_answer(shadow, q)[0]
        except ChartError:
            return None
    if any(v is None for v in recovered):
        return None
    ints = all(float(v) == int(v) for v in spec["values"])
    shadow = dict(spec, values=[round(v) if ints else v for v in recovered])
    try:
        return compute_answer(shadow, q)[0]
    except ChartError:
        return None


def generate_random_csv(chart_type="line", seed=None):
    """Generate clean, non-tied random CSV data + mapping suitable for any of the 5 chart types."""
    rng = random.Random(seed)
    labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][:rng.randint(4, 6)]
    if chart_type == "grouped_bar":
        s1 = rng.sample(range(15, 95), len(labels))
        s2 = rng.sample(range(15, 95), len(labels))
        csv_text = "Day,Web,Mobile\n" + "\n".join(f"{l},{a},{b}" for l, a, b in zip(labels, s1, s2))
        return {"csv": csv_text, "label_col": "Day", "value_col": "Web", "value_cols": ["Web", "Mobile"],
                "chart_type": "grouped_bar", "qkind": "max_label"}
    if chart_type == "scatter":
        xs = sorted(rng.sample(range(10, 90, 8), len(labels)))
        ys = rng.sample(range(20, 95, 5), len(labels))
        csv_text = "Item,Hours,Score\n" + "\n".join(f"{l},{x},{y}" for l, x, y in zip(labels, xs, ys))
        return {"csv": csv_text, "label_col": "Hours", "value_col": "Score", "point_label_col": "Item",
                "chart_type": "scatter", "qkind": "max_label"}
    if chart_type == "pie":
        cats = ["Alpha", "Beta", "Gamma", "Delta"][:rng.randint(3, 4)]
        vals = rng.sample(range(15, 65), len(cats))
        csv_text = "Segment,Share\n" + "\n".join(f"{l},{v}" for l, v in zip(cats, vals))
        return {"csv": csv_text, "label_col": "Segment", "value_col": "Share", "chart_type": "pie", "qkind": "max_label"}
    vals = rng.sample(range(15, 110), len(labels))
    csv_text = "Day,Sales\n" + "\n".join(f"{l},{v}" for l, v in zip(labels, vals))
    return {"csv": csv_text, "label_col": "Day", "value_col": "Sales", "chart_type": chart_type, "qkind": "max_label"}

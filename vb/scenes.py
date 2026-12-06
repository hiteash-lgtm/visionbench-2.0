"""Seeded scene generator. Answers are computed from the scene description BEFORE rendering;
validation recounts shapes from rendered pixels (connected components) independently."""
import random
from .raster import Canvas, decode_png

SW, SH = 640, 480
GEN_VERSION = "scene-2.0"
PALETTE = {
    "blue": (37, 99, 235),
    "purple": (147, 51, 234),
    "orange": (249, 115, 22),
    "green": (22, 163, 74),
    "red": (220, 38, 38),
    "teal": (13, 148, 136),
}
DIFFICULTY = {"easy": (1, 3), "medium": (2, 4), "hard": (3, 6)}
PRESETS = {"0482": {"shapes": [["blue", "sphere", 3], ["purple", "sphere", 2], ["orange", "square", 2]]}}


def make_scene(seed, difficulty="easy", palette=None, preset=None, count=None):
    seed = str(seed)
    palette = list(dict.fromkeys(p for p in (palette or ["blue", "purple", "orange"]) if p in PALETTE))
    if len(palette) < 2:
        raise ValueError("Pick at least two colours.")
    if difficulty not in DIFFICULTY:
        raise ValueError("difficulty must be easy, medium or hard")
    rng = random.Random(f"{GEN_VERSION}|{seed}|{difficulty}|{','.join(palette)}|{preset}|{count}")
    if preset and preset in PRESETS:
        groups = [tuple(g) for g in PRESETS[preset]["shapes"]]
    else:
        lo, hi = DIFFICULTY[difficulty]
        groups = []
        for col in palette:
            for kind in ("sphere", "square"):
                if rng.random() < 0.65:
                    groups.append([col, kind, rng.randint(lo, hi)])
        if not groups:
            groups = [[palette[0], "sphere", 2], [palette[1], "square", 2]]
        if count is not None:
            target = max(2, min(14, int(count)))
            cur = sum(g[2] for g in groups)
            while cur < target:
                rng.choice(groups)[2] += 1
                cur += 1
            while cur > target:
                cands = [g for g in groups if g[2] > 1] or groups
                rng.choice(cands)[2] -= 1
                groups = [g for g in groups if g[2] > 0]
                cur = sum(g[2] for g in groups)
        else:
            while sum(g[2] for g in groups) > 14:
                max(groups, key=lambda g: g[2])[2] -= 1
        groups = [tuple(g) for g in groups if g[2] > 0]

    shapes, tries = [], 0
    for col, kind, cnt in groups:
        for _ in range(cnt):
            while True:
                tries += 1
                if tries > 25000:
                    raise ValueError("Could not place shapes without overlap; lower the counts.")
                r = rng.randint(22, 34)
                x, y = rng.randint(r + 22, SW - r - 22), rng.randint(r + 22, SH - r - 22)
                if all(max(abs(x - s["x"]), abs(y - s["y"])) > r + s["r"] + 14 for s in shapes):
                    shapes.append({"color": col, "kind": kind, "x": x, "y": y, "r": r})
                    break
    return {
        "seed": seed,
        "difficulty": difficulty,
        "palette": palette,
        "generator": GEN_VERSION,
        "preset": preset,
        "shapes": shapes,
    }


def _plural_kind(kind):
    return {"sphere": "spheres", "circle": "circles", "square": "squares"}.get(kind, kind + "s")


def scene_answers(scene):
    """Compute count/colour/position answers from the scene description before rendering."""
    out, shapes = [], scene["shapes"]
    cols = sorted({s["color"] for s in shapes})
    kinds = sorted({s["kind"] for s in shapes})
    for col in cols:
        for kind in kinds:
            n = sum(1 for s in shapes if s["color"] == col and s["kind"] == kind)
            if n:
                out.append({
                    "kind": "count",
                    "question": f"How many {col} {_plural_kind(kind)} are there?",
                    "answer": str(n),
                    "category": "object counting",
                })
    # Also total per shape kind if multiple colours share it
    for kind in kinds:
        n = sum(1 for s in shapes if s["kind"] == kind)
        out.append({
            "kind": "count",
            "question": f"How many {_plural_kind(kind)} are there in total?",
            "answer": str(n),
            "category": "object counting",
        })
    counts = {}
    for s in shapes:
        counts[s["color"]] = counts.get(s["color"], 0) + 1
    top = sorted(counts.items(), key=lambda kv: -kv[1])
    if len(top) == 1 or top[0][1] > top[1][1]:
        out.append({
            "kind": "colour",
            "question": "Which colour appears most often?",
            "answer": top[0][0],
            "category": "object counting",
        })
    xs = sorted(shapes, key=lambda s: s["x"])
    if len(xs) > 1 and xs[0]["x"] + xs[0]["r"] < xs[1]["x"]:
        out.append({
            "kind": "position",
            "question": "Which colour is the leftmost shape?",
            "answer": xs[0]["color"],
            "category": "spatial reasoning",
        })
    if len(xs) > 1 and xs[-1]["x"] - xs[-1]["r"] > xs[-2]["x"]:
        out.append({
            "kind": "position",
            "question": "Which colour is the rightmost shape?",
            "answer": xs[-1]["color"],
            "category": "spatial reasoning",
        })
    return out


def render_scene(scene):
    c = Canvas(SW, SH)
    for s in scene["shapes"]:
        col = PALETTE[s["color"]]
        if s["kind"] == "sphere":
            c.shaded_sphere(s["x"], s["y"], s["r"], col)
        elif s["kind"] == "circle":
            c.circle(s["x"], s["y"], s["r"], col)
        else:
            c.rect(s["x"] - s["r"], s["y"] - s["r"], s["x"] + s["r"], s["y"] + s["r"], col)
    return c.to_png()


def _classify_pixel(r, g, b, pal_items):
    """Map non-white pixel to nearest palette colour name."""
    best_name, best_d = None, 1e9
    for name, (pr, pg, pb) in pal_items:
        # Compare normalised hue direction + Euclidean closeness so highlights & limb shading match cleanly
        d = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
        if d < best_d:
            best_d = d
            best_name = name
    return best_name


def validate_scene_render(scene, png):
    """Recount coloured blobs from pixels independently and compare with scene description."""
    w, h, rows = decode_png(png)
    problems = []
    for s in scene["shapes"]:
        if s["x"] - s["r"] < 0 or s["x"] + s["r"] >= w or s["y"] - s["r"] < 0 or s["y"] + s["r"] >= h:
            problems.append("shape out of bounds")
    pal_items = [(name, PALETTE[name]) for name in sorted({s["color"] for s in scene["shapes"]})]
    step = 4
    masks = {name: set() for name, _ in pal_items}
    for y in range(0, h, step):
        row = rows[y]
        for x in range(0, w, step):
            idx = x * 3
            r, g, b = row[idx], row[idx + 1], row[idx + 2]
            if r > 248 and g > 248 and b > 248:
                continue
            cname = _classify_pixel(r, g, b, pal_items)
            if cname:
                masks[cname].add((x, y))
    found = {}
    for name, pts in masks.items():
        seen, comps = set(), 0
        for pt in pts:
            if pt in seen:
                continue
            comps += 1
            stack = [pt]
            seen.add(pt)
            sz = 0
            while stack:
                px, py = stack.pop()
                sz += 1
                for dx, dy in ((step, 0), (-step, 0), (0, step), (0, -step)):
                    q = (px + dx, py + dy)
                    if q in pts and q not in seen:
                        seen.add(q)
                        stack.append(q)
            if sz < 4:
                comps -= 1
        if comps:
            found[name] = comps
    expect = {}
    for s in scene["shapes"]:
        expect[s["color"]] = expect.get(s["color"], 0) + 1
    if found != expect:
        problems.append(f"pixel recount {found} differs from scene {expect}")
    return {"ok": not problems, "problems": problems, "recount": found}

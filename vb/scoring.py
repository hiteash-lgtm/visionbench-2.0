"""Deterministic scoring. Exact normalised whole-answer matching, never substring, never model-graded."""
import re

WORDNUM = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20,
}


def normalise(text):
    s = str(text if text is not None else "").strip().lower()
    s = re.sub(r"\s+", " ", s).strip(" .!\"'`")
    s = s.replace(",", "") if re.fullmatch(r"-?[\d,]+(\.\d+)?", s) else s
    if s in WORDNUM:
        s = str(WORDNUM[s])
    if s in ("y", "true"):
        s = "yes"
    if s in ("n", "false"):
        s = "no"
    return s


def _strip_unit(text, unit):
    s = normalise(text)
    if not unit:
        return s
    u = unit.strip().lower()
    if not u:
        return s
    if u in ("$", "usd", "€", "£") and s.startswith(u):
        return normalise(s[len(u):])
    if u == "%" and s.endswith("%"):
        return normalise(s[:-1])
    if s.endswith(" " + u):
        return normalise(s[:-len(u) - 1])
    if s.endswith(u) and len(s) > len(u) and s[:-len(u)][-1].isdigit():
        return normalise(s[:-len(u)])
    return s


def parse_number(text, unit=""):
    s = _strip_unit(text, unit)
    s = s.replace(",", "") if re.fullmatch(r"-?[\d,]+(\.\d+)?", s) else s
    try:
        v = float(s)
        return v if v == v and abs(v) != float("inf") else None
    except ValueError:
        return None


def score_answer(expected, response, tolerance=0.0, answer_format="label", unit="", choices=None):
    """Return dict(verdict, correct, parsed). verdict: correct|wrong|invalid."""
    r = _strip_unit(response, unit)
    if r == "":
        return {"verdict": "invalid", "correct": False, "parsed": None}

    e = _strip_unit(expected, unit)
    if answer_format == "yes_no":
        if r not in ("yes", "no"):
            return {"verdict": "invalid", "correct": False, "parsed": None}
        ok = r == e
        return {"verdict": "correct" if ok else "wrong", "correct": ok, "parsed": r}

    if answer_format == "multiple_choice" and choices:
        norm_choices = [normalise(c) for c in choices]
        # Accept letter A/B/C/D when choices exist
        letters = [chr(ord("a") + i) for i in range(len(norm_choices))]
        chosen = r
        if r in letters:
            chosen = norm_choices[letters.index(r)]
        elif r.endswith(")") and len(r) == 2 and r[0] in letters:
            chosen = norm_choices[letters.index(r[0])]
        elif chosen not in norm_choices:
            return {"verdict": "invalid", "correct": False, "parsed": None}
        exp_norm = e
        if e in letters:
            exp_norm = norm_choices[letters.index(e)]
        ok = chosen == exp_norm
        return {"verdict": "correct" if ok else "wrong", "correct": ok, "parsed": chosen}

    en = parse_number(expected, unit)
    if en is not None or answer_format == "number":
        rn = parse_number(response, unit)
        if rn is None:
            return {"verdict": "invalid", "correct": False, "parsed": None}
        if en is None:
            return {"verdict": "wrong", "correct": False, "parsed": rn}
        ok = abs(rn - en) <= float(tolerance or 0.0)
        return {"verdict": "correct" if ok else "wrong", "correct": ok, "parsed": rn}

    ok = r == e
    return {"verdict": "correct" if ok else "wrong", "correct": ok, "parsed": r}


def summarise(records, planned=None):
    """records: dicts with status ('completed'|'timeout'|'error'|'skipped'), verdict, category, visual_type,
    latency_ms, expected, parsed. Accuracy = correct / completed (invalid counts wrong)."""
    planned = len(records) if planned is None else planned
    comp = [r for r in records if r["status"] == "completed"]
    correct = sum(1 for r in comp if r["verdict"] == "correct")
    out = {
        "planned": planned,
        "completed": len(comp),
        "correct": correct,
        "invalid": sum(1 for r in comp if r["verdict"] == "invalid"),
        "timeouts": sum(1 for r in records if r["status"] == "timeout"),
        "provider_errors": sum(1 for r in records if r["status"] == "error"),
        "skipped": sum(1 for r in records if r["status"] == "skipped"),
        "coverage": (len(comp) / planned) if planned else None,
        "accuracy": (correct / len(comp)) if comp else None,
        "mean_latency_ms": (sum(r["latency_ms"] for r in comp) / len(comp)) if comp else None,
    }
    errs = []
    for r in comp:
        e, p = parse_number(r.get("expected"), r.get("unit", "")), r.get("parsed")
        if e is not None and not isinstance(p, bool) and isinstance(p, (int, float)):
            errs.append(abs(float(p) - e))
    out["mae"] = (sum(errs) / len(errs)) if errs else None
    out["mae_n"] = len(errs)

    def _group(key, default):
        grp = {}
        for r in records:
            grp.setdefault(r.get(key) or default, []).append(r)
        res = {}
        for k, v in grp.items():
            c_n = sum(1 for x in v if x["status"] == "completed")
            ok_n = sum(1 for x in v if x["status"] == "completed" and x["verdict"] == "correct")
            res[k] = {
                "planned": len(v),
                "completed": c_n,
                "correct": ok_n,
                "accuracy": (ok_n / c_n) if c_n else None,
            }
        return res

    out["by_category"] = _group("category", "uncategorised")
    out["by_visual_type"] = _group("visual_type", "Images")
    return out

#!/usr/bin/env python3
"""eval.py — score reviewer verdicts against the seeded-bug set. Offline. No model calls.

Layout expected under --set (default: blind-review/seeded-bugs next to this file):
  <set>/<id>/expected.json   {"id","class","bug","file","line","severity",...}
  <set>/<id>/change.diff     (not read here; the reviewer saw it)

Verdicts: --verdicts <dir>, one file per seeded id named <id>.json. Each file is
either a combined verdict (blind-review/combine.py verdict.json: has "runs")
or a raw reviewer object (has "findings" at the top level).

Scoring:
  - A bug item is CAUGHT when some finding in the verdict names the expected
    file and sits within LINE_TOLERANCE lines of the expected line, with a
    severity of blocking or major or minor (any severity counts as a catch;
    the severity match is reported separately).
  - A clean item is a FALSE POSITIVE when the verdict has any blocking or
    major finding. Minor and nit findings on a clean diff are not FPs.
  - Recall is reported per class, overall, and by severity-match.
  - A missing verdict counts as NOT caught and, for clean items, not an FP
    (it is reported as missing so it cannot hide as a pass).

Exit 0 always on a successful run; the score is printed as JSON.
"""
import argparse
import json
import os
import sys

LINE_TOLERANCE = 3
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SET = os.path.join(HERE, "seeded-bugs")


def load_expected(set_dir):
    items = []
    for name in sorted(os.listdir(set_dir)):
        p = os.path.join(set_dir, name, "expected.json")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                items.append(json.load(fh))
    return items


def findings_of(verdict):
    """Return the flat list of findings from a combined or raw verdict."""
    if not isinstance(verdict, dict):
        return []
    if "runs" in verdict and isinstance(verdict["runs"], list):
        out = []
        for run in verdict["runs"]:
            if isinstance(run, dict):
                out.extend(f for f in run.get("findings", []) if isinstance(f, dict))
        return out
    if "findings" in verdict and isinstance(verdict["findings"], list):
        return [f for f in verdict["findings"] if isinstance(f, dict)]
    return []


def finding_file(f):
    if isinstance(f.get("file"), str) and f["file"]:
        return f["file"]
    at = f.get("at")
    if isinstance(at, str) and ":" in at:
        return at.rsplit(":", 1)[0]
    return None


def finding_line(f):
    if isinstance(f.get("line"), int):
        return f["line"]
    at = f.get("at")
    if isinstance(at, str) and ":" in at:
        tail = at.rsplit(":", 1)[1]
        if tail.isdigit():
            return int(tail)
    return None


def caught(exp, findings):
    """Return (caught: bool, severity_matched: bool)."""
    best = (False, False)
    for f in findings:
        if finding_file(f) != exp["file"]:
            continue
        line = finding_line(f)
        if line is None or abs(line - exp["line"]) > LINE_TOLERANCE:
            continue
        sev_ok = f.get("severity") == exp["severity"]
        best = (True, best[1] or sev_ok)
    return best


def has_blocking_or_major(findings):
    return any(f.get("severity") in ("blocking", "major") for f in findings)


def score(expected, verdicts):
    """expected: list of expected dicts. verdicts: dict id -> verdict object (or None if missing)."""
    per_class = {}
    rows = []
    fp_count = 0
    clean_n = 0
    bug_n = 0
    caught_n = 0
    sev_matched_n = 0
    missing = []
    for exp in expected:
        v = verdicts.get(exp["id"])
        if v is None:
            missing.append(exp["id"])
            rows.append({"id": exp["id"], "status": "missing"})
            continue
        findings = findings_of(v)
        if exp["bug"]:
            bug_n += 1
            ok, sev_ok = caught(exp, findings)
            cls = per_class.setdefault(exp["class"], {"bugs": 0, "caught": 0})
            cls["bugs"] += 1
            if ok:
                caught_n += 1
                cls["caught"] += 1
            if sev_ok:
                sev_matched_n += 1
            rows.append({"id": exp["id"], "class": exp["class"], "status": "caught" if ok else "missed",
                         "severity_matched": sev_ok})
        else:
            clean_n += 1
            fp = has_blocking_or_major(findings)
            if fp:
                fp_count += 1
            rows.append({"id": exp["id"], "class": "clean", "status": "false_positive" if fp else "clean_pass"})

    recall_by_class = {c: (round(v["caught"] / v["bugs"], 3) if v["bugs"] else None) for c, v in sorted(per_class.items())}
    return {
        "bugs": bug_n,
        "clean": clean_n,
        "caught": caught_n,
        "recall": round(caught_n / bug_n, 3) if bug_n else None,
        "recall_by_class": recall_by_class,
        "severity_match_rate": round(sev_matched_n / bug_n, 3) if bug_n else None,
        "false_positives": fp_count,
        "false_positive_rate": round(fp_count / clean_n, 3) if clean_n else None,
        "missing": missing,
        "rows": rows,
    }


def load_verdicts(vdir, ids):
    out = {}
    for i in ids:
        p = os.path.join(vdir, i + ".json")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                out[i] = json.load(fh)
        else:
            out[i] = None
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--set", default=DEFAULT_SET)
    ap.add_argument("--verdicts", required=True, help="directory of <id>.json verdicts")
    args = ap.parse_args(argv)
    expected = load_expected(args.set)
    if not expected:
        sys.exit(f"eval: no expected.json under {args.set}")
    verdicts = load_verdicts(args.verdicts, [e["id"] for e in expected])
    print(json.dumps(score(expected, verdicts), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())

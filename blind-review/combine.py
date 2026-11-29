#!/usr/bin/env python3
"""combine.py — combine up to two reviewer runs into one advisory verdict.

Pure: no network, no model call. Reads <dir>/run1.result.json and
<dir>/run2.result.json (either may be empty = unparseable), writes:

  <dir>/verdict.json      combined verdict (advisory), sanitized
  <dir>/ledger-line.json  one line matching blind-review/ledger.schema.json
  <dir>/comment.md        PR comment body

Combine rule (advisory, recorded not enforced):
  - combined = "unavailable" when no run parsed to a verdict object
  - combined = "request_changes" when any parsed run is request_changes or
    has any blocking/major finding
  - combined = "approve" only when every run parsed and approved with no
    blocking/major finding (a single parsed run counts only if the other is
    missing AND it approved; a half-unavailable panel never reads as approve)
  - escalate_to_opus = True when the two runs disagree on verdict, or either
    run sets escalate_to_opus (advisory; recorded only)
"""
import argparse
import datetime as dt
import json
import os
import re
import sys

SEVERITIES = ("blocking", "major", "minor", "nit")
SEVERITY_SYNONYMS = {
    "critical": "blocking",
    "blocker": "blocking",
    "high": "major",
    "medium": "minor",
    "low": "nit",
    "suggestion": "nit",
}
SHA40 = re.compile(r"^[0-9a-f]{40}$")
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def normalise_severity(value):
    """Map a reviewer severity to the canonical set, failing CLOSED.

    Case and whitespace are normalised, and common synonyms map to their
    canonical level (critical -> blocking, high -> major). Anything
    unrecognised maps to blocking, so an odd label can never read as a
    minor finding and let a run combine to approve.
    """
    v = str(value or "").strip().lower()
    if v in SEVERITIES:
        return v
    return SEVERITY_SYNONYMS.get(v, "blocking")


def parse_run(path):
    """Return the parsed reviewer object, or None if missing/unparseable."""
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read().strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict) or obj.get("verdict") not in (
        "approve", "request_changes", "comment", "unverifiable"
    ):
        return None
    findings = obj.get("findings")
    if not isinstance(findings, list):
        # A non-list findings field means the reviewer did not produce a
        # usable judgement. Treat the run as unparseable (fail closed) rather
        # than silently reading it as zero findings.
        return None
    clean = []
    for f in findings:
        if not isinstance(f, dict):
            return None
        sev = normalise_severity(f.get("severity"))
        clean.append(
            {
                "severity": sev,
                "file": str(f.get("file", ""))[:300],
                "line": f.get("line") if isinstance(f.get("line"), int) else 0,
                "issue": str(f.get("issue", ""))[:500],
                "scenario": str(f.get("scenario", ""))[:500],
            }
        )
    obj["findings"] = clean
    return obj


def blocking_or_major(obj):
    return sum(1 for f in obj["findings"] if f["severity"] in ("blocking", "major"))


def combine(runs):
    """runs: list of (run_no, parsed_or_None). Returns combined verdict str."""
    parsed = [o for _, o in runs if o is not None]
    if not parsed:
        return "unavailable"
    if any(o["verdict"] == "request_changes" or blocking_or_major(o) for o in parsed):
        return "request_changes"
    if len(parsed) == len(runs) and all(o["verdict"] == "approve" for o in parsed):
        return "approve"
    return "unavailable"


def escalate(runs):
    parsed = [o for _, o in runs if o is not None]
    if any(o.get("escalate_to_opus") is True for o in parsed):
        return True
    verdicts = {o["verdict"] for o in parsed}
    if len(parsed) == 2 and len(verdicts) > 1:
        return True
    return False


def summarize(combined, runs):
    parsed = [o for _, o in runs if o is not None]
    if combined == "unavailable":
        return "Reviewer unavailable: no run produced a parseable verdict. Advisory only; nothing blocked."
    parts = []
    for run_no, o in runs:
        if o is None:
            parts.append(f"run {run_no}: unparseable")
        else:
            parts.append(f"run {run_no}: {o['verdict']} ({blocking_or_major(o)} blocking/major)")
    head = f"Combined advisory verdict: {combined}. " + "; ".join(parts) + "."
    if parsed:
        head += " " + str(parsed[0].get("summary", ""))[:800]
    return head


def sev_counts(runs):
    counts = {s: 0 for s in SEVERITIES}
    for _, o in runs:
        if o is None:
            continue
        for f in o["findings"]:
            counts[f["severity"]] += 1
    return counts


def build_comment(combined, runs, summary, repo, pr, head):
    lines = [
        f"### blind-review (advisory) — `{combined}` (head `{head[:7]}`)",
        "",
        summary,
        "",
    ]
    for run_no, o in runs:
        if o is None:
            continue
        lines.append(f"**Run {run_no} findings ({len(o['findings'])}):**")
        if not o["findings"]:
            lines.append("- _none_")
        for f in o["findings"]:
            lines.append(f"- [{f['severity']}] **{f['file']}:{f['line']}** — {f['issue']}")
            if f["scenario"]:
                lines.append(f"  - Scenario: {f['scenario']}")
        lines.append("")
    lines += [
        "---",
        "*Advisory only. This comment and its check-run never block a merge. "
        "The binding gate is a later step and is not active.*",
    ]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", required=True, type=int)
    ap.add_argument("--head", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--available", default="false")
    ap.add_argument("--canary", default="not_run")
    args = ap.parse_args(argv)

    if not REPO.match(args.repo):
        sys.exit("combine: bad repo")
    if not SHA40.match(args.head) or not SHA40.match(args.base):
        sys.exit("combine: head/base must be 40-hex SHAs")

    runs = [
        (1, parse_run(os.path.join(args.dir, "run1.result.json"))),
        (2, parse_run(os.path.join(args.dir, "run2.result.json"))),
    ]
    combined = combine(runs)
    esc = escalate(runs)
    summary = summarize(combined, runs)
    counts = sev_counts(runs)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    verdict = {
        "combined": combined,
        "summary": summary,
        "availability": {"credentials": args.available, "canary": args.canary},
        "escalate_to_opus": esc,
        "runs": [
            {
                "run": n,
                "verdict": (o["verdict"] if o else "unparseable"),
                "blocking_or_major": (blocking_or_major(o) if o else 0),
                "findings": (o["findings"] if o else []),
            }
            for n, o in runs
        ],
    }
    with open(os.path.join(args.dir, "verdict.json"), "w", encoding="utf-8") as fh:
        json.dump(verdict, fh, indent=2)
        fh.write("\n")

    ledger = {
        "schema_version": 1,
        "repo": args.repo,
        "pr": args.pr,
        "head_sha": args.head,
        "base_sha": args.base,
        "run_id": args.run_id,
        "timestamp": now,
        "mode": "advisory",
        "reviewers": [
            {
                "run": n,
                "model": args.model,
                "verdict": (o["verdict"] if o else ("not_run" if args.available != "true" else "unparseable")),
                **({"blocking_or_major": blocking_or_major(o)} if o else {}),
            }
            for n, o in runs
        ],
        "combined": combined,
        "findings_by_severity": counts,
        "escalate_to_opus": esc,
        "seeded_bug_id": None,
    }
    with open(os.path.join(args.dir, "ledger-line.json"), "w", encoding="utf-8") as fh:
        fh.write(json.dumps(ledger, sort_keys=True) + "\n")

    with open(os.path.join(args.dir, "comment.md"), "w", encoding="utf-8") as fh:
        fh.write(build_comment(combined, runs, summary, args.repo, args.pr, args.head))
    print(combined)
    return 0


if __name__ == "__main__":
    sys.exit(main())

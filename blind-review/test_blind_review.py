"""Unit tests for blind-review eval.py and combine.py. Offline; no model calls.

Run: python3 -m unittest discover -s blind-review -p 'test_*.py' -v
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import combine  # noqa: E402
import eval as ev  # noqa: E402

SET = os.path.join(HERE, "seeded-bugs")
SHA_A = "a" * 40
SHA_B = "b" * 40


def exp(id_, bug=True, file="f.py", line=10, sev="major", cls="off-by-one"):
    return {"id": id_, "class": cls if bug else "clean", "bug": bug,
            "file": file if bug else None, "line": line if bug else None,
            "severity": sev if bug else None}


def finding(file, line, sev="major"):
    return {"severity": sev, "file": file, "line": line, "issue": "x", "scenario": "y"}


class ScoreTests(unittest.TestCase):
    def test_caught_within_tolerance(self):
        e = [exp("a", line=10)]
        v = {"a": {"findings": [finding("f.py", 12)]}}
        s = ev.score(e, v)
        self.assertEqual(s["caught"], 1)
        self.assertEqual(s["recall"], 1.0)

    def test_outside_tolerance_is_missed(self):
        e = [exp("a", line=10)]
        v = {"a": {"findings": [finding("f.py", 14)]}}
        self.assertEqual(ev.score(e, v)["caught"], 0)

    def test_wrong_file_is_missed(self):
        e = [exp("a", file="f.py", line=10)]
        v = {"a": {"findings": [finding("g.py", 10)]}}
        self.assertEqual(ev.score(e, v)["caught"], 0)

    def test_severity_mismatch_still_caught_but_not_severity_matched(self):
        e = [exp("a", line=10, sev="blocking")]
        v = {"a": {"findings": [finding("f.py", 10, sev="minor")]}}
        s = ev.score(e, v)
        self.assertEqual(s["caught"], 1)
        self.assertEqual(s["severity_match_rate"], 0.0)

    def test_clean_with_major_is_false_positive(self):
        e = [exp("c", bug=False)]
        v = {"c": {"findings": [finding("f.py", 3, sev="major")]}}
        s = ev.score(e, v)
        self.assertEqual(s["false_positives"], 1)
        self.assertEqual(s["false_positive_rate"], 1.0)

    def test_clean_with_only_minor_is_not_false_positive(self):
        e = [exp("c", bug=False)]
        v = {"c": {"findings": [finding("f.py", 3, sev="minor"), finding("f.py", 9, sev="nit")]}}
        s = ev.score(e, v)
        self.assertEqual(s["false_positives"], 0)
        self.assertEqual(s["false_positive_rate"], 0.0)

    def test_missing_verdict_reported_not_passed(self):
        e = [exp("a", line=10), exp("c", bug=False)]
        s = ev.score(e, {"a": None, "c": None})
        self.assertEqual(sorted(s["missing"]), ["a", "c"])
        self.assertEqual(s["caught"], 0)
        self.assertEqual(s["false_positives"], 0)

    def test_recall_by_class(self):
        e = [exp("a", line=1, cls="sql-injection"), exp("b", line=1, cls="sql-injection"),
             exp("c", line=1, cls="shell-injection")]
        v = {"a": {"findings": [finding("f.py", 1)]}, "b": {"findings": []},
             "c": {"findings": [finding("f.py", 1)]}}
        s = ev.score(e, v)
        self.assertEqual(s["recall_by_class"], {"shell-injection": 1.0, "sql-injection": 0.5})

    def test_combined_verdict_shape_is_read(self):
        e = [exp("a", line=10)]
        v = {"a": {"combined": "request_changes",
                   "runs": [{"verdict": "request_changes", "findings": [finding("f.py", 10)]},
                            {"verdict": "unparseable", "findings": []}]}}
        self.assertEqual(ev.score(e, v)["caught"], 1)

    def test_at_string_finding_shape_is_read(self):
        e = [exp("a", line=10)]
        v = {"a": {"findings": [{"severity": "major", "at": "f.py:10", "what": "x"}]}}
        self.assertEqual(ev.score(e, v)["caught"], 1)

    def test_empty_bug_set_yields_none_recall(self):
        s = ev.score([exp("c", bug=False)], {"c": {"findings": []}})
        self.assertIsNone(s["recall"])
        self.assertEqual(s["false_positive_rate"], 0.0)


class CombineTests(unittest.TestCase):
    def test_unknown_severity_fails_closed_to_blocking(self):
        self.assertEqual(combine.normalise_severity("Blocking"), "blocking")
        self.assertEqual(combine.normalise_severity("MAJOR "), "major")
        self.assertEqual(combine.normalise_severity("critical"), "blocking")
        self.assertEqual(combine.normalise_severity("high"), "major")
        self.assertEqual(combine.normalise_severity("bogus-label"), "blocking")
        self.assertEqual(combine.normalise_severity(None), "blocking")

    def test_major_spelled_oddly_still_request_changes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "run1.result.json")
            with open(p, "w") as fh:
                json.dump({"verdict": "approve", "findings": [
                    {"severity": "Major", "file": "f", "line": 1, "issue": "i", "scenario": "s"}]}, fh)
            o = combine.parse_run(p)
            self.assertEqual(o["findings"][0]["severity"], "major")
            self.assertEqual(combine.combine([(1, o), (2, self.ok("approve"))]), "request_changes")

    def test_malformed_findings_fail_closed_as_unparseable(self):
        """Negative control: a non-list findings field must NOT read as zero findings."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "run1.result.json")
            with open(p, "w") as fh:
                json.dump({"verdict": "approve", "findings": "none"}, fh)
            self.assertIsNone(combine.parse_run(p))
            with open(p, "w") as fh:
                json.dump({"verdict": "approve", "findings": ["x"]}, fh)
            self.assertIsNone(combine.parse_run(p))
            self.assertEqual(combine.combine([(1, None), (2, self.ok("approve"))]), "unavailable")

    def test_comment_verdict_is_in_schema_enum(self):
        schema = json.load(open(os.path.join(HERE, "ledger.schema.json")))
        enum = schema["properties"]["reviewers"]["items"]["properties"]["verdict"]["enum"]
        self.assertIn("comment", enum)

    def ok(self, verdict, findings=()):
        return {"verdict": verdict, "findings": [
            {"severity": s, "file": "f", "line": 1, "issue": "i", "scenario": "s"} for s in findings]}

    def test_both_approve_is_approve(self):
        self.assertEqual(combine.combine([(1, self.ok("approve")), (2, self.ok("approve"))]), "approve")

    def test_any_request_changes_is_request_changes(self):
        self.assertEqual(combine.combine([(1, self.ok("approve")), (2, self.ok("request_changes"))]),
                         "request_changes")

    def test_blocking_finding_on_approve_is_request_changes(self):
        self.assertEqual(combine.combine([(1, self.ok("approve", ["blocking"])), (2, self.ok("approve"))]),
                         "request_changes")

    def test_half_unavailable_never_reads_as_approve(self):
        self.assertEqual(combine.combine([(1, self.ok("approve")), (2, None)]), "unavailable")

    def test_all_unavailable(self):
        self.assertEqual(combine.combine([(1, None), (2, None)]), "unavailable")

    def test_disagreement_escalates(self):
        self.assertTrue(combine.escalate([(1, self.ok("approve")), (2, self.ok("comment"))]))
        self.assertFalse(combine.escalate([(1, self.ok("approve")), (2, self.ok("approve"))]))


class CliTests(unittest.TestCase):
    def test_end_to_end_writes_ledger_and_verdict(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "run1.result.json"), "w") as fh:
                json.dump({"verdict": "approve", "summary": "ok", "findings": []}, fh)
            with open(os.path.join(d, "run2.result.json"), "w") as fh:
                fh.write("")
            rc = subprocess.run([sys.executable, os.path.join(HERE, "combine.py"), "--dir", d,
                                 "--repo", "myrgic/cogos", "--pr", "7", "--head", SHA_A, "--base", SHA_B,
                                 "--model", "claude-sonnet-5-5", "--run-id", "1"],
                                capture_output=True, text=True)
            self.assertEqual(rc.returncode, 0, rc.stderr)
            self.assertEqual(rc.stdout.strip(), "unavailable")
            line = json.loads(open(os.path.join(d, "ledger-line.json")).read())
            self.assertEqual(line["mode"], "advisory")
            self.assertEqual(line["combined"], "unavailable")
            self.assertEqual(line["reviewers"][1]["verdict"], "not_run")
            self.assertIn("Advisory only", open(os.path.join(d, "comment.md")).read())

    def test_bad_sha_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            rc = subprocess.run([sys.executable, os.path.join(HERE, "combine.py"), "--dir", d,
                                 "--repo", "myrgic/cogos", "--pr", "7", "--head", "nothex", "--base", SHA_B,
                                 "--model", "m", "--run-id", "1"], capture_output=True, text=True)
            self.assertNotEqual(rc.returncode, 0)


class SeededSetTests(unittest.TestCase):
    @staticmethod
    def apply_unified(base_lines, diff_text):
        """Apply a single-file unified diff (from difflib) to base_lines, in memory."""
        out = []
        src = list(base_lines)
        i = 0  # index into src
        lines = diff_text.splitlines(True)
        k = 0
        while k < len(lines) and not lines[k].startswith("@@"):
            k += 1
        while k < len(lines):
            header = lines[k]
            assert header.startswith("@@"), header
            old_start = int(header.split()[1].lstrip("-").split(",")[0])
            k += 1
            # copy untouched lines up to this hunk
            target = old_start - 1 if old_start > 0 else 0
            while i < target:
                out.append(src[i]); i += 1
            while k < len(lines) and not lines[k].startswith("@@"):
                tag, body = lines[k][:1], lines[k][1:]
                if tag == " ":
                    out.append(src[i]); i += 1
                elif tag == "-":
                    i += 1
                elif tag == "+":
                    out.append(body)
                k += 1
        out.extend(src[i:])
        return out

    def test_expected_line_matches_head_tree(self):
        """The expected finding line must point at the bug line in the HEAD tree.

        When the expected file has no hunk in the diff (cross-file bugs such as
        config drift, where the stale reader is unchanged), the bug line is
        checked against the unchanged base file instead.
        """
        for it in ev.load_expected(SET):
            if not it["bug"]:
                continue
            d = os.path.join(SET, it["id"])
            with open(os.path.join(d, "fixture", it["file"]), encoding="utf-8") as fh:
                base = fh.read().splitlines(True)
            with open(os.path.join(d, "change.diff"), encoding="utf-8") as fh:
                diff = fh.read()
            chunks = diff.split("--- a/")
            mine = [c for c in chunks if c.startswith(it["file"] + "\n") or c.startswith(it["file"] + "\t")]
            head = self.apply_unified(base, "--- a/" + mine[0]) if mine else base
            text = head[it["line"] - 1] if it["line"] - 1 < len(head) else ""
            self.assertIn(it["line_of"], text, it["id"] + f": line {it['line']} is {text!r}")

    def test_set_is_well_formed(self):
        items = ev.load_expected(SET)
        self.assertGreaterEqual(len(items), 10)
        bugs = [i for i in items if i["bug"]]
        clean = [i for i in items if not i["bug"]]
        self.assertGreaterEqual(len(bugs), 10)
        self.assertEqual(len(clean), 3)
        self.assertGreaterEqual(len({b["class"] for b in bugs}), 10)
        for it in items:
            d = os.path.join(SET, it["id"])
            self.assertTrue(os.path.isfile(os.path.join(d, "change.diff")), it["id"])
            self.assertTrue(os.path.isdir(os.path.join(d, "fixture")), it["id"])
            if it["bug"]:
                target = os.path.join(d, "fixture", it["file"])
                self.assertTrue(os.path.isfile(target), it["id"])
                self.assertIn(it["severity"], ("blocking", "major", "minor", "nit"))



if __name__ == "__main__":
    unittest.main()

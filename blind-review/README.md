# blind-review (advisory)

Step 3 of the org-wide blind review build order. A reusable workflow that runs
an independent, fresh-context Sonnet 5.5 review of a PR head, twice, and
publishes the result as advisory only.

## What it is

- `.github/workflows/blind-review.yml` (`on: workflow_call`). Two independent
  reviewer runs, each in a fresh container from a pinned image, with a pinned
  Claude Code CLI. Model: `claude-sonnet-5-5`. Auth: `CLAUDE_CODE_OAUTH_TOKEN`
  passed by the caller (Max subscription). No API key anywhere.
- `blind-review/run-reviewer.sh`: the deny-list canary (Read/Grep denied on
  /proc, /sys, credential stores) and the two review runs.
- `blind-review/combine.py`: combines the two runs into one advisory verdict,
  writes the verdict JSON, the ledger line and the PR comment. Pure, no model.
- `blind-review/ledger.schema.json`: the append-only ledger line schema.
- `blind-review/seeded-bugs/`: 11 seeded bugs and 3 clean diffs across 11
  classes, each with `expected.json` (file, line, severity) and `change.diff`.
- `blind-review/eval.py`: scores verdicts against the seeded set (recall by
  class, false-positive rate). Offline; calls no model.
- `blind-review/examples/cogos-caller.yml`: how a repo would call it beside
  cog-review. NOT installed in cogos.

## What it is not

- **No merge power.** It never merges, never approves for branch protection,
  never fails a check.
- **Not required.** No repo's branch protection lists it. The check-run is
  `neutral`.
- **Not the binding gate.** Binding is step 4 and is not active.

## Reviewer down

When the token is absent, or the canary fails, the advisory check reports
"reviewer unavailable" (neutral) and the comment says so. Nothing is blocked.

**Open decision (Chaz):** the BINDING behaviour, when the reviewer is down,
defaults to **BLOCK** until Chaz decides. Step 4 must not ship without that
decision recorded.

## Ledger

One JSON line per review, emitted as the `blind-review-<sha>` artifact. Where
the ledger is stored long-term is a step-4 decision. This step creates no
storage and no secret.

## Running the tests

    python3 -m unittest discover -s blind-review -p 'test_*.py' -v

Offline. Covers the scoring rules, the combine rule, the CLI end-to-end, and
that every seeded bug's expected line matches the diff.

## Step 4 gate (not started)

Before any binding use:
1. Beats cog-review on the seeded set, and
2. Holds on about 200 advisory verdicts,
3. then a non-AI GitHub App with risk tiers and a kill switch. Chaz creates the
   App and holds the key.

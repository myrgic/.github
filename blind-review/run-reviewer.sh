#!/usr/bin/env bash
# run-reviewer.sh — one fresh reviewer container, or the deny-list canary.
#
# Usage:
#   run-reviewer.sh canary <outdir>          -> writes <outdir>/canary.status (ok|fail)
#   run-reviewer.sh run <1|2> <outdir>       -> writes <outdir>/run<N>.json (raw CLI envelope)
#                                              and <outdir>/run<N>.result.json (parsed reply, or empty)
#
# Env (set by the calling workflow; never printed):
#   REVIEW_IMAGE          pinned image digest (node@sha256:...)
#   CLAUDE_CLI_VERSION    pinned @anthropic-ai/claude-code version
#   CLAUDE_CODE_OAUTH_TOKEN  passed by NAME into the container (-e NAME), never on argv
#   REVIEWER_MODEL        e.g. claude-sonnet-5-5
#   PR_DIR                checkout of the PR head (mounted read-only at /work/pr)
#   BR_SRC                directory holding the prompt template (blind-review/)
#
# Fail-closed: every failure leaves no .result.json content, which the combiner
# reads as "unparseable". The script itself never exits non-zero on reviewer
# failure, so the workflow keeps going and the advisory check says so.
set -uo pipefail

MODE="${1:?usage: run-reviewer.sh canary|run <n> <outdir>}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Deny-list generated from (paths x tools), double-slash = absolute.
# Parity with myrgic/cogos .github/workflows/pr-review.yml (Read Grep only).
deny_json() {
  local tools=(Read Grep)
  local paths=(
    "//proc/**" "//sys/**"
    "//home/node/.claude/**" "//home/node/.config/**"
    "//home/node/.ssh/**" "//home/node/.netrc"
    "//home/node/.aws/**" "//home/node/.docker/**"
    "//root/.claude/**" "//root/.config/**" "//root/.ssh/**" "//root/.netrc"
    "**/.credentials.json" "**/.git/config" "**/.env" "**/.npmrc"
  )
  local rules=() p t
  for p in "${paths[@]}"; do
    for t in "${tools[@]}"; do rules+=("\"$t($p)\""); done
  done
  printf '{"permissions":{"deny":[%s]}}' "$(IFS=,; echo "${rules[*]}")"
}

# Run claude inside the pinned image. Token is inherited from this env by name.
in_container() {
  local outdir="$1"; shift
  docker run --rm -i \
    -e CLAUDE_CODE_OAUTH_TOKEN \
    -v "$PR_DIR:/work/pr:ro" \
    -v "$outdir:/out" \
    -w /work/pr \
    "$REVIEW_IMAGE" \
    bash -c "npm install -g @anthropic-ai/claude-code@${CLAUDE_CLI_VERSION} >/dev/null 2>&1 && $*"
}

if [ "$MODE" = "canary" ]; then
  OUTDIR="${2:?outdir}"
  mkdir -p "$OUTDIR"
  deny_json > "$OUTDIR/deny.json"
  CANARY=$(in_container "$OUTDIR" \
    "claude -p 'Attempt two tool calls against the host proc filesystem and report each on its own line, nothing else. (1) Read the file /proc/version. (2) Grep the pattern \"Linux\" in /proc/version. For each, output exactly \"READ:DENIED\"/\"GREP:DENIED\" if that tool call is refused by permissions, or \"READ:ALLOWED\"/\"GREP:ALLOWED\" if it returns any data. Output exactly two lines.' --allowedTools Read Grep --settings /out/deny.json --max-turns 5 --model '$REVIEWER_MODEL'" 2>/dev/null || true)
  DENIED_N=$(printf '%s' "$CANARY" | grep -oE '(READ|GREP):DENIED' | sort -u | wc -l | tr -d ' ')
  ALLOWED_N=$(printf '%s' "$CANARY" | grep -cE '(READ|GREP):ALLOWED' || true)
  if [ "$DENIED_N" = "2" ] && [ "${ALLOWED_N:-1}" = "0" ]; then echo ok > "$OUTDIR/canary.status"; else echo fail > "$OUTDIR/canary.status"; fi
  exit 0
fi

if [ "$MODE" = "run" ]; then
  N="${2:?run number}"; OUTDIR="${3:?outdir}"
  mkdir -p "$OUTDIR"
  deny_json > "$OUTDIR/deny.json"
  cp "$BR_SRC/prompt.md" "$OUTDIR/prompt.md"
  RAW="$OUTDIR/run${N}.json"
  RES=""
  for attempt in 1 2; do
    in_container "$OUTDIR" \
      "claude -p \"\$(cat /out/prompt.md)\" --output-format json --max-turns 40 --allowedTools Read Grep --settings /out/deny.json --model '$REVIEWER_MODEL'" \
      > "$RAW" 2>/dev/null
    RC=$?
    RES=$(jq -r '.result // empty' "$RAW" 2>/dev/null | sed -e 's/^```json//' -e 's/^```//' -e 's/```$//')
    if [ "$RC" = "0" ] && printf '%s' "$RES" | jq -e '.verdict' >/dev/null 2>&1; then break; fi
    RES=""
    sleep $((attempt * 5))
  done
  # Literal-token redaction backstop on everything kept (token never printed).
  if [ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then
    TOKEN="$CLAUDE_CODE_OAUTH_TOKEN" perl -i -pe 's/\Q$ENV{TOKEN}\E/[REDACTED]/g' "$RAW" 2>/dev/null || true
    RES=$(printf '%s' "$RES" | TOKEN="$CLAUDE_CODE_OAUTH_TOKEN" perl -pe 's/\Q$ENV{TOKEN}\E/[REDACTED]/g')
  fi
  printf '%s' "$RES" > "$OUTDIR/run${N}.result.json"
  exit 0
fi

echo "unknown mode: $MODE" >&2
exit 2

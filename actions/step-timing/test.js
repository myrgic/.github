// node --test actions/step-timing/test.js      About a second, no network: main.js and post.js run against a stand-in for GitHub.
const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");
const lib = require("./lib.js");

// Real times of one repository's test step over an evening, newest first
const REAL = [206, 243, 263, 321, 165, 158, 212, 313, 190, 244, 112];
const T0 = Date.parse("2026-12-24T12:00:00Z");
const step = (name, t, conclusion = "success", number = 1) => ({ name, number, conclusion, status: conclusion ? "completed" : "in_progress", started_at: new Date(T0).toISOString(), completed_at: conclusion ? new Date(T0 + t * 1000).toISOString() : null });

test("limits come from the past, and leave room for a slow runner", () => {
  const limit = lib.limitMinutes(REAL);
  assert.equal(limit, 8);
  assert.ok(limit * 60 > 1.4 * Math.max(...REAL));
  assert.equal(lib.limitMinutes([19, 20, 22, 15, 20]), 4, "a short step has 3 minutes to spare, for a slow download");
  assert.equal(lib.limitMinutes(REAL, { attempt: 2 }), 16, "a re-run gets twice the time");
  assert.equal(lib.limitMinutes(REAL, { attempt: 9, maxMinutes: 20 }), 20, "never over the longest");
  assert.ok(lib.limitMinutes([...REAL, 1200]) <= 9, "one stray slow run hardly moves it");
});

test("a runner that stops itself does so before the step is stopped", () => {
  assert.equal(lib.limitSeconds([30, 31, 29, 30, 33]), 90);
  for (const t of [[1, 1, 1, 1, 1], [60, 61, 62, 60, 60], REAL, [119, 120, 120, 121, 120]]) for (const attempt of [1, 2]) assert.ok(lib.limitSeconds(t, { attempt }) <= 60 * lib.limitMinutes(t, { attempt }) - 15);
});

test("no limit and no spike before there is enough history", () => {
  assert.deepEqual(lib.limits({ Tests: [200, 200, 200, 200] }), {});
  assert.equal(lib.isSpike(9999, [200, 200, 200, 200]), false);
  assert.deepEqual(lib.limits({}), {});
});

test("a spike stands out from what runs vary by anyway", () => {
  assert.equal(lib.isSpike(600, REAL), true);
  assert.equal(lib.isSpike(260, REAL), false);
  assert.equal(lib.isSpike(9, [1, 1, 1, 1, 1]), false, "8 seconds is not worth a warning");
});

test("only steps that passed count as history", () => {
  const jobs = [{ steps: [step("Tests", 200), step("constructor", 3)] }, { steps: [step("Tests", 480, "failure")] }, { steps: [step("Tests", 30, "cancelled")] }, { steps: [step("Tests", null, null)] }, {}];
  assert.deepEqual({ ...lib.history(jobs) }, { Tests: [200], constructor: [3] });
});

test("a step stopped at its limit is told apart from a slow one", () => {
  const stopped = lib.report({ steps: [step("Tests", 481, "failure")] }, { Tests: REAL }, { Tests: 8 });
  assert.match(stopped.warnings[0].title, /reached its time limit/);
  assert.match(stopped.warnings[0].text, /re-run/);
  const slow = lib.report({ steps: [step("Tests", 450)] }, { Tests: REAL }, { Tests: 8 });
  assert.match(slow.warnings[0].title, /slower than usual/);
  assert.match(slow.warnings[0].text, /7m 30s, and usually takes 3m 32s/);
  assert.equal(lib.report({ steps: [step("Tests", 230)] }, { Tests: REAL }, { Tests: 8 }).warnings.length, 0);
});

test("a runner that stopped itself failed, and is not called merely slow", () => {
  const usual = [43, 41, 44, 43, 45];
  const say = (t, end, times = usual) => lib.report({ steps: [step("Tests", t, end)] }, { Tests: times }, { Tests: lib.limitMinutes(times) }, { seconds: { Tests: lib.limitSeconds(times) } }).warnings;
  const [w] = say(106, "failure");
  assert.match(w.title, /failed, and slower than usual/);
  assert.match(w.text, /failed after 1m 46s.*re-run/);
  assert.doesNotMatch(w.text, /does not fail/);
  assert.match(say(106, "success")[0].text, /does not fail the job/);
  assert.doesNotMatch(say(106, "cancelled")[0].text, /does not fail/);
  assert.equal(say(20, "failure").length, 0, "a test that failed in the usual time needs no word on timing");
  const wide = [20, 60, 100, 140, 180];
  assert.equal(lib.isSpike(270, wide), false);
  assert.match(say(271, "failure", wide)[0].title, /failed/, "stopped at its own limit, though these runs vary widely");
});

// A GitHub with these past runs, then main.js and post.js as a runner would start them
async function play({ past, now, branch = "", attempt = 1, refuse = false, late = 0 }) {
  const asked = [];
  const server = http.createServer((q, r) => {
    asked.push(q.url);
    const send = (o) => r.end(JSON.stringify(o));
    if (refuse) return (r.statusCode = 403), send({});
    if (q.url.includes("/workflows/ci.yml/runs")) return send({ workflow_runs: [{ id: 99, event: "push" }, { id: 98, conclusion: "cancelled", event: "push" }, { id: 97, conclusion: "success", event: "pull_request" }, ...past.map((_, i) => ({ id: i, conclusion: "success", event: "push" }))] });
    if (q.url.includes("/runs/99/") && late-- > 0) return send({ jobs: [{ name: "test (22)", status: "queued", runner_name: null, steps: [] }] });
    if (q.url.includes("/runs/99/")) return send({ jobs: [{ name: "other", status: "in_progress", runner_name: "R2", steps: [] }, { name: "test (22)", status: "in_progress", runner_name: "R1", steps: now }] });
    send({ jobs: [{ name: "other", steps: [step("Tests", 5000)] }, { name: "test (22)", steps: past[+q.url.match(/runs\/(\d+)\/jobs/)[1]] }] });
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "step-timing-"));
  const file = (n) => path.join(dir, n);
  const read = (n) => (fs.existsSync(file(n)) ? fs.readFileSync(file(n), "utf8") : "");
  const pairs = (s) => Object.fromEntries(s.trim().split("\n").map((l) => [l.slice(0, l.indexOf("=")), l.slice(l.indexOf("=") + 1)]));
  const env = {
    PATH: process.env.PATH, GITHUB_API_URL: `http://127.0.0.1:${server.address().port}`, GITHUB_REPOSITORY: "o/r", GITHUB_RUN_ID: "99", GITHUB_RUN_ATTEMPT: String(attempt), GITHUB_JOB: "test", RUNNER_NAME: "R1",
    GITHUB_WORKFLOW_REF: "o/r/.github/workflows/ci.yml@refs/heads/main", GITHUB_OUTPUT: file("out"), GITHUB_STATE: file("state"), GITHUB_STEP_SUMMARY: file("sum"),
    INPUT_TOKEN: "t", INPUT_BRANCH: branch, INPUT_RUNS: "20", "INPUT_MIN-RUNS": "5", "INPUT_MAX-MINUTES": "20",
  };
  const run = (f, more) => new Promise((done) => {
    const p = spawn(process.execPath, [path.join(__dirname, f)], { env: { ...env, ...more } });
    let out = "";
    p.stdout.on("data", (d) => (out += d));
    p.stderr.on("data", (d) => (out += d));
    p.on("close", (code) => done({ code, out }));
  });
  try {
    const main = await run("main.js");
    const state = pairs(read("state"));
    const post = await run("post.js", { STATE_past: state.past, STATE_used: state.used, STATE_seconds: state.seconds });
    return { main, post, limits: JSON.parse(pairs(read("out")).limits), seconds: JSON.parse(pairs(read("out")).seconds), summary: read("sum"), asked };
  } finally {
    server.close();
    fs.rmSync(dir, { recursive: true });
  }
}

test("the whole of it: past runs in, limits out, spike shown", async () => {
  const r = await play({ past: REAL.map((t) => [step("Tests", t)]), now: [step("Tests", 700)], branch: "main" });
  assert.deepEqual([r.main.code, r.post.code], [0, 0], r.main.out + r.post.out);
  assert.deepEqual([r.limits, r.seconds], [{ Tests: 8 }, { Tests: 465 }]);
  assert.ok(r.asked.some((u) => u.endsWith("&branch=main")));
  assert.match(r.post.out, /::warning title=Tests%3A slower than usual::/);
  assert.match(r.summary, /⚠️ Tests \| 11m 40s \| 3m 32s \| \+230% \| 8 min/);
  assert.ok(!r.asked.some((u) => u.includes("/runs/98/")), "cancelled runs are not asked for");
  assert.ok(!r.asked.some((u) => u.includes("/runs/97/")), "nor a pull request from a branch of the same name");
});

test("the first run ever", async () => {
  const r = await play({ past: [], now: [step("Tests", 200)] });
  assert.deepEqual([r.main.code, r.post.code, r.limits], [0, 0, {}]);
  assert.match(r.summary, /0 of 5 runs so far/);
  assert.ok(!/::warning/.test(r.post.out));
});

test("GitHub's list a moment behind: the job waits for itself", async () => {
  const r = await play({ past: REAL.map((t) => [step("Tests", t)]), now: [step("Tests", 200)], late: 1 });
  assert.deepEqual(r.limits, { Tests: 8 }, r.main.out);
});

test("GitHub refusing does not fail the job", async () => {
  const r = await play({ past: [], now: [], refuse: true });
  assert.deepEqual([r.main.code, r.post.code, r.limits], [0, 0, {}]);
  assert.match(r.main.out, /::notice.*actions: read/);
});

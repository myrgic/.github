// At the end of the job, passed or failed: set this run beside the past ones. Never fails the job.
const fs = require("fs");
const { env, number, thisJob, say } = require("./github.js");
const { report } = require("./lib.js");

(async () => {
  try {
    const signal = AbortSignal.timeout(10000);
    let job = await thisJob(signal);
    // GitHub can be a moment behind on the step that has just ended
    for (let i = 0; i < 3 && job.steps.some((s) => s.status === "in_progress" && !s.name.startsWith("Post ")); i++) {
      await new Promise((r) => setTimeout(r, 1000));
      job = await thisJob(signal);
    }
    const { table, warnings } = report(job, JSON.parse(env.STATE_past), JSON.parse(env.STATE_used), { minRuns: number("min-runs"), seconds: JSON.parse(env.STATE_seconds) });
    for (const w of warnings) say("warning", w.title, w.text);
    console.log(table);
    fs.appendFileSync(env.GITHUB_STEP_SUMMARY, `### How long ${job.name} took\n\n${table}\n\n${warnings.map((w) => `- **${w.title}.** ${w.text}\n`).join("")}`);
  } catch (e) {
    say("notice", "Step timing", `No comparison with past runs this time. ${e.message}`);
  }
})();

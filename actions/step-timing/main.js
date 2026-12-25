// At the start of the job: read the past runs, hand out the limits. Whatever goes wrong here, the job goes on.
const { input, number, attempt, thisJob, pastJobs, say, put } = require("./github.js");
const { history, limits, limitSeconds } = require("./lib.js");

(async () => {
  const began = Date.now();
  let past = {};
  let used = {};
  let seconds = {};
  try {
    const minRuns = number("min-runs");
    const maxMinutes = number("max-minutes");
    const signal = AbortSignal.timeout(10000);
    const [job, jobs] = await Promise.all([thisJob(signal), pastJobs(number("runs"), input("branch"), signal)]);
    past = history(jobs.filter((j) => j.name === job.name));
    const rules = { minRuns, maxMinutes, attempt: attempt() };
    used = limits(past, rules);
    seconds = limits(past, { ...rules, limit: limitSeconds });
    console.log(`Read the past runs of "${job.name}" in ${Date.now() - began} ms. Limits in minutes:`, used);
  } catch (e) {
    say("notice", "Step timing", `No history this time, so the limits written in the workflow hold. ${e.message}`);
  }
  put("GITHUB_OUTPUT", "limits", used);
  put("GITHUB_OUTPUT", "seconds", seconds);
  put("GITHUB_STATE", "past", past);
  put("GITHUB_STATE", "used", used);
  put("GITHUB_STATE", "seconds", seconds);
})();

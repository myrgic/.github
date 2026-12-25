// The sums and the words of step-timing. Nothing here touches the network, so test.js can try all of it.

const seconds = (s) => (Date.parse(s.completed_at) - Date.parse(s.started_at)) / 1000;

// p from 0 to 1, between the two nearest values
function quantile(values, p) {
  const v = [...values].sort((a, b) => a - b);
  const at = (v.length - 1) * p;
  const low = Math.floor(at);
  return v[low] + (v[Math.min(low + 1, v.length - 1)] - v[low]) * (at - low);
}

// Past jobs, newest first, to { step name: [seconds, newest first] }. Only steps that passed count: one that
// failed, was cancelled or was stopped at its limit says nothing about how long the work takes.
function history(jobs) {
  const past = {};
  for (const job of jobs) {
    const seen = new Set();
    for (const s of job.steps || []) {
      if (s.conclusion !== "success" || !s.started_at || !s.completed_at || seen.has(s.name)) continue;
      seen.add(s.name);
      const t = seconds(s);
      if (t >= 0) (Object.hasOwn(past, s.name) ? past[s.name] : (past[s.name] = [])).push(t);
    }
  }
  return past;
}

// Every further attempt of the same run gets that much more, so work that has honestly grown can pass on a re-run
// and become part of the history.
const room = (times, spare, attempt, maxMinutes) => {
  const usual = quantile(times, 0.5);
  return Math.min(maxMinutes * 60, Math.ceil(Math.max(2 * usual, 1.5 * quantile(times, 0.9), usual + spare)) * attempt);
};

// Stops what is stuck, not what is slow: twice the usual time, half as long again as the slow runs, or the usual
// time and 3 minutes, whichever is most. The 3 minutes are for downloads: a browser that installs in 20 seconds has
// taken 138 and been fine.
function limitMinutes(times, { attempt = 1, maxMinutes = 20 } = {}) {
  return Math.ceil(room(times, 180, attempt, maxMinutes) / 60);
}

// For a test runner that stops itself and names what was slow. A minute to spare, and always at least 15 seconds
// before the step itself is stopped
function limitSeconds(times, { attempt = 1, maxMinutes = 20 } = {}) {
  return Math.min(room(times, 60, attempt, maxMinutes), limitMinutes(times, { attempt, maxMinutes }) * 60 - 15);
}

function limits(past, { minRuns = 5, limit = limitMinutes, ...rest } = {}) {
  return Object.fromEntries(
    Object.entries(past)
      .filter(([, t]) => t.length >= minRuns)
      .map(([name, t]) => [name, limit(t, rest)]),
  );
}

// Worth saying: half as long again as usual, at least 15 seconds more, and outside what these runs vary by anyway
function isSpike(now, times, minRuns = 5) {
  if (times.length < minRuns) return false;
  const usual = quantile(times, 0.5);
  const spread = 1.4826 * quantile(times.map((t) => Math.abs(t - usual)), 0.5);
  return now > Math.max(1.5 * usual, usual + 15, usual + 3 * spread);
}

const clock = (t) => (t < 60 ? `${Math.round(t)}s` : `${Math.floor(Math.round(t) / 60)}m ${String(Math.round(t) % 60).padStart(2, "0")}s`);

// Oldest to newest, this run last
function sparkline(times) {
  const top = Math.max(...times, 1);
  return times.map((t) => "▁▂▃▄▅▆▇█"[Math.min(7, Math.floor((t / top) * 8))]).join("");
}

const cell = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/\|/g, "\\|").replace(/[\r\n]+/g, " ");

// job: this job as GitHub has it now. used: the limits that were handed out, in minutes; seconds: those for runners that stop themselves. Gives a table and the warnings.
function report(job, past, used, { minRuns = 5, now = Date.now(), seconds: own = {} } = {}) {
  const rows = [];
  const warnings = [];
  for (const s of job.steps || []) {
    if (!s.started_at || s.conclusion === "skipped" || s.name.startsWith("Post ")) continue;
    const t = s.completed_at ? seconds(s) : (now - Date.parse(s.started_at)) / 1000;
    const times = Object.hasOwn(past, s.name) ? past[s.name] : [];
    const enough = times.length >= minRuns;
    const usual = times.length ? quantile(times, 0.5) : null;
    const limit = Object.hasOwn(used, s.name) ? used[s.name] : null;
    // A step whose workflow line does not use its limit can run past it and pass, so passing is never "stopped"
    const stopped = limit !== null && s.conclusion !== "success" && t >= limit * 60 - 1;
    // Its runner may have stopped itself before GitHub did: that is a failure too, and no mere slowness
    const failed = s.conclusion === "failure";
    const spike = !stopped && (isSpike(t, times, minRuns) || (failed && Object.hasOwn(own, s.name) && t >= own[s.name]));
    if (stopped)
      warnings.push({
        title: `${s.name}: reached its time limit`,
        text: `It ran for ${clock(t)}. It usually takes ${clock(usual)}, so its limit was ${limit} min. If it was stuck, look at the last lines of its log. If this change is meant to take longer, re-run the job: each further attempt gets a longer limit.`,
      });
    else if (spike && failed)
      warnings.push({
        title: `${s.name}: failed, and slower than usual`,
        text: `It failed after ${clock(t)}, and usually takes ${clock(usual)}. Its log says why. If it only ran out of time and this change is meant to take longer, re-run the job: each further attempt gets a longer limit.`,
      });
    else if (spike)
      warnings.push({
        title: `${s.name}: slower than usual`,
        text: `It took ${clock(t)}, and usually takes ${clock(usual)} (last ${times.length} runs: ${clock(Math.min(...times))} to ${clock(Math.max(...times))}).${s.conclusion === "success" ? " This does not fail the job." : ""}`,
      });
    if (t < 5 && (usual || 0) < 5) continue;
    const change = usual ? `${t >= usual ? "+" : "−"}${Math.round((Math.abs(t - usual) / usual) * 100)}%` : "";
    rows.push(
      `| ${stopped || (spike && failed) ? "⛔ " : spike ? "⚠️ " : ""}${cell(s.name)} | ${clock(t)} | ${enough ? clock(usual) : `${times.length} of ${minRuns} runs so far`} | ${enough ? change : ""} | ${limit === null ? "" : limit + " min"} | ${times.length ? sparkline([...times].reverse().concat(t)) : ""} |`,
    );
  }
  const table = rows.length
    ? ["| Step | This run | Usual | Change | Longest allowed | Past runs, then this one |", "|---|---:|---:|---:|---:|---|", ...rows].join("\n")
    : "No step took 5 seconds or more.";
  return { table, warnings };
}

module.exports = { quantile, history, limitMinutes, limitSeconds, limits, isSpike, clock, sparkline, report };

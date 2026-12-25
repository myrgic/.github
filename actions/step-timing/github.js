// What step-timing asks of GitHub, and how it speaks to the runner. GitHub already keeps the times of every step,
// so nothing is stored anywhere else.
const fs = require("fs");
const env = process.env;

const input = (name) => env[`INPUT_${name.toUpperCase()}`] || "";
const number = (name) => {
  const n = Number(input(name));
  if (!Number.isInteger(n) || n < 1) throw new Error(`${name} must be a whole number from 1 up`);
  return n;
};
const attempt = () => Number(env.GITHUB_RUN_ATTEMPT) || 1;

async function api(path, signal) {
  const r = await fetch(`${env.GITHUB_API_URL}/repos/${env.GITHUB_REPOSITORY}/actions/${path}`, {
    signal,
    headers: { authorization: `Bearer ${input("token")}`, accept: "application/vnd.github+json", "x-github-api-version": "2022-11-28" },
  });
  if (!r.ok) throw new Error(`GitHub answered ${r.status}${r.status === 403 ? " (does the job have the permission actions: read?)" : ""}`);
  return r.json();
}

// This job, found by its runner: a job is not told the name it goes by in the API. GitHub's list can be a moment
// behind a job that has just begun, so it is asked up to three times, a second apart
async function thisJob(signal, tries = 3) {
  const { jobs } = await api(`runs/${env.GITHUB_RUN_ID}/attempts/${attempt()}/jobs?per_page=100`, signal);
  const job = jobs.find((j) => j.status === "in_progress" && j.runner_name === env.RUNNER_NAME) || jobs.find((j) => j.name === env.GITHUB_JOB);
  if (!job && tries > 1) {
    await new Promise((r) => setTimeout(r, 1000));
    return thisJob(signal, tries - 1);
  }
  if (!job) throw new Error("this job is not in GitHub's list yet");
  return job;
}

// The same job in the last runs of this workflow, newest first
async function pastJobs(count, branch, signal) {
  const file = env.GITHUB_WORKFLOW_REF.split("@")[0].split("/").pop();
  const { workflow_runs } = await api(`workflows/${encodeURIComponent(file)}/runs?status=completed&per_page=${Math.min(100, count * 2)}${branch ? `&branch=${encodeURIComponent(branch)}` : ""}`, signal);
  // GitHub matches a branch by name alone, so a pull request from the "main" of a fork would pass for main
  const own = (r) => !branch || !r.event.startsWith("pull_request");
  const runs = workflow_runs.filter((r) => own(r) && String(r.id) !== env.GITHUB_RUN_ID && r.conclusion !== "cancelled" && r.conclusion !== "skipped").slice(0, count);
  // One run that can't be read is one sample fewer, not a reason to have none
  const lists = await Promise.allSettled(runs.map((r) => api(`runs/${r.id}/jobs?per_page=100`, signal)));
  if (lists.length && lists.every((l) => l.status === "rejected")) throw lists[0].reason;
  return lists.flatMap((l) => (l.status === "fulfilled" ? l.value.jobs : []));
}

const esc = (s) => String(s).replace(/%/g, "%25").replace(/\r/g, "%0D").replace(/\n/g, "%0A");
const say = (kind, title, text) => console.log(`::${kind} title=${esc(title).replace(/:/g, "%3A").replace(/,/g, "%2C")}::${esc(text)}`);
const put = (file, name, value) => fs.appendFileSync(env[file], `${name}=${JSON.stringify(value)}\n`);

module.exports = { env, input, number, attempt, thisJob, pastJobs, say, put };

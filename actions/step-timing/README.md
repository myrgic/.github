# step-timing

Lets a job know how long its steps usually take. At the start it reads the same job in the last 20 runs of the workflow and works out a time limit for each step. At the end it puts this run beside those runs, on the run's summary page, and warns where a step was much slower than usual.

GitHub already keeps the times of every step, so there is nothing to store and nothing to set up.

## Use

```yaml
permissions:
  contents: read
  actions: read            # to read past runs
jobs:
  test:
    runs-on: ubuntu-latest
    timeout-minutes: 20    # still the last resort
    steps:
      - name: Timing
        id: timing
        uses: myrgic/.github/actions/step-timing@main
        continue-on-error: true
      - name: Checkout
        uses: actions/checkout@v7
      - name: Tests
        run: npm test
        timeout-minutes: ${{ fromJSON(steps.timing.outputs.limits || '{}')['Tests'] || 10 }}
```

Put it first, once in each job that should be timed. That alone gets the comparison and the warnings; only a step with a `timeout-minutes` line like this one is ever stopped.

The `10` is for the first runs, before there is history. The name in the brackets must be the step's own `name`. A step renamed starts its history again.

Two options for a job that needs them:

- **It does less on some runs** (only the tests a change touches, say). Give the action `branch: main`, where everything runs, so short runs don't drag down what counts as usual.
- **Its test runner can stop itself.** Give it `steps.timing.outputs.seconds`, used like `limits` above. It is in seconds and tighter, with 1 minute to spare in place of 3, so the runner stops first and can name the test that was slow. The step then counts as failed, and the warning says so.

## Two different things

| | When | What happens |
|---|---|---|
| **Slower than usual** | More than half as long again as the median, at least 15 seconds more, and outside the usual spread | A warning. The job does not fail |
| **Stuck** | Past the limit: twice the median, 1.5 times the slow runs (90th percentile), or the median and 3 minutes, whichever is most. In whole minutes, up to `max-minutes` | GitHub stops the step, and the job fails |

- **First runs.** Until a step has passed 5 times (`min-runs`) it has no limit of its own and is never called a spike.
- **Work that has honestly grown.** Re-run the job: the second attempt gets twice the time, the third three times. Once it passes, it is part of the history.
- **Only steps that passed count**, on any branch unless `branch` says otherwise. Cancelled runs are not read.
- **If GitHub can't be asked**, a notice says so, and the limits written in the workflow hold.

## What it costs

A second or two at the start (two more if GitHub is slow to list the job), about one at the end, and never more than 10 seconds of waiting for GitHub at either. With `runs` at 20 it makes up to about 25 API requests for each job that uses it, and at 10 about 15. GitHub allows a repository 1,000 an hour, and past that there is no history until the hour is over. So lower `runs` where many jobs use it or runs come often.

## Limits

- GitHub takes step limits in whole minutes only.
- It sees steps, not what goes on inside one. To follow a slow test by itself, give it a step.
- A job inside a shared workflow, such as `go-ci.yml`, can't be given a step from outside, so it can't use this yet.
- In a workflow with more than 100 jobs it sees the first 100.

Tests: `node --test actions/step-timing/test.js`

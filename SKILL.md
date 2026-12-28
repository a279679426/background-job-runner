---
name: background-job-runner
description: Offload slow, non-interactive, scriptable local work to a durable background process and inspect it only at meaningful checkpoints. Use for long experiments, builds, downloads, conversions, crawls, batch processing, or test suites when repeated model polling would add no value; do not use for work that needs continuous reasoning, UI interaction, approvals, or user decisions.
---

# Background Job Runner

Move deterministic waiting out of the conversation. A background process consumes no model turns while it runs; the model returns only to interpret a meaningful status change or final result.

## Decision Gate

Use this skill when all of the following hold:

- The operation is expected to take roughly two minutes or longer, or contains repeated waits.
- It can be represented by a non-interactive command with an observable exit code.
- Progress and completion can be inferred from a progress file, logs, exit status, or expected artifacts.
- The operation can safely continue without new reasoning or user input.

Do not offload interactive prompts, browser or desktop UI work, iterative writing, ambiguous debugging, approval-gated actions, or operations whose next step depends on interpreting each intermediate result. Do not create recurring monitoring or scheduled work unless the user explicitly asks for it.

## Run Protocol

1. Convert multi-stage work into one reproducible script or one shell command that fails fast. Keep model calls required by the actual task inside that script; only monitoring must be model-free.
2. Identify expected artifacts and, when practical, make the task write a small JSON progress file atomically. A useful schema is `{"completed": 14, "total": 108, "stage": "backtest", "message": "..."}`.
3. Start the command with `scripts/jobctl.py start`. Set a finite timeout unless the task has a justified unbounded duration. Never place API keys or secrets in command-line arguments because the command is stored in metadata.
4. Report the job ID, what is running, where logs live, and a realistic time to check back. After that, do not repeatedly poll or emit unchanged updates.
5. When the user returns or a result is needed, make one `status` call. Read logs only when the state changed, failed, timed out, or the compact status is insufficient.
6. Treat a zero exit code as necessary but not sufficient. Verify declared artifacts and task-specific correctness before claiming completion.

## Commands

Set the helper path once when convenient:

```bash
JOBCTL="$HOME/.codex/skills/background-job-runner/scripts/jobctl.py"
```

Start a job. Everything after `--` is executed directly without a shell:

```bash
python "$JOBCTL" start \
  --name hs300-backtest \
  --cwd /absolute/project/path \
  --timeout-seconds 7200 \
  --eta-seconds 1800 \
  --progress-file outputs/progress.json \
  --artifact 'outputs/results.json' \
  -- python scripts/run_experiment.py
```

For pipelines, redirection, environment activation, or multiple commands, explicitly invoke a shell:

```bash
python "$JOBCTL" start --name build --cwd /absolute/project/path -- \
  zsh -lc 'source .venv/bin/activate && npm test && npm run build'
```

Inspect without waiting:

```bash
python "$JOBCTL" status JOB_ID
python "$JOBCTL" tail JOB_ID --lines 40
python "$JOBCTL" list --limit 10
```

Stop only when the user explicitly requests cancellation or continuing would cause concrete harm:

```bash
python "$JOBCTL" stop JOB_ID
```

## Communication Rules

- Do not say that the model is continuously watching a background job.
- Do not spend turns polling an unchanged process.
- Distinguish `completed`, `failed`, `timed_out`, `stopped`, and stale process observations.
- On failure, report the failing stage and a concise log excerpt; retry only after identifying a plausible fix.
- Preserve the user's requested scope. Background execution is an implementation detail, not permission to add work.

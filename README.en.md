# Background Job Runner

[简体中文](README.md) · **English** · [Project details](https://a279679426.github.io/en/background-job-runner.html)

## How do I check logs and exit codes for a background job from the CLI?

Run a local command in the background and keep a job ID, exit status and logs for later inspection. Useful for builds, conversions and batch tasks.

```mermaid
flowchart LR
  A["Start command"] --> B["Job ID"] --> C["Status and logs"] --> D["Exit code"]
```

## Quick start

Use Python 3 to start a short job that prints hello.

```sh
python3 scripts/jobctl.py start --name hello --timeout-seconds 30 -- python3 -c 'print("hello")'
python3 scripts/jobctl.py list
```

Replace JOB_ID in `python3 scripts/jobctl.py status JOB_ID` with the returned identifier. Inspect the exit code and read output with `python3 scripts/jobctl.py tail JOB_ID`.

## Usage notes

Metadata defaults to `~/.codex/background-jobs`. Arguments are recorded, so keep credentials out of commands. Leave interactive work in the foreground.

## Files and resources

[scripts/jobctl.py](scripts/jobctl.py) · [SKILL.md](SKILL.md)

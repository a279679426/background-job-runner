#!/usr/bin/env python3
"""Run and inspect durable, non-interactive background jobs."""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(os.environ.get("CODEX_BACKGROUND_JOBS_DIR", "~/.codex/background-jobs")).expanduser()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def job_dir(job_id: str) -> Path:
    path = ROOT / job_id
    if not path.is_dir():
        raise SystemExit(f"Unknown job ID: {job_id}")
    return path


def metadata_path(job_id: str) -> Path:
    return job_dir(job_id) / "job.json"


def process_alive(pid: Any) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def safe_slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip("-")
    return slug[:40] or "job"


def artifact_snapshot(cwd: Path, patterns: list[str]) -> list[dict[str, Any]]:
    snapshots: list[dict[str, Any]] = []
    for pattern in patterns:
        expanded = os.path.expanduser(pattern)
        search = expanded if os.path.isabs(expanded) else str(cwd / expanded)
        matches = sorted(glob.glob(search, recursive=True))
        entries = []
        for match in matches[:100]:
            path = Path(match)
            entries.append(
                {
                    "path": str(path.resolve()),
                    "exists": path.exists(),
                    "size_bytes": path.stat().st_size if path.is_file() else None,
                }
            )
        snapshots.append({"pattern": pattern, "matched": len(matches), "files": entries})
    return snapshots


def read_progress(meta: dict[str, Any]) -> dict[str, Any] | None:
    value = meta.get("progress_file")
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = Path(meta["cwd"]) / path
    if not path.is_file():
        return None
    try:
        data = load_json(path)
        data["path"] = str(path.resolve())
        return data
    except (OSError, json.JSONDecodeError) as exc:
        return {"path": str(path.resolve()), "read_error": str(exc)}


def worker(job_id: str) -> int:
    directory = job_dir(job_id)
    path = directory / "job.json"
    meta = load_json(path)
    meta.update({"status": "running", "started_at": now_iso(), "worker_pid": os.getpid()})
    atomic_write(path, meta)

    stdout_path = directory / "stdout.log"
    stderr_path = directory / "stderr.log"
    started = time.monotonic()
    try:
        with stdout_path.open("ab", buffering=0) as stdout, stderr_path.open("ab", buffering=0) as stderr:
            proc = subprocess.Popen(
                meta["command"],
                cwd=meta["cwd"],
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
            )
            meta = load_json(path)
            meta["child_pid"] = proc.pid
            atomic_write(path, meta)
            timeout = float(meta.get("timeout_seconds") or 0)
            try:
                exit_code = proc.wait(timeout=timeout if timeout > 0 else None)
                status = "completed" if exit_code == 0 else "failed"
            except subprocess.TimeoutExpired:
                status = "timed_out"
                exit_code = 124
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
    except Exception as exc:
        status = "failed"
        exit_code = 125
        with stderr_path.open("a", encoding="utf-8") as stderr:
            stderr.write(f"\njobctl worker error: {type(exc).__name__}: {exc}\n")

    meta = load_json(path)
    meta.update(
        {
            "status": status,
            "exit_code": exit_code,
            "finished_at": now_iso(),
            "duration_seconds": round(time.monotonic() - started, 3),
            "artifacts": artifact_snapshot(Path(meta["cwd"]), meta.get("artifact_patterns", [])),
        }
    )
    atomic_write(path, meta)
    return exit_code


def command_start(args: argparse.Namespace) -> None:
    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise SystemExit("A command is required after --")
    cwd = Path(args.cwd).expanduser().resolve()
    if not cwd.is_dir():
        raise SystemExit(f"Working directory does not exist: {cwd}")

    ROOT.mkdir(parents=True, exist_ok=True)
    job_id = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{safe_slug(args.name)}-{uuid.uuid4().hex[:6]}"
    directory = ROOT / job_id
    directory.mkdir()
    meta = {
        "schema_version": 1,
        "job_id": job_id,
        "name": args.name,
        "status": "queued",
        "created_at": now_iso(),
        "cwd": str(cwd),
        "command": command,
        "timeout_seconds": args.timeout_seconds,
        "eta_seconds": args.eta_seconds,
        "progress_file": args.progress_file,
        "artifact_patterns": args.artifact,
        "stdout_log": str(directory / "stdout.log"),
        "stderr_log": str(directory / "stderr.log"),
    }
    atomic_write(directory / "job.json", meta)
    controller = (directory / "controller.log").open("ab", buffering=0)
    proc = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "_worker", job_id],
        stdin=subprocess.DEVNULL,
        stdout=controller,
        stderr=controller,
        start_new_session=True,
        close_fds=True,
    )
    controller.close()
    print(
        json.dumps(
            {
                "job_id": job_id,
                "status": "queued",
                "worker_pid": proc.pid,
                "job_dir": str(directory),
                "check_command": f"python {Path(__file__).resolve()} status {job_id}",
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def status_payload(job_id: str) -> dict[str, Any]:
    directory = job_dir(job_id)
    meta = load_json(directory / "job.json")
    payload = {
        key: meta.get(key)
        for key in (
            "job_id",
            "name",
            "status",
            "created_at",
            "started_at",
            "finished_at",
            "duration_seconds",
            "exit_code",
            "eta_seconds",
            "cwd",
            "worker_pid",
            "child_pid",
            "stdout_log",
            "stderr_log",
            "artifacts",
        )
        if meta.get(key) is not None
    }
    progress = read_progress(meta)
    if progress:
        completed = progress.get("completed")
        total = progress.get("total")
        if isinstance(completed, (int, float)) and isinstance(total, (int, float)) and total > 0:
            progress["percent"] = round(100 * completed / total, 1)
    payload["progress"] = progress
    if meta.get("started_at"):
        started = datetime.fromisoformat(meta["started_at"])
        ended = datetime.fromisoformat(meta["finished_at"]) if meta.get("finished_at") else datetime.now(timezone.utc)
        elapsed = max(0.0, (ended - started).total_seconds())
        payload["elapsed_seconds"] = round(elapsed, 1)
        eta = meta.get("eta_seconds")
        if meta.get("status") in {"queued", "running"} and isinstance(eta, (int, float)):
            payload["estimated_remaining_seconds"] = round(max(0.0, eta - elapsed), 1)
    if meta.get("status") in {"queued", "running"}:
        worker_ok = process_alive(meta.get("worker_pid"))
        child_ok = process_alive(meta.get("child_pid"))
        payload["process_alive"] = worker_ok or child_ok
        if not payload["process_alive"]:
            payload["observed_state"] = "stale"
    return payload


def command_status(args: argparse.Namespace) -> None:
    print(json.dumps(status_payload(args.job_id), ensure_ascii=False, indent=2))


def command_list(args: argparse.Namespace) -> None:
    if not ROOT.is_dir():
        print("[]")
        return
    paths = sorted(ROOT.glob("*/job.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    jobs = []
    for path in paths[: args.limit]:
        try:
            meta = load_json(path)
            jobs.append({key: meta.get(key) for key in ("job_id", "name", "status", "created_at", "finished_at")})
        except (OSError, json.JSONDecodeError):
            continue
    print(json.dumps(jobs, ensure_ascii=False, indent=2))


def tail_text(path: Path, lines: int) -> str:
    if not path.is_file():
        return ""
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        position = handle.tell()
        data = b""
        while position > 0 and data.count(b"\n") <= lines:
            size = min(4096, position)
            position -= size
            handle.seek(position)
            data = handle.read(size) + data
    return b"\n".join(data.splitlines()[-lines:]).decode("utf-8", errors="replace")


def command_tail(args: argparse.Namespace) -> None:
    directory = job_dir(args.job_id)
    stdout = tail_text(directory / "stdout.log", args.lines)
    stderr = tail_text(directory / "stderr.log", args.lines)
    if stdout:
        print("== stdout ==")
        print(stdout)
    if stderr:
        print("== stderr ==")
        print(stderr)
    if not stdout and not stderr:
        print("No task output yet.")


def command_stop(args: argparse.Namespace) -> None:
    path = metadata_path(args.job_id)
    meta = load_json(path)
    if meta.get("status") not in {"queued", "running"}:
        print(json.dumps(status_payload(args.job_id), ensure_ascii=False, indent=2))
        return
    child_pid = meta.get("child_pid")
    worker_pid = meta.get("worker_pid")
    if process_alive(child_pid):
        try:
            os.killpg(child_pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    if process_alive(worker_pid):
        try:
            os.kill(worker_pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    meta.update({"status": "stopped", "finished_at": now_iso(), "exit_code": 143})
    atomic_write(path, meta)
    print(json.dumps(status_payload(args.job_id), ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    start = subparsers.add_parser("start", help="Start a detached background job")
    start.add_argument("--name", required=True)
    start.add_argument("--cwd", default=os.getcwd())
    start.add_argument("--timeout-seconds", type=float, default=0)
    start.add_argument("--eta-seconds", type=float)
    start.add_argument("--progress-file")
    start.add_argument("--artifact", action="append", default=[])
    start.add_argument("command", nargs=argparse.REMAINDER)
    start.set_defaults(func=command_start)

    status = subparsers.add_parser("status", help="Read one job without waiting")
    status.add_argument("job_id")
    status.set_defaults(func=command_status)

    listing = subparsers.add_parser("list", help="List recent jobs")
    listing.add_argument("--limit", type=int, default=10)
    listing.set_defaults(func=command_list)

    tail = subparsers.add_parser("tail", help="Read recent stdout and stderr")
    tail.add_argument("job_id")
    tail.add_argument("--lines", type=int, default=40)
    tail.set_defaults(func=command_tail)

    stop = subparsers.add_parser("stop", help="Stop a tracked job")
    stop.add_argument("job_id")
    stop.set_defaults(func=command_stop)

    hidden = subparsers.add_parser("_worker")
    hidden.add_argument("job_id")
    hidden.set_defaults(func=lambda args: sys.exit(worker(args.job_id)))
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

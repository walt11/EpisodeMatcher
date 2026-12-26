#!/usr/bin/env python3
"""Background worker and review controllers for the native desktop app."""
from __future__ import annotations

import copy
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading

import episode_matcher as engine
from app_runtime import FROZEN, SUPPORT_DIR, CACHE, configure_runtime, engine_command, worker_environment, self_test

PROJECT = SUPPORT_DIR
SETTINGS_SERVICE = "EpisodeMatcher.GUI"
SETTINGS_ACCOUNT = "api-keys"
SETTINGS_KEYS = ("TMDB_TOKEN", "TMDB_API_KEY", "OPENSUBTITLES_API_KEY")
STATUSES = {"high": "High", "review": "Review", "unmatched": "Unmatched"}
FILE_PROGRESS = re.compile(r"^\[(\d+)/(\d+)\]\s+(.+)$")


@dataclass(frozen=True)
class ScanSpec:
    show_id: int
    season: int
    folder: Path
    device: str = "auto"
    audio: str = "auto"
    recursive: bool = True
    model: str = "small"
    output: Path | None = None

    def command(self, project: Path = PROJECT, cache: Path = CACHE) -> list[str]:
        args = engine_command(project) + ["run",
                "--show-id", str(self.show_id), "--season", str(self.season),
                "--input", str(self.folder), "--cache-dir", str(cache), "--device", self.device,
                "--audio", self.audio, "--model", self.model, "--dry-run"]
        if not self.recursive:
            args.append("--top-level-only")
        if self.output is not None:
            args.extend(["--output", str(self.output)])
        return args


def lookup_shows(query: str) -> tuple[list[dict], bool]:
    """Return exact match(es), or candidate shows requiring user selection."""
    m = re.fullmatch(r"(.*?)\s*\((\d{4})\)\s*", query)
    title, year = (m.group(1), m.group(2)) if m else (query, None)
    if not title.strip():
        raise ValueError("Enter a TV show name.")
    results = engine.tmdb("/search/tv", query=title, language="en-US")
    good = [r for r in results.get("results", []) if type(r.get("id")) is int]
    if year:
        good = [r for r in good if str(r.get("first_air_date") or "")[:4] == year]
    exact = [r for r in good if engine.normalized_title(r.get("name") or "") == engine.normalized_title(title)]
    if not good:
        raise ValueError("No matching TV series found. Check the title or year.")
    return (exact or good)[:20], len(exact) == 1


def format_show(show: dict) -> str:
    year = str(show.get("first_air_date") or "")[:4] or "year unknown"
    return f"{show.get('name', 'Unknown show')} ({year})"


def format_episode(meta, ep: int) -> str:
    e = next((e for e in meta["episodes"] if e["episode"] == ep), None)
    return f"{engine.episode_code(meta, ep)} — {e['title']}" if e else "—"


def native_keychain():
    """Use only the macOS backend, not a third-party plaintext keyring."""
    if sys.platform != "darwin":
        return None
    from mac_credentials import LoginKeychain
    return LoginKeychain()


def keychain_check():
    """Exercise a unique disposable item, never the user's credentials."""
    import uuid
    backend = native_keychain()
    service = "EpisodeMatcher.Check." + uuid.uuid4().hex
    account = "temporary"
    backend.set_password(service, account, "first")
    try:
        if backend.get_password(service, account) != "first":
            raise RuntimeError()
        backend.set_password(service, account, "second")
        if backend.get_password(service, account) != "second":
            raise RuntimeError()
    finally:
        backend.delete_password(service, account)


class LoginFailure(Exception):
    pass


def settings_error(exc):
    if isinstance(exc, engine.APIHTTPError):
        return f"OpenSubtitles login failed (HTTP {exc.status}). Check the API key and account."
    if isinstance(exc, LoginFailure):
        return "Could not verify the OpenSubtitles login. Check your connection and account."
    cause = exc.__cause__ or exc
    code = cause.args[0] if cause.args and type(cause.args[0]) is int else None
    if code in (-128, -25293, -25308):
        return f"Keychain access denied ({code}). Unlock the login keychain and allow access when prompted."
    if code is not None:
        return f"Keychain error {code}. Check your login keychain in Keychain Access."
    return f"Keychain unavailable ({type(cause).__name__}). Try Check Keychain."


def load_api_keys(backend, environ=None):
    """Merge saved keys into the current process without replacing environment values."""
    env = os.environ if environ is None else environ
    if backend is None:
        return
    payload = backend.get_password(SETTINGS_SERVICE, SETTINGS_ACCOUNT)
    if payload:
        saved = json.loads(payload)
        if not isinstance(saved, dict):
            raise ValueError("Invalid saved API settings")
        # A shell-provided TMDB credential (either flavor) takes precedence.
        tmdb_set = bool(env.get("TMDB_TOKEN") or env.get("TMDB_API_KEY"))
        for key in SETTINGS_KEYS:
            if key.startswith("TMDB_") and tmdb_set:
                continue
            if not env.get(key) and isinstance(saved.get(key), str) and saved[key]:
                env[key] = saved[key]


def save_api_keys(backend, keys: dict, environ=None):
    env = os.environ if environ is None else environ
    clean = {key: str(keys.get(key, "")).strip() for key in SETTINGS_KEYS}
    if backend is not None:
        backend.set_password(SETTINGS_SERVICE, SETTINGS_ACCOUNT, json.dumps(clean))
    for key, value in clean.items():
        if value:
            env[key] = value
        else:
            env.pop(key, None)


def verify_and_save_account(backend, api_key: str, username: str, password: str):
    """Verify the manually entered login before storing the engine's existing Keychain item."""
    if backend is None:
        raise ValueError("Install keyring and use macOS Keychain to save an account.")
    if not (api_key and username and password):
        raise ValueError("OpenSubtitles API key, username, and password are required.")
    headers = {"Api-Key": api_key, "User-Agent": "EpisodeMatcher v" + engine.VERSION,
               "Accept": "application/json"}
    try:
        login = engine.request("https://api.opensubtitles.com/api/v1/login", headers,
                               {"username": username, "password": password})
        if not isinstance(login.get("token"), str) or not login["token"]:
            raise LoginFailure()
        if login.get("base_url", "api.opensubtitles.com") not in {"api.opensubtitles.com", "vip-api.opensubtitles.com"}:
            raise LoginFailure()
    except engine.APIHTTPError:
        raise
    except Exception as exc:
        raise LoginFailure() from exc
    backend.set_password(engine.KEYCHAIN_SERVICE, engine.KEYCHAIN_ACCOUNT,
                         json.dumps({"username": username, "password": password}))


class ReviewSession:
    """Independent selection model. Backend preflight is the final safety gate."""
    def __init__(self, plan_path: Path, plan: dict):
        self.path = plan_path
        self.plan = copy.deepcopy(plan)
        if self.plan.get("version") not in engine.SUPPORTED_PLAN_VERSIONS:
            raise ValueError("Unsupported rename plan version.")
        self.meta = engine.validate_metadata(self.plan["metadata"])
        self.episodes = {ep["episode"]: ep for ep in self.meta["episodes"]}
        self.rows = {}
        self.selected = {}
        self.applied = set()
        self.applied_episodes = set()
        for row in self.plan["rows"]:
            rid = row.get("id")
            if type(rid) is not int or rid in self.rows or row.get("status") not in STATUSES:
                raise ValueError("Invalid or duplicate row in rename plan.")
            if not isinstance(row.get("source"), str) or not isinstance(row.get("candidates"), list):
                raise ValueError("Invalid rename plan row.")
            for candidate in row["candidates"]:
                score = candidate.get("score")
                if (candidate.get("episode") not in self.episodes or not isinstance(score, (int, float))
                        or not math.isfinite(score) or not 0 <= score <= 1):
                    raise ValueError("Invalid candidate or score in rename plan.")
            self.rows[rid] = row
            top = self.top(rid)
            if row["status"] == "high":
                if top is None or top.get("episode") not in self.episodes:
                    raise ValueError("High-confidence row has an invalid episode.")
                self.selected[rid] = top["episode"]
        if not self.rows:
            raise ValueError("The plan contains no files.")

    @classmethod
    def read(cls, path):
        path = Path(path).resolve(strict=True)
        return cls(path, engine.json_read(path))

    def top(self, rid):
        candidates = self.rows[rid]["candidates"]
        return candidates[0] if candidates else None

    def needs_verification(self, rid, ep):
        row, top = self.rows[rid], self.top(rid)
        return row["status"] != "high" or top is None or ep != top.get("episode")

    def approve(self, rid, ep, verified=False):
        if rid not in self.rows or rid in self.applied or ep not in self.episodes:
            raise ValueError("Invalid file or episode selection.")
        if self.needs_verification(rid, ep) and not verified:
            raise ValueError("This selection requires explicit manual verification.")
        self.selected[rid] = ep

    def skip(self, rid):
        self.selected.pop(rid, None)

    def mark_applied(self, row_ids):
        self.applied.update(row_ids)
        for rid in row_ids:
            if rid in self.selected:
                self.applied_episodes.add(self.selected[rid])
            self.selected.pop(rid, None)

    def preview(self):
        if self.applied_episodes.intersection(self.selected.values()):
            raise ValueError("A selected episode has already been renamed in this review session.")
        return engine.actions_for(self.plan, self.selected, only_approved=True)

    def snapshot_command(self, project=PROJECT, expected_selection=None):
        """Create a new plan/journal directory from exactly the reviewed snapshot."""
        if expected_selection is not None and dict(expected_selection) != self.selected:
            raise ValueError("Selection changed since confirmation.")
        actions = self.preview()
        if not actions:
            raise ValueError("Select at least one file to rename.")
        out = Path(tempfile.mkdtemp(prefix="gui-apply-", dir=self.path.parent))
        snapshot = out / "rename-plan.json"
        journal = out / "rename-journal.jsonl"
        engine.json_write(snapshot, self.plan)
        argv = engine_command(project) + ["apply",
                "--plan", str(snapshot), "--only-approved", "--execute",
                "--journal", str(journal)]
        for rid, ep in sorted(self.selected.items()):
            argv.extend(["--approve", f"{rid}=E{ep}"])
        return argv, journal


def load_scan_plan(value, spec: ScanSpec, cache: Path = CACHE):
    path = Path(value).resolve(strict=True)
    if not path.is_relative_to(cache.resolve()) or path.name != "rename-plan.json":
        raise ValueError("Unexpected scan plan location.")
    result = ReviewSession.read(path)
    meta = result.meta
    if meta.get("tmdb_id") != spec.show_id or meta["season"] != spec.season:
        raise ValueError("Scan plan does not belong to the selected series/season.")
    if Path(result.plan["input"]).resolve() != spec.folder.resolve():
        raise ValueError("Scan plan does not belong to the selected folder.")
    expected_output = spec.output.resolve() if spec.output else None
    actual_output = Path(result.plan["output"]).resolve() if result.plan["output"] else None
    if actual_output != expected_output:
        raise ValueError("Scan plan does not match the selected Plex destination.")
    return result


def journal_completed(path):
    done = set()
    if not path.exists():
        return done
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue  # An interrupted final journal line is not a success.
            if event.get("state") in {"renamed", "already named"} and type(event.get("row")) is int:
                done.add(event["row"])
    return done


class ChildJob:
    """Run the existing matcher without a shell; stream log/progress via Queue."""
    def __init__(self, command, cwd, events, kind):
        self.command = list(command)
        self.cwd = cwd
        self.events = events
        self.kind = kind
        self.process = None
        self.cancelled = threading.Event()
        self.lock = threading.Lock()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def cancel(self):
        self.cancelled.set()
        with self.lock:
            p = self.process
        if p and p.poll() is None:
            self._terminate(p)

    @staticmethod
    def _terminate(p):
        try:
            if os.name == "posix":
                os.killpg(p.pid, signal.SIGTERM)
            else:
                p.terminate()
        except ProcessLookupError:
            return
        # A native inference process may not acknowledge SIGTERM promptly.
        def force():
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL) if os.name == "posix" else p.kill()
                except ProcessLookupError:
                    pass
        threading.Thread(target=force, daemon=True).start()

    def _run(self):
        saved_plan = None
        try:
            if self.cancelled.is_set():
                self.events.put(("job_done", self.kind, 130, None, True))
                return
            p = subprocess.Popen(self.command, cwd=self.cwd, env=worker_environment(),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                 errors="replace", bufsize=1, start_new_session=(os.name == "posix"))
            with self.lock:
                self.process = p
            if self.cancelled.is_set():
                self._terminate(p)
            assert p.stdout is not None
            with p.stdout:
                for line in p.stdout:
                    line = line.rstrip("\r\n")
                    self.events.put(("log", line))
                    if line.startswith("Saved plan: "):
                        saved_plan = line.removeprefix("Saved plan: ").strip()
            code = p.wait()
            self.events.put(("job_done", self.kind, code, saved_plan, self.cancelled.is_set()))
        except Exception as exc:
            self.events.put(("log", f"ERROR: {exc}"))
            self.events.put(("job_done", self.kind, 1, None, self.cancelled.is_set()))


def main():
    import multiprocessing
    multiprocessing.freeze_support()
    if sys.argv[1:]==["--desktop"]:
        import desktop
        configure_runtime()
        return desktop.run()
    worker = len(sys.argv) > 1 and sys.argv[1] in {"--engine-worker", "--self-test", "--check-keychain"}
    if worker:
        # A Finder windowed build can buffer redirected output. Preserve live
        # progress and saved-plan notifications when re-entered as a worker.
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(line_buffering=True, write_through=True)
        configure_runtime()
        if sys.argv[1] == "--check-keychain":
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(keychain_check).result()
            print("Keychain check passed.", flush=True)
            return 0
        if sys.argv[1] == "--self-test":
            self_test()
            return 0
        return engine.main(sys.argv[2:])
    return 2


if __name__ == "__main__":
    sys.exit(main())

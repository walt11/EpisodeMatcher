#!/usr/bin/env python3
"""Native Tk/ttk desktop front end for Episode Matcher 1.3+."""
from __future__ import annotations

import copy
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import episode_matcher as engine
from app_runtime import FROZEN, SUPPORT_DIR, CACHE, configure_runtime, engine_command, worker_environment, self_test

PROJECT = SUPPORT_DIR
SETTINGS_SERVICE = "EpisodeMatcher.GUI"
SETTINGS_ACCOUNT = "api-keys"
SETTINGS_KEYS = ("TMDB_TOKEN", "TMDB_API_KEY", "OPENSUBTITLES_API_KEY")
import updates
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


class ShowPicker(tk.Toplevel):
    def __init__(self, parent, shows):
        super().__init__(parent)
        self.title("Select TV series")
        self.transient(parent)
        self.result = None
        self.geometry("560x330")
        self.minsize(450, 260)
        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Select the correct series", font=("TkDefaultFont", 15, "bold")).pack(anchor="w")
        ttk.Label(body, text="Check the first-air year before continuing.").pack(anchor="w", pady=(5, 10))
        listing = ttk.Treeview(body, columns=("show", "id"), show="headings", selectmode="browse", height=7)
        listing.heading("show", text="Series")
        listing.heading("id", text="TMDB ID")
        listing.column("show", width=340)
        listing.column("id", width=80, stretch=False, anchor="e")
        scroll = ttk.Scrollbar(body, orient="vertical", command=listing.yview)
        listing.configure(yscrollcommand=scroll.set)
        listing.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        mapping = {}
        for i, show in enumerate(shows):
            iid = str(i)
            mapping[iid] = show
            listing.insert("", "end", iid=iid, values=(format_show(show), show["id"]))
        def select():
            if listing.selection():
                self.result = mapping[listing.selection()[0]]
                self.destroy()
        listing.bind("<Double-1>", lambda _: select())
        self.bind("<Return>", lambda _: select())
        self.bind("<Escape>", lambda _: self.destroy())
        buttons = ttk.Frame(self, padding=(18, 0, 18, 16))
        buttons.pack(fill="x", side="bottom")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left")
        choose = ttk.Button(buttons, text="Select series", command=select, state="disabled")
        choose.pack(side="right")
        listing.bind("<<TreeviewSelect>>", lambda _: choose.configure(state="normal" if listing.selection() else "disabled"))
        self.grab_set()
        self.wait_window()


class RenameConfirmation(tk.Toplevel):
    def __init__(self, parent, actions):
        super().__init__(parent)
        self.title("Confirm file renames")
        self.transient(parent)
        self.result = False
        self.geometry("810x410")
        self.minsize(640, 300)
        content = ttk.Frame(self, padding=18)
        content.pack(fill="both", expand=True)
        ttk.Label(content, text=f"Rename {len(actions)} selected file{'s' if len(actions)!=1 else ''}?",
                  font=("TkDefaultFont", 16, "bold")).pack(anchor="w")
        ttk.Label(content, text="Only these exact source-to-destination assignments will be applied. Existing files will not be overwritten.",
                  wraplength=730, justify="left").pack(anchor="w", pady=(6, 12))
        listing_frame = ttk.Frame(content)

        listing = tk.Text(listing_frame, wrap="word", height=11, padx=9, pady=8)
        scroll = ttk.Scrollbar(listing_frame, command=listing.yview)
        listing.configure(yscrollcommand=scroll.set)
        listing.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        for _, _, src, dest in actions:
            listing.insert("end", f"{src}\n  → {dest}\n\n")
        listing.configure(state="disabled")
        buttons = ttk.Frame(content)
        buttons.pack(side="bottom", fill="x", pady=(12, 0))
        listing_frame.pack(fill="both", expand=True)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left")
        def confirm():
            self.result = True
            self.destroy()
        ttk.Button(buttons, text="Rename files", command=confirm, style="Accent.TButton").pack(side="right")
        self.bind("<Escape>", lambda _: self.destroy())
        self.grab_set()
        self.wait_window()


class SettingsDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("API settings")
        self.transient(app.root)
        self.geometry("600x640")
        self.minsize(550, 620)
        self.busy = False
        self.queue = queue.Queue()
        body = ttk.Frame(self, padding=20)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="API settings", font=("TkDefaultFont", 17, "bold")).pack(anchor="w")
        ttk.Label(body, text="Use your existing TMDB and OpenSubtitles credentials. Keys can be saved in macOS Keychain.",
                  wraplength=510, justify="left").pack(anchor="w", pady=(5, 15))
        form = ttk.Frame(body)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        self.vars = {}
        for i, (key, label) in enumerate([("TMDB_TOKEN", "TMDB read token"), ("TMDB_API_KEY", "TMDB API key (alternative)"),
                                         ("OPENSUBTITLES_API_KEY", "OpenSubtitles API key")]):
            ttk.Label(form, text=label).grid(row=i, column=0, sticky="w", pady=6, padx=(0, 10))
            var = tk.StringVar(value=os.environ.get(key, ""))
            self.vars[key] = var
            ttk.Entry(form, textvariable=var, show="•").grid(row=i, column=1, sticky="ew", pady=6)
        ttk.Separator(body).pack(fill="x", pady=14)
        ttk.Label(body, text="OpenSubtitles account", font=("TkDefaultFont", 13, "bold")).pack(anchor="w")
        ttk.Label(body, text="Already saved your login using the CLI? Leave these blank. To save a new login, enter both fields; it will be verified first.",
                  wraplength=510, justify="left").pack(anchor="w", pady=(5, 9))
        account = ttk.Frame(body)
        account.pack(fill="x")
        account.columnconfigure(1, weight=1)
        self.username = tk.StringVar()
        self.password = tk.StringVar()
        ttk.Label(account, text="Username").grid(row=0, column=0, sticky="w", padx=(0, 10), pady=4)
        ttk.Entry(account, textvariable=self.username).grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Label(account, text="Password").grid(row=1, column=0, sticky="w", padx=(0, 10), pady=4)
        ttk.Entry(account, textvariable=self.password, show="•").grid(row=1, column=1, sticky="ew", pady=4)
        self.status = tk.StringVar(value="Changes are saved only when you choose Save.")
        ttk.Label(body, textvariable=self.status, wraplength=510, justify="left").pack(anchor="w", pady=(12, 4))
        ttk.Label(body, text=engine.ATTRIBUTION, wraplength=510, justify="left").pack(anchor="w", pady=(4, 6))
        buttons = ttk.Frame(body)
        buttons.pack(fill="x", side="bottom")
        self.cancel_button = ttk.Button(buttons, text="Cancel", command=self.close)
        self.cancel_button.pack(side="left")
        self.check_button = ttk.Button(buttons, text="Check Keychain", command=self.check)
        self.check_button.pack(side="left", padx=8)
        self.save_button = ttk.Button(buttons, text="Save settings", command=self.save, style="Accent.TButton")
        self.save_button.pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.grab_set()

    def close(self):
        if not self.busy:
            self.destroy()

    def check(self):
        self.busy = True
        for button in (self.save_button, self.cancel_button, self.check_button):
            button.configure(state="disabled")
        self.status.set("Testing a temporary Keychain item…")
        def task():
            try:
                keychain_check()
                msg = "Keychain check passed. The temporary item was removed."
            except Exception as exc:
                msg = settings_error(exc)
            self.queue.put(("check", msg))
        threading.Thread(target=task, daemon=True).start()
        self.after(80, self.poll)

    def save(self):
        keys = {k: v.get().strip() for k, v in self.vars.items()}
        username, password = self.username.get().strip(), self.password.get()
        if bool(username) != bool(password):
            messagebox.showerror("Incomplete login", "Enter both username and password, or leave both fields blank.", parent=self)
            return
        if username and not keys.get("OPENSUBTITLES_API_KEY"):
            messagebox.showerror("API key required", "Enter your OpenSubtitles API key first.", parent=self)
            return
        self.busy = True
        self.check_button.configure(state="disabled")
        self.save_button.configure(state="disabled")
        self.cancel_button.configure(state="disabled")
        self.status.set("Verifying and saving settings…" if username else "Saving settings…")
        def task():
            try:
                backend = native_keychain()
                if username:
                    verify_and_save_account(backend, keys["OPENSUBTITLES_API_KEY"], username, password)
                    # A deliberately updated GUI login takes precedence over
                    # inherited overrides for subsequent child processes.
                    for name in ("OPENSUBTITLES_TOKEN", "OPENSUBTITLES_USERNAME", "OPENSUBTITLES_PASSWORD"):
                        os.environ.pop(name, None)
                # If Keychain is unavailable, API keys remain in this process
                # only; account passwords are never stored in a file.
                save_api_keys(backend, keys)
                self.queue.put(("ok", bool(backend)))
            except Exception as exc:
                self.queue.put(("error", settings_error(exc)))
        threading.Thread(target=task, daemon=True).start()
        self.after(80, self.poll)

    def poll(self):
        try:
            result, data = self.queue.get_nowait()
        except queue.Empty:
            self.after(80, self.poll)
            return
        self.busy = False
        if result == "ok":
            self.password.set("")
            self.app.status.set("API settings saved in Keychain." if data else "API settings available for this session only.")
            self.destroy()
        else:
            self.status.set(data)
            self.check_button.configure(state="normal")
            self.save_button.configure(state="normal")
            self.cancel_button.configure(state="normal")


class EpisodeMatcherApp:
    def __init__(self, root, *, load_credentials=True):
        self.root = root
        self.root.title("Episode Matcher")
        self.root.geometry("1120x770")
        self.root.minsize(960, 690)
        self.events = queue.Queue()
        self.job = None
        self.busy = None
        self.session = None
        self.spec = None
        self.apply_journal = None
        self.scan_values = None
        self.applied_failure = False
        self.log_lines = []
        self.log_window = None
        self.close_after_scan = False
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.show = tk.StringVar()
        self.season = tk.StringVar(value="1")
        self.folder = tk.StringVar()
        self.output = tk.StringVar()
        self.device = tk.StringVar(value="auto")
        self.audio = tk.StringVar(value="auto")
        self.model = tk.StringVar(value="small")
        self.recursive = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Choose a show, season and folder to start.")
        self.summary = tk.StringVar(value="No files scanned")
        self.selection_summary = tk.StringVar(value="0 selected")
        self.detail_heading = tk.StringVar(value="Select a file")
        self.detail_meta = tk.StringVar(value="")
        self.detail_reason = tk.StringVar(value="Matching details will appear here.")
        self.episode = tk.StringVar()
        self.episode_choices = {}
        self._style()
        self._layout()
        self.update_busy = updates.install_menu(root) if FROZEN else None
        if self.update_busy:
            root.createcommand("tk::mac::Quit", self.close)
        if sys.platform == "darwin":
            self.root.bind("<Command-o>", lambda _: self.open_plan())
            self.root.bind("<Command-comma>", lambda _: self.settings())
        self.root.after(80, self.poll)
        # Keep startup responsive and avoid printing stored keys.
        def setup():
            try:
                load_api_keys(native_keychain())
                self.events.put(("ready", None))
            except Exception:
                self.events.put(("ready", "Unable to read saved API keys. Open Settings if needed."))
        if not load_credentials:
            self.set_busy(None)
            return
        self.set_busy("starting")
        threading.Thread(target=setup, daemon=True).start()

    def _style(self):
        style = ttk.Style(self.root)
        if sys.platform == "darwin":
            try:
                style.theme_use("aqua")
            except tk.TclError:
                pass
        style.configure("Treeview", rowheight=29)
        style.configure("Heading.TLabel", font=("TkDefaultFont", 20, "bold"))
        style.configure("Section.TLabel", font=("TkDefaultFont", 13, "bold"))
        style.configure("Accent.TButton", padding=(12, 6))
        style.configure("TButton", padding=(5, 2))

    def _layout(self):
        page = ttk.Frame(self.root, padding=(20, 12, 20, 10))
        page.pack(fill="both", expand=True)
        top = ttk.Frame(page)
        top.pack(fill="x")
        ttk.Label(top, text="Episode Matcher", style="Heading.TLabel").pack(side="left")
        self.settings_button = ttk.Button(top, text="Settings…", command=self.settings)
        self.settings_button.pack(side="right")
        ttk.Separator(page).pack(fill="x", pady=(8, 8))
        form = ttk.Frame(page)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        self.form_widgets = []
        ttk.Label(form, text="TV show").grid(row=0, column=0, sticky="w", padx=(0, 10), pady=5)
        e = ttk.Entry(form, textvariable=self.show)
        e.grid(row=0, column=1, sticky="ew", pady=5)
        self.form_widgets.append((e, "normal"))
        ttk.Label(form, text="Season").grid(row=0, column=2, padx=(20, 8))
        season = ttk.Spinbox(form, from_=0, to=999, textvariable=self.season, width=6)
        season.grid(row=0, column=3, sticky="w")
        self.form_widgets.append((season, "normal"))
        ttk.Label(form, text="Video folder").grid(row=1, column=0, sticky="w", padx=(0, 10), pady=5)
        e = ttk.Entry(form, textvariable=self.folder)
        e.grid(row=1, column=1, columnspan=2, sticky="ew", pady=5)
        self.form_widgets.append((e, "normal"))
        browse = ttk.Button(form, text="Choose…", command=self.browse)
        browse.grid(row=1, column=3, padx=(8, 0), sticky="ew")
        self.form_widgets.append((browse, "normal"))
        ttk.Label(form, text="Plex folder (optional)").grid(row=2, column=0, sticky="w", padx=(0, 10), pady=5)
        e = ttk.Entry(form, textvariable=self.output)
        e.grid(row=2, column=1, columnspan=2, sticky="ew", pady=5)
        self.form_widgets.append((e, "normal"))
        browse = ttk.Button(form, text="Choose…", command=self.browse_output)
        browse.grid(row=2, column=3, padx=(8, 0), sticky="ew")
        self.form_widgets.append((browse, "normal"))
        ttk.Label(form, text="Leave blank to rename in the video folder.").grid(row=3, column=1, columnspan=3, sticky="w")
        options = ttk.Frame(page)
        options.pack(fill="x", pady=(9, 12))
        ttk.Label(options, text="Device").pack(side="left", padx=(0, 5))
        dev = ttk.Combobox(options, textvariable=self.device, values=("auto", "mps", "cpu"), state="readonly", width=8)
        dev.pack(side="left", padx=(0, 18))
        self.form_widgets.append((dev, "readonly"))
        ttk.Label(options, text="Audio").pack(side="left", padx=(0, 5))
        aud = ttk.Combobox(options, textvariable=self.audio, values=("auto", "off", "always"), state="readonly", width=9)
        aud.pack(side="left", padx=(0, 18))
        self.form_widgets.append((aud, "readonly"))
        ttk.Label(options, text="Model").pack(side="left", padx=(0, 5))
        model = ttk.Combobox(options, textvariable=self.model, values=("tiny", "base", "small", "medium", "large-v3"), state="readonly", width=10)
        model.pack(side="left", padx=(0, 18))
        self.form_widgets.append((model, "readonly"))
        rec = ttk.Checkbutton(options, text="Include subfolders", variable=self.recursive)
        rec.pack(side="left")
        self.form_widgets.append((rec, "normal"))
        actions = ttk.Frame(page)
        actions.pack(fill="x", pady=(0, 10))
        self.scan_button = ttk.Button(actions, text="Scan episodes", command=self.start_scan, style="Accent.TButton")
        self.scan_button.pack(side="left")
        self.stop_button = ttk.Button(actions, text="Stop", command=self.stop, state="disabled")
        self.stop_button.pack(side="left", padx=(7, 0))
        self.open_button = ttk.Button(actions, text="Open saved plan…", command=self.open_plan)
        self.open_button.pack(side="left", padx=(12, 0))
        ttk.Button(actions, text="Activity log", command=self.show_log).pack(side="right")
        self.progress = ttk.Progressbar(page, mode="determinate", maximum=100)
        self.progress.pack(fill="x")
        status_label=ttk.Label(page, textvariable=self.status, wraplength=850, justify="left")
        status_label.pack(fill="x", pady=(6, 13))
        status_label.bind("<Configure>", lambda e: status_label.configure(wraplength=max(300,e.width-10)))
        results = ttk.Frame(page)
        results.pack(fill="both", expand=True)
        results.columnconfigure(0, weight=3, minsize=540)
        results.columnconfigure(1, weight=2, minsize=290)
        results.rowconfigure(1, weight=1)
        ttk.Label(results, text="Scan results", style="Section.TLabel").grid(row=0,column=0,sticky="w",pady=(0,8))
        ttk.Label(results, text="File review", style="Section.TLabel").grid(row=0,column=1,sticky="w",pady=(0,8),padx=(18,0))
        table_frame = ttk.Frame(results)
        table_frame.grid(row=1,column=0,sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        columns = ("file","episode","score","status","action")
        self.table = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse", height=10)
        for name, title, width, stretch in (
            ("file","File",190,True),("episode","Episode",86,False),("score","Score",64,False),
            ("status","Match",93,False),("action","Rename",95,False)):
            self.table.heading(name, text=title)
            self.table.column(name, width=width, minwidth=width, stretch=stretch, anchor="w" if name=="file" else "center")
        yscroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        xscroll = ttk.Scrollbar(table_frame, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.table.grid(row=0,column=0,sticky="nsew")
        yscroll.grid(row=0,column=1,sticky="ns")
        xscroll.grid(row=1,column=0,sticky="ew")
        self.table.bind("<<TreeviewSelect>>", self.select_row)
        detail = ttk.Frame(results, padding=(18, 0, 0, 0))
        detail.grid(row=1,column=1,sticky="nsew")
        detail.columnconfigure(0,weight=1)
        detail.rowconfigure(3,weight=1)
        detail_labels=[
            ttk.Label(detail, textvariable=self.detail_heading, style="Section.TLabel", wraplength=280),
            ttk.Label(detail, textvariable=self.detail_meta, wraplength=280),
            ttk.Label(detail, textvariable=self.detail_reason, wraplength=280, justify="left")]
        for i,label in enumerate(detail_labels):
            label.grid(row=i,column=0,sticky="ew",pady=(0,5 if i else 2))
        def wrap_detail(event):
            for label in detail_labels:
                label.configure(wraplength=max(240,event.width-20))
        detail.bind("<Configure>",wrap_detail)
        detail_text_frame = ttk.Frame(detail)
        detail_text_frame.grid(row=3,column=0,sticky="nsew")
        detail_text_frame.columnconfigure(0,weight=1)
        detail_text_frame.rowconfigure(0,weight=1)
        self.detail_text = tk.Text(detail_text_frame, wrap="word", width=32, height=5, padx=6, pady=6)
        dscroll = ttk.Scrollbar(detail_text_frame,command=self.detail_text.yview)
        self.detail_text.configure(yscrollcommand=dscroll.set,state="disabled")
        self.detail_text.grid(row=0,column=0,sticky="nsew")
        dscroll.grid(row=0,column=1,sticky="ns")
        ttk.Label(detail,text="Assign episode, then Approve").grid(row=4,column=0,sticky="w",pady=(10,4))
        self.episode_box = ttk.Combobox(detail, textvariable=self.episode, state="disabled", width=30)
        self.episode_box.grid(row=5,column=0,sticky="ew")
        review_buttons=ttk.Frame(detail)
        review_buttons.grid(row=6,column=0,sticky="ew",pady=(7,0))
        self.approve_button=ttk.Button(review_buttons,text="Approve",command=self.approve,state="disabled")
        self.approve_button.pack(side="left")
        self.skip_button=ttk.Button(review_buttons,text="Skip",command=self.skip,state="disabled")
        self.skip_button.pack(side="left",padx=(6,0))
        self.play_button=ttk.Button(review_buttons,text="Open video",command=self.play,state="disabled")
        self.play_button.pack(side="right")
        bottom=ttk.Frame(page)
        bottom.pack(side="bottom", before=results, fill="x", pady=(10,0))
        ttk.Label(bottom,textvariable=self.summary).pack(side="left")
        self.rename_button=ttk.Button(bottom,text="Rename selected…",command=self.rename,style="Accent.TButton",state="disabled")
        self.rename_button.pack(side="right")
        ttk.Label(bottom,textvariable=self.selection_summary).pack(side="right",padx=(0,14))

    def set_busy(self, what):
        self.busy = what
        if self.update_busy:
            self.update_busy(what is not None)
        idle = what is None
        for widget, normal in self.form_widgets:
            widget.configure(state=normal if idle else "disabled")
        for widget in (self.settings_button,self.scan_button,self.open_button):
            widget.configure(state="normal" if idle else "disabled")
        self.stop_button.configure(state="normal" if what=="scan" else "disabled")
        if what in {"starting","search","apply"}:
            self.progress.configure(mode="indeterminate")
            self.progress.start(12)
        elif idle:
            self.progress.stop()
            self.progress.configure(mode="determinate")
        self.update_controls()

    def browse(self):
        result=filedialog.askdirectory(parent=self.root,title="Choose the folder containing MakeMKV videos",
                                       initialdir=self.folder.get() or str(Path.home()))
        if result:
            self.folder.set(result)

    def browse_output(self):
        result=filedialog.askdirectory(parent=self.root,title="Choose your Plex TV library folder",
                                       initialdir=self.output.get() or self.folder.get() or str(Path.home()))
        if result:
            self.output.set(result)

    def settings(self):
        if self.busy:
            return
        dialog=SettingsDialog(self)
        self.root.wait_window(dialog)

    def start_scan(self):
        if self.busy:
            return
        try:
            query=self.show.get().strip()
            if not query:
                raise ValueError("Enter a TV show name.")
            season=int(self.season.get())
            if not 0<=season<=999:
                raise ValueError("Enter a season number from 0 to 999.")
            if not self.folder.get().strip():
                raise ValueError("Choose a folder containing MKV videos.")
            folder=engine.parse_folder_input(self.folder.get())
            output=engine.parse_folder_input(self.output.get()) if self.output.get().strip() else None
            if not engine.paths_for(folder,self.recursive.get()):
                raise ValueError("No MKV files found in that folder.")
            if not (os.environ.get("TMDB_TOKEN") or os.environ.get("TMDB_API_KEY")):
                raise ValueError("Add your TMDB API token or key in Settings first.")
            if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
                raise ValueError("FFmpeg is not available. Reinstall Episode Matcher if using the standalone app.")
        except (ValueError,OSError) as exc:
            messagebox.showerror("Cannot start scan",str(exc),parent=self.root)
            return
        self.scan_values=(season,folder,self.device.get(),self.audio.get(),self.recursive.get(),self.model.get(),output)
        self.clear_review()
        self.log_lines.clear()
        self.refresh_log()
        self.status.set("Searching TMDB…")
        self.set_busy("search")
        def lookup():
            try:
                if query.lower().startswith("tmdb:") and query[5:].strip().isdigit():
                    show=engine.tmdb(f"/tv/{int(query[5:])}", language="en-US")
                    self.events.put(("lookup", [show], True))
                else:
                    shows, exact=lookup_shows(query)
                    self.events.put(("lookup",shows,exact))
            except Exception as exc:
                self.events.put(("error","Show lookup failed",str(exc)))
        threading.Thread(target=lookup,daemon=True).start()

    def start_child_scan(self,show):
        season,folder,device,audio,recursive,model,output=self.scan_values
        self.spec=ScanSpec(show["id"],season,folder,device,audio,recursive,model,output)
        self.show.set(format_show(show))
        self.status.set("Preparing season metadata and reference subtitles…")
        self.progress.stop()
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)
        self.set_busy("scan")
        self.job=ChildJob(self.spec.command(),PROJECT,self.events,"scan")
        self.job.start()

    def stop(self):
        if self.busy=="scan" and self.job:
            self.status.set("Stopping scan… No video files will be renamed.")
            self.stop_button.configure(state="disabled")
            self.job.cancel()

    def clear_review(self):
        self.session=None
        self.applied_failure=False
        for item in self.table.get_children():
            self.table.delete(item)
        self.summary.set("No files scanned")
        self.selection_summary.set("0 selected")
        self.select_row()

    def open_plan(self):
        if self.busy:
            return
        filename=filedialog.askopenfilename(parent=self.root,title="Open a saved rename plan",initialdir=str(CACHE if CACHE.exists() else PROJECT),
                                             filetypes=[("JSON rename plans","*.json"),("All files","*")])
        if not filename:
            return
        try:
            session=ReviewSession.read(filename)
            self.load_review(session)
            self.status.set("Saved plan loaded. Review before renaming.")
        except Exception as exc:
            messagebox.showerror("Cannot open plan",str(exc),parent=self.root)

    def load_review(self,session):
        self.clear_review()
        self.session=session
        self.episode_choices={format_episode(session.meta,n):n for n in sorted(session.episodes)}
        self.episode_box.configure(values=list(self.episode_choices))
        for rid in session.rows:
            self.table.insert("","end",iid=str(rid),values=self.row_values(rid))
        highs=sum(r["status"]=="high" for r in session.rows.values())
        self.summary.set(f"{len(session.rows)} files · {highs} high · {len(session.rows)-highs} to review")
        self.update_controls()
        first=next(iter(session.rows),None)
        if first is not None:
            self.table.selection_set(str(first))
            self.table.focus(str(first))
            self.select_row()

    def row_values(self,rid):
        row=self.session.rows[rid]
        top=self.session.top(rid)
        selected=self.session.selected.get(rid)
        match=engine.episode_code(self.session.meta,selected if selected is not None else top["episode"]) if (selected is not None or top) else "—"
        candidate = next((c for c in row["candidates"] if c["episode"] == selected), None) if selected is not None else top
        score=f"{100*candidate['score']:.1f}" if candidate else "—"
        action="Renamed" if rid in self.session.applied else ("Selected" if selected is not None else "Skip")
        if selected is not None and self.session.needs_verification(rid,selected):
            action="Approved"
        return (Path(row["source"]).name,match,score,STATUSES[row["status"]],action)

    def selected_row(self):
        ids=self.table.selection()
        return int(ids[0]) if ids and self.session and int(ids[0]) in self.session.rows else None

    def select_row(self,event=None):
        rid=self.selected_row()
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0","end")
        if rid is None:
            self.detail_heading.set("Select a file")
            self.detail_meta.set("")
            self.detail_reason.set("Matching details will appear here.")
            self.episode.set("")
        else:
            row=self.session.rows[rid]
            top=self.session.top(rid)
            name = Path(row["source"]).name
            self.detail_heading.set(name if len(name) <= 45 else name[:24] + "…" + name[-18:])
            self.detail_meta.set(f"{STATUSES[row['status']]} · {100*top['score']:.1f} score" if top else STATUSES[row["status"]])
            self.detail_reason.set(row.get("reason",""))
            lines=[]
            if top:
                lines.append("Candidate matches")
                for c in row["candidates"][:5]:
                    lines.append(f"{format_episode(self.session.meta,c['episode'])}\n  {100*c['score']:.1f} · {c.get('method','')} · {c.get('unique_hits',0)} unique phrases")
            if row.get("warnings"):
                lines += ["", "Warnings", *map(str,row["warnings"])]
            lines += ["","Source",row["source"]]
            self.detail_text.insert("1.0","\n".join(lines))
            assigned=self.session.selected.get(rid)
            # Uncertain rows intentionally start with no episode chosen.
            self.episode.set(format_episode(self.session.meta,assigned) if assigned is not None else "")
        self.detail_text.configure(state="disabled")
        self.update_controls()

    def update_controls(self):
        if not hasattr(self,"rename_button"):
            return
        rid=self.selected_row()
        editable=bool(self.session and rid is not None and rid not in self.session.applied and not self.busy and not self.applied_failure)
        for button in (self.approve_button,self.skip_button):
            button.configure(state="normal" if editable else "disabled")
        self.play_button.configure(state="normal" if rid is not None and self.session and rid not in self.session.applied and not self.busy else "disabled")
        self.episode_box.configure(state="readonly" if editable else "disabled")
        count=len(self.session.selected) if self.session else 0
        self.selection_summary.set(f"{count} selected")
        self.rename_button.configure(state="normal" if count and not self.busy and not self.applied_failure else "disabled")

    def approve(self):
        rid=self.selected_row()
        ep=self.episode_choices.get(self.episode.get())
        if rid is None or ep is None or self.busy:
            messagebox.showinfo("Choose an episode","Select the independently verified episode from the dropdown.",parent=self.root)
            return
        verified=self.session.needs_verification(rid,ep)
        if verified and not messagebox.askyesno("Approve individual match",
           f"Have you independently verified that\n{Path(self.session.rows[rid]['source']).name}\nis {format_episode(self.session.meta,ep)}?\n\nThis file will be selected only after your confirmation.",
           parent=self.root,default="no"):
            return
        try:
            self.session.approve(rid,ep,verified=verified)
            self.table.item(str(rid),values=self.row_values(rid))
            self.select_row()
        except ValueError as exc:
            messagebox.showerror("Cannot approve",str(exc),parent=self.root)

    def skip(self):
        rid=self.selected_row()
        if rid is not None and self.session and not self.busy:
            self.session.skip(rid)
            self.table.item(str(rid),values=self.row_values(rid))
            self.select_row()

    def play(self):
        rid=self.selected_row()
        if rid is None or not self.session:
            return
        path=Path(self.session.rows[rid]["source"])
        try:
            subprocess.Popen(["open" if sys.platform=="darwin" else "xdg-open",str(path)],
                             stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except OSError:
            messagebox.showerror("Cannot open video","Open the selected source file in your video player.",parent=self.root)

    def rename(self):
        if not self.session or self.busy or self.applied_failure:
            return
        try:
            actions=self.session.preview()
            if not actions:
                return
            selected=dict(self.session.selected)
            if not RenameConfirmation(self.root,actions).result:
                return
            command,journal=self.session.snapshot_command(expected_selection=selected)
            self.apply_journal=journal
            self.status.set(f"Renaming {len(actions)} selected files…")
            self.set_busy("apply")
            self.job=ChildJob(command,PROJECT,self.events,"apply")
            self.job.start()
        except Exception as exc:
            messagebox.showerror("Rename blocked",str(exc),parent=self.root)

    def show_log(self):
        if self.log_window and self.log_window.winfo_exists():
            self.log_window.lift()
            return
        win=tk.Toplevel(self.root)
        win.title("Episode Matcher — Activity")
        win.geometry("850x440")
        self.log_window=win
        frame=ttk.Frame(win,padding=12)
        frame.pack(fill="both",expand=True)
        self.log_text=tk.Text(frame,wrap="word",font="TkFixedFont",padx=8,pady=8)
        scroll=ttk.Scrollbar(frame,command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        self.log_text.pack(side="left",fill="both",expand=True)
        self.refresh_log()

    def refresh_log(self):
        if self.log_window and self.log_window.winfo_exists():
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0","end")
            self.log_text.insert("end","\n".join(self.log_lines)+"\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")

    def append_log(self,line):
        self.log_lines.append(line)
        if len(self.log_lines)>4000:
            del self.log_lines[:500]
            self.refresh_log()
        elif self.log_window and self.log_window.winfo_exists():
            self.log_text.configure(state="normal")
            self.log_text.insert("end",line+"\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        match=FILE_PROGRESS.match(line)
        if self.busy=="scan" and match:
            current,total=int(match[1]),int(match[2])
            # Only file progress is determinate; [1/3] metadata stages are not files.
            if match[3].lower().endswith(".mkv"):
                self.progress.stop()
                self.progress.configure(mode="determinate",maximum=total,value=max(0,current-1))
                self.status.set(f"Scanning file {current} of {total}: {match[3]}")
        elif self.busy=="scan" and line.strip().startswith(("Transcribing audio sample","Loading Whisper model","MPS unavailable","Sample ")):
            self.status.set(line.strip())
        elif self.busy=="scan" and (line.startswith("WARNING:") or line.startswith("ERROR:") or re.match(r"^S\d+E\d+: ",line)):
            self.status.set(line)

    def poll(self):
        try:
            while True:
                event=self.events.get_nowait()
                kind=event[0]
                if kind=="ready":
                    self.set_busy(None)
                    self.status.set(event[1] or "Choose a show, season and folder to start.")
                    self.progress.configure(value=0,maximum=100)
                elif kind=="lookup":
                    shows,exact=event[1:]
                    chosen=shows[0] if exact else ShowPicker(self.root,shows).result
                    if chosen is None:
                        self.set_busy(None)
                        self.status.set("Show selection cancelled.")
                    else:
                        self.start_child_scan(chosen)
                elif kind=="error":
                    self.set_busy(None)
                    self.status.set(event[1])
                    self.progress.configure(value=0)
                    messagebox.showerror(event[1],event[2],parent=self.root)
                elif kind=="log":
                    self.append_log(event[1])
                elif kind=="job_done":
                    self.job_done(*event[1:])
                    if self.close_after_scan:
                        return
        except queue.Empty:
            pass
        self.root.after(80,self.poll)

    def job_done(self,kind,code,plan,cancelled):
        self.job=None
        self.set_busy(None)
        if kind=="scan":
            if self.close_after_scan:
                self.root.destroy()
                return
            if cancelled:
                self.progress.configure(value=0)
                self.status.set("Scan stopped. No videos were renamed.")
                return
            if code==0 and plan:
                try:
                    session=load_scan_plan(plan,self.spec)
                    self.load_review(session)
                    self.progress.configure(maximum=100,value=100)
                    self.status.set(f"Scan complete. {len(session.selected)} high-confidence files selected; review before renaming.")
                    return
                except Exception as exc:
                    self.append_log(f"ERROR: {exc}")
            self.status.set("Scan could not complete. Open Activity log for details.")
            self.progress.configure(value=0)
            messagebox.showerror("Scan failed","No videos were renamed. Open Activity log for the error details.",parent=self.root)
        elif kind=="apply":
            done=journal_completed(self.apply_journal) if self.apply_journal else set()
            if self.session:
                self.session.mark_applied(done)
                for rid in self.session.rows:
                    self.table.item(str(rid),values=self.row_values(rid))
                self.select_row()
            if code==0:
                self.progress.configure(maximum=100,value=100)
                self.status.set(f"Renamed or already named: {len(done)} files. Journal saved alongside the plan.")
            else:
                self.applied_failure=True
                self.update_controls()
                self.status.set("Rename interrupted or blocked. Check the journal, then rescan before continuing.")
                messagebox.showwarning("Rename stopped",f"{len(done)} files were recorded as completed. Do not retry blindly. Check Activity log and the journal, then run another scan.\n\n{self.apply_journal}",parent=self.root)

    def close(self):
        if self.busy=="apply":
            messagebox.showinfo("Rename in progress","Wait until the rename operation finishes before closing.",parent=self.root)
            return
        if self.busy=="scan":
            if messagebox.askyesno("Stop scan?","Stop the scan and close Episode Matcher? No videos will be renamed.",parent=self.root,default="no"):
                self.close_after_scan=True
                self.stop()
            return
        if self.busy in {"starting","search"}:
            if not messagebox.askyesno("Close Episode Matcher?","Cancel the current lookup and close?",parent=self.root,default="no"):
                return
        self.root.destroy()


def main():
    import multiprocessing
    multiprocessing.freeze_support()
    worker = len(sys.argv) > 1 and sys.argv[1] in {"--engine-worker", "--self-test", "--check-keychain", "--check-updates"}
    if worker:
        # A Finder windowed build can buffer redirected output. Preserve live
        # progress and saved-plan notifications when re-entered as a worker.
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(line_buffering=True, write_through=True)
        configure_runtime()
        if sys.argv[1] == "--check-updates":
            root = tk.Tk()
            root.withdraw()
            try:
                return updates.probe(root)
            finally:
                root.destroy()
        if sys.argv[1] == "--check-keychain":
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(keychain_check).result()
            print("Keychain check passed.", flush=True)
            return 0
        if sys.argv[1] == "--self-test":
            self_test()
            # Exercise the bundled Tcl/Tk resources and Aqua layout without
            # accessing the user's Keychain or starting a scan.
            root = tk.Tk()
            try:
                app = EpisodeMatcherApp(root, load_credentials=False)
                if FROZEN:
                    assert updates.start()
                    app.set_busy("scan")
                    app.set_busy(None)
                for geometry in ("1120x770", "960x690"):
                    root.geometry(geometry)
                    root.update()
                    for button in (app.rename_button, app.approve_button, app.play_button):
                        assert button.winfo_ismapped(), button.cget("text")
                        assert button.winfo_height() >= button.winfo_reqheight(), button.cget("text")
                        assert button.winfo_width() >= button.winfo_reqwidth(), button.cget("text")
                dialog = SettingsDialog(app)
                root.update()
                assert dialog.save_button.winfo_ismapped()
                dialog.destroy()
                print("GUI layout verified:", root.tk.call("tk", "windowingsystem"), flush=True)
            finally:
                root.destroy()
            return 0
        return engine.main(sys.argv[2:])
    try:
        configure_runtime()
    except (OSError, RuntimeError) as exc:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Episode Matcher could not start", str(exc), parent=root)
        root.destroy()
        return 1
    root=tk.Tk()
    EpisodeMatcherApp(root)
    root.mainloop()
    return 0


if __name__=="__main__":
    sys.exit(main())

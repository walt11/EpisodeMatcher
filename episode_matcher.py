#!/usr/bin/env python3
"""Local, conservative TV episode matching for MakeMKV output."""
import argparse
import collections
import errno
import getpass
import gc
import html
import hashlib
import json
import math
import os
import platform
from pathlib import Path
import re
import shutil
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

VERSION = "1.3.0"
SUPPORTED_PLAN_VERSIONS = {"1.0.0", "1.1.0", "1.2.0", "1.2.1", "1.2.2", "1.2.3", VERSION}
TMDB = "https://api.themoviedb.org/3"
ATTRIBUTION = "This product uses the TMDB API but is not endorsed or certified by TMDB."
EP_RE = re.compile(r"(?i)S(\d{1,3})E(\d{1,4})(?!\d)")
TEXT_CODECS = {"subrip", "ass", "ssa", "webvtt", "mov_text", "text"}
LANGS = {"en": {"en", "eng"}, "es": {"es", "spa"}, "fr": {"fr", "fra", "fre"},
         "de": {"de", "deu", "ger"}, "it": {"it", "ita"}, "ja": {"ja", "jpn"},
         "pt": {"pt", "por"}, "nl": {"nl", "nld", "dut"}}
MAX_DOWNLOAD = 5_000_000
KEYCHAIN_SERVICE = "EpisodeMatcher.OpenSubtitles"
KEYCHAIN_ACCOUNT = "credentials"


def fail(message):
    raise ValueError(message)


def json_write(path, obj):
    with Path(path).open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def json_read(path):
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)


class APIHTTPError(ValueError):
    def __init__(self, status, operation=None, detail=None):
        self.status = status
        where = f" during {operation}" if operation else ""
        suffix = f"; {detail}" if detail else "; check credentials, quota, and service status"
        super().__init__(f"API request failed (HTTP {status}){where}{suffix}")


def valid_https_url(url):
    try:
        p = urllib.parse.urlsplit(url)
        return (p.scheme == "https" and bool(p.hostname) and p.port in (None, 443)
                and p.username is None and p.password is None)
    except ValueError:
        return False


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Allow canonical API GET redirects without sending secrets to a new origin."""
    def __init__(self, authenticated):
        self.authenticated = authenticated

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not valid_https_url(newurl) or req.get_method() != "GET":
            return None
        if self.authenticated:
            old = urllib.parse.urlsplit(req.full_url)
            new = urllib.parse.urlsplit(newurl)
            # A canonical query (or trailing slash) redirect stays on the
            # very same HTTPS hostname and endpoint. Never forward API
            # headers to a different hostname or an unrelated path.
            if old.hostname != new.hostname or old.path.rstrip("/") != new.path.rstrip("/"):
                return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url, headers=None, payload=None, raw=False):
    if not valid_https_url(url):
        fail("Refusing unsafe or non-HTTPS API URL")
    headers = dict(headers or {})
    if raw and (payload is not None or any(k.lower() not in {"user-agent", "accept"} for k in headers)):
        fail("Subtitle file transfers must not include credentials or request bodies.")
    if payload is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, headers=headers,
                                 data=None if payload is None else json.dumps(payload).encode())
    # Do not include query strings, signed download URLs or credentials in errors.
    operation = "subtitle file transfer" if raw else f"{req.get_method()} {urllib.parse.urlsplit(url).path}"
    try:
        # The app User-Agent on the temporary file GET is not a credential.
        # Allow HTTPS file/CDN redirects with that public header only.
        opener = urllib.request.build_opener(SafeRedirect(bool(headers) and not raw))
        with opener.open(req, timeout=45) as res:
            if not valid_https_url(res.geturl()):
                fail("Refusing unsafe or non-HTTPS response")
            data = res.read(MAX_DOWNLOAD + 1)
            if len(data) > MAX_DOWNLOAD:
                fail("API response unexpectedly large")
    except urllib.error.HTTPError as e:
        detail = None
        if raw:
            # Safe diagnostics: no signed URL path, query, cookies or response body.
            host = urllib.parse.urlsplit(e.geturl() or url).hostname or "unknown"
            challenge = e.headers.get("cf-mitigated", "") if e.headers else ""
            ray = e.headers.get("cf-ray", "") if e.headers else ""
            detail = f"download host {host}"
            if ray and re.fullmatch(r"[a-zA-Z0-9-]{1,80}", ray):
                detail += f", request ID {ray}"
            if challenge.casefold() == "challenge":
                detail += "; service returned a browser challenge; use an authorized local subtitle or contact OpenSubtitles"
            else:
                detail += "; file transfer denied or unavailable; no automatic retry"
        raise APIHTTPError(e.code, operation, detail) from None
    except urllib.error.URLError as e:
        fail(f"Network request failed during {operation}: {e.reason}")
    return data if raw else json.loads(data)


def opensubtitles_query(params):
    # OpenSubtitles returns HTTP 301 unless keys are alphabetical and
    # values are lowercase; use the canonical URL before issuing requests.
    return urllib.parse.urlencode(sorted((key, str(value).lower()) for key, value in params.items()))


def tmdb(endpoint, **params):
    token = os.environ.get("TMDB_TOKEN")
    key = os.environ.get("TMDB_API_KEY")
    if not token and not key:
        fail("Set TMDB_TOKEN (API Read Access Token) or TMDB_API_KEY.")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    else:
        params["api_key"] = key
    return request(TMDB + endpoint + "?" + urllib.parse.urlencode(params), headers)


def cmd_search(a):
    found = tmdb("/search/tv", query=a.query, language="en-US")
    for r in found.get("results", [])[:20]:
        print(f"{r['id']:>8}  {r.get('name')} ({str(r.get('first_air_date') or '')[:4] or '?'})")
    print(ATTRIBUTION)


def tmdb_season(show_id, season_number):
    show = tmdb(f"/tv/{show_id}", language="en-US")
    season = tmdb(f"/tv/{show_id}/season/{season_number}", language="en-US")
    data = {"poster": show.get("poster_path"), "show": show["name"], "year": str(show.get("first_air_date") or "")[:4],
            "tmdb_id": show_id, "season": season_number, "attribution": ATTRIBUTION,
            "episodes": [{"episode": e["episode_number"], "title": e["name"],
                          "air_date": e.get("air_date"), "overview": e.get("overview"), "still": e.get("still_path"),
                          "runtime": e.get("runtime"), "tmdb_episode_id": e["id"]}
                         for e in season["episodes"]]}
    return validate_metadata(data)


def cmd_metadata(a):
    data = tmdb_season(a.show_id, a.season)
    json_write(a.out, data)
    print(f"Saved {len(data['episodes'])} episodes: {a.out}\n{ATTRIBUTION}")


def validate_metadata(data):
    if not isinstance(data["show"], str) or not data["show"].strip():
        fail("Metadata requires a show name")
    if type(data["season"]) != int or not 0 <= data["season"] <= 999:
        fail("Invalid season number")
    seen = set()
    for ep in data["episodes"]:
        n = ep["episode"]
        if type(n) != int or not 0 <= n <= 9999 or n in seen or not isinstance(ep["title"], str):
            fail("Invalid or duplicate episode in metadata")
        seen.add(n)
    if not seen:
        fail("Metadata contains no episodes")
    return data


def clean_name(s):
    s = unicodedata.normalize("NFC", str(s))
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", s).strip(" .")
    return s or "Untitled"


def episode_code(meta, n):
    return f"S{meta['season']:02d}E{n:02d}"


def show_name(meta):
    year = str(meta.get("year") or "")
    return clean_name(meta["show"] + (f" ({year})" if re.fullmatch(r"\d{4}", year) else ""))


def destination(meta, ep, source, root=None):
    name = show_name(meta)
    prefix = f"{name} - {episode_code(meta, ep['episode'])} - "
    title = clean_name(ep["title"])
    # Keep components safely below typical filesystem byte limits.
    if len(prefix.encode()) > 180:
        prefix = clean_name(name.encode()[:120].decode("utf-8", "ignore")) + f" - {episode_code(meta, ep['episode'])} - "
    title = title.encode()[:max(8, 230 - len(prefix.encode()))].decode("utf-8", "ignore").rstrip(" .")
    filename = prefix + (title or "Untitled") + source.suffix.lower()
    return (root / name / f"Season {meta['season']:02d}" if root else source.parent) / filename


def subtitle_tokens(text):
    text = text.replace("\ufeff", "").replace("\\N", " ").replace("\\n", " ")
    text = re.sub(r"(?im)^\s*(?:\d+\s*$|WEBVTT.*$|[^\n]*-->[^\n]*$)", " ", text)
    text = re.sub(r"(?im)^\s*(?:NOTE|STYLE|REGION)(?:\s[^\n]*)?\n.*?(?=\n\s*\n|\Z)", " ", text)
    text = re.sub(r"<[^>]*>|\{[^}]*\}|\[[^\]]*\]|\([^)]*\)", " ", html.unescape(text))
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"(?<=\w)['’](?=\w)", "", text)
    return re.findall(r"[^\W_]+", text, flags=re.UNICODE)


def grams(tokens, n=3):
    return set(zip(*(tokens[i:] for i in range(n))))


def read_subtitle(path):
    b = path.read_bytes()
    if len(b) > MAX_DOWNLOAD:
        fail(f"Subtitle too large: {path}")
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return b.decode(enc)
        except UnicodeError:
            pass
    fail(f"Cannot decode subtitle: {path}")


def reference_index(folder, meta, choices=None):
    valid = {e["episode"] for e in meta["episodes"]}
    refs = collections.defaultdict(list)
    for p in sorted(Path(folder).rglob("*")):
        if not p.is_file() or p.suffix.lower() not in {".srt", ".vtt", ".txt"}:
            continue
        matches = EP_RE.findall(p.name)
        if len(matches) != 1:
            continue
        s, n = map(int, matches[0])
        if s != meta["season"] or n not in valid:
            continue
        chosen = (choices or {}).get(n)
        if chosen and p.name != f"{episode_code(meta,n)}.selected.{chosen}.srt":
            continue
        if not chosen and ".selected." in p.name:
            continue
        g = grams(subtitle_tokens(read_subtitle(p)))
        if len(g) >= 80:
            refs[n].append((p.name, g))
    docfreq = collections.Counter()
    for variants in refs.values():
        docfreq.update(set().union(*(g for _, g in variants)))
    return dict(refs), docfreq


def rank(tokens, refs, docfreq, meta, duration, method):
    q = grams(tokens)
    results = []
    for ep in meta["episodes"]:
        n = ep["episode"]
        runtime = ep.get("runtime")
        if isinstance(runtime, (int, float)) and runtime > 0 and duration > 0:
            diff = abs(duration / 60 - runtime)
            rscore = max(0, 1 - diff / max(5, runtime * .20))
        else:
            diff, rscore = None, 0
        best = {"episode": n, "title": ep["title"], "score": round(0.20*rscore, 4),
                "coverage": 0, "unique_hits": 0, "hits": 0, "query_grams": len(q),
                "runtime_difference_min": None if diff is None else round(diff, 2),
                "reference": None, "method": "runtime only"}
        for name, ref in refs.get(n, []):
            hit = q & ref
            unique = sum(docfreq[g] == 1 for g in hit)
            coverage = len(hit) / max(1, len(q))
            unique_cov = unique / max(1, len(q))
            # Runtime contributes at most 3 points with real dialogue evidence.
            score = min(1, .72*coverage + .25*unique_cov + .03*rscore)
            candidate = {**best, "score": round(score, 4), "coverage": round(coverage, 4),
                         "unique_hits": unique, "hits": len(hit), "reference": name, "method": method}
            # Prefer content evidence to a runtime-only suggestion.
            if hit and (best["reference"] is None or candidate["score"] > best["score"]):
                best = candidate
        results.append(best)
    return sorted(results, key=lambda x: (-x["score"], -x["unique_hits"], x["episode"]))


def classify(candidates, complete, duration):
    if not candidates:
        return "unmatched", "No episodes in metadata"
    top = candidates[0]
    margin = top["score"] - (candidates[1]["score"] if len(candidates) > 1 else 0)
    if not top["reference"] or top["unique_hits"] < 12:
        return "unmatched", "No strong dialogue evidence; runtime alone is not identification"
    if not complete:
        return "review", "Reference coverage is incomplete for the season"
    if not duration or duration < 300:
        return "review", "Missing or unusually short video runtime"
    if top["runtime_difference_min"] is not None and top["runtime_difference_min"] > max(7, duration / 60 * .20):
        return "review", "Runtime differs substantially; possible bonus or combined episode"
    audio = top["method"] == "audio"
    min_score, min_cov, min_margin = (.34, .36, .12) if audio else (.60, .65, .20)
    if (top["score"] >= min_score and top["coverage"] >= min_cov and
            top["unique_hits"] >= (55 if audio else 100) and top["query_grams"] >= 150
            and margin >= min_margin):
        return "high", "Distinctive dialogue match and clear lead"
    return "review", "Dialogue evidence below conservative threshold or close alternatives"


def run_command(args, timeout=1800):
    r = subprocess.run(args, capture_output=True, timeout=timeout, check=False)
    if r.returncode:
        raise RuntimeError(f"{args[0]} failed: {r.stderr.decode(errors='replace')[-600:]}")
    return r.stdout


class MediaStreams(list):
    """Keep stream selection compatible with the CLI while providing container hints."""


def probe(path):
    obj = json.loads(run_command(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-show_chapters",
                                  "-of", "json", str(path)], 120))
    try:
        duration = float(obj.get("format", {}).get("duration", 0))
        if not math.isfinite(duration):
            duration = 0
    except (TypeError, ValueError):
        duration = 0
    streams = MediaStreams(obj.get("streams", []))
    chapters = obj.get("chapters", [])
    streams.chapters = len(chapters)
    streams.titles = [str(item.get("tags", {}).get("title", ""))[:200]
                      for item in [obj.get("format", {}), *chapters[:100]]]
    return duration, streams


def select_stream(streams, kind, language, text_only=False):
    aliases = LANGS.get(language, {language})
    options = [s for s in streams if s.get("codec_type") == kind
               and (not text_only or s.get("codec_name") in TEXT_CODECS)]
    def tag(s):
        return str(s.get("tags", {}).get("language", "und")).lower()
    preferred = [s for s in options if tag(s) in aliases]
    unknown = [s for s in options if tag(s) in {"", "und", "none"}]
    # Avoid forced-only and commentary tracks when possible.
    options = preferred or unknown
    options.sort(key=lambda s: (bool(s.get("disposition", {}).get("forced")),
                                bool(s.get("disposition", {}).get("comment")),
                                "commentary" in str(s.get("tags", {}).get("title", "")).lower(),
                                not bool(s.get("disposition", {}).get("default"))))
    return options[0] if options else None


def extract_sub(path, streams, language, samples=None, duration=0):
    stream = select_stream(streams, "subtitle", language, True)
    if not stream:
        return []
    out = run_command(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
                       "-map", f"0:{stream['index']}", "-c:s", "srt", "-f", "srt", "pipe:1"])
    text = out.decode("utf-8", errors="replace")
    if samples is not None:
        from evidence import subtitle_samples
        cues, removed = subtitle_samples(text, duration)
        samples.extend(cues)
        if removed:
            print(f"Skipped {removed} possible intro or credit cues.")
        if cues:
            return [word for _, words in cues for word in words]
    return subtitle_tokens(text)


def choose_audio_device(requested):
    if requested == "auto":
        return "mps" if sys.platform == "darwin" and platform.machine().lower() in {"arm64", "aarch64"} else "cpu"
    if requested not in {"mps", "cpu"}:
        fail(f"Unsupported audio device: {requested}")
    return requested


class Audio:
    def __init__(self, model, device="auto"):
        self.model_name = model
        self.device = choose_audio_device(device)
        self.model = None

    def _make_model(self):
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise RuntimeError("Audio matching requires pip install -r requirements-audio.txt")
        compute_type = "float16" if self.device == "mps" else "int8"
        print(f"    Loading Whisper model ({self.model_name}, {self.device.upper()}, {compute_type})...", flush=True)
        options = {}
        if os.environ.get("EM_THREADS"):
            options["cpu_threads"] = min(16,max(1,int(os.environ["EM_THREADS"])))
        if os.environ.get("EM_DESKTOP"):
            from desktop import model_space
            model_space(self.model_name)
        return WhisperModel(self.model_name, device=self.device, compute_type=compute_type, **options)

    def _infer(self, waveform, language):
        if self.model is None:
            self.model = self._make_model()
        segments, _ = self.model.transcribe(waveform, language=language, beam_size=3,
                                            vad_filter=True, condition_on_previous_text=False)
        # Faster-whisper yields segments lazily, so inference errors can
        # happen while iterating. Materialize the entire sample before
        # returning any text, to avoid duplicate partial results on retry.
        parts = list(segments)
        self.last_segments = [(getattr(part, "start", 0), part.text) for part in parts]
        return " ".join(s.text for s in parts)

    def _transcribe_waveform(self, waveform, language):
        try:
            return self._infer(waveform, language)
        except Exception as exc:
            if self.device != "mps":
                raise
            print(f"    MPS unavailable or failed ({type(exc).__name__}: {exc}). Falling back to CPU for this and subsequent samples.", flush=True)
            self.model = None
            self.device = "cpu"
        # Release references to the failed GPU model before creating a CPU
        # model. The original exception is out of scope here.
        gc.collect()
        return self._infer(waveform, language)

    def transcribe(self, path, streams, duration, language, seconds, fractions=(.23,.50,.77), samples=None):
        track = select_stream(streams, "audio", language)
        if not track or duration <= 0:
            return []
        try:
            import numpy as np
        except ImportError:
            raise RuntimeError("Audio matching requires numpy. Run: python -m pip install -r requirements-audio.txt")
        length = min(seconds, duration / 4)
        offsets = [max(0, min(duration-length, duration*f-length/2)) for f in fractions]
        tokens = []
        for idx, off in enumerate(offsets, 1):
            print(f"    Transcribing audio sample {idx}/{len(offsets)} ({self.device.upper()})...", flush=True)
            started = time.perf_counter()
            pcm = run_command(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(off),
                               "-i", str(path), "-t", str(length), "-map", f"0:{track['index']}",
                               "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                               "-f", "s16le", "pipe:1"])
            if not pcm:
                continue
            if len(pcm) % 2:
                fail("FFmpeg returned incomplete PCM samples")
            # Whisper accepts a 16 kHz mono float32 waveform directly.
            # Decode in FFmpeg rather than passing a WAV filename to PyAV.
            # This avoids the PyAV 19 metadata_errors incompatibility.
            waveform = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
            waveform *= np.float32(1.0 / 32768.0)
            self.last_segments = []
            sample = subtitle_tokens(self._transcribe_waveform(waveform, language))
            if samples is not None:
                if self.last_segments:
                    samples.extend((off+sec, subtitle_tokens(text)) for sec,text in self.last_segments)
                else:
                    samples.append((off, sample))
            tokens.extend(sample)
            print(f"    Sample {idx} complete on {self.device.upper()} in {time.perf_counter()-started:.1f}s.", flush=True)
        print(f"    Transcribed {len(tokens)} dialogue words.", flush=True)
        return tokens


def fingerprint(path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode):
        fail(f"Not a regular file (symlinks rejected): {path}")
    digest = hashlib.sha256()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        for offset in sorted({0, max(0, s.st_size//2-32768), max(0, s.st_size-65536)}):
            stream.seek(offset)
            digest.update(stream.read(65536))
        after = os.fstat(stream.fileno())
    if (s.st_size, s.st_mtime_ns, s.st_ino, s.st_dev) != (after.st_size, after.st_mtime_ns, after.st_ino, after.st_dev):
        fail("File changed during verification")
    return {"size": s.st_size, "mtime_ns": s.st_mtime_ns, "inode": s.st_ino, "device": s.st_dev,
            "sample": digest.hexdigest()}


def unchanged(path, expected):
    current = fingerprint(path)
    if "sample" not in expected:  # legacy journals
        current.pop("sample")
    return current == expected


def paths_for(folder, recursive):
    it = folder.rglob("*") if recursive else folder.iterdir()
    return sorted(p for p in it if p.suffix.lower() == ".mkv" and p.is_file() and not p.is_symlink())


def path_key(path):
    return unicodedata.normalize("NFC", str(path)).casefold()


def name_in_folder(path, cache):
    # A batch can contain dozens of files in the same NAS directory. List
    # each directory once per preflight, then recheck before each move.
    folder = path.parent
    if folder not in cache:
        cache[folder] = {path_key(p) for p in folder.iterdir()} if folder.exists() else set()
    return path_key(path) in cache[folder]


def mark_duplicates(rows):
    claims = collections.defaultdict(list)
    for row in rows:
        if row["status"] in {"high", "review"} and row["candidates"]:
            claims[row["candidates"][0]["episode"]].append(row)
    for n, group in claims.items():
        if len(group) > 1:
            for row in group:
                row["status"] = "review"
                row["reason"] += "; multiple videos claim this episode"


def cmd_scan(a):
    meta = validate_metadata(json_read(a.metadata))
    folder = Path(a.input).resolve(strict=True)
    root = Path(a.output).resolve() if a.output else None
    refs, df = reference_index(a.refs, meta, getattr(a,"choices",None))
    complete = len(refs) == len(meta["episodes"])
    print(f"References: {len(refs)}/{len(meta['episodes'])} episodes; missing references disable high status.")
    if not refs:
        print("WARNING: No usable reference subtitles. Runtime suggestions are review-only.")
    files = paths_for(folder, a.recursive)
    if getattr(a, "selected", None):
        files = [p for p in files if str(p) in a.selected]
    desktop = getattr(a, "desktop", False)
    if not files:
        fail("No MKV files found")
    for binary in ("ffprobe", "ffmpeg"):
        if not shutil.which(binary):
            fail(f"{binary} missing. Install FFmpeg first.")
    audio = Audio(a.model, a.device)
    rows = []
    checkpoint = getattr(a, "checkpoint", None)
    seen = {}
    sizes = collections.Counter(p.stat().st_size for p in files) if desktop else {}
    def remember(row):
        fp = row["fingerprint"]
        if sizes.get(fp["size"],0)>1:
            seen.setdefault((fp["size"],fp["sample"]),row)
        rows.append(row)
    probes = {}
    def inspect(video):
        try:
            return fingerprint(video), probe(video)
        except Exception as exc:
            return exc
    for i, path in enumerate(files, 1):
        print(f"[{i}/{len(files)}] {path.name}", flush=True)
        samples = []
        before = fingerprint(path)
        if checkpoint:
            existing = checkpoint.read(path, before)
            if existing:
                print(f"Restored scan for {path.name}", flush=True)
                remember({**existing, "id": i})
                continue
        prior = seen.get((before["size"],before["sample"]))
        if desktop and prior and before["size"]:
            from operations import full_hash
            if full_hash(Path(prior["source"])) == full_hash(path) and fingerprint(path) == before:
                rows.append({**prior, "id":i, "source":str(path), "fingerprint":before,
                             "signals":list(prior.get("signals",[])), "warnings":[], "status":"review",
                             "reason":f"Duplicate of file {prior['id']} • identical contents"})
                continue
        streams = []
        errors = []
        sidecars = [p.name for p in path.parent.glob(path.stem + ".*")
                    if p != path and p.suffix.lower() in {".srt", ".vtt", ".ass", ".nfo", ".jpg", ".png", ".sub", ".idx"}]
        if sidecars:
            errors.append(("Sidecars available: " if desktop else "Sidecars are not renamed: ") + ", ".join(sidecars))
        duration = 0
        best = rank([], refs, df, meta, duration, "subtitle")
        status, reason = "unmatched", "No dialogue evidence"
        try:
            if desktop and int(os.getenv("EM_PROBES","1")) > 1:
                if path not in probes:
                    from concurrent.futures import ThreadPoolExecutor
                    batch = files[i-1:i-1+min(4,int(os.environ["EM_PROBES"]))]
                    with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                        probes = dict(zip(batch,pool.map(inspect,batch)))
                result = probes.pop(path)
                if isinstance(result,Exception):
                    raise result
                if result[0]!=before:
                    duration,streams=probe(path)
                else:
                    duration,streams=result[1]
            else:
                duration, streams = probe(path)
            best = rank([], refs, df, meta, duration, "subtitle")
            if refs:
                try:
                    tokens = extract_sub(path, streams, a.language, samples if desktop else None, duration)
                    if tokens:
                        best = rank(tokens, refs, df, meta, duration, "subtitle")
                except Exception as e:
                    errors.append(f"Subtitle extraction: {e}")
                status, reason = classify(best, complete, duration)
                if a.audio == "always" or (a.audio == "auto" and status != "high"):
                    try:
                        audio_samples = []
                        tokens = audio.transcribe(path, streams, duration, a.language, a.sample_seconds, samples=audio_samples)
                        if desktop and duration >= 300 and audio_samples:
                            first = rank(tokens, refs, df, meta, duration, "audio")
                            if classify(first, True, duration)[0] != "high" or (best[0]["unique_hits"]>=35 and first[0]["episode"] != best[0]["episode"]):
                                print("Checking two additional dialogue sections…", flush=True)
                                audio.transcribe(path, streams, duration, a.language,
                                                          min(a.sample_seconds, duration*.10),
                                                          (.365, .635), audio_samples)
                                audio_samples.sort()
                                tokens = [w for _, part in audio_samples for w in part]
                        if tokens:
                            alternate = rank(tokens, refs, df, meta, duration, "audio")
                            astatus, areason = classify(alternate, complete, duration)
                            priority = {"unmatched": 0, "review": 1, "high": 2}
                            conflict = (best[0]["episode"] != alternate[0]["episode"]
                                        and best[0]["unique_hits"] >= 35 and alternate[0]["unique_hits"] >= 35)
                            if (priority[astatus], alternate[0]["score"]) > (priority[status], best[0]["score"]):
                                best, status, reason = alternate, astatus, areason
                                samples = audio_samples
                            if conflict:
                                status, reason = "review", "Subtitle and audio identify different episodes"
                    except Exception as e:
                        errors.append(f"Audio: {e}")
            if fingerprint(path) != before:
                status, reason = "unmatched", "Source changed during analysis"
        except Exception as e:
            errors.append(str(e))
            status, reason = "unmatched", "Could not inspect file"
        row = {"id": i, "source": str(path), "fingerprint": before, "duration_seconds": round(duration, 2),
               "status": status, "reason": reason, "candidates": best, "warnings": errors}
        if desktop:
            row["inspected"] = reason not in {"Could not inspect file", "Source changed during analysis"}
            from evidence import annotate
            annotate(row, samples, refs, df, meta, a.refs)
            from evidence import signals
            signals(row, streams, meta)
            if checkpoint and fingerprint(path) == before and reason != "Could not inspect file":
                checkpoint.save(path, row)
        remember(row)
    mark_duplicates(rows)
    episodes = {e["episode"]: e for e in meta["episodes"]}
    for row in rows:
        if row["candidates"]:
            ep = episodes[row["candidates"][0]["episode"]]
            row["proposed_destination"] = str(destination(meta, ep, Path(row["source"]), root))
            dest = Path(row["proposed_destination"])
            if os.path.lexists(dest) and dest != Path(row["source"]):
                row["status"], row["reason"] = "review", row["reason"] + "; destination exists"
    if desktop:
        from evidence import reconcile
        reconcile(rows)
    plan = {"version": VERSION, "metadata": meta, "input": str(folder), "output": str(root) if root else None,
            "reference_count": len(refs), "rows": rows}
    json_write(a.plan, plan)
    show_plan(plan)
    print(f"\nDry run complete. No videos renamed. Plan: {a.plan}")


def show_plan(plan):
    meta = plan["metadata"]
    print(f"\n{show_name(meta)} / Season {meta['season']:02d}")
    print(" ID  Status      Score  Proposed episode / Source")
    for row in plan["rows"]:
        top = row["candidates"][0] if row["candidates"] else None
        label = f"{episode_code(meta, top['episode'])} {top['title']}" if top else "—"
        score = f"{100*top['score']:5.1f}" if top else "  —  "
        print(f"{row['id']:3}  {row['status']:10} {score}  {label} / {Path(row['source']).name}")
        print(f"     {row['reason']}")
        if len(row["candidates"]) > 1:
            next_ = row["candidates"][1]
            print(f"     Runner-up: {episode_code(meta, next_['episode'])} ({100*next_['score']:.1f})")
        for warning in row.get("warnings", []):
            print(f"     Warning: {warning}")
    print("Scores are heuristic similarity scores, not calibrated probabilities.")


def parse_approvals(values):
    approvals = {}
    for v in values:
        m = re.fullmatch(r"(\d+)=E?(\d+)", v, re.I)
        if not m:
            fail(f"Invalid approval {v}; use ROW=E##")
        row, ep = map(int, m.groups())
        if row in approvals:
            fail("Duplicate approval row")
        approvals[row] = ep
    return approvals


def actions_for(plan, approvals, only_approved=False, name_for=None, allow_copy=False, reloaded=False):
    meta = validate_metadata(plan["metadata"])
    episodes = {e["episode"]: e for e in meta["episodes"]}
    allowed = {r["id"] for r in plan["rows"]}
    if set(approvals)-allowed:
        fail("Unknown row ID in approval")
    folder = Path(plan["input"])
    root = Path(plan["output"]) if plan["output"] else None
    selected = []
    for row in plan["rows"]:
        rid = row["id"]
        if rid in approvals:
            n = approvals[rid]
        elif row["status"] == "high" and not only_approved:
            n = row["candidates"][0]["episode"]
        else:
            continue
        if n not in episodes:
            fail(f"Row {rid}: episode not in season metadata")
        source = Path(row["source"])
        in_output = reloaded and root and source.is_relative_to(root)
        if not source.is_absolute() or not (source.is_relative_to(folder) or in_output) or source.suffix.lower() != ".mkv":
            fail(f"Row {rid}: unexpected source path")
        dest = destination(meta, episodes[n], source, root)
        if name_for:
            dest = dest.with_name(name_for(episodes[n]))
        selected.append((row, n, source, dest))
    names = {}
    seen_source, seen_dest, seen_episode = set(), set(), set()
    for row, n, source, dest in selected:
        if n in seen_episode or path_key(dest) in seen_dest or path_key(source) in seen_source:
            fail("Conflicting source, destination, or episode assignments. Use --only-approved and resolve duplicates.")
        seen_episode.add(n)
        seen_dest.add(path_key(dest))
        seen_source.add(path_key(source))
        if not unchanged(source, row["fingerprint"]):
            fail(f"Source changed since scan: {source}; rescan before applying")
        if source.resolve() != source:
            fail(f"Source path traverses a symlink: {source}")
        if dest == source:
            continue
        if dest.resolve() != dest:
            fail(f"Destination path traverses a symlink: {dest}")
        if os.path.lexists(dest):
            fail(f"Destination already exists: {dest}")
        # Case-insensitive collisions are rejected even on case-sensitive storage.
        if name_in_folder(dest, names):
            fail(f"Case-insensitive destination collision: {dest}")
        ancestor = dest.parent
        while not ancestor.exists():
            ancestor = ancestor.parent
        if not allow_copy and ancestor.stat().st_dev != source.stat().st_dev:
            fail(f"Destination is on a different filesystem: {dest}. Rename in place instead.")
    return selected


class UnsupportedMove(ValueError):
    """The filesystem cannot publish a name without replacing an existing file."""


def exclusive_rename(source, dest):
    """macOS renamex_np refuses collisions in the filesystem operation itself."""
    if sys.platform != "darwin":
        raise OSError(errno.ENOTSUP, "Exclusive rename unavailable")
    import ctypes
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    # Darwin sys/stdio.h: RENAME_EXCL | RENAME_NOFOLLOW_ANY
    if rename(os.fsencode(source), os.fsencode(dest), 0x04 | 0x10):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(source), None, str(dest))


def safe_move(source, dest, expected):
    if not unchanged(source, expected):
        fail(f"Source changed before move: {source}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.resolve() != dest or source.resolve() != source:
        fail("Symlink path appeared before move")
    if os.path.lexists(dest):
        raise FileExistsError(errno.EEXIST, "Destination already exists", str(dest))
    unsupported = {errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS}
    try:
        exclusive_rename(source, dest)
    except OSError as exc:
        if exc.errno not in unsupported:
            raise
    else:
        if not unchanged(dest, expected):
            fail(f"Rename completed but verification failed. Inspect {dest} before continuing.")
        return "exclusive rename"

    # Only try a second method after a definite unsupported-operation response.
    if dest.resolve() != dest or source.resolve() != source or not unchanged(source, expected):
        fail("Path or source changed before move")
    try:
        os.link(source, dest, follow_symlinks=False)
    except OSError as exc:
        if exc.errno not in unsupported | {errno.EPERM}:
            raise
        raise UnsupportedMove("This volume lacks exclusive rename and hard link support.") from exc
    if not unchanged(dest, expected) or not unchanged(source, expected):
        fail(f"Source changed during hard-link operation; both names retained: {source}, {dest}")
    source.unlink()
    return "hard link"


def cmd_apply(a):
    plan = json_read(a.plan)
    if plan["version"] not in SUPPORTED_PLAN_VERSIONS:
        fail("Unsupported plan version")
    approvals = parse_approvals(a.approve)
    actions = actions_for(plan, approvals, a.only_approved)
    for row, n, source, dest in actions:
        print(f"Row {row['id']} [{'explicit approval' if row['id'] in approvals else 'high'}]:\n  {source}\n  -> {dest}")
    print(f"{len(actions)} selected, {len(plan['rows'])-len(actions)} skipped.")
    if not a.execute:
        print("Dry run. Add --execute to perform only the listed changes.")
        return
    if not actions:
        return
    journal = Path(a.journal or (str(a.plan) + ".journal.jsonl"))
    with journal.open("x", encoding="utf-8") as f:
        def record(obj):
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        for row, n, source, dest in actions:
            entry = {"row": row["id"], "source": str(source), "destination": str(dest),
                     "fingerprint": row["fingerprint"]}
            if source == dest:
                record({**entry, "state": "already named"})
                continue
            record({**entry, "state": "intent"})
            try:
                safe_move(source, dest, row["fingerprint"])
            except Exception as e:
                record({**entry, "state": "failed", "error": str(e)})
                raise
            record({**entry, "state": "renamed"})
    print(f"Finished. Audit/recovery journal: {journal}")


def mac_keychain():
    """Only select Apple's native Keychain backend; never a plaintext fallback."""
    if sys.platform != "darwin":
        return None
    try:
        from keyring.backends.macOS import Keyring
        return Keyring()
    except (ImportError, RuntimeError, OSError):
        print("macOS Keychain unavailable. Install it with: python -m pip install keyring")
        return None


def read_saved_login(backend):
    raw = backend.get_password(KEYCHAIN_SERVICE, KEYCHAIN_ACCOUNT)
    if raw is None:
        return None
    obj = json.loads(raw)
    username, password = obj["username"], obj["password"]
    if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
        fail("Invalid stored login")
    return username, password


def opensubtitles_session(headers):
    base = "https://api.opensubtitles.com/api/v1"
    token = os.environ.get("OPENSUBTITLES_TOKEN")
    if token:
        return base, token
    # Explicit full credentials from environment are authoritative and are
    # never copied into the Keychain. An incomplete override is rejected
    # rather than combining passwords from different accounts.
    username = os.environ.get("OPENSUBTITLES_USERNAME")
    password = os.environ.get("OPENSUBTITLES_PASSWORD")
    if bool(username) != bool(password):
        fail("Set both OPENSUBTITLES_USERNAME and OPENSUBTITLES_PASSWORD, or unset both to use Keychain.")
    backend, saved, entered = None, None, False
    if not username:
        backend = mac_keychain()
        if backend is not None:
            try:
                saved = read_saved_login(backend)
            except Exception:
                print("Could not read the OpenSubtitles Keychain entry; use forget-login or check Keychain access.")
                backend = None  # do not overwrite a record that could not be read
            if saved:
                username, password = saved
                print("Using OpenSubtitles login from macOS Keychain.")
        if not username:
            if not sys.stdin.isatty():
                fail("No saved OpenSubtitles login. Run interactively once, or set the login environment variables.")
            username = input("OpenSubtitles username: ").strip()
            password = getpass.getpass("OpenSubtitles password: ")
            entered = True
    if not username or not password:
        fail("OpenSubtitles username and password are required.")
    try:
        login = request(base + "/login", headers, {"username": username, "password": password})
    except APIHTTPError as exc:
        if exc.status == 401 and saved:
            fail("OpenSubtitles rejected the saved login. Run: python episode_matcher.py forget-login, then retry.")
        raise
    token = login.get("token")
    host = login.get("base_url", "api.opensubtitles.com")
    if host not in {"api.opensubtitles.com", "vip-api.opensubtitles.com"}:
        fail("Unexpected OpenSubtitles API host")
    if not isinstance(token, str) or not token:
        fail("OpenSubtitles did not return a valid session token")
    # Persist only a successful, manually entered login, and only using
    # Apple's native protected credential store. Do not serialize it to any
    # local file, pass it on a shell command line, or include it in logs.
    if entered and backend is not None:
        try:
            backend.set_password(KEYCHAIN_SERVICE, KEYCHAIN_ACCOUNT,
                                 json.dumps({"username": username, "password": password}))
            print("OpenSubtitles login saved in macOS Keychain.")
        except Exception:
            print("Login succeeded, but Keychain could not save it. You may be prompted next time.")
    return "https://" + host + "/api/v1", token


def cmd_login(a):
    key = os.environ.get("OPENSUBTITLES_API_KEY")
    if not key:
        fail("Set OPENSUBTITLES_API_KEY first.")
    if os.environ.get("OPENSUBTITLES_TOKEN"):
        fail("An OpenSubtitles session token is set. Unset OPENSUBTITLES_TOKEN to verify or save an account login.")
    headers = {"Api-Key": key, "User-Agent": "EpisodeMatcher v" + VERSION, "Accept": "application/json"}
    opensubtitles_session(headers)
    print("OpenSubtitles login verified.")


def cmd_forget_login(a):
    backend = mac_keychain()
    if backend is None:
        fail("macOS Keychain is not available; no local login was removed.")
    try:
        if backend.get_password(KEYCHAIN_SERVICE, KEYCHAIN_ACCOUNT) is None:
            print("No saved OpenSubtitles Keychain login found.")
            return
        backend.delete_password(KEYCHAIN_SERVICE, KEYCHAIN_ACCOUNT)
    except Exception:
        fail("Could not remove saved login. Check Keychain access or delete EpisodeMatcher.OpenSubtitles in Keychain Access.")
    print("Saved OpenSubtitles login removed. Environment variables were not changed.")


def cmd_fetch(a):
    meta = validate_metadata(json_read(a.metadata))
    refs = Path(a.refs)
    refs.mkdir(parents=True, exist_ok=True)
    import season_guide as guide
    choices = getattr(a,"choices",{})
    existing_refs, _ = reference_index(refs, meta, choices)
    def needed(n):
        return (1 if n in choices else a.variants) - len(existing_refs.get(n, []))
    if all(needed(ep["episode"])<=0 for ep in meta["episodes"]):
        print("All reference subtitles already cached; no download or login needed.")
        return
    key = os.environ.get("OPENSUBTITLES_API_KEY")
    if not key:
        fail("Set OPENSUBTITLES_API_KEY (official OpenSubtitles application key).")
    headers = {"Api-Key": key, "User-Agent": "EpisodeMatcher v" + VERSION, "Accept": "application/json"}
    identity = guide.parent(meta)
    base, token = opensubtitles_session(headers)
    headers["Authorization"] = "Bearer " + token
    described = guide.describe(meta,refs) if choices else None
    for ep in sorted(meta["episodes"],key=lambda e:e["episode"] not in choices):
        code = episode_code(meta, ep["episode"])
        count = needed(ep["episode"])
        if count<=0:
            continue
        chosen = choices.get(ep["episode"])
        params = {**identity, "season_number": meta["season"],
                  "episode_number": ep["episode"], "languages": a.language,
                  "foreign_parts_only": "exclude", "type": "episode",
                  "order_by": "download_count", "order_direction": "desc"}
        print(f"{code}: searching OpenSubtitles...", flush=True)
        if chosen:
            valid = guide.listings(described,ep["episode"])["entries"]
            if not any(item["id"]==chosen for item in valid):
                fail(f"{code}: selected listing unavailable. Select another file in Episode Guide.")
            results = []
        else:
            results = request(base + "/subtitles?" + opensubtitles_query(params), headers).get("data", [])
        saved = 0
        ids = [chosen] if chosen else []
        for result in results:
            attr = result.get("attributes", {})
            detail = attr.get("feature_details", {})
            if (str(detail.get("season_number")) != str(meta["season"])
                    or str(detail.get("episode_number")) != str(ep["episode"])
                    or not guide.same_series(detail,identity)
                    or attr.get("foreign_parts_only") or attr.get("language") != a.language):
                continue
            files = attr.get("files", [])
            if len(files) != 1:
                continue
            fid = files[0].get("file_id")
            if not isinstance(fid, int):
                continue
            title = detail.get("title") or detail.get("movie_name") or ""
            base_title,part = guide.split_title(ep["title"])
            label = guide.label(title, files[0].get("file_name") or "", attr.get("release") or "")
            if label in {"Possible combined release","Conflicting part labels"}:
                continue
            if part and label!=f"Part {part}":
                continue
            if meta.get("maze_id") and title:
                listed = normalized_title(guide.split_title(title)[0])
                expected = normalized_title(base_title)
                if listed not in {expected, normalized_title(meta["show"])+" "+expected}:
                    continue
            ids.append(fid)
        for fid in ids:
            path = refs / (f"{code}.selected.{fid}.srt" if chosen else f"{code}.{fid}.srt")
            if path.exists():
                continue
            download = request(base + "/download", headers, {"file_id": fid, "sub_format": "srt"})
            remaining = download.get("remaining")
            print(f"{code}: download link issued; remaining quota: {remaining if remaining is not None else '?'}", flush=True)
            # OpenSubtitles' official Python example sets the same app User-Agent
            # on the temporary URL. Do not send the API key or bearer token.
            raw = request(download["link"], {"User-Agent": headers["User-Agent"]}, raw=True)
            text = raw.decode("utf-8-sig")
            if "-->" not in text or len(grams(subtitle_tokens(text))) < 80:
                print(f"{code}: rejected unsuitable reference")
            else:
                with path.open("x", encoding="utf-8") as f:
                    f.write(text)
                saved += 1
                print(f"{code}: saved {path.name}", flush=True)
            if str(remaining) == "0":
                print("Download quota exhausted. Existing references are retained; retry after the quota resets.", flush=True)
                return
            if saved >= count:
                break
        if saved < count:
            print(f"{code}: only {saved} new usable reference(s); add authorized local subtitles if missing.")


def cmd_review(a):
    plan = json_read(a.plan)
    show_plan(plan)
    if a.all:
        for row in plan["rows"]:
            print(f"\nRow {row['id']}: {row['source']}")
            for c in row["candidates"]:
                print(f"  {episode_code(plan['metadata'], c['episode'])} {c['title']}: {100*c['score']:.1f}, "
                      f"coverage {100*c['coverage']:.1f}%, unique phrases {c['unique_hits']}, {c['method']}")


def normalized_title(value):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold()))


def choose_show(query, interactive):
    # An optional year (e.g. "The Office (2005)") can disambiguate remakes.
    match = re.fullmatch(r"(.*?)\s*\((\d{4})\)\s*", query)
    title, year = (match.group(1), match.group(2)) if match else (query, None)
    found = tmdb("/search/tv", query=title, language="en-US")
    results = [r for r in found.get("results", []) if isinstance(r.get("id"), int)]
    if year:
        results = [r for r in results if str(r.get("first_air_date") or "")[:4] == year]
    if not results:
        fail("No matching shows found. Check the title and optional year.")
    exact = [r for r in results if normalized_title(r.get("name") or "") == normalized_title(title)]
    if len(exact) == 1:
        return exact[0]
    candidates = (exact or results)[:20]
    print("\nSelect the correct show:")
    for i, r in enumerate(candidates, 1):
        print(f"  {i}. {r.get('name', '?')} ({str(r.get('first_air_date') or '')[:4] or '?'}) — TMDB {r['id']}")
    if not interactive:
        fail("Ambiguous show. Use --show-id or specify the title with its first-air year.")
    while True:
        value = input("Show number (or Enter to cancel): ").strip()
        if not value:
            fail("No show selected")
        if value.isdigit() and 1 <= int(value) <= len(candidates):
            return candidates[int(value)-1]
        print("Please enter a number from the list.")


def parse_folder_input(value):
    value = value.strip()
    original = Path(value).expanduser()
    if original.is_dir():
        return original.resolve()
    # Finder drag-and-drop into a Terminal prompt may insert shell escapes.
    try:
        parts = shlex.split(value)
        if len(parts) == 1 and Path(parts[0]).expanduser().is_dir():
            return Path(parts[0]).expanduser().resolve()
    except ValueError:
        pass
    fail(f"Folder does not exist: {value}")


def cmd_run(a):
    interactive = sys.stdin.isatty()
    print(f"Episode Matcher {VERSION} — automatic setup and scan\n")
    if a.show_id:
        chosen_id = a.show_id
    else:
        query = a.show or input("TV show name: ").strip()
        if not query:
            fail("TV show name is required")
        chosen = choose_show(query, interactive)
        chosen_id = chosen["id"]
        print(f"Selected: {chosen.get('name')} ({str(chosen.get('first_air_date') or '')[:4] or '?'})")
    season = a.season if a.season is not None else int(input("Season number: ").strip())
    if not 0 <= season <= 999:
        fail("Invalid season number")
    folder = parse_folder_input(a.input or input("Folder containing MKV files (drag from Finder): "))
    if not paths_for(folder, not a.top_level_only):
        fail("No MKV files found in the selected folder")
    if a.language not in {"en", "es", "fr", "de", "it", "ja", "pt", "nl"} and not re.fullmatch(r"[a-z]{2,3}", a.language):
        fail("Use a lowercase language code, e.g. en")
    cache = Path(a.cache_dir).expanduser().resolve() / f"tmdb-{chosen_id}" / f"season-{season:02d}"
    refs = cache / f"refs-{a.language}"
    refs.mkdir(parents=True, exist_ok=True)
    metadata = cache / "season.json"
    if not metadata.exists():
        print("\n[1/3] Retrieving season metadata...")
        cmd_metadata(argparse.Namespace(show_id=chosen_id, season=season, out=metadata))
    else:
        print("\n[1/3] Using cached season metadata.")
    meta = validate_metadata(json_read(metadata))
    if (meta.get("tmdb_id"), meta.get("season")) != (chosen_id, season):
        fail("Cached metadata does not match the chosen series/season")
    print(f"Show: {show_name(meta)} — Season {season:02d} ({len(meta['episodes'])} episodes)")
    print("\n[2/3] Preparing reference subtitles...")
    try:
        cmd_fetch(argparse.Namespace(metadata=metadata, refs=refs, language=a.language, variants=1))
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, EOFError) as e:
        print(f"WARNING: Reference retrieval stopped: {e}")
        print(f"Continuing with cached/local references in {refs}. Incomplete coverage prevents high-confidence renames.")
    usable_refs, _ = reference_index(refs, meta)
    if not usable_refs:
        fail(f"No usable reference subtitles found in {refs}. Resolve the subtitle download issue or add local reference subtitles before scanning.")
    runs = cache / "runs"
    runs.mkdir(exist_ok=True)
    run_path = Path(tempfile.mkdtemp(prefix="scan-", dir=runs))
    planpath = run_path / "rename-plan.json"
    print("\n[3/3] Scanning MKV files...")
    cmd_scan(argparse.Namespace(input=folder, metadata=metadata, refs=refs, plan=planpath,
                                output=a.output, recursive=not a.top_level_only, language=a.language,
                                audio=a.audio, model=a.model, device=a.device, sample_seconds=a.sample_seconds))
    plan = json_read(planpath)
    highs = [r for r in plan["rows"] if r["status"] == "high"]
    uncertain = [r for r in plan["rows"] if r["status"] != "high"]
    print(f"\nResults: {len(highs)} high-confidence; {len(uncertain)} require manual review.")
    print(f"Saved plan: {planpath}")
    if a.dry_run or (not interactive and not a.execute_high):
        print("Dry run only. No videos renamed.")
        return
    if not highs and not uncertain:
        return
    apply_args = argparse.Namespace(plan=planpath, approve=[], only_approved=False, execute=False, journal=None)
    if not highs:
        print("No high-confidence matches to rename automatically.")
    if uncertain:
        print("Uncertain files will be skipped unless you explicitly approve each one.")
        print(f"To review every candidate later: python episode_matcher.py review --plan {shlex.quote(str(planpath))} --all")
        if not a.execute_high and input("Review uncertain files now? [y/N]: ").strip().casefold() in {"y", "yes"}:
            valid = {ep["episode"] for ep in meta["episodes"]}
            for row in uncertain:
                print(f"\nRow {row['id']}: {row['source']} — {row['reason']}")
                for candidate in row["candidates"][:3]:
                    print(f"  {episode_code(meta, candidate['episode'])}: {candidate['title']} ({100*candidate['score']:.1f})")
                while True:
                    response = input("Manually verified episode number (Enter to skip): ").strip()
                    if not response:
                        break
                    m = re.fullmatch(r"E?(\d+)", response, re.I)
                    if m and int(m.group(1)) in valid:
                        apply_args.approve.append(f"{row['id']}=E{int(m.group(1))}")
                        break
                    print("Enter a valid season episode number or press Enter to skip.")
    if not highs and not apply_args.approve:
        return
    # Print and preflight the exact changes before confirmation.
    cmd_apply(apply_args)
    if a.execute_high or input("Rename only the files listed above? [y/N]: ").strip().casefold() in {"y", "yes"}:
        apply_args.execute = True
        cmd_apply(apply_args)
    else:
        print("No video files were renamed.")


def parser():
    p = argparse.ArgumentParser(description=__doc__, epilog=ATTRIBUTION)
    p.add_argument("--version", action="version", version=VERSION)
    sub = p.add_subparsers(dest="command", required=True)
    w = sub.add_parser("run", help="All-in-one show lookup, references, scan and safe rename")
    show = w.add_mutually_exclusive_group()
    show.add_argument("--show", help="Show name, optionally followed by (year)")
    show.add_argument("--show-id", type=int, help="Use a known TMDB series ID")
    w.add_argument("--season", type=int)
    w.add_argument("--input", help="Folder containing MakeMKV files")
    w.add_argument("--cache-dir", default="work/automatic", help="Reusable metadata, reference and plan folder")
    w.add_argument("--top-level-only", action="store_true")
    w.add_argument("--output", help="Optional same-filesystem Plex TV root")
    w.add_argument("--language", default="en")
    w.add_argument("--audio", choices=["auto", "off", "always"], default="auto")
    w.add_argument("--model", default="small")
    w.add_argument("--device", choices=["auto", "mps", "cpu"], default="auto",
                   help="Auto: MPS on Apple Silicon, CPU elsewhere; MPS errors fall back to CPU")
    w.add_argument("--sample-seconds", type=int, choices=range(30,301), metavar="30..300", default=120)
    mode = w.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Never rename files in this run")
    mode.add_argument("--execute-high", action="store_true", help="Explicitly authorize high-confidence renames only")
    w.set_defaults(func=cmd_run)
    login = sub.add_parser("login", help="Verify the OpenSubtitles login and remember a new login in macOS Keychain")
    login.set_defaults(func=cmd_login)
    forget = sub.add_parser("forget-login", help="Remove the saved OpenSubtitles login from macOS Keychain")
    forget.set_defaults(func=cmd_forget_login)
    s = sub.add_parser("search", help="Find a TMDB show ID"); s.add_argument("query"); s.set_defaults(func=cmd_search)
    m = sub.add_parser("metadata", help="Download a TMDB season metadata JSON")
    m.add_argument("--show-id", type=int, required=True); m.add_argument("--season", type=int, required=True)
    m.add_argument("--out", default="season.json"); m.set_defaults(func=cmd_metadata)
    f = sub.add_parser("fetch-refs", help="Explicitly fetch season reference subtitles via OpenSubtitles")
    f.add_argument("--metadata", required=True); f.add_argument("--refs", required=True)
    f.add_argument("--language", default="en"); f.add_argument("--variants", type=int, choices=range(1,4), default=1)
    f.set_defaults(func=cmd_fetch)
    s = sub.add_parser("scan", help="Identify videos and write a dry-run plan")
    s.add_argument("--input", required=True); s.add_argument("--metadata", required=True); s.add_argument("--refs", required=True)
    s.add_argument("--plan", default="rename-plan.json"); s.add_argument("--output", help="Optional same-filesystem Plex TV root")
    s.add_argument("--recursive", action="store_true"); s.add_argument("--language", default="en")
    s.add_argument("--audio", choices=["auto", "off", "always"], default="auto")
    s.add_argument("--model", default="small")
    s.add_argument("--device", choices=["auto", "mps", "cpu"], default="auto",
                   help="Auto: MPS on Apple Silicon, CPU elsewhere; MPS errors fall back to CPU")
    s.add_argument("--sample-seconds", type=int, choices=range(30,301), metavar="30..300", default=120)
    s.set_defaults(func=cmd_scan)
    r = sub.add_parser("review", help="Read a saved plan without touching files")
    r.add_argument("--plan", required=True); r.add_argument("--all", action="store_true"); r.set_defaults(func=cmd_review)
    a = sub.add_parser("apply", help="Preview or execute safe, approved renames")
    a.add_argument("--plan", required=True); a.add_argument("--approve", action="append", default=[], metavar="ROW=E##")
    a.add_argument("--only-approved", action="store_true", help="Skip even high matches unless explicitly listed")
    a.add_argument("--execute", action="store_true", help="Actually rename; otherwise dry run")
    a.add_argument("--journal", help="New journal path"); a.set_defaults(func=cmd_apply)
    return p


def main(argv=None):
    try:
        actual = sys.argv[1:] if argv is None else argv
        a = parser().parse_args(actual or ["run"])
        a.func(a)
        return 0
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, EOFError, subprocess.SubprocessError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted. If applying, inspect the journal before retrying.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())

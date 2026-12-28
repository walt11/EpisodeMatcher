"""One request per native worker. Credentials are only accepted on stdin."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from types import SimpleNamespace as Args

from app_runtime import CACHE
import episode_matcher as em
import operations

MODELS = {"tiny","base","small","medium","large-v3","turbo"}


def send(**data):
    print(json.dumps(data, allow_nan=False), file=sys.__stdout__, flush=True)


class Progress:
    def write(self, line):
        line = line.strip()
        if not line:
            return
        pos = re.match(r"\[(\d+)/(\d+)\]", line)
        quota = re.search(r"remaining quota: (\d+)", line)
        if quota:
            send(quota=int(quota[1]))
        if pos or line.startswith(("Loading Whisper", "Transcribing", "Sample ", "MPS ", "Checking", "Skipped ", "WARNING", "S0", "Download quota")):
            send(log=line[:350], progress=(int(pos[1])-1)/int(pos[2]) if pos else None)

    def flush(self):
        pass


def directory(value):
    if not value:
        raise ValueError("Choose an existing folder.")
    p = Path(value)
    if not p.is_absolute() or not p.is_dir() or p.resolve() != p:
        raise ValueError(f"Folder unavailable or linked: {p}. Check the volume connection.")
    return p


def local_refs(folder, refs, meta):
    if not folder.is_dir() or folder.is_symlink():
        return 0
    count = 0
    for p in folder.rglob("*"):
        if p.suffix.lower() not in {".vtt",".srt",".txt"} or not p.is_file() or p.resolve()!=p:
            continue
        codes = em.EP_RE.findall(p.name)
        if len(codes)!=1 or int(codes[0][0]) != meta["season"] or p.stat().st_size > em.MAX_DOWNLOAD:
            continue
        if int(codes[0][1]) not in {e["episode"] for e in meta["episodes"]}:
            continue
        try:
            if len(em.grams(em.subtitle_tokens(em.read_subtitle(p)))) < 80:
                continue
        except ValueError:
            continue
        dest = refs/p.name
        if dest.exists():
            continue
        with dest.open("xb") as out:
            out.write(p.read_bytes())
        count += 1
    return count


def files(q):
    root = directory(q["folder"])
    selected = set(q.get("files", []))
    paths = [p for p in em.paths_for(root, q["recursive"]) if not selected or str(p) in selected]
    if selected and len(paths) != len(selected):
        raise ValueError("A selected file is missing or outside the input folder.")
    return paths


class Checkpoint:
    """Resume only the same queued job, with unchanged settings, metadata and references."""
    def __init__(self, cache, q, metadata, refs):
        self.folder = cache/"pending"/operations.digest(q)
        self.folder.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(b"desktop-3.8"+metadata.read_bytes())
        for path in sorted(refs.rglob("*")):
            if path.is_file() and not path.is_symlink() and path.stat().st_size <= em.MAX_DOWNLOAD:
                digest.update(str(path.relative_to(refs)).encode())
                digest.update(hashlib.sha256(path.read_bytes()).digest())
        self.context = digest.hexdigest()

    def file(self, path):
        return self.folder/(hashlib.sha256(os.fsencode(path)).hexdigest()+".json")

    def read(self, path, fp):
        try:
            saved = em.json_read(self.file(path))
            row = saved["row"]
            if saved["context"] == self.context and row["source"] == str(path) and row["fingerprint"] == fp:
                return row
        except (OSError,ValueError,KeyError,TypeError):
            pass

    def save(self, path, row):
        with tempfile.NamedTemporaryFile("w", dir=self.folder, delete=False) as stream:
            json.dump({"context":self.context,"row":row},stream)
        os.replace(stream.name, self.file(path))


def model_space(name):
    from faster_whisper.utils import download_model
    try:
        if (Path(download_model(name, local_files_only=True))/"model.bin").is_file():
            return
    except Exception:
        pass
    needed = {"tiny":100,"base":180,"small":550,"medium":1700,"turbo":1800,"large-v3":3300}[name]
    if shutil.disk_usage(Path.home()).free < (needed+150)*1024**2:
        raise ValueError(f"Free at least {needed+150} MB for this speech model or select a smaller model.")


def maze_season(show, season):
    base = f"https://api.tvmaze.com/shows/{show}"
    series = em.request(base)
    if series["id"] != show:
        raise ValueError("TVmaze series mismatch")
    return em.validate_metadata(dict(show=series["name"], year=(series.get("premiered") or "")[:4],
        maze_id=show, imdb_id=(series.get("externals") or {}).get("imdb"), season=season, attribution="TVmaze CC BY-SA", episodes=[
            dict(episode=e["number"],title=e["name"],runtime=e.get("runtime"),air_date=e.get("airdate"),
                 overview=re.sub("<[^>]+>", "", e.get("summary") or ""))
            for e in em.request(base+"/episodes") if e["season"]==season and type(e["number"]) is int]))


def season_folder(show, season, maze):
    return CACHE / (f"tmdb-maze-{show}" if maze else f"tmdb-{show}") / f"season-{season:02d}"


def guide(q, gui):
    import season_guide
    show, season, maze = int(q["showID"]), int(q["season"]), bool(q.get("maze"))
    if show<1 or not 0<=season<=999:
        raise ValueError("Choose a series and a valid season.")
    folder = season_folder(show,season,maze)
    path = folder/"season.json"
    provider = "maze_id" if maze else "tmdb_id"
    meta = em.validate_metadata(em.json_read(path)) if path.exists() else None
    if meta and (meta.get(provider),meta["season"])!=(show,season):
        raise ValueError("Cached show or season mismatch.")
    if q["op"] in {"listings","providers"}:
        if not meta:
            raise ValueError("Load the season guide first.")
        gui.load_api_keys(gui.native_keychain())
        if q["op"]=="providers":
            return season_guide.compare(meta,season_guide.other_season(meta,maze_season))
        return season_guide.listings(season_guide.describe(meta,folder/"refs-en"),q["episode"])
    warning=""
    old = meta and ((maze and "imdb_id" not in meta) or
                    any("air_date" not in e for e in meta["episodes"]))
    if not meta or q.get("refresh") or old:
        try:
            if not maze:
                gui.load_api_keys(gui.native_keychain())
            fetched = maze_season(show,season) if maze else em.tmdb_season(show,season)
            # Protect existing subtitle-to-episode mappings if providers reorder a season.
            if meta:
                def keys(m):
                    return {e["episode"]:e.get("tmdb_episode_id") or e["title"] for e in m["episodes"]}
                if not keys(meta).items() <= keys(fetched).items():
                    raise ValueError("Provider episode order changed.")
            folder.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(dir=folder) as temporary:
                staged = Path(temporary)/"season.json"
                em.json_write(staged,fetched)
                os.replace(staged,path)
            meta=fetched
        except Exception as exc:
            if not meta:
                raise ValueError("Could not load this season. Check the season number, network and provider settings.") from exc
            warning="Showing saved details. The provider was unavailable or its episode order changed."
    if maze and not season_guide.imdb_id(meta.get("imdb_id")) and not warning:
        warning="No linked IMDb ID. Use local subtitles or choose TMDB for online matching."
    return dict(metadata=season_guide.describe(meta,folder/"refs-en"),warning=warning)


def scan(q):
    show, season = int(q["showID"]), int(q["season"])
    if show < 1 or not 0 <= season <= 999 or q["model"] not in MODELS:
        raise ValueError("Check the series, season or speech model.")
    if shutil.disk_usage(Path.home()).free < 100*1024**2:
        raise ValueError("Free at least 100 MB before scanning.")
    if not files(q):
        raise ValueError("No MKV files found.")
    output = directory(q["output"]) if q.get("output") else None
    maze = bool(q.get("maze"))
    legacy = not maze and q.get("importOld")
    cache = season_folder(show, season, maze)
    refs = cache/"refs-en"
    refs.mkdir(parents=True, exist_ok=True)
    metadata = cache/"season.json"
    old = Path.home()/"Desktop/episode-matcher/work/automatic"/cache.parent.name/cache.name
    if legacy and not metadata.exists() and (old/"season.json").is_file():
        previous = em.validate_metadata(em.json_read(old/"season.json"))
        if (previous.get("tmdb_id"), previous["season"]) == (show, season):
            em.json_write(metadata, previous)
    if maze and not metadata.exists():
        em.json_write(metadata,maze_season(show,season))
    if maze and q.get("variants") and "imdb_id" not in em.json_read(metadata):
        guide(dict(q,op="season"),None)
    if q.get("variants") or not metadata.exists():
        import episode_matcher_gui as gui
        gui.load_api_keys(gui.native_keychain())
    if not metadata.exists():
        send(log="Getting episode information…")
        em.cmd_metadata(Args(show_id=show, season=season, out=metadata))
    meta = em.validate_metadata(em.json_read(metadata))
    if (meta.get("maze_id" if maze else "tmdb_id"), meta["season"]) != (show, season):
        raise ValueError("Cached show or season mismatch.")
    if legacy:
        local_refs(old/"refs-en", refs, meta)
    if q.get("refs"):
        count = local_refs(directory(q["refs"]), refs, meta)
        send(log=f"Imported {count} local subtitles")
    variants = int(q["variants"])
    if variants not in range(4):
        raise ValueError("Choose up to three reference versions.")
    choices = {int(n):fid for n,fid in (q.get("choices") or {}).items()}
    valid={e["episode"] for e in meta["episodes"]}
    if (not choices.keys()<=valid or len(set(choices.values()))!=len(choices)
            or any(type(fid)!=int or fid<=0 for fid in choices.values())):
        raise ValueError("Check the selected subtitle files in Episode Guide.")
    problem = ""
    if variants:
        try:
            em.cmd_fetch(Args(metadata=metadata, refs=refs, language="en", variants=variants,choices=choices))
        except Exception as exc:
            problem = str(exc) if isinstance(exc, ValueError) else "Check OpenSubtitles credentials and connectivity."
            send(log="Using available references. "+problem)
    available=em.reference_index(refs, meta,choices)[0]
    missing=choices.keys()-available.keys()
    if missing:
        codes=", ".join(em.episode_code(meta,n) for n in sorted(missing))
        raise ValueError(f"Selected subtitle unavailable for {codes}. Check Episode Guide. "+problem)
    if not available:
        raise ValueError("No usable references. Add local SxxExx subtitles or check Settings. "+problem)
    runs = cache/"runs"
    runs.mkdir(exist_ok=True)
    plan = Path(tempfile.mkdtemp(dir=runs, prefix="scan-"))/"rename-plan.json"
    checkpoint=Checkpoint(cache,q,metadata,refs)
    em.cmd_scan(Args(checkpoint=checkpoint, choices=choices, input=q["folder"], metadata=metadata, refs=refs, output=output, plan=plan,
                     recursive=q["recursive"], selected=q.get("files"), language="en", audio=q["audio"],
                     model=q["model"], device=q["device"], desktop=True, sample_seconds=120))
    shutil.rmtree(checkpoint.folder,ignore_errors=True)
    return {"path":str(plan), "plan":em.json_read(plan)}


def access(q):
    import episode_matcher_gui as gui
    if q["op"] == "check":
        gui.keychain_check()
        return {"message":"Keychain check passed"}
    backend = gui.native_keychain()
    gui.load_api_keys(backend)
    keys = {k: q.get(k,"").strip() or os.environ.get(k,"") for k in gui.SETTINGS_KEYS}
    if q.get("TMDB_TOKEN"):
        keys["TMDB_API_KEY"] = ""
    elif q.get("TMDB_API_KEY"):
        keys["TMDB_TOKEN"] = ""
    if not any(keys.values()):
        raise ValueError("Enter TMDB or OpenSubtitles credentials.")
    gui.save_api_keys(None, keys)
    if q.get("TMDB_TOKEN") or q.get("TMDB_API_KEY") or not keys["OPENSUBTITLES_API_KEY"]:
        try:
            em.tmdb("/configuration")
        except Exception as exc:
            raise ValueError("TMDB validation failed. Check the key and network.") from exc
    account = q.get("username","").strip()
    password = q.get("password","")
    api = keys["OPENSUBTITLES_API_KEY"]
    if bool(account) != bool(password) or (account and not api):
        raise ValueError("Enter both OpenSubtitles login fields and the application API key.")
    if account:
        gui.verify_and_save_account(backend, api, account, password)
    elif api:
        headers = {"Api-Key":api, "User-Agent":"EpisodeMatcher v"+em.VERSION}
        if em.read_saved_login(backend):
            em.opensubtitles_session(headers)
        else:
            raise ValueError("Enter an OpenSubtitles username and password for the first login.")
    gui.save_api_keys(backend, keys)
    return {"message":"Credentials verified and saved to Keychain"}


def command(q):
    import episode_matcher_gui as gui
    op = q["op"]
    if op in {"season","listings","providers"}:
        return guide(q,gui)
    if op in {"inventory","refreshServer"}:
        import media_servers
        return media_servers.command(q,gui.native_keychain())
    if op in {"save","check"}:
        try:
            return access(q)
        except (gui.LoginFailure, em.APIHTTPError) as exc:
            raise ValueError(gui.settings_error(exc)) from None
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(gui.settings_error(exc)) from None
    if op == "search":
        title = q["query"].strip()
        if q.get("maze"):
            import urllib.parse
            shows = em.request("https://api.tvmaze.com/search/shows?"+urllib.parse.urlencode({"q":title}))
            return {"shows":[dict(id=x["show"]["id"],name=x["show"]["name"],maze=True,
                                 first_air_date=x["show"].get("premiered")) for x in shows[:20]]}
        if re.fullmatch("tmdb:[0-9]+", title):
            for path in (CACHE/title.replace(":", "-")).glob("season-*/season.json"):
                meta=em.validate_metadata(em.json_read(path))
                if meta.get("tmdb_id")==int(title[5:]):
                    return {"shows":[dict(id=meta["tmdb_id"], name=meta["show"], poster_path=meta.get("poster"))]}
        gui.load_api_keys(gui.native_keychain())
        if re.fullmatch("tmdb:[0-9]+", title):
            return {"shows":[em.tmdb("/tv/"+title[5:], language="en-US")]}
        return {"shows":gui.lookup_shows(title)[0]}
    if op == "scan":
        return scan(q)
    if op == "watch":
        observed = {}
        for p in files(q):
            st=p.stat()
            if st.st_size:
                observed[str(p)]=f"{st.st_dev}-{st.st_ino}-{st.st_size}-{st.st_mtime_ns}"
        return {"files":observed}
    if op == "volume":
        src = directory(q["folder"])
        dest = directory(q["output"]) if q.get("output") else src
        with tempfile.TemporaryDirectory(dir=src) as a, tempfile.TemporaryDirectory(dir=dest) as b:
            test = Path(a)/"check"
            target = Path(a if src == dest else b)/"test"
            test.write_text("Episode Matcher")
            fp = em.fingerprint(test)
            if src.stat().st_dev != dest.stat().st_dev:
                operations.transfer(test, target, fp)
                message = "Transfer test passed. Enable Verified transfer in Naming for different volumes."
            else:
                try:
                    method = em.safe_move(test, target, fp)
                    message = f"Rename test passed using {method}."
                except em.UnsupportedMove:
                    operations.direct_transfer(test, target, fp)
                    message = "Copy test passed. This share needs Verified transfer in Naming."
        return {"message":f"{message} • {shutil.disk_usage(dest).free//10**9} GB free"}
    if op in {"models","download"}:
        from faster_whisper.utils import download_model
        if op == "download":
            if q["model"] not in MODELS:
                raise ValueError("Unknown speech model")
            model_space(q["model"])
            send(log="Downloading "+q["model"]+"…")
            download_model(q["model"])
        available = []
        for name in MODELS:
            try:
                path = Path(download_model(name, local_files_only=True))
                if all((path/f).is_file() for f in ("model.bin","config.json","tokenizer.json")):
                    available.append(name)
            except Exception:
                continue
        return {"models":sorted(available)}
    if op == "history":
        results = []
        for path in CACHE.glob("tmdb-*/season-*/runs/scan-*/rename-plan.json"):
            try:
                plan = em.json_read(path)
                meta = plan["metadata"]
                journals = sorted(path.parent.glob("*/rename-journal.jsonl"), key=lambda j:j.stat().st_mtime, reverse=True)
                results.append(dict(path=str(path), folder=plan.get("input",""), title=em.show_name(meta), season=meta["season"],
                                    count=len(plan["rows"]), date=path.stat().st_mtime,
                                    interrupted=[str(p) for p in journals if operations.interrupted(p)],
                                    journals=[str(p) for p in journals]))
            except (ValueError, KeyError, OSError):
                continue
        return {"history":sorted(results,key=lambda x:-x["date"])}
    if op in {"open","reload","preview","apply"}:
        path = Path(q["plan"])
        if not path.resolve().is_relative_to(CACHE.resolve()) or path.resolve()!=path or path.name!="rename-plan.json":
            raise ValueError("Choose an original plan from scan history.")
        plan = gui.ReviewSession.read(path).plan
        if op == "reload":
            return dict(path=str(path), plan=plan, **operations.reload_matches(path, plan))
        if op == "open":
            return {"path":str(path), "plan":plan, "used":any(path.parent.glob("*/rename-journal.jsonl"))}
        undo = bool(q.get("undo"))
        if undo:
            journal = Path(q["undo"])
            if (journal.resolve()!=journal or journal.name!="rename-journal.jsonl"
                    or journal.parent.parent!=path.parent or not journal.parent.name.startswith(("rename-","undo-") if q.get("recover") else "rename-")):
                raise ValueError("Select a completed rename journal.")
            actions = operations.recover(journal) if q.get("recover") else operations.reverse(journal)
        else:
            if q.get("reloadID"):
                checked = operations.reload_matches(path, plan)
                if checked["reloadID"] != q["reloadID"]:
                    raise ValueError("The saved files changed. Reload Matches and review again.")
                locations = checked["locations"]
                plan = dict(plan, rows=[dict(row, **locations[str(row["id"])]) for row in plan["rows"]
                                        if str(row["id"]) in locations])
            actions = operations.preview(plan, q)
            if q.get("reloadID"):
                actions = [a for a in actions if a["source"] != a["destination"]]
                if not actions:
                    if op == "preview":
                        return {"actions": [], "noChanges": True}
                    raise ValueError("No pending changes. Preview again.")
        if op == "preview":
            return {"actions":actions,"digest":operations.digest(actions)}
        return {"journal":operations.apply(actions,q["digest"],path.parent,undo)}
    raise ValueError("Unknown operation")


def run():
    os.umask(0o077)
    try:
        with contextlib.redirect_stdout(Progress()):
            result = command(json.load(sys.stdin))
        send(result=result)
        return 0
    except Exception as exc:
        message = str(exc) if isinstance(exc,(ValueError, OSError)) else type(exc).__name__
        send(error=message[:900])
        return 1

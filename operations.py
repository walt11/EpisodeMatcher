"""Build immutable rename previews and reverse completed journal entries safely."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import string
import shutil
import stat
from contextlib import ExitStack

import episode_matcher as em

SIDECARS = {".srt", ".vtt", ".ass", ".ssa", ".nfo", ".jpg", ".png", ".sub", ".idx", ".sup"}
DEFAULT = "{show} - {code} - {title}"


def filename(pattern, meta, ep, number, absolute=False):
    fields = {"show": em.show_name(meta), "code": f"{number:03d}" if absolute else em.episode_code(meta, number),
              "title": em.clean_name(ep["title"])}
    if "{code}" not in pattern or len(pattern) > 160 or any(c in pattern for c in "/\\:"):
        raise ValueError("Use {code} and a filename without path separators.")
    for _, field, spec, conversion in string.Formatter().parse(pattern):
        if field is not None and (field not in fields or spec or conversion):
            raise ValueError("Allowed fields are {show}, {code}, {title}.")
    stem = em.clean_name(pattern.format(**fields))
    if len(stem.encode()) > 230 or fields["code"] not in stem:
        raise ValueError("Choose a shorter naming pattern containing the episode code.")
    return stem + ".mkv"


def validate(actions):
    if not actions:
        raise ValueError("No changes selected.")
    space = {}
    names = {}
    sources, destinations, identities = set(), set(), set()
    for item in actions:
        src, dst = map(Path, (item["source"], item["destination"]))
        fp = item["fingerprint"]
        if not src.is_absolute() or not dst.is_absolute() or src.resolve() != src or dst.resolve() != dst:
            raise ValueError("Unsafe path. Check for symbolic links.")
        if src.suffix.lower() != dst.suffix.lower() or src.suffix.lower() not in SIDECARS | {".mkv"}:
            raise ValueError("Invalid extension.")
        if not em.unchanged(src, fp):
            raise ValueError(f"Changed file. Rescan {src.name}.")
        sk, dk = em.path_key(src), em.path_key(dst)
        identity = (fp["device"], fp["inode"])
        if sk in sources or dk in destinations or identity in identities:
            raise ValueError("Duplicate file or destination. Review the selections.")
        sources.add(sk)
        destinations.add(dk)
        identities.add(identity)
        if src == dst:
            continue
        if os.path.lexists(dst) or em.name_in_folder(dst, names):
            raise ValueError(f"Destination exists: {dst}")
        ancestor = next(p for p in dst.parents if p.exists())
        if ancestor.stat().st_dev != fp["device"]:
            if not item.get("copy"):
                raise ValueError("Another volume requires Verified Transfer in Naming.")
            device = ancestor.stat().st_dev
            space[device] = space.get(device, 0) + fp["size"]
            if shutil.disk_usage(ancestor).free < space[device] + 64*1024**2:
                raise ValueError("Insufficient space for verified transfer.")
        if not os.access(ancestor, os.W_OK) or not os.access(src.parent, os.W_OK):
            raise ValueError("A source or destination folder is read-only.")
    return actions


def preview(plan, request):
    from episode_matcher_gui import ReviewSession
    session = ReviewSession(Path(request["plan"]), plan)
    session.selected.clear()
    for key, number in request["selection"].items():
        session.approve(int(key), number, request.get("verified", {}).get(key) == number)
    meta = session.meta
    mapping = request.get("dvd", "").strip()
    numbers = sorted(session.episodes)
    absolute = mapping.startswith("+")
    if absolute:
        offset = int(mapping[1:])
        if not 0 <= offset <= 9999 or offset+len(numbers)>9999:
            raise ValueError("Check absolute episode offset.")
    elif mapping:
        order = [int(x.strip()) for x in mapping.split(",")]
        if sorted(order) != numbers:
            raise ValueError("DVD order must list each broadcast episode once, separated by commas.")
        numbers = order
    pattern = request.get("pattern", DEFAULT)
    # Retain the original engine's source, membership and duplicate checks.
    def name_for(ep):
        target = numbers.index(ep["episode"])+1 if mapping else ep["episode"]
        if absolute:
            return filename(pattern, meta, ep, offset+target, absolute=True)
        return filename(pattern, meta, ep, target)
    selected = em.actions_for(plan,session.selected,True,name_for if mapping or pattern != DEFAULT else None, allow_copy=request.get("transfer", False),
                              reloaded=bool(request.get("reloadID")))
    actions = []
    for row, number, src, dest in selected:
        actions.append(dict(row=row["id"], source=str(src), destination=str(dest), fingerprint=row["fingerprint"]))
        if request.get("sidecars"):
            for path in sorted(src.parent.iterdir()):
                if path.suffix.lower() not in SIDECARS or not path.name.startswith(src.stem+"."):
                    continue
                remainder = path.name[len(src.stem):]
                if not re.fullmatch(r"(?:\.[\w-]+)+", remainder):
                    continue
                actions.append(dict(row=row["id"], source=str(path),
                                    destination=str(dest.with_name(dest.stem+remainder)), fingerprint=em.fingerprint(path)))
    if request.get("transfer"):
        for item in actions:
            parent = next(p for p in Path(item["destination"]).parents if p.exists())
            item["copy"] = parent.stat().st_dev != item["fingerprint"]["device"]
    return validate(actions)


def reverse(journal):
    entries = [json.loads(line) for line in journal.read_text().splitlines()]
    completed = [e for e in entries if e["state"] == "renamed"]
    if sum(e["state"] == "intent" for e in entries) != len(completed):
        raise ValueError("Incomplete operation. Inspect the journal and rescan before proceeding.")
    return validate([dict(row=e["row"], source=e["destination"], destination=e["source"],
                          fingerprint=e.get("result", e["fingerprint"]), copy=e.get("copy",False)) for e in reversed(completed)])


def digest(actions):
    return hashlib.sha256(json.dumps(actions, sort_keys=True).encode()).hexdigest()


def apply(actions, expected, parent, undo=False):
    if not expected or digest(actions) != expected:
        raise ValueError("Changes differ from the confirmation. Preview again.")
    validate(actions)
    folder = Path(tempfile.mkdtemp(prefix="undo-" if undo else "rename-", dir=parent))
    journal = folder/"rename-journal.jsonl"
    em.json_write(folder/"actions.json", actions)
    with journal.open("x") as stream:
        def record(item, state, **extra):
            stream.write(json.dumps({**item, "state":state, **extra})+"\n")
            stream.flush()
            os.fsync(stream.fileno())
        for item in actions:
            src, dst = Path(item["source"]), Path(item["destination"])
            if src == dst:
                record(item, "already named")
                continue
            record(item, "intent")
            try:
                validate([item])
                if item.get("copy"):
                    transfer(src, dst, item["fingerprint"])
                    method = "verified transfer"
                else:
                    method = rename_in_place(src, dst, item["fingerprint"])
            except Exception as exc:
                record(item, "failed", error=str(exc))
                raise ValueError(f"Rename stopped at {src.name}. {exc} "
                                 "Check Scan History → Recovery before retrying.") from exc
            record(item, "renamed", method=method, result=em.fingerprint(dst))
    return str(journal)


def rename_in_place(src, dst, expected):
    """Same mounted volume only. Never copy data or retry an uncertain rename."""
    try:
        return em.safe_move(src, dst, expected)
    except em.UnsupportedMove:
        pass
    if dst.parent.stat().st_dev != expected["device"]:
        raise ValueError("The destination volume changed. Preview again.")
    if src.resolve() != src or dst.resolve() != dst or not em.unchanged(src, expected):
        raise ValueError("Source or destination changed before rename.")
    reserved_rename(src, dst, expected)
    return "reserved rename"


def reserved_rename(src, dst, expected):
    """Reserve a name on shares lacking RENAME_EXCL. Do not run concurrent writers.

    macOS can replace a reservation with a same-volume rename. This is not a
    filesystem compare-and-swap. Another client must not replace the reservation
    between its last identity check and rename.
    """
    marker = b"Episode Matcher reservation " + os.urandom(24).hex().encode()
    with ExitStack() as stack:
        def directory(path):
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, fd)
            if os.fstat(fd).st_dev != expected["device"]:
                raise ValueError("The mounted volume changed. Preview again.")
            return fd

        source = directory(src.parent)
        target = source if src.parent == dst.parent else directory(dst.parent)
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW
        with os.fdopen(os.open(dst.name, flags, 0o600, dir_fd=target), "wb") as stream:
            stream.write(marker)
            stream.flush()
            identity = os.fstat(stream.fileno())

        def owns_marker():
            info = os.stat(dst.name, dir_fd=target, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_size != len(marker) or not os.path.samestat(info, identity):
                return False
            fd = os.open(dst.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=target)
            with os.fdopen(fd, "rb") as check:
                if not os.path.samestat(identity, os.fstat(fd)) or check.read(len(marker)+1) != marker:
                    return False
            return os.path.samestat(identity, os.stat(dst.name, dir_fd=target, follow_symlinks=False))

        try:
            if not em.unchanged(src, expected) or src.resolve() != src or dst.resolve() != dst:
                raise ValueError("Source or destination changed during rename.")
            if not owns_marker():
                raise ValueError("Destination reservation changed. Check the share.")
            os.rename(src.name, dst.name, src_dir_fd=source, dst_dir_fd=target)
        except Exception:
            # A disconnect can hide a successful rename. Never remove a video
            # or retry with a copy when the server response is ambiguous.
            try:
                if owns_marker():
                    os.unlink(dst.name, dir_fd=target)
            except OSError:
                pass
            raise
        current = em.fingerprint(dst)
        # Some shares derive inode numbers from paths. Verify the sampled
        # content and metadata and journal the new identity for undo.
        keys = ("device", "size", "mtime_ns", "sample" if "sample" in expected else "inode")
        if any(current[k] != expected[k] for k in keys) or os.path.lexists(src):
            raise ValueError("Could not confirm the rename. Inspect both paths before retrying.")


def full_hash(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def direct_transfer(src, dst, expected):
    """Last resort for shares without exclusive rename or links. Never replace a file."""
    if dst.resolve() != dst or src.resolve() != src or not em.unchanged(src, expected):
        raise ValueError("Path or source changed before transfer.")
    if shutil.disk_usage(dst.parent).free < expected["size"] + 64*1024**2:
        raise ValueError("Insufficient space for verified transfer.")
    with os.fdopen(os.open(src, os.O_RDONLY | os.O_NOFOLLOW), "rb") as reader:
        with dst.open("xb") as writer:
            try:
                shutil.copyfileobj(reader, writer, length=1024*1024)
                writer.flush()
                os.fsync(writer.fileno())
                # Some volumes assign the persistent file ID on the first write.
                created = os.fstat(writer.fileno())
            except OSError as exc:
                raise ValueError(f"Transfer interrupted. Original retained. Check partial file {dst}.") from exc
    if not os.path.samestat(created, dst.lstat()) or dst.resolve() != dst:
        raise ValueError("Destination changed. Original retained.")
    shutil.copystat(src, dst, follow_symlinks=False)
    checked = em.fingerprint(dst)
    if (not os.path.samestat(created, dst.lstat()) or checked["size"] != expected["size"]
            or full_hash(dst) != full_hash(src) or src.resolve() != src or dst.resolve() != dst
            or not em.unchanged(dst, checked) or not em.unchanged(src, expected)):
        raise ValueError("Transfer verification failed. Both files retained.")
    src.unlink()


def transfer(src, dst, expected):
    """Publish exclusively on the target volume. Interrupted copies keep the source."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.resolve() != dst or src.resolve() != src or not em.unchanged(src, expected):
        raise ValueError("Source or destination changed.")
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix=".EpisodeMatcher-") as staging:
        temp = Path(staging)/"copy"
        shutil.copy2(src, temp, follow_symlinks=False)
        with temp.open("rb") as stream:
            os.fsync(stream.fileno())
        if full_hash(temp) != full_hash(src):
            raise ValueError("Transfer verification failed. Source retained.")
        checked = em.fingerprint(temp)
        if dst.resolve() != dst or src.resolve() != src or not em.unchanged(src, expected):
            raise ValueError("Path changed during transfer.")
        try:
            em.safe_move(temp, dst, checked)
        except em.UnsupportedMove:
            # Release the staged copy before allocating the final file.
            temp.unlink()
            return direct_transfer(src, dst, expected)
        if not em.unchanged(dst, checked) or not em.unchanged(src, expected):
            raise ValueError("File changed. Both copies retained.")
        src.unlink()


def interrupted(journal):
    try:
        steps = em.json_read(journal.parent/"actions.json")
        records = [json.loads(line) for line in journal.read_text().splitlines()]
        return sum(r["state"] in ("renamed","already named") for r in records) != len(steps)
    except (OSError, ValueError, KeyError, TypeError):
        return True


def recover(journal):
    """Offer rollback only for proven moves. Never resolve ambiguous pairs by deletion."""
    if not interrupted(journal):
        raise ValueError("No unfinished batch. Use Preview Undo for a completed rename.")
    entries = []
    for line in journal.read_text().splitlines():
        try:
            entries.append(json.loads(line))
        except ValueError:
            break
    actions = []
    for entry in reversed(entries):
        if entry.get("state") != "intent":
            continue
        src, dst = Path(entry["source"]), Path(entry["destination"])
        if os.path.lexists(src) or not dst.is_file():
            continue
        done = next((r for r in entries if r.get("state")=="renamed" and
                     r["source"]==str(src) and r["destination"]==str(dst)), {})
        fp = done.get("result", entry["fingerprint"])
        if em.unchanged(dst, fp):
            actions.append(dict(row=entry["row"], source=str(dst), destination=str(src),
                                fingerprint=fp, copy=entry.get("copy",False)))
    if not actions:
        raise ValueError("No unambiguous moves to restore. Check both folders and the journal. No files changed.")
    return validate(actions)


def reload_matches(path, plan):
    """Resolve only originals and completed moves tied to this scan's file identities."""
    root = Path(plan["input"])
    output = Path(plan["output"]) if plan.get("output") else None
    rows = {r["id"]:r for r in plan["rows"]}
    known = {n:{r["source"]:r["fingerprint"]} for n,r in rows.items()}
    # A verified copy changes the inode. Follow the recorded result through
    # subsequent renames and undos, never a filename-only match.
    journals = sorted(path.parent.glob("*/rename-journal.jsonl"), key=lambda p:p.stat().st_mtime_ns)
    for journal in journals:
        if journal.resolve() != journal or not journal.parent.name.startswith(("rename-", "undo-")):
            continue
        for line in journal.read_text().splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                break  # interrupted final write
            if not isinstance(entry, dict) or entry.get("state") != "renamed":
                continue
            locations = known.get(entry.get("row"))
            if not locations or entry.get("source") not in locations:
                continue  # unrelated sidecar
            before = locations[entry["source"]]
            after = entry.get("result", before)
            if (entry.get("fingerprint") != before or not isinstance(after, dict)
                    or any(after.get(k) != before[k] for k in ("size","sample") if k in before)):
                continue
            dst = Path(entry["destination"])
            if dst.suffix.lower() == ".mkv" and (dst.is_relative_to(root) or
                    (output and dst.is_relative_to(output))):
                locations[str(dst)] = after

    available, excluded = {}, []
    for number, locations in known.items():
        matches = []
        try:
            for name, fp in locations.items():
                candidate = Path(name)
                if not candidate.is_absolute() or candidate.resolve() != candidate:
                    raise ValueError("Unsafe path")
                try:
                    candidate.lstat()
                except FileNotFoundError:
                    continue
                if not em.unchanged(candidate, fp):
                    raise ValueError("File changed")
                matches.append(dict(source=name, fingerprint=fp))
        except (ValueError, OSError, RuntimeError):
            matches = []
        if len(matches) == 1:
            available[str(number)] = matches[0]
        else:
            excluded.append(Path(rows[number]["source"]).name)
    if not available:
        raise ValueError("No saved videos could be verified. Reconnect the original share or check Scan History → Recovery. Changed files need a new scan.")
    return dict(locations=available, excluded=excluded, reloadID=digest([plan, available]))

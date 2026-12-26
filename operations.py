"""Build immutable rename previews and reverse completed journal entries safely."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import string

import episode_matcher as em

SIDECARS = {".srt", ".vtt", ".ass", ".ssa", ".nfo", ".jpg", ".png", ".sub", ".idx", ".sup"}
DEFAULT = "{show} - {code} - {title}"


def filename(pattern, meta, ep, number):
    fields = {"show": em.show_name(meta), "code": em.episode_code(meta, number),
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
    sources, destinations, identities = set(), set(), set()
    for item in actions:
        src, dst = map(Path, (item["source"], item["destination"]))
        fp = item["fingerprint"]
        if not src.is_absolute() or not dst.is_absolute() or src.resolve() != src or dst.resolve() != dst:
            raise ValueError("Unsafe path. Check for symbolic links.")
        if src.suffix.lower() != dst.suffix.lower() or src.suffix.lower() not in SIDECARS | {".mkv"}:
            raise ValueError("Invalid extension.")
        if em.fingerprint(src) != fp:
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
        if os.path.lexists(dst) or (dst.parent.exists() and any(em.path_key(p)==dk for p in dst.parent.iterdir())):
            raise ValueError(f"Destination exists: {dst}")
        ancestor = next(p for p in dst.parents if p.exists())
        if ancestor.stat().st_dev != fp["device"]:
            raise ValueError("Destination is on another volume. Rename in place.")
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
    if mapping:
        order = [int(x.strip()) for x in mapping.split(",")]
        if sorted(order) != numbers:
            raise ValueError("DVD order must list each broadcast episode once, separated by commas.")
        numbers = order
    pattern = request.get("pattern", DEFAULT)
    # Retain the original engine's source, membership and duplicate checks.
    def name_for(ep):
        target = numbers.index(ep["episode"])+1 if mapping else ep["episode"]
        return filename(pattern, meta, ep, target)
    selected = em.actions_for(plan,session.selected,True,name_for if mapping or pattern != DEFAULT else None)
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
    return validate(actions)


def reverse(journal):
    entries = [json.loads(line) for line in journal.read_text().splitlines()]
    completed = [e for e in entries if e["state"] == "renamed"]
    if sum(e["state"] == "intent" for e in entries) != len(completed):
        raise ValueError("Incomplete operation. Inspect the journal and rescan before proceeding.")
    return validate([dict(row=e["row"], source=e["destination"], destination=e["source"],
                          fingerprint=e["fingerprint"]) for e in reversed(completed)])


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
                em.safe_move(src, dst, item["fingerprint"])
            except Exception as exc:
                record(item, "failed", error=str(exc))
                raise ValueError(f"Rename stopped. Inspect {journal} and rescan. {exc}") from exc
            record(item, "renamed")
    return str(journal)

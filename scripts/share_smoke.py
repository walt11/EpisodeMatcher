"""Run with a packaged worker and a writable test volume that rejects hard links."""
import errno
import hashlib
import shutil
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import episode_matcher as em


worker = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory(dir=sys.argv[2]) as scratch, tempfile.TemporaryDirectory() as temp:
    root = Path(scratch).resolve()
    home = Path(temp).resolve()

    def run(op, binary=worker, **payload):
        result = subprocess.run([binary, "--desktop"], input=json.dumps(dict(op=op, **payload)),
                                env={"HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
                                text=True, capture_output=True, timeout=60)
        event = json.loads(result.stdout.splitlines()[-1])
        assert result.returncode == 0, event
        return event["result"]

    media = root/"CSI Cyber"/"Season 1"
    media.mkdir(parents=True)
    movie = media/"1.mkv"
    subtitle = media/"1.en.srt"
    def checksum(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").digest()

    tight = os.environ.get("EM_TEST_TIGHT_VOLUME") == "1"
    if tight:
        assert 128 <= shutil.disk_usage(media).free // 2**20 <= 192, "Use an empty 192 MiB test disk"
    with movie.open("xb") as stream:
        for _ in range(112 if tight else 1):
            stream.write(bytes(range(256))*4096)
    subtitle.write_bytes(b"test subtitle")
    before = [checksum(p) for p in (movie, subtitle)]
    if tight:
        free = shutil.disk_usage(media).free
        assert free < movie.stat().st_size
        print(f"Video {movie.stat().st_size//2**20} MiB, free space {free//2**20} MiB")
    try:
        os.link(movie, media/"probe")
    except OSError as exc:
        assert exc.errno in {errno.EOPNOTSUPP, errno.ENOTSUP}, exc
        print("Reproduced hard link failure", exc.errno)
    else:
        raise AssertionError("Test volume supports links")
    info = run("volume", folder=str(media))
    print(info["message"])
    plan = home/"Library/Application Support/Episode Matcher/work/automatic/test/rename-plan.json"
    plan.parent.mkdir(parents=True)
    meta = dict(show="CSI: Cyber", year="2015", season=1,
                episodes=[dict(episode=1, title="Kidnapping 2.0")])
    row = dict(id=1, source=str(movie), fingerprint=em.fingerprint(movie), status="high",
               candidates=[dict(episode=1, score=.95)])
    em.json_write(plan, dict(version=em.VERSION, input=str(media), output=None, metadata=meta, rows=[row]))
    q = dict(plan=str(plan), selection={"1": 1}, transfer=False, sidecars=True)
    if len(sys.argv) > 3:
        previous = Path(sys.argv[3]).resolve()
        old = dict(q, transfer=False)
        receipt = run("preview", previous, **old)
        try:
            run("apply", previous, **old, digest=receipt["digest"])
        except AssertionError as exc:
            assert "Verified transfer" in str(exc), exc
        else:
            raise AssertionError("Expected a volume without exclusive rename or hard links")
        assert movie.exists() and subtitle.exists()
        print("Prior batch failed as expected with both sources retained.")
        q["reloadID"] = run("reload", plan=str(plan))["reloadID"]
    preview = run("preview", **q)
    assert len(preview["actions"]) == 2
    assert not any(a.get("copy") for a in preview["actions"])
    result = run("apply", **q, digest=preview["digest"])
    methods = [json.loads(line).get("method") for line in Path(result["journal"]).read_text().splitlines()
               if json.loads(line)["state"] == "renamed"]
    assert len(methods)==2 and all(m in {"reserved rename","exclusive rename","hard link"} for m in methods)
    print("No media copies",methods)
    assert all(not p.exists() for p in (movie, subtitle))
    assert [checksum(Path(a["destination"])) for a in preview["actions"]] == before
    undo = dict(plan=str(plan), undo=result["journal"])
    run("apply", **undo, digest=run("preview", **undo)["digest"])
    assert [checksum(p) for p in (movie, subtitle)] == before
    saved = run("reload", plan=str(plan))
    assert saved["locations"]["1"]["source"] == str(movie)
    q["transfer"] = True  # Old saved settings must not force a same-share copy.
    q["reloadID"] = saved["reloadID"]
    repeat = run("preview", **q)
    assert not any(a.get("copy") for a in repeat["actions"])
    result = run("apply", **q, digest=repeat["digest"])
    renamed = run("reload", plan=str(plan))
    assert renamed["locations"]["1"]["source"] == preview["actions"][0]["destination"]
    undo = dict(plan=str(plan), undo=result["journal"])
    run("apply", **undo, digest=run("preview", **undo)["digest"])
    assert [checksum(p) for p in (movie, subtitle)] == before
    print("Packaged folder test, in-place rename, reload after undo, reapply and second undo passed.")

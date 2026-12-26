"""Verify real frozen CLI worker, dry run and review-only rename."""
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

exe = Path(sys.argv[1]).resolve()
ffmpeg = Path(sys.argv[2]).resolve()
env = {**os.environ, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
for k in ("TMDB_TOKEN", "TMDB_API_KEY", "OPENSUBTITLES_API_KEY", "OPENSUBTITLES_USERNAME",
          "OPENSUBTITLES_PASSWORD", "OPENSUBTITLES_TOKEN"):
    env.pop(k, None)
def run(*args):
    cp=subprocess.run([str(exe), *args], env=env, text=True, stdout=subprocess.PIPE,
                      stderr=subprocess.STDOUT, check=False, timeout=180)
    print(cp.stdout,flush=True)
    if cp.returncode:
        raise RuntimeError(f"Packaged process exited {cp.returncode}")
    return cp.stdout
run("--self-test")
run("--engine-worker","--version")
with tempfile.TemporaryDirectory(prefix="Episode Matcher Smoke ") as work:
    root=Path(work)
    cache=root/"cache"; video=root/"Video Files"; video.mkdir()
    season=cache/"tmdb-123"/"season-01"; refs=season/"refs-en"; refs.mkdir(parents=True)
    meta={"show":"Test Series","year":"2020","season":1,"tmdb_id":123,
          "episodes":[{"episode":n,"title":f"Episode {n}","runtime":7,"tmdb_episode_id":n} for n in (1,2)]}
    (season/"season.json").write_text(json.dumps(meta))
    words="alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november oscar papa quebec romeo sierra tango uniform victor whiskey xray".split()
    for n in (1,2):
        dialogue=" ".join(random.Random(n).choices(words,k=450))
        (refs/f"S01E{n:02d}.srt").write_text("1\n00:00:01,000 --> 00:05:00,000\n"+dialogue+"\n")
    for i,n in enumerate((2,1)):
        src=video/f"title_{i}.mkv"
        subprocess.run([str(ffmpeg),"-nostdin","-v","error","-f","lavfi","-i","color=size=16x16:rate=1:duration=420",
                        "-i",str(refs/f"S01E{n:02d}.srt"),"-c:v","ffv1","-c:s","srt","-metadata:s:s:0","language=eng",str(src)],check=True)
    out=run("--engine-worker","run","--show-id","123","--season","1","--input",str(video),
            "--cache-dir",str(cache),"--device","cpu","--audio","off","--dry-run")
    path=Path(next(l.removeprefix("Saved plan: ") for l in out.splitlines() if l.startswith("Saved plan: ")))
    plan=json.loads(path.read_text())
    assert [r["status"] for r in plan["rows"]]==["high","high"],plan["rows"]
    assert [r["candidates"][0]["episode"] for r in plan["rows"]]==[2,1]
    assert len(list(video.glob("title*.mkv")))==2
    # One explicit approval: even the other high-confidence file is skipped.
    run("--engine-worker","apply","--plan",str(path),"--only-approved","--approve","1=E2",
        "--journal",str(root/"rename-journal.jsonl"),"--execute")
    assert not (video/"title_0.mkv").exists()
    assert (video/"title_1.mkv").exists()
    assert len(list(video.glob("*S01E02*.mkv")))==1
print("Frozen worker smoke test passed.")

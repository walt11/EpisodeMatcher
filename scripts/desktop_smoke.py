"""Verify native desktop IPC with isolated fixtures, offline and without secrets."""
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

worker=Path(sys.argv[1]).resolve()
# Supply an older signed worker to exercise an upgrade using disposable data.
previous=Path(sys.argv[2]).resolve() if len(sys.argv)>2 else worker
ffmpeg=worker.parents[1]/"Frameworks/media-tools/ffmpeg"
with tempfile.TemporaryDirectory() as temp:
    home=Path(temp).resolve()
    env={"HOME":str(home),"PATH":"/usr/bin:/bin:/usr/sbin:/sbin","HF_HUB_OFFLINE":"1","EM_PROBES":"2"}
    def run(op, binary=worker, **q):
        result=subprocess.run([binary,"--desktop"],input=json.dumps(dict(op=op,**q)),text=True,
                              env=env,stdout=subprocess.PIPE,timeout=90)
        event=json.loads(result.stdout.splitlines()[-1])
        assert result.returncode==0,event
        return event["result"]
    cache=home/"Library/Application Support/Episode Matcher/work/automatic/tmdb-9876/season-02"
    cache.mkdir(parents=True)
    meta=dict(show="Synthetic",year="2025",season=2,tmdb_id=9876,
              episodes=[dict(episode=i,title=f"Part {i}",runtime=7,air_date="2025-01-03",overview=f"Test summary {i}") for i in (1,2)])
    (cache/"season.json").write_text(json.dumps(meta))
    refs=home/"references"
    refs.mkdir()
    media=home/"Rips"
    media.mkdir()
    for n in (1,2):
        text=" ".join(random.Random(n).choices([f"word{i}" for i in range(70)],k=400))
        ref=refs/f"S02E{n:02}.srt"
        ref.write_text("1\n00:01:05,000 --> 00:04:40,000\n"+text+"\n")
        subprocess.run([ffmpeg,"-v","error","-f","lavfi","-i","color=size=64x64:rate=1:duration=420",
                        "-i",ref,"-c:v","ffv1","-c:s","srt",media/f"title{3-n}.mkv"],check=True)
    sub=media/"title1.en.srt"
    sub.write_text("keep me")
    guide=run("season",showID=9876,season=2)["metadata"]
    assert guide["episodes"][0]["code"]=="S02E01"
    assert guide["episodes"][1]["overview"]=="Test summary 2"
    assert guide["episodes"][1]["air_date"]=="2025-01-03"
    assert not (cache/"runs").exists()
    args=dict(folder=str(media),files=[],recursive=True)
    assert len(run("watch",**args)["files"])==2
    run("volume",**args)
    result=run("scan",binary=previous,**args,refs=str(refs),variants=0,model="small",audio="off",device="auto",showID=9876,season=2)
    rows=result["plan"]["rows"]
    assert [row["candidates"][0]["episode"] for row in rows]==[2,1],rows
    assert rows[0]["evidence"]["seconds"]==65
    assert run("season",showID=9876,season=2)["metadata"]["episodes"][0]["subtitles"][0]["end"]==280
    assert all(r["status"]=="high" for r in rows)
    assert run("history")["history"][0]["path"]==result["path"]
    assert run("open",plan=result["path"])["plan"]==result["plan"]
    if previous==worker:
        assert all(r["confidence"]=="High confidence" for r in rows)
    absolute=run("preview",plan=result["path"],selection={"1":2},dvd="+24",pattern="{code} - {title}")
    assert Path(absolute["actions"][0]["destination"]).name=="026 - Part 2.mkv"
    q=dict(plan=result["path"],selection={"1":2},sidecars=True,dvd="2,1",pattern="{code} {title}")
    preview=run("preview",**q)
    assert len(preview["actions"])==2
    if previous!=worker:
        preview=run("preview",binary=previous,**q)
    applied=run("apply",binary=previous,digest=preview["digest"],**q)
    assert (media/"S02E01 Part 2.en.srt").read_text()=="keep me" and (media/"title2.mkv").is_file()
    undo=dict(plan=result["path"],undo=applied["journal"])
    run("apply",digest=run("preview",**undo)["digest"],**undo)
    assert sub.read_text()=="keep me" and (media/"title1.mkv").is_file()
    if previous!=worker:
        print("Prior build plan and undo journal read successfully")
    saved=run("reload",plan=result["path"])
    assert len(saved["locations"])==2 and not saved["excluded"]
    assert run("preview",reloadID=saved["reloadID"],**q)["actions"]==preview["actions"]
    # Simulate loss of the last journal write after a successful move.
    crash=run("apply",digest=run("preview",**q)["digest"],**q)
    journal=Path(crash["journal"])
    lines=journal.read_text().splitlines(keepends=True)
    journal.write_text("".join(lines[:-1]))
    assert str(journal) in run("history")["history"][0]["interrupted"]
    recovery=dict(plan=result["path"],undo=str(journal),recover=True)
    changes=run("preview",**recovery)
    assert len(changes["actions"])==2
    run("apply",digest=changes["digest"],**recovery)
    assert sub.read_text()=="keep me" and (media/"title1.mkv").is_file()
    (media/"title3.mkv").write_bytes((media/"title1.mkv").read_bytes())
    repeated=run("scan",**args,refs=str(refs),variants=0,model="small",audio="off",device="auto",showID=9876,season=2)
    duplicate=repeated["plan"]["rows"][2]
    assert "Duplicate" in duplicate["reason"] and duplicate["status"]!="high"
    print("Native worker passed offline scan, evidence, volume, watch, history, naming, sidecar and undo checks.")
    maze=cache.parents[1]/"tmdb-maze-9876"/"season-02"
    maze.mkdir(parents=True)
    linked=dict(meta,maze_id=9876,imdb_id="tt1234567")
    del linked["tmdb_id"]
    (maze/"season.json").write_text(json.dumps(linked))
    assert run("season",showID=9876,season=2,maze=True)["metadata"]["imdb_id"]=="tt1234567"
    # Previous queued jobs can contain an obsolete legacy import setting.
    local=dict(args,variants=0,model="small",audio="off",device="auto",showID=9876,season=2,maze=True,importOld=True)
    for source in (str(refs),""):
        scanned=run("scan",**local,refs=source)["plan"]
        assert scanned["reference_count"]==2 and scanned["metadata"]["maze_id"]==9876
        assert [r["candidates"][0]["episode"] for r in scanned["rows"][:2]]==[2,1]
    print("TVmaze local scan, provider isolation and rescan without a subtitle folder passed.")

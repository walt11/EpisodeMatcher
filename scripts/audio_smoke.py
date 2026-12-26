"""Optional online smoke test. Downloads public Whisper weights into HF_HOME."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

exe = Path(sys.argv[1]).resolve()
ffmpeg = exe.parents[1] / "Frameworks/media-tools/ffmpeg"
env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home()),
       "HF_HOME": os.environ["HF_HOME"], "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1"}
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    refs = root / "refs"
    refs.mkdir()
    meta = {"show": "Harbor", "year": "2020", "season": 1, "tmdb_id": 123,
            "episodes": [{"episode": 1, "title": "Morning", "runtime": 1, "tmdb_episode_id": 101}]}
    (root / "season.json").write_text(json.dumps(meta))
    dialogue = """When we reached the station the morning train had already left.
    I looked down at my watch and wondered whether we would arrive in time for dinner.
    There was a small green boat at the other end of the harbor.
    The captain said he could take us across the water if we helped him load the boxes.
    We spent the afternoon looking for a map of the island and a place to buy fresh bread.
    By the time we reached the village the windows were glowing with warm yellow light.
    We found a little house with a blue door and a garden full of flowers.
    My brother waited outside while I went inside to ask for directions."""
    text = refs / "S01E01.txt"
    text.write_text(dialogue)
    subprocess.run(["say", "-v", "Samantha", "-f", text, "-o", root/"speech.aiff"], check=True)
    subprocess.run([ffmpeg, "-v", "error", "-i", root/"speech.aiff", "-c:a", "pcm_s16le",
                    root/"audio.mkv"], check=True)
    plan = root/"plan.json"
    subprocess.run([exe, "--engine-worker", "scan", "--metadata", root/"season.json",
                    "--refs", refs, "--input", root, "--plan", plan, "--audio", "always",
                    "--device", "auto"], env=env, check=True, timeout=600)
    row = json.loads(plan.read_text())["rows"][0]
    assert not row["warnings"], row
    candidate = row["candidates"][0]
    assert candidate["method"] == "audio" and candidate["hits"] > 10, row
    print("Packaged audio transcription verified.", candidate["hits"], "matching phrases")

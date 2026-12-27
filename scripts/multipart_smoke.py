"""Test a synthetic 43-minute MKV against three London listings with shifted numbers.

Run from the repository root with PYTHONPATH=. and the bundled ffmpeg on PATH.
No account data, subtitle downloads or actual episode dialogue are used.
"""
import os
from pathlib import Path
import random
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

import desktop
import episode_matcher as em


def api(url, headers=None, payload=None, raw=False):
    if raw:
        return texts[int(url.split("/")[-1])].encode()
    if payload:
        return {"link": "https://example.org/" + str(payload["file_id"])}
    assert "parent_imdb_id=1266020" in url
    listings = []
    for index, title in enumerate(("London", "London Part 1", "London Part 2"), 1):
        details = dict(title=title, season_number=6, episode_number=index, parent_imdb_id=1266020)
        listings.append(dict(attributes=dict(language="en", feature_details=details,
                                             files=[dict(file_id=index)])))
    return dict(data=listings)


def cue(n):
    return " ".join(random.Random(n).choices([f"topic{n}word{i}" for i in range(100)], k=400))


texts = {
    2: "1\n00:05:00,000 --> 00:10:00,000\n" + cue(1) + "\n",
    3: "2\n00:30:00,000 --> 00:35:00,000\n" + cue(2) + "\n",
}
with (
    TemporaryDirectory() as temp,
    patch.object(desktop, "CACHE", Path(temp).resolve() / "cache"),
    patch.object(em, "request", side_effect=api),
    patch.object(em, "opensubtitles_session", return_value=("https://example.org", "test")),
    patch("episode_matcher_gui.native_keychain", return_value=None),
    patch.dict(os.environ, OPENSUBTITLES_API_KEY="test"),
):
    root = Path(temp).resolve()
    folder = desktop.season_folder(174, 6, True)
    folder.mkdir(parents=True)
    episodes = [dict(episode=i, title=f"London ({i})", runtime=30) for i in (1, 2)]
    em.json_write(folder / "season.json", dict(show="Parks and Recreation", maze_id=174,
                  imdb_id="tt1266020", season=6, episodes=episodes))
    source = root / "disc"
    source.mkdir()
    sub = root / "text.srt"
    sub.write_text(texts[2] + "\n" + texts[3])
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=size=64x64:rate=1:duration=2580", "-i", sub,
                    "-c:v", "ffv1", "-c:s", "srt", source / "disc.mkv"], check=True)
    q = dict(folder=str(source), showID=174, maze=True, season=6, variants=1,
             choices={"1": 2, "2": 3}, model="small", recursive=True, audio="off", device="auto")
    row = desktop.scan(q)["plan"]["rows"][0]
    print(row.get("combined"), row["status"], row["reason"])
    assert row["status"] == "review" and row["combinedEpisodes"] == [1, 2]
    assert {c["reference"] for c in row["candidates"]} == {
        "S06E01.selected.2.srt", "S06E02.selected.3.srt"
    }
    try:
        desktop.scan(dict(q, choices={"1": 999}))
    except ValueError as exc:
        assert "Selected subtitle unavailable" in str(exc)
        print("Stale selection rejected")
    else:
        raise AssertionError("Scan silently substituted an unavailable subtitle")

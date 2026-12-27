"""Read-only episode and subtitle listing comparisons. Never request download links."""
from itertools import zip_longest
from pathlib import Path
import os
import re
import unicodedata

import episode_matcher as em


# Accept the common "London (1)", "London, Part 1" and "London - Pt. II" conventions.
PART = re.compile(r"(?i)(?:\b(?:part|pt)[\s._-]*|\()([1-9]\d?|iii|ii|iv|i|one|two|three|four)\)?\s*$")
NUMBERS = {"i":1, "ii":2, "iii":3, "iv":4, "one":1, "two":2, "three":3, "four":4}


def split_title(title):
    title = unicodedata.normalize("NFKC", title).strip()
    match = PART.search(title)
    if not match:
        return title, None
    word = match[1].lower()
    base = title[:match.start()].rstrip(" ,:.-–—(")
    if not base:
        return title, None
    return base, int(word) if word.isdigit() else NUMBERS[word]


def last_cue(path):
    """The last timecode is evidence about subtitle length, not a video runtime."""
    try:
        if path.is_symlink() or path.stat().st_size > em.MAX_DOWNLOAD:
            return None
        cues = re.findall(r"-->\s*(\d{1,2}):(\d\d):(\d\d)", em.read_subtitle(path))
        return max((int(h)*3600 + int(m)*60 + int(s) for h,m,s in cues),default=None)
    except (ValueError, OSError):
        return None


def describe(meta, refs):
    episodes = []
    groups = {}
    for source in sorted(meta["episodes"],key=lambda e:e["episode"]):
        base, part = split_title(source["title"])
        ep = dict(source,code=em.episode_code(meta,source["episode"]),part=part,
                  base=base, subtitles=[])
        episodes.append(ep)
        groups.setdefault(base.casefold(),[]).append(ep)
    for group in groups.values():
        if len(group)>1:
            for ep in group:
                ep["related"] = [e["episode"] for e in group]
    indexed={e["code"].upper():e for e in episodes}
    for path in sorted(Path(refs).glob("*")):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in {".srt",".vtt",".txt"}:
            continue
        match=em.EP_RE.findall(path.name)
        if len(match)!=1 or int(match[0][0])!=meta["season"]:
            continue
        ep=indexed.get(em.episode_code(meta,int(match[0][1])).upper())
        if ep:
            ep["subtitles"].append(dict(name=path.name,end=last_cue(path)))
    return {**meta,"episodes":episodes}


def label(title, file, release):
    text = " ".join([title,file,release])
    if re.search(r"(?i)S\d+E\d+(?:[. _-]*E\d+|-\d{1,2}(?!\d))|\bparts?[ ._-]*1\s*(?:&|and|\+|-)\s*(?:part\s*)?2\b",text):
        return "Possible combined release"
    parts=set()
    for value in (title,file,release):
        _, part=split_title(value)
        if part:
            parts.add(part)
        for n in re.findall(r"(?i)(?<![a-z])(?:part|pt)[ ._-]*(\d{1,2})(?!\d)",value):
            parts.add(int(n))
    if len(parts)==1:
        return f"Part {parts.pop()}"
    return "Conflicting part labels" if parts else "Part unspecified"


def listings(meta, number):
    selected=next((e for e in meta["episodes"] if e["episode"]==number),None)
    if not selected or not meta.get("tmdb_id"):
        raise ValueError("Choose a TMDB episode to compare OpenSubtitles listings.")
    key=os.environ.get("OPENSUBTITLES_API_KEY")
    if not key:
        raise ValueError("Add an OpenSubtitles API key in Settings to compare listings.")
    headers={"Api-Key":key,"User-Agent":"EpisodeMatcher v"+em.VERSION,"Accept":"application/json"}
    params=dict(parent_tmdb_id=meta["tmdb_id"],season_number=meta["season"],type="episode",
                languages="en",foreign_parts_only="exclude",order_by="download_count",order_direction="desc")
    # Search each related number and also the shared title. Some catalogs give the
    # combined broadcast a different episode number than either individual part.
    numbers=selected.get("related",[number])
    queries=[dict(episode_number=n) for n in dict.fromkeys([number,*numbers])][:3]
    if selected["base"]:
        queries.append(dict(query=selected["base"]))
    entries={}
    partial=False
    for query in queries:
        try:
            result=em.request("https://api.opensubtitles.com/api/v1/subtitles?"+em.opensubtitles_query({**params,**query}),headers)
        except (ValueError,OSError):
            if not entries:
                raise ValueError("OpenSubtitles search failed. Check your API key and connection.") from None
            partial=True
            break
        for record in result.get("data",[]):
            attr=record.get("attributes") or {}
            details=attr.get("feature_details") or {}
            if (str(details.get("parent_tmdb_id"))!=str(meta["tmdb_id"])
                or str(details.get("season_number"))!=str(meta["season"])
                or attr.get("language")!="en" or attr.get("foreign_parts_only")):
                continue
            title=details.get("title") or details.get("movie_name") or ""
            release=attr.get("release") or ""
            for file in attr.get("files") or []:
                fid=file.get("file_id")
                if type(fid) is not int:
                    continue
                name=file.get("file_name") or ""
                entries[fid]=dict(id=fid,title=title,release=release,file=name,
                                  episode=str(details.get("episode_number") if details.get("episode_number") is not None else "—"),
                                  part=label(title,name,release))
    # Show an example of every part before the next release of the same type.
    buckets = {}
    for entry in entries.values():
        buckets.setdefault(entry["part"], []).append(entry)
    rows = [entry for group in zip_longest(*buckets.values()) for entry in group if entry]
    return dict(entries=rows,partial=partial)

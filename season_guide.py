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


def long_ratio(minutes):
    # A half-hour broadcast slot can contain ~21 minutes of actual dialogue.
    return 1.35 if minutes in (30,60) else 1.65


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
            cue=last_cue(path)
            ref=dict(name=path.name,end=cue)
            minutes=ep.get("runtime")
            if cue and minutes and cue>=minutes*60*long_ratio(minutes):
                ref["longCut"]=True
            ep["subtitles"].append(ref)
    import statistics
    durations=[ep["runtime"] for ep in episodes if ep.get("runtime")]
    typical=statistics.median(durations) if durations else 0
    for ep in episodes:
        if typical and (ep.get("runtime") or 0)>=typical*long_ratio(typical):
            ep["longCut"]=True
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
    if not selected:
        raise ValueError("Choose an episode to compare OpenSubtitles listings.")
    key=os.environ.get("OPENSUBTITLES_API_KEY")
    if not key:
        raise ValueError("Add an OpenSubtitles API key in Settings to compare listings.")
    headers={"Api-Key":key,"User-Agent":"EpisodeMatcher v"+em.VERSION,"Accept":"application/json"}
    identity=parent(meta)
    params=dict(**identity,season_number=meta["season"],type="episode",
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
            if (not same_series(details,identity)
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
    # Keep part labels interleaved within each episode and unknown numbers last.
    rows.sort(key=lambda row: int(row["episode"]) if row["episode"].isdecimal() else float("inf"))
    return dict(entries=rows,partial=partial)


def imdb_id(value):
    return value if isinstance(value,str) and re.fullmatch(r"tt[0-9]{7,12}",value) else None


def parent(meta):
    if meta.get("maze_id"):
        external = imdb_id(meta.get("imdb_id"))
        if not external:
            raise ValueError("TVmaze has no IMDb link for this series. Refresh the guide, choose TMDB or add local subtitles.")
        return {"parent_imdb_id":int(external[2:])}
    return {"parent_tmdb_id":meta["tmdb_id"]}


def same_series(detail, identity):
    for field, expected in identity.items():
        raw = str(detail.get(field,"")).removeprefix("tt")
        if not raw.isdecimal() or int(raw)!=expected:
            return False
    return True


def other_season(meta, maze_loader):
    season=meta["season"]
    if meta.get("maze_id"):
        external=imdb_id(meta.get("imdb_id"))
        if not external:
            raise ValueError("No IMDb link for this TVmaze series.")
        shows=em.tmdb("/find/"+external,external_source="imdb_id").get("tv_results",[])
        if len(shows)!=1 or type(shows[0].get("id")) is not int:
            raise ValueError("No unique TMDB series for this IMDb ID.")
        return em.tmdb_season(shows[0]["id"],season)
    ids=em.tmdb(f"/tv/{meta['tmdb_id']}/external_ids")
    external=imdb_id(ids.get("imdb_id"))
    if not external:
        raise ValueError("No IMDb link for this TMDB series.")
    show=em.request("https://api.tvmaze.com/lookup/shows?imdb="+external)
    if (show.get("externals") or {}).get("imdb")!=external or type(show.get("id")) is not int:
        raise ValueError("TVmaze series ID could not be verified.")
    return maze_loader(show["id"],season)


def compare(left,right):
    """Pair unique titles first so a combined premiere cannot shift the whole season."""
    def identity(ep):
        base,part=split_title(ep["title"])
        return em.normalized_title(base),part
    a,b=left["episodes"],right["episodes"]
    remaining={ep["episode"]:ep for ep in b}
    pairs={}
    for exact in (True,False):
        for ep in a:
            n=ep["episode"]
            if n in pairs:
                continue
            if exact:
                matches=[r for r in remaining.values() if identity(r)==identity(ep)]
                if len(matches)!=1 or sum(identity(x)==identity(ep) for x in a)!=1:
                    continue
                other=matches[0]
            elif n in remaining:
                other=remaining[n]
            else:
                continue
            pairs[n]=remaining.pop(other["episode"])
    rows=[]
    for ep in sorted(a,key=lambda e:e["episode"]):
        other=pairs.get(ep["episode"])
        notes=[]
        if not other:
            notes.append("Only here")
        else:
            if ep["episode"]!=other["episode"]:
                notes.append("Number differs")
            if identity(ep)!=identity(other):
                notes.append("Title or part differs")
            if ep.get("air_date") and other.get("air_date") and ep["air_date"]!=other["air_date"]:
                notes.append("Air date differs")
            runtimes=[x.get("runtime") or 0 for x in (ep,other)]
            if min(runtimes)>0 and max(runtimes)>=long_ratio(min(runtimes))*min(runtimes):
                notes.append("Possible combined cut")
        rows.append(dict(left=ep,right=other,issue=" · ".join(notes)))
    rows.extend(dict(right=x,issue="Other provider only") for x in remaining.values())
    rows.sort(key=lambda row: (row.get("left") or row["right"])["episode"])
    return {"rows":rows}

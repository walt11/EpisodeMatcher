"""Conservative secondary evidence for desktop scans. No uploaded dialogue."""
from pathlib import Path
import re
import statistics

import episode_matcher as em


def timed_text(text):
    for block in re.split(r"\r?\n\s*\r?\n", text.strip()):
        match = re.search(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->", block)
        if match:
            h, m, s, fraction = match.groups()
            yield int(h)*3600 + int(m)*60 + int(s) + float("0."+fraction), em.subtitle_tokens(block)


def subtitle_samples(text, duration):
    # Ignore repeated title sequences and end credits near the boundaries.
    samples, excluded = [], 0
    for start, words in timed_text(text):
        if duration and (start < min(90, duration*.07) or start > duration-min(60, duration*.05)):
            excluded += 1
        elif words:
            samples.append((start, words))
    if sum(len(w) for _, w in samples) < 150:
        return list(timed_text(text)), 0
    return samples, excluded


def distinctive(sample, references, df):
    return {g for g in em.grams(sample) if df[g] == 1 and g in references}


def annotate(row, samples, refs, df, metadata, folder):
    candidates = row["candidates"]
    if not candidates:
        return
    best = candidates[0]
    duration = row["duration_seconds"]
    lengths = [ep["runtime"]*60 for ep in metadata["episodes"] if ep.get("runtime")]
    typical = statistics.median(lengths) if lengths else 0
    if typical and 0 < duration < typical*.55:
        row.update(status="review", reason="Possible bonus feature • much shorter than a typical episode")
    from season_guide import long_ratio
    if typical and duration >= long_ratio(typical/60)*typical:
        row["combined"] = f"{duration/60:.0f} min video · typical episode {typical/60:.0f} min"
        row.update(status="review",reason="Possible combined file or extended episode • verify running time")
    # Compare each half independently. Never assign a combined file automatically.
    if duration and samples:
        halves = []
        for half in (False, True):
            words = [w for start, part in samples if (start >= duration/2) == half for w in part]
            ranked = em.rank(words, refs, df, metadata, duration, best["method"])
            if ranked and ranked[0]["unique_hits"] >= 35 and ranked[0]["coverage"] >= .25:
                halves.append(ranked[0]["episode"])
        if len(set(halves)) == 2:
            row.update(status="review", reason=f"Possible combined file • E{halves[0]:02} and E{halves[1]:02} in different halves")
            titles = {ep["episode"]:ep["title"] for ep in metadata["episodes"]}
            row["combined"] = " → ".join(f"E{n:02} {titles[n]}" for n in halves)
            row["combinedEpisodes"] = halves
    if not best["reference"] or not samples:
        return
    ref = next((p for p in Path(folder).rglob("*") if p.name == best["reference"] and p.is_file() and not p.is_symlink()), None)
    if not ref:
        return
    reference = em.subtitle_tokens(em.read_subtitle(ref))
    index = {g:i for i, g in enumerate(zip(reference, reference[1:], reference[2:])) if df[g] == 1}
    for start, words in samples:
        for i, g in enumerate(zip(words, words[1:], words[2:])):
            if g in index:
                j = index[g]
                row["evidence"] = {"seconds": start, "query": " ".join(words[max(0,i-4):i+24]),
                                   "reference": " ".join(reference[max(0,j-4):j+24])}
                return


def signals(row, streams, metadata):
    """Container hints can challenge a match, never authorize one."""
    tags = getattr(streams, "titles", [])
    chapters = getattr(streams, "chapters", 0)
    title = " ".join([Path(row["source"]).stem, *tags])
    top = row["candidates"][0]
    notes = [f"{chapters} chapters · {top['unique_hits']} distinctive phrases"]
    if top.get("runtime_difference_min") is not None:
        notes.append(f"Runtime differs by {top['runtime_difference_min']:.1f} min")
    codes = {tuple(map(int, pair)) for pair in em.EP_RE.findall(title)}
    if codes and codes != {(metadata["season"], top["episode"])}:
        row.update(status="review", reason="Filename or chapter numbering conflicts with dialogue")
    if re.search(r"(?i)\b(trailer|interviews?|deleted scenes?|behind the scenes|featurette|bonus|outtakes?)\b",
                 title.replace("_"," ")):
        row.update(status="review", reason="Possible extra identified by title or chapter metadata")
    from season_guide import label
    if label("",title,"")=="Possible combined release" and not row.get("combined"):
        row["combined"]="Multiple episode numbers in the filename or media title"
    if row.get("combined") and row["status"]!="unmatched":
        if "combined" not in row["reason"].lower():
            row["reason"]="Possible combined file • "+row["reason"]
        row["status"]="review"
    row["signals"] = notes


def reconcile(rows):
    """Reserve clear claims, then resolve contested suggestions by score and margin."""
    taken = set()
    offers = []
    for row in rows:
        ranked = row["candidates"]
        if not ranked:
            continue
        top = ranked[0]
        margin = top["score"] - (ranked[1]["score"] if len(ranked)>1 else 0)
        row.setdefault("signals", []).append(f"Lead over next candidate · {100*margin:.1f} points")
        reason = row["reason"].lower()
        extra = any(word in reason for word in ("possible extra","possible bonus feature"))
        probable = (row["status"]=="review" and top["unique_hits"]>=35 and margin>=.12
                    and top["score"]>=.35 and reason.startswith("dialogue evidence"))
        row["confidence"] = ("Possible extra" if extra else "High confidence" if row["status"]=="high"
                             else "Unmatched" if row["status"]=="unmatched" else "Probable" if probable
                             else "Needs review")
        if row["status"]=="high":
            taken.add(top["episode"])
        elif row["status"]=="review" and not extra and "combined" not in reason and "duplicate" not in reason:
            for c in ranked:
                if c["unique_hits"]>=20 and c["score"]>=.22:
                    offers.append((-c["score"],-margin,row["id"],c["episode"],row))
    used = set()
    for _, _, rid, episode, row in sorted(offers,key=lambda offer:offer[:4]):
        if rid not in used and episode not in taken:
            used.add(rid)
            taken.add(episode)
            row["seasonSuggestion"]=episode
            if episode != row["candidates"][0]["episode"]:
                row["signals"].append(f"Season alternative · E{episode:02} avoids a competing claim. Verify manually.")

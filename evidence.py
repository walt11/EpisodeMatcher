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
        elif typical and duration > 1.65*typical:
            row.update(status="review", reason="Possible combined file or extended episode • verify running time")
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

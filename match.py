"""Match dog clips to headlines by meaning.

Runs locally on the CPU with a small sentence-embedding model: no API calls.
Each clip was described once by a vision model (tools/corpus.py tag); here
those captions, keywords and themes are compared with the page's headlines,
and an assignment solver gives every picture a different dog while making the
page as a whole fit as well as possible.
"""
import hashlib
import json
import os
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / ".cache"
MODEL = "BAAI/bge-small-en-v1.5"
WEIGHTS = {"caption": 0.3, "keywords": 0.2, "themes": 0.5}

# A romping puppy beside a report of deaths reads as a cruel joke, so grave
# headlines lean towards quieter dogs.
GRAVE = [
    "people killed in an attack", "death toll rises", "a funeral for the victims",
    "children killed in war", "fatal shooting", "obituary: has died",
]
LIGHT = [
    "a fun weekend recipe", "a championship game", "a new film and its star",
    "a budget vote", "technology company earnings", "travel tips",
]
BOISTEROUS = {"playful", "goofy", "energetic"}

_model = None


def embed(texts):
    global _model
    if _model is None:
        from fastembed import TextEmbedding

        options = {"cache_dir": str(CACHE / "models"), "threads": os.cpu_count()}
        try:
            _model = TextEmbedding(MODEL, local_files_only=True, **options)
        except Exception:  # first run: download it
            _model = TextEmbedding(MODEL, **options)
    vectors = np.array(list(_model.embed(list(texts), batch_size=128)), dtype=np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def clip_vectors(tags):
    """Vectors for every caption, keyword list and theme, cached until the
    tags change."""
    names = sorted(tags)
    digest = hashlib.sha256((MODEL + json.dumps(tags, sort_keys=True)).encode()).hexdigest()[:16]
    path = CACHE / f"vectors-{digest}.npz"
    if path.exists():
        data = np.load(path)
        return names, data["caption"], data["keywords"], data["themes"], data["owner"]
    captions = embed(tags[n]["caption"] for n in names)
    keywords = embed(", ".join(tags[n]["keywords"]) or n for n in names)
    owner = np.array([i for i, n in enumerate(names) for _ in tags[n]["themes"]], dtype=np.int32)
    themes = embed(t for n in names for t in tags[n]["themes"])
    CACHE.mkdir(exist_ok=True)
    for stale in CACHE.glob("vectors-*.npz"):
        stale.unlink()
    np.savez(path, caption=captions, keywords=keywords, themes=themes, owner=owner)
    return names, captions, keywords, themes, owner


def score(headlines, tags):
    """A headlines x clips matrix; higher is a better fit."""
    names, captions, keywords, themes, owner = clip_vectors(tags)
    queries = embed(headlines)
    by_theme = queries @ themes.T
    best_theme = np.full((len(headlines), len(names)), -1.0, dtype=np.float32)
    for column, clip in enumerate(owner):
        np.maximum(best_theme[:, clip], by_theme[:, column], out=best_theme[:, clip])

    def relative(sims):
        # Some clips are mildly similar to everything. Scoring each clip
        # against its own average leaves what is specific to this headline.
        return (sims - sims.mean(axis=0, keepdims=True)) / sims.std()

    fit = (WEIGHTS["caption"] * relative(queries @ captions.T)
           + WEIGHTS["keywords"] * relative(queries @ keywords.T)
           + WEIGHTS["themes"] * relative(best_theme))
    grave = (queries @ embed(GRAVE).T).max(axis=1) - (queries @ embed(LIGHT).T).max(axis=1)
    boisterous = np.array([tags[n].get("mood") in BOISTEROUS for n in names])
    fit -= np.outer(np.clip(grave, 0, 0.15) / 0.15, boisterous) * 1.0
    fit += np.array([0.08 * (tags[n].get("quality", 3) - 3) for n in names])
    return names, fit


def assign(slots, tags, reserved=(), groups=None):
    """slots: [{"text", "weight"}]. Returns one clip name per slot, or None
    when a slot has no headline. No clip or source group is used twice."""
    pool = {n: t for n, t in tags.items() if n not in reserved}
    wanted = [i for i, s in enumerate(slots) if s["text"]]
    chosen = [None] * len(slots)
    if not wanted or not pool:
        return chosen
    texts = list(dict.fromkeys(slots[i]["text"] for i in wanted))
    names, fit = score(texts, pool)
    row = {t: r for r, t in enumerate(texts)}
    weights = np.array([slots[i].get("weight", 1.0) for i in wanted])[:, None]
    matrix = fit[[row[slots[i]["text"]] for i in wanted]] * weights
    if groups:
        # One column per source group: the group's best clip for each slot.
        gids = {}
        for c, n in enumerate(names):
            gids.setdefault(groups.get(n, n), []).append(c)
        gnames = sorted(gids)
        gmat = np.full((matrix.shape[0], len(gnames)), -1e9)
        winner = {}
        for g, gname in enumerate(gnames):
            cols = gids[gname]
            block = matrix[:, cols]
            best = block.argmax(axis=1)
            gmat[:, g] = block[np.arange(len(block)), best]
            winner[g] = [cols[b] for b in best]
        matrix = gmat
    for r, c in zip(*linear_sum_assignment(matrix, maximize=True)):
        chosen[wanted[r]] = winner[c][r] if groups else names[c]
    if groups:
        chosen = [names[x] if x is not None else None for x in chosen]
    return chosen

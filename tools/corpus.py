#!/usr/bin/env python3
"""Build the tagged dog corpus in dogs/ that the site matches to headlines.

  corpus.py find              list dog videos on Wikimedia Commons
  corpus.py cut               cut short looping clips from them
  corpus.py adopt             convert gifs/*.gif that are not in dogs/ yet
  corpus.py tag               describe each clip with a vision model
  corpus.py build             write approved clips, tags and credits to dogs/

Each stage resumes where it stopped. Working files live in $CORPUS_CACHE
(default .cache/corpus). `tag` needs OPENROUTER_API_KEY. Clips are animated
WebP: about a ninth of the size of the same GIF, which is what lets a large
corpus fit under the 1 GB GitHub Pages limit.
"""
import base64
import concurrent.futures as cf
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GIFS = ROOT / "gifs"
DOGS = ROOT / "dogs"
CACHE = Path(os.environ.get("CORPUS_CACHE", ROOT / ".cache" / "corpus"))
CLIPS = CACHE / "clips"
CANDIDATES = CACHE / "candidates.json"
CUTS = CACHE / "cuts.json"
TAGS = CACHE / "tags.json"

API = "https://commons.wikimedia.org/w/api.php"
# Wikimedia asks heavy users to identify themselves; set this to add a contact.
UA = os.environ.get("CORPUS_USER_AGENT", "dog-clip-finder/1.0")
MODEL = os.environ.get("TAG_MODEL", "anthropic/claude-haiku-5.5")

CLIP_SECONDS = 3
MAX_CLIPS = 6

# deepcat walks the category tree; the plain searches add news-like variety.
QUERIES = [
    'deepcat:"Videos of dogs"',
    'deepcat:"Dogs"',
    'deepcat:"Working dogs"',
    'deepcat:"Dog sports"',
    'deepcat:"Dog training"',
    '"military working dog"',
    '"police dog"',
    '"service dog"',
    '"therapy dog"',
    '"guide dog"',
    '"search and rescue" dog',
    '"sled dogs"',
    '"dog show"',
    '"dog park"',
    "K-9 handler",
    "puppies",
    "intitle:dog",
    "intitle:dogs",
    "intitle:puppy",
    "intitle:hund",
    "intitle:chien",
    "intitle:perro",
    'deepcat:"Dogs in water"',
    'deepcat:"Sled dogs"',
    'deepcat:"Puppies"',
    '"dog swimming"',
    '"dogs swimming"',
    '"dog surfing"',
    '"dog running"',
    '"dogs running"',
    '"dog catching"',
    '"dog frisbee"',
    '"dog agility"',
    '"dog tricks"',
    '"dog costume"',
    '"dogs in snow"',
    '"puppies playing"',
    '"dog sleeping"',
    '"dog eating"',
    '"dog grooming"',
    '"dog herding"',
    '"sheepdog"',
    '"dog on a skateboard"',
    '"dog jumping"',
    '"dog show" grooming',
]


def load(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    tmp.replace(path)


def request(url, data=None, headers=None, timeout=60):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


# -- find ------------------------------------------------------------------
def commons(params):
    """Query Commons one request at a time, waiting when it asks us to."""
    url = API + "?" + urllib.parse.urlencode({"action": "query", "format": "json", "maxlag": 5, **params})
    for attempt in range(8):
        try:
            data = json.loads(request(url))
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 503):
                raise
            data = {"error": {"info": f"HTTP {exc.code}"}}
        if "error" not in data:
            time.sleep(1)
            return data
        time.sleep(min(120, 15 * (attempt + 1)))
    raise RuntimeError(data["error"]["info"])


def pick_source(info):
    """Smallest transcode that is still wide enough for a homepage slot."""
    options = [d for d in info.get("derivatives", []) if "webm" in d.get("type", "") and d.get("width", 0) >= 400]
    if options:
        return min(options, key=lambda d: (d["width"], d.get("bandwidth", 0)))["src"]
    return info["url"]


def strip_tags(value):
    return " ".join(re.sub(r"<[^>]+>", " ", value or "").split())


def find():
    found = load(CANDIDATES, {})
    done = set(found.pop("_queries", []))
    for query in QUERIES:
        if query in done:
            continue
        before, cont = len(found), {}
        try:
            while True:
                data = commons({
                    "generator": "search", "gsrsearch": f"{query} filetype:video", "gsrnamespace": 6,
                    "gsrlimit": 50, "prop": "videoinfo", "viprop": "url|size|mime|extmetadata|derivatives", **cont,
                })
                for page in data.get("query", {}).get("pages", {}).values():
                    info = (page.get("videoinfo") or [{}])[0]
                    if not info.get("url") or info.get("width", 0) < 300 or info.get("duration", 0) < 1.5:
                        continue
                    meta = info.get("extmetadata", {})
                    # Nobody at Commons has confirmed the licence of these yet.
                    if "License review needed" in meta.get("Categories", {}).get("value", ""):
                        continue
                    found[page["title"]] = {
                        "src": pick_source(info),
                        "duration": info["duration"],
                        "page": info["descriptionurl"],
                        "artist": strip_tags(meta.get("Artist", {}).get("value")) or "unknown",
                        "license": meta.get("LicenseShortName", {}).get("value", "unknown"),
                        "license_url": meta.get("LicenseUrl", {}).get("value", ""),
                    }
                cont = data.get("continue")
                if not cont or cont.get("gsroffset", 0) >= 600:
                    break
            done.add(query)
        except RuntimeError as exc:
            print(f"{query}: {exc}", flush=True)
        save(CANDIDATES, {**found, "_queries": sorted(done)})
        print(f"{query}: +{len(found) - before} (total {len(found)})", flush=True)


# -- cut -------------------------------------------------------------------
def slug(title):
    name = re.sub(r"^File:|\.[A-Za-z0-9]+$", "", title)
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "dog"


def encode(src, dest, start=None):
    cmd = ["ffmpeg", "-y", "-v", "error", "-nostdin"]
    if start is not None:
        cmd += ["-ss", f"{start:.2f}", "-t", str(CLIP_SECONDS)]
    cmd += ["-i", str(src), "-an", "-vf", "fps=10,scale='min(400,iw)':-2:flags=lanczos",
            "-c:v", "libwebp_anim", "-q:v", "45", "-compression_level", "5", "-loop", "0", str(dest)]
    subprocess.run(cmd, check=True, timeout=300, capture_output=True)


def length(src):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(src)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 1)


def strip(src, dest, start=None):
    """Three evenly spaced frames side by side, for the vision model. ffmpeg
    cannot read animated WebP, so this is made from the source, not the clip."""
    seconds = CLIP_SECONDS if start is not None else length(src)
    cmd = ["ffmpeg", "-y", "-v", "error", "-nostdin"]
    if start is not None:
        cmd += ["-ss", f"{start:.2f}", "-t", str(CLIP_SECONDS)]
    # tpad repeats the last frame, so a short clip never leaves a black tile.
    cmd += ["-i", str(src), "-an", "-vf",
            f"fps={3 / max(seconds, 0.1):.4f},scale=320:-2,tpad=stop_mode=clone:stop=3,tile=3x1:padding=6",
            "-frames:v", "1", "-q:v", "4", str(dest)]
    subprocess.run(cmd, check=True, timeout=300, capture_output=True)
    if not dest.exists():
        raise RuntimeError("no frames")


def starts_for(duration):
    count = max(1, min(MAX_CLIPS, int(duration // 7)))
    span = max(0.0, duration - CLIP_SECONDS)
    return [span * (i + 0.5) / count for i in range(count)]


def cut():
    found = {k: v for k, v in load(CANDIDATES, {}).items() if k != "_queries"}
    cuts = load(CUTS, {})
    lock = threading.Lock()
    CLIPS.mkdir(parents=True, exist_ok=True)
    taken = {c["name"] for cs in cuts.values() for c in cs["clips"]} | {p.stem for p in GIFS.glob("*.gif")}
    todo = [t for t in found if t not in cuts]
    print(f"{len(todo)} videos to cut", flush=True)
    gate = threading.Semaphore(6)

    def process(title, item, raw):
        made = []
        try:
            for start in starts_for(item["duration"]):
                with lock:
                    base = name = slug(title)
                    n = 2
                    while name in taken:
                        name, n = f"{base}-{n}", n + 1
                    taken.add(name)
                try:
                    encode(raw, CLIPS / f"{name}.webp", start)
                    strip(raw, CLIPS / f"{name}.jpg", start)
                    made.append({"name": name, "start": round(start, 2)})
                except Exception:
                    (CLIPS / f"{name}.webp").unlink(missing_ok=True)
        finally:
            raw.unlink(missing_ok=True)
            gate.release()
            with lock:
                cuts[title] = {"clips": made}
                save(CUTS, cuts)
                if len(cuts) % 20 == 0:
                    print(f"{len(cuts)} videos, {sum(len(c['clips']) for c in cuts.values())} clips", flush=True)

    with cf.ThreadPoolExecutor(6) as pool:
        for i, title in enumerate(todo):
            item = found[title]
            gate.acquire()
            raw = CACHE / f"raw-{i}.webm"
            # Downloads stay sequential and paced: Commons blocks greedy bots.
            for attempt in range(4):
                r = subprocess.run(["curl", "-sfL", "--max-time", "240", "--max-filesize", "150000000",
                                    "-A", UA, "-o", str(raw), "-w", "%{http_code}", item["src"]],
                                   capture_output=True, text=True)
                if r.returncode == 0 or "429" not in r.stdout:
                    break
                time.sleep(45 * (attempt + 1))
            time.sleep(1)
            if r.returncode != 0:
                raw.unlink(missing_ok=True)
                gate.release()
                print(f"skip {title}: curl {r.returncode} {r.stdout}", flush=True)
                continue
            pool.submit(process, title, item, raw)
    print(f"done: {sum(len(c['clips']) for c in cuts.values())} clips", flush=True)


def adopt():
    """Bring GIFs added by hand (or by another process) into the corpus."""
    CLIPS.mkdir(parents=True, exist_ok=True)

    def one(gif):
        out = CLIPS / f"{gif.stem}.webp"
        if out.exists() and (CLIPS / f"{gif.stem}.jpg").exists():
            return 0
        try:
            encode(gif, out)
            strip(gif, CLIPS / f"{gif.stem}.jpg")
            return 1
        except Exception as exc:
            print(f"skip {gif.name}: {exc}", flush=True)
            out.unlink(missing_ok=True)
            return 0

    with cf.ThreadPoolExecutor(6) as pool:
        print(f"adopted {sum(pool.map(one, sorted(GIFS.glob('*.gif'))))} gifs", flush=True)


# -- tag -------------------------------------------------------------------
PROMPT = """These three frames, in time order, come from one short looping clip. The clip may stand in for a news photo on a parody of a newspaper homepage where every picture is a dog.

Judge strictly what is visible; do not trust any file name.

- has_dog: true only if a real, living domestic dog is clearly recognisable. False for cats, wolves, horses, other animals, people alone, drawings, cartoons, statues, maps, diagrams, title cards.
- prominence: 0 no dog, 1 dog is tiny, hidden or cut off, 2 dog is clear but shares the frame, 3 dog is the obvious subject.
- acceptable: false if there is injury, surgery, a carcass, mating, a close view of genitals, cruelty or obvious suffering, or large text, captions or logos covering the picture.
- quality: 1 unusable blur or darkness to 5 sharp and well lit.
- caption: one literal sentence saying what the dog looks like, what it is doing, and where.
- keywords: 6 to 12 concrete words or short phrases for the action, place, objects, weather, people and mood.
- themes: 8 to 12 short news subjects this particular clip could illustrate, some literal and some dry visual wit that follows from what the dog is doing. Cover several sections where they fit: politics, war, courts, business, technology, science, health, sports, arts, food, travel, weather, family, opinion. Each must be explained by something visible in this clip. Leave out subjects that would suit any dog picture.
- mood: the single word that fits the clip best."""

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["has_dog", "prominence", "acceptable", "quality", "caption", "keywords", "themes", "mood"],
    "properties": {
        "has_dog": {"type": "boolean"},
        "prominence": {"type": "integer"},
        "acceptable": {"type": "boolean"},
        "quality": {"type": "integer"},
        "caption": {"type": "string"},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "themes": {"type": "array", "items": {"type": "string"}},
        "mood": {"type": "string", "enum": ["playful", "goofy", "energetic", "calm", "sleepy", "sad", "alert", "tense", "proud"]},
    },
}


def describe(jpg):
    image = base64.b64encode(jpg.read_bytes()).decode()
    body = json.dumps({
        "model": MODEL,
        "max_tokens": 4000,
        "reasoning": {"enabled": False},
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image}"}},
        ]}],
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "clip", "strict": True, "schema": SCHEMA}},
        "usage": {"include": True},
    }).encode()
    headers = {"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}", "Content-Type": "application/json"}
    for attempt in range(5):
        try:
            reply = json.loads(request("https://openrouter.ai/api/v1/chat/completions", body, headers, 120))
            tags = json.loads(reply["choices"][0]["message"]["content"])
            return tags, reply.get("usage", {}).get("cost", 0) or 0
        except (urllib.error.URLError, KeyError, ValueError, TimeoutError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 401, 402, 403, 404):
                raise RuntimeError(f"HTTP {exc.code}: {exc.read()[:300]!r}") from None
            last = exc
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"gave up: {last}")


CURATED = set(load(GIFS / "list.json", []))
# Includes clips taken out by hand: TV and studio footage, unconfirmed licences.
REFUSED = set(load(DOGS / "refused.json", []))


MILITARY = re.compile(
    r"soldier|camouflage|military|army\b|marines|troops?\b|tactical|infantry|fatigues|mwd|k-?9 unit"
    r"|\bmwd\b|air force|navy\b|coast guard|police dog|politie|police officer", re.I)

# Real attacks and deaths, two sources that do not belong on the page, and one
# clip ("dog") whose source is unknown.
UNSUITABLE = re.compile(r"^dog$|attack|hung-to-death|husky-kills|hermann-g|the-andrew-show", re.I)


def approved(name, tags):
    if name in REFUSED:
        return False
    if MILITARY.search(name) or MILITARY.search(tags["caption"]) or UNSUITABLE.search(name):
        return False
    # gifs/list.json was picked by hand, and that outranks the model.
    if f"{name}.gif" in CURATED:
        return True
    return tags["has_dog"] and tags["acceptable"] and tags["prominence"] >= 2 and tags["quality"] >= 3


def tag(only=None):
    tags = load(TAGS, {})
    todo = [p for p in sorted(CLIPS.glob("*.jpg")) if p.stem not in tags and (not only or p.stem in only)]
    print(f"{len(todo)} clips to tag with {MODEL}", flush=True)
    lock, cost, failures = threading.Lock(), 0.0, 0
    with cf.ThreadPoolExecutor(12) as pool:
        jobs = {pool.submit(describe, p): p.stem for p in todo}
        for n, job in enumerate(cf.as_completed(jobs), 1):
            try:
                result, spent = job.result()
            except Exception as exc:
                failures += 1
                print(f"failed {jobs[job]}: {exc}", flush=True)
                if failures > 20:
                    pool.shutdown(cancel_futures=True)
                    raise SystemExit("too many failures")
                continue
            with lock:
                tags[jobs[job]] = result
                cost += spent
                if n % 50 == 0:
                    save(TAGS, tags)
                    print(f"{n}/{len(todo)} tagged, ${cost:.3f}", flush=True)
    save(TAGS, tags)
    print(f"{len(tags)} tagged, {sum(approved(n, t) for n, t in tags.items())} approved, {failures} failed, ${cost:.3f}", flush=True)


# -- build -----------------------------------------------------------------
# Commons author fields that do not survive strip_tags().
AUTHORS = {
    "Agility": "Caronna (assumed)",
    "Madsen Scratching His Back": "[Designermadsen](https://commons.wikimedia.org/wiki/User:Designermadsen)",
    "Summer Dog - video": "[OakleyOriginals](https://www.flickr.com/photos/oakleyoriginals/)",
}


def build():
    tags, cuts = load(TAGS, {}), load(CUTS, {})
    found = load(CANDIDATES, {})
    DOGS.mkdir(exist_ok=True)
    old = load(DOGS / "tags.json", {})
    kept = {}
    for name, t in sorted(tags.items()):
        clip = CLIPS / f"{name}.webp"
        if approved(name, t) and clip.exists():
            kept[name] = {k: t[k] for k in ("caption", "keywords", "themes", "mood", "prominence", "quality")}
            dest = DOGS / clip.name
            if not dest.exists() or dest.stat().st_size != clip.stat().st_size:
                shutil.copyfile(clip, dest)
    # Clips judged and refused are recorded so nothing re-adds them by accident.
    refused = sorted(set(load(DOGS / "refused.json", [])) | {n for n, t in tags.items() if not approved(n, t)})
    for name, t in old.items():
        if name not in tags:
            kept[name] = t
    for path in DOGS.glob("*.webp"):
        if path.stem not in kept:
            path.unlink()
    save(DOGS / "tags.json", dict(sorted(kept.items())))
    save(DOGS / "refused.json", refused)

    lines = []
    for title, item in sorted(cuts.items()):
        names = [c["name"] for c in item["clips"] if c["name"] in kept]
        if names and title in found:
            f = found[title]
            lic = f"[{f['license']}]({f['license_url']})" if f["license_url"] else f["license"]
            label = re.sub(r"^File:|\.[A-Za-z0-9]+$", "", title)
            lines.append(f"- {', '.join(f'`{n}`' for n in names)}: [{label}]({f['page']}) by {AUTHORS.get(label, f['artist'])}, {lic}\n")
    (DOGS / "CREDITS.md").write_text(
        "# Credits\n\nCut, resized and converted to animated WebP from these Wikimedia Commons files. Clips made\n"
        "from CC BY-SA files are under the same licence as their source. Clips that are not listed here\n"
        "come from `gifs/`; see `gifs/CREDITS.md`.\n\n" + "".join(lines))
    size = sum(p.stat().st_size for p in DOGS.glob("*.webp")) / 1e6
    print(f"{len(kept)} dogs, {size:.0f} MB, {len(refused)} refused")


if __name__ == "__main__":
    stages = {"find": find, "cut": cut, "adopt": adopt, "tag": tag, "build": build}
    if len(sys.argv) < 2 or sys.argv[1] not in stages:
        raise SystemExit(__doc__)
    if sys.argv[1] == "tag" and len(sys.argv) > 2:
        tag(set(sys.argv[2:]))
    else:
        stages[sys.argv[1]]()

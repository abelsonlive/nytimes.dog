#!/usr/bin/env python3
"""Fetch more dog GIFs from Wikimedia Commons so the page never repeats a dog.

Strategy: first take ready-made animated GIFs (cheap), then cut short clips
from dog videos (webm/ogv) — same as the original corpus. Everything is
resized to <=400px wide. Credits are appended to gifs/CREDITS.md in the
existing format. Usage: tools/fetch_more_gifs.py [target_count]
"""
import json
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GIFS = ROOT / "gifs"
CREDITS = GIFS / "CREDITS.md"
API = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "dog-clip-finder/1.0"}
TARGET = int(sys.argv[1]) if len(sys.argv) > 1 else 160
MAX_W = 400


def api(**params):
    params.update({"action": "query", "format": "json"})
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def search_files(term, mime, limit=50, offset=0):
    data = api(
        generator="search",
        gsrsearch=f"{term} filemime:{mime}",
        gsrnamespace=6,
        gsrlimit=limit,
        gsroffset=offset,
        prop="imageinfo",
        iiprop="url|size|mime|extmetadata",
    )
    pages = (data.get("query") or {}).get("pages", {})
    out = []
    for p in pages.values():
        ii = (p.get("imageinfo") or [{}])[0]
        if ii.get("mime") != mime or not ii.get("url"):
            continue
        meta = ii.get("extmetadata") or {}
        out.append({
            "title": p["title"],
            "url": ii["url"],
            "page": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(p["title"].replace(" ", "_")),
            "artist": re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", "unknown")).strip(),
            "license": (meta.get("LicenseShortName") or {}).get("value", "unknown"),
            "license_url": (meta.get("LicenseUrl") or {}).get("value", ""),
            "width": ii.get("width", 0),
            "size": ii.get("size", 0),
        })
    return out


def slug(title, taken):
    name = re.sub(r"^File:", "", title)
    name = re.sub(r"\.(gif|webm|ogv|mp4)$", "", name, flags=re.I)
    name = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "dog"
    base, i = name, 2
    while name in taken:
        name = f"{base}-{i}"
        i += 1
    taken.add(name)
    return name


def category_files(category, mimes, limit=500):
    """List files in a Commons category with imageinfo, filtered by mime."""
    out, cont = [], {}
    while len(out) < limit:
        data = api(
            generator="categorymembers",
            gcmtitle=f"Category:{category}",
            gcmtype="file",
            gcmlimit=50,
            prop="imageinfo",
            iiprop="url|size|mime|extmetadata",
            **cont,
        )
        pages = (data.get("query") or {}).get("pages", {})
        for p in pages.values():
            ii = (p.get("imageinfo") or [{}])[0]
            if ii.get("mime") not in mimes or not ii.get("url"):
                continue
            meta = ii.get("extmetadata") or {}
            out.append({
                "title": p["title"],
                "url": ii["url"],
                "page": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(p["title"].replace(" ", "_")),
                "artist": re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", "unknown")).strip(),
                "license": (meta.get("LicenseShortName") or {}).get("value", "unknown"),
                "license_url": (meta.get("LicenseUrl") or {}).get("value", ""),
                "width": ii.get("width", 0),
                "size": ii.get("size", 0),
            })
        if "continue" not in data:
            break
        cont = data["continue"]
    return out


def download(url, dest):
    import time

    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as f:
                f.write(resp.read())
            time.sleep(1.5)  # polite pacing; Wikimedia 429s aggressive bots
            return
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 2:
                time.sleep(30)
                continue
            raise


def is_animated_gif(path):
    r = subprocess.run(
        ["ffprobe", "-v", "quiet", "-count_frames", "-select_streams", "v:0",
         "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True)
    try:
        return int(r.stdout.strip().split("\n")[0]) > 1
    except ValueError:
        return False


def shrink_gif(src, dest):
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-i", str(src),
        "-vf", f"scale='min({MAX_W},iw)':-1:flags=lanczos,fps=15",
        str(dest)], check=True)


def video_to_gif(src, dest, start):
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-ss", str(start), "-t", "3", "-i", str(src),
        "-vf", f"fps=12,scale={MAX_W}:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer",
        str(dest)], check=True)


def duration(path):
    r = subprocess.run(
        ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def credit_line(names, f):
    lic = f"[{f['license']}]({f['license_url']})" if f["license_url"] else f["license"]
    title = re.sub(r"^File:|\.[a-z0-9]+$", "", f["title"], flags=re.I)
    names_md = ", ".join(f"`{n}.gif`" for n in names)
    return f"- {names_md}: [{title}]({f['page']}) by {f['artist']}, {lic}\n"


def main():
    taken = {p.stem for p in GIFS.glob("*.gif")}
    added, credits = 0, []

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # Pass 1: ready-made animated GIFs
        seen_urls = set()
        for offset in range(0, 500, 50):
            if added >= TARGET:
                break
            try:
                files = search_files("dog animated", "image/gif", offset=offset)
            except Exception as exc:
                print(f"search failed: {exc}")
                break
            for f in files:
                if added >= TARGET or f["url"] in seen_urls or f["width"] < 250 or f["size"] > 30_000_000:
                    continue
                seen_urls.add(f["url"])
                name = slug(f["title"], taken)
                raw, out = tmp / "raw.gif", GIFS / f"{name}.gif"
                try:
                    download(f["url"], raw)
                    if not is_animated_gif(raw):
                        continue
                    shrink_gif(raw, out)
                    if out.stat().st_size > 4_000_000:
                        out.unlink()
                        continue
                    added += 1
                    credits.append(credit_line([name], f))
                    print(f"[{added}/{TARGET}] gif: {name}")
                except Exception as exc:
                    print(f"skip {f['title']}: {exc}")
                    if out.exists():
                        out.unlink()

        # Pass 2: cut clips from videos in Category:Videos of dogs
        try:
            files = category_files("Videos of dogs", {"video/webm", "application/ogg", "video/ogg"})
        except Exception as exc:
            print(f"category listing failed: {exc}")
            files = []
        for f in files:
            if added >= TARGET:
                break
            if f["url"] in seen_urls or f["width"] < 300 or f["size"] > 100_000_000:
                continue
            seen_urls.add(f["url"])
            raw = tmp / ("raw" + Path(f["url"]).suffix)
            try:
                download(f["url"], raw)
                dur = duration(raw)
                if dur < 2:
                    continue
                starts = [dur * 0.25] if added + 2 > TARGET else [dur * 0.25, dur * 0.6]
                names = []
                for s in starts:
                    name = slug(f["title"], taken)
                    out = GIFS / f"{name}.gif"
                    video_to_gif(raw, out, s)
                    if not out.exists() or out.stat().st_size > 4_000_000 or out.stat().st_size < 50_000:
                        out.unlink(missing_ok=True)
                        continue
                    names.append(name)
                    added += 1
                    print(f"[{added}/{TARGET}] clip: {name}")
                if names:
                    credits.append(credit_line(names, f))
            except Exception as exc:
                print(f"skip {f['title']}: {exc}")

    if credits:
        with open(CREDITS, "a") as f:
            f.writelines(credits)
    print(f"Added {added} gifs; corpus now {len(list(GIFS.glob('*.gif')))}")


if __name__ == "__main__":
    main()

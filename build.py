#!/usr/bin/env python3
"""Snapshot the nytimes.com homepage with every picture swapped for a dog, as a
static site in ./site for GitHub Pages.

The page is rendered in Chromium, each picture is paired with its story's
headline, and match.py picks the dog clip from dogs/ that fits it best. A
<base> tag points back at nytimes.com so scripts, styles and links keep
working; mirror/runtime.js keeps the dogs in place once those scripts run.

  build.py                     scrape and build
  build.py --capture FILE      reuse FILE if it exists, else scrape and save it
"""
import html
import json
import os
import random
import re
import shutil
import subprocess
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

import match

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "site"
SOURCE = "https://www.nytimes.com/"
# Rotate identity per run so repeated scrapes don't share one fingerprint.
# All UAs must match the real platform (Linux Chromium in CI) or DataDome flags
# the mismatch, so these only vary the Chrome version.
USER_AGENTS = [
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
]
USER_AGENT = random.choice(USER_AGENTS)
# Optional IP rotation: set a PROXY_URL secret (http://user:pass@host:port) and
# both fetch paths route through it. GitHub runner IPs already vary per run.
PROXY_URL = os.environ.get("PROXY_URL")

DOGS = ROOT / "dogs"
# Clip URLs must name the host: <base href> sends everything else, even
# root-relative paths, to nytimes.com. Override SITE_BASE to test locally.
SITE_BASE = os.environ.get("SITE_BASE", "//nytimes.dog/")
DOG_PREFIX = SITE_BASE + "dogs/"

# The Times lays out phones and desktops differently, and a capture only holds
# what was rendered at its own width, so each gets a snapshot.
VIEWPORTS = {"desktop": {"width": 1440, "height": 1000}, "phone": {"width": 390, "height": 844}}
PAGES = {"desktop": "", "phone": "m/"}
PHONE_QUERY = "(max-width: 739px)"


def layout_switch(layout):
    """Head markup that sends each screen width to its own snapshot. Phones load
    m/, then the address goes back to / so the Times's scripts see the homepage."""
    other = SITE_BASE + PAGES["desktop" if layout == "phone" else "phone"]
    # Runs only when this is the right page for the screen.
    stay = "history.replaceState(null, '', location.origin + '/' + location.search + location.hash);" \
        if layout == "phone" else ""
    # The viewport tag must precede the script, or phones report a desktop width.
    return f"""<meta name="viewport" content="width=device-width, initial-scale=1"><script>(() => {{
  const phone = matchMedia('{PHONE_QUERY}');
  const go = () => {{ if (phone.matches !== {str(layout == "phone").lower()}) location.replace('{other}' + location.search); }};
  go();
  phone.addEventListener('change', go);
  if (phone.matches === {str(layout == "phone").lower()}) {{ {stay} }}
}})();</script>"""


IMG_EXT = re.compile(r"\.(jpe?g|png|webp|avif|gif)(\?|#|$)", re.I)
CSS_URL = re.compile(r"url\((['\"]?)(.*?)\1\)")


class Dogifier(HTMLParser):
    """Re-emits the captured page with its pictures swapped. `chosen` maps the
    data-dog number the capture put on each picture to a clip name."""

    def __init__(self, chosen, spares, runtime_js, switch):
        super().__init__(convert_charrefs=False)
        self.chosen = chosen
        self.spares = spares
        self.result = []
        self.runtime_js = runtime_js
        self.switch = switch
        self.in_style = False

    # -- helpers ----------------------------------------------------------
    def emit_tag(self, tag, attrs, self_closing=False):
        if tag == "meta":
            equiv = dict(attrs).get("http-equiv", "").lower()
            if equiv == "content-security-policy":
                return  # would block our gifs; drop it
        parts = ["<", tag]
        for name, value in attrs:
            if value is None:
                parts += [" ", name]
            else:
                parts += [" ", name, '="', html.escape(value, quote=True), '"']
        parts.append("/>" if self_closing else ">")
        self.out("".join(parts))

    def out(self, text):
        self.result.append(text)

    def swap_style_urls(self, css):
        def repl(m):
            return f'url("{DOG_PREFIX}{random.choice(self.spares)}.webp")' if IMG_EXT.search(m.group(2)) else m.group(0)
        return CSS_URL.sub(repl, css)

    def dogify_attrs(self, tag, attrs):
        if tag not in ("img", "source", "video", "image"):
            return [(n, self.swap_style_urls(v) if n == "style" and v and "url(" in v else v) for n, v in attrs]
        given = dict(attrs)
        name = self.chosen.get(given.get("data-dog")) or random.choice(self.spares)
        dog = f"{DOG_PREFIX}{name}.webp"
        if tag == "source":
            # The <img> beside it carries the dog.
            return [(n, v) for n, v in attrs if n not in ("srcset", "sizes")]
        if tag == "video":
            return [(n, dog if n == "poster" else v) for n, v in attrs]
        if tag == "image":
            return [(n, dog if n in ("href", "xlink:href") else v) for n, v in attrs]
        # Fill the container: a clip's own size differs from the original's.
        # Lazy-load: a hundred animations at once chokes the browser.
        drop = ("src", "srcset", "sizes", "width", "height", "loading", "decoding", "style", "data-dog")
        fill = ((given.get("style") or "").rstrip("; ") + ";width:100%;height:100%;object-fit:cover").lstrip(";")
        return [(n, v) for n, v in attrs if n not in drop] + [
            ("src", dog), ("style", fill), ("loading", "lazy"), ("decoding", "async")]

    # -- parser callbacks -------------------------------------------------
    def handle_starttag(self, tag, attrs):
        self._tag(tag, attrs, False)

    def handle_startendtag(self, tag, attrs):
        self._tag(tag, attrs, True)

    def _tag(self, tag, attrs, self_closing):
        if tag == "style":
            self.in_style = True
        self.emit_tag(tag, self.dogify_attrs(tag, attrs), self_closing)
        if tag == "head":
            self.out(self.switch)
            self.out(f'<base href="{SOURCE}">')
            self.out(f'<script id="nytimes-dog-runtime">{self.runtime_js}</script>')

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False
        self.out(f"</{tag}>")

    def handle_data(self, data):
        self.out(self.swap_style_urls(data) if self.in_style else data)

    def handle_entityref(self, name):
        self.out(f"&{name};")

    def handle_charref(self, name):
        self.out(f"&#{name};")

    def handle_comment(self, data):
        self.out(f"<!--{data}-->")

    def handle_decl(self, decl):
        self.out(f"<!{decl}>")

    def handle_pi(self, data):
        self.out(f"<?{data}>")


SLOTS_JS = """() => {
  %s
  // All the text NYT links to a story with: headline, summary, kicker.
  const words = {};
  // innerText is empty for sections the browser has not rendered (most of the
  // phone page), so read the text nodes.
  const textOf = el => {
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), parts = [];
    while (walk.nextNode()) {
      if (!walk.currentNode.parentElement.closest('style, script, svg')) parts.push(walk.currentNode.nodeValue);
    }
    return parts.join(' ').replace(/\\s+/g, ' ').trim();
  };
  for (const a of document.querySelectorAll('a[href]')) {
    const path = storyPath(a), text = textOf(a);
    if (path && text.length > 12 && !(words[path] || []).includes(text)) (words[path] = words[path] || []).push(text);
  }
  // NYT's scripts nest links inside links. Saved HTML cannot hold that: the
  // parser splits them and the card's contents fall out of view. The inner
  // links are enough, so turn each outer one into a plain box.
  for (const a of [...document.querySelectorAll('a')].reverse()) {
    if (!a.querySelector('a')) continue;
    const box = document.createElement('div');
    for (const { name, value } of a.attributes) if (name !== 'href') box.setAttribute(name, value);
    box.append(...a.childNodes);
    a.replaceWith(box);
  }
  return [...document.querySelectorAll('img, video')].filter(el => el.getAttribute('width') !== '1').map((el, i) => {
    el.setAttribute('data-dog', i);
    const r = el.getBoundingClientRect(), story = storyOf(el);
    return { story, text: (words[story] || []).join('. ').slice(0, 400),
             top: r.top + scrollY, left: r.left, width: r.width, height: r.height };
  });
}"""


def capture(page):
    """Load the homepage in this tab and return its HTML and picture slots."""
    page.goto(SOURCE, wait_until="domcontentloaded", timeout=90_000)
    content = page.content()
    for _ in range(6):  # let DataDome clear and lazy content settle
        if "captcha-delivery" not in content and "Please enable JS" not in content:
            break
        page.wait_for_timeout(5_000)
        content = page.content()
    if "captcha-delivery" not in content and "Please enable JS" not in content:
        # Let initial hydration finish before touching the page — scrolling
        # too early starves the lazy-chunk machinery (deep-section styles
        # never inject otherwise).
        page.wait_for_timeout(8_000)
        # Scroll the whole page so lazy below-fold images and sections
        # load before capture — at view time their dynamic loads would
        # fail CORS from our origin and render as empty boxes.
        # Scroll slowly: late sections inject their content and styles only
        # after dwelling in view, so give each viewport time.
        # Fine-grained two-pass scroll: NYT's deep-section chunks inject
        # only when sections dwell in view; half-viewport steps keep each
        # section intersecting through multiple scroll events, and the
        # second pass catches anything queued during the first.
        page.evaluate("""async () => {
          const step = window.innerHeight / 2;
          for (let pass = 0; pass < 2; pass++) {
            for (let y = 0; y <= document.body.scrollHeight; y += step) {
              window.scrollTo(0, y);
              await new Promise(r => setTimeout(r, 600));
            }
          }
          window.scrollTo(0, 0);
        }""")
        page.wait_for_timeout(6_000)
        # Deep-section style injection is racy: nudge scroll and poll until
        # the rules for the deepest well-section actually exist in the
        # CSSOM (deploy-agnostic marker: the section's own class hash).
        rounds = page.evaluate("""async () => {
          const hasRules = () => {
            const el = document.querySelector('[data-testid=well-section] h3, [data-testid=well-section] h2');
            if (!el) return true;
            const cls = (el.className || '').split(' ')[0];
            if (!cls) return true;
            for (const s of document.styleSheets) {
              try { if ([...s.cssRules].some(r => r.cssText.includes(cls))) return true; } catch (e) {}
            }
            return false;
          };
          for (let i = 0; i < 12; i++) {
            if (hasRules()) return i;
            window.scrollTo(0, document.body.scrollHeight);
            await new Promise(r => setTimeout(r, 1500));
            window.scrollTo(0, 0);
            await new Promise(r => setTimeout(r, 1500));
          }
          return -1;
        }""")
        print(f"Deep-section styles present after nudge round: {rounds}")
        # Bake every stylesheet into the captured HTML: styles applied via
        # JS (adoptedStyleSheets, CSSOM insertRule) never serialize into
        # page.content(), which leaves below-fold sections unstyled on the
        # mirror. Fetch linked CSS too, so nothing depends on NYT serving
        # stylesheets to our origin at view time. Relative url()s in
        # external CSS are rewritten to absolute: inlined, they would
        # otherwise resolve against the document base, breaking fonts.
        # Bake the FULL CSSOM: deep-section styles live in constructed
        # stylesheets (href=null, readable via cssRules) that never
        # serialize into page.content(). Cross-origin sheets can't be
        # read, so fetch those by href instead.
        baked_css = page.evaluate("""async () => {
          const parts = [];
          const seen = new Set();
          const absolutize = (css, base) => css.replace(
            /url\\((['"]?)(?!data:|https?:|blob:|#|\\/)([^'")]+)\\1\\)/g,
            (m, q, u) => 'url("' + new URL(u, base).href + '")');
          let i = 0;
          for (const sheet of document.styleSheets) {
            try {
              const rules = [...sheet.cssRules].map(r => r.cssText).join('\\n');
              if (rules.trim()) {
                parts.push('/* sheet ' + (sheet.href || 'constructed-' + i) + ' */\\n' + rules);
                if (sheet.href) seen.add(sheet.href);
              }
            } catch (e) {}
            i++;
          }
          for (const link of document.querySelectorAll('link[rel~=stylesheet]')) {
            if (seen.has(link.href)) continue;
            try {
              const t = await (await fetch(link.href)).text();
              parts.push('/* ' + link.href + ' */\\n' + absolutize(t, link.href));
            } catch (e) {}
          }
          return parts.join('\\n');
        }""")
        slots = page.evaluate(SLOTS_JS % (ROOT / "mirror" / "story.js").read_text())
        content = page.content()
        if baked_css:
            baked = '<style id="nytimes-dog-baked-css">\n' + baked_css.replace("</style>", "<\\/style>") + "\n</style>"
            content = content.replace("</head>", baked + "\n</head>", 1)
            print(f"Baked {len(baked_css)} chars of CSS into the capture")
    if "captcha-delivery" in content or "Please enable JS" in content:
        raise RuntimeError("DataDome challenge was not solved")
    return {"html": content, "slots": slots}


def fetch_playwright(user_agent):
    # nytimes.com sits behind DataDome; plain HTTP gets a 403 challenge, and
    # headless Chromium gets a captcha. A headed browser (run under xvfb in CI)
    # passes, so render the homepage there and take the serialized DOM. The
    # phone snapshot is a narrow window with the same desktop identity: a mobile
    # user agent on this machine gets a captcha.
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False, args=["--disable-blink-features=AutomationControlled"]
        )
        context_args = {"user_agent": user_agent}
        if PROXY_URL:
            context_args["proxy"] = {"server": PROXY_URL}
        context = browser.new_context(**context_args)
        pages = {}
        for layout, viewport in VIEWPORTS.items():
            page = context.new_page()
            page.set_viewport_size(viewport)
            pages[layout] = capture(page)
            page.close()
        browser.close()
    return pages


def fetch():
    agents = random.sample(USER_AGENTS, len(USER_AGENTS))
    for attempt, agent in enumerate(agents, 1):
        try:
            return fetch_playwright(agent)
        except Exception as exc:
            print(f"Chromium attempt {attempt} failed ({exc})")
    raise RuntimeError("Homepage HTML unavailable after all fetch attempts")


FONT_URL = re.compile(
    r"""url\((['"]?)(/fonts/[^)'"]+|https://www\.nytimes\.com/fonts/[^)'"]+)\1\)"""
)


def resolve_doh(host):
    # Ad-blocking DNS servers null-route some NYT CDN hosts (a1.nyt.com ->
    # 0.0.0.0); resolve through DNS-over-HTTPS instead.
    import subprocess

    try:
        with urllib.request.urlopen(
            f"https://dns.google/resolve?name={host}&type=A", timeout=10
        ) as resp:
            answers = json.load(resp).get("Answer", [])
        for a in answers:
            if a.get("type") == 1:
                return a["data"]
    except Exception:
        pass
    return None


_DOH_CACHE = {}


def download(url, dest, extra_hosts=("a1.nyt.com",)):
    import subprocess

    cmd = ["curl", "-sfL", "--max-time", "30", "-A", USER_AGENT]
    for host in {url.split("/")[2], *extra_hosts}:
        if host not in _DOH_CACHE:
            _DOH_CACHE[host] = resolve_doh(host)
        if _DOH_CACHE[host]:
            cmd += ["--resolve", f"{host}:443:{_DOH_CACHE[host]}"]
    cmd += ["-o", str(dest), url]
    return subprocess.run(cmd, capture_output=True).returncode == 0


def mirror_fonts(page_out):
    """Fonts require CORS at view time and NYT doesn't send it, so every
    font url in the captured CSS fails cross-origin. Download each font into
    site/fonts/ and rewrite the url to our own origin."""
    fonts_dir = OUT / "fonts"
    count = 0
    for _, url in dict.fromkeys(FONT_URL.findall(page_out)):
        full = "https://www.nytimes.com" + url if url.startswith("/") else url
        name = url.rsplit("/", 1)[-1]
        dest = fonts_dir / name
        if not dest.exists():
            fonts_dir.mkdir(exist_ok=True)
            if not download(full, dest):
                print(f"Font fetch failed ({full})")
                continue
        page_out = page_out.replace(url, SITE_BASE + "fonts/" + name)
        count += 1
    print(f"Mirrored {count} fonts into site/fonts/")
    return page_out


def load_dogs():
    """Tagged clips from dogs/, plus any GIF newly added to gifs/list.json that
    has not been through tools/corpus.py yet: another process adds those, and
    they should show up without waiting for a tagging run."""
    tags = json.loads((DOGS / "tags.json").read_text())
    files = {name: DOGS / f"{name}.webp" for name in tags}
    fresh = ROOT / ".cache" / "fresh"
    fresh.mkdir(parents=True, exist_ok=True)
    for gif in json.loads((ROOT / "gifs" / "list.json").read_text()):
        name = Path(gif).stem
        if name in tags or not (ROOT / "gifs" / gif).exists():
            continue
        clip = fresh / f"{name}.webp"
        if not clip.exists():
            part = clip.with_suffix(".part.webp")
            done = subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-nostdin", "-i", str(ROOT / "gifs" / gif), "-vf",
                 "fps=10,scale='min(400,iw)':-2", "-c:v", "libwebp_anim", "-q:v", "45", "-loop", "0", str(part)])
            if done.returncode:
                continue
            part.rename(clip)
        words = re.sub(r"[-_\d]+", " ", name).strip()
        tags[name] = {"caption": f"A dog: {words}", "keywords": [words], "themes": [words], "quality": 3}
        files[name] = clip
    return tags, files


ONE_DOG = re.compile(r"An? (?!(?:pair|group|pack|team|litter)\b)(?!.*\b(?:dogs|puppies|another|second dog|two|three)\b)", re.I)
NOISE = re.compile(
    r"\b\d+ MIN READ\b|\b\d+[mh] ago\b|\bfor The New York Times\b|[^.]*\bGetty Images\b|\bNYT Wirecutter\b|\s\d{2,4}$", re.I)


CORPUS_CACHE = Path(os.environ.get("CORPUS_CACHE", ROOT / ".cache" / "corpus"))


def ashley_names():
    path = ROOT / "gifs" / "ashley.txt"
    if not path.exists():
        return []
    return [Path(line.strip()).stem for line in path.read_text().splitlines() if line.strip()]


def group_map(tags):
    """clip -> source group. Cuts share a Commons file; fetched GIFs share a
    CREDITS.md line; everything else is its own group."""
    groups, gid = {}, 0
    for line in (ROOT / "gifs" / "CREDITS.md").read_text().splitlines():
        names = re.findall(r"`([^`]+)\.gif`", line)
        for n in names:
            groups[Path(n).stem] = f"cr:{gid}"
        if names:
            gid += 1
    try:
        cuts = json.loads((CORPUS_CACHE / "cuts.json").read_text())
    except Exception:
        cuts = {}
    for title, item in cuts.items():
        for c in item.get("clips", []):
            groups.setdefault(c["name"], f"cut:{title}")
    for n in tags:
        groups.setdefault(n, n)
    # Re-cuts of the same source under a variant name (x, x-2, x-ogg) share a group.
    for n in tags:
        base = n
        while True:
            shorter = re.sub(r"-(ogg|\d+)$", "", base)
            if shorter == base:
                break
            base = shorter
            if base in groups:
                if base != n:
                    groups[n] = groups[base]
                break
    for n in ashley_names():
        groups[n] = "ashley:" + n  # her clips are different videos
    keys = {g: i for i, g in enumerate(sorted(set(groups.values())))}
    return {n: keys[groups[n]] for n in tags}


GAME_RULES = [
    ("connections", re.compile(r"/games/connections|Group words that share a common thread")),
    ("spelling-bee", re.compile(r"/games/spelling-bee|How many words can you make")),
    ("wordle", re.compile(r"/games/wordle|Guess the 5-letter word")),
    ("crossword", re.compile(r"/crosswords|crossword|wordplay", re.I)),
]


def game_for(slot):
    text = slot["story"] + " " + slot["text"]
    for game, rule in GAME_RULES:
        if rule.search(text):
            return game
    return None


def choose(slots, tags, ashley):
    """Pick a clip for every picture. Returns {slot number: clip}, for the
    page's own script {story path: [clips]}, the ashley list, and the group map."""
    page_area = max((s["width"] * s["height"] for s in slots), default=1) or 1
    for s in slots:
        # Hidden menu pictures and tiny avatars do not need a good match.
        s["text"] = "" if s["width"] < 40 else re.sub(r"[.\s]{2,}", ". ", NOISE.sub(" ", s["text"])).strip(" .")
        # Bigger and higher pictures get first pick of the good matches.
        s["weight"] = 1 + 1.5 * (s["width"] * s["height"]) / page_area + (0.5 if s["top"] < 1500 else 0)
    groups = group_map(tags)

    # Games slots draw from small hand-curated pools instead of the matcher,
    # varying with every snapshot.
    games = {}
    games_path = ROOT / "games.json"
    if games_path.exists():
        games = json.loads(games_path.read_text())
    picked = [None] * len(slots)
    used, used_groups = set(), set()
    for i, s in enumerate(slots):
        game = games and game_for(s)
        if not game:
            continue
        pool = [n for n in games.get(game, []) if n in tags and n not in used and groups[n] not in used_groups]
        if pool:
            picked[i] = random.choice(pool)
            used.add(picked[i])
            used_groups.add(groups[picked[i]])

    left = [i for i, n in enumerate(picked) if n is None]
    matched = match.assign([slots[i] for i in left],
                           {n: t for n, t in tags.items() if n not in used and groups[n] not in used_groups},
                           groups={n: g for n, g in groups.items() if n not in used})
    for i, n in zip(left, matched):
        picked[i] = n

    # One Ashley on every page: matched like any clip, but if the solver left
    # her out she takes the least-visible matched slot.
    if ashley and not any(n in set(ashley) for n in picked if n):
        names, fit = match.score([s["text"] for s in slots if s["text"]] or [""], {n: tags[n] for n in ashley})
        best = names[fit.max(axis=0).argmax()]
        low = min((i for i, n in enumerate(picked) if n), key=lambda i: slots[i]["weight"], default=None)
        if low is not None:
            picked[low] = best

    for i, name in enumerate(picked):
        if name:
            used.add(name)
            used_groups.add(groups[name])
    stories = {}
    for s, name in zip(slots, picked):
        if name and s["story"]:
            stories.setdefault(s["story"], []).append(name)
    used = set(filter(None, picked)) | used
    used_groups |= {groups[n] for n in used}
    unused = [n for n in tags if n not in used and groups[n] not in used_groups]
    random.shuffle(unused)
    backup = [n for n in tags if n not in used]  # groups exhausted; repeats are better than blanks
    random.shuffle(backup)
    chosen = {str(i): name or (unused.pop() if unused else backup.pop()) for i, name in enumerate(picked)}
    return chosen, stories, ashley, groups

def render(layout, page, tags, ashley):
    """One captured page with dogs in it, ready to publish."""
    slots = page["slots"]
    chosen, stories, ashley, groups = choose(slots, tags, ashley)

    closeups = [n for n, t in tags.items() if t.get("prominence") == 3 and t["quality"] >= 4]
    runtime = (ROOT / "mirror" / "runtime.js").read_text()
    for key, value in {
        "__STORY_JS__": (ROOT / "mirror" / "story.js").read_text(),
        "__BASE__;": json.dumps(DOG_PREFIX) + ";",
        "__DOGS__;": json.dumps(sorted(tags)) + ";",
        "__MATCH__;": json.dumps(stories) + ";",
        "__ASHLEY__;": json.dumps(ashley) + ";",
        "__GMAP__;": json.dumps(groups) + ";",
        "__CLOSEUPS__;": json.dumps(closeups) + ";",
        "__SOLO__;": json.dumps([n for n in closeups if ONE_DOG.match(tags[n]["caption"])]) + ";",
    }.items():
        runtime = runtime.replace(key, value)

    spares = [n for n in tags if n not in set(chosen.values())] or list(tags)
    dogifier = Dogifier(chosen, spares, runtime, layout_switch(layout))
    dogifier.feed(page["html"])
    dogifier.close()
    matched = sum(1 for s in slots if s["text"])
    print(f"{layout}: {len(slots)} pictures, {matched} matched to a headline, from {len(tags)} dogs")
    return mirror_fonts("".join(dogifier.result))


def main():
    saved = Path(sys.argv[2]) if sys.argv[1:2] == ["--capture"] else None
    if saved and saved.exists():
        pages = json.loads(saved.read_text())
    else:
        pages = fetch()
        if saved:
            saved.write_text(json.dumps(pages))

    tags, files = load_dogs()
    ashley = [n for n in ashley_names() if n in tags]
    for layout, page in pages.items():
        if len(page["slots"]) < 40:
            raise SystemExit(f"Only {len(page['slots'])} {layout} pictures captured; keeping the published page")

    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "dogs").mkdir(parents=True)
    for path in files.values():
        shutil.copy2(path, OUT / "dogs" / path.name)
    for credits in ("dogs", "gifs"):
        shutil.copy2(ROOT / credits / "CREDITS.md", OUT / "dogs" / f"CREDITS-{credits}.md")

    for layout, page in pages.items():
        dest = OUT / PAGES[layout] / "index.html"
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(render(layout, page, tags, ashley))
    (OUT / "CNAME").write_text("nytimes.dog\n")
    (OUT / ".nojekyll").touch()


if __name__ == "__main__":
    main()

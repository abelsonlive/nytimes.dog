#!/usr/bin/env python3
"""Fetch the nytimes.com homepage, swap every picture for a dog GIF, and emit a
static site into ./site for GitHub Pages.

Server-side port of the extension's content.js: every <img>, <picture> source,
video poster and CSS background image gets a GIF from gifs/, chosen in shuffled
round-robin order. A <base> tag points back at nytimes.com so scripts, fonts,
links and anything we do not swap keep working.
"""
import html
import json
import os
import random
import re
import shutil
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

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

# Project pages live at https://<owner>.github.io/<repo>/. Gif URLs must be
# fully qualified: <base href> sends even root-relative paths to nytimes.com.
# Override with SITE_BASE for local testing or a custom domain (CNAME).
OWNER_REPO = os.environ.get("GITHUB_REPOSITORY", "abelsonlive/nytimes.dog")
_owner, _repo = OWNER_REPO.split("/")
SITE_BASE = os.environ.get("SITE_BASE", "https://nytimes.dog/")
GIF_PREFIX = SITE_BASE + "gifs/"

IMG_EXT = re.compile(r"\.(jpe?g|png|webp|avif|gif)(\?|#|$)", re.I)
CSS_URL = re.compile(r"url\((['\"]?)(.*?)\1\)")


class GifDeck:
    """Shuffled round-robin over the GIF list, like nextGif() in content.js."""

    def __init__(self, names):
        self.names = names
        self.deck = []
        self.dealt = 0

    def next(self):
        if not self.deck:
            self.deck = self.names[:]
            random.shuffle(self.deck)
        self.dealt += 1
        return GIF_PREFIX + self.deck.pop()


class Dogifier(HTMLParser):
    def __init__(self, deck, runtime_js):
        super().__init__(convert_charrefs=False)
        self.deck = deck
        self.runtime_js = runtime_js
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
            return f'url("{self.deck.next()}")' if IMG_EXT.search(m.group(2)) else m.group(0)
        return CSS_URL.sub(repl, css)

    def dogify_attrs(self, tag, attrs):
        new, gif = [], None
        for name, value in attrs:
            if tag == "img" and name in ("srcset", "sizes", "loading"):
                continue
            if tag == "source" and name in ("srcset", "sizes"):
                continue
            if name == "style" and value and "url(" in value:
                value = self.swap_style_urls(value)
            new.append((name, value))
        names = {n for n, _ in new}
        if tag == "img" and "src" in names:
            gif = self.deck.next()
            new = [("src", gif) if n == "src" else (n, v) for n, v in new]
        elif tag == "source" and "srcset" in names:
            gif = self.deck.next()
            new.append(("srcset", gif))
        elif tag == "video" and "poster" in names:
            gif = self.deck.next()
            new = [("poster", gif) if n == "poster" else (n, v) for n, v in new]
        elif tag == "image" and ("href" in names or "xlink:href" in names):
            gif = self.deck.next()
            new = [(n, gif) if n in ("href", "xlink:href") else (n, v) for n, v in new]
        return new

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
            self.out(f'<base href="{SOURCE}">')
            self.out(BANNER_CSS)
            self.out(self.runtime_js)
        elif tag == "body":
            self.out(BANNER_HTML)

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


DOGIFY_JS = r"""
<script id="nytimes-dog-runtime">
// Client-side port of the extension's content.js. The build-time swap covers
// first paint, but nytimes.com's own scripts re-hydrate the DOM and restore
// the original photos, so this watcher keeps the dogs in place.
(() => {
  const GIFS = __GIF_URLS__;
  let order = [];
  const next = () => {
    if (!order.length) {
      order = [...GIFS];
      for (let i = order.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [order[i], order[j]] = [order[j], order[i]];
      }
    }
    return order.pop();
  };
  const assigned = new WeakMap();
  const gifFor = el => {
    if (!assigned.has(el)) assigned.set(el, next());
    return assigned.get(el);
  };
  const paint = el => {
    const url = gifFor(el);
    if (el.localName === 'img') {
      if (!el.src.endsWith(url)) el.src = url;
      el.removeAttribute('srcset');
      el.removeAttribute('sizes');
    } else if (el.localName === 'source') {
      if (el.srcset !== url) el.srcset = url;
    } else if (el.localName === 'video') {
      // A playing video ignores its poster; swap the element for the dog.
      const img = document.createElement('img');
      img.src = gifFor(el);
      img.className = el.className;
      img.style.cssText = el.style.cssText + ';width:100%;height:100%;object-fit:cover';
      el.replaceWith(img);
    }
  };
  const paintBg = el => {
    const bg = el.style && el.style.backgroundImage;
    if (bg && /url\(["']?[^"')]*\.(jpe?g|png|webp|avif)/i.test(bg) && !bg.includes('gifs/')) {
      el.style.backgroundImage = bg.replace(/url\(["']?[^"')]*["']?\)/i, `url("${gifFor(el)}")`);
    }
  };
  const scan = root => {
    for (const el of root.querySelectorAll('img, source, video')) paint(el);
    for (const el of root.querySelectorAll('[style]')) paintBg(el);
    for (const el of root.querySelectorAll('*')) if (el.shadowRoot) scan(el.shadowRoot);
  };
  new MutationObserver(changes => {
    for (const { type, target, addedNodes, attributeName } of changes) {
      if (type === 'childList') {
        for (const node of addedNodes) {
          if (node.nodeType !== Node.ELEMENT_NODE) continue;
          if (/^(img|source|video)$/.test(node.localName)) paint(node);
          scan(node);
        }
      } else if (/^(img|source|video)$/.test(target.localName)) {
        paint(target); // the page restored the original; put the dog back
      } else if (attributeName === 'style') {
        paintBg(target);
      }
    }
  }).observe(document, {
    childList: true, subtree: true, attributes: true,
    attributeFilter: ['src', 'srcset', 'poster', 'style'],
  });
  scan(document);
  setInterval(() => scan(document), 2000); // belt and braces
})();
</script>
"""

BANNER_CSS = """
<style id="nytimes-dog-banner">
#nytimes-dog-banner{position:fixed;top:0;left:0;right:0;z-index:2147483647;
background:#111;color:#fff;font:14px/1.4 -apple-system,Helvetica,Arial,sans-serif;
padding:6px 12px;display:flex;gap:12px;align-items:center}
#nytimes-dog-banner a{color:#ffd479}
body{padding-top:32px !important}
</style>
"""

BANNER_HTML = """
<div id="nytimes-dog-banner">
  <strong>nytimes.dog</strong>
  <span>The New York Times, but every picture is a dog.</span>
  <span id="nytimes-dog-built"></span>
  <a href="https://www.nytimes.com/">Original &rarr; nytimes.com</a>
</div>
"""


def fetch_urllib():
    req = urllib.request.Request(SOURCE, headers={"User-Agent": USER_AGENT})
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": PROXY_URL, "https": PROXY_URL})
    ) if PROXY_URL else urllib.request.build_opener()
    with opener.open(req, timeout=60) as resp:
        return resp.read().decode(resp.headers.get_content_charset() or "utf-8", "replace")


def fetch_playwright(user_agent):
    # nytimes.com sits behind DataDome; plain HTTP gets a 403 challenge, and
    # headless Chromium gets a captcha. A headed browser (run under xvfb in CI)
    # passes, so render the homepage there and take the serialized DOM.
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False, args=["--disable-blink-features=AutomationControlled"]
        )
        context_args = {"user_agent": user_agent, "viewport": {"width": 1440, "height": 2000}}
        if PROXY_URL:
            context_args["proxy"] = {"server": PROXY_URL}
        page = browser.new_page(**context_args)
        page.goto(SOURCE, wait_until="domcontentloaded", timeout=90_000)
        content = page.content()
        for _ in range(6):  # let DataDome clear and lazy content settle
            if "captcha-delivery" not in content and "Please enable JS" not in content:
                break
            page.wait_for_timeout(5_000)
            content = page.content()
        browser.close()
    if "captcha-delivery" in content or "Please enable JS" in content:
        raise RuntimeError("DataDome challenge was not solved")
    return content


def fetch():
    try:
        return fetch_urllib()
    except Exception as exc:
        print(f"Plain fetch failed ({exc}); retrying with Chromium")
    agents = random.sample(USER_AGENTS, len(USER_AGENTS))
    for attempt, agent in enumerate(agents, 1):
        try:
            return fetch_playwright(agent)
        except Exception as exc:
            print(f"Chromium attempt {attempt} failed ({exc})")
    raise RuntimeError("Homepage HTML unavailable after all fetch attempts")


def main():
    # Another process keeps adding GIFs to this repo; take the union of
    # list.json and whatever .gif files are actually present.
    listed = json.loads((ROOT / "gifs" / "list.json").read_text())
    on_disk = [p.name for p in (ROOT / "gifs").glob("*.gif")]
    gifs = list(dict.fromkeys([*listed, *on_disk]))
    page = fetch()

    gif_urls = json.dumps([GIF_PREFIX + g for g in gifs])
    runtime_js = DOGIFY_JS.replace("__GIF_URLS__", gif_urls)

    deck = GifDeck(gifs)
    dogifier = Dogifier(deck, runtime_js)
    dogifier.result = []
    dogifier.feed(page)
    dogifier.close()

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    shutil.copytree(ROOT / "gifs", OUT / "gifs")

    built = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    page_out = "".join(dogifier.result).replace(
        '<span id="nytimes-dog-built"></span>', f'<span id="nytimes-dog-built">Fetched {built}</span>'
    )
    (OUT / "index.html").write_text(page_out)
    (OUT / "CNAME").write_text("nytimes.dog\n")
    (OUT / ".nojekyll").touch()
    print(f"Swapped {deck.dealt} pictures for {len(gifs)} dogs. Site written to {OUT}")


if __name__ == "__main__":
    main()

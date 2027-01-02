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
SITE_BASE = os.environ.get("SITE_BASE", "//nytimes.dog/")
GIF_PREFIX = SITE_BASE + "gifs/"

IMG_EXT = re.compile(r"\.(jpe?g|png|webp|avif|gif)(\?|#|$)", re.I)
CSS_URL = re.compile(r"url\((['\"]?)(.*?)\1\)")


class GifDeck:
    """Shuffled round-robin over the GIF list, like nextGif() in content.js.
    The first deal is always Ashley (Brian's dog), so she is near the top."""

    def __init__(self, names, ashley=()):
        self.names = names
        self.ashley = list(ashley)
        self.deck = []
        self.dealt = 0

    def next(self):
        if self.dealt == 0 and self.ashley:
            self.dealt += 1
            return GIF_PREFIX + random.choice(self.ashley)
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
            if tag == "img" and name in ("srcset", "sizes"):
                continue
            if tag == "source" and name in ("srcset", "sizes"):
                continue
            if name == "style" and value and "url(" in value:
                value = self.swap_style_urls(value)
            new.append((name, value))
        names = {n for n, _ in attrs}
        if tag == "img" and ("src" in names or "srcset" in names):
            # srcset-only imgs (lazy hydration) would otherwise lose their
            # srcset to the strip above and render as empty boxes.
            gif = self.deck.next()
            new = [("src", gif) if n == "src" else (n, v) for n, v in new]
            if "src" not in {n for n, _ in new}:
                new.append(("src", gif))
            # The gif's intrinsic size differs from the original's; strip
            # width/height attrs and fill the container instead, or the image
            # overflows its figure and overlaps neighboring headlines.
            new = [(n, v) for n, v in new if n not in ("width", "height")]
            new = [
                (n, v + ";width:100%;height:100%;object-fit:cover") if n == "style" else (n, v)
                for n, v in new
            ]
            if "style" not in {n for n, _ in new}:
                new.append(("style", "width:100%;height:100%;object-fit:cover"))
            # Lazy-load: 150+ animated GIFs fetching at once chokes connections
            # and decode memory (partial checkerboard renders).
            new = [(n, v) for n, v in new if n not in ("loading", "decoding")]
            new += [("loading", "lazy"), ("decoding", "async")]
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
            self.out(CREDIT)
            self.out(self.runtime_js)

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
  const ASHLEY = __ASHLEY_URLS__; // Brian's dog: always prominent near the top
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
      el.removeAttribute('width');
      el.removeAttribute('height');
      el.style.width = '100%';
      el.style.height = '100%';
      el.style.objectFit = 'cover';
      el.loading = 'lazy';
      el.decoding = 'async';
    } else if (el.localName === 'source') {
      if (el.srcset !== url) el.srcset = url;
    } else if (el.localName === 'video') {
      // A playing video ignores its poster; swap the element for the dog.
      const img = document.createElement('img');
      img.src = gifFor(el);
      img.className = el.className;
      img.loading = 'lazy';
      img.decoding = 'async';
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
  const zap = () => {
    // NYT's layout JS is partly CORS-broken on our origin, leaving the stock
    // ticker and subscribe strip colliding with the masthead. Hide them.
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while (n = w.nextNode()) {
      if (/^(Nasdaq|S&P 500|Dow)$/.test((n.nodeValue || '').trim())) {
        const item = n.parentElement.closest('[data-testid="item"]');
        if (item) item.style.display = 'none';
      }
    }
    for (const el of document.querySelectorAll('[data-testid="onsite-messaging-unit-barOne"]')) {
      el.style.display = 'none';
    }
  };
  zap();
  setInterval(zap, 3000);
  // Ashley (Brian's dog) always gets the largest image slot in the first
  // viewport; the element keeps her gif across repaints via `assigned`.
  let ashleyEl = null;
  const putAshley = () => {
    if (!ASHLEY.length) return;
    if (ashleyEl && ashleyEl.isConnected && (ashleyEl.src || '').includes('ashley')) return;
    const imgs = [...document.querySelectorAll('img')]
      .filter(i => i.getBoundingClientRect().top < innerHeight && i.getBoundingClientRect().width > 250)
      .sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width);
    if (!imgs.length) return;
    ashleyEl = imgs[0];
    assigned.set(ashleyEl, ASHLEY[Math.floor(Math.random() * ASHLEY.length)]);
    paint(ashleyEl);
  };
  setInterval(putAshley, 2000);
  putAshley();
  // The floating mini-nav's show/hide scroll listener is CORS-broken on our
  // origin; reimplement it. NYT parks it offscreen via transform+visibility
  // until the masthead is scrolled past. Look it up lazily: this script runs
  // in <head>, long before the nav exists in the DOM.
  let miniNavEls = null;
  const fixNav = () => {
    if (!miniNavEls) {
      const nav = document.querySelector('[class*=floatingMiniNavContainer]');
      const cover = document.querySelector('[class*=floatingMiniNavCover]');
      if (!nav) return;
      miniNavEls = [nav, cover].filter(Boolean);
    }
    const stuck = window.scrollY > 400;
    for (const el of miniNavEls) {
      el.style.transform = stuck ? 'none' : '';
      el.style.visibility = stuck ? 'visible' : '';
    }
  };
  addEventListener('scroll', fixNav, { passive: true });
  setInterval(fixNav, 1000);
  scan(document);
  setInterval(() => scan(document), 2000); // belt and braces
})();
</script>
"""

WIDGETS_JS = r"""
<script id="nytimes-dog-widgets">
// Dog-themed replacements for NYT widgets that can't run on our origin:
// weather cards -> Dog Forecast, "Watch Today's Videos" -> "Watch Today's
// Dogs", "Well" -> Pet Ashley. Self-contained; no external requests.
(() => {
  const GIFS = __GIF_URLS__;
  const ASHLEY = __ASHLEY_URLS__;
  const rand = arr => arr[Math.floor(Math.random() * arr.length)];
  const FONT = "-apple-system, Helvetica, Arial, sans-serif";

  const el = (tag, style, text) => {
    const e = document.createElement(tag);
    if (style) e.style.cssText = style;
    if (text != null) e.textContent = text;
    return e;
  };
  const gifImg = (style) => {
    const i = el('img', 'width:100%;height:100%;object-fit:cover;display:block;' + (style || ''));
    i.src = rand(GIFS);
    return i;
  };

  const main = () => {
  // 1. Weather loading skeletons -> Dog Forecast cards
  const FORECASTS = [
    ['Sunny', '100% chance of fetch'],
    ['Cloudy', 'ideal nap conditions'],
    ['Rain', 'puddle zoomies likely'],
    ['Clear', 'prime squirrel visibility'],
    ['Breezy', 'ears fully deployed'],
    ['Snow', 'maximum snoot prints'],
    ['Hot', 'sploot warning in effect'],
  ];
  document.querySelectorAll('.g-weather-card-loading-content').forEach(sk => {
    const card = sk.closest('[class*=weather]') || sk.parentElement;
    const [cond, sub] = rand(FORECASTS);
    const wrap = el('div', 'position:relative;width:100%;height:100%;min-height:120px;overflow:hidden;border-radius:4px;cursor:pointer');
    const img = gifImg('position:absolute;inset:0');
    const label = el('div', 'position:absolute;left:0;right:0;bottom:0;padding:4px 8px;background:rgba(0,0,0,.65);color:#fff;font:12px/1.3 ' + FONT, cond + ' \u2014 ' + sub);
    wrap.append(img, label);
    wrap.title = 'Dog Forecast';
    wrap.onclick = () => { img.src = rand(GIFS); const [c2, s2] = rand(FORECASTS); label.textContent = c2 + ' \u2014 ' + s2; };
    sk.replaceWith(wrap);
  });

  // 2. "Watch Today's Videos" -> "Watch Today's Dogs" gif strip
  for (const h of document.querySelectorAll('h2, h3')) {
    if (h.dataset.dogified) break;
    if (!/^Watch Today[\u2019']s Videos$/.test((h.textContent || '').trim())) continue;
    h.dataset.dogified = '1';
    h.textContent = 'Watch Today\u2019s Dogs';
    const sec = h.closest('section') || h.parentElement;
    const strip = el('div', 'display:flex;gap:12px;margin:12px 0;');
    for (let i = 0; i < 3; i++) {
      const tile = el('div', 'position:relative;flex:1;aspect-ratio:16/9;background:#000;cursor:pointer;overflow:hidden');
      const img = gifImg('');
      const play = el('div', 'position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#fff;font-size:42px;text-shadow:0 1px 4px rgba(0,0,0,.6);pointer-events:none', '\u25B6');
      tile.append(img, play);
      tile.title = 'More dogs';
      tile.onclick = () => { img.src = rand(GIFS); };
      strip.append(tile);
    }
    h.after(strip);
    break;
  }

  // 3. "Well" section -> "Woof" pet-Ashley widget
  for (const h of document.querySelectorAll('h2, h3')) {
    if (h.dataset.dogified) continue;
    if ((h.textContent || '').trim() !== 'Well') continue;
    h.dataset.dogified = '1';
    const sec = h.closest('section') || h.parentElement;
    // hide the empty card row that follows
    let sib = h.parentElement;
    const box = el('div', 'display:flex;gap:16px;align-items:center;margin:12px 0;padding:12px;border:1px solid #ddd;border-radius:6px;font:14px/1.4 ' + FONT);
    const imgWrap = el('div', 'width:220px;height:150px;flex:none;cursor:pointer;overflow:hidden;border-radius:4px');
    const img = el('img', 'width:100%;height:100%;object-fit:cover;display:block');
    img.src = rand(ASHLEY.length ? ASHLEY : GIFS);
    imgWrap.append(img);
    let pets = 0;
    const counter = el('div', 'font-weight:bold;font-size:16px');
    const update = () => { counter.textContent = 'Ashley has received ' + pets + ' pet' + (pets === 1 ? '' : 's') + '.'; };
    update();
    const hint = el('div', 'color:#666;margin-top:4px', 'Click Ashley to pet her.');
    imgWrap.onclick = () => { pets++; update(); if (pets % 3 === 0 && ASHLEY.length) img.src = rand(ASHLEY); };
    const right = el('div');
    right.append(el('div', 'font-weight:bold;font-size:15px;margin-bottom:4px', 'Pet Ashley'), counter, hint);
    box.append(imgWrap, right);
    h.after(box);
    // remove the empty bordered boxes in this section
    sec.querySelectorAll('div, li').forEach(d => {
      const r = d.getBoundingClientRect();
      if (d !== box && r.width > 100 && r.height > 100 && !(d.innerText || '').trim() && !d.querySelector('img, video, canvas, svg, iframe')) d.remove();
    });
    break;
  }

  // 4. Any remaining big empty gray media boxes -> dog gif
  const fillEmpties = () => {
    document.querySelectorAll('div, figure').forEach(d => {
      const r = d.getBoundingClientRect();
      if (r.width < 150 || r.height < 100 || d.dataset.dogfilled) return;
      const bg = getComputedStyle(d).backgroundColor;
      const grayish = /rgba?\((\d+), \2, \2/.test(bg) || bg === 'rgb(235, 235, 235)' || bg === 'rgb(242, 242, 242)';
      if (!grayish || (d.innerText || '').trim() || d.querySelector('img, video, canvas, svg, iframe')) return;
      d.dataset.dogfilled = '1';
      d.append(gifImg('position:absolute;inset:0'));
      if (getComputedStyle(d).position === 'static') d.style.position = 'relative';
    });
  };
  setTimeout(fillEmpties, 3000);
  setTimeout(fillEmpties, 8000);
  };
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', main);
  else main();
  // NYT mounts widgets lazily; keep trying for a while.
  let tries = 0;
  const t = setInterval(() => { main(); if (++tries > 10) clearInterval(t); }, 2000);
})();
</script>
"""


CREDIT = """
<div id="nytimes-dog-credit" style="position:fixed;top:6px;left:8px;z-index:2147483647;font-size:16px;line-height:1;opacity:.65;cursor:help">&#10067;<span style="display:none;position:absolute;top:20px;left:0;width:230px;background:#111;color:#fff;font:12px/1.5 -apple-system,Helvetica,Arial,sans-serif;padding:6px 9px;border-radius:4px;white-space:normal">parody site by <a href="https://brian.abelson.live" style="color:#ffd479">brian abelson</a>, creator of nytimes.cat</span></div>
<style>#nytimes-dog-credit:hover{opacity:1 !important}#nytimes-dog-credit:hover span{display:block !important}</style>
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
        context_args = {"user_agent": user_agent, "viewport": {"width": 1440, "height": 1000}}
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
            content = page.content()
            if baked_css:
                baked = '<style id="nytimes-dog-baked-css">\n' + baked_css.replace("</style>", "<\\/style>") + "\n</style>"
                content = content.replace("</head>", baked + "\n</head>", 1)
                print(f"Baked {len(baked_css)} chars of CSS into the capture")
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


def main():
    # Another process keeps adding GIFs to this repo; take the union of
    # list.json and whatever .gif files are actually present.
    listed = json.loads((ROOT / "gifs" / "list.json").read_text())
    on_disk = [p.name for p in (ROOT / "gifs").glob("*.gif")]
    gifs = list(dict.fromkeys([*listed, *on_disk]))
    page = fetch()

    ashley = []
    ashley_file = ROOT / "gifs" / "ashley.txt"
    if ashley_file.exists():
        ashley = [l.strip() for l in ashley_file.read_text().splitlines() if l.strip()]

    gif_urls = json.dumps([GIF_PREFIX + g for g in gifs])
    ashley_urls = json.dumps([GIF_PREFIX + g for g in ashley])
    runtime_js = DOGIFY_JS.replace("__GIF_URLS__", gif_urls).replace("__ASHLEY_URLS__", ashley_urls)
    runtime_js += WIDGETS_JS.replace("__GIF_URLS__", gif_urls).replace("__ASHLEY_URLS__", ashley_urls)

    deck = GifDeck(gifs, ashley)
    dogifier = Dogifier(deck, runtime_js)
    dogifier.result = []
    dogifier.feed(page)
    dogifier.close()

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    shutil.copytree(ROOT / "gifs", OUT / "gifs")

    page_out = "".join(dogifier.result)
    page_out = mirror_fonts(page_out)
    (OUT / "index.html").write_text(page_out)
    (OUT / "CNAME").write_text("nytimes.dog\n")
    (OUT / ".nojekyll").touch()
    print(f"Swapped {deck.dealt} pictures for {len(gifs)} dogs. Site written to {OUT}")


if __name__ == "__main__":
    main()

// Runs in <head> of the mirrored page. The build already swapped every
// picture, but nytimes.com's own scripts re-render the page and restore the
// originals, so this keeps the dogs in place. It also replaces the widgets
// that cannot run away from nytimes.com.
//
// build.py fills in the double-underscore names below.
(() => {
  __STORY_JS__
  const BASE = __BASE__;
  const DOGS = __DOGS__;      // every clip name
  const MATCH = __MATCH__;    // story path -> clips chosen for its headline
  const ASHLEY = __ASHLEY__;  // Brian's dog, best fit for the lead story first
  const CLOSEUPS = __CLOSEUPS__; // sharp clips where the dog fills the frame
  const SOLO = __SOLO__;      // those with just one dog in them

  // -- one dog per picture, never the same dog twice ----------------------
  const shuffle = list => {
    for (let i = list.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [list[i], list[j]] = [list[j], list[i]];
    }
    return list;
  };
  const planned = new Set([...Object.values(MATCH).flat(), ...ASHLEY]);
  const spares = shuffle(DOGS.filter(n => !planned.has(n)));
  const owner = new Map();        // clip -> the element showing it
  const assigned = new WeakMap(); // element -> its clip
  const url = name => BASE + name + '.webp';
  const nameIn = text => ((text || '').match(/\/dogs\/([^/"')]+)\.webp/) || [])[1];
  const taken = (name, el) => {
    const other = owner.get(name);
    return !!other && other !== el && other.isConnected;
  };
  const claim = (el, name) => {
    const old = assigned.get(el);
    if (old && owner.get(old) === el) owner.delete(old);
    assigned.set(el, name);
    owner.set(name, el);
    return name;
  };
  let turn = 0;
  const nextSpare = (el, from = spares) => {
    for (let i = 0; i < from.length; i++) {
      const name = from[turn++ % from.length];
      if ((!el || name !== assigned.get(el)) && !taken(name, el)) return name;
    }
    return DOGS[Math.floor(Math.random() * DOGS.length)];
  };
  const dogFor = el => {
    const held = assigned.get(el);
    if (held && owner.get(held) === el) return held;
    const baked = nameIn(el.src || el.poster);
    if (baked && !taken(baked, el)) return claim(el, baked);
    const match = (MATCH[storyOf(el)] || []).find(n => !taken(n, el));
    return claim(el, match || nextSpare(el));
  };

  // -- painting -----------------------------------------------------------
  const FILL = { width: '100%', height: '100%', objectFit: 'cover' };
  const paint = el => {
    if (el.localName === 'source') {
      // The <img> in a <picture> carries the dog; without a srcset the
      // browser falls through to it.
      if (el.closest('picture') && el.hasAttribute('srcset')) el.removeAttribute('srcset');
      return;
    }
    if (el.localName === 'video') {
      // A playing video ignores its poster, so swap the whole element.
      const img = document.createElement('img');
      const name = dogFor(el);
      img.className = el.className;
      img.style.cssText = el.style.cssText;
      claim(img, name);
      el.replaceWith(img);
      paint(img);
      return;
    }
    if (el.getAttribute('width') === '1') return; // tracking pixel
    for (const a of ['srcset', 'sizes', 'width', 'height']) if (el.hasAttribute(a)) el.removeAttribute(a);
    for (const k in FILL) if (el.style[k] !== FILL[k]) el.style[k] = FILL[k];
    if (el.loading !== 'lazy') el.loading = 'lazy';
    const name = dogFor(el);
    if (nameIn(el.getAttribute('src')) !== name) el.src = url(name);
  };
  const paintBackground = el => {
    const bg = el.style && el.style.backgroundImage;
    if (bg && /\.(jpe?g|png|webp|avif)/i.test(bg) && !nameIn(bg)) {
      el.style.backgroundImage = `url("${url(dogFor(el))}")`;
    }
  };
  const scan = root => {
    for (const el of root.querySelectorAll('img, source, video')) paint(el);
    for (const el of root.querySelectorAll('[style*="url("]')) paintBackground(el);
    for (const el of root.querySelectorAll('*')) if (el.shadowRoot) scan(el.shadowRoot);
  };
  const MEDIA = /^(img|source|video)$/;
  new MutationObserver(changes => {
    for (const { type, target, addedNodes } of changes) {
      if (type === 'childList') {
        for (const node of addedNodes) {
          if (node.nodeType !== Node.ELEMENT_NODE || !node.isConnected) continue;
          if (MEDIA.test(node.localName)) paint(node);
          else scan(node);
        }
      } else if (MEDIA.test(target.localName)) {
        if (target.isConnected) paint(target);
      } else {
        paintBackground(target);
      }
    }
  }).observe(document, {
    childList: true, subtree: true, attributes: true,
    attributeFilter: ['src', 'srcset', 'poster', 'style'],
  });

  // -- Ashley leads -------------------------------------------------------
  // The biggest picture a reader sees on arrival is always Ashley. NYT may
  // re-render that picture, so keep checking.
  let lead = null;
  const putAshley = () => {
    if (!ASHLEY.length || scrollY > 50) return;
    const isAshley = el => ASHLEY.includes(assigned.get(el));
    const seen = [...document.querySelectorAll('img')].map(el => {
      const r = el.getBoundingClientRect();
      const x = r.left + r.width / 2, y = r.top + Math.min(r.height / 2, Math.max(0, innerHeight - r.top) / 2);
      const visible = r.width > 200 && r.height > 120 && r.top < innerHeight * 0.85
        && x > 0 && x < innerWidth && document.elementsFromPoint(x, y).includes(el);
      return { el, area: visible ? r.width * r.height : 0 };
    }).filter(s => s.area).sort((a, b) => b.area - a.area);
    if (!seen.length || seen.slice(0, 2).some(s => isAshley(s.el))) return;
    lead = seen[0].el;
    claim(lead, ASHLEY.find(n => !taken(n, lead)) || ASHLEY[0]);
    paint(lead);
  };

  // -- page repairs -------------------------------------------------------
  const tidy = () => {
    // The stock ticker and subscribe strip lose their layout script here and
    // collide with the masthead.
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) {
      if (/^(Nasdaq|S&P 500|Dow)$/.test(walk.currentNode.nodeValue.trim())) {
        const item = walk.currentNode.parentElement.closest('[data-testid="item"]');
        if (item) item.style.display = 'none';
      }
    }
    for (const el of document.querySelectorAll('[data-testid="onsite-messaging-unit-barOne"]')) el.style.display = 'none';
  };
  const stickNav = () => {
    const stuck = scrollY > 400;
    for (const el of document.querySelectorAll('[class*=floatingMiniNavContainer], [class*=floatingMiniNavCover]')) {
      el.style.transform = stuck ? 'none' : '';
      el.style.visibility = stuck ? 'visible' : '';
    }
  };

  // -- widgets ------------------------------------------------------------
  const SANS = 'nyt-franklin, helvetica, arial, sans-serif';
  const make = (tag, css, text) => {
    const el = document.createElement(tag);
    el.style.cssText = css || '';
    if (text) el.textContent = text;
    return el;
  };
  const closeups = spares.filter(n => CLOSEUPS.includes(n));
  const dogImg = name => {
    const img = make('img', 'position:absolute;inset:0;display:block');
    claim(img, name || nextSpare(img, closeups));
    img.src = url(assigned.get(img));
    return img;
  };
  const button = (css, label, onclick) => {
    const el = make('button', 'position:relative;display:block;padding:0;border:0;overflow:hidden;cursor:pointer;background:#ebebeb;' + css);
    el.type = 'button';
    el.setAttribute('aria-label', label);
    el.onclick = onclick;
    return el;
  };
  const swap = img => { claim(img, nextSpare(img, closeups)); paint(img); };
  const pick = list => list[Math.floor(Math.random() * list.length)];
  const heading = text => [...document.querySelectorAll('h2, h3')].find(h =>
    !h.closest('footer, nav') && h.textContent.trim().replace('\u2019', "'") === text);

  const FORECASTS = [
    'Sunny, 100% chance of fetch', 'Cloudy, ideal nap conditions', 'Rain, puddle zoomies likely',
    'Clear, excellent squirrel visibility', 'Breezy, ears fully deployed', 'Snow, heavy snoot accumulation',
    'Hot, sploot warning in effect',
  ];
  const forecast = () => {
    for (const blank of document.querySelectorAll('.g-weather-card-loading-content')) {
      const label = make('span', `position:absolute;left:0;right:0;bottom:0;padding:5px 8px;background:rgba(0,0,0,.65);color:#fff;text-align:left;font:500 12px/1.3 ${SANS}`, pick(FORECASTS));
      const img = dogImg();
      const card = button('width:100%;height:125px', 'Dog forecast: show another', () => { swap(img); label.textContent = pick(FORECASTS); });
      card.append(img, label);
      blank.replaceWith(card);
    }
  };

  const videos = () => {
    const h = heading("Watch Today's Videos");
    if (!h) return;
    let label = h;
    while (label.firstElementChild) label = label.firstElementChild;
    label.textContent = 'Watch Today\u2019s Dogs';
    const strip = make('div', 'display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin:12px 0 20px;width:100%');
    for (let i = 0; i < 4; i++) {
      const img = dogImg();
      const play = make('span', `position:absolute;left:10px;bottom:8px;color:#fff;font:600 13px ${SANS};text-shadow:0 1px 3px #000;pointer-events:none`, '\u25B6 Next dog');
      const tile = button('width:100%;aspect-ratio:4/3', 'Show another dog', () => swap(img));
      tile.append(img, play);
      strip.append(tile);
    }
    titleRow(h).after(strip);
  };

  // A different dog to pet on each visit. The name belongs to the clip that
  // is actually on screen, so only Ashley is ever called Ashley.
  const NAMES = ('Biscuit Waffles Pickles Gus Mabel Otis Dolly Moose Peaches Hank Olive Winston Clementine Banjo Juniper '
    + 'Frankie Noodle Beans Pearl Rufus Dumpling Ziggy Maple Chester Ruthie Tater Hazel Bruno Poppy Walter Mochi Fig '
    + 'Ernie Pepper Louie Marge Cricket Huck Birdie Stanley Nacho Opal Murphy Pretzel Gladys Bagel Archie Tuna Lenny Goose').split(' ');
  const nameOf = clip => {
    if (ASHLEY.includes(clip)) return 'Ashley';
    let hash = 7;
    for (const c of clip) hash = (hash * 31 + c.charCodeAt(0)) >>> 0;
    return NAMES[hash % NAMES.length];
  };
  const petDog = () => {
    const h = heading('Well');
    if (!h || document.getElementById('nytimes-dog-pet')) return;
    const box = make('div', `display:flex;gap:20px;align-items:center;margin:24px 0 8px;padding-top:16px;border-top:1px solid #dfdfdf;font:16px/1.4 ${SANS}`);
    box.id = 'nytimes-dog-pet';
    const pets = {};
    const count = make('div', 'font-weight:700');
    count.setAttribute('aria-live', 'polite');
    const hint = make('div', 'color:#5a5a5a;margin-top:4px');
    const img = dogImg(nextSpare(null, spares.filter(n => SOLO.includes(n))));
    img.style.transition = 'transform .15s';
    const pet = button('width:213px;height:213px;flex:none', '', () => {
      const clip = nameIn(img.src);
      pets[clip] = (pets[clip] || 0) + 1;
      show();
      img.style.transform = 'scale(1.06)';
      setTimeout(() => { img.style.transform = ''; }, 150);
    });
    const show = () => {
      const clip = nameIn(img.src), name = nameOf(clip), n = pets[clip] || 0;
      count.textContent = n ? `${name} has received ${n} pet${n === 1 ? '' : 's'}.` : `This is ${name}.`;
      hint.textContent = `Click to pet ${name}.`;
      pet.setAttribute('aria-label', `Pet ${name}`);
    };
    img.addEventListener('load', show);
    show();
    pet.append(img);
    const words = make('div');
    words.append(count, hint);
    box.append(pet, words);
    const row = titleRow(h);
    (row.nextElementSibling || row).after(box);
  };

  // The heading's row; the section's content is the element after it.
  function titleRow(h) {
    const wrapper = h.closest('[class*=package-title-wrapper]');
    return wrapper ? wrapper.parentElement : h;
  }

  // Any other large grey placeholder gets a dog.
  const fillBlanks = () => {
    for (const box of document.querySelectorAll('div, figure')) {
      if (box.childElementCount > 12 || box.textContent.trim() || box.querySelector('img, video, canvas, svg, iframe')) continue;
      const [r, g, b, a] = (getComputedStyle(box).backgroundColor.match(/[\d.]+/g) || []).map(Number);
      const grey = (r === g && g === b) && ((a === undefined && r >= 200 && r < 250) || (r === 0 && a > 0 && a <= 0.2));
      if (!grey) continue;
      const size = box.getBoundingClientRect();
      if (size.width < 120 || size.height < 80) continue;
      if (getComputedStyle(box).position === 'static') box.style.position = 'relative';
      const img = make('img', 'position:absolute;inset:0;display:block');
      box.append(img); // the observer paints it, matched to its story
    }
  };

  const credit = () => {
    if (document.getElementById('nytimes-dog-credit')) return;
    const style = make('style', '', `
      #nytimes-dog-credit { position: fixed; top: 8px; left: 8px; z-index: 2147483647; font: 12px/1.5 ${SANS}; }
      #nytimes-dog-credit button { all: unset; cursor: help; padding: 2px 6px; font-weight: 700; font-size: 17px; line-height: 1; color: #d0021b; opacity: .75; }
      #nytimes-dog-credit span { display: none; position: absolute; top: 100%; left: 0; width: 230px; padding: 8px 10px; background: #121212; color: #fff; }
      #nytimes-dog-credit:hover span, #nytimes-dog-credit:focus-within span { display: block; }
      #nytimes-dog-credit a { color: #fff; text-decoration: underline; }`);
    const box = make('div');
    box.id = 'nytimes-dog-credit';
    box.innerHTML = '<button type="button" aria-label="About this site">?</button><span>parody site by '
      + '<a href="https://brian.abelson.live">brian abelson</a>, creator of nytimes.cat</span>';
    document.head.append(style);
    document.body.append(box);
  };

  const keep = () => {
    for (const job of [scan.bind(null, document), putAshley, tidy, stickNav, forecast, videos, petDog, fillBlanks, credit]) {
      try { job(); } catch (e) { console.warn('nytimes.dog', e); }
    }
  };
  const start = () => { keep(); setInterval(keep, 2000); };
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', start);
  else start();
  addEventListener('scroll', stickNav, { passive: true });
})();

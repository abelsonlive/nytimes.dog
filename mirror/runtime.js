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
  const ASHLEY = __ASHLEY__;  // Brian's dog; the build guarantees one is on the page
  const GMAP = __GMAP__;      // clip -> source group; a group appears once per page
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
  for (const name of [...planned]) { // a planned clip's whole group is spoken for
    const g = GMAP[name];
    if (g != null) for (const n in GMAP) if (GMAP[n] === g) planned.add(n);
  }
  const spares = shuffle(DOGS.filter(n => !planned.has(n)));
  const owner = new Map();        // source group -> the element showing it
  const assigned = new WeakMap(); // element -> its clip
  const url = name => BASE + name + '.webp';
  const nameIn = text => ((text || '').match(/\/dogs\/([^/"')]+)\.webp/) || [])[1];
  const gid = name => (GMAP[name] != null ? GMAP[name] : name);
  const taken = (name, el) => {
    const other = owner.get(gid(name));
    return !!other && other !== el && other.isConnected;
  };
  const claim = (el, name) => {
    const old = assigned.get(el);
    if (old && owner.get(gid(old)) === el) owner.delete(gid(old));
    assigned.set(el, name);
    owner.set(gid(name), el);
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
    if (held && owner.get(gid(held)) === el) return held;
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
    // NYT's inline "etched" widgets re-mount on our page and render twice.
    for (const mount of document.querySelectorAll('.mount-point')) {
      const seen = new Set();
      for (const child of [...mount.children]) {
        const key = child.textContent.trim();
        if (key && seen.has(key)) child.remove();
        else seen.add(key);
      }
    }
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

  // The weather module loads slowly but reliably on its own; leave it be.

  const videos = () => {
    const h = heading("Watch Today's Videos");
    if (!h) return;
    let label = h;
    while (label.firstElementChild) label = label.firstElementChild;
    label.textContent = 'Watch Today\u2019s Dogs';
    const strip = make('div', 'display:grid;grid-template-columns:repeat(auto-fit,minmax(min(140px,100%),1fr));gap:16px;margin:12px 0 20px;width:100%');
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
    const box = make('div', `display:flex;flex-wrap:wrap;gap:12px 20px;align-items:center;box-sizing:border-box;max-width:100%;margin:24px 0 8px;padding-top:16px;border-top:1px solid #dfdfdf;font:16px/1.4 ${SANS}`);
    box.id = 'nytimes-dog-pet';
    const pets = {};
    const count = make('div', 'font-weight:700');
    count.setAttribute('aria-live', 'polite');
    const hint = make('div', 'color:#5a5a5a;margin-top:4px');
    const img = dogImg(nextSpare(null, spares.filter(n => SOLO.includes(n))));
    img.style.transition = 'transform .15s';
    const pet = button('width:213px;max-width:100%;aspect-ratio:1;flex:none', '', () => {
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
    const words = make('div', 'flex:1 1 140px;min-width:0;overflow-wrap:anywhere');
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
    const logo = [...document.querySelectorAll('[data-testid="masthead-desktop-logo"], [data-testid="masthead-mobile-logo"]')]
      .find(el => el.getBoundingClientRect().width > 0);
    const svg = logo && logo.querySelector('svg');
    if (!svg) return;
    const style = make('style', '', `
      #nytimes-dog-credit { position: absolute; z-index: 20; font: 12px/1.5 ${SANS}; }
      #nytimes-dog-credit button { all: unset; cursor: help; font-size: 21px; line-height: 1; }
      #nytimes-dog-credit span { display: none; position: absolute; top: 100%; right: 0; width: 230px; padding: 8px 10px; background: #121212; color: #fff; z-index: 2147483647; }
      #nytimes-dog-credit:hover span, #nytimes-dog-credit:focus-within span { display: block; }
      #nytimes-dog-credit a { color: #fff; text-decoration: underline; }`);
    const box = make('div');
    box.id = 'nytimes-dog-credit';
    box.innerHTML = '<button type="button" aria-label="About this site">\u{1F415}</button><span>parody site by '
      + '<a href="https://brian.abelson.live">brian abelson</a>, creator of <a href="https://nypost.com/2015/04/30/new-york-times-parody-site-goes-catatonic/">nytimes.cat</a>. Not affiliated with The New York Times. '
      + '<a href="https://github.com/abelsonlive/nytimes.dog/blob/main/dogs/CREDITS.md">Dog credits</a></span>';
    document.head.append(style);
    logo.append(box);
    logo.style.position = 'relative';
    const place = () => {
      const lr = logo.getBoundingClientRect(), sr = svg.getBoundingClientRect();
      box.style.left = (sr.right - lr.left + 8) + 'px';
      box.style.top = (sr.top - lr.top + sr.height / 2 - 13) + 'px';
    };
    place();
    addEventListener('resize', place);
  };

  // Carousels lose their slide buttons on our origin; wire them ourselves.
  // Two layouts exist: scroll-snap tracks (scrollBy) and translated grids
  // (transform). Class names are hashed per deploy, so match loosely.
  const carousels = () => {
    for (const prev of document.querySelectorAll('button[aria-label*="previous slide" i]')) {
      if (prev.dataset.dogwired) continue;
      let cont = prev;
      for (let i = 0; i < 14 && cont; i++) {
        cont = cont.parentElement;
        if (cont && cont !== document.body && cont.querySelector('ol, [class*=scrollCards], [class*=paginatedGrid]')) break;
      }
      if (!cont || cont === document.body) continue;
      const next = cont.querySelector('button[aria-label*="next slide" i]');
      const track = cont.querySelector('ol[class*=scrollCards], ol[class*=carousel-ol], [class*=scrollCards], [class*=paginatedGrid]');
      if (!next || !track || track.children.length < 2) continue;
      prev.dataset.dogwired = next.dataset.dogwired = '1';
      if (track.matches('[class*=paginatedGrid]')) {
        const slides = [...track.children];
        const base = slides[0].offsetLeft;
        let index = 0;
        const show = i => {
          index = ((i % slides.length) + slides.length) % slides.length;
          track.style.transition = 'transform .3s ease';
          track.style.transform = `translateX(${base - slides[index].offsetLeft}px)`;
        };
        prev.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); show(index - 1); }, true);
        next.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); show(index + 1); }, true);
      } else {
        const step = () => Math.max(track.clientWidth * 0.85, 150);
        prev.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); track.scrollBy({ left: -step(), behavior: 'smooth' }); }, true);
        next.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); track.scrollBy({ left: step(), behavior: 'smooth' }); }, true);
      }
    }
  };


  const keep = () => {
    for (const job of [scan.bind(null, document), tidy, stickNav, videos, petDog, fillBlanks, credit, carousels]) {
      try { job(); } catch (e) { console.warn('nytimes.dog', e); }
    }
  };
  const start = () => { keep(); setInterval(keep, 2000); };
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', start);
  else start();
  addEventListener('scroll', stickNav, { passive: true });
})();

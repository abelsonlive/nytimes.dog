// Swaps every image in this frame for a GIF.
//
// An image keeps its own `src`. The GIF goes behind it as a CSS background and the
// original pixels are pushed out of view with `object-position`. The element keeps the
// size the page gave it, and it does not matter how or when the page sets the source
// (srcset, <picture>, lazy loading, React re-renders).
(() => {
  if (globalThis.gifswapRunning) return;
  globalThis.gifswapRunning = true;

  const CSS_URL = /url\("(?:[^"\\]|\\.)*"\)/g;

  const seen = new WeakSet();      // elements already queued or swapped
  const swapped = new WeakMap();   // element -> GIF URL
  const roots = new WeakSet();     // documents and shadow roots being watched
  const waiting = new Set();       // custom elements with no shadow root yet
  const urls = new Map();          // GIF id -> promise of a URL
  let config, scheme, order = [], count = 0;

  const send = message => chrome.runtime.sendMessage(message).catch(() => null);

  chrome.runtime.onMessage.addListener((message, _, reply) => {
    if (message.type === 'status') reply({ count, blocked: scheme === 'none' });
  });

  // ---- GIFs

  const toBlobUrl = dataUrl => {
    const [head, body] = dataUrl.split(',');
    const bytes = Uint8Array.from(atob(body), c => c.charCodeAt(0));
    return URL.createObjectURL(new Blob([bytes], { type: head.slice(5, head.indexOf(';')) }));
  };

  // The page's security policy can come from a <meta> tag, so it is only known after <head>.
  const headParsed = () => new Promise(resolve => {
    if (document.body) return resolve();
    new MutationObserver((_, observer) => {
      if (!document.body) return;
      observer.disconnect();
      resolve();
    }).observe(document, { childList: true, subtree: true });
  });

  function nextGif() {
    if (!order.length) {
      order = [...config.ids];
      for (let i = order.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [order[i], order[j]] = [order[j], order[i]];
      }
    }
    return order.pop();
  }

  function gifUrl(id) {
    if (!urls.has(id)) {
      urls.set(id, send({ type: 'gif', id }).then(data => data && (scheme === 'blob' ? toBlobUrl(data) : data)));
    }
    return urls.get(id);
  }

  // ---- Swapping

  const isSvgImage = el => el.localName === 'image' && el instanceof SVGElement;
  const isReplaced = el => el.localName === 'img' || el.localName === 'video' ||
    (el.localName === 'input' && el.type === 'image');
  const isMedia = el => el.localName === 'video' ? config.videos : isReplaced(el) || isSvgImage(el);
  const hasBackground = el => el !== document.body && el !== document.documentElement &&
    getComputedStyle(el).backgroundImage.includes('url(');

  function paint(el, url) {
    if (isSvgImage(el)) {
      el.removeAttribute('xlink:href');
      el.setAttribute('href', url);
      el.setAttribute('preserveAspectRatio', 'xMidYMid slice');
      return;
    }
    const css = (name, value) => el.style.setProperty(name, value, 'important');
    const gif = `url("${url}")`;
    if (isReplaced(el)) {
      css('background-image', gif);
      css('background-origin', 'content-box');
      css('background-clip', 'content-box');
      css('object-position', '-99999px 0');
      css('color', 'transparent'); // alt text, while the original is still loading
    } else {
      // Keep any gradient layered over the picture; it is usually there so text stays readable.
      css('background-image', getComputedStyle(el).backgroundImage.replace(CSS_URL, () => gif));
    }
    css('background-size', 'cover');
    css('background-position', 'center');
    css('background-repeat', 'no-repeat');
  }

  async function swap(el) {
    const url = await gifUrl(nextGif());
    if (!url) return;
    swapped.set(el, url);
    paint(el, url);
    count++;
  }

  const bigEnough = el => {
    const { width, height } = el.getBoundingClientRect();
    return Math.min(width, height) >= config.minSize;
  };

  // Wait until an element is near the screen, then until it is big enough to be a picture.
  const nearby = new IntersectionObserver(entries => {
    for (const { target, isIntersecting } of entries) {
      if (!isIntersecting) continue;
      nearby.unobserve(target);
      if (bigEnough(target)) swap(target); else growing.observe(target);
    }
  }, { rootMargin: '800px', scrollMargin: '800px' });

  const growing = new ResizeObserver(entries => {
    for (const { target } of entries) {
      if (!bigEnough(target)) continue;
      growing.unobserve(target);
      swap(target);
    }
  });

  function queue(el) {
    if (seen.has(el)) return;
    seen.add(el);
    nearby.observe(el);
  }

  // ---- Finding images

  const within = node => node.nodeType === Node.ELEMENT_NODE
    ? [node, ...node.querySelectorAll('*')] : node.querySelectorAll('*');

  function scan(node) {
    for (const el of within(node)) {
      if (isMedia(el)) queue(el);
      const root = el instanceof HTMLElement && chrome.dom.openOrClosedShadowRoot(el);
      if (root) watch(root);
      else if (el.localName.includes('-')) waiting.add(el);
    }
    scanBackgrounds(node);
  }

  // Reading computed styles is slow, so backgrounds are checked in batches.
  let batch = new Set();
  function scanBackgrounds(node) {
    if (!batch.size) {
      setTimeout(() => {
        const nodes = batch;
        batch = new Set();
        for (const root of nodes) {
          if (!root.isConnected) continue;
          for (const el of within(root)) if (!seen.has(el) && hasBackground(el)) queue(el);
        }
      }, 150);
    }
    batch.add(node);
  }

  function watch(root) {
    if (roots.has(root)) return;
    roots.add(root);
    new MutationObserver(changes => {
      for (const { type, target, addedNodes } of changes) {
        if (type === 'childList') {
          for (const node of addedNodes) if (node.nodeType === Node.ELEMENT_NODE) scan(node);
        } else if (swapped.has(target)) {
          // The page rewrote the element's style and dropped the GIF.
          const url = swapped.get(target);
          if (!isSvgImage(target) && !target.style.backgroundImage.includes(url)) paint(target, url);
        } else if (!seen.has(target) && hasBackground(target)) {
          queue(target);
        }
      }
    }).observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'style'] });
    scan(root);
  }

  // Nothing announces a shadow root being attached, so look again at custom elements.
  function checkWaiting() {
    for (const el of waiting) {
      const root = chrome.dom.openOrClosedShadowRoot(el);
      if (root) watch(root);
      if (root || !el.isConnected) waiting.delete(el);
    }
  }

  let framesTimer;
  function injectFrames() {
    clearTimeout(framesTimer);
    framesTimer = setTimeout(() => send({ type: 'frames' }), 100);
  }

  async function start() {
    config = await send({ type: 'start' });
    if (!config) return;
    await headParsed();
    scheme = await send({ type: 'scheme' }) ?? 'blob';
    if (scheme === 'none') return;

    watch(document);
    setInterval(checkWaiting, 500);
    document.addEventListener('load', event => {
      if (event.target.localName === 'iframe') injectFrames();
      if (event.target.localName === 'link') scanBackgrounds(document); // a stylesheet arrived
    }, true);
    window.addEventListener('load', () => scan(document));
    if (document.querySelector('iframe')) injectFrames();
  }
  start();
})();

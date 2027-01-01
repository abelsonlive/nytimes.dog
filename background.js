import { addGif, addSet, getGif, listGifIds, listSets } from './db.js';

// sites: { hostname: setId }. The content script is only registered for these hosts.
const settings = () => chrome.storage.local.get({ sites: {}, minSize: 24, videos: true });

async function registerSites() {
  const { sites } = await settings();
  const matches = Object.keys(sites).map(host => `*://${host}/*`);
  const existing = await chrome.scripting.getRegisteredContentScripts({ ids: ['swap'] });
  if (existing.length) await chrome.scripting.unregisterContentScripts({ ids: ['swap'] });
  if (matches.length) {
    await chrome.scripting.registerContentScripts([
      { id: 'swap', js: ['content.js'], matches, runAt: 'document_start', allFrames: true },
    ]);
  }
}

const toDataUrl = blob => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result);
  reader.onerror = () => reject(reader.error);
  reader.readAsDataURL(blob);
});

// Runs inside the page: images made by a content script skip the site's security policy,
// but the GIFs are CSS backgrounds, which do not. Reports which kind of URL the site allows.
async function allowedScheme() {
  const loads = src => new Promise(resolve => {
    const image = new Image();
    image.onload = () => resolve(true);
    image.onerror = () => resolve(false);
    image.src = src;
  });
  const pixel = 'R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==';
  const bytes = Uint8Array.from(atob(pixel), c => c.charCodeAt(0));
  if (await loads(URL.createObjectURL(new Blob([bytes], { type: 'image/gif' })))) return 'blob';
  return await loads(`data:image/gif;base64,${pixel}`) ? 'data' : 'none';
}

const handlers = {
  // Popup: turn a site on with a set, or off with setId null.
  async setSite({ host, setId, tabId }) {
    const { sites } = await settings();
    if (setId == null) delete sites[host]; else sites[host] = setId;
    await chrome.storage.local.set({ sites });
    await registerSites();
    await chrome.tabs.reload(tabId);
  },

  // Content script: what to do in this tab. Frames follow the page they are in.
  async start(_, { tab }) {
    const { sites, minSize, videos } = await settings();
    const setId = sites[new URL(tab.url).hostname];
    const ids = setId == null ? [] : await listGifIds(setId);
    return ids.length ? { ids, minSize, videos } : null;
  },

  async scheme(_, { tab, documentId }) {
    const [{ result }] = await chrome.scripting.executeScript({
      target: { tabId: tab.id, documentIds: [documentId] },
      world: 'MAIN',
      injectImmediately: true,
      func: allowedScheme,
    });
    return result;
  },

  async gif({ id }) {
    const gif = await getGif(id);
    return gif ? toDataUrl(gif.blob) : null;
  },

  // Content script: a frame loaded. Ads sit in frames from other sites, so inject by tab.
  async frames(_, { tab }) {
    await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, files: ['content.js'] });
  },
};

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  handlers[message.type](message, sender).then(reply, error => {
    console.warn(message.type, error);
    reply(null);
  });
  return true;
});

// Load built-in dogs this browser has not had yet: all of them on first install, only the new
// ones after an update. Dogs the user removed stay removed.
async function addDogs() {
  const names = await (await fetch('gifs/list.json')).json();
  let { dogs } = await chrome.storage.local.get('dogs'); // { setId, added: [file names] }
  if (!dogs) {
    const set = (await listSets()).find(({ name }) => name === 'Dogs');
    dogs = set
      ? { setId: set.id, added: names.slice(0, 25) } // version 1.0.0 came with the first 25
      : { setId: await addSet('Dogs'), added: [] };
    if (!set) await chrome.storage.local.set({ sites: { 'www.nytimes.com': dogs.setId } });
  }
  if (!(await listSets()).some(({ id }) => id === dogs.setId)) return; // the set was deleted

  for (const name of names.filter(name => !dogs.added.includes(name))) {
    await addGif(dogs.setId, name, await (await fetch(`gifs/${name}`)).blob());
    dogs.added.push(name);
    await chrome.storage.local.set({ dogs });
  }
}

chrome.runtime.onInstalled.addListener(async ({ reason }) => {
  await addDogs();
  await registerSites(); // Chrome drops registered scripts when an extension updates.
  if (reason === 'install') chrome.tabs.create({ url: 'https://www.nytimes.com/' });
});

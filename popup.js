import { listGifIds, listSets } from './db.js';

const $ = id => document.getElementById(id);
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

$('manage').onclick = () => { chrome.runtime.openOptionsPage(); window.close(); };

const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
const url = new URL(tab.url || 'about:blank');

const sets = [];
for (const set of await listSets()) {
  const size = (await listGifIds(set.id)).length;
  if (size) sets.push({ ...set, size });
}

if (!/^https?:$/.test(url.protocol)) {
  $('host').textContent = 'Open a website first';
  $('status').textContent = 'nytimes.dog works on ordinary web pages.';
} else if (!sets.length) {
  $('host').textContent = url.hostname;
  $('status').textContent = 'You have no GIFs yet. Add some to get started.';
} else {
  const host = url.hostname;
  const { sites } = await chrome.storage.local.get({ sites: {} });
  const isOn = sets.some(set => set.id === sites[host]);

  $('host').textContent = host;
  $('controls').hidden = false;
  $('set').append(...sets.map(set => new Option(`${set.name} (${set.size})`, set.id, false, set.id === sites[host])));
  $('toggle').textContent = isOn ? 'Turn off here' : 'Swap images here';
  $('toggle').classList.toggle('main', !isOn);

  const apply = async setId => {
    await chrome.runtime.sendMessage({ type: 'setSite', host, setId, tabId: tab.id });
    window.close();
  };
  $('toggle').onclick = () => apply(isOn ? null : Number($('set').value));
  $('set').onchange = () => { if (isOn) apply(Number($('set').value)); };

  if (isOn) {
    const page = await chrome.tabs.sendMessage(tab.id, { type: 'status' }, { frameId: 0 }).catch(() => null);
    $('status').textContent = !page ? 'Reload the page to see your GIFs.'
      : page.blocked ? 'This site’s security policy blocks swapped images.'
      : `${plural(page.count, 'image')} swapped so far. More swap as you scroll.`;
  }
}

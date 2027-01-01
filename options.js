import { addGif, addSet, deleteGif, deleteSet, listGifIds, listGifs, listSets, renameSet } from './db.js';

const $ = id => document.getElementById(id);
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
let current;

function say(text, bad = false) {
  $('message').textContent = text;
  $('message').classList.toggle('bad', bad);
}

// ---- Sets

async function showSets() {
  let sets = await listSets();
  if (!sets.length) {
    await addSet('My GIFs');
    sets = await listSets();
  }
  current = sets.find(set => set.id === current?.id) ?? sets[0];
  $('name').value = current.name;
  $('sets').replaceChildren(...await Promise.all(sets.map(async set => {
    const item = document.createElement('li');
    const button = document.createElement('button');
    const size = document.createElement('span');
    size.textContent = (await listGifIds(set.id)).length;
    button.append(set.name, size);
    button.setAttribute('aria-current', set.id === current.id);
    button.onclick = () => { current = set; say(''); show(); };
    item.append(button);
    return item;
  })));
}

let thumbs = [];
async function showGifs() {
  const gifs = await listGifs(current.id);
  thumbs.forEach(URL.revokeObjectURL);
  thumbs = [];
  $('grid').replaceChildren(...gifs.map(gif => {
    const figure = document.createElement('figure');
    const image = new Image();
    const caption = document.createElement('figcaption');
    const remove = document.createElement('button');
    thumbs.push(image.src = URL.createObjectURL(gif.blob));
    image.alt = '';
    caption.textContent = caption.title = gif.name;
    remove.textContent = 'Remove';
    remove.setAttribute('aria-label', `Remove ${gif.name}`);
    remove.onclick = async () => { await deleteGif(gif.id); show(); };
    figure.append(image, caption, remove);
    return figure;
  }));
}

const show = async () => { await showSets(); await showGifs(); };

$('new').onclick = async () => {
  current = { id: await addSet('New set') };
  say('');
  await show();
  $('name').select();
};
$('name').onchange = async () => {
  const name = $('name').value.trim();
  if (name) await renameSet(current.id, name);
  showSets();
};
$('delete').onclick = async () => {
  const size = (await listGifIds(current.id)).length;
  if (size && !confirm(`Delete “${current.name}” and its ${plural(size, 'GIF')}?`)) return;
  await deleteSet(current.id);
  say('');
  show();
};

// ---- Adding GIFs

async function addFiles(files) {
  const images = files.filter(file => file.type.startsWith('image/'));
  const skipped = files.length - images.length;
  for (const [i, file] of images.entries()) {
    say(`Adding ${i + 1} of ${images.length}…`);
    // Copy the bytes: a File can go stale if the original is moved.
    await addGif(current.id, file.name, new Blob([await file.arrayBuffer()], { type: file.type }));
  }
  await show();
  say([`Added ${plural(images.length, 'GIF')}.`, skipped && `Skipped ${plural(skipped, 'file')} that ${skipped === 1 ? 'is not an image' : 'are not images'}.`]
    .filter(Boolean).join(' '), !images.length);
}

async function filesIn(entry) {
  if (entry.isFile) return [await new Promise((resolve, reject) => entry.file(resolve, reject))];
  const reader = entry.createReader();
  const files = [];
  // readEntries returns a folder's contents in chunks, ending with an empty one.
  for (;;) {
    const entries = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
    if (!entries.length) return files;
    for (const child of entries) if (!child.name.startsWith('.')) files.push(...await filesIn(child));
  }
}

$('pick').onclick = () => $('files').click();
$('files').onchange = async () => { await addFiles([...$('files').files]); $('files').value = ''; };

addEventListener('dragover', event => { event.preventDefault(); document.body.classList.add('dragging'); });
addEventListener('dragleave', event => { if (!event.relatedTarget) document.body.classList.remove('dragging'); });
addEventListener('drop', async event => {
  event.preventDefault();
  document.body.classList.remove('dragging');
  const entries = [...event.dataTransfer.items].map(item => item.webkitGetAsEntry()).filter(Boolean);
  if (!entries.length) return say('Drop image files or a folder. For a link, use “Add from links”.', true);
  await addFiles((await Promise.all(entries.map(filesIn))).flat());
});

$('fetch').onclick = async () => {
  const links = $('urls').value.split(/\s+/).filter(Boolean);
  if (!links.length) return;
  const failed = [];
  for (const [i, link] of links.entries()) {
    say(`Fetching ${i + 1} of ${links.length}…`);
    try {
      if (!/^https?:\/\//.test(link)) throw new Error('not a web link');
      const response = await fetch(link);
      if (!response.ok) throw new Error(`the site answered ${response.status}`);
      const blob = await response.blob();
      if (!blob.type.startsWith('image/')) throw new Error('this is a web page, not an image. Right-click the GIF and copy its image address');
      await addGif(current.id, decodeURIComponent(new URL(link).pathname.split('/').pop()) || link, blob);
    } catch (error) {
      failed.push([link, error instanceof TypeError ? 'could not be reached' : error.message]);
    }
  }
  $('urls').value = failed.map(([link]) => link).join('\n');
  await show();
  say([`Added ${plural(links.length - failed.length, 'GIF')}.`, ...failed.map(([link, why]) => `${link}: ${why}.`)].join('\n'), failed.length > 0);
};

// ---- Settings

const saved = await chrome.storage.local.get({ minSize: 24, videos: true });
$('videos').checked = saved.videos;
$('minSize').value = saved.minSize;
$('videos').onchange = () => chrome.storage.local.set({ videos: $('videos').checked });
$('minSize').onchange = () => {
  const minSize = Math.max(1, Number($('minSize').value) || 24);
  $('minSize').value = minSize;
  chrome.storage.local.set({ minSize });
};

show();

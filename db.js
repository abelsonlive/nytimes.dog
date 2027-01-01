// GIF sets live in IndexedDB: `sets` {id, name} and `gifs` {id, setId, name, blob}.
let opening;
const open = () => opening ??= new Promise((resolve, reject) => {
  const req = indexedDB.open('gifswap', 1);
  req.onupgradeneeded = () => {
    req.result.createObjectStore('sets', { keyPath: 'id', autoIncrement: true });
    req.result.createObjectStore('gifs', { keyPath: 'id', autoIncrement: true }).createIndex('setId', 'setId');
  };
  req.onsuccess = () => resolve(req.result);
  req.onerror = () => reject(req.error);
});

async function run(mode, work) {
  const tx = (await open()).transaction(['sets', 'gifs'], mode);
  const req = work(tx.objectStore('sets'), tx.objectStore('gifs'));
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve(req?.result);
    tx.onerror = tx.onabort = () => reject(tx.error);
  });
}

export const listSets = () => run('readonly', sets => sets.getAll());
export const addSet = name => run('readwrite', sets => sets.add({ name }));
export const renameSet = (id, name) => run('readwrite', sets => sets.put({ id, name }));
export const deleteSet = id => run('readwrite', (sets, gifs) => {
  sets.delete(id);
  gifs.index('setId').openKeyCursor(id).onsuccess = ({ target: { result: cursor } }) => {
    if (cursor) { gifs.delete(cursor.primaryKey); cursor.continue(); }
  };
});

export const listGifs = setId => run('readonly', (_, gifs) => gifs.index('setId').getAll(setId));
export const listGifIds = setId => run('readonly', (_, gifs) => gifs.index('setId').getAllKeys(setId));
export const getGif = id => run('readonly', (_, gifs) => gifs.get(id));
export const addGif = (setId, name, blob) => run('readwrite', (_, gifs) => gifs.add({ setId, name, blob }));
export const deleteGif = id => run('readwrite', (_, gifs) => gifs.delete(id));

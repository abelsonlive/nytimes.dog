// Which story does a picture belong to? Shared by the build (to read the
// headlines) and by the page (to give a re-rendered picture its dog back).
// Returns the story's URL path, or '' when the picture has no story.
const storyPath = a => {
  let path;
  try { path = new URL(a.getAttribute('href'), 'https://www.nytimes.com/').pathname; } catch (e) { return ''; }
  // Game pages are short but count as stories; section fronts do not.
  if (/^\/(games|crosswords)\//.test(path)) return path;
  return path.length > 24 && !/^\/(section|by|topic|newsletters|spotlight|subscription)\//.test(path) ? path : '';
};
const storyOf = el => {
  for (let node = el, depth = 0; node && node !== document.body && depth < 16; depth++) {
    if (node.localName === 'a' && storyPath(node)) return storyPath(node);
    if (node !== el && node.querySelectorAll) {
      for (const a of node.querySelectorAll('a[href]')) if (storyPath(a)) return storyPath(a);
    }
    node = node.parentElement || (node.getRootNode && node.getRootNode().host);
  }
  return '';
};

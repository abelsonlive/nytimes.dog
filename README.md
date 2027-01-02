# nytimes.dog

The New York Times, but every picture is a dog. Two ways to read it:

- **The site**: [nytimes.dog](https://nytimes.dog/) —
  a snapshot of the nytimes.com homepage, rebuilt every 10 minutes, with a dog
  chosen to suit each headline. See [How the site works](#how-the-site-works).
- **The extension**: the real nytimes.com, in your own browser: links, search,
  your login and live updates all work as usual.

## Install

1. Open `chrome://extensions` and turn on **Developer mode** (top right).
2. Click **Load unpacked** and choose this folder.

The Times opens by itself, with dogs. Works in Chrome 120 or later.

## Use

Just go to `www.nytimes.com`. Articles and section pages get dogs too, not only the homepage.

Click the extension's icon to turn the dogs off, or to turn them on at another site.
**Manage GIFs** lets you remove dogs or add your own. Logos and small icons are left alone.

To get newly added dogs, run `git pull`, then click the reload arrow on nytimes.dog at
`chrome://extensions`. Dogs you removed stay removed.

If you move the folder, click **Load unpacked** again and choose it in its new place. Don't click
**Remove** first: that deletes any GIFs you added.

If you also use the original gifswap extension, keep it off for nytimes.com. Otherwise both will
try to swap the same pictures.

## How the site works

`publish.sh` pushes `site/` to the `gh-pages` branch. It does not work from GitHub Actions, because
nytimes.com blocks GitHub's servers. The checkout it runs in is reset to
`origin/main` on every run, so make changes in another clone and push them.

- `build.py` renders the homepage in Chromium and swaps the pictures.
- `match.py` pairs each headline with the best-fitting dog, using a small language model that runs
  on the CPU. No dog appears twice, and Ashley always gets the lead picture.
- `mirror/runtime.js` runs in the page. It keeps the dogs in place when the Times's own scripts try
  to restore the originals, and replaces widgets that only work on nytimes.com.
- `dogs/` holds the clips (animated WebP) and `tags.json`, which describes each one.

To add dogs, run `tools/corpus.py` stage by stage: `find`, `cut`, `adopt`, `tag`, `build`. A vision
model describes every clip and refuses anything that isn't clearly a dog; `tag` needs
`OPENROUTER_API_KEY`. GIFs added to `gifs/list.json` appear on the site even before they are tagged.

To set up a new checkout: `pip install playwright numpy scipy fastembed` into `.venv`, then
`PLAYWRIGHT_BROWSERS_PATH=$PWD/.browsers .venv/bin/playwright install chromium`.

## The dogs

`dogs/CREDITS.md` lists the sources of the clips on the site. The GIFs are cut from free-licensed videos on Wikimedia Commons. `gifs/CREDITS.md` lists the
authors and licences.

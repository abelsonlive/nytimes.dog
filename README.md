# nytimes.dog

The New York Times, but every picture is a dog. Two ways to read it:

- **The extension** swaps the pictures on the real nytimes.com, in your own browser. Links, search,
  your login and live updates all work as usual.
- **The site**, [nytimes.dog](https://nytimes.dog/), is a snapshot of the nytimes.com homepage with a
  dog chosen to suit each headline. See [How the site works](#how-the-site-works).

A parody by [Brian Abelson](https://brian.abelson.live), who also made
[nytimes.cat](https://nypost.com/2015/04/30/new-york-times-parody-site-goes-catatonic/). Not
affiliated with or endorsed by The New York Times.

## Install the extension

1. Download this repo: `git clone https://github.com/abelsonlive/nytimes.dog`, or **Code** >
   **Download ZIP**. It is large because of all the dogs.
2. Open `chrome://extensions` and turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose the folder.

The Times opens by itself, with dogs. Works in Chrome 120 or later.

## Use it

Go to `www.nytimes.com`. Articles and section pages get dogs too. Logos and small icons are left
alone.

Click the extension's icon to turn the dogs off, or to turn them on at another site. **Manage GIFs**
lets you remove dogs or add your own.

Chrome asks for access to every site because you can turn the dogs on anywhere. The extension only
changes sites you have switched on. It collects nothing: the GIFs and your settings stay in your
browser.

To get newly added dogs, run `git pull`, then click the reload arrow on nytimes.dog at
`chrome://extensions`. Dogs you removed stay removed.

If you move the folder, click **Load unpacked** again and choose it in its new place. Don't click
**Remove** first: that deletes any GIFs you added.

## How the site works

- `build.py` renders the homepage in Chromium and swaps the pictures. It does this twice, because
  the Times lays out phones differently: the desktop snapshot is `/` and the phone one is `/m/`.
  Screens under 740px wide are sent to the phone one, and the address bar still shows `/`.
- `match.py` pairs each headline with the best-fitting dog, using a small sentence-embedding model
  that runs on the CPU. No dog appears twice, and Brian's dog Ashley is on every page.
- `mirror/runtime.js` runs in the page. It keeps the dogs in place when the Times's own scripts try
  to restore the originals, and replaces widgets that only work on nytimes.com.
- `dogs/` holds the clips (animated WebP) and `tags.json`, which describes each one.
- `publish.sh` runs a build and pushes the result to the `gh-pages` branch. It needs its own
  checkout, because every run resets that checkout to `origin/main`. It does not work from GitHub
  Actions: nytimes.com blocks GitHub's servers.

To set up a checkout: `pip install playwright numpy scipy fastembed` into `.venv`, then
`PLAYWRIGHT_BROWSERS_PATH=$PWD/.browsers .venv/bin/playwright install chromium`.

To add dogs, run `tools/corpus.py` stage by stage: `find`, `cut`, `adopt`, `tag`, `build`. A vision
model describes every clip and refuses anything that isn't clearly a dog; `tag` needs
`OPENROUTER_API_KEY`. GIFs added to `gifs/list.json` appear on the site even before they are tagged.

## The dogs

Apart from Ashley, the clips are cut from public domain and Creative Commons files on Wikimedia
Commons. [`gifs/CREDITS.md`](gifs/CREDITS.md) and [`dogs/CREDITS.md`](dogs/CREDITS.md) list the
authors and licences. Each clip keeps its original licence.

If one of them is yours and you want it taken out, [open an
issue](https://github.com/abelsonlive/nytimes.dog/issues).

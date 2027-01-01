# nytimes.dog

The New York Times, but every picture is a dog. Two ways to read it:

- **The site**: [nytimes.dog](https://nytimes.dog/) —
  a snapshot of the nytimes.com homepage with dogs, rebuilt every hour.
  `publish.sh` renders the homepage in
  Chromium (`build.py` — nytimes.com blocks plain HTTP, and DataDome
  captcha-walls datacenter IPs, so it does not run from GitHub Actions),
  swaps every picture for a GIF from `gifs/`, injects a small script that
  keeps the dogs in place when the page's own JavaScript tries to restore
  the originals, and pushes the result to the `gh-pages` branch that
  GitHub Pages serves.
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

## The dogs

The GIFs are cut from free-licensed videos on Wikimedia Commons. `gifs/CREDITS.md` lists the
authors and licences.

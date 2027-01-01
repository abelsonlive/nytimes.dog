#!/usr/bin/env bash
# nytimes.dog snapshot: scrape nytimes.com, insert dogs, push site/ to the
# gh-pages branch. Does not work from GitHub Actions: nytimes.com captcha-walls
# its runner IPs.
set -euo pipefail

REPO="${REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
WORK=/tmp/nytimes-dog-push
cd "$REPO"

git fetch -q origin main
git reset -q --hard origin/main

xvfb-run -a .venv/bin/python build.py

# Publish site/ as the root of the gh-pages branch.
rm -rf "$WORK"
if git ls-remote --exit-code origin gh-pages >/dev/null 2>&1; then
  git worktree add --force "$WORK" gh-pages
else
  git worktree add --force --detach "$WORK"
  git -C "$WORK" checkout --orphan gh-pages
  git -C "$WORK" rm -rfq .
fi
rsync -a --delete --exclude=.git site/ "$WORK/"
cd "$WORK"
git add -A
if git diff --cached --quiet; then
  echo "No changes; skipping push"
else
  git -c user.name='nytimes.dog bot' -c user.email='nytimes.dog@users.noreply.github.com' \
    commit -q -m "Snapshot $(date -u '+%Y-%m-%d %H:%M UTC')"
  git push -q origin gh-pages
  echo "Pushed gh-pages"
fi
cd "$REPO"
git worktree remove --force "$WORK"

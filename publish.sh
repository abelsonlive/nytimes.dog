#!/usr/bin/env bash
# nytimes.dog snapshot: scrape nytimes.com, insert dogs, push site/ to the
# gh-pages branch. Does not work from GitHub Actions: nytimes.com captcha-walls
# its runner IPs.
set -euo pipefail

REPO="${REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
WORK=/tmp/nytimes-dog-push
cd "$REPO"

git fetch -q origin main
# Build from local main (may hold unpushed hotfixes), rebased onto remote.
git rebase -q origin/main 2>/dev/null || git reset -q --hard origin/main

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
if git diff --cached --quiet && git rev-parse --verify origin/gh-pages >/dev/null 2>&1; then
  echo "No changes; skipping push"
elif git rev-parse --verify origin/gh-pages >/dev/null 2>&1; then
  # Amend + force-push: snapshots are disposable, and the GIF inventory keeps
  # growing — don't accumulate every frame of it in branch history.
  git -c user.name='nytimes.dog bot' -c user.email='nytimes.dog@users.noreply.github.com' \
    commit -q --amend -m "Snapshot $(date -u '+%Y-%m-%d %H:%M UTC')"
  git push -q --force origin gh-pages
  echo "Pushed gh-pages"
else
  git -c user.name='nytimes.dog bot' -c user.email='nytimes.dog@users.noreply.github.com' \
    commit -q -m "Snapshot $(date -u '+%Y-%m-%d %H:%M UTC')"
  git push -q origin gh-pages
  echo "Pushed gh-pages"
fi
cd "$REPO"
git worktree remove --force "$WORK"

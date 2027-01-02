#!/usr/bin/env bash
# nytimes.dog snapshot: scrape nytimes.com, insert dogs, push site/ to the
# gh-pages branch. Does not work from GitHub Actions: nytimes.com captcha-walls
# its runner IPs.
#
# Use a deploy-only checkout: every run resets it to origin/main. Edit in
# another clone and push. REPO defaults to the folder this script is in.
set -euo pipefail

REPO="${REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
PAGES="$REPO/.gh-pages"
# Schedulers start with a bare environment, so keep the browser inside the checkout.
# Install with: PLAYWRIGHT_BROWSERS_PATH=$REPO/.browsers .venv/bin/playwright install chromium
export PLAYWRIGHT_BROWSERS_PATH="$REPO/.browsers"
export PATH="/usr/local/bin:/usr/bin:/bin"
cd "$REPO"

# One publish at a time; a slow run must not collide with the next one.
exec 9>"$REPO/.publish.lock"
flock -n 9 || { echo "$(date -u '+%F %T') another publish is running; skipping"; exit 0; }
echo "$(date -u '+%F %T') publish started"

git fetch -q origin main
git reset -q --hard origin/main

xvfb-run -a .venv/bin/python build.py

# Publish site/ as the root of gh-pages. The worktree persists between runs so
# only changed files are copied.
git worktree prune
[ -e "$PAGES/.git" ] || git worktree add --force "$PAGES" gh-pages
rsync -a --delete --exclude=.git site/ "$PAGES/"
cd "$PAGES"
git add -A
if git diff --cached --quiet; then
  echo "No changes; skipping push"
else
  # Amend + force-push: snapshots are disposable, so keep one commit.
  git -c user.name='nytimes.dog bot' -c user.email='nytimes.dog@users.noreply.github.com' \
    commit -q --amend -m "Snapshot $(date -u '+%Y-%m-%d %H:%M UTC')"
  git push -q --force origin gh-pages
  echo "$(date -u '+%F %T') Pushed gh-pages"
fi

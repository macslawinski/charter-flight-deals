---
name: merge-pr
description: Merge pull requests of charter-flight-deals and finish everything that follows - checks, migrations, production deploy, production link, and the Anex add-on in Home Assistant (deploy.ps1 + Rebuild). Use only when the user asks to merge or deploy - "merguj", "zmerguj wszystko", "scal PR", "zmerguj i daj link", "zrób deploy Anexa do HA", "kliknij Rebuild". Never merge on your own initiative.
---

# Merge and deploy

The user's request covers the PRs they named. "Wszystko" = every open, non-draft PR of this repo.

## 1. Before merging
- `gh pr checks <n>`: all green. Red or pending: fix or wait, never merge over it (no `--admin`).
- Several PRs: a PR whose base is another branch waits until that branch is merged.
- `gh pr diff <n> --name-only`. New files in `db/migrations/`? Compare with `list_migrations`: a merge deploys the
  page at once, so a migration the code needs must be applied **first** (skill `apply-migration`; one that drops or
  rewrites data needs the user's yes, and a request to merge is not that yes).

## 2. Merge
```bash
gh pr merge <n> --merge        # the repo uses merge commits, not squash
git switch main && git pull --ff-only
```
Leave branches alone unless the user asks to delete them.

## 3. After merging
- The push deploys the page only if it touches the paths in `web.yml`. Then wait for it:
  `gh run list --workflow web.yml --branch main --limit 1`, `gh run watch <id> --exit-status`.
- Give the production link to the changed page: `https://charter-flight-deals.vercel.app/<page>#<anchor>`.
- Changed crawl code reaches GitHub on the next scheduled run (00:17, 08:17, 16:17 UTC): say when. Don't start
  extra crawls just to test.
- Did the PR change the code Anex runs on? The list is in `CLAUDE.md`, Working conventions, plus the
  `[sources.anex]` block of `config/sources.toml`. If so, do section 4, or `anex-health` fails until it is done.

## 4. Anex add-on in Home Assistant
1. On an up-to-date `main` (the script copies local files):
   `powershell -NoProfile -ExecutionPolicy Bypass -File homeassistant-addon\deploy.ps1`.
   `homeassistant.local` does not answer when the user is away from home: pass `-HaHost <address>` (see memory).
2. Claude in Chrome, new tab: `http://<host>:8123/config/app/local_charter_anex/info`. On a login page stop and ask
   the user to log in there and tick "Nie wylogowuj mnie" (without it every page change logs out). Never type
   passwords or look for tokens.
3. The add-on must be stopped (it runs ~10 min from 00:30 and 16:30 Warsaw time). Menu ⋮ → **Przebuduj** (Rebuild).
   The panel confirms nothing.
4. Confirm in `/config/logs?provider=supervisor`: `App 'local_charter_anex' successfully rebuilt`.
5. Don't start it by hand. `anex-health` turns green after the next scheduled Anex run.

## Report (Polish, short)
What was merged, whether the deploy passed, the production link, and what is still waiting (Rebuild, next run,
a decision). Don't call the add-on updated before the supervisor log says so.

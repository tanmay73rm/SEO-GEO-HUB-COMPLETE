# Putting SEO Hub on GitHub

Written for `C:\Users\Admin\SEO HUB` on Windows PowerShell. Run every block from
inside that folder.

---

## Before anything else: the secrets check

Your Explorer panel shows `.venv`, `backend`, `components`, `reports`, `uploads`,
and the Google OAuth work is already done, which means `token.json` almost
certainly exists somewhere in the tree. That file holds a refresh token for your
Google account. If it reaches a public repo, anyone who finds it can read the
Search Console and Analytics data for every property you connected.

The same goes for `client_secret_*.json` downloaded from Google Cloud Console.

Copy the `.gitignore` and `.env.example` from this delivery into `C:\Users\Admin\SEO HUB`
first. Then confirm nothing sensitive is staged before you commit.

---

## Step 1: identity and repo init

```powershell
cd "C:\Users\Admin\SEO HUB"

git --version
git config --global user.name  "Manoj Dhote"
git config --global user.email "manoj.dhote@rankuno.com"

git init -b main
```

## Step 2: prove the ignore rules work

```powershell
git add -A
git status --short
```

Read that list carefully. You should NOT see any of these:

- `token.json`
- `client_secret*.json`
- `.venv/`
- `__pycache__/`
- anything under `reports/` or `uploads/`

If any of them appear, stop and unstage:

```powershell
git rm -r --cached . 
git add -A
git status --short
```

To ask git directly why a file is or is not ignored:

```powershell
git check-ignore -v token.json
```

Nothing printed means it is NOT ignored, which is the dangerous case.

## Step 3: first commit

```powershell
git commit -m "feat: Streamlit SEO Hub for the Claude SEO plugin

Dashboard that drives claude-seo headlessly instead of typing slash
commands in VS Code.

- Two input modes: pasted URL list, or Excel/CSV upload with sheet and
  column pickers plus row validation
- Searchable dropdown covering all 35 /seo commands, with a toggle for
  spaced and hyphenated command styles
- Sequential headless runner over the Claude Code CLI, one isolated
  working directory per job so plugin-written reports are captured
- Exporters turning the Markdown report into PDF, Word and Excel, plus a
  ZIP bundle for batch runs
- Google integration: OAuth login, Search Console property selection and
  search analytics queries

The claude-seo plugin repo is not modified. This app sits beside it."
```

## Step 4: create the GitHub repo

Easiest path is the GitHub CLI. Install once with `winget install GitHub.cli`.

```powershell
gh auth login
gh repo create seo-hub --private --source=. --remote=origin --push
```

Keep it **private**. It is an internal agency tool wired to client Search Console
properties, and private also limits the blast radius if a secret slips through.

If you prefer the web route: create an empty repo at github.com/new with no
README and no gitignore, then:

```powershell
git remote add origin https://github.com/<your-username>/seo-hub.git
git push -u origin main
```

## Step 5: everyday rhythm

```powershell
git status
git add -A
git commit -m "fix: handle Excel files where the URL column has trailing spaces"
git push
```

Commit message convention worth keeping, since it makes the history readable at
a glance:

| Prefix | Use for |
|---|---|
| `feat:` | new capability |
| `fix:` | bug fix |
| `refactor:` | restructure, no behaviour change |
| `docs:` | README and comments |
| `chore:` | dependencies, config, housekeeping |

---

## If a secret was already committed

`.gitignore` only affects untracked files. A file already in history stays in
history, even after you delete it. If `token.json` or a client secret made it
into a commit:

1. **Revoke first, clean second.** Go to Google Cloud Console, delete that OAuth
   client ID, and create a new one. Revoke the app under
   myaccount.google.com/permissions. Treat the leaked token as burnt.
2. Then remove it from history:

```powershell
pip install git-filter-repo
git filter-repo --path token.json --path client_secret.json --invert-paths --force
git push origin --force --all
```

Order matters. Rewriting history does not un-leak a token that was already
pushed, so rotation comes first.

---

## Recommended repo layout

```
seo-hub/
  app.py
  seo_commands.py
  runner.py
  exporters.py
  backend/
    auth.py
    gsc_service.py
    ga4.py
    pagespeed.py
  components/
  assets/
  requirements.txt
  .gitignore
  .env.example
  README.md
  docs/
    GITHUB-SETUP.md
```

`reports/` and `uploads/` stay out of git. If you want the folders to exist on a
fresh clone, add an empty `.gitkeep` inside each and add a matching exception
line to `.gitignore`, for example `!reports/.gitkeep`.

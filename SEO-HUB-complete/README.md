# RankUno SEO Hub

Streamlit front end for the Claude SEO plugin (claude-seo v2.2.4). Replaces typing
`/seo local https://...` in VS Code with a form: pick targets, pick a method,
press Run, download the report as PDF, Markdown, Excel or Word.

## Files

| File | Purpose |
|---|---|
| `app.py` | The dashboard. Four steps: targets, method, run, reports. |
| `seo_commands.py` | Registry of all 35 `/seo` commands. Edit here to add or hide one. |
| `runner.py` | Finds the Claude Code CLI and drives it headlessly, one job per URL. |
| `exporters.py` | Markdown to PDF, Word, Excel. No dependency on Claude. |
| `requirements.txt` | Python dependencies for the app itself. |

## This does not modify the plugin

Keep your cloned `claude-seo` repo exactly as pulled. Nothing here edits it,
imports from it, or writes into it. The hub sits in a separate folder and talks
to the plugin the same way you do, by sending slash commands to Claude Code.
`git pull` on the plugin stays clean, and plugin updates need no changes here
unless a new `/seo` command appears, in which case add one line to
`seo_commands.py`.

Suggested layout:

```
D:\projects\
  claude-seo\      <- cloned from GitHub, never edited
  seo-hub\         <- this app
```

## Command style: spaced or hyphenated

Some installs register the sub-commands as `/seo local`, others as `/seo-local`.
Open Claude Code, type `/` and look at the palette. If you see `/seo-cluster`,
`/seo-plan`, `/seo-drift` as separate entries, choose **Hyphenated** in the
sidebar. If you see a single `/seo` entry, choose **Spaced**. The caption under
the method dropdown always shows the exact string that will be sent, so you can
confirm before pressing Run.

## Prerequisite: the CLI, not the extension

The VS Code extension has no programmatic entry point, so Streamlit cannot drive it.
The Claude Code CLI ships separately and exposes print mode (`claude -p`), which is
what makes automation possible. Install it once:

```powershell
npm install -g @anthropic-ai/claude-code
claude --version
```

Then confirm the plugin is visible to the CLI:

```powershell
claude
/plugin
/seo doctor
```

If `/seo` is missing under the CLI, install the plugin there too:

```
/plugin marketplace add AgriciDaniel/claude-seo
/plugin install claude-seo@agricidaniel-claude-seo
/seo setup
```

## Install and run

```powershell
cd seo-hub
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Opens at http://localhost:8501

## How it works

1. **Targets.** Either paste a URL list or upload an Excel or CSV file. On upload
   the app lets you pick the sheet and the URL column, shows a preview, and
   reports how many rows were valid and how many were skipped.
2. **Method.** A single searchable dropdown listing every `/seo` command. Streamlit's
   selectbox filters as you type, so typing `loc` surfaces `/seo local` the same
   way the slash palette does in Claude Code. Extension commands are marked `[ext]`
   and can be hidden from the sidebar.
3. **Run.** The Run button stays disabled until the CLI is found and the inputs are
   valid. Each URL runs as its own job inside its own working directory, so any
   file the plugin writes (for example `LOCAL-SEO-ANALYSIS-lapetite.com.md`) is
   captured instead of landing in your user profile folder. A live status line
   shows progress per job.
4. **Reports.** Download buttons appear only after processing finishes. Each
   completed URL gets PDF, Markdown, Excel and Word. If more than one URL ran,
   a single ZIP containing all four formats for every URL appears at the top.

## What lands in each format

- **Markdown**: the report exactly as the plugin wrote it.
- **Word**: headings, bullets and tables preserved, RankUno title block on top.
- **Excel**: a Report sheet for the prose, plus one sheet per Markdown table
  named after the nearest heading, with frozen headers and sized columns.
- **PDF**: A4, branded heading colour, tables styled. Uses xhtml2pdf, falls back
  to WeasyPrint, then to a plain-text PDF so the button is never dead.

## Notes and limits

- Long commands block the Streamlit thread while they run. `/seo audit` on a large
  site can take 8 minutes or more per URL, so batch overnight rather than during a
  client call. The per-URL timeout is set in the sidebar.
- The runner passes `--permission-mode bypassPermissions` because there is no human
  at the terminal to approve tool calls. Run it only against sites you are
  authorised to audit.
- Commands that do not take a URL (`/seo cluster`, `/seo plan`, `/seo image-gen`,
  `/seo doctor`, `/seo setup`) switch the form to a single free-text argument box.
- Extension commands (Ahrefs, DataForSEO, SE Ranking, Profound, Firecrawl, Bing,
  Unlighthouse, image-gen) only work if that extension is installed and credentialed.

## Next steps worth considering

- Swap the sequential loop for a background worker (a small job queue plus a
  results table) so the browser tab can be closed mid-run.
- Add a client picker that pre-fills the URL list from a saved sheet per account.
- Persist finished reports to disk keyed by client and date, so the hub becomes a
  report archive rather than a one-shot tool.

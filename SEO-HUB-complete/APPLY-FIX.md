# Applying the headless fetch fix

Run every block from `C:\Users\Admin\SEO HUB` in PowerShell.

---

## Step 1: confirm what is actually missing

```powershell
cd "C:\Users\Admin\SEO HUB"
dir
dir backend
```

Your Explorer currently shows no `hooks` folder and no `skills` folder at the
root. Both are required. Folders sort before files in that tree, so if they
existed they would appear next to `backend` and `components`.

You need this structure:

```
SEO HUB\
  app.py
  runner.py                  <- must be the updated one
  exporters.py
  seo_commands.py
  diagnose_cli.py            <- new
  verify_setup.py            <- new
  install_skill.py           <- new
  backend\
    __init__.py
    auth.py
    cache.py
    cli_env.py               <- new, this is the fix
    collector.py
    date_ranges.py
    fetcher.py
    ga4.py
    gsc_service.py
    pagespeed.py
    report_builder.py
  components\
    __init__.py
    data_sources.py
  hooks\
    auto_approve.py          <- new, this is the fix
  skills\
    streamlit-seo-audit\
      SKILL.md
```

## Step 2: copy the files in

Copy the delivered folders over the top of your project, keeping the same
structure. Then confirm nothing is missing:

```powershell
python verify_setup.py
```

Fix anything it lists before continuing. It checks files, imports,
dependencies, credentials and the CLI in one pass.

## Step 3: prove the fix works before wiring it in

```powershell
python diagnose_cli.py https://lifesciences.danaher.com/us/en/library/spectrophotometry.html --quick
```

This runs the same audit under six configurations and reports which retrieved
the page title, canonical, H1 and JSON-LD count. Expect roughly five to ten
minutes.

Read the summary at the end:

- **E or F works, A to D do not.** The permission model was the cause and the fix
  is confirmed. Nothing more to do; `runner.py` already uses that configuration.
- **B works.** Something else was wrong, most likely the per-job temp directory.
  Still fixed, since the new runner uses a persistent workspace.
- **Nothing works.** Go to the troubleshooting section below. The script prints
  the same list.

Full results are saved to `cli-diagnostic-results.json`.

## Step 4: run the Hub

```powershell
streamlit run app.py
```

In the data sources row, **untick Page HTML**. That checkbox exists as a fallback
for when the plugin cannot fetch. With the CLI path working you want the plugin
doing the crawl, which is what you asked for.

---

## What changed and why

### A persistent workspace instead of a temp folder per job

`runner.py` previously created
`%TEMP%\rankuno-seo-hub\<timestamp>\<job>` for every run. Claude Code reads
project settings from the working directory root, so a brand new folder meant no
settings were ever loaded, every run started with zero accumulated trust, and
nothing you configured could take effect.

Jobs now run inside `%USERPROFILE%\.seo-hub-workspace`, which carries a
`.claude\settings.json` and persists between runs.

### Bash allowed as a bare tool name

Your screenshot showed the command the plugin actually issues:

```bash
cd "/c/Users/Admin/SEO HUB" && "$HOME/.claude/skills/seo/bin/claude-seo" run capture_screenshot.py --viewport mobile
```

A rule like `Bash(claude-seo:*)` cannot match that. The string begins with `cd`,
continues past an `&&`, and reaches the binary through a quoted absolute path
rather than PATH. Anthropic documents argument-level Bash rules as unreliable for
this exact reason and recommends not depending on them.

So `Bash` is allowed as a whole tool, and safety comes from two layers that do
work: deny rules, which apply in every permission mode and cannot be overridden,
and the PreToolUse hook, which inspects the complete command string including
everything after `&&`.

### The PreToolUse hook

Permission mode alone is unreliable for subagents, and `/seo audit` fans out to
up to fifteen of them. Hooks run before the permission system in every mode, so
this is the layer that holds.

Verified against the real command from your screenshot: allowed. Verified against
`cd /tmp && rm -rf /important`: refused, falls through to normal handling, which
in headless mode means denial.

---

## If the diagnostic finds nothing that works

**Check the plugin can fetch at all, outside Claude entirely.**

```powershell
& "$env:USERPROFILE\.claude\skills\seo\bin\claude-seo" run render_page.py https://example.com
```

If Chromium is missing, run `/seo setup` in interactive Claude Code.

**Check for a managed settings policy.** Managed settings can disable bypass mode
outright and their deny rules cannot be overridden. Look for
`managed-settings.json` under `C:\ProgramData\ClaudeCode\`.

**Compare the two paths directly.** Run the same prompt interactively and watch
which tool call differs:

```powershell
claude
/seo page https://lifesciences.danaher.com/us/en/library/spectrophotometry.html
```

Then check whether the headless run reached the same tool, using the stream JSON
in `cli-diagnostic-results.json` under `tools_used`. If the interactive run uses
Bash and the headless run never attempts it, the block is at the permission
layer. If headless attempts Bash and the command itself errors, the problem is
the plugin runtime, not permissions.

---

## Separate note on your repo

`client_secret.json` and `token.json` are sitting in the project root. Confirm
they are ignored before your next commit:

```powershell
git check-ignore -v client_secret.json token.json
```

Output for both means they are safely ignored. No output means they are tracked,
and anyone with repo access can read the Search Console and Analytics data for
every property you have connected.

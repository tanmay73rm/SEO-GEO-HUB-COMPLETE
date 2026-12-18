# SEO / GEO Hub integration

One Streamlit application, two dashboards behind a sidebar switch. The two
engine folders are referenced in place and never copied or edited.

```
D:\SEO-GEO-HUB-COMPLETE\
  claude-seo-main\        Claude SEO plugin v2.2.5      read only, untouched
  geo-seo-claude-main\    GEO SEO skill                 read only, untouched
  SEO-HUB-complete\       the application
```

## Run it

```powershell
cd "D:\SEO-GEO-HUB-COMPLETE\SEO-HUB-complete"
.venv\Scripts\activate
streamlit run app.py
```

Opens at http://localhost:8501. The sidebar shows:

```
SEO HUB
 ( ) claude-seo-hub
 ( ) geo-seo-hub
```

`claude-seo-hub` is the dashboard exactly as it was. `geo-seo-hub` is new.

## Files changed

| File | Change |
|---|---|
| `app.py` | Replaced with a router: page config, shared CSS, sidebar switch, dispatch. The page body that used to live here now lives in `claude_seo_hub.py`. |
| `runner.py` | Two optional keyword arguments added, `extra_dirs` and `env_module`, both defaulting to the previous behaviour exactly. The GEO Hub passes them; the Claude SEO Hub does not and runs unchanged. |

## Files created

| File | Purpose |
|---|---|
| `claude_seo_hub.py` | The former `app.py`, verbatim, with two mechanical edits: `st.set_page_config` moved to the router, and the body wrapped in `render()`. No logic, wording, control flow or ordering altered. |
| `geo_seo_hub.py` | The GEO dashboard. Steps 1 to 4 plus reports, in the same visual language. |
| `geo_commands.py` | Registry of the 17 real GEO commands, transcribed from `geo-seo-claude-main/geo/SKILL.md`. Each entry carries its sub-skill directory and its documented output filename. |
| `backend/geo_engine.py` | Bridge to the engine: locates and validates the folder, runs the GEO project's own scripts for pre-collection, builds the context files, combines analysis with the measured appendix. |
| `backend/geo_env.py` | GEO counterpart of `backend/cli_env.py`. Separate workspace and settings file so a GEO run and a Claude SEO run never collide. `backend/cli_env.py` is untouched. |
| `README-GEO-INTEGRATION.md` | This file. |

`requirements.txt` is unchanged. The four GEO scripts the Hub invokes import
only `requests` and `beautifulsoup4`, both already pinned.

## How the GEO Hub reaches the engine

The GEO project is a Claude Code skill, the same execution model as the Claude
SEO plugin, so the existing `runner.py` drives it. Two paths, chosen
automatically:

**Skill installed** (`~/.claude/skills/geo/SKILL.md` exists). The documented
slash command is sent as written, for example `/geo citability <url>`.

**Skill not installed.** The prompt points Claude Code at
`geo-seo-claude-main/geo/SKILL.md` and the matching sub-skill, and the folder is
mounted read-only into the run with `--add-dir`. Same engine, same instructions,
nothing copied. The sidebar says which path is in use, and Step 2 has an
expander showing the exact prompt before you run anything.

## Step 3, GEO data

Optional pre-collection using the GEO project's own scripts, not
reimplementations:

| Checkbox | Script | Invocation |
|---|---|---|
| Page and robots | `scripts/fetch_page.py` | `<url> full` |
| Citability | `scripts/citability_scorer.py` | `<url>` |
| llms.txt | `scripts/llmstxt_generator.py` | `<url> validate` |
| Brand mentions | `scripts/brand_scanner.py` | `<brand> <domain>` |

Results are written into the job directory as `geo-data-context.md` and
`geo-data.json` before the engine starts, so one command carries the analysis
plus everything already measured. The interpreter is the GEO installer's venv
when present, otherwise the one running Streamlit. Anything that fails is
listed as not collected rather than quietly dropped.

## Multiple URLs

One job per URL, run in sequence, each with its own job directory. The reports
step shows a combined document first, then each URL individually, all four with
Markdown, Word and PDF.

## Security

`backend/cli_env.py`, `hooks/auto_approve.py` and the plugin's own SSRF-safe
fetchers are untouched. `backend/geo_env.py` carries the same deny list and the
same PreToolUse hook. No user text is ever passed to a shell: URLs go in as
arguments to `claude -p` and to the GEO scripts through `subprocess.run` with a
list, never a shell string.

## Known behaviour worth naming

`/geo report-pdf` needs pandoc and headless Chrome on the machine, because that
is what the GEO skill shells out to. The Hub's own Download PDF button does not
need either. Use `/geo report-pdf` only when you want the branded cover page
from the GEO templates.

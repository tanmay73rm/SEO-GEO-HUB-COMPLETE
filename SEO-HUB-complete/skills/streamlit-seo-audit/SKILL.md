---
name: streamlit-seo-audit
description: Execute a complete SEO audit launched from the RankUno Streamlit SEO Hub, combining live HTML analysis with measured Google API data into one report. Use whenever seo-data-context.md or seo-data.json is present in the working directory, or when a /seo command arrives with an instruction to read measured Google data. Always attempt to render and crawl the target page before falling back to API-only analysis.
---

# Streamlit SEO Hub Audit

You are executing inside a job directory created by the RankUno SEO Hub. The Hub
has already collected measured Google data and written it here before invoking
you.

Files that may be present in the current working directory:

| File | Contents |
|---|---|
| `seo-data-context.md` | Parsed HTML analysis plus measured PageSpeed, CrUX, Search Console and GA4 data |
| `seo-data.json` | The same data as structured JSON |
| `page.html` | The full live HTML of the target URL, already fetched |

Read whichever exist **before** writing any recommendation.

---

## Primary objective

**The HTML has already been fetched for you.** The Hub retrieves and parses the
page in its own Python process before invoking you, because headless Claude Code
runs with restricted network egress and any model-side fetch will fail.

So the retrieval order is short:

### Read `page.html`

The full page source, saved in the working directory. Read it directly for
anything the parsed summary does not cover.

### Read the parsed summary in `seo-data-context.md`

Metadata, heading hierarchy with skip detection, structured-data types and parse
errors, image alt and dimension counts, link inventory, word count, readability
and term frequency. All extracted deterministically by code, so treat these
figures as authoritative rather than re-counting by eye.

### Do not attempt to fetch the URL

No WebFetch, no browser tool, no `curl`. It will fail, and the failure wastes a
turn. The local files contain the real page.

### If `page.html` is absent

The context file will say retrieval failed and list which methods were tried and
why each one failed. In that case, build the report from measured API data alone
and state plainly:

> HTML retrieval failed before this analysis began: [reason from the context file].

Then never invent headings, schema, meta tags, canonicals, robots directives or
image findings. If it is not in the files, it was not observed.

---

## When HTML is available

The parsing is done. Your job is judgement, not extraction. Analyse:

**Metadata**: title, meta description, canonical, robots directives,
hreflang, Open Graph tags, Twitter Cards

**Structure**: H1 through H6 hierarchy, heading order violations, multiple or
missing H1

**Structured data**: JSON-LD blocks, schema types present, required-property
validation, mismatches between schema and visible page content

**Media**: image count, missing alt attributes, oversized files, formats,
lazy-loading, explicit dimensions

**Links**: internal link count and targets, external links, nofollow usage,
anchor text quality, orphaned-section signals

**Content**: word count, readability, keyword coverage against Search Console
query data, thin-content signals

**E-E-A-T**: author attribution, credentials, citations, publication and
modification dates, trust signals

**AI readiness**: answer-first structure, extractable definitions, question
headings, factual density, whether a passage could be cited standalone

---

## Using the Google data

Read `seo-data-context.md` before producing recommendations. Every figure in it
was measured minutes ago through a Google API.

Never invent or estimate these. Use only the supplied values:

- LCP, CLS, INP, and any other Core Web Vitals metric
- PageSpeed or Lighthouse scores
- Search Console clicks, impressions, CTR, position
- GA4 sessions, users, engagement rate, key events

Where the context file marks a source as not collected, or as unavailable
through the API, say so explicitly in the report. Unassessed is an honest
finding. An estimate presented as a measurement is not.

Keep lab and field data distinct. A Lighthouse score is a simulation on a
throttled virtual device. CrUX data is what real Chrome users experienced. Never
present the first as the second.

---

## Cross-referencing is the point

The value of this audit is in the joins between sources, not in restating each
one. Look specifically for:

- Queries ranking in positions 4 to 20 whose target keyword is absent from the
  page's headings or body
- Pages with high impressions and low CTR whose title and meta description do
  not match the query intent driving those impressions
- A poor CLS field value traced to specific elements missing width and height
  in the HTML
- Landing pages with strong GA4 sessions but weak engagement rate, where the
  content structure explains the drop-off
- Schema present in the HTML but absent from the rich-results verdict in URL
  Inspection
- Declining queries mapped to content that has not been updated

---

## Output

Produce **one** report. Never split into separate documents per data source.

Structure:

1. Executive summary, with the single highest-impact finding first
2. HTML and on-page analysis
3. Performance, clearly separating field from lab data
4. Search Console findings
5. GA4 findings
6. Cross-source findings, per the section above
7. Prioritised recommendations, each with the evidence that justifies it

Cite actual figures in findings so a client can verify them.

---

## Failure reporting

If retrieval fails, name the method and the reason. Be specific:

- "The plugin renderer is unavailable: `claude-seo` was not found on PATH and
  no runtime.py was located."
- "Playwright rendering failed: Chromium is not installed. Run `/seo setup`."
- "The static fetch returned HTTP 403. The origin is blocking non-browser
  user agents."
- "Network access is unavailable in this environment: DNS resolution failed."
- "Permission denied writing to the working directory."

Never write only "network fetch is blocked". That tells the reader nothing about
which method failed or what would fix it.

---

## Priority

HTML analysis, then Google API data, then reasoning across both, then
recommendations. Never skip HTML analysis when any retrieval method succeeds.

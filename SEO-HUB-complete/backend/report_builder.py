"""
backend/report_builder.py

Turns the merged bundle into:

  1. seo-data-context.md   readable Markdown, what Claude actually reads
  2. seo-data.json         the structured object, for anything programmatic
  3. the final combined report, analysis on top and measured data underneath

One request, not three. The context file is written into the job directory
before Claude starts, and the prompt points at it, so a single /seo command
carries crawl analysis plus PageSpeed plus Search Console plus GA4.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pandas as pd

CONTEXT_FILENAME = "seo-data-context.md"
HTML_FILENAME = "page.html"
JSON_FILENAME = "seo-data.json"


# ---------------------------------------------------------------- formatting

def _table(df: Any, limit: int = 20, cols: list[str] | None = None) -> str:
    if df is None:
        return "_Not collected._\n"
    if isinstance(df, list):
        df = pd.DataFrame(df)
    if not isinstance(df, pd.DataFrame) or df.empty:
        return "_No rows._\n"
    d = df.head(limit).copy()
    if cols:
        d = d[[c for c in cols if c in d.columns]]
    for c in d.columns:
        if pd.api.types.is_datetime64_any_dtype(d[c]):
            d[c] = d[c].dt.strftime("%Y-%m-%d")
        elif pd.api.types.is_float_dtype(d[c]):
            d[c] = d[c].round(2)
    header = "| " + " | ".join(str(c) for c in d.columns) + " |"
    sep = "|" + "|".join("---" for _ in d.columns) + "|"
    rows = ["| " + " | ".join("" if pd.isna(v) else str(v) for v in rec) + " |"
            for rec in d.values]
    return "\n".join([header, sep, *rows]) + "\n"


def _pct(v) -> str:
    return "n/a" if v is None else f"{v:+.1f}%"


def _num(v, dp: int = 0) -> str:
    try:
        return f"{float(v):,.{dp}f}"
    except (TypeError, ValueError):
        return "n/a"


# ------------------------------------------------------------------ sections

def _html_section(d: dict | None) -> str:
    if d is None:
        return "## Page HTML\n\n_Not retrieved for this run._\n\n"
    out = ["## Page HTML, retrieved and parsed\n\n"]
    if not d.get("ok"):
        out.append("**Retrieval failed.** Attempts made:\n\n")
        for a in d.get("attempts", []):
            out.append(f"- {a['method']}: {a['outcome']}\n")
        out.append("\nDo not assert anything about headings, schema, meta tags, canonicals, "
                   "robots directives or images. None of it was observed.\n\n")
        return "".join(out)

    out.append(f"Retrieved via **{d['retrieval_method']}**, HTTP {d.get('status_code')}, "
               f"{d.get('content_bytes', 0):,} bytes in {d.get('fetch_ms')} ms. "
               f"The full HTML is saved alongside this file as `{HTML_FILENAME}` if you need "
               "to inspect anything not summarised below.\n\n")
    if d.get("redirect_chain"):
        out.append(f"Redirect chain ({len(d['redirect_chain'])} hop(s)): " +
                   " -> ".join(str(h["status"]) for h in d["redirect_chain"]) +
                   f" -> {d.get('final_url')}\n\n")

    m = d["metadata"]
    out.append("### Metadata\n\n| Field | Value | Length |\n|---|---|---|\n")
    out.append(f"| Title | {m['title'] or 'MISSING'} | {m['title_length']} |\n")
    out.append(f"| Meta description | {m['meta_description'] or 'MISSING'} | {m['meta_description_length']} |\n")
    out.append(f"| Canonical | {m['canonical'] or 'MISSING'} | self-referencing: {m['canonical_is_self']} |\n")
    out.append(f"| Robots | {m['robots'] or 'not set'} | |\n")
    out.append(f"| Lang | {m['lang'] or 'not set'} | |\n")
    out.append(f"| Viewport | {m['viewport'] or 'MISSING'} | |\n")
    if m.get("hreflang"):
        out.append(f"| Hreflang | {len(m['hreflang'])} alternate(s) | |\n")
    out.append("\n")

    og, tw = d["open_graph"], d["twitter"]
    out.append(f"Open Graph tags present: {sum(1 for v in og.values() if v)} of {len(og)}. "
               f"Twitter Card tags present: {sum(1 for v in tw.values() if v)} of {len(tw)}.\n\n")

    h = d["headings"]
    out.append("### Headings\n\n")
    out.append("| Level | Count |\n|---|---|\n")
    for k, v in h["counts"].items():
        out.append(f"| {k.upper()} | {v} |\n")
    out.append("\n")
    if h["missing_h1"]:
        out.append("**No H1 on the page.**\n\n")
    if h["multiple_h1"]:
        out.append(f"**Multiple H1 tags ({h['counts']['h1']}):** " +
                   "; ".join(h["h1"][:5]) + "\n\n")
    if h["hierarchy_skips"]:
        out.append("**Hierarchy skips:** " + "; ".join(h["hierarchy_skips"]) + "\n\n")
    if h["h1"]:
        out.append(f"H1: {h['h1'][0]}\n\n")
    if h["h2"]:
        out.append("H2s: " + " | ".join(h["h2"][:15]) + "\n\n")

    sd = d["structured_data"]
    out.append("### Structured data\n\n")
    out.append(f"{sd['jsonld_block_count']} JSON-LD block(s). "
               f"Types: {', '.join(sd['types']) if sd['types'] else 'none detected'}.\n\n")
    if sd["parse_errors"]:
        out.append("**Invalid JSON-LD:** " + "; ".join(sd["parse_errors"]) + "\n\n")

    im = d["images"]
    out.append("### Images\n\n")
    out.append(f"{im['total']} images. Missing alt: **{im['missing_alt']}**. "
               f"Empty alt: {im['empty_alt']}. Missing width/height: "
               f"**{im['missing_dimensions']}** (a direct CLS contributor). "
               f"Lazy-loaded: {im['lazy_loaded']}.\n\n")
    if im["samples"]:
        out.append(_table(im["samples"], 12, ["src", "alt", "has_alt", "has_dimensions", "loading"]))
        out.append("\n")

    ln = d["links"]
    out.append("### Links\n\n")
    out.append(f"Internal: {ln['internal_count']}. External: {ln['external_count']}. "
               f"Nofollow: {ln['nofollow_count']}.\n\n")
    if ln["internal_samples"]:
        out.append(_table(ln["internal_samples"], 20, ["url", "anchor", "rel"]))
        out.append("\n")

    c = d["content"]
    r = c.get("readability", {})
    out.append("### Content\n\n")
    out.append(f"Word count: **{c['word_count']:,}**. ")
    if r:
        out.append(f"Flesch Reading Ease {r['flesch_reading_ease']} ({r['interpretation']}), "
                   f"{r['avg_words_per_sentence']} words per sentence average.")
    out.append("\n\n")
    if c.get("top_terms"):
        out.append("Most frequent terms: " +
                   ", ".join(f"{t} ({n})" for t, n in c["top_terms"][:15]) + "\n\n")
        out.append("Compare these against the Search Console query data below. A query "
                   "ranking on page two whose terms do not appear here is a content gap.\n\n")

    rb_ = d.get("robots_txt", {})
    if rb_.get("found"):
        out.append("### robots.txt\n\n")
        out.append(f"Found at {rb_['url']}. Sitemaps declared: "
                   f"{len(rb_.get('sitemaps', []))}. ")
        if rb_.get("blocks_ai_crawlers"):
            out.append("**Contains rules targeting AI crawlers**, which affects AI search "
                       "visibility.")
        out.append("\n\n")

    out.append(f"Excerpt of visible text:\n\n> {c['text_excerpt'][:1200]}\n\n")
    return "".join(out)


def _psi_section(rep: dict | None) -> str:
    if rep is None:
        return "## PageSpeed and Core Web Vitals\n\n_Not selected for this run._\n\n"
    out = ["## PageSpeed and Core Web Vitals\n\n"]
    if not rep.get("ok"):
        return "".join(out) + f"**Not collected.** {rep.get('error')}\n\n" \
               "No performance claim should be made in the report.\n\n"

    for label in ("mobile", "desktop"):
        field = rep.get("field", {}).get(label)
        if not field:
            continue
        out.append(f"### Core Web Vitals field data, {label}\n\n")
        if field.get("ok") and field.get("metrics"):
            scope = "this exact URL" if field["scope"] == "url" else \
                    "the origin, because this URL has too little Chrome traffic for URL-level data"
            out.append(f"Source: Chrome UX Report, 28-day rolling p75, measured at {scope}. "
                       "These are real user measurements.\n\n")
            out.append("| Metric | p75 | Rating | Good | Poor |\n|---|---|---|---|---|\n")
            for name, m in field["metrics"].items():
                out.append(f"| {name} | {m['p75']}{m['unit']} | {m['rating']} | "
                           f"{m.get('good_pct', 'n/a')}% | {m.get('poor_pct', 'n/a')}% |\n")
            out.append(f"\n**Core Web Vitals assessment: {'PASS' if field.get('cwv_pass') else 'FAIL'}**\n\n")
        else:
            out.append(f"No field data. {field.get('error', '')}\n"
                       "Do not assert LCP, INP or CLS values for this form factor.\n\n")

    for label in ("mobile", "desktop"):
        lab = rep.get("lab", {}).get(label)
        if not lab or lab.get("error"):
            if lab:
                out.append(f"### Lighthouse, {label}\n\nFailed: {lab['error']}\n\n")
            continue
        out.append(f"### Lighthouse lab scores, {label}\n\n")
        out.append("Simulated on a throttled virtual device. Not user experience.\n\n")
        out.append("| Category | Score |\n|---|---|\n")
        for k, v in lab["scores"].items():
            out.append(f"| {k} | {v if v is not None else 'n/a'} |\n")
        if lab.get("lab_metrics"):
            out.append("\n| Lab metric | Value |\n|---|---|\n")
            for k, m in lab["lab_metrics"].items():
                out.append(f"| {k} | {m.get('display', '')} |\n")
        out.append(f"\nAudits passed: {lab.get('passed_count', 0)}  |  "
                   f"failed: {lab.get('failed_count', 0)}\n\n")
        if lab.get("opportunities"):
            out.append("**Opportunities, by estimated saving**\n\n")
            out.append(_table(lab["opportunities"], 12, ["audit", "savings_ms", "savings_bytes"]))
            out.append("\n")
        if lab.get("failed_audits"):
            out.append("**Failed audits**\n\n")
            out.append(_table(lab["failed_audits"], 20, ["audit", "score", "value"]))
            out.append("\n")
    return "".join(out)


def _gsc_section(d: dict | None) -> str:
    if d is None:
        return "## Search Console\n\n_Not selected for this run._\n\n"

    out = ["## Search Console\n\n"]

    if not d.get("ok"):
        return "".join(out) + "**Not collected or no rows returned.**\n\n"

    # URL Inspection must be defined before it is used.
    insp = d.get("inspection")

    if insp and insp.get("ok"):
        out.append("### URL Inspection, live from Google\n\n")
        out.append("| Field | Value |\n|---|---|\n")

        for k in (
            "verdict",
            "coverage_state",
            "indexing_state",
            "robots_txt_state",
            "page_fetch_state",
            "last_crawl",
            "crawled_as",
            "google_canonical",
            "user_canonical",
            "mobile_usability",
            "rich_results",
        ):
            if insp.get(k):
                out.append(
                    f"| {k.replace('_', ' ').title()} | {insp[k]} |\n"
                )

        if insp.get("canonical_mismatch"):
            out.append(
                "\n**Canonical mismatch:** Google has chosen a different "
                "canonical than the one declared on the page.\n"
            )

        out.append("\n")

    out.append("### Google Search Console API coverage\n\n")
    out.append(
        "The following Search Console data was collected through supported "
        "Google APIs for this run.\n\n"
    )

    if insp and insp.get("ok"):
        out.append(
            "URL Inspection provided URL-level indexing, crawl, robots.txt, "
            "canonical, last-crawl, and rich-results signals.\n\n"
        )

    unavailable = d.get("not_available_via_api", [])

    if unavailable:
        out.append(
            "The following Search Console aggregate reports are not exposed "
            "through the available Search Console API and therefore were not "
            "estimated:\n\n"
        )
        for item in unavailable:
            out.append(f"- {item}\n")
        out.append("\n")

    t, dl = d.get("totals", {}), d.get("delta_pct", {})
    if t:
        out.append("### Performance totals\n\n")
        out.append("| Metric | Current | vs prior period |\n|---|---|---|\n")
        out.append(f"| Total clicks | {_num(t.get('clicks'))} | {_pct(dl.get('clicks'))} |\n")
        out.append(f"| Total impressions | {_num(t.get('impressions'))} | {_pct(dl.get('impressions'))} |\n")
        out.append(f"| Average CTR | {t.get('ctr', 0)}% | {_pct(dl.get('ctr'))} |\n")
        out.append(f"| Average position | {t.get('position', 0)} | {_pct(dl.get('position'))} |\n\n")
        out.append(
            "Totals come from a dimensionless aggregate query, so they include "
            "anonymised low-volume traffic that the query rows below omit. Summing "
            "the query table will understate them, which is expected.\n\n"
        )

    for key, title, note in [
        ("quick_wins", "Striking distance queries, position 4 to 20",
         "Ranked by estimated click upside if moved into the top three."),
        ("rising_queries", "Rising queries", "Largest click gains against the prior period."),
        ("declining_queries", "Declining queries", "Largest click losses against the prior period."),
        ("queries", "Top queries", None),
        ("best_pages", "Best performing pages", None),
        ("worst_pages", "Underperforming pages",
         "High impressions, low clicks. These are the pages where ranking exists but the "
         "click is not being won."),
        ("search_appearance", "Search appearance", None),
        ("devices", "By device", None),
        ("countries", "By country", None),
        ("sitemaps", "Submitted sitemaps", None),
    ]:
        val = d.get(key)
        has = (isinstance(val, pd.DataFrame) and not val.empty) or (isinstance(val, list) and bool(val))
        if not has:
            continue
        out.append(f"### {title}\n\n")
        if note:
            out.append(note + "\n\n")
        out.append(_table(val, 25))
        out.append("\n")

    return "".join(out)


def _ga4_section(d: dict | None) -> str:
    if d is None:
        return "## GA4\n\n_Not selected for this run._\n\n"
    out = ["## GA4 organic traffic\n\n"]
    if not d.get("ok"):
        return "".join(out) + "**Not collected.**\n\n"

    ov = d.get("overview", {})
    out.append(f"Property `{d['property_id']}`  |  period {d['period']}  |  "
               f"prior period {ov.get('previous_period', 'n/a')}\n")
    out.append("Filtered to Organic Search. The window ends yesterday because GA4's "
               "current day is always partial.\n\n")

    cur, dl = ov.get("current", {}), ov.get("delta_pct", {})
    labels = [("sessions", "Sessions"), ("totalUsers", "Users"), ("newUsers", "New users"),
              ("screenPageViews", "Views"), ("engagedSessions", "Engaged sessions"),
              ("eventCount", "Event count"), ("keyEvents", "Key events / conversions")]
    out.append("### Acquisition and engagement\n\n")
    out.append("| Metric | Current | vs prior period |\n|---|---|---|\n")
    for k, label in labels:
        if k in cur:
            out.append(f"| {label} | {_num(cur[k])} | {_pct(dl.get(k))} |\n")
    if ov.get("returning_users") is not None:
        out.append(f"| Returning users | {_num(ov['returning_users'])} | derived |\n")
    if "engagementRate" in cur:
        out.append(f"| Engagement rate | {cur['engagementRate'] * 100:.1f}% | {_pct(dl.get('engagementRate'))} |\n")
    if "bounceRate" in cur:
        out.append(f"| Bounce rate | {cur['bounceRate'] * 100:.1f}% | {_pct(dl.get('bounceRate'))} |\n")
    if "averageSessionDuration" in cur:
        out.append(f"| Avg engagement time | {cur['averageSessionDuration']:.0f}s | "
                   f"{_pct(dl.get('averageSessionDuration'))} |\n")
    out.append("\n")

    if d.get("organic_share_pct") is not None:
        out.append(f"**Organic share of all sessions: {d['organic_share_pct']}%**\n\n")

    if d.get("has_ecommerce"):
        out.append("### Ecommerce\n\n")
        out.append(_table(d.get("ecommerce"), 1))
        out.append("\n")

    for key, title in [
        ("channels", "Traffic by channel (all channels)"),
        ("source_medium", "Source / medium"),
        ("campaigns", "Campaigns"),
        ("landing_pages", "Top organic landing pages"),
        ("top_pages", "Top pages by views"),
        ("events", "Events"),
        ("devices", "Device category"),
        ("browsers", "Browsers"),
        ("operating_systems", "Operating systems"),
        ("countries", "Countries"),
        ("cities", "Cities"),
    ]:
        val = d.get(key)
        has = (isinstance(val, pd.DataFrame) and not val.empty) or (isinstance(val, list) and val)
        if has:
            out.append(f"### {title}\n\n")
            out.append(_table(val, 25))
            out.append("\n")
    return "".join(out)


# --------------------------------------------------------------- public API

def build_context(bundle: dict) -> str:
    """Data only, zero interpretation. This is the file Claude reads."""
    rng = bundle["date_range"]
    parts = [
        f"# Measured data for {bundle['url']}\n\n",
        f"Collected {bundle['collected_at']} by RankUno SEO Hub.\n\n",
        f"**Date range:** {rng['preset']}, {rng['start_date']} to {rng['end_date']} "
        f"({rng['days']} days), applied to both Search Console and GA4.\n\n",
    ]
    if rng.get("notes"):
        parts.append("Range adjustments: " + " ".join(rng["notes"]) + "\n\n")

    parts.append(
        "**How to use this file.** Every figure below was pulled from a Google API minutes "
        "ago. Use these values rather than inferring your own. Cite the actual numbers in "
        "your findings so a client can verify them. Where a section says a source was not "
        "collected or not available, state that plainly in the report instead of "
        "substituting an estimate. Never present a Lighthouse lab score as a Core Web "
        "Vitals field value; the two are labelled separately below for that reason.\n\n---\n\n")

    parts.append(_html_section(bundle.get("html")))
    parts.append(_psi_section(bundle.get("pagespeed")))
    parts.append(_gsc_section(bundle.get("gsc")))
    parts.append(_ga4_section(bundle.get("ga4")))

    if bundle.get("errors"):
        parts.append("## Collection problems\n\n")
        parts += [f"- {e}\n" for e in bundle["errors"]]
        parts.append("\nTreat the corresponding areas as unassessed.\n\n")
    if bundle.get("cache_hits"):
        parts.append(f"_Served from cache: {', '.join(bundle['cache_hits'])}._\n")
    return "".join(parts)


def prompt_suffix(bundle: dict) -> str:
    """Appended to the slash command. One request, full context."""
    have = [label for label, key in (("the page HTML, already fetched and parsed", "html"),
                                     ("PageSpeed Insights and CrUX field data", "pagespeed"),
                                     ("Search Console search analytics", "gsc"),
                                     ("GA4 organic traffic", "ga4"))
            if bundle.get(key)]
    if not have:
        return ""
    rng = bundle["date_range"]
    return (
        f"\n\nUse the streamlit-seo-audit skill for this run.\n\n"
        f"First, read ./{CONTEXT_FILENAME} in this directory. It holds real measured data "
        f"collected minutes ago covering {', '.join(have)}, for {rng['start_date']} to "
        f"{rng['end_date']} ({rng['preset']}). The same data is in ./{JSON_FILENAME} as "
        "structured JSON if that is easier to parse.\n\n"
        "The page HTML has ALREADY been fetched for you and is saved in this directory as "
        f"./{HTML_FILENAME}, with a parsed summary inside the context file. Do NOT attempt to "
        "fetch the URL yourself; network access is restricted here and every attempt will "
        "fail. Read the local files instead. They contain the real page.\n\n"
        "Produce one combined report: HTML analysis, performance, Search Console, GA4, "
        "cross-source findings, then prioritised recommendations. Ground every finding in the "
        "measured numbers and cite the figures. Do not assert any Core Web Vitals value that "
        "is not in the context file, and keep field data distinct from Lighthouse lab scores. "
        "Where the file marks something as not collected or not available through the API, "
        "say so explicitly rather than estimating."
    )


def context_files(bundle: dict) -> dict[str, str]:
    """Both files, ready to drop into the job working directory."""
    from backend.collector import to_json_payload
    if not any(bundle.get(k) for k in ("html", "pagespeed", "gsc", "ga4")):
        return {}
    files = {
        CONTEXT_FILENAME: build_context(bundle),
        JSON_FILENAME: json.dumps(to_json_payload(bundle), indent=2, default=str),
    }
    html = bundle.get("html") or {}
    if html.get("ok") and html.get("raw_html"):
        # The full source, so Claude can inspect anything the summary omits
        # without needing network access it does not have.
        files[HTML_FILENAME] = html["raw_html"]
    return files


def combine(bundle: dict, analysis_md: str, url: str, command: str) -> str:
    """One document: analysis on top, verifiable measured data underneath."""
    used = [label for label, key in (("Live HTML", "html"), ("PageSpeed + CrUX", "pagespeed"),
                                     ("Search Console", "gsc"), ("GA4", "ga4"))
            if bundle.get(key)]
    rng = bundle["date_range"]
    parts = [
        f"# SEO Report: {url}\n\n",
        f"**Command:** `{command}`  \n",
        f"**Generated:** {datetime.now():%d %B %Y, %H:%M}  \n",
        f"**Data sources:** {', '.join(used) if used else 'Crawl analysis only'}  \n",
        f"**Date range:** {rng['preset']}, {rng['start_date']} to {rng['end_date']} "
        f"({rng['days']} days)  \n",
        "**Prepared by:** RankUno Interactive Technologies\n\n",
    ]
    if bundle.get("errors"):
        parts.append("> **Coverage note.** " + " ".join(bundle["errors"]) +
                     " Findings in those areas are unassessed rather than estimated.\n\n")
    parts.append("---\n\n## Analysis\n\n")
    parts.append(analysis_md.strip() + "\n\n")
    parts.append("---\n\n# Appendix: measured data\n\n")
    parts.append("Every figure below came directly from a Google API at generation time, so "
                 "the analysis above can be checked line by line.\n\n")
    parts.append(_html_section(bundle.get("html")))
    parts.append(_psi_section(bundle.get("pagespeed")))
    parts.append(_gsc_section(bundle.get("gsc")))
    parts.append(_ga4_section(bundle.get("ga4")))
    return "".join(parts)

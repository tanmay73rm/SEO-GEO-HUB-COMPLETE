"""
Command registry for Claude SEO v2.2.4.

Every entry mirrors a /seo sub-command exposed by the plugin. The Streamlit UI
reads this file to build its searchable dropdown, so adding a new command here
is the only change needed when the plugin ships one.

Fields
------
key         : stable id used in session state and filenames
label       : what the user sees in the dropdown
command     : the slash command stem, e.g. "/seo local"
takes_url   : True  -> the URL is appended to the command
              False -> the command runs once with a free-text argument
arg_hint    : placeholder shown when takes_url is False
group       : dropdown grouping prefix
extension   : True if it needs an optional MCP extension installed
minutes     : rough runtime estimate per URL, used for the progress copy
"""

COMMANDS = [
    # ---- Core audits -----------------------------------------------------
    dict(key="audit", label="Full site audit", command="/seo audit",
         takes_url=True, group="Core", extension=False, minutes=8,
         help="Crawls up to 500 pages, fans out up to 15 specialist agents, returns a health score."),
    dict(key="page", label="Single page analysis", command="/seo page",
         takes_url=True, group="Core", extension=False, minutes=2,
         help="Deep on-page review: meta, headings, content, schema, images, performance."),
    dict(key="technical", label="Technical SEO", command="/seo technical",
         takes_url=True, group="Core", extension=False, minutes=3,
         help="Crawlability, indexability, security, URLs, mobile, Core Web Vitals, JS rendering, IndexNow."),
    dict(key="content", label="Content quality and E-E-A-T", command="/seo content",
         takes_url=True, group="Core", extension=False, minutes=3,
         help="Experience, Expertise, Authoritativeness, Trustworthiness signals plus AI citation readiness."),
    dict(key="content-brief", label="Content brief", command="/seo content-brief",
         takes_url=True, group="Core", extension=False, minutes=4,
         help="Competitive brief: target keywords, outline, per-section word counts, internal links."),
    dict(key="schema", label="Schema markup", command="/seo schema",
         takes_url=True, group="Core", extension=False, minutes=2,
         help="Detect, validate and generate Schema.org JSON-LD."),
    dict(key="images", label="Image optimization", command="/seo images",
         takes_url=True, group="Core", extension=False, minutes=2,
         help="Alt text, file size, formats, responsive images, lazy loading, layout shift."),
    dict(key="sitemap", label="Sitemap analysis", command="/seo sitemap",
         takes_url=True, group="Core", extension=False, minutes=2,
         help="Validates XML sitemap format, URLs and structure."),
    dict(key="sitemap-generate", label="Sitemap generate", command="/seo sitemap generate",
         takes_url=True, group="Core", extension=False, minutes=2,
         help="Creates a new sitemap using industry templates."),

    # ---- AI search and experience ---------------------------------------
    dict(key="geo", label="GEO / AI search optimization", command="/seo geo",
         takes_url=True, group="AI search", extension=False, minutes=3,
         help="AI Overviews, ChatGPT, Perplexity: crawler access, citability scoring, brand mentions."),
    dict(key="sxo", label="SXO / Search Experience Optimization", command="/seo sxo",
         takes_url=True, group="AI search", extension=False, minutes=4,
         help="Reads SERPs backwards to find page-type mismatch and persona-level gaps."),
    dict(key="flow", label="FLOW framework prompts", command="/seo flow",
         takes_url=True, group="AI search", extension=False, minutes=2,
         help="Find, Leverage, Optimize, Win. Stage-specific evidence-led prompts."),

    # ---- Local ----------------------------------------------------------
    dict(key="local", label="Local SEO", command="/seo local",
         takes_url=True, group="Local", extension=False, minutes=4,
         help="Google Business Profile signals, NAP consistency, citations, reviews, local schema."),
    dict(key="maps", label="Maps intelligence", command="/seo maps",
         takes_url=True, group="Local", extension=False, minutes=5,
         help="Geo-grid rank tracking, GBP audit, review intelligence, competitor radius mapping."),

    # ---- Commerce and international -------------------------------------
    dict(key="ecommerce", label="E-commerce SEO", command="/seo ecommerce",
         takes_url=True, group="Commerce", extension=False, minutes=4,
         help="Product schema, Google Shopping visibility, marketplace and pricing gaps."),
    dict(key="hreflang", label="Hreflang / international", command="/seo hreflang",
         takes_url=True, group="Commerce", extension=False, minutes=2,
         help="Validates language and region codes, detects common hreflang mistakes."),
    dict(key="programmatic", label="Programmatic SEO", command="/seo programmatic",
         takes_url=True, group="Commerce", extension=False, minutes=3,
         help="Template engines, URL patterns, thin content safeguards, index bloat prevention."),
    dict(key="competitor-pages", label="Competitor comparison pages", command="/seo competitor-pages",
         takes_url=True, group="Commerce", extension=False, minutes=3,
         help="X vs Y layouts, alternatives pages, feature matrices, conversion structure."),

    # ---- Data and monitoring --------------------------------------------
    dict(key="backlinks", label="Backlink profile", command="/seo backlinks",
         takes_url=True, group="Data", extension=False, minutes=4,
         help="Referring domains, anchor text, toxic links, competitor gap. Moz, Bing, Common Crawl."),
    dict(key="drift-baseline", label="Drift: capture baseline", command="/seo drift baseline",
         takes_url=True, group="Data", extension=False, minutes=1,
         help="Snapshots SEO-critical elements into the local SQLite store."),
    dict(key="drift-compare", label="Drift: compare against baseline", command="/seo drift compare",
         takes_url=True, group="Data", extension=False, minutes=1,
         help="Diffs the live page against the stored snapshot and flags regressions."),
    dict(key="drift-history", label="Drift: history", command="/seo drift history",
         takes_url=True, group="Data", extension=False, minutes=1,
         help="Timeline of recorded changes for the URL."),
    dict(key="google", label="Google APIs (GSC, PSI, CrUX, GA4)", command="/seo google",
         takes_url=True, group="Data", extension=False, minutes=3,
         help="Requires /seo google setup and Google credentials."),
    dict(key="cluster", label="Semantic keyword clustering", command="/seo cluster",
         takes_url=False, arg_hint="seed keyword, e.g. flood insurance",
         group="Data", extension=False, minutes=6,
         help="Groups keywords by real SERP overlap and designs hub-and-spoke architecture."),
    dict(key="plan", label="Strategic SEO plan", command="/seo plan",
         takes_url=False, arg_hint="saas | local | ecommerce | publisher | agency",
         group="Data", extension=False, minutes=5,
         help="Industry template, competitive analysis, content strategy, roadmap."),

    # ---- Extensions ------------------------------------------------------
    dict(key="dataforseo", label="DataForSEO live data", command="/seo dataforseo",
         takes_url=True, group="Extensions", extension=True, minutes=3,
         help="Needs the DataForSEO extension and account."),
    dict(key="ahrefs", label="Ahrefs", command="/seo ahrefs",
         takes_url=True, group="Extensions", extension=True, minutes=3,
         help="Needs the Ahrefs extension and an Ahrefs MCP connection."),
    dict(key="seranking", label="SE Ranking AI share of voice", command="/seo seranking",
         takes_url=True, group="Extensions", extension=True, minutes=3,
         help="AI visibility across ChatGPT, Gemini, Perplexity, AI Overviews, AI Mode."),
    dict(key="profound", label="Profound LLM citation tracking", command="/seo profound",
         takes_url=True, group="Extensions", extension=True, minutes=3,
         help="Time-series citation tracking. Needs the Profound extension."),
    dict(key="firecrawl", label="Firecrawl site crawl", command="/seo firecrawl",
         takes_url=True, group="Extensions", extension=True, minutes=6,
         help="Full-site crawling. Needs the Firecrawl extension."),
    dict(key="bing", label="Bing Webmaster + IndexNow", command="/seo bing",
         takes_url=True, group="Extensions", extension=True, minutes=2,
         help="Bing Webmaster Tools data and IndexNow URL submission."),
    dict(key="unlighthouse", label="Unlighthouse multi-page Lighthouse", command="/seo unlighthouse",
         takes_url=True, group="Extensions", extension=True, minutes=8,
         help="Runs locally. Needs Node and the Unlighthouse extension."),
    dict(key="image-gen", label="AI image generation", command="/seo image-gen",
         takes_url=False, arg_hint="use-case and description, e.g. og-image for the pricing page",
         group="Extensions", extension=True, minutes=3,
         help="Needs the banana extension and a Gemini key."),

    # ---- Maintenance -----------------------------------------------------
    dict(key="doctor", label="Doctor (read-only runtime check)", command="/seo doctor",
         takes_url=False, arg_hint="no argument needed",
         group="Maintenance", extension=False, minutes=1,
         help="Checks the managed Python runtime and Chromium without changing anything."),
    dict(key="setup", label="Setup (provision runtime)", command="/seo setup",
         takes_url=False, arg_hint="no argument needed",
         group="Maintenance", extension=False, minutes=4,
         help="One-time creation of the isolated virtual environment and Chromium."),
]

BY_KEY = {c["key"]: c for c in COMMANDS}


def display_name(cmd: dict) -> str:
    """Palette-style label: '/seo local  -  Local SEO'."""
    flag = "  [ext]" if cmd.get("extension") else ""
    return f"{cmd['command']}  -  {cmd['label']}{flag}"


def options(include_extensions: bool = True, include_maintenance: bool = True):
    out = []
    for c in COMMANDS:
        if not include_extensions and c.get("extension"):
            continue
        if not include_maintenance and c["group"] == "Maintenance":
            continue
        out.append(c)
    return out


def to_hyphen(command: str) -> str:
    """
    '/seo local'            -> '/seo-local'
    '/seo sitemap generate' -> '/seo-sitemap generate'
    '/seo drift baseline'   -> '/seo-drift baseline'
    '/seo'                  -> '/seo'

    Some installs register the sub-commands hyphenated (visible in the Claude
    Code slash palette as /seo-cluster, /seo-plan, /seo-drift). Only the first
    sub-token folds into the command name; anything after it stays an argument.
    """
    parts = command.strip().split()
    if len(parts) < 2:
        return command.strip()
    stem = f"{parts[0]}-{parts[1]}"
    rest = parts[2:]
    return " ".join([stem, *rest])


def build_prompt(cmd: dict, argument: str, style: str = "space") -> str:
    """
    Assemble the exact slash command string sent to Claude Code.

    style="space"  -> /seo local https://example.com
    style="hyphen" -> /seo-local https://example.com
    """
    command = cmd["command"]
    if style == "hyphen":
        command = to_hyphen(command)
    argument = (argument or "").strip()
    if not argument:
        return command
    return f"{command} {argument}"
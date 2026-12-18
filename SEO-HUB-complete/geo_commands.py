"""
geo_commands.py

Command registry for the GEO SEO Hub.

Every entry below is transcribed from the real command table in
geo-seo-claude-main/geo/SKILL.md and geo-seo-claude-main/README.md. Nothing is
invented. The `skill` and `output` columns come from the same file, so the
runner knows which sub-skill directory backs the command and which filename the
engine is documented to write.

Fields
------
key         : stable id used in session state and filenames
label       : human-readable description shown in the dropdown
command     : the slash command stem, e.g. "/geo citability"
skill       : sub-skill directory inside geo-seo-claude-main, or "" for the
              orchestrator itself
output      : the file the engine is documented to write
takes_url   : True  -> the URL is appended to the command, one job per URL
              False -> runs once with a free-text argument (or no argument)
arg_hint    : placeholder shown when takes_url is False
group       : dropdown grouping prefix
minutes     : rough runtime estimate per URL, used for the progress copy
"""

from __future__ import annotations

COMMANDS = [
    # ---- Core GEO ---------------------------------------------------------
    dict(key="audit", command="/geo audit", label="Full GEO audit",
         skill="geo-audit", output="GEO-AUDIT-REPORT.md",
         takes_url=True, group="Core", minutes=8,
         help="Full GEO plus SEO audit. Detects business type, crawls key pages, "
              "fans out five subagents, returns a composite GEO Score out of 100."),
    dict(key="quick", command="/geo quick", label="60-second visibility snapshot",
         skill="geo-audit", output="",
         takes_url=True, group="Core", minutes=2,
         help="Fast GEO visibility snapshot. Inline summary, no report file."),
    dict(key="page", command="/geo page", label="Single page GEO analysis",
         skill="geo-audit", output="GEO-PAGE-ANALYSIS.md",
         takes_url=True, group="Core", minutes=3,
         help="Deep single-page GEO analysis rather than a whole-site crawl."),

    # ---- AI visibility ----------------------------------------------------
    dict(key="citability", command="/geo citability", label="AI citation readiness score",
         skill="geo-citability", output="GEO-CITABILITY-SCORE.md",
         takes_url=True, group="AI visibility", minutes=3,
         help="Passage-level scoring: answer block quality, self-containment, "
              "structure, statistical density. Optimal passages run 134 to 167 words."),
    dict(key="crawlers", command="/geo crawlers", label="AI crawler access check",
         skill="geo-crawlers", output="GEO-CRAWLER-ACCESS.md",
         takes_url=True, group="AI visibility", minutes=2,
         help="robots.txt analysis for GPTBot, ClaudeBot, PerplexityBot, "
              "Googlebot and Bingbot."),
    dict(key="llmstxt", command="/geo llmstxt", label="llms.txt analyse or generate",
         skill="geo-llmstxt", output="llms.txt",
         takes_url=True, group="AI visibility", minutes=2,
         help="Validates an existing llms.txt or generates a deployable one from "
              "the sitemap and internal link structure."),
    dict(key="brands", command="/geo brands", label="Brand mention scan",
         skill="geo-brand-mentions", output="GEO-BRAND-MENTIONS.md",
         takes_url=True, group="AI visibility", minutes=4,
         help="Brand presence across the platforms AI engines cite: YouTube, "
              "Reddit, Wikipedia, LinkedIn and review sites."),
    dict(key="platforms", command="/geo platforms", label="Platform-specific optimization",
         skill="geo-platform-optimizer", output="GEO-PLATFORM-OPTIMIZATION.md",
         takes_url=True, group="AI visibility", minutes=4,
         help="Readiness per engine: Google AI Overviews, ChatGPT, Perplexity."),

    # ---- Foundations ------------------------------------------------------
    dict(key="schema", command="/geo schema", label="Structured data analysis",
         skill="geo-schema", output="GEO-SCHEMA-REPORT.md",
         takes_url=True, group="Foundations", minutes=3,
         help="Detects, validates and generates JSON-LD for AI discoverability."),
    dict(key="technical", command="/geo technical", label="Technical SEO audit",
         skill="geo-technical", output="GEO-TECHNICAL-AUDIT.md",
         takes_url=True, group="Foundations", minutes=4,
         help="Crawlability, indexability, Core Web Vitals, mobile, security."),
    dict(key="content", command="/geo content", label="Content quality and E-E-A-T",
         skill="geo-content", output="GEO-CONTENT-ANALYSIS.md",
         takes_url=True, group="Foundations", minutes=4,
         help="Experience, expertise, authoritativeness, trust, readability and "
              "AI-written content signals."),

    # ---- Deliverables -----------------------------------------------------
    dict(key="report", command="/geo report", label="Client-ready GEO report",
         skill="geo-report", output="GEO-CLIENT-REPORT.md",
         takes_url=True, group="Deliverables", minutes=6,
         help="Presentation-ready client deliverable built from the audit findings."),
    dict(key="report-pdf", command="/geo report-pdf", label="Styled PDF from an existing audit",
         skill="geo-report-pdf", output="GEO-REPORT.pdf",
         takes_url=False, group="Deliverables", minutes=3,
         arg_hint="leave blank, or pass the domain used in the audit",
         help="Converts an existing GEO-AUDIT-REPORT.md into a styled PDF. Needs "
              "pandoc and headless Chrome on the machine. The Hub's own PDF export "
              "does not need either, so use this only when you want the branded "
              "cover page from the GEO templates."),

    # ---- Pipeline ---------------------------------------------------------
    dict(key="prospect", command="/geo prospect", label="CRM-lite prospect pipeline",
         skill="geo-prospect", output="~/.geo-prospects/prospects.json",
         takes_url=False, group="Pipeline", minutes=2,
         arg_hint="for example: list, add acme.com, stage acme.com proposal",
         help="Manages prospects through the sales pipeline. Writes to "
              "~/.geo-prospects/prospects.json."),
    dict(key="proposal", command="/geo proposal", label="Auto-generate client proposal",
         skill="geo-proposal", output="proposal markdown",
         takes_url=False, group="Pipeline", minutes=4,
         arg_hint="domain, for example: acme.com",
         help="Builds a client proposal from stored audit data for one domain."),
    dict(key="compare", command="/geo compare", label="Monthly delta report",
         skill="geo-compare", output="monthly report markdown",
         takes_url=False, group="Pipeline", minutes=4,
         arg_hint="domain, for example: acme.com",
         help="Month-on-month score movement for a domain already audited."),

    # ---- Maintenance ------------------------------------------------------
    dict(key="update", command="/geo update", label="Pull upstream skill updates",
         skill="geo-update", output="",
         takes_url=False, group="Maintenance", minutes=2,
         arg_hint="no argument needed",
         help="Pulls the latest GEO skill files from the upstream repository."),
]

BY_KEY = {c["key"]: c for c in COMMANDS}

MAINTENANCE_KEYS = {"update"}
PIPELINE_KEYS = {"prospect", "proposal", "compare", "report-pdf"}


def options(include_pipeline: bool = True, include_maintenance: bool = False) -> list[dict]:
    """The command list for the dropdown, filtered by the sidebar toggles."""
    out = []
    for c in COMMANDS:
        if c["key"] in MAINTENANCE_KEYS and not include_maintenance:
            continue
        if c["key"] in PIPELINE_KEYS and not include_pipeline:
            continue
        out.append(c)
    return out


def display_name(cmd: dict) -> str:
    """What the dropdown shows: the slash command, then the description."""
    return f"{cmd['command']}  -  {cmd['label']}"


def build_prompt(cmd: dict, argument: str, skill_installed: bool, geo_root: str) -> str:
    """
    The exact text sent to Claude Code.

    Two shapes, depending on where the engine lives:

    installed   The skill sits at ~/.claude/skills/geo, so the documented slash
                command works as written in the GEO README.
    referenced  The skill is not installed, so we point Claude Code at the
                geo-seo-claude-main folder and let it read SKILL.md and route
                itself. Same engine, same instructions, no copy made.
    """
    arg = (argument or "").strip()
    slash = f"{cmd['command']} {arg}".strip()

    if skill_installed:
        return slash

    wanted = f"Write the report to {cmd['output']} in the current directory.\n" \
        if cmd["output"] and not cmd["output"].startswith("~") else ""

    sub = f"{geo_root}/skills/{cmd['skill']}/SKILL.md" if cmd["skill"] else ""
    sub_line = f"Then read the sub-skill at {sub} and follow it.\n" if sub else ""

    return (
        f"Read the GEO skill at {geo_root}/geo/SKILL.md and follow its routing "
        f"for the command `{slash}`.\n"
        f"{sub_line}"
        f"Helper scripts live at {geo_root}/scripts/ and the sub-agent definitions "
        f"at {geo_root}/agents/. Use them as the skill instructs.\n"
        f"Do not modify anything inside {geo_root}. Read only.\n"
        f"{wanted}"
        f"Target: {arg}\n"
    )

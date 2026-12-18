"""
backend/geo_engine.py

Bridge between the Streamlit UI and the real GEO engine in
geo-seo-claude-main.

Nothing here reimplements GEO analysis. The engine is a Claude Code skill, so
it is executed the same way the Claude SEO Hub executes its plugin: a headless
`claude -p` run, driven by the existing runner.py. The only GEO-specific parts
are locating the folder, deciding whether the skill is installed or has to be
referenced in place, and running the GEO project's own Python scripts for the
optional pre-collection step.

The source folder is never copied and never written to. It is mounted read-only
into the run with --add-dir.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

# The four scripts geo-seo-claude-main ships, with the CLI signatures taken
# from each file's __main__ block. Nothing else is invoked.
SCRIPTS = {
    "page": ("fetch_page.py", "Page, robots.txt, llms.txt and sitemap"),
    "citability": ("citability_scorer.py", "Passage-level citability scoring"),
    "llmstxt": ("llmstxt_generator.py", "llms.txt validation"),
    "brands": ("brand_scanner.py", "Brand mentions across AI-cited platforms"),
}

CONTEXT_FILENAME = "geo-data-context.md"
JSON_FILENAME = "geo-data.json"


class GeoEngineError(Exception):
    """Anything the UI should show as a plain message rather than a traceback."""


# ------------------------------------------------------------------ locating

def default_root() -> Path:
    """
    geo-seo-claude-main as a sibling of this application folder, which is the
    layout of SEO-GEO-HUB-COMPLETE. Overridable with GEO_SEO_ROOT.
    """
    env = os.environ.get("GEO_SEO_ROOT")
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parent.parent.parent / "geo-seo-claude-main"


def inspect_root(root: Path) -> dict:
    """
    Check the folder really is the GEO project. Returns a status dict rather
    than raising, so the sidebar can show what is missing.
    """
    root = Path(root).expanduser()
    skill = root / "geo" / "SKILL.md"
    info = {
        "root": str(root),
        "exists": root.is_dir(),
        "skill_md": skill.is_file(),
        "skills_dir": (root / "skills").is_dir(),
        "agents_dir": (root / "agents").is_dir(),
        "scripts_dir": (root / "scripts").is_dir(),
        "sub_skills": [],
        "problems": [],
    }
    if not info["exists"]:
        info["problems"].append(f"Folder not found: {root}")
        return info
    if not info["skill_md"]:
        info["problems"].append("geo/SKILL.md is missing, so this is not the GEO project.")
    if info["skills_dir"]:
        info["sub_skills"] = sorted(p.name for p in (root / "skills").iterdir() if p.is_dir())
    else:
        info["problems"].append("skills/ folder is missing.")
    if not info["agents_dir"]:
        info["problems"].append("agents/ folder is missing.")
    if not info["scripts_dir"]:
        info["problems"].append("scripts/ folder is missing; pre-collection will be unavailable.")
    return info


def installed_skill_dir() -> Path | None:
    """~/.claude/skills/geo, if the GEO installer has been run on this machine."""
    p = Path.home() / ".claude" / "skills" / "geo"
    return p if (p / "SKILL.md").is_file() else None


def geo_python(root: Path) -> str:
    """
    Interpreter for the GEO project's own scripts. Prefer the isolated venv the
    GEO installer creates, then a venv beside the source folder, then whatever
    is running Streamlit.
    """
    candidates = []
    inst = Path.home() / ".claude" / "skills" / "geo" / ".venv"
    for base in (inst, Path(root) / ".venv"):
        candidates += [base / "bin" / "python3", base / "bin" / "python",
                       base / "Scripts" / "python.exe"]
    for c in candidates:
        if c.is_file():
            return str(c)
    return sys.executable or shutil.which("python3") or "python"


# ---------------------------------------------------------------- validation

def valid_url(value: str) -> bool:
    try:
        parsed = urlparse((value or "").strip())
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def split_targets(values: list[str]) -> tuple[list[str], list[str]]:
    """Returns (valid, skipped), order preserved, duplicates removed."""
    seen: set[str] = set()
    good: list[str] = []
    bad: list[str] = []
    for v in values:
        v = (v or "").strip()
        if not v:
            continue
        if not valid_url(v):
            bad.append(v)
            continue
        if v.lower() in seen:
            continue
        seen.add(v.lower())
        good.append(v)
    return good, bad


def brand_from_url(url: str) -> str:
    host = (urlparse(url).netloc or url).lower().replace("www.", "")
    return host.split(".")[0].replace("-", " ").title() if host else url


# -------------------------------------------------------------- pre-collect

def _run_script(py: str, script: Path, args: list[str], timeout_s: int) -> dict:
    """
    Run one GEO script and parse its JSON. Every failure mode returns a dict
    with an `error` key; nothing raises and no traceback reaches the UI.
    """
    if not script.is_file():
        return {"error": f"{script.name} not found in the GEO project."}
    try:
        proc = subprocess.run(
            [py, str(script), *args],
            capture_output=True, text=True, timeout=timeout_s,
            encoding="utf-8", errors="replace",
            cwd=str(script.parent),
        )
    except FileNotFoundError:
        return {"error": f"Python interpreter not usable: {py}"}
    except subprocess.TimeoutExpired:
        return {"error": f"{script.name} timed out after {timeout_s}s."}
    except OSError as exc:
        return {"error": f"{script.name} could not start: {exc}"}

    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()

    if out.startswith("ERROR:"):
        return {"error": out.splitlines()[0]}
    if not out:
        return {"error": err.splitlines()[-1] if err else f"{script.name} returned nothing."}
    try:
        return {"data": json.loads(out)}
    except json.JSONDecodeError:
        first = out.splitlines()[0][:200]
        return {"error": f"{script.name} did not return JSON. First line: {first}"}


def precollect(url: str, wanted: dict[str, bool], root: Path,
               timeout_s: int = 120, on_step=None) -> dict:
    """
    Run the selected GEO scripts for one URL. A failure in one never stops the
    others; what failed is recorded so the report can say "unassessed" instead
    of presenting a partial picture as complete.
    """
    root = Path(root)
    scripts_dir = root / "scripts"
    py = geo_python(root)

    bundle: dict = {"url": url, "requested": dict(wanted), "errors": [], "data": {}}

    def note(msg: str):
        if on_step:
            on_step(msg)

    if not scripts_dir.is_dir():
        bundle["errors"].append("scripts/ folder missing; skipped pre-collection.")
        return bundle

    plan: list[tuple[str, list[str]]] = []
    if wanted.get("page"):
        plan.append(("page", [url, "full"]))
    if wanted.get("citability"):
        plan.append(("citability", [url]))
    if wanted.get("llmstxt"):
        plan.append(("llmstxt", [url, "validate"]))
    if wanted.get("brands"):
        plan.append(("brands", [brand_from_url(url), urlparse(url).netloc]))

    for key, args in plan:
        filename, label = SCRIPTS[key]
        note(f"{label}...")
        res = _run_script(py, scripts_dir / filename, args, timeout_s)
        if "error" in res:
            bundle["errors"].append(f"{filename}: {res['error']}")
        else:
            bundle["data"][key] = res["data"]

    return bundle


# ------------------------------------------------------------ context files

def _fmt(value, depth: int = 0, limit: int = 60) -> str:
    """Compact readable rendering of the JSON the scripts return."""
    pad = "  " * depth
    if isinstance(value, dict):
        rows = []
        for k, v in list(value.items())[:limit]:
            if isinstance(v, (dict, list)):
                rows.append(f"{pad}- **{k}**:\n{_fmt(v, depth + 1, limit)}")
            else:
                rows.append(f"{pad}- **{k}**: {v}")
        return "\n".join(rows)
    if isinstance(value, list):
        rows = []
        for item in value[:limit]:
            if isinstance(item, (dict, list)):
                rows.append(f"{pad}-\n{_fmt(item, depth + 1, limit)}")
            else:
                rows.append(f"{pad}- {item}")
        if len(value) > limit:
            rows.append(f"{pad}- ... {len(value) - limit} more")
        return "\n".join(rows)
    return f"{pad}{value}"


def context_files(bundle: dict) -> dict[str, str]:
    """
    Files written into the job directory before Claude starts, so one request
    carries the command plus everything the GEO scripts already measured.
    """
    if not bundle or not bundle.get("data"):
        return {}

    parts = [
        "# GEO measured data",
        "",
        f"URL: {bundle.get('url', '')}",
        "",
        "Collected by the geo-seo-claude-main scripts before this run. These "
        "figures are extracted deterministically by code, so treat them as "
        "authoritative rather than re-deriving them.",
        "",
    ]
    titles = {
        "page": "Page, robots.txt, llms.txt and sitemap (fetch_page.py)",
        "citability": "Citability scoring (citability_scorer.py)",
        "llmstxt": "llms.txt validation (llmstxt_generator.py)",
        "brands": "Brand mentions (brand_scanner.py)",
    }
    for key, data in bundle["data"].items():
        parts += [f"## {titles.get(key, key)}", "", _fmt(data), ""]

    if bundle.get("errors"):
        parts += ["## Not collected", ""]
        parts += [f"- {e}" for e in bundle["errors"]]
        parts += ["", "Mark anything above as unassessed rather than guessing.", ""]

    return {
        CONTEXT_FILENAME: "\n".join(parts),
        JSON_FILENAME: json.dumps(bundle, indent=2, default=str),
    }


def prompt_suffix(bundle: dict) -> str:
    if not bundle or not bundle.get("data"):
        return ""
    return (
        f"\n\nBefore analysing, read {CONTEXT_FILENAME} in the current directory. "
        f"It holds measured data already collected by the GEO project's own "
        f"scripts ({', '.join(bundle['data'])}). Use those figures rather than "
        f"re-fetching them, and cite them in the report."
    )


def combine(bundle: dict, analysis: str, url: str, command: str) -> str:
    """Analysis on top, the measured appendix underneath, one document."""
    if not bundle or not bundle.get("data"):
        return analysis
    files = context_files(bundle)
    appendix = files.get(CONTEXT_FILENAME, "")
    return (
        f"{analysis.strip()}\n\n"
        f"---\n\n"
        f"# Appendix: measured data\n\n"
        f"Command: `{command}`  \nURL: {url}\n\n"
        f"{appendix}"
    )

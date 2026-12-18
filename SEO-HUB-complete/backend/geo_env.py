"""
backend/geo_env.py

Execution environment for GEO Hub runs.

This is the GEO counterpart of backend/cli_env.py and exists so the Claude SEO
Hub's environment file stays exactly as it was. The reasoning is identical and
documented there: a stable pre-trusted working directory, explicit allow rules
because subagents do not reliably inherit bypassPermissions, and a PreToolUse
hook, which is the layer that actually holds.

Two GEO-specific differences:

  * a separate workspace, so a GEO run and a Claude SEO run never share a
    settings file or step on each other's job directories;
  * WebFetch allowed against the platforms the brand-mention scan reads
    (YouTube, Reddit, Wikipedia, LinkedIn), because geo-brand-mentions cannot
    do its job without them.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlparse

WORKSPACE = Path(os.environ.get(
    "GEO_HUB_WORKSPACE", Path.home() / ".geo-hub-workspace"))

# Same reasoning as cli_env.BASE_ALLOW: Bash is allowed as a bare tool name
# because the engine issues compound commands that prefix rules cannot match.
# Safety comes from the deny list, which wins in every permission mode, and
# from the PreToolUse hook, which sees the whole command string.
BASE_ALLOW = [
    "Bash",
    "Read", "Glob", "Grep", "Write", "Edit", "NotebookEdit",
    "WebSearch", "TodoWrite", "Task", "Skill", "SlashCommand",
    "BashOutput", "KillShell",
]

BASE_DENY = [
    "Bash(rm -rf:*)", "Bash(sudo:*)", "Bash(su:*)",
    "Bash(git push:*)", "Bash(git reset --hard:*)",
    "Bash(shutdown:*)", "Bash(reboot:*)", "Bash(mkfs:*)",
    "Bash(npm publish:*)",
]

# Platforms the GEO skills are documented to read.
GEO_FIXED_DOMAINS = {
    "www.youtube.com", "youtube.com",
    "www.reddit.com", "reddit.com", "old.reddit.com",
    "en.wikipedia.org", "wikipedia.org",
    "www.linkedin.com", "linkedin.com",
    "schema.org", "validator.schema.org",
    "www.googleapis.com",
    "chromeuxreport.googleapis.com",
    "developers.google.com",
}


def target_domains(url: str) -> list[str]:
    """
    Domains to allow WebFetch against. WebFetch(domain:*) is accepted but
    ignored, so every host is written in explicitly for each run.
    """
    domains = set(GEO_FIXED_DOMAINS)
    host = (urlparse(url).netloc or "").lower()
    if host:
        bare = host.replace("www.", "")
        domains.update({host, bare, f"www.{bare}"})
    return sorted(d for d in domains if d)


def build_settings(url: str, hook_script: Path | None = None) -> dict:
    settings: dict = {
        "permissions": {
            "defaultMode": "bypassPermissions",
            "allow": BASE_ALLOW + [f"WebFetch(domain:{d})" for d in target_domains(url)],
            "deny": BASE_DENY,
        }
    }
    if hook_script and hook_script.is_file():
        command = f'python "{hook_script.as_posix()}"'
        settings["hooks"] = {
            "PreToolUse": [
                {"matcher": "*", "hooks": [{"type": "command", "command": command}]}
            ]
        }
    return settings


def prepare(url: str, job_name: str, project_root: Path | None = None) -> dict:
    """
    Same signature and return shape as cli_env.prepare, so runner.run_command
    can take either one.
    """
    WORKSPACE.mkdir(parents=True, exist_ok=True)

    claude_dir = WORKSPACE / ".claude"
    claude_dir.mkdir(exist_ok=True)

    root = project_root or Path(__file__).resolve().parent.parent
    hook_script = root / "hooks" / "auto_approve.py"

    settings_path = claude_dir / "settings.json"
    settings_path.write_text(
        json.dumps(build_settings(url, hook_script), indent=2), encoding="utf-8")

    trust = claude_dir / ".trusted"
    if not trust.exists():
        trust.write_text("GEO Hub workspace\n", encoding="utf-8")

    jobdir = WORKSPACE / job_name
    jobdir.mkdir(parents=True, exist_ok=True)

    return {
        "workspace": WORKSPACE,
        "jobdir": jobdir,
        "settings_path": settings_path,
        "hook_installed": hook_script.is_file(),
        "hook_script": hook_script,
        "allowed_domains": target_domains(url),
    }


def describe() -> str:
    claude_dir = WORKSPACE / ".claude"
    return (f"Workspace: {WORKSPACE}\n"
            f"Settings:  {'present' if (claude_dir / 'settings.json').exists() else 'not written yet'}")

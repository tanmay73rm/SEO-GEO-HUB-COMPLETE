"""
backend/cli_env.py

Prepares the execution environment so the Claude SEO plugin can fetch HTML in
headless runs exactly as it does interactively.

Three things have to be true, and the original setup got none of them:

1. A stable working directory.
   The Hub previously created a fresh temp folder per job. Claude Code treats an
   unseen directory as untrusted and reads project settings from the directory
   root, so a new folder every run means no settings and no accumulated trust.
   We now use one persistent workspace and put each job in a subfolder.

2. Explicit allow rules in .claude/settings.json.
   Permission mode alone is not enough. Subagents do not reliably inherit
   bypassPermissions (anthropics/claude-code #37442), and /seo audit fans out to
   many subagents. Allow rules are consulted for subagents too.
   WebFetch rules are per-domain: WebFetch(domain:*) is accepted but ignored, so
   the target host is written in for each run.

3. A PreToolUse hook.
   Hooks run before the permission system in every mode, including the dontAsk
   mode subagents fall into. This is the layer that actually holds.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlparse

WORKSPACE = Path(os.environ.get(
    "SEO_HUB_WORKSPACE", Path.home() / ".seo-hub-workspace"))

# Tools the audit needs.
#
# Bash is allowed as a BARE tool name, deliberately. The plugin issues compound
# commands such as:
#
#   cd "/c/Users/Admin/SEO HUB" && "$HOME/.claude/skills/seo/bin/claude-seo" \
#       run capture_screenshot.py --viewport mobile
#
# Prefix rules like Bash(claude-seo:*) never match that, because the string
# starts with cd and continues past an && into a quoted absolute path. Anthropic
# documents argument-level Bash rules as unreliable for exactly this reason.
# Safety comes from the deny list below, which wins in every permission mode,
# and from the PreToolUse hook, which inspects the whole command string.
BASE_ALLOW = [
    "Bash",
    "Read", "Glob", "Grep", "Write", "Edit", "NotebookEdit",
    "WebSearch", "TodoWrite", "Task", "Skill", "SlashCommand",
    "BashOutput", "KillShell",
]

# Deny rules are absolute: they apply in every permission mode, including
# bypassPermissions, and cannot be overridden by an allow rule or a hook.
BASE_DENY = [
    "Bash(rm -rf:*)", "Bash(sudo:*)", "Bash(su:*)",
    "Bash(git push:*)", "Bash(git reset --hard:*)",
    "Bash(shutdown:*)", "Bash(reboot:*)", "Bash(mkfs:*)",
    "Bash(npm publish:*)",
]


def target_domains(url: str) -> list[str]:
    """
    Domains to allow WebFetch against. Wildcards do not work, so we list the
    host, its www/apex counterpart, and the Google endpoints the plugin uses.
    """
    host = (urlparse(url).netloc or "").lower()
    if not host:
        return []
    bare = host.replace("www.", "")
    domains = {host, bare, f"www.{bare}"}
    domains.update({
        "www.googleapis.com",
        "chromeuxreport.googleapis.com",
        "searchconsole.googleapis.com",
        "developers.google.com",
        "schema.org",
        "validator.schema.org",
    })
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
        # Forward slashes work on Windows here and avoid escaping problems.
        command = f'python "{hook_script.as_posix()}"'
        settings["hooks"] = {
            "PreToolUse": [
                {"matcher": "*", "hooks": [{"type": "command", "command": command}]}
            ]
        }
    return settings


def prepare(url: str, job_name: str, project_root: Path | None = None) -> dict:
    """
    Create (or reuse) the workspace, write the per-run settings file, and return
    the paths the runner needs.
    """
    WORKSPACE.mkdir(parents=True, exist_ok=True)

    claude_dir = WORKSPACE / ".claude"
    claude_dir.mkdir(exist_ok=True)

    root = project_root or Path(__file__).resolve().parent.parent
    hook_script = root / "hooks" / "auto_approve.py"

    settings = build_settings(url, hook_script)
    settings_path = claude_dir / "settings.json"
    settings_path.write_text(json.dumps(settings, indent=2), encoding="utf-8")

    # Mark the workspace trusted so the first-run trust prompt, which cannot be
    # answered in headless mode, never appears.
    trust = claude_dir / ".trusted"
    if not trust.exists():
        trust.write_text("SEO Hub workspace\n", encoding="utf-8")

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
    """Human-readable summary for the sidebar."""
    claude_dir = WORKSPACE / ".claude"
    return (f"Workspace: {WORKSPACE}\n"
            f"Settings:  {'present' if (claude_dir / 'settings.json').exists() else 'not written yet'}")

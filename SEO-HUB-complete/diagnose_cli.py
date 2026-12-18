"""
diagnose_cli.py

Finds out, on your machine and your CLI version, which invocation lets the
Claude SEO plugin fetch HTML in headless mode.

It runs the same audit under progressively more permissive configurations and
reports which ones retrieved the page. Rather than trusting any single
explanation, this tells you the answer empirically.

    python diagnose_cli.py https://example.com

Each configuration is a real audit, so budget a few minutes. Use --quick to run
a lighter command (/seo page) instead of a full audit.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from backend import cli_env  # noqa: E402
from runner import find_claude_cli  # noqa: E402

# Phrases that indicate the model could not reach the page.
FAILURE_MARKERS = [
    "network fetch is blocked", "sandbox", "html_not_fetched",
    "requires approval", "auto-denied", "permission to use",
    "could not retrieve", "unable to fetch", "network access",
    "was not able to fetch", "blocked in this",
]

# Evidence that it genuinely read the HTML.
SUCCESS_MARKERS = [
    "<title", "canonical", "h1", "meta description", "json-ld",
    "alt attribute", "schema", "og:", "viewport",
]


def run_config(cli: str, prompt: str, cwd: Path, extra: list[str],
               label: str, timeout: int) -> dict:
    cmd = [cli, "-p", prompt, "--output-format", "stream-json", "--verbose"] + extra
    started = time.time()

    print(f"\n{'=' * 70}")
    print(f"  {label}")
    print(f"  flags: {' '.join(extra) or '(none)'}")
    print(f"{'=' * 70}")

    text_parts: list[str] = []
    tools_used: set[str] = set()
    denials: list[str] = []

    try:
        proc = subprocess.Popen(cmd, cwd=str(cwd), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", bufsize=1)
    except FileNotFoundError:
        return {"label": label, "ok": False, "error": "CLI not found"}

    try:
        for line in proc.stdout:  # type: ignore[union-attr]
            if time.time() - started > timeout:
                proc.kill()
                break
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                text_parts.append(line)
                continue

            if ev.get("type") == "assistant":
                for block in ev.get("message", {}).get("content", []):
                    if block.get("type") == "text":
                        text_parts.append(block["text"])
                    elif block.get("type") == "tool_use":
                        tools_used.add(block.get("name", "?"))
            elif ev.get("type") == "user":
                for block in ev.get("message", {}).get("content", []):
                    if block.get("type") == "tool_result":
                        content = str(block.get("content", ""))[:400]
                        if any(m in content.lower() for m in
                               ("denied", "permission", "not allowed", "approval")):
                            denials.append(content[:200])
            elif ev.get("type") == "result":
                text_parts.append(str(ev.get("result", "")))
        proc.wait(timeout=30)
    except Exception as exc:  # noqa: BLE001
        return {"label": label, "ok": False, "error": str(exc)[:200]}
    finally:
        if proc.poll() is None:
            proc.kill()

    body = "\n".join(text_parts)
    low = body.lower()

    failures = [m for m in FAILURE_MARKERS if m in low]
    successes = [m for m in SUCCESS_MARKERS if m in low]
    fetched = len(successes) >= 3 and not failures

    result = {
        "label": label, "flags": extra, "ok": fetched,
        "duration_s": round(time.time() - started, 1),
        "tools_used": sorted(tools_used),
        "failure_markers": failures,
        "success_markers": successes,
        "denials": denials[:3],
        "chars": len(body),
    }

    print(f"  HTML fetched : {'YES' if fetched else 'NO'}")
    print(f"  duration     : {result['duration_s']}s")
    print(f"  tools used   : {', '.join(result['tools_used']) or 'none'}")
    if failures:
        print(f"  blocked by   : {', '.join(failures)}")
    if denials:
        print(f"  denial text  : {denials[0][:150]}")
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--quick", action="store_true",
                    help="use /seo page instead of /seo audit (faster)")
    ap.add_argument("--timeout", type=int, default=600)
    args = ap.parse_args()

    cli = find_claude_cli()
    if not cli:
        print("Claude Code CLI not found. npm install -g @anthropic-ai/claude-code")
        return 1

    ver = subprocess.run([cli, "--version"], capture_output=True, text=True).stdout.strip()
    print(f"CLI: {cli}\nVersion: {ver}")

    command = "/seo page" if args.quick else "/seo audit"
    prompt = (f"{command} {args.url}\n\nReport the page title, the canonical URL, the H1, "
              "and how many JSON-LD blocks are present. If you cannot retrieve the HTML, "
              "say exactly which tool call failed and what the error was.")

    env = cli_env.prepare(args.url, "diagnostic")
    ws, settings = env["workspace"], env["settings_path"]
    print(f"Workspace: {ws}")
    print(f"Settings:  {settings}")
    print(f"Hook:      {'installed' if env['hook_installed'] else 'MISSING'}")

    configs = [
        ("A. Baseline, no flags (what interactive-equivalent looks like)", []),
        ("B. bypassPermissions only (your current setup)",
         ["--permission-mode", "bypassPermissions"]),
        ("C. bypassPermissions + explicit allowedTools",
         ["--permission-mode", "bypassPermissions",
          "--allowedTools", "Bash,Read,Write,Glob,Grep,WebFetch,WebSearch,Task,Skill"]),
        ("D. dangerously-skip-permissions (older flag name)",
         ["--dangerously-skip-permissions"]),
        ("E. settings.json with allow rules + PreToolUse hook",
         ["--permission-mode", "bypassPermissions", "--settings", str(settings)]),
        ("F. Everything combined",
         ["--permission-mode", "bypassPermissions", "--settings", str(settings),
          "--allowedTools", "Bash,Read,Write,Glob,Grep,WebFetch,WebSearch,Task,Skill"]),
    ]

    results = [run_config(cli, prompt, ws, flags, label, args.timeout)
               for label, flags in configs]

    print(f"\n\n{'=' * 70}\n  SUMMARY\n{'=' * 70}\n")
    working = [r for r in results if r.get("ok")]
    for r in results:
        mark = "WORKS  " if r.get("ok") else "blocked"
        print(f"  [{mark}] {r['label']}  ({r.get('duration_s', '?')}s)")

    print()
    if working:
        best = working[0]
        print(f"  Use this configuration:\n\n    {' '.join(best['flags']) or '(no extra flags)'}\n")
        print("  Set it in runner.py. If E or F is the first that works, the cause was")
        print("  the permission model, and the settings file plus hook is the fix.")
    else:
        print("  No configuration retrieved the HTML. That points to something outside")
        print("  the permission model. Check in this order:\n")
        print("   1. Does the plugin renderer work at all?")
        print("        claude-seo run render_page.py " + args.url)
        print("      If Chromium is missing, run /seo setup.")
        print("   2. Is a managed settings policy blocking bypass mode?")
        print("        Look for a managed-settings.json from your IT policy.")
        print("   3. Run the same prompt interactively and compare:")
        print(f"        claude\n        {command} {args.url}")

    out = Path("cli-diagnostic-results.json")
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n  Full results: {out.resolve()}")
    return 0 if working else 1


if __name__ == "__main__":
    sys.exit(main())

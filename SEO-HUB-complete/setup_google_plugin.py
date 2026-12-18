"""
setup_google_plugin.py

Writes the credential config that the claude-seo PLUGIN reads. This is separate
from your Streamlit app's OAuth token, which is why /seo audit still reports
"no GSC/GA4 (no OAuth)" even though the Hub itself signs in fine.

The plugin looks for a service account, not an OAuth client:

    ~/.config/claude-seo/google-api.json

which on Windows resolves to:

    C:\\Users\\<you>\\.config\\claude-seo\\google-api.json

Run:  python setup_google_plugin.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "claude-seo"
CONFIG_FILE = CONFIG_DIR / "google-api.json"


def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    val = input(f"{prompt}{suffix}: ").strip()
    return val or default


def main() -> None:
    print("=" * 68)
    print("  claude-seo plugin: Google credential setup")
    print("=" * 68)
    print(f"\nConfig target: {CONFIG_FILE}\n")

    existing = {}
    if CONFIG_FILE.exists():
        try:
            existing = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            print("Existing config found. Press Enter to keep any value.\n")
        except json.JSONDecodeError:
            print("Existing config is not valid JSON. It will be replaced.\n")

    api_key = ask("Google API key (PSI, CrUX, Knowledge Graph)",
                  existing.get("api_key", ""))

    sa_path = ask("Path to service_account.json",
                  existing.get("service_account_path", str(CONFIG_DIR / "service_account.json")))
    sa = Path(sa_path).expanduser()

    client_email = ""
    if sa.exists():
        try:
            client_email = json.loads(sa.read_text(encoding="utf-8")).get("client_email", "")
            print(f"  Service account found. client_email: {client_email}")
        except (json.JSONDecodeError, OSError):
            print("  WARNING: file exists but could not be parsed as JSON.")
    else:
        print(f"  WARNING: {sa} does not exist yet. Download it from Cloud Console first.")

    prop = ask("Default GSC property (sc-domain:example.com or https://example.com/)",
               existing.get("default_property", ""))
    ga4 = ask("GA4 property ID (digits only, or blank to skip)",
              str(existing.get("ga4_property_id", "")).replace("properties/", ""))

    config = {"api_key": api_key, "service_account_path": str(sa)}
    if prop:
        config["default_property"] = prop
    if ga4:
        config["ga4_property_id"] = f"properties/{ga4}"

    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(config, indent=2), encoding="utf-8")
    print(f"\nWritten: {CONFIG_FILE}")

    if client_email:
        print("\n" + "-" * 68)
        print("REMAINING MANUAL STEP: grant this address access")
        print(f"\n    {client_email}\n")
        print("  Search Console  > Settings > Users and permissions > Add user > Full")
        print("  Google Analytics > Admin > Property Access Management > + > Viewer")
        print("-" * 68)

    print("\nVerifying with the plugin's own checker...\n")
    cli = shutil.which("claude-seo") or shutil.which("claude-seo.cmd")
    if cli:
        subprocess.run([cli, "run", "google_auth.py", "--check"], check=False)
    else:
        print("claude-seo not on PATH. Verify inside Claude Code instead:")
        print("    /seo google setup")


if __name__ == "__main__":
    main()

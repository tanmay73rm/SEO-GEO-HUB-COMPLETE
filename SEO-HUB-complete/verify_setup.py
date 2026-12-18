"""
verify_setup.py

Run this from the project root before `streamlit run app.py`. It tells you
exactly which files are missing, which imports fail, and which dependencies are
not installed, instead of you finding out one traceback at a time.

    python verify_setup.py
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).parent

REQUIRED_FILES = {
    "root": ["app.py", "runner.py", "exporters.py", "seo_commands.py", "requirements.txt"],
    "backend": ["__init__.py", "auth.py", "cache.py", "collector.py", "date_ranges.py",
                "ga4.py", "gsc_service.py", "pagespeed.py", "report_builder.py"],
    "components": ["__init__.py", "data_sources.py"],
    "skills/streamlit-seo-audit": ["SKILL.md"],
}

PACKAGES = [
    ("streamlit", "streamlit"),
    ("pandas", "pandas"),
    ("requests", "requests"),
    ("dotenv", "python-dotenv"),
    ("google.auth", "google-auth"),
    ("google_auth_oauthlib", "google-auth-oauthlib"),
    ("googleapiclient", "google-api-python-client"),
    ("google.analytics.data_v1beta", "google-analytics-data"),
    ("google.analytics.admin_v1beta", "google-analytics-admin"),
    ("openpyxl", "openpyxl"),
    ("docx", "python-docx"),
    ("xhtml2pdf", "xhtml2pdf"),
    ("fpdf", "fpdf2"),
]

GREEN, RED, YELLOW, RESET = "\033[92m", "\033[91m", "\033[93m", "\033[0m"
OK, BAD, WARN = f"{GREEN}  OK  {RESET}", f"{RED} MISS {RESET}", f"{YELLOW} WARN {RESET}"


def main() -> int:
    print("=" * 66)
    print("  SEO Hub setup check")
    print(f"  {ROOT}")
    print("=" * 66)

    problems: list[str] = []

    # ---- files ---------------------------------------------------------
    print("\nFILES\n")
    for folder, names in REQUIRED_FILES.items():
        base = ROOT if folder == "root" else ROOT / folder
        if folder != "root" and not base.is_dir():
            print(f"[{BAD}] {folder}/  folder does not exist")
            problems.append(f"Create the {folder}/ folder and copy its files in.")
            continue
        for name in names:
            path = base / name
            # An empty __init__.py is valid Python, so only flag it as absent.
            min_size = 0 if name == "__init__.py" else 1
            if path.is_file() and path.stat().st_size >= min_size:
                print(f"[{OK}] {folder}/{name}" if folder != "root" else f"[{OK}] {name}")
            else:
                label = f"{folder}/{name}" if folder != "root" else name
                reason = "empty file" if path.is_file() else "not found"
                print(f"[{BAD}] {label}  ({reason})")
                problems.append(f"Copy {label} into place.")

    # ---- the duplicate-file trap --------------------------------------
    runner, exporters = ROOT / "runner.py", ROOT / "exporters.py"
    if runner.is_file() and exporters.is_file():
        if runner.read_bytes() == exporters.read_bytes():
            print(f"\n[{BAD}] exporters.py is a byte-identical copy of runner.py.")
            print("       Every download button will crash. Replace exporters.py.")
            problems.append("exporters.py duplicates runner.py. Replace it.")

    # ---- imports -------------------------------------------------------
    print("\nIMPORTS\n")
    sys.path.insert(0, str(ROOT))
    for mod in ["seo_commands", "runner", "exporters",
                "backend.date_ranges", "backend.cache", "backend.auth",
                "backend.pagespeed", "backend.gsc_service", "backend.ga4",
                "backend.collector", "backend.report_builder",
                "components.data_sources"]:
        try:
            importlib.import_module(mod)
            print(f"[{OK}] {mod}")
        except Exception as exc:  # noqa: BLE001
            print(f"[{BAD}] {mod}  ->  {type(exc).__name__}: {exc}")
            problems.append(f"Fix the import for {mod}.")

    # ---- dependencies --------------------------------------------------
    print("\nDEPENDENCIES\n")
    missing_pkgs = []
    for import_name, pip_name in PACKAGES:
        try:
            importlib.import_module(import_name)
            print(f"[{OK}] {pip_name}")
        except ImportError:
            print(f"[{BAD}] {pip_name}")
            missing_pkgs.append(pip_name)
    if missing_pkgs:
        problems.append("pip install " + " ".join(missing_pkgs))

    # ---- configuration -------------------------------------------------
    print("\nCONFIGURATION\n")
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    import os

    if os.environ.get("GOOGLE_API_KEY") or os.environ.get("PAGESPEED_API_KEY"):
        print(f"[{OK}] GOOGLE_API_KEY set")
    else:
        print(f"[{WARN}] GOOGLE_API_KEY not set. PageSpeed is capped at about 25 requests")
        print("       per day and CrUX field data will not return at all.")

    token = Path(os.environ.get("GOOGLE_TOKEN_FILE", "token.json"))
    secret = Path(os.environ.get("GOOGLE_CLIENT_SECRET_FILE", "client_secret.json"))
    print(f"[{OK if secret.exists() else WARN}] OAuth client: "
          f"{secret if secret.exists() else 'not found, GSC and GA4 sign-in will fail'}")

    if token.exists():
        try:
            from google.oauth2.credentials import Credentials
            creds = Credentials.from_authorized_user_file(str(token))
            scopes = set(getattr(creds, "scopes", []) or [])
            if "https://www.googleapis.com/auth/analytics.readonly" in scopes:
                print(f"[{OK}] token.json has both Search Console and Analytics scopes")
            else:
                print(f"[{WARN}] token.json is missing the Analytics scope. GA4 will fail.")
                print("       Delete token.json and sign in again.")
        except Exception as exc:  # noqa: BLE001
            print(f"[{WARN}] token.json unreadable ({exc}). Delete it and sign in again.")
    else:
        print(f"[{WARN}] No token.json yet. Sign in from the sidebar on first run.")

    # ---- skill ---------------------------------------------------------
    print("\nAUDIT SKILL\n")
    skill_target = Path.home() / ".claude" / "skills" / "streamlit-seo-audit" / "SKILL.md"
    skill_source = ROOT / "skills" / "streamlit-seo-audit" / "SKILL.md"
    if not skill_target.is_file():
        print(f"[{BAD}] not installed at {skill_target}")
        problems.append("python install_skill.py")
    elif skill_source.is_file() and \
            skill_target.read_text(encoding="utf-8") != skill_source.read_text(encoding="utf-8"):
        print(f"[{WARN}] installed but out of date")
        problems.append("python install_skill.py   (to update the skill)")
    else:
        print(f"[{OK}] installed at {skill_target}")

    # ---- CLI -----------------------------------------------------------
    print("\nCLAUDE CODE CLI\n")
    try:
        from runner import cli_version, find_claude_cli
        cli = find_claude_cli()
        if cli:
            print(f"[{OK}] {cli}")
            print(f"       version: {cli_version(cli)}")
        else:
            print(f"[{BAD}] not found on PATH")
            problems.append("npm install -g @anthropic-ai/claude-code")
    except Exception as exc:  # noqa: BLE001
        print(f"[{BAD}] could not check: {exc}")

    # ---- verdict -------------------------------------------------------
    print("\n" + "=" * 66)
    if problems:
        print(f"  {len(problems)} thing(s) to fix:\n")
        for i, p in enumerate(dict.fromkeys(problems), 1):
            print(f"   {i}. {p}")
    else:
        print("  Everything checks out. Run:  streamlit run app.py")
    print("=" * 66)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

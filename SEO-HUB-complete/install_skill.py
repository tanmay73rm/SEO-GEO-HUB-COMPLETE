"""
install_skill.py

Installs the streamlit-seo-audit skill so the headless Claude Code CLI finds it.

Why this matters. Claude Code discovers skills from two places:

    <cwd>/.claude/skills/<name>/SKILL.md      project level
    ~/.claude/skills/<name>/SKILL.md          user level

The Hub runs every job in its own temporary working directory, so a
project-level skill in C:\\Users\\Admin\\SEO HUB would never be seen. Installing
at user level makes it available regardless of cwd, which is the only reliable
option for headless runs.

    python install_skill.py            install or update
    python install_skill.py --check    report status without changing anything
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

SKILL_NAME = "streamlit-seo-audit"
SOURCE = Path(__file__).parent / "skills" / SKILL_NAME / "SKILL.md"
TARGET_DIR = Path.home() / ".claude" / "skills" / SKILL_NAME
TARGET = TARGET_DIR / "SKILL.md"


def check() -> bool:
    print(f"Source: {SOURCE}")
    print(f"Target: {TARGET}\n")

    if not SOURCE.is_file():
        print("  Source SKILL.md not found. Copy the skills/ folder into the project root.")
        return False

    if not TARGET.is_file():
        print("  Not installed.")
        return False

    same = TARGET.read_text(encoding="utf-8") == SOURCE.read_text(encoding="utf-8")
    print("  Installed and up to date." if same else
          "  Installed but out of date. Re-run without --check to update.")
    return same


def install() -> int:
    if not SOURCE.is_file():
        print(f"Source not found: {SOURCE}")
        print("Copy the skills/ folder into the project root and try again.")
        return 1

    TARGET_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SOURCE, TARGET)
    print(f"Installed: {TARGET}")

    print("\nVerify it registered by opening Claude Code and running:")
    print("    /skills")
    print(f"\nYou should see {SKILL_NAME} listed. If not, restart the CLI session,")
    print("since skills are read once at startup.")
    return 0


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(0 if check() else 1)
    sys.exit(install())

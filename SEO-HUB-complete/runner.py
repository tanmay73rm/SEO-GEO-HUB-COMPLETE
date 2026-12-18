"""
Headless runner: sends /seo slash commands to the Claude Code CLI and collects
whatever it writes.

Why the CLI and not the VS Code extension: the extension has no programmatic
entry point. The CLI ships with the same install and exposes -p (print mode),
which is what lets Streamlit drive it. If `claude` is not on PATH, install it
once with:  npm install -g @anthropic-ai/claude-code

Each job runs inside its own working directory, so any report file the plugin
writes (for example LOCAL-SEO-ANALYSIS-example.com.md) lands somewhere we can
find it instead of in the user profile folder.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from backend import cli_env


# ---------------------------------------------------------------- discovery

def find_claude_cli() -> str | None:
    """Locate the Claude Code executable across Windows, macOS and Linux."""
    for name in ("claude", "claude.cmd", "claude.exe"):
        found = shutil.which(name)
        if found:
            return found

    candidates = []
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        localappdata = os.environ.get("LOCALAPPDATA", "")
        candidates += [
            Path(appdata) / "npm" / "claude.cmd",
            Path(localappdata) / "Programs" / "claude" / "claude.exe",
            Path.home() / ".local" / "bin" / "claude.exe",
        ]
    else:
        candidates += [
            Path.home() / ".local" / "bin" / "claude",
            Path("/usr/local/bin/claude"),
            Path("/opt/homebrew/bin/claude"),
        ]

    for c in candidates:
        if c.exists():
            return str(c)
    return None


def cli_version(cli: str) -> str:
    try:
        r = subprocess.run([cli, "--version"], capture_output=True, text=True, timeout=60)
        return (r.stdout or r.stderr).strip()
    except Exception as exc:  # noqa: BLE001
        return f"unavailable ({exc})"


# ---------------------------------------------------------------- job model

def slugify(value: str, maxlen: int = 60) -> str:
    value = re.sub(r"^https?://", "", value or "").strip("/")
    value = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-")
    return (value[:maxlen] or "job").lower()


@dataclass
class JobResult:
    target: str
    command: str
    prompt: str
    status: str = "pending"          # pending | running | done | error
    markdown: str = ""               # the report body we hand to the exporters
    stdout_tail: str = ""
    error: str = ""
    duration_s: float = 0.0
    workdir: str = ""
    written_files: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- execution

def _extract_text(payload: dict) -> str:
    """Pull assistant text out of one stream-json event."""
    if payload.get("type") == "result" and isinstance(payload.get("result"), str):
        return payload["result"]
    if payload.get("type") == "assistant":
        blocks = payload.get("message", {}).get("content", [])
        return "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    return ""


def run_command(
    prompt: str,
    target: str,
    command_label: str,
    root: Path,
    cli: str,
    timeout_s: int = 1800,
    model: str | None = None,
    on_line=None,
    context_files: dict[str, str] | None = None,
    use_managed_env: bool = True,
    extra_dirs: list[str] | None = None,
    env_module=None,
) -> JobResult:
    """
    Run one slash command headlessly. `on_line` is an optional callback that
    receives progress strings so the Streamlit UI can show a live log.

    `extra_dirs` and `env_module` are optional and default to the original
    behaviour exactly. The GEO Hub passes its own environment preparer
    (backend/geo_env.py) and read-access to the geo-seo-claude-main folder;
    the Claude SEO Hub passes neither and runs unchanged.
    """
    started = time.time()
    job_name = f"{slugify(command_label)}__{slugify(target or 'noarg')}"

    settings_path = None
    if use_managed_env:
        # A persistent, pre-trusted workspace carrying allow rules and the
        # PreToolUse hook. A fresh temp directory per run gets neither, which
        # is why the plugin could not fetch anything in headless mode.
        env_info = (env_module or cli_env).prepare(
            target or "https://example.com", job_name)
        workdir = env_info["jobdir"]
        settings_path = env_info["settings_path"]
    else:
        workdir = root / job_name
        workdir.mkdir(parents=True, exist_ok=True)

    for _name, _content in (context_files or {}).items():
        (workdir / _name).write_text(_content, encoding="utf-8")

    result = JobResult(target=target, command=command_label, prompt=prompt,
                       status="running", workdir=str(workdir))

    cmd = [
        cli, "-p", prompt,
        "--output-format", "stream-json",
        "--verbose",
        "--permission-mode", "bypassPermissions",
    ]
    if settings_path:
        cmd += ["--settings", str(settings_path)]
        # Naming the tools explicitly adds them to the allow list, which
        # subagents consult even when they do not inherit the permission mode.
        cmd += ["--allowedTools",
                "Bash,Read,Write,Edit,Glob,Grep,WebFetch,WebSearch,Task,Skill,TodoWrite"]
    for _d in (extra_dirs or []):
        # Read access to a folder outside the working directory, used by the
        # GEO Hub to reach geo-seo-claude-main without copying it anywhere.
        cmd += ["--add-dir", str(_d)]
    if model:
        cmd += ["--model", model]

    before = {p.name for p in workdir.glob("*")}
    chunks: list[str] = []
    tail: list[str] = []

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(workdir),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
    except FileNotFoundError:
        result.status = "error"
        result.error = "Claude Code CLI not found. Install with: npm install -g @anthropic-ai/claude-code"
        return result

    try:
        for line in proc.stdout:  # type: ignore[union-attr]
            line = line.rstrip("\n")
            if not line:
                continue
            tail.append(line)
            del tail[:-40]
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                chunks.append(line)
                if on_line:
                    on_line(line[:200])
                continue

            text = _extract_text(payload)
            if text:
                chunks.append(text)
            if on_line:
                kind = payload.get("type", "")
                if kind == "assistant":
                    on_line("thinking and writing...")
                elif kind == "user":
                    on_line("tool result received")
                elif kind == "result":
                    on_line("finished")

            if time.time() - started > timeout_s:
                proc.kill()
                raise TimeoutError(f"exceeded {timeout_s}s")

        proc.wait(timeout=60)
    except TimeoutError as exc:
        result.status = "error"
        result.error = str(exc)
    except Exception as exc:  # noqa: BLE001
        result.status = "error"
        result.error = f"{type(exc).__name__}: {exc}"
    finally:
        if proc.poll() is None:
            proc.kill()

    result.duration_s = round(time.time() - started, 1)
    result.stdout_tail = "\n".join(tail[-40:])

    # Pick up any file the plugin wrote into the job directory.
    ctx_names = set(context_files or {})
    new_files = [p for p in workdir.glob("**/*")
                 if p.is_file() and p.name not in before and p.name not in ctx_names]
    result.written_files = [str(p) for p in new_files]
    report_files = [p for p in new_files if p.suffix.lower() in (".md", ".markdown")]

    body = "\n\n".join(c for c in chunks if c.strip())
    if report_files:
        largest = max(report_files, key=lambda p: p.stat().st_size)
        try:
            file_body = largest.read_text(encoding="utf-8", errors="replace")
            if len(file_body) > len(body):
                body = file_body
        except OSError:
            pass

    result.markdown = body.strip()

    if result.status != "error":
        if result.markdown:
            result.status = "done"
        else:
            result.status = "error"
            result.error = result.error or "The command returned no report text. Check the log tail."

    return result
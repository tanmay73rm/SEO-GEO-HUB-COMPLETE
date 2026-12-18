"""
geo_seo_hub.py

The GEO SEO Hub dashboard.

Same four-step shape and visual language as the Claude SEO Hub, wired to the
real engine in geo-seo-claude-main. This file is UI and orchestration only: the
analysis is done by the GEO skill through backend/geo_engine.py, and the
exports reuse exporters.py unchanged.

Session state keys all start with "geo_", so Reset here never touches the
Claude SEO Hub's targets, results or bundles.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

import exporters
import geo_commands as geo_reg
from backend import geo_engine, geo_env
from runner import JobResult, find_claude_cli, run_command, slugify

STATE_DEFAULTS = {
    "geo_results": [],
    "geo_bundles": {},
    "geo_finished": False,
    "geo_command_key": "audit",
    "geo_paste": "",
    "geo_upload_key": 0,
    "geo_root": "",
}


def _init_state():
    for k, v in STATE_DEFAULTS.items():
        st.session_state.setdefault(k, v)
    if not st.session_state["geo_root"]:
        st.session_state["geo_root"] = str(geo_engine.default_root())



def _reset():
    """Clear GEO state only."""
    st.session_state["geo_results"] = []
    st.session_state["geo_bundles"] = {}
    st.session_state["geo_finished"] = False

    # Clear the text area using a callback-safe flag.
    st.session_state["geo_reset_paste"] = True

    # Rebuild the uploader widget.
    st.session_state["geo_upload_key"] += 1



# --------------------------------------------------------------------- step 1

def _targets_from_excel(upload) -> list[str]:
    """Read URLs out of an uploaded workbook. Never raises at the caller."""
    try:
        if upload.name.lower().endswith(".csv"):
            sheets = {"CSV": pd.read_csv(upload, dtype=str)}
        else:
            sheets = pd.read_excel(upload, sheet_name=None, dtype=str)
    except ImportError:
        st.error("Reading .xlsx needs openpyxl. Install it with: pip install openpyxl")
        return []
    except ValueError as exc:
        st.error(f"That file is not a readable workbook. {exc}")
        return []
    except Exception:  # noqa: BLE001
        st.error("The file could not be read. Save it again as .xlsx or .csv and retry.")
        return []

    if not sheets:
        st.error("The workbook has no sheets.")
        return []

    c1, c2 = st.columns(2)
    sheet_name = c1.selectbox("Sheet", list(sheets.keys()), key="geo_sheet")
    df = sheets[sheet_name]
    if df is None or df.empty:
        st.warning("That sheet is empty.")
        return []
    df = df.fillna("")

    guess = next((c for c in df.columns
                  if str(c).strip().lower() in
                  ("url", "urls", "page", "page url", "address", "link", "landing page")),
                 df.columns[0])
    col = c2.selectbox("URL column", list(df.columns),
                       index=list(df.columns).index(guess), key="geo_col")

    st.dataframe(df.head(8), use_container_width=True, height=200)
    return [str(v).strip() for v in df[col].tolist() if str(v).strip()]


def _step_targets() -> list[str]:
    st.markdown('<div class="step-label">Step 1 &middot; Targets</div>',
                unsafe_allow_html=True)

    source = st.radio("Input source", ["Paste URL list", "Upload Excel"],
                      horizontal=True, label_visibility="collapsed", key="geo_source")

    raw_targets: list[str] = []
    
    if st.session_state.pop("geo_reset_paste", False):
        st.session_state["geo_paste"] = ""


    if source == "Paste URL list":
        raw = st.text_area(
            "One URL per line",
            placeholder="https://www.example.com/page-one\nhttps://www.example.com/page-two",
            height=150,
            key="geo_paste",
        )
        raw_targets = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    else:
        upload = st.file_uploader("Excel or CSV with a URL column",
                                  type=["xlsx", "xlsm", "csv"],
                                  key=f"geo_upload_{st.session_state['geo_upload_key']}")
        if upload is not None:
            raw_targets = _targets_from_excel(upload)

    valid, skipped = geo_engine.split_targets(raw_targets)

    if raw_targets:
        c1, c2, c3 = st.columns(3)
        c1.metric("Rows found", len(raw_targets))
        c2.metric("Valid URLs", len(valid))
        c3.metric("Skipped", len(skipped))
        if skipped:
            with st.expander(f"{len(skipped)} rows skipped (need http:// or https://)"):
                st.write(skipped[:50])

    return valid


# --------------------------------------------------------------------- step 2

def _step_method(show_pipeline: bool, show_maint: bool) -> tuple[dict, str]:
    st.markdown('<div class="step-label">Step 2 &middot; Method</div>',
                unsafe_allow_html=True)

    opts = geo_reg.options(include_pipeline=show_pipeline, include_maintenance=show_maint)
    labels = [geo_reg.display_name(c) for c in opts]
    default = geo_reg.display_name(geo_reg.BY_KEY["audit"])

    choice = st.selectbox(
        "Search a command",
        labels,
        index=labels.index(default) if default in labels else 0,
        placeholder="Type to search, for example: citability, crawlers, llmstxt, schema",
        key="geo_choice",
    )
    selected = opts[labels.index(choice)]
    st.session_state["geo_command_key"] = selected["key"]

    st.markdown(f'<div class="cmd-help">{selected["help"]}</div>', unsafe_allow_html=True)

    extra_arg = ""
    if not selected["takes_url"]:
        st.info(f"`{selected['command']}` does not take a URL. It runs once with a "
                f"free-text argument.")
        extra_arg = st.text_input("Argument", placeholder=selected.get("arg_hint", ""),
                                  key="geo_extra_arg")

    return selected, extra_arg


# --------------------------------------------------------------------- step 3

def _step_config(root_info: dict, enabled: bool) -> dict:
    st.markdown('<div class="step-label">Step 3 &middot; GEO data</div>',
                unsafe_allow_html=True)
    st.caption("Anything ticked is measured first by the GEO project's own scripts "
               "and sent to the engine with the command, as a single request. "
               "Leave all four unticked to let the engine gather everything itself.")

    cfg = {"page": False, "citability": False, "llmstxt": False, "brands": False,
           "script_timeout": 120}

    if not enabled:
        st.caption("Add a URL first.")
        return cfg

    if not root_info.get("scripts_dir"):
        st.warning("scripts/ was not found in the GEO project, so pre-collection is off. "
                   "The engine will gather its own data.")
        return cfg

    c0, c1, c2, c3 = st.columns(4)
    cfg["page"] = c0.checkbox("Page and robots", value=True,
                              help="fetch_page.py in full mode: page HTML and metadata, "
                                   "robots.txt, llms.txt and the sitemap.")
    cfg["citability"] = c1.checkbox("Citability", value=True,
                                    help="citability_scorer.py: scores every content block "
                                         "for AI citation readiness.")
    cfg["llmstxt"] = c2.checkbox("llms.txt", value=False,
                                 help="llmstxt_generator.py in validate mode.")
    cfg["brands"] = c3.checkbox("Brand mentions", value=False,
                                help="brand_scanner.py: YouTube, Reddit, Wikipedia and "
                                     "LinkedIn presence. Slower, and it queries public "
                                     "search pages.")

    if any(cfg[k] for k in ("page", "citability", "llmstxt", "brands")):
        cfg["script_timeout"] = st.slider("Script timeout per source (seconds)",
                                          30, 300, 120, key="geo_script_timeout")
    return cfg


# --------------------------------------------------------------------- step 4

def _final_doc(res: JobResult) -> str:
    bundle = st.session_state.get("geo_bundles", {}).get(res.target)
    return geo_engine.combine(bundle, res.markdown, res.target, res.command)


def _run(selected: dict, targets: list[str], extra_arg: str, cfg: dict,
         cli: str, root: Path, skill_installed: bool,
         model_arg: str | None, timeout_min: int):
    st.session_state["geo_results"] = []
    st.session_state["geo_bundles"] = {}
    st.session_state["geo_finished"] = False

    job_targets = targets if selected["takes_url"] else [extra_arg.strip()]
    out_root = Path(st.session_state.get("root", ".")) / \
        ("geo-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    try:
        out_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        st.error(f"Could not create the working directory: {exc}")
        return

    progress = st.progress(0.0, text="Starting")
    results: list[JobResult] = []
    bundles: dict[str, dict] = {}

    for idx, target in enumerate(job_targets, start=1):
        label = f"{idx}/{len(job_targets)}  {selected['command']}  {target[:70]}"
        progress.progress((idx - 1) / len(job_targets), text=label)

        with st.status(label, expanded=False) as status:
            def on_line(line: str, _s=status, _l=label):
                _s.update(label=f"{_l} - {line[:80]}")

            bundle: dict = {}
            if selected["takes_url"] and any(cfg[k] for k in
                                             ("page", "citability", "llmstxt", "brands")):
                bundle = geo_engine.precollect(
                    target, cfg, root,
                    timeout_s=cfg["script_timeout"],
                    on_step=on_line,
                )
                for err in bundle.get("errors", []):
                    st.warning(err)

            bundles[target] = bundle

            prompt = geo_reg.build_prompt(selected, target, skill_installed, str(root))
            prompt += geo_engine.prompt_suffix(bundle)

            try:
                res = run_command(
                    prompt=prompt,
                    target=target,
                    command_label=selected["command"],
                    root=out_root,
                    cli=cli,
                    timeout_s=timeout_min * 60,
                    model=model_arg,
                    on_line=on_line,
                    context_files=geo_engine.context_files(bundle),
                    extra_dirs=[str(root)],
                    env_module=geo_env,
                )
            except Exception as exc:  # noqa: BLE001
                res = JobResult(target=target, command=selected["command"],
                                prompt=prompt, status="error",
                                error=f"The GEO engine could not be started: "
                                      f"{type(exc).__name__}")

            if res.status == "done":
                status.update(label=f"{label} - done in {res.duration_s}s", state="complete")
            else:
                status.update(label=f"{label} - failed", state="error")
                st.error(res.error or "The command returned no report text.")
                if res.stdout_tail:
                    with st.expander("Engine log (last lines)"):
                        st.code(res.stdout_tail[-2000:], language=None)

        results.append(res)
        st.session_state["geo_results"] = results
        st.session_state["geo_bundles"] = bundles
        progress.progress(idx / len(job_targets), text=label)

    progress.progress(1.0, text="All jobs finished")
    st.session_state["geo_finished"] = True


# -------------------------------------------------------------------- reports

def _download_row(doc: str, base: str, title: str, meta: dict, key: str):
    """Markdown, Word and PDF. A conversion failure disables one button only."""
    d1, d2, d3 = st.columns(3)

    d1.download_button("Download Markdown", data=doc.encode("utf-8"),
                       file_name=f"{base}.md", mime="text/markdown",
                       key=f"geo-md-{key}", use_container_width=True)

    try:
        docx_bytes = exporters.to_docx(doc, title, meta)
        d2.download_button(
            "Download Word", data=docx_bytes, file_name=f"{base}.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            key=f"geo-docx-{key}", use_container_width=True)
    except Exception:  # noqa: BLE001
        d2.button("Word unavailable", disabled=True, use_container_width=True,
                  key=f"geo-docx-fail-{key}",
                  help="Word conversion failed. python-docx may be missing: "
                       "pip install python-docx")

    try:
        pdf_bytes = exporters.to_pdf(doc, title, meta)
        d3.download_button("Download PDF", data=pdf_bytes, file_name=f"{base}.pdf",
                           mime="application/pdf",
                           key=f"geo-pdf-{key}", use_container_width=True)
    except Exception:  # noqa: BLE001
        d3.button("PDF unavailable", disabled=True, use_container_width=True,
                  key=f"geo-pdf-fail-{key}",
                  help="PDF conversion failed. Install a PDF backend: "
                       "pip install xhtml2pdf fpdf2")


def _step_reports(selected: dict):
    results: list[JobResult] = st.session_state.get("geo_results", [])
    if not (st.session_state.get("geo_finished") and results):
        return

    done = [r for r in results if r.status == "done" and r.markdown.strip()]
    empty = [r for r in results if r.status == "done" and not r.markdown.strip()]

    st.divider()
    st.markdown('<div class="step-label">Step 5 &middot; GEO report</div>',
                unsafe_allow_html=True)

    c1, c2, c3 = st.columns(3)
    c1.metric("Completed", len(done))
    c2.metric("Failed", len(results) - len(done))
    c3.metric("Total time", f"{round(sum(r.duration_s for r in results) / 60, 1)} min")

    for r in empty:
        st.warning(f"{r.target}: the engine finished but produced an empty report. "
                   f"Nothing to download for that URL.")

    if not done:
        st.error("Nothing completed, so there is nothing to download. "
                 "The errors above say why.")
        return

    stamp = datetime.now().strftime("%Y-%m-%d")

    # Combined report first when several URLs ran, individual ones underneath.
    if len(done) > 1:
        st.markdown("**Combined report**")
        parts = [f"# GEO report: {selected['label']}",
                 "",
                 f"Command: `{selected['command']}`  ",
                 f"Generated: {stamp}  ",
                 f"URLs: {len(done)}",
                 ""]
        for r in done:
            parts += ["---", "", f"## {r.target}", "", _final_doc(r), ""]
        combined = "\n".join(parts)
        base = f"geo-{slugify(selected['command'])}-combined-{stamp}"
        _download_row(combined, base, f"GEO report: {selected['label']}",
                      {"Command": selected["command"], "URLs": str(len(done)),
                       "Generated": stamp, "Tool": "geo-seo-claude", "Agency": "RankUno"},
                      key="combined")
        st.divider()

    for r in done:
        base = f"{slugify(r.command)}__{slugify(r.target)}"
        title = f"{selected['label']}: {r.target}"
        doc = _final_doc(r)
        bundle = st.session_state.get("geo_bundles", {}).get(r.target, {})
        used = list((bundle or {}).get("data", {}).keys())
        meta = {"URL": r.target, "Command": r.command, "Generated": stamp,
                "Data": ", ".join(used) or "Engine only",
                "Tool": "geo-seo-claude", "Agency": "RankUno"}

        header = f"{r.target}   ({r.duration_s}s"
        header += f", {', '.join(used)})" if used else ")"

        with st.expander(header, expanded=len(done) == 1):
            _download_row(doc, base, title, meta, key=base)
            st.markdown("---")
            st.markdown(doc)


# ----------------------------------------------------------------- entrypoint

def render():
    """Draw the GEO SEO Hub page. Called once per Streamlit rerun."""
    _init_state()

    st.title("GEO SEO Hub")
    st.caption("Runs the geo-seo-claude engine headlessly and returns client-ready "
               "GEO reports. No slash commands to type.")

    # ------------------------------------------------------------ sidebar
    with st.sidebar:
        st.subheader("GEO engine")

        root_text = st.text_input(
            "geo-seo-claude-main folder",
            st.session_state["geo_root"],
            help="Read only. Nothing is written into this folder.",
        )
        st.session_state["geo_root"] = root_text
        root = Path(root_text).expanduser()
        root_info = geo_engine.inspect_root(root)

        if root_info["problems"]:
            st.error("GEO project not usable")
            for p in root_info["problems"]:
                st.caption(p)
        else:
            st.success("GEO project found")
            st.caption(f"{len(root_info['sub_skills'])} sub-skills available")

        installed = geo_engine.installed_skill_dir()
        skill_installed = installed is not None
        if skill_installed:
            st.caption("Skill installed at ~/.claude/skills/geo, so the slash "
                       "commands are sent as written.")
        else:
            st.caption("Skill not installed on this machine. The engine is "
                       "referenced in place from the folder above.")

        st.divider()
        st.subheader("Runtime")

        cli = find_claude_cli()
        if cli:
            st.success("Claude Code CLI found")
            st.code(cli, language=None)
        else:
            st.error("Claude Code CLI not found on PATH.")
            st.code("npm install -g @anthropic-ai/claude-code", language="bash")

        st.divider()
        st.subheader("Options")

        model = st.selectbox("Model", ["default (engine decides)", "sonnet", "opus", "haiku"],
                             index=0, key="geo_model")
        model_arg = None if model.startswith("default") else model
        timeout_min = st.slider("Timeout per URL (minutes)", 2, 60, 20, key="geo_timeout")
        show_pipeline = st.checkbox("Show pipeline commands", value=True,
                                    key="geo_show_pipeline",
                                    help="prospect, proposal, compare, report-pdf.")
        show_maint = st.checkbox("Show maintenance commands", value=False,
                                 key="geo_show_maint", help="/geo update.")

    # -------------------------------------------------------------- body
    targets = _step_targets()
    st.divider()

    selected, extra_arg = _step_method(show_pipeline, show_maint)

    needs_urls = selected["takes_url"]
    run_count = len(targets) if needs_urls else 1
    preview = geo_reg.build_prompt(selected, "<target>" if needs_urls else extra_arg,
                                   skill_installed, str(root))
    sent = preview.splitlines()[0] if not skill_installed else preview
    st.caption(f"Will run **{run_count}** job(s). Rough estimate: "
               f"{run_count * selected['minutes']} minute(s). "
               f"Command sent: `{selected['command']} "
               f"{'<target>' if needs_urls else extra_arg}`".rstrip())
    if not skill_installed:
        with st.expander("Exact prompt sent to the engine"):
            st.code(preview, language=None)
    st.divider()

    cfg = _step_config(root_info, enabled=bool(targets) and needs_urls)
    st.divider()

    # ------------------------------------------------------------- step 4
    st.markdown('<div class="step-label">Step 4 &middot; Run</div>',
                unsafe_allow_html=True)

    blockers: list[str] = []
    if root_info["problems"]:
        blockers.append("Point the sidebar at a valid geo-seo-claude-main folder.")
    if not cli:
        blockers.append("Claude Code CLI not found.")
    if needs_urls and not targets:
        blockers.append("Add at least one valid URL.")
    if not needs_urls and not extra_arg.strip() and selected["key"] not in ("update", "report-pdf"):
        blockers.append("Enter the argument for this command.")

    col_run, col_reset = st.columns([3, 1])
    run_clicked = col_run.button("Run GEO Audit", type="primary",
                                 use_container_width=True, disabled=bool(blockers),
                                 key="geo_run")
    if col_reset.button("Reset", use_container_width=True, key="geo_reset"):
        _reset()
        st.rerun()

    for b in blockers:
        st.warning(b)

    if run_clicked and not blockers:
        _run(selected, targets, extra_arg, cfg, cli, root,
             skill_installed, model_arg, timeout_min)

    _step_reports(selected)

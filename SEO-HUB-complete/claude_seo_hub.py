"""
claude_seo_hub.py

The original RankUno SEO Hub dashboard, unchanged.

This is the former app.py verbatim. Two mechanical edits only:
  1. st.set_page_config moved to the router (Streamlit permits one call).
  2. The page body wrapped in render() so app.py can dispatch to it.

No logic, wording, control flow or ordering has been altered.
"""

from __future__ import annotations

import re
import tempfile
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

import exporters
import seo_commands as reg
from backend import collector, report_builder
from components import data_sources
from runner import JobResult, cli_version, find_claude_cli, run_command, slugify

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

try:
    from backend import auth as auth_mod
except ImportError:
    auth_mod = None


URL_RE = re.compile(r"^https?://", re.I)



def render():
    """Draw the Claude SEO Hub page. Called once per Streamlit rerun."""
    # ------------------------------------------------------------------ styling

    st.markdown("""
    <style>
      .block-container { padding-top: 2rem; max-width: 1200px; }
      .step-label { font-size: 0.78rem; letter-spacing: .08em; text-transform: uppercase;
                    color: #8b8b8b; font-weight: 600; margin-bottom: .25rem; }
      .cmd-help { font-size: .85rem; color: #9a9a9a; margin-top: -.4rem; }
      div[data-testid="stMetricValue"] { font-size: 1.35rem; }
    </style>
    """, unsafe_allow_html=True)


    # ---------------------------------------------------------------- state init

    def init_state():
        defaults = {
            "targets": [],
            "results": [],
            "running": False,
            "finished": False,
            "root": str(Path(tempfile.gettempdir()) / "rankuno-seo-hub"),
            "bundles": {},
            "credentials": None,
        }
        for k, v in defaults.items():
            st.session_state.setdefault(k, v)


    init_state()


    # -------------------------------------------------------------------- header

    st.title("Claude-SEO Hub")
    st.caption("Runs the Claude SEO plugin headlessly and returns client-ready reports. "
               "No slash commands to type.")


    # ------------------------------------------------------------------- sidebar

    with st.sidebar:
        st.subheader("Runtime")

        cli = find_claude_cli()
        if cli:
            st.success("Claude Code CLI found")
            st.code(cli, language=None)
            if st.button("Check version", use_container_width=True):
                st.info(cli_version(cli))
        else:
            st.error("Claude Code CLI not found on PATH.")
            st.code("npm install -g @anthropic-ai/claude-code", language="bash")
            st.caption("The VS Code extension has no programmatic entry point. "
                       "The CLI is what Streamlit drives.")

        st.divider()
        st.subheader("Google account")

        creds = st.session_state.get("credentials")
        if creds is None and auth_mod is not None:
            creds = auth_mod.load_credentials()
            st.session_state["credentials"] = creds

        if auth_mod is None:
            st.info("backend/auth.py missing. PageSpeed still works; GSC and GA4 do not.")
        elif creds is not None:
            st.success("Signed in")
            if st.button("Sign out", use_container_width=True):
                auth_mod.sign_out()
                for k in ("credentials", "_gsc_sites", "_ga4_props"):
                    st.session_state.pop(k, None)
                st.rerun()
        else:
            state = auth_mod.status()
            if state.get("reason"):
                st.caption(state["reason"])
            if st.button("Sign in with Google", use_container_width=True):
                try:
                    st.session_state["credentials"] = auth_mod.login_google()
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

        st.divider()
        st.subheader("Options")

        style_label = st.radio(
            "Command style",
            ["Spaced  (/seo local)", "Hyphenated  (/seo-local)"],
            index=0,
            help="Open Claude Code, type / and look at the palette. If the list shows "
                 "/seo-local and /seo-cluster, pick hyphenated. If it shows a single "
                 "/seo entry, pick spaced.",
        )
        cmd_style = "hyphen" if style_label.startswith("Hyphen") else "space"

        model = st.selectbox("Model", ["default (plugin decides)", "sonnet", "opus", "haiku"], index=0)
        model_arg = None if model.startswith("default") else model
        timeout_min = st.slider("Timeout per URL (minutes)", 2, 60, 20)
        show_ext = st.checkbox("Show extension commands", value=True,
                               help="Ahrefs, DataForSEO, SE Ranking, Profound, Firecrawl, Bing, Unlighthouse, image-gen.")
        show_maint = st.checkbox("Show maintenance commands", value=False,
                                 help="/seo setup and /seo doctor.")

        st.divider()
        st.caption("Output folder")
        st.session_state["root"] = st.text_input("Working directory",
                                                 st.session_state["root"],
                                                 label_visibility="collapsed")


    # ------------------------------------------------------- step 1: URL sources

    st.markdown('<div class="step-label">Step 1 &middot; Targets</div>', unsafe_allow_html=True)

    source = st.radio("Input source", ["Paste URL list", "Upload Excel"],
                      horizontal=True, label_visibility="collapsed")

    targets: list[str] = []

    if source == "Paste URL list":
        raw = st.text_area(
            "One URL per line",
            placeholder="https://www.example.com/page-one\nhttps://www.example.com/page-two",
            height=150,
        )
        targets = [ln.strip() for ln in raw.splitlines() if ln.strip()]

    else:
        upload = st.file_uploader("Excel or CSV with a URL column",
                                  type=["xlsx", "xlsm", "csv"])
        if upload is not None:
            try:
                if upload.name.lower().endswith(".csv"):
                    sheets = {"CSV": pd.read_csv(upload, dtype=str)}
                else:
                    book = pd.read_excel(upload, sheet_name=None, dtype=str)
                    sheets = book
            except Exception as exc:  # noqa: BLE001
                st.error(f"Could not read the file: {exc}")
                sheets = {}

            if sheets:
                c1, c2 = st.columns(2)
                sheet_name = c1.selectbox("Sheet", list(sheets.keys()))
                df = sheets[sheet_name].fillna("")

                guess = next((c for c in df.columns
                              if str(c).strip().lower() in
                              ("url", "urls", "page", "page url", "address", "link", "landing page")), df.columns[0])
                col = c2.selectbox("URL column", list(df.columns),
                                   index=list(df.columns).index(guess))

                targets = [str(v).strip() for v in df[col].tolist() if str(v).strip()]
                st.dataframe(df.head(8), use_container_width=True, height=200)

    # validate
    valid = [t for t in targets if URL_RE.match(t)]
    invalid = [t for t in targets if not URL_RE.match(t)]

    if targets:
        c1, c2, c3 = st.columns(3)
        c1.metric("Rows found", len(targets))
        c2.metric("Valid URLs", len(valid))
        c3.metric("Skipped", len(invalid))
        if invalid:
            with st.expander(f"{len(invalid)} rows skipped (missing http:// or https://)"):
                st.write(invalid[:50])

    st.divider()


    # ---------------------------------------------------- step 2: method picker

    st.markdown('<div class="step-label">Step 2 &middot; Method</div>', unsafe_allow_html=True)

    opts = reg.options(include_extensions=show_ext, include_maintenance=show_maint)
    labels = [reg.display_name(c) for c in opts]

    # st.selectbox is type-to-filter, which gives the same feel as the Claude Code
    # slash-command palette: start typing "loc" and /seo local surfaces.
    choice = st.selectbox(
        "Search a command",
        labels,
        index=labels.index("/seo audit  -  Full site audit") if "/seo audit  -  Full site audit" in labels else 0,
        placeholder="Type to search, for example: local, geo, schema, backlinks",
    )
    selected = opts[labels.index(choice)]

    st.markdown(f'<div class="cmd-help">{selected["help"]}</div>', unsafe_allow_html=True)

    extra_arg = ""
    if not selected["takes_url"]:
        st.info(f"`{selected['command']}` does not take a URL. It runs once with a free-text argument.")
        extra_arg = st.text_input("Argument", placeholder=selected.get("arg_hint", ""))

    needs_urls = selected["takes_url"]
    run_count = len(valid) if needs_urls else 1
    est = run_count * selected["minutes"]

    preview = reg.build_prompt(selected, "<target>" if needs_urls else extra_arg, cmd_style)
    st.caption(f"Will run **{run_count}** job(s). Rough estimate: {est} minute(s). "
               f"Command sent: `{preview}`")

    st.divider()


    # ------------------------------------------------- step 3: data sources

    ds = data_sources.render(
        valid if needs_urls else [],
        credentials=st.session_state.get("credentials"),
        enabled=bool(valid) if needs_urls else False,
    )

    st.divider()


    # ---------------------------------------------------------- step 4: run

    st.markdown('<div class="step-label">Step 4 &middot; Run</div>', unsafe_allow_html=True)

    blockers = []
    if not cli:
        blockers.append("Claude Code CLI not found.")
    if needs_urls and not valid:
        blockers.append("Add at least one valid URL.")
    if not needs_urls and not extra_arg.strip() and selected["key"] not in ("doctor", "setup"):
        blockers.append("Enter the argument for this command.")

    col_run, col_reset = st.columns([3, 1])
    run_clicked = col_run.button("Run audit", type="primary", use_container_width=True,
                                 disabled=bool(blockers))
    if col_reset.button("Reset", use_container_width=True):
        st.session_state["results"] = []
        st.session_state["finished"] = False
        st.rerun()

    for b in blockers:
        st.warning(b)

    if run_clicked:
        st.session_state["results"] = []
        st.session_state["finished"] = False

        root = Path(st.session_state["root"]) / datetime.now().strftime("%Y%m%d-%H%M%S")
        root.mkdir(parents=True, exist_ok=True)

        job_targets = valid if needs_urls else [extra_arg.strip()]
        progress = st.progress(0.0, text="Starting")
        log_box = st.empty()
        results: list[JobResult] = []

        bundles: dict[str, dict] = {}

        for idx, target in enumerate(job_targets, start=1):
            label = f"{idx}/{len(job_targets)}  {selected['command']}  {target[:70]}"
            progress.progress((idx - 1) / len(job_targets), text=label)

            with st.status(label, expanded=False) as status:
                def on_line(line: str, _s=status):
                    _s.update(label=f"{label} - {line[:80]}")

                # ---- collect every selected source in parallel ---------------
                bundle = {"url": target, "collected_at": "",
                          "date_range": ds["date_range"], "requested": {},
                          "html": None, "pagespeed": None, "gsc": None, "ga4": None,
                          "errors": [], "cache_hits": []}

                if needs_urls and any([ds["html"], ds["pagespeed"], ds["gsc"], ds["ga4"]]):
                    bundle = collector.collect(
                        target,
                        ds["date_range"],
                        want_html=ds["html"],
                        want_pagespeed=ds["pagespeed"],
                        want_gsc=ds["gsc"],
                        want_ga4=ds["ga4"],
                        credentials=st.session_state.get("credentials"),
                        gsc_property=ds["gsc_property"],
                        ga4_property_id=ds["ga4_property_id"],
                        gsc_page_scope=ds["gsc_page_scope"],
                        cache_ttl=ds["cache_ttl"],
                        on_step=lambda m: on_line(m),
                    )
                    for err in bundle["errors"]:
                        st.warning(err)

                bundles[target] = bundle

                # ---- one request to Claude, carrying the whole dataset -------
                files = report_builder.context_files(bundle)
                prompt = reg.build_prompt(selected, target, cmd_style) + \
                    report_builder.prompt_suffix(bundle)

                res = run_command(
                    prompt=prompt,
                    target=target,
                    command_label=selected["command"],
                    root=root,
                    cli=cli,
                    timeout_s=timeout_min * 60,
                    model=model_arg,
                    on_line=on_line,
                    context_files=files,
                )
                if res.status == "done":
                    status.update(label=f"{label} - done in {res.duration_s}s", state="complete")
                else:
                    status.update(label=f"{label} - failed", state="error")
                    st.error(res.error)
                    if res.stdout_tail:
                        st.code(res.stdout_tail[-2000:], language=None)

            results.append(res)
            st.session_state["results"] = results
            st.session_state["bundles"] = bundles
            progress.progress(idx / len(job_targets), text=label)

        progress.progress(1.0, text="All jobs finished")
        log_box.empty()
        st.session_state["finished"] = True


    # ------------------------------------------------------- step 4: downloads

    results: list[JobResult] = st.session_state.get("results", [])
    done = [r for r in results if r.status == "done"]

    if st.session_state.get("finished") and results:
        st.divider()
        st.markdown('<div class="step-label">Step 5 &middot; Reports</div>', unsafe_allow_html=True)

        c1, c2, c3 = st.columns(3)
        c1.metric("Completed", len(done))
        c2.metric("Failed", len(results) - len(done))
        c3.metric("Total time", f"{round(sum(r.duration_s for r in results) / 60, 1)} min")

        if not done:
            st.error("Nothing completed, so there is nothing to download. Check the errors above.")
        else:
            stamp = datetime.now().strftime("%Y-%m-%d")
            bundles = st.session_state.get("bundles", {})

            def final_doc(r: JobResult) -> str:
                """One document: Claude's analysis plus the measured-data appendix."""
                b = bundles.get(r.target)
                if not b or not any(b.get(k) for k in ("html", "pagespeed", "gsc", "ga4")):
                    return r.markdown
                return report_builder.combine(b, r.markdown, r.target, r.command)

            if len(done) > 1:
                bundle_payload = [{
                    "name": f"{slugify(r.command)}__{slugify(r.target)}",
                    "md": final_doc(r),
                    "title": f"{r.command}  {r.target}",
                    "meta": {"Generated": stamp, "Tool": "Claude SEO v2.2.4", "Agency": "RankUno"},
                } for r in done]
                st.download_button(
                    f"Download all {len(done)} reports (ZIP, all four formats)",
                    data=exporters.build_bundle(bundle_payload),
                    file_name=f"seo-reports-{slugify(selected['command'])}-{stamp}.zip",
                    mime="application/zip",
                    type="primary",
                    use_container_width=True,
                )
                st.divider()

            for r in done:
                base = f"{slugify(r.command)}__{slugify(r.target)}"
                title = f"{selected['label']}: {r.target}"
                doc = final_doc(r)
                b = bundles.get(r.target, {})
                used = [n for n, k in (("HTML", "html"), ("PageSpeed", "pagespeed"),
                                       ("GSC", "gsc"), ("GA4", "ga4")) if b.get(k)]
                rng = b.get("date_range", {})
                meta = {"URL": r.target, "Command": r.command, "Generated": stamp,
                        "Data": ", ".join(used) or "Crawl only",
                        "Range": f"{rng.get('start_date', '')} to {rng.get('end_date', '')}"
                                 if used else "n/a",
                        "Tool": "Claude SEO v2.2.4", "Agency": "RankUno"}

                header = f"{r.target}   ({r.duration_s}s"
                header += f", {', '.join(used)})" if used else ")"

                with st.expander(header, expanded=len(done) == 1):
                    st.caption("One document: Claude's analysis with every measured figure "
                               "attached as a verifiable appendix.")
                    d1, d2, d3, d4 = st.columns(4)

                    d1.download_button("PDF", data=exporters.to_pdf(doc, title, meta),
                                       file_name=f"{base}.pdf", mime="application/pdf",
                                       key=f"pdf-{base}", use_container_width=True)
                    d2.download_button("Markdown", data=doc.encode("utf-8"),
                                       file_name=f"{base}.md", mime="text/markdown",
                                       key=f"md-{base}", use_container_width=True)
                    d3.download_button("Excel", data=exporters.to_xlsx(doc, title, meta),
                                       file_name=f"{base}.xlsx",
                                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                       key=f"xlsx-{base}", use_container_width=True)
                    d4.download_button("Word", data=exporters.to_docx(doc, title, meta),
                                       file_name=f"{base}.docx",
                                       mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                       key=f"docx-{base}", use_container_width=True)

                    st.markdown("---")
                    st.markdown(doc)

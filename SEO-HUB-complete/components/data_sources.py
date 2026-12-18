"""
components/data_sources.py

The block between the method dropdown and the Run button.

Layout follows the spec exactly: three checkboxes, then Date Range only when GSC
or GA4 is ticked, then the property dropdowns only for the sources selected.
Nothing appears that is not relevant to what has been ticked.
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlparse

import streamlit as st

from backend import cache, date_ranges as dr


def _domain(url: str) -> str:
    return (urlparse(url).netloc or url).lower().replace("www.", "")


def render(targets: list[str], credentials=None, enabled: bool = True) -> dict[str, Any]:
    st.markdown('<div class="step-label">Step 3 &middot; Select additional data sources</div>',
                unsafe_allow_html=True)
    st.caption("Anything ticked is measured first and sent to Claude with the audit, as a "
               "single request. Leave all three unticked to run on crawl analysis alone.")

    cfg: dict[str, Any] = {
        "html": True, "pagespeed": False, "gsc": False, "ga4": False,
        "gsc_property": None, "ga4_property_id": None,
        "gsc_page_scope": False,
        "date_range": dr.resolve(dr.DEFAULT_PRESET),
        "cache_ttl": None,
    }
    if not enabled:
        st.caption("Add a URL first.")
        return cfg

    c0, c1, c2, c3 = st.columns(4)
    cfg["html"] = c0.checkbox(
        "Page HTML", value=True,
        help="Fetches and parses the live page here, then hands Claude a local file. "
             "Headless Claude Code cannot reach the network, so leaving this off means "
             "no on-page analysis at all.")
    cfg["pagespeed"] = c1.checkbox("Google PageSpeed Insights", value=True)
    cfg["gsc"] = c2.checkbox("Google Search Console", value=False)
    cfg["ga4"] = c3.checkbox("Google Analytics 4", value=False)

    if not cfg["html"]:
        st.warning("Without Page HTML, Claude has no access to the page itself and the "
                   "report will cover measured API data only.")

    if not any([cfg["html"], cfg["pagespeed"], cfg["gsc"], cfg["ga4"]]):
        return cfg

    if cfg["pagespeed"] and not (os.environ.get("GOOGLE_API_KEY")
                                 or os.environ.get("PAGESPEED_API_KEY")):
        st.warning("No GOOGLE_API_KEY in .env. Keyless PageSpeed is capped at roughly 25 "
                   "requests per day and CrUX field data will not return at all, which means "
                   "no real LCP, INP or CLS.")

    needs_oauth = cfg["gsc"] or cfg["ga4"]
    if needs_oauth and credentials is None:
        st.error("Search Console and GA4 need a Google sign-in. Use the sidebar first.")
        cfg["gsc"] = cfg["ga4"] = False
        return cfg

    # ---------------------------------------------------------- date range
    if needs_oauth:
        st.markdown("**Date Range**")
        d1, d2 = st.columns([2, 3])
        preset = d1.selectbox("Preset", dr.PRESETS,
                              index=dr.PRESETS.index(dr.DEFAULT_PRESET),
                              label_visibility="collapsed")

        custom_start = custom_end = None
        if preset == "Custom Range":
            today = date.today()
            cc1, cc2 = st.columns(2)
            custom_start = cc1.date_input("Start date", value=today - timedelta(days=90),
                                          max_value=today)
            custom_end = cc2.date_input("End date", value=today - timedelta(days=1),
                                        max_value=today)

        try:
            rng = dr.resolve(preset, custom_start, custom_end)
            cfg["date_range"] = rng
            d2.caption(f"Queried window: **{rng['start_date']} to {rng['end_date']}** "
                       f"({rng['days']} days). Prior period for comparison: "
                       f"{rng['previous_start']} to {rng['previous_end']}.")
            for note in rng["notes"]:
                st.caption(note)
        except ValueError as exc:
            st.error(str(exc))
            cfg["gsc"] = cfg["ga4"] = False
            return cfg

        st.caption("Search Console is queried to about three days back and GA4 to yesterday, "
                   "since neither finalises data immediately. The exact window each API "
                   "answered is printed in the report.")

    # ------------------------------------------------- Search Console property
    if cfg["gsc"]:
        from backend import gsc_service

        sites = st.session_state.get("_gsc_sites")
        if sites is None:
            with st.spinner("Loading Search Console properties"):
                sites = gsc_service.list_sites(credentials)
                st.session_state["_gsc_sites"] = sites

        if not sites:
            st.error("No Search Console properties visible to this account. Check the signed-in "
                     "user has access, or re-authenticate.")
            cfg["gsc"] = False
        else:
            suggested = gsc_service.match_property(sites, targets[0]) if targets else None
            labels = [s["label"] for s in sites]
            idx = next((i for i, s in enumerate(sites) if s["property"] == suggested), 0)

            g1, g2 = st.columns([3, 2])
            pick = g1.selectbox("Search Console Property", labels, index=idx)
            cfg["gsc_property"] = sites[labels.index(pick)]["property"]

            cfg["gsc_page_scope"] = g2.selectbox(
                "Scope", ["Site-wide", "This URL only"], index=0,
                help="Site-wide suits /seo audit. This URL only suits /seo page.",
            ) == "This URL only"

            if suggested and cfg["gsc_property"] != suggested:
                st.caption(f"Auto-match was `{suggested}`. You have overridden it.")
            elif not suggested and targets:
                st.caption(f"No property auto-matched {_domain(targets[0])}. "
                           "Confirm the selection above covers this URL.")

    # ------------------------------------------------------- GA4 property
    if cfg["ga4"]:
        from backend import ga4 as ga4_mod

        props = st.session_state.get("_ga4_props")
        if props is None:
            with st.spinner("Loading GA4 properties"):
                props = ga4_mod.list_properties(credentials)
                st.session_state["_ga4_props"] = props

        if props:
            labels = [p["label"] for p in props]
            first = _domain(targets[0]).split(".")[0] if targets else ""
            guess = next((i for i, p in enumerate(props)
                          if first and first in p["name"].lower()), 0)
            pick = st.selectbox("GA4 Property", labels, index=guess)
            cfg["ga4_property_id"] = props[labels.index(pick)]["id"]
        else:
            st.info("Could not list GA4 properties. Enable the Google Analytics Admin API in "
                    "Cloud Console, or paste the numeric property ID below.")
            manual = st.text_input("GA4 Property ID", placeholder="123456789",
                                   value=os.environ.get("GA4_PROPERTY_ID", ""))
            cfg["ga4_property_id"] = manual.strip() or None
            if not cfg["ga4_property_id"]:
                cfg["ga4"] = False

    # --------------------------------------------------------------- cache
    with st.expander("Cache settings", expanded=False):
        stats = cache.stats()
        st.caption(f"{stats['files']} cached responses, {stats['size_mb']} MB, in {stats['dir']}")
        hours = st.slider("Reuse responses newer than (hours)", 0, 48,
                          int(cache.DEFAULT_TTL_SECONDS / 3600),
                          help="0 disables the cache and forces fresh API calls.")
        cfg["cache_ttl"] = hours * 3600
        if st.button("Clear cache"):
            st.success(f"Cleared {cache.clear()} files.")

    return cfg

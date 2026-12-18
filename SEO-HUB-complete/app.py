"""
RankUno SEO / GEO Hub

Router only. Two dashboards sit behind the sidebar switch:

  claude-seo-hub   claude_seo_hub.render()   the original app, unchanged
  geo-seo-hub      geo_seo_hub.render()      the GEO dashboard

Both engines stay in their own folders and are never copied or edited:

  ../claude-seo-main        Claude SEO plugin
  ../geo-seo-claude-main    GEO SEO skill

Run with:  streamlit run app.py
"""

from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="SEO / GEO Hub", page_icon="🔎", layout="wide")

# Shared styling. Lifted verbatim from the original app so both dashboards
# render with the same typography, spacing and step labels.
st.markdown("""
<style>
  .block-container { padding-top: 2rem; max-width: 1200px; }
  .step-label { font-size: 0.78rem; letter-spacing: .08em; text-transform: uppercase;
                color: #8b8b8b; font-weight: 600; margin-bottom: .25rem; }
  .cmd-help { font-size: .85rem; color: #9a9a9a; margin-top: -.4rem; }
  div[data-testid="stMetricValue"] { font-size: 1.35rem; }
</style>
""", unsafe_allow_html=True)


with st.sidebar:
    st.subheader("SEO HUB")
    page = st.radio(
    "Application",
    [
        "claude-seo-hub",
        "geo-seo-hub",
        "Live Fetch Status",
    ],
    index=0,
    label_visibility="collapsed",
    key="hub_page",
    )

    st.divider()


def _fail(name: str, exc: Exception):
    """One readable message instead of a traceback in the page body."""
    st.error(f"The {name} dashboard could not start.")
    st.caption(f"{type(exc).__name__}: {exc}")
    st.caption("Run `python verify_setup.py` from this folder to see what is missing.")



if page == "claude-seo-hub":
    try:
        import claude_seo_hub
        claude_seo_hub.render()
    except Exception as exc:
        _fail("Claude SEO Hub", exc)

elif page == "geo-seo-hub":
    try:
        import geo_seo_hub
        geo_seo_hub.render()
    except Exception as exc:
        _fail("GEO SEO Hub", exc)

elif page == "Live Fetch Status":
    try:
        from live_fetch_status import render_live_fetch_status
        render_live_fetch_status()
    except Exception as exc:
        _fail("Live Fetch Status", exc)


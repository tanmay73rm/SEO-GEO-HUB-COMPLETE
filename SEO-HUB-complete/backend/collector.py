"""
backend/collector.py

Runs the selected sources in parallel, caches each one, and merges everything
into a single structured object.

Failure of one source never stops the others. Whatever succeeded is kept, and
what failed is recorded in `errors` so the report can say "unassessed" rather
than quietly presenting a partial picture as a complete one.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Callable

import pandas as pd

from backend import cache, fetcher, ga4 as ga4_mod, gsc_service, pagespeed


def _df_to_records(obj: Any, limit: int | None = None) -> Any:
    """DataFrames become plain records so the whole bundle is JSON-serialisable."""
    if isinstance(obj, pd.DataFrame):
        if obj.empty:
            return []
        d = obj.head(limit) if limit else obj
        d = d.copy()
        for c in d.columns:
            if pd.api.types.is_datetime64_any_dtype(d[c]):
                d[c] = d[c].dt.strftime("%Y-%m-%d")
        return d.to_dict(orient="records")
    if isinstance(obj, dict):
        return {k: _df_to_records(v, limit) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_df_to_records(v, limit) for v in obj]
    return obj


def collect(
    url: str,
    date_range: dict[str, Any],
    *,
    want_html: bool = True,
    want_pagespeed: bool = False,
    want_gsc: bool = False,
    want_ga4: bool = False,
    credentials=None,
    gsc_property: str | None = None,
    ga4_property_id: str | None = None,
    gsc_page_scope: bool = False,
    api_key: str | None = None,
    cache_ttl: int | None = None,
    on_step: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Returns the merged bundle. Every requested source runs concurrently, so the
    wall time is roughly the slowest single source rather than their sum.
    """
    def step(msg: str) -> None:
        if on_step:
            on_step(msg)

    bundle: dict[str, Any] = {
        "url": url,
        "collected_at": datetime.now().isoformat(timespec="seconds"),
        "date_range": date_range,
        "requested": {"html": want_html, "pagespeed": want_pagespeed,
                      "gsc": want_gsc, "ga4": want_ga4},
        "html": None,
        "pagespeed": None,
        "gsc": None,
        "ga4": None,
        "errors": [],
        "cache_hits": [],
    }

    jobs: dict[str, Callable[[], Any]] = {}

    if want_html:
        # Fetched here, not by Claude. Headless Claude Code has restricted
        # network egress, so any model-side fetch fails regardless of prompting.
        def _html():
            key = cache.make_key("html", url)
            val, hit = cache.cached(key, lambda: fetcher.get_page(url), ttl=cache_ttl)
            return val, hit
        jobs["html"] = _html

    if want_pagespeed:
        def _psi():
            key = cache.make_key("psi", url, date_range["start_date"][:7])
            val, hit = cache.cached(key, lambda: pagespeed.full_report(url, api_key=api_key),
                                    ttl=cache_ttl)
            return val, hit
        jobs["pagespeed"] = _psi

    if want_gsc:
        if credentials is None or not gsc_property:
            bundle["errors"].append(
                "Search Console: skipped. Not signed in, or no property selected.")
        else:
            def _gsc():
                key = cache.make_key("gsc", gsc_property, date_range["start_date"],
                                     date_range["end_date"], url if gsc_page_scope else "site")
                val, hit = cache.cached(key, lambda: gsc_service.pull(
                    credentials, gsc_property, date_range,
                    page_filter=url if gsc_page_scope else None), ttl=cache_ttl)
                return val, hit
            jobs["gsc"] = _gsc

    if want_ga4:
        if credentials is None or not ga4_property_id:
            bundle["errors"].append("GA4: skipped. Not signed in, or no property selected.")
        else:
            def _ga4():
                key = cache.make_key("ga4", ga4_property_id, date_range["start_date"],
                                     date_range["end_date"])
                val, hit = cache.cached(key, lambda: ga4_mod.pull(
                    credentials, ga4_property_id, date_range), ttl=cache_ttl)
                return val, hit
            jobs["ga4"] = _ga4

    if not jobs:
        step("no sources selected")
        return bundle

    step(f"querying {', '.join(jobs)} in parallel")

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {name: pool.submit(fn) for name, fn in jobs.items()}
        for name, fut in futures.items():
            try:
                value, was_cached = fut.result()
                bundle[name] = value
                if was_cached:
                    bundle["cache_hits"].append(name)
                if isinstance(value, dict) and value.get("ok") is False:
                    bundle["errors"].append(f"{name}: {value.get('error', 'no data returned')}")
            except Exception as exc:  # noqa: BLE001
                msg = str(exc)
                if "insufficient" in msg.lower() or "scope" in msg.lower():
                    msg += ("  Add https://www.googleapis.com/auth/analytics.readonly to "
                            "auth.py SCOPES, delete token.json, sign in again.")
                bundle["errors"].append(f"{name}: {type(exc).__name__}: {msg[:400]}")
                step(f"{name} failed, continuing with the rest")

    step("collection complete")
    return bundle


def to_json_payload(bundle: dict[str, Any], row_limit: int = 40) -> dict[str, Any]:
    """
    The single structured object described in the spec. DataFrames are flattened
    to records and long tables are truncated so one prompt stays within budget.
    """
    return {
        "url": bundle["url"],
        "collected_at": bundle["collected_at"],
        "date_range": {
            "start_date": bundle["date_range"]["start_date"],
            "end_date": bundle["date_range"]["end_date"],
            "preset": bundle["date_range"]["preset"],
            "days": bundle["date_range"]["days"],
            "notes": bundle["date_range"].get("notes", []),
        },
        "html": {k: v for k, v in (bundle.get("html") or {}).items() if k != "raw_html"},
        "pagespeed": _df_to_records(bundle.get("pagespeed"), row_limit) or {},
        "gsc": _df_to_records(bundle.get("gsc"), row_limit) or {},
        "ga4": _df_to_records(bundle.get("ga4"), row_limit) or {},
        "errors": bundle.get("errors", []),
    }

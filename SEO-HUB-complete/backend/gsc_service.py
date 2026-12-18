"""
backend/gsc_service.py

Search Console: Search Analytics, Sitemaps, URL Inspection.

An honest note about scope, because the feature spec asks for more than the API
exposes. The Search Console API surfaces exactly three things:

  searchanalytics   clicks, impressions, CTR, position by dimension
  sitemaps          submitted sitemaps and their processing status
  urlInspection     per-URL index status, canonical, crawl info, rich results

There is NO API for Index Coverage, Crawl Stats, Manual Actions, Security
Issues, Page Experience or the Core Web Vitals report. Those exist only in the
web interface. Rather than fabricate them, this module reports them as
web-interface-only, and URL Inspection is used to recover index status and rich
results for the specific URL being audited, which is the closest real substitute.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlparse

import pandas as pd

from backend import date_ranges as dr

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"

UNAVAILABLE_VIA_API = [
    "Index Coverage report", "Crawl Statistics", "Manual Actions",
    "Security Issues", "Page Experience report", "Core Web Vitals report",
    "Rich Results aggregate report", "Enhancements reports",
]


def get_service(credentials):
    from googleapiclient.discovery import build
    return build("searchconsole", "v1", credentials=credentials, cache_discovery=False)


def list_sites(credentials) -> list[dict[str, str]]:
    try:
        resp = get_service(credentials).sites().list().execute()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for s in resp.get("siteEntry", []):
        url = s.get("siteUrl", "")
        kind = "domain" if url.startswith("sc-domain:") else "url-prefix"
        display = url.replace("sc-domain:", "") + ("  (Domain Property)" if kind == "domain" else "")
        out.append({"property": url, "permission": s.get("permissionLevel", ""),
                    "kind": kind, "label": display})
    return sorted(out, key=lambda x: (x["kind"] != "domain", x["property"]))


def match_property(sites: list[dict], url: str) -> str | None:
    """Pick the property covering a URL so the user rarely has to choose."""
    host = (urlparse(url).netloc or "").lower().replace("www.", "")
    if not host:
        return None
    for s in sites:
        if s["kind"] == "domain" and \
                s["property"].split(":", 1)[-1].lower().replace("www.", "") == host:
            return s["property"]
    prefixes = [s["property"] for s in sites if s["kind"] == "url-prefix"
                and (urlparse(s["property"]).netloc or "").lower().replace("www.", "") == host]
    return max(prefixes, key=len) if prefixes else None


# ------------------------------------------------------------------ querying

def _rows_to_frame(rows: list[dict], dims: list[str]) -> pd.DataFrame:
    recs = []
    for r in rows:
        rec = {d: r["keys"][i] for i, d in enumerate(dims)}
        rec["clicks"] = r.get("clicks", 0)
        rec["impressions"] = r.get("impressions", 0)
        rec["ctr"] = round(r.get("ctr", 0) * 100, 2)
        rec["position"] = round(r.get("position", 0), 1)
        recs.append(rec)
    return pd.DataFrame(recs, columns=dims + ["clicks", "impressions", "ctr", "position"])


def _query(service, prop: str, start: str, end: str, dims: list[str],
           limit: int = 250, filters: list[dict] | None = None,
           search_type: str = "web") -> pd.DataFrame:
    body: dict[str, Any] = {"startDate": start, "endDate": end, "dimensions": dims,
                            "rowLimit": limit, "type": search_type}
    if filters:
        body["dimensionFilterGroups"] = [{"filters": filters}]
    try:
        rows = service.searchanalytics().query(siteUrl=prop, body=body).execute().get("rows", [])
    except Exception:  # noqa: BLE001
        rows = []
    return _rows_to_frame(rows, dims)


def _totals(service, prop: str, start: str, end: str,
            filters: list[dict] | None = None) -> dict[str, float]:
    df = _query(service, prop, start, end, [], limit=1, filters=filters)
    if df.empty:
        return {}
    r = df.iloc[0]
    return {"clicks": float(r["clicks"]), "impressions": float(r["impressions"]),
            "ctr": float(r["ctr"]), "position": float(r["position"])}


def _movers(current: pd.DataFrame, previous: pd.DataFrame,
            key: str = "query", top: int = 20) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rising and declining, by absolute click change against the prior window."""
    if current.empty:
        return pd.DataFrame(), pd.DataFrame()
    prev = previous[[key, "clicks", "position"]].rename(
        columns={"clicks": "prev_clicks", "position": "prev_position"}) \
        if not previous.empty else pd.DataFrame(columns=[key, "prev_clicks", "prev_position"])

    m = current.merge(prev, on=key, how="left").fillna({"prev_clicks": 0, "prev_position": 0})
    m["click_change"] = (m["clicks"] - m["prev_clicks"]).round(0)
    m["position_change"] = m.apply(
        lambda r: round(r["prev_position"] - r["position"], 1) if r["prev_position"] else None, axis=1)

    rising = m[m["click_change"] > 0].sort_values("click_change", ascending=False).head(top)
    declining = m[m["click_change"] < 0].sort_values("click_change").head(top)
    return rising, declining


def list_sitemaps(credentials, prop: str) -> pd.DataFrame:
    try:
        resp = get_service(credentials).sitemaps().list(siteUrl=prop).execute()
    except Exception:  # noqa: BLE001
        return pd.DataFrame()
    recs = []
    for s in resp.get("sitemap", []):
        counts = {c.get("type"): int(c.get("submitted", 0)) for c in s.get("contents", [])}
        recs.append({
            "sitemap": s.get("path", ""),
            "type": s.get("type", ""),
            "last_submitted": (s.get("lastSubmitted") or "")[:10],
            "last_downloaded": (s.get("lastDownloaded") or "")[:10],
            "is_pending": s.get("isPending", False),
            "has_errors": s.get("errors", 0) not in (0, "0"),
            "warnings": s.get("warnings", 0),
            "submitted_urls": counts.get("web", 0),
        })
    return pd.DataFrame(recs)


def inspect_url(credentials, prop: str, url: str) -> dict[str, Any]:
    """Real index status for one URL. The closest API substitute for Index Coverage."""
    try:
        resp = get_service(credentials).urlInspection().index().inspect(body={
            "inspectionUrl": url, "siteUrl": prop, "languageCode": "en-US"}).execute()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:300]}

    idx = resp.get("inspectionResult", {}).get("indexStatusResult", {})
    mobile = resp.get("inspectionResult", {}).get("mobileUsabilityResult", {})
    rich = resp.get("inspectionResult", {}).get("richResultsResult", {})
    return {
        "ok": True,
        "verdict": idx.get("verdict"),
        "coverage_state": idx.get("coverageState"),
        "indexing_state": idx.get("indexingState"),
        "robots_txt_state": idx.get("robotsTxtState"),
        "page_fetch_state": idx.get("pageFetchState"),
        "last_crawl": (idx.get("lastCrawlTime") or "")[:10],
        "crawled_as": idx.get("crawledAs"),
        "google_canonical": idx.get("googleCanonical"),
        "user_canonical": idx.get("userCanonical"),
        "canonical_mismatch": bool(idx.get("googleCanonical") and idx.get("userCanonical")
                                   and idx["googleCanonical"] != idx["userCanonical"]),
        "sitemaps": idx.get("sitemap", []),
        "referring_urls": idx.get("referringUrls", [])[:10],
        "mobile_usability": mobile.get("verdict"),
        "rich_results": rich.get("verdict"),
        "rich_result_types": [d.get("richResultType") for d in rich.get("detectedItems", [])],
    }


# --------------------------------------------------------------- entry point

def pull(credentials, prop: str, date_range: dict[str, Any],
         page_filter: str | None = None, row_limit: int = 250,
         inspect: bool = True, parallel: bool = True) -> dict[str, Any]:
    """
    Everything the report needs, using the shared date range clamped to what
    Search Console can answer.
    """
    service = get_service(credentials)
    start, end = dr.for_gsc(date_range)
    prev_start, prev_end = dr.previous_for(start, end)

    filters = [{"dimension": "page", "operator": "equals", "expression": page_filter}] \
        if page_filter else None

    tasks = {
        "totals": lambda: _totals(service, prop, start, end, filters),
        "totals_prev": lambda: _totals(service, prop, prev_start, prev_end, filters),
        "queries": lambda: _query(service, prop, start, end, ["query"], row_limit, filters),
        "queries_prev": lambda: _query(service, prop, prev_start, prev_end, ["query"], row_limit, filters),
        "pages": lambda: (pd.DataFrame() if page_filter else
                          _query(service, prop, start, end, ["page"], row_limit)),
        "pages_prev": lambda: (pd.DataFrame() if page_filter else
                               _query(service, prop, prev_start, prev_end, ["page"], row_limit)),
        "devices": lambda: _query(service, prop, start, end, ["device"], 10, filters),
        "countries": lambda: _query(service, prop, start, end, ["country"], 25, filters),
        "search_appearance": lambda: _query(service, prop, start, end, ["searchAppearance"], 25, filters),
        "dates": lambda: _query(service, prop, start, end, ["date"], 600, filters),
        "sitemaps": lambda: list_sitemaps(credentials, prop),
    }
    if inspect and page_filter:
        tasks["inspection"] = lambda: inspect_url(credentials, prop, page_filter)

    results: dict[str, Any] = {}
    if parallel:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = {k: pool.submit(fn) for k, fn in tasks.items()}
            for k, fut in futures.items():
                try:
                    results[k] = fut.result()
                except Exception:  # noqa: BLE001
                    results[k] = pd.DataFrame() if k not in ("totals", "totals_prev", "inspection") else {}
    else:
        for k, fn in tasks.items():
            try:
                results[k] = fn()
            except Exception:  # noqa: BLE001
                results[k] = pd.DataFrame()

    totals, previous = results.get("totals", {}), results.get("totals_prev", {})
    deltas = {}
    for k in ("clicks", "impressions", "ctr", "position"):
        before, now = previous.get(k), totals.get(k)
        if before and now is not None:
            deltas[k] = round((now - before) / before * 100, 1)

    dates = results.get("dates", pd.DataFrame())
    if not dates.empty:
        dates["date"] = pd.to_datetime(dates["date"])
        dates = dates.sort_values("date")

    queries = results.get("queries", pd.DataFrame())
    rising, declining = _movers(queries, results.get("queries_prev", pd.DataFrame()), "query")

    pages = results.get("pages", pd.DataFrame())
    best_pages = worst_pages = pd.DataFrame()
    if not pages.empty:
        vis = pages[pages["impressions"] >= 50]
        best_pages = vis.sort_values("clicks", ascending=False).head(20)
        # Genuine underperformance: seen a lot, clicked rarely.
        worst_pages = vis[vis["clicks"] <= vis["clicks"].median()] \
            .sort_values("impressions", ascending=False).head(20)

    quick_wins = pd.DataFrame()
    if not queries.empty:
        qw = queries[(queries["position"] >= 4) & (queries["position"] <= 20) &
                     (queries["impressions"] >= 20)].copy()
        if not qw.empty:
            qw["click_upside"] = (qw["impressions"] * 0.28 - qw["clicks"]).round(0)
            quick_wins = qw.sort_values("click_upside", ascending=False).head(30)

    return {
        "ok": bool(totals) or not queries.empty,
        "property": prop,
        "scope": "page" if page_filter else "site",
        "page_filter": page_filter,
        "period": f"{start} to {end}",
        "start_date": start, "end_date": end,
        "previous_period": f"{prev_start} to {prev_end}",
        "totals": totals, "previous": previous, "delta_pct": deltas,
        "queries": queries,
        "rising_queries": rising, "declining_queries": declining,
        "quick_wins": quick_wins,
        "pages": pages, "best_pages": best_pages, "worst_pages": worst_pages,
        "devices": results.get("devices", pd.DataFrame()),
        "countries": results.get("countries", pd.DataFrame()),
        "search_appearance": results.get("search_appearance", pd.DataFrame()),
        "dates": dates,
        "sitemaps": results.get("sitemaps", pd.DataFrame()),
        "inspection": results.get("inspection"),
        "not_available_via_api": UNAVAILABLE_VIA_API,
    }

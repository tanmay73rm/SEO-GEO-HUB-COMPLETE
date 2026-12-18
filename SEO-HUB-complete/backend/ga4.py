"""
backend/ga4.py

GA4 Data API v1beta.

Two traps this module handles for you:

  1. The metric is keyEvents, not conversions. Google renamed it, and the old
     name errors out on any property migrated after 2024. There is a fallback so
     older properties still work.
  2. Today is always partial. Every range ends yesterday at the latest, which is
     handled centrally in date_ranges.py.

Reports are filtered to Organic Search unless stated otherwise, because blended
traffic tells you nothing about SEO. channel_mix is the deliberate exception so
organic share is visible.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pandas as pd

from backend import date_ranges as dr

SCOPES = ["https://www.googleapis.com/auth/analytics.readonly"]
ORGANIC_GROUPS = ("Organic Search",)

CORE_METRICS = ["sessions", "totalUsers", "newUsers", "screenPageViews",
                "engagedSessions", "engagementRate", "averageSessionDuration",
                "bounceRate", "eventCount"]


def _client(credentials):
    from google.analytics.data_v1beta import BetaAnalyticsDataClient
    return BetaAnalyticsDataClient(credentials=credentials)


def _prop(property_id: str) -> str:
    pid = str(property_id).strip()
    return pid if pid.startswith("properties/") else f"properties/{pid}"


def _organic_filter():
    from google.analytics.data_v1beta.types import Filter, FilterExpression
    return FilterExpression(filter=Filter(
        field_name="sessionDefaultChannelGroup",
        in_list_filter=Filter.InListFilter(values=list(ORGANIC_GROUPS))))


def _run(credentials, property_id: str, dimensions: list[str], metrics: list[str],
         start: str, end: str, limit: int = 100, organic_only: bool = True,
         order_by_metric: str | None = None) -> pd.DataFrame:
    from google.analytics.data_v1beta.types import (
        DateRange, Dimension, Metric, MetricOrderBy, OrderBy, RunReportRequest)

    req = RunReportRequest(
        property=_prop(property_id),
        dimensions=[Dimension(name=d) for d in dimensions],
        metrics=[Metric(name=m) for m in metrics],
        date_ranges=[DateRange(start_date=start, end_date=end)],
        limit=limit,
    )
    if organic_only:
        req.dimension_filter = _organic_filter()
    if order_by_metric:
        req.order_bys = [OrderBy(metric=MetricOrderBy(metric_name=order_by_metric), desc=True)]

    resp = _client(credentials).run_report(req)
    rows = []
    for row in resp.rows:
        rec = {d: row.dimension_values[i].value for i, d in enumerate(dimensions)}
        for i, m in enumerate(metrics):
            raw = row.metric_values[i].value
            try:
                rec[m] = float(raw) if "." in raw else int(raw)
            except (TypeError, ValueError):
                rec[m] = raw
        rows.append(rec)
    return pd.DataFrame(rows, columns=dimensions + metrics)


def _run_safe(credentials, property_id, dimensions, metrics, start, end, **kw) -> pd.DataFrame:
    """
    Drop metrics the property rejects rather than losing the whole report.
    Covers keyEvents vs conversions and any missing ecommerce metric.
    """
    try:
        return _run(credentials, property_id, dimensions, metrics, start, end, **kw)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        retry = [m for m in metrics if m not in msg]
        if "keyEvents" in msg and "conversions" not in metrics:
            retry = [("conversions" if m == "keyEvents" else m) for m in metrics]
        if retry and retry != metrics:
            try:
                if kw.get("order_by_metric") not in retry:
                    kw.pop("order_by_metric", None)
                return _run(credentials, property_id, dimensions, retry, start, end, **kw)
            except Exception:  # noqa: BLE001
                pass
        return pd.DataFrame()


def list_properties(credentials) -> list[dict[str, str]]:
    try:
        from google.analytics.admin_v1beta import AnalyticsAdminServiceClient
    except ImportError:
        return []
    try:
        client = AnalyticsAdminServiceClient(credentials=credentials)
        out = []
        for summary in client.list_account_summaries():
            for p in summary.property_summaries:
                pid = p.property.split("/")[-1]
                out.append({"id": pid, "name": p.display_name,
                            "account": summary.display_name,
                            "label": f"{p.display_name}  ({pid})"})
        return sorted(out, key=lambda x: x["name"].lower())
    except Exception:  # noqa: BLE001
        return []


# ------------------------------------------------------------------- reports

def overview(credentials, property_id: str, start: str, end: str) -> dict[str, Any]:
    metrics = CORE_METRICS + ["keyEvents"]
    cur_df = _run_safe(credentials, property_id, [], metrics, start, end, limit=1)
    p_start, p_end = dr.previous_for(start, end)
    prev_df = _run_safe(credentials, property_id, [], metrics, p_start, p_end, limit=1)

    def as_dict(df: pd.DataFrame) -> dict[str, float]:
        return {c: float(df[c].iloc[0]) for c in df.columns} if not df.empty else {}

    current, previous = as_dict(cur_df), as_dict(prev_df)
    deltas = {}
    for k, v in current.items():
        before = previous.get(k)
        deltas[k] = round((v - before) / before * 100, 1) if before else None

    returning = None
    if "totalUsers" in current and "newUsers" in current:
        returning = max(current["totalUsers"] - current["newUsers"], 0)

    return {"period": f"{start} to {end}", "previous_period": f"{p_start} to {p_end}",
            "current": current, "previous": previous, "delta_pct": deltas,
            "returning_users": returning}


def pull(credentials, property_id: str, date_range: dict[str, Any],
         parallel: bool = True) -> dict[str, Any]:
    """Every GA4 section the report needs, in one call."""
    start, end = dr.for_ga4(date_range)
    base = dict(credentials=credentials, property_id=property_id, start=start, end=end)

    tasks = {
        "overview": lambda: overview(credentials, property_id, start, end),
        "dates": lambda: _run_safe(**base, dimensions=["date"],
                                   metrics=["sessions", "totalUsers", "engagedSessions", "keyEvents"],
                                   limit=500),
        "landing_pages": lambda: _run_safe(**base, dimensions=["landingPagePlusQueryString"],
                                           metrics=["sessions", "totalUsers", "engagementRate",
                                                    "averageSessionDuration", "bounceRate", "keyEvents"],
                                           limit=50, order_by_metric="sessions"),
        "top_pages": lambda: _run_safe(**base, dimensions=["pagePath"],
                                       metrics=["screenPageViews", "totalUsers",
                                                "averageSessionDuration"],
                                       limit=50, order_by_metric="screenPageViews"),
        "channels": lambda: _run_safe(**base, dimensions=["sessionDefaultChannelGroup"],
                                      metrics=["sessions", "totalUsers", "engagementRate", "keyEvents"],
                                      limit=25, organic_only=False, order_by_metric="sessions"),
        "source_medium": lambda: _run_safe(**base, dimensions=["sessionSourceMedium"],
                                           metrics=["sessions", "engagementRate", "keyEvents"],
                                           limit=30, organic_only=False, order_by_metric="sessions"),
        "campaigns": lambda: _run_safe(**base, dimensions=["sessionCampaignName"],
                                       metrics=["sessions", "keyEvents"],
                                       limit=20, organic_only=False, order_by_metric="sessions"),
        "countries": lambda: _run_safe(**base, dimensions=["country"],
                                       metrics=["sessions", "engagementRate", "keyEvents"],
                                       limit=25, order_by_metric="sessions"),
        "cities": lambda: _run_safe(**base, dimensions=["city"],
                                    metrics=["sessions", "engagementRate"],
                                    limit=25, order_by_metric="sessions"),
        "devices": lambda: _run_safe(**base, dimensions=["deviceCategory"],
                                     metrics=["sessions", "engagementRate", "bounceRate", "keyEvents"],
                                     limit=10, order_by_metric="sessions"),
        "browsers": lambda: _run_safe(**base, dimensions=["browser"],
                                      metrics=["sessions", "engagementRate"],
                                      limit=15, order_by_metric="sessions"),
        "operating_systems": lambda: _run_safe(**base, dimensions=["operatingSystem"],
                                               metrics=["sessions", "engagementRate"],
                                               limit=15, order_by_metric="sessions"),
        "events": lambda: _run_safe(**base, dimensions=["eventName"],
                                    metrics=["eventCount", "totalUsers"],
                                    limit=30, order_by_metric="eventCount"),
        "ecommerce": lambda: _run_safe(**base, dimensions=[],
                                       metrics=["totalRevenue", "transactions",
                                                "purchaseRevenue", "ecommercePurchases"],
                                       limit=1),
    }

    out: dict[str, Any] = {}
    if parallel:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = {k: pool.submit(fn) for k, fn in tasks.items()}
            for k, fut in futures.items():
                try:
                    out[k] = fut.result()
                except Exception:  # noqa: BLE001
                    out[k] = {} if k == "overview" else pd.DataFrame()
    else:
        for k, fn in tasks.items():
            try:
                out[k] = fn()
            except Exception:  # noqa: BLE001
                out[k] = {} if k == "overview" else pd.DataFrame()

    dates = out.get("dates", pd.DataFrame())
    if not dates.empty and "date" in dates.columns:
        dates["date"] = pd.to_datetime(dates["date"], format="%Y%m%d", errors="coerce")
        out["dates"] = dates.sort_values("date")

    eco = out.get("ecommerce", pd.DataFrame())
    out["has_ecommerce"] = bool(not eco.empty and
                                any(float(eco[c].iloc[0] or 0) > 0 for c in eco.columns))

    channels = out.get("channels", pd.DataFrame())
    out["organic_share_pct"] = None
    if not channels.empty and "sessions" in channels.columns:
        total = channels["sessions"].sum()
        org = channels.loc[channels["sessionDefaultChannelGroup"] == "Organic Search",
                           "sessions"].sum()
        if total:
            out["organic_share_pct"] = round(org / total * 100, 1)

    out.update({"ok": bool(out.get("overview", {}).get("current")),
                "property_id": str(property_id),
                "period": f"{start} to {end}",
                "start_date": start, "end_date": end})
    return out

"""
backend/pagespeed.py

PageSpeed Insights v5 (lab) + Chrome UX Report (field).

Both are free and key-only, no OAuth. The key is what fixes the rate limit:
unauthenticated PSI allows roughly 25 requests per day per IP, a keyed project
allows 25,000. CrUX will not answer at all without one.

Lab and field data are kept in separate branches on purpose. A Lighthouse score
is a simulation on a throttled virtual device; CrUX is what real Chrome users
experienced. Reporting the first as the second is the most common way a
performance section becomes indefensible.
"""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import requests

PSI_ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
CRUX_ENDPOINT = "https://chromeuxreport.googleapis.com/v1/records:queryRecord"

# Google's published Core Web Vitals thresholds, p75.
THRESHOLDS = {
    "largest_contentful_paint": (2500, 4000, "ms", "LCP"),
    "interaction_to_next_paint": (200, 500, "ms", "INP"),
    "cumulative_layout_shift": (0.10, 0.25, "", "CLS"),
    "first_contentful_paint": (1800, 3000, "ms", "FCP"),
    "experimental_time_to_first_byte": (800, 1800, "ms", "TTFB"),
}

# Lab audits the spec asks for by name.
LAB_METRIC_AUDITS = {
    "first-contentful-paint": "FCP",
    "largest-contentful-paint": "LCP",
    "cumulative-layout-shift": "CLS",
    "total-blocking-time": "TBT",
    "speed-index": "Speed Index",
    "interactive": "Time to Interactive",
    "server-response-time": "TTFB",
    "max-potential-fid": "Max Potential FID",
}


def get_api_key(explicit: str | None = None) -> str | None:
    return explicit or os.environ.get("GOOGLE_API_KEY") or os.environ.get("PAGESPEED_API_KEY")


def rate_bucket(metric: str, p75: float) -> str:
    if metric not in THRESHOLDS:
        return "unknown"
    good, poor, _, _ = THRESHOLDS[metric]
    if p75 <= good:
        return "good"
    if p75 <= poor:
        return "needs improvement"
    return "poor"


# ------------------------------------------------------------------ lab data

def run_psi(url: str, api_key: str, strategy: str = "mobile",
            timeout: int = 120, retries: int = 2) -> dict[str, Any]:
    params = [("url", url), ("key", api_key), ("strategy", strategy)]
    params += [("category", c) for c in
               ("PERFORMANCE", "ACCESSIBILITY", "BEST_PRACTICES", "SEO")]

    last_err = ""
    for attempt in range(retries + 1):
        try:
            r = requests.get(PSI_ENDPOINT, params=params, timeout=timeout)
            if r.status_code == 429:
                last_err = ("rate limit exceeded (429). Without GOOGLE_API_KEY, PSI allows "
                            "about 25 requests per day per IP.")
                time.sleep(5 * (attempt + 1))
                continue
            if r.status_code != 200:
                try:
                    body = r.json().get("error", {}).get("message", r.text[:200])
                except ValueError:
                    body = r.text[:200]
                return {"ok": False, "strategy": strategy, "error": f"HTTP {r.status_code}: {body}"}
            return {"ok": True, "strategy": strategy, "raw": r.json()}
        except requests.RequestException as exc:
            last_err = str(exc)
            time.sleep(3)
    return {"ok": False, "strategy": strategy, "error": last_err or "unknown failure"}


def parse_psi(payload: dict) -> dict[str, Any]:
    lh = payload.get("lighthouseResult", {})
    cats = lh.get("categories", {})
    audits = lh.get("audits", {})

    scores = {}
    for key, label in [("performance", "Performance"), ("accessibility", "Accessibility"),
                       ("best-practices", "Best Practices"), ("seo", "SEO")]:
        val = cats.get(key, {}).get("score")
        scores[label] = round(val * 100) if isinstance(val, (int, float)) else None

    lab_metrics = {}
    for audit_id, label in LAB_METRIC_AUDITS.items():
        a = audits.get(audit_id, {})
        if a.get("numericValue") is not None or a.get("displayValue"):
            lab_metrics[label] = {
                "display": a.get("displayValue", ""),
                "numeric": a.get("numericValue"),
                "unit": a.get("numericUnit", ""),
                "score": a.get("score"),
            }

    opportunities, diagnostics, passed, failed = [], [], [], []
    for audit_id, a in audits.items():
        mode = a.get("scoreDisplayMode")
        score = a.get("score")
        title = a.get("title", audit_id)
        details = a.get("details", {}) or {}
        savings = details.get("overallSavingsMs")

        if mode in ("notApplicable", "manual", "informative") and details.get("type") != "opportunity":
            if details.get("type") != "opportunity" and score is None:
                diagnostics.append({"audit": title, "value": a.get("displayValue", "")})
            continue

        if details.get("type") == "opportunity" and savings and savings > 50:
            opportunities.append({
                "audit": title,
                "savings_ms": round(savings),
                "savings_bytes": details.get("overallSavingsBytes"),
                "description": (a.get("description") or "").split(". ")[0],
            })

        if score is None:
            continue
        record = {"audit": title, "score": round(score * 100),
                  "value": a.get("displayValue", "")}
        (passed if score >= 0.9 else failed).append(record)

    opportunities.sort(key=lambda x: -x["savings_ms"])
    failed.sort(key=lambda x: x["score"])

    return {
        "scores": scores,
        "lab_metrics": lab_metrics,
        "opportunities": opportunities[:20],
        "diagnostics": diagnostics[:20],
        "failed_audits": failed[:40],
        "passed_audits": passed,
        "passed_count": len(passed),
        "failed_count": len(failed),
        "final_url": lh.get("finalUrl") or lh.get("requestedUrl"),
        "fetch_time": lh.get("fetchTime"),
        "lighthouse_version": lh.get("lighthouseVersion"),
    }


# ---------------------------------------------------------------- field data

def get_crux(url: str, api_key: str, form_factor: str = "PHONE",
             origin_fallback: bool = True, timeout: int = 60) -> dict[str, Any]:
    def _query(body: dict) -> tuple[bool, Any]:
        try:
            r = requests.post(CRUX_ENDPOINT, params={"key": api_key}, json=body, timeout=timeout)
            if r.status_code == 404:
                return False, "no field data (this URL has too little Chrome traffic)"
            if r.status_code != 200:
                try:
                    msg = r.json().get("error", {}).get("message", r.text[:200])
                except ValueError:
                    msg = r.text[:200]
                return False, f"HTTP {r.status_code}: {msg}"
            return True, r.json()
        except requests.RequestException as exc:
            return False, str(exc)

    scope = "url"
    ok, data = _query({"url": url, "formFactor": form_factor})
    if not ok and origin_fallback:
        scope = "origin"
        ok, data = _query({"origin": "/".join(url.split("/")[:3]), "formFactor": form_factor})

    if not ok:
        return {"ok": False, "scope": scope, "form_factor": form_factor, "error": data,
                "metrics": {}}

    record = data.get("record", {})
    metrics = {}
    for name, payload in record.get("metrics", {}).items():
        p75 = payload.get("percentiles", {}).get("p75")
        if p75 is None:
            continue
        p75 = float(p75)
        label = THRESHOLDS.get(name, (None, None, "", name))[3]
        buckets = payload.get("histogram", [])
        metrics[label] = {
            "p75": p75,
            "rating": rate_bucket(name, p75),
            "unit": THRESHOLDS.get(name, (None, None, "", ""))[2],
            "good_pct": round(float(buckets[0].get("density", 0)) * 100, 1) if buckets else None,
            "poor_pct": round(float(buckets[-1].get("density", 0)) * 100, 1) if len(buckets) > 2 else None,
        }

    core = ("LCP", "INP", "CLS")
    return {
        "ok": True,
        "scope": scope,
        "form_factor": form_factor,
        "collection_period": record.get("collectionPeriod", {}),
        "metrics": metrics,
        "cwv_pass": all(k in metrics for k in core) and
                    all(metrics[k]["rating"] == "good" for k in core),
    }


# --------------------------------------------------------------- convenience

def full_report(url: str, api_key: str | None = None,
                strategies: tuple[str, ...] = ("mobile", "desktop"),
                parallel: bool = True) -> dict[str, Any]:
    key = get_api_key(api_key)
    if not key:
        return {"ok": False, "url": url,
                "error": "No GOOGLE_API_KEY. Without it PSI is capped at about 25 requests "
                         "per day and CrUX returns nothing at all."}

    out: dict[str, Any] = {"ok": True, "url": url, "lab": {}, "field": {}}
    ff = {"mobile": "PHONE", "desktop": "DESKTOP"}

    if parallel:
        with ThreadPoolExecutor(max_workers=4) as pool:
            lab_jobs = {s: pool.submit(run_psi, url, key, s) for s in strategies}
            crux_jobs = {s: pool.submit(get_crux, url, key, ff[s]) for s in strategies if s in ff}
            for s, fut in lab_jobs.items():
                res = fut.result()
                out["lab"][s] = parse_psi(res["raw"]) if res.get("ok") else {"error": res.get("error")}
            for s, fut in crux_jobs.items():
                out["field"][s] = fut.result()
    else:
        for s in strategies:
            res = run_psi(url, key, s)
            out["lab"][s] = parse_psi(res["raw"]) if res.get("ok") else {"error": res.get("error")}
            if s in ff:
                out["field"][s] = get_crux(url, key, ff[s])

    return out


def confidence_note(report: dict) -> str:
    """One sentence stating exactly what was measured, for the report body."""
    if not report or not report.get("ok"):
        return ("Performance was not measured: " + str(report.get("error", "no data")) +
                " No Core Web Vitals values are asserted.")
    field = report.get("field", {}).get("mobile", {})
    if field.get("ok") and field.get("metrics"):
        scope = "this URL" if field["scope"] == "url" else \
                "the origin, because URL-level data was unavailable"
        parts = [f"{k} {v['p75']}{v['unit']} ({v['rating']})" for k, v in field["metrics"].items()]
        return (f"Core Web Vitals measured from Chrome UX Report field data for {scope}, "
                f"28-day rolling p75: {', '.join(parts)}.")
    return ("No Chrome UX Report field data exists for this URL or its origin, so no LCP, INP "
            "or CLS value is asserted. Lighthouse scores here are lab simulations only.")

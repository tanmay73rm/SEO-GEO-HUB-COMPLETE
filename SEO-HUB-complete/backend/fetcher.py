"""
backend/fetcher.py

Fetches and analyses the page HTML on the Streamlit side.

This exists because Claude Code's headless mode runs with restricted network
egress. Asking the model to fetch a URL fails no matter how the prompt is
worded. The Hub, by contrast, is an ordinary Python process on your machine with
normal network access, so it does the retrieval and writes the result into the
job directory. Claude then reads a local file, which is never blocked.

A second benefit: extraction becomes deterministic. Title, canonical, heading
order, alt-text counts and schema blocks are parsed by code, so they are exactly
right every run rather than depending on what the model noticed.

Rendering is attempted with Playwright when available, because a static fetch
misses anything hydrated client-side. It falls back to the static HTML cleanly.
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from typing import Any
from urllib.parse import urljoin, urlparse

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

BOILERPLATE_TAGS = ("script", "style", "noscript", "template", "svg")


# ------------------------------------------------------------------ fetching

def fetch_static(url: str, timeout: int = 30) -> dict[str, Any]:
    started = time.time()
    try:
        r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"},
                         timeout=timeout, allow_redirects=True)
    except requests.RequestException as exc:
        return {"ok": False, "method": "static",
                "error": f"{type(exc).__name__}: {exc}"}

    return {
        "ok": r.status_code == 200 and bool(r.text),
        "method": "static",
        "status_code": r.status_code,
        "final_url": r.url,
        "redirect_chain": [{"status": h.status_code, "url": h.url} for h in r.history],
        "redirect_count": len(r.history),
        "html": r.text,
        "headers": {k.lower(): v for k, v in r.headers.items()},
        "content_bytes": len(r.content),
        "elapsed_ms": round((time.time() - started) * 1000),
        "error": "" if r.status_code == 200 else f"HTTP {r.status_code}",
    }


def fetch_rendered(url: str, timeout_ms: int = 30000) -> dict[str, Any]:
    """JavaScript-rendered DOM. Needs playwright plus `playwright install chromium`."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"ok": False, "method": "rendered",
                "error": "playwright not installed. pip install playwright && playwright install chromium"}

    started = time.time()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(user_agent=UA, viewport={"width": 1366, "height": 900})
            resp = page.goto(url, timeout=timeout_ms, wait_until="networkidle")
            html = page.content()
            final_url = page.url
            status = resp.status if resp else None
            browser.close()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "method": "rendered", "error": f"{type(exc).__name__}: {str(exc)[:300]}"}

    return {"ok": bool(html), "method": "rendered", "status_code": status,
            "final_url": final_url, "html": html, "redirect_chain": [], "redirect_count": 0,
            "headers": {}, "content_bytes": len(html.encode("utf-8")),
            "elapsed_ms": round((time.time() - started) * 1000), "error": ""}


def check_robots(url: str, timeout: int = 15) -> dict[str, Any]:
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        r = requests.get(robots_url, headers={"User-Agent": UA}, timeout=timeout)
        if r.status_code != 200:
            return {"found": False, "url": robots_url, "status": r.status_code}
        text = r.text
        return {
            "found": True, "url": robots_url,
            "sitemaps": re.findall(r"(?im)^\s*sitemap:\s*(\S+)", text),
            "blocks_ai_crawlers": bool(re.search(
                r"(?i)user-agent:\s*(GPTBot|ClaudeBot|PerplexityBot|Google-Extended|CCBot)", text)),
            "lines": len(text.splitlines()),
            "excerpt": text[:1500],
        }
    except requests.RequestException as exc:
        return {"found": False, "url": robots_url, "error": str(exc)[:200]}


# ------------------------------------------------------------------- parsing

def _readability(text: str) -> dict[str, Any]:
    """Flesch Reading Ease. Approximate syllable counting, adequate for scoring."""
    sentences = max(len(re.findall(r"[.!?]+(?:\s|$)", text)), 1)
    words = re.findall(r"[A-Za-z']+", text)
    if not words:
        return {}

    def syllables(w: str) -> int:
        w = w.lower().rstrip("e")
        groups = re.findall(r"[aeiouy]+", w)
        return max(len(groups), 1)

    total_syl = sum(syllables(w) for w in words)
    wps, spw = len(words) / sentences, total_syl / len(words)
    score = 206.835 - 1.015 * wps - 84.6 * spw
    grade = ("very easy" if score >= 80 else "easy" if score >= 70 else
             "plain" if score >= 60 else "fairly difficult" if score >= 50 else
             "difficult" if score >= 30 else "very difficult")
    return {"flesch_reading_ease": round(score, 1), "interpretation": grade,
            "avg_words_per_sentence": round(wps, 1),
            "avg_syllables_per_word": round(spw, 2), "sentences": sentences}


def analyse_html(html: str, url: str) -> dict[str, Any]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    host = urlparse(url).netloc.lower().replace("www.", "")

    def meta(name: str = "", prop: str = "") -> str:
        tag = soup.find("meta", attrs={"name": name}) if name else \
              soup.find("meta", attrs={"property": prop})
        return (tag.get("content") or "").strip() if tag else ""

    title = (soup.title.string or "").strip() if soup.title else ""
    description = meta(name="description")
    canonical_tag = soup.find("link", rel=lambda v: v and "canonical" in v)
    canonical = (canonical_tag.get("href") or "").strip() if canonical_tag else ""

    headings: dict[str, list[str]] = {}
    order: list[int] = []
    for lvl in range(1, 7):
        found = [h.get_text(" ", strip=True) for h in soup.find_all(f"h{lvl}")]
        headings[f"h{lvl}"] = found
    for h in soup.find_all(re.compile(r"^h[1-6]$")):
        order.append(int(h.name[1]))

    skips = [f"h{order[i]} followed by h{order[i+1]}"
             for i in range(len(order) - 1) if order[i + 1] - order[i] > 1]

    jsonld, jsonld_types, jsonld_errors = [], [], []
    for tag in soup.find_all("script", type="application/ld+json"):
        raw = tag.string or tag.get_text() or ""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            jsonld_errors.append(f"Invalid JSON-LD: {exc}")
            continue
        jsonld.append(data)
        for item in (data if isinstance(data, list) else [data]):
            if isinstance(item, dict):
                t = item.get("@type")
                jsonld_types += t if isinstance(t, list) else [t] if t else []
                for g in item.get("@graph", []) or []:
                    if isinstance(g, dict) and g.get("@type"):
                        gt = g["@type"]
                        jsonld_types += gt if isinstance(gt, list) else [gt]

    images = []
    for img in soup.find_all("img"):
        src = img.get("src") or img.get("data-src") or ""
        images.append({
            "src": urljoin(url, src)[:300],
            "alt": (img.get("alt") or "").strip(),
            "has_alt": img.has_attr("alt"),
            "alt_empty": img.has_attr("alt") and not (img.get("alt") or "").strip(),
            "width": img.get("width"), "height": img.get("height"),
            "has_dimensions": bool(img.get("width") and img.get("height")),
            "loading": img.get("loading", ""),
        })

    internal, external = [], []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        full = urljoin(url, href)
        rec = {"url": full[:300], "anchor": a.get_text(" ", strip=True)[:120],
               "rel": " ".join(a.get("rel", []))}
        (internal if urlparse(full).netloc.lower().replace("www.", "") == host
         else external).append(rec)

    body = soup.body or soup
    for tag in body.find_all(BOILERPLATE_TAGS):
        tag.decompose()
    text = re.sub(r"\s+", " ", body.get_text(" ", strip=True))
    words = re.findall(r"[A-Za-z']+", text)

    stop = set("""the a an and or but of to in for on with at by from as is are was were be been
                  being this that these those it its you your we our they their he she i not have
                  has had do does did will would can could should may might must if then than so
                  what which who when where how all any each more most other some such only own
                  same too very just also about into over after before""".split())
    freq = Counter(w.lower() for w in words if len(w) > 3 and w.lower() not in stop)

    hreflang = [{"lang": l.get("hreflang"), "href": l.get("href")}
                for l in soup.find_all("link", rel=lambda v: v and "alternate" in v)
                if l.get("hreflang")]

    return {
        "metadata": {
            "title": title, "title_length": len(title),
            "meta_description": description, "meta_description_length": len(description),
            "canonical": canonical,
            "canonical_is_self": canonical.rstrip("/") == url.rstrip("/") if canonical else None,
            "robots": meta(name="robots"),
            "viewport": meta(name="viewport"),
            "lang": (soup.html.get("lang") if soup.html else "") or "",
            "charset": (soup.find("meta", charset=True) or {}).get("charset", ""),
            "hreflang": hreflang,
        },
        "open_graph": {k: meta(prop=f"og:{k}") for k in
                       ("title", "description", "image", "url", "type", "site_name")},
        "twitter": {k: meta(name=f"twitter:{k}") for k in
                    ("card", "title", "description", "image")},
        "headings": {
            "counts": {k: len(v) for k, v in headings.items()},
            "h1": headings["h1"], "h2": headings["h2"], "h3": headings["h3"][:20],
            "multiple_h1": len(headings["h1"]) > 1,
            "missing_h1": len(headings["h1"]) == 0,
            "hierarchy_skips": skips[:10],
        },
        "structured_data": {
            "jsonld_block_count": len(jsonld),
            "types": sorted(set(t for t in jsonld_types if t)),
            "parse_errors": jsonld_errors,
            "blocks": jsonld[:6],
        },
        "images": {
            "total": len(images),
            "missing_alt": sum(1 for i in images if not i["has_alt"]),
            "empty_alt": sum(1 for i in images if i["alt_empty"]),
            "missing_dimensions": sum(1 for i in images if not i["has_dimensions"]),
            "lazy_loaded": sum(1 for i in images if i["loading"] == "lazy"),
            "samples": [i for i in images if not i["has_alt"]][:15] or images[:10],
        },
        "links": {
            "internal_count": len(internal), "external_count": len(external),
            "nofollow_count": sum(1 for l in internal + external if "nofollow" in l["rel"]),
            "internal_samples": internal[:30], "external_samples": external[:20],
        },
        "content": {
            "word_count": len(words),
            "readability": _readability(text),
            "top_terms": freq.most_common(25),
            "text_excerpt": text[:3000],
        },
    }


# --------------------------------------------------------------- entry point

def get_page(url: str, prefer_rendered: bool = True,
             include_robots: bool = True) -> dict[str, Any]:
    """
    Retrieve and analyse. Tries rendering first when Playwright is present,
    since a static fetch misses client-hydrated content, then falls back.
    Every attempt is recorded so a failure can be explained precisely.
    """
    attempts: list[dict[str, str]] = []
    result = None

    if prefer_rendered:
        r = fetch_rendered(url)
        attempts.append({"method": "rendered (Playwright)",
                         "outcome": "success" if r.get("ok") else r.get("error", "failed")})
        if r.get("ok"):
            result = r

    if result is None:
        r = fetch_static(url)
        attempts.append({"method": "static (requests)",
                         "outcome": "success" if r.get("ok") else r.get("error", "failed")})
        if r.get("ok"):
            result = r

    if result is None:
        return {"ok": False, "url": url, "attempts": attempts,
                "error": "Every retrieval method failed. " +
                         "  ".join(f"{a['method']}: {a['outcome']}" for a in attempts)}

    out: dict[str, Any] = {
        "ok": True, "url": url, "attempts": attempts,
        "retrieval_method": result["method"],
        "status_code": result.get("status_code"),
        "final_url": result.get("final_url"),
        "redirect_chain": result.get("redirect_chain", []),
        "content_bytes": result.get("content_bytes"),
        "response_headers": result.get("headers", {}),
        "fetch_ms": result.get("elapsed_ms"),
    }
    out.update(analyse_html(result["html"], result.get("final_url") or url))
    out["raw_html"] = result["html"]
    if include_robots:
        out["robots_txt"] = check_robots(url)
    return out

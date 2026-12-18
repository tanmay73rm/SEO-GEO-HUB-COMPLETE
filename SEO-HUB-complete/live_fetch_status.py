import importlib.util
import sys
from pathlib import Path
import time
import requests
import streamlit as st
import pandas as pd


# Locate the two independent engine folders
BASE_DIR = Path(__file__).resolve().parent.parent

SEO_SCRIPTS = BASE_DIR / "claude-seo-main" / "scripts"
GEO_SCRIPTS = BASE_DIR / "geo-seo-claude-main" / "scripts"


def load_fetcher(module_name, scripts_dir):
    fetch_file = scripts_dir / "fetch_page.py"

    if not fetch_file.exists():
        raise FileNotFoundError(
            f"Fetcher not found: {fetch_file}"
        )

    scripts_path = str(scripts_dir)
    if scripts_path not in sys.path:
        sys.path.insert(0, scripts_path)

    spec = importlib.util.spec_from_file_location(
        module_name, fetch_file
    )

    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {fetch_file}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)

    return module


# Load each engine under a different module name
seo_fetcher = load_fetcher("seo_fetcher_module", SEO_SCRIPTS)
geo_fetcher = load_fetcher("geo_fetcher_module", GEO_SCRIPTS)

# Give their functions different names
seo_fetch_page = seo_fetcher.fetch_page
geo_fetch_page = geo_fetcher.fetch_page



def test_seo_fetcher(url):
    import time

    start = time.perf_counter()

    try:
        result = seo_fetch_page(url)
        html = result.get("content") or ""
        error = result.get("error")
        status = result.get("status_code")
        final_url = result.get("url") or url

        return {
            "Method": "SEO fetcher",
            "HTTP Status": status,
            "Fetched": bool(html) and not error,
            "Details": str(error) if error else (
                "HTML received" if html else "No HTML returned"
            ),
            "Title": "",
            "Final URL": final_url,
            "Seconds": round(time.perf_counter() - start, 2),
        }

    except Exception as exc:
        return {
            "Method": "SEO fetcher",
            "HTTP Status": None,
            "Fetched": False,
            "Details": f"{type(exc).__name__}: {exc}",
            "Title": "",
            "Final URL": url,
            "Seconds": round(time.perf_counter() - start, 2),
        }


def test_geo_fetcher(url):
    import time

    start = time.perf_counter()

    try:
        result = geo_fetch_page(url)

        status = result.get("status_code")
        final_url = result.get("url") or url
        errors = result.get("errors") or []
        blocked = result.get("live_fetch_blocked", False)
        fetch_method = result.get("fetch_method", "unknown")
        title = result.get("title") or ""
        text_content = result.get("text_content") or ""

        usable = bool(text_content.strip()) and not blocked

        return {
            "Method": "GEO fetcher",
            "HTTP Status": status,
            "Fetched": usable,
            "Details": (
                f"Fetch method: {fetch_method}; "
                f"Blocked: {blocked}; Errors: {errors}"
            ),
            "Title": title,
            "Final URL": final_url,
            "Seconds": round(time.perf_counter() - start, 2),
        }

    except Exception as exc:
        return {
            "Method": "GEO fetcher",
            "HTTP Status": None,
            "Fetched": False,
            "Details": f"{type(exc).__name__}: {exc}",
            "Title": "",
            "Final URL": url,
            "Seconds": round(time.perf_counter() - start, 2),
        }




BLOCKED_PHRASES = [
    "access denied",
    "request blocked",
    "you don't have permission to access",
    "captcha verification",
]


def assess_html(html):
    if not html or len(html.strip()) < 500:
        return False, "Empty or very small HTML"

    text = html.lower()

    if any(phrase in text[:50000] for phrase in BLOCKED_PHRASES):
        return False, "Possible block / access-denied page"

    if "<html" not in text and "<!doctype html" not in text:
        return False, "HTML document not detected"

    return True, "Usable-looking HTML retrieved"


def test_requests(url):
    start = time.perf_counter()
    try:
        response = requests.get(
            url,
            timeout=20,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        ok, message = assess_html(response.text)

        return {
            "Method": "Requests",
            "HTTP Status": response.status_code,
            "Fetched": ok,
            "Details": message,
            "Title": "",
            "Final URL": response.url,
            "Seconds": round(time.perf_counter() - start, 2),
        }
    except Exception as exc:
        return {
            "Method": "Requests",
            "HTTP Status": None,
            "Fetched": False,
            "Details": str(exc),
            "Title": "",
            "Final URL": "",
            "Seconds": round(time.perf_counter() - start, 2),
        }


def test_selenium(url):
    start = time.perf_counter()
    driver = None

    try:
        from selenium import webdriver
        from selenium.webdriver.support.ui import WebDriverWait

        options = webdriver.ChromeOptions()
        options.add_argument("--headless=new")
        options.add_argument("--window-size=1365,900")

        driver = webdriver.Chrome(options=options)
        driver.set_page_load_timeout(25)

        try:
            driver.get(url)
        except Exception:
            # A navigation timeout can still leave usable page content.
            pass

        WebDriverWait(driver, 10).until(
            lambda d: d.execute_script("return document.readyState")
            in ("interactive", "complete")
        )

        html = driver.page_source
        title = driver.title
        final_url = driver.current_url
        ok, message = assess_html(html)

        return {
            "Method": "Selenium + Chromium",
            "HTTP Status": None,
            "Fetched": ok,
            "Details": message,
            "Title": title,
            "Final URL": final_url,
            "Seconds": round(time.perf_counter() - start, 2),
        }

    except Exception as exc:
        return {
            "Method": "Selenium + Chromium",
            "HTTP Status": None,
            "Fetched": False,
            "Details": str(exc),
            "Title": "",
            "Final URL": "",
            "Seconds": round(time.perf_counter() - start, 2),
        }
    finally:
        if driver:
            driver.quit()



def test_playwright(url):
    import time
    start = time.perf_counter()
    browser = None

    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()

            response = None
            try:
                response = page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=25000,
                )
            except Exception as exc:
                # Navigation may time out after the browser has
                # already received some page content.
                navigation_error = str(exc)
            else:
                navigation_error = ""

            html = page.content()
            title = page.title()
            final_url = page.url
            ok, message = assess_html(html)

            if navigation_error:
                message += f"; navigation warning: {navigation_error}"

            return {
                "Method": "Playwright + Chromium",
                "HTTP Status": response.status if response else None,
                "Fetched": ok,
                "Details": message,
                "Title": title,
                "Final URL": final_url,
                "Seconds": round(time.perf_counter() - start, 2),
            }

    except Exception as exc:
        return {
            "Method": "Playwright + Chromium",
            "HTTP Status": None,
            "Fetched": False,
            "Details": f"{type(exc).__name__}: {exc}",
            "Title": "",
            "Final URL": "",
            "Seconds": round(time.perf_counter() - start, 2),
        }


def render_live_fetch_status():
    st.title("Live Fetch Status")
    st.write(
        "Test URL fetching independently of the SEO and GEO audits."
    )

    url = st.text_input(
        "Website URL",
        placeholder="https://example.com/page",
        key="live_fetch_url",
    )

    if st.button("Check Fetch Status", type="primary"):
        if not url.startswith(("https://", "http://")):
            st.error("Enter a valid HTTP or HTTPS URL.")
            return

        results = []

        for test in (
            test_requests,
            test_seo_fetcher,
            test_geo_fetcher,
            test_selenium,
            test_playwright,
        ):
            with st.spinner(f"Testing {test.__name__}..."):
                results.append(test(url))

        df = pd.DataFrame(results)
        st.subheader("Fetch Results")
        st.dataframe(df, use_container_width=True, hide_index=True)

        if df["Fetched"].any():
            st.success(
                "At least one method retrieved usable-looking HTML. "
                "Review each result before deciding to run an audit."
            )
        else:
            st.warning(
                "No method retrieved usable-looking HTML. "
                "Review the errors and access restrictions."
            )

        st.caption(
            "Browser tests do not expose the HTTP status for every "
            "navigation. A usable-looking HTML response is not proof "
            "that the page is complete or that access is authorized."
        )

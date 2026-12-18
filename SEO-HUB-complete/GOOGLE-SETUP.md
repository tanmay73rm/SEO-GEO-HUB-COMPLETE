# Closing the audit data gaps: PageSpeed, GSC, GA4

Your audit reported four gaps. Three of them come from one root cause and are
fixable in about 40 minutes. The fourth needs a decision.

| Gap | Cause | Fix |
|---|---|---|
| No GSC / GA4 in the audit | The plugin has no credentials of its own | Part A |
| PSI returned rate limit exceeded | Keyless PSI is capped at ~25 requests per day per IP | Part A, Step 3 |
| No CWV field data (LCP, INP, CLS) | CrUX refuses to answer without an API key | Part A, Step 3 |
| No backlink data | Needs a Moz or Bing key, unrelated to Google | Part D |

---

## Understand this first, or you will do the work twice

You already built OAuth for the **Streamlit app**. That is why the Hub signs in
and shows Search Console properties. But the **claude-seo plugin** is a separate
program with its own credential store, and it does not read your `token.json`.

The plugin wants a **service account**, not an OAuth client. Different thing,
different file, different grant process.

```
Your Streamlit app         ->  OAuth client  ->  token.json in the project folder
The claude-seo plugin      ->  Service account + API key
                               ->  C:\Users\Admin\.config\claude-seo\google-api.json
```

Both can point at the same Google Cloud project. You only need to add the
service account and the API key to what you already have.

---

# Part A: fix the plugin (this is what removes the gaps from the audit)

## Step 1: enable the missing APIs

Go to Cloud Console > **APIs & Services > Library** in the project you already
made. You enabled Search Console API and Analytics Data API earlier. Add these:

- **PageSpeed Insights API**
- **Chrome UX Report API** (this is the one that produces real LCP, INP, CLS)
- **Google Analytics Admin API** (lets the Hub list your GA4 properties in a dropdown)
- **Web Search Indexing API** (optional, only if you want URL submission)

## Step 2: create the API key

1. **APIs & Services > Credentials > Create Credentials > API key**
2. Copy it immediately.
3. Click **Restrict key**. Under **API restrictions** choose *Restrict key* and
   tick only: PageSpeed Insights API, Chrome UX Report API, Knowledge Graph
   Search API. An unrestricted key on a public repo is a billing incident
   waiting to happen.

This one key fixes both the rate limit and the missing CWV field data. Keyed PSI
gets 25,000 requests per day instead of about 25.

## Step 3: create the service account

1. **IAM & Admin > Service Accounts > Create Service Account**
2. Name it `claude-seo`. Skip the optional permission steps, they are for Cloud
   resources and irrelevant here.
3. Open the created account > **Keys > Add Key > Create new key > JSON**.
4. Save the download to `C:\Users\Admin\.config\claude-seo\service_account.json`

Open that file and copy the `client_email` value. It looks like
`claude-seo@your-project.iam.gserviceaccount.com`. That address is now a user
you have to invite, exactly like inviting a colleague.

## Step 4: grant it access

**Search Console**, for every property you want audited:
Settings > Users and permissions > Add user > paste the `client_email` >
permission **Full**. Use **Owner** instead only if you want the Indexing API.

**Google Analytics**:
Admin > Property Access Management > **+** > paste the `client_email` >
role **Viewer**. Then note the numeric property ID from Admin > Property Details.

This grant step is the one people skip. Without it the credentials exist but
return 403 on every property.

## Step 5: write the plugin config

From the SEO Hub folder:

```powershell
python setup_google_plugin.py
```

It prompts for the API key, the service account path, your default GSC property
and the GA4 property ID, then writes
`C:\Users\Admin\.config\claude-seo\google-api.json` and reminds you of the
`client_email` to grant.

If you prefer to write it by hand, create that file with:

```json
{
  "api_key": "AIza...",
  "service_account_path": "C:\\Users\\Admin\\.config\\claude-seo\\service_account.json",
  "default_property": "sc-domain:lapetite.com",
  "ga4_property_id": "properties/123456789"
}
```

Property format matters. `sc-domain:example.com` covers the whole domain and is
what you usually want. `https://example.com/` covers only that prefix.

## Step 6: verify

In Claude Code:

```
/seo google setup
```

You want to see **Credential Tier 2**, which means API key plus service account
plus GA4. Tier 0 means only the key registered. Tier 1 means GA4 is missing.

Then test each layer:

```
/seo google crux https://www.lapetite.com/your-local-school/margate-fl-7523/
/seo google pagespeed https://www.lapetite.com/your-local-school/margate-fl-7523/
/seo google gsc sc-domain:lapetite.com
/seo google ga4
```

Re-run your audit afterwards. The "Performance = 65 is low-confidence" caveat
should be replaced by real p75 field values.

---

# Part B: add PageSpeed to the Hub

`backend/pagespeed.py` is in this delivery. It needs no OAuth, only the key.

Add to your `.env`:

```
GOOGLE_API_KEY=AIza...
```

Then in `app.py`:

```python
from backend import pagespeed

report = pagespeed.full_report(url)          # mobile + desktop, lab + field

if report["ok"]:
    mob = report["lab"]["mobile"]["scores"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Performance", mob["Performance"])
    c2.metric("Accessibility", mob["Accessibility"])
    c3.metric("Best Practices", mob["Best Practices"])
    c4.metric("SEO", mob["SEO"])

    field = report["field"]["mobile"]
    if field["ok"] and field["metrics"]:
        st.caption(f"CrUX field data, {field['scope']} level, 28-day p75")
        cols = st.columns(len(field["metrics"]))
        for col, (name, m) in zip(cols, field["metrics"].items()):
            col.metric(name, f"{m['p75']}{m['unit']}", m["rating"])
    else:
        st.info(field.get("error", "No field data for this URL."))

    st.subheader("Opportunities")
    st.dataframe(pd.DataFrame(report["lab"]["mobile"]["opportunities"]))
```

The module deliberately keeps lab and field data in separate branches so a
Lighthouse simulation can never be reported as a measured value. There is also
`pagespeed.confidence_note(report)`, which returns a sentence you can paste
straight into the report stating what was measured and what was not.

## Behaviour worth knowing

CrUX has no data for low-traffic URLs. The module then falls back to origin
level and labels it, so you can say "site-wide field data" rather than
pretending it is page-level. If neither exists, it returns an honest failure
instead of a number.

---

# Part C: add GA4 to the Hub

`backend/ga4.py` is in this delivery. It reuses the credentials from your
existing `auth.py`, so no second login.

## One change you probably need

If your `token.json` was minted with only the Search Console scope, GA4 calls
will fail with an insufficient-scope error. Add the Analytics scope to your
`auth.py` SCOPES list:

```python
SCOPES = [
    "https://www.googleapis.com/auth/webmasters.readonly",
    "https://www.googleapis.com/auth/analytics.readonly",
]
```

Then delete `token.json` and sign in again. Scopes are baked into the token at
mint time and cannot be widened afterwards.

## Wiring it up

```python
from backend import ga4

creds = auth.load_credentials()

props = ga4.list_properties(creds)
choice = st.selectbox("GA4 property", props, format_func=lambda p: p["label"])
days = st.select_slider("Period", [7, 28, 90, 180], value=28)

ov = ga4.overview(creds, choice["id"], days)
c1, c2, c3, c4 = st.columns(4)
c1.metric("Organic sessions", f"{ov['current']['sessions']:,.0f}", f"{ov['delta_pct']['sessions']}%")
c2.metric("Users",            f"{ov['current']['totalUsers']:,.0f}", f"{ov['delta_pct']['totalUsers']}%")
c3.metric("Engagement rate",  f"{ov['current']['engagementRate']*100:.1f}%")
c4.metric("Key events",       f"{ov['current']['keyEvents']:,.0f}", f"{ov['delta_pct']['keyEvents']}%")

st.line_chart(ga4.by_date(creds, choice["id"], days).set_index("date")["sessions"])
st.dataframe(ga4.landing_pages(creds, choice["id"], days))
```

Available reports: `overview`, `by_date`, `landing_pages`, `by_device`,
`by_country`, `channel_mix`. All except `channel_mix` filter to organic search
only, because blended traffic says nothing about SEO. `channel_mix` returns
everything so you can show organic as a share.

## Two GA4 traps

- **Yesterday, not today.** The date range always ends yesterday. GA4's current
  day is incomplete and will make every trend look like a cliff.
- **`keyEvents`, not `conversions`.** Google renamed the metric. The old name
  errors out on properties migrated after 2024.

---

# Part D: the backlink gap

This one is not a Google problem, so none of the above touches it. Options, in
the order I would consider them:

1. **Ahrefs.** You already have the Ahrefs connector in your Claude setup. The
   plugin ships an Ahrefs extension, so `/seo ahrefs` is the shortest path to
   real referring-domain and anchor data. Try this first before paying for
   anything new.
2. **Bing Webmaster Tools.** Free API key, gives referring domains for verified
   properties only. Useful for your own clients, useless for competitor gap
   analysis.
3. **Moz.** Free tier covers roughly 10 requests per month, which is enough to
   spot-check Domain Authority but not to run a real backlink audit.
4. **Common Crawl.** No key, no cost, but the index lags by months and coverage
   is patchy. Treat it as a signal, not a source.

Until one of these is wired in, keep saying "off-page authority unassessed" in
your reports. That is the correct statement and clients respect it more than an
invented number.

---

# Order of operations

1. Enable PageSpeed Insights API and Chrome UX Report API. **Ten minutes, and it
   alone fixes the rate limit plus the missing CWV field data.**
2. Create and restrict the API key. Put it in `.env` as `GOOGLE_API_KEY`.
3. Create the service account, download the JSON, grant `client_email` in Search
   Console and Analytics.
4. Run `python setup_google_plugin.py`, confirm Tier 2 with `/seo google setup`.
5. Wire `backend/pagespeed.py` into the Hub.
6. Add the analytics scope to `auth.py`, delete `token.json`, sign in again,
   wire `backend/ga4.py`.
7. Decide on backlinks separately.

Steps 1 and 2 give you the largest quality gain for the least effort. If you
only do part of this list, do those.

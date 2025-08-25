
# streamlit_app.py
import streamlit as st
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from datetime import datetime, timedelta
from dateutil import parser as dateparser
import re
import pandas as pd

st.set_page_config(page_title="Event Scout – ESN Linköping", layout="wide")

# --------------------------- Utilities ---------------------------
KEYWORDS = {
    "party": ["party", "kravall", "club", "rave", "afterparty", "nightclub", "HG", "KK", "Trappan"],
    "esn": ["esn", "buddy", "erasmus", "international"],
    "cultural": ["museum", "konst", "gallery", "concert", "orchestra", "exhibition", "classical", "theatre", "spex", "museum"],
    "cozy": ["fika", "café", "cozy", "board game", "karaoke", "pub", "language", "market", "christmas", "jul", "valborg", "midsommar", "waffle", "kanelbulle"],
    "sports": ["football", "hockey", "volleyball", "basketball", "run", "tournament", "loppet", "world cup"]
}

def tag_event(text: str):
    t = text.lower()
    tags = []
    for k, words in KEYWORDS.items():
        if any(w.lower() in t for w in words):
            tags.append(k)
    return tags

def score_event(row, deemphasize_parties=True):
    s = 0
    if "esn" in row["tags"]: s += 20
    if "cultural" in row["tags"]: s += 10
    if "cozy" in row["tags"]: s += 8
    if "sports" in row["tags"]: s += 5
    if deemphasize_parties and "party" in row["tags"]: s -= 15
    # slight boost if event is within selected range handled later
    return s

def to_dt(x):
    if not x:
        return None
    try:
        return dateparser.parse(x)
    except Exception:
        return None

def within_range(dt, start, end):
    if not dt: return False
    return start <= dt <= end

def cleantext(s):
    if not s: return ""
    return re.sub(r"\s+", " ", s).strip()

def absolutize(href, base):
    try:
        return urljoin(base, href)
    except Exception:
        return href

# JSON-LD Event extractor (most modern event pages use this)
def extract_events_from_ldjson(soup, base_url):
    events = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = script.string
            if not data: 
                continue
            blob = json.loads(data)
        except Exception:
            continue

        def handle_item(item):
            typ = item.get("@type") if isinstance(item, dict) else None
            if isinstance(typ, list):
                typ = [t.lower() for t in typ]
            elif isinstance(typ, str):
                typ = typ.lower()

            if (typ == "event") or (isinstance(typ, list) and "event" in typ):
                name = cleantext(item.get("name", ""))
                startDate = to_dt(item.get("startDate"))
                endDate = to_dt(item.get("endDate"))
                loc = ""
                location = item.get("location")
                if isinstance(location, dict):
                    loc = location.get("name") or location.get("address") or ""
                elif isinstance(location, str):
                    loc = location
                url = item.get("url") or base_url
                desc = cleantext(item.get("description", ""))
                events.append({
                    "title": name or "(unnamed event)",
                    "start": startDate,
                    "end": endDate,
                    "location": loc,
                    "description": desc,
                    "url": absolutize(url, base_url),
                })

        if isinstance(blob, list):
            for it in blob:
                if isinstance(it, dict):
                    handle_item(it)
        elif isinstance(blob, dict):
            # Sometimes wrapped in @graph
            if "@graph" in blob and isinstance(blob["@graph"], list):
                for it in blob["@graph"]:
                    if isinstance(it, dict):
                        handle_item(it)
            else:
                handle_item(blob)
    return events

# Generic card extractor fallback
def extract_cards_generic(soup, base_url):
    # Heuristic: look for links that include a date-like string in nearby text.
    events = []
    candidates = soup.find_all(["article", "a", "div", "li"])
    for node in candidates[:500]:  # limit work
        text = cleantext(node.get_text(" "))
        if not text:
            continue
        # Look for date patterns (YYYY-MM-DD or DD Month etc)
        if re.search(r"\b(20\d{2}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}\s+[A-Za-zÅÄÖåäö]{3,})\b", text):
            a = node if node.name == "a" else node.find("a", href=True)
            href = a["href"] if (a and a.has_attr("href")) else base_url
            title = a.get_text(strip=True) if a else text[:120]
            events.append({
                "title": title,
                "start": None,
                "end": None,
                "location": "",
                "description": text[:300],
                "url": absolutize(href, base_url),
            })
    return events

def fetch_url(url, timeout=15):
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; EventScout/1.0; +https://example.com)"
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    return resp

def scrape_site(url):
    try:
        r = fetch_url(url)
    except Exception as e:
        return [], f"Fetch failed: {e}"
    soup = BeautifulSoup(r.text, "html.parser")

    events = extract_events_from_ldjson(soup, url)
    if not events:
        events = extract_cards_generic(soup, url)

    # Canonicalize fields
    for ev in events:
        text_for_tags = " ".join([str(ev.get("title","")), str(ev.get("description","")), str(ev.get("location",""))])
        ev["tags"] = tag_event(text_for_tags)

    return events, None

# Instagram & Facebook: provide two options
# 1) Use official APIs (recommended) – requires tokens (entered in sidebar), or
# 2) Manual paste of post URLs – we’ll just include them as potential events.
def collect_social_posts(urls):
    # Placeholder: without tokens we cannot fetch. We keep them in the list as references.
    posts = []
    for u in urls:
        posts.append({
            "title": "Social post",
            "start": None,
            "end": None,
            "location": "",
            "description": "Review this social post for an event.",
            "url": u,
            "tags": ["esn"]
        })
    return posts

# --------------------------- UI ---------------------------
st.title("Event Scout – ESN Linköping")
st.caption("Search selected sites and suggest events for your weekly update.")

with st.sidebar:
    st.header("Sources")
    default_sources = [
        "https://studentlivet.se/events",
        "https://visitlinkoping.se/evenemang",
        "https://gamlalinkoping.se/evenemang",
    ]
    sources = st.text_area("Event pages (one per line)", value="\n".join(default_sources), height=140).strip().splitlines()

    st.subheader("Social (manual mode)")
    ig_links = st.text_area("Instagram/Facebook post URLs (one per line)", placeholder="https://www.instagram.com/p/...\nhttps://www.facebook.com/esnlinkoping/posts/...").strip().splitlines() if st.toggle("Add social post placeholders", value=True) else []

    st.subheader("Filters")
    today = datetime.now()
    start_date = st.date_input("From date", today, format="YYYY-MM-DD")
    end_date = st.date_input("To date", today + timedelta(days=14), format="YYYY-MM-DD")
    deemphasize_parties = st.toggle("De-emphasize parties", value=True)
    text_filter = st.text_input("Search text (optional)", "")

run = st.button("🔎 Fetch & suggest events", type="primary")
st.divider()

if run:
    all_events = []
    errors = []

    for url in sources:
        url = url.strip()
        if not url: 
            continue
        with st.spinner(f"Fetching {url} ..."):
            evs, err = scrape_site(url)
            if err:
                errors.append(f"{url}: {err}")
            # Filter by date if possible
            start_dt = datetime.combine(start_date, datetime.min.time())
            end_dt = datetime.combine(end_date, datetime.max.time())
            for ev in evs:
                # score & keep only matching text if any
                if text_filter and text_filter.lower() not in (" ".join([ev.get("title",""), ev.get("description","")])).lower():
                    continue
                ev["score"] = score_event(ev, deemphasize_parties)
                # if has date, filter; otherwise keep as suggestion
                if ev.get("start"):
                    if within_range(ev["start"], start_dt, end_dt):
                        all_events.append(ev)
                else:
                    # keep undated, but lower score slightly
                    ev["score"] -= 5
                    all_events.append(ev)

    if ig_links:
        all_events += collect_social_posts(ig_links)

    if not all_events:
        st.info("No events found. Try widening the date range or removing the text filter.")
    else:
        # Sort by date then score
        def sort_key(ev):
            dt = ev.get("start") or (datetime.combine(start_date, datetime.min.time()))
            return (dt, -ev.get("score", 0))
        all_events.sort(key=sort_key)

        # Pretty table
        df = pd.DataFrame([{
            "Title": ev.get("title",""),
            "Start": ev.get("start").strftime("%Y-%m-%d %H:%M") if ev.get("start") else "",
            "End": ev.get("end").strftime("%Y-%m-%d %H:%M") if ev.get("end") else "",
            "Location": ev.get("location",""),
            "Tags": ", ".join(ev.get("tags", [])),
            "Score": ev.get("score", 0),
            "URL": ev.get("url",""),
            "Source Host": urlparse(ev.get("url","")).netloc if ev.get("url") else ""
        } for ev in all_events])

        st.subheader("Suggested events")
        st.dataframe(df, use_container_width=True, hide_index=True)

        # Download CSV
        csv = df.to_csv(index=False).encode("utf-8")
        st.download_button("⬇️ Download CSV", csv, file_name="events_suggestions.csv", mime="text/csv")

        # Show raw JSON (for debugging/pipelines)
        with st.expander("Raw JSON"):
            st.json(all_events)

    if errors:
        st.warning("Some sources failed:")
        for e in errors:
            st.text("- " + e)

st.markdown("""
---
### Notes & Tips
- This app first tries to read **schema.org/JSON-LD** events on each page (most modern event listings support this).  
- If missing, it falls back to a **generic card extractor** that looks for date-like text near links.  
- Instagram/Facebook require official APIs to fetch content programmatically. For now, paste post URLs or connect tokens in a future update.
- To improve accuracy, add pages that list events for **Linköping** or **nearby campuses** here in the sidebar.
""")

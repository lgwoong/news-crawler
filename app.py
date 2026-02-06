import os
import re
import html
from datetime import datetime, timedelta, timezone, date
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import requests
import feedparser
import streamlit as st
from dotenv import load_dotenv


NAVER_API_URL = "https://openapi.naver.com/v1/search/news.json"
GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss/search"

load_dotenv()



def clean_html(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip()


def parse_date(value: str):
    if not value:
        return None
    try:
        return parsedate_to_datetime(value)
    except Exception:
        return None


def format_date(dt):
    if not dt:
        return "Unknown"
    try:
        local_dt = dt.astimezone()
        return local_dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return "Unknown"


def fetch_naver_news(query, display, sort, client_id, client_secret, timeout=10):
    headers = {
        "X-Naver-Client-Id": client_id,
        "X-Naver-Client-Secret": client_secret,
    }
    params = {
        "query": query,
        "display": display,
        "start": 1,
        "sort": sort,
    }
    resp = requests.get(NAVER_API_URL, headers=headers, params=params, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()

    items = []
    for item in data.get("items", []):
        published_dt = parse_date(item.get("pubDate"))
        items.append(
            {
                "source": "Naver News API",
                "title": clean_html(item.get("title")),
                "link": item.get("originallink") or item.get("link"),
                "snippet": clean_html(item.get("description")),
                "published_dt": published_dt,
                "published": format_date(published_dt),
            }
        )
    return items


def fetch_google_news_rss(query, hl, gl, ceid, timeout=10):
    url = f"{GOOGLE_NEWS_RSS_URL}?q={quote_plus(query)}&hl={hl}&gl={gl}&ceid={ceid}"
    feed = feedparser.parse(url)

    items = []
    for entry in feed.entries:
        published_raw = entry.get("published") or entry.get("updated")
        published_dt = parse_date(published_raw)
        items.append(
            {
                "source": "Google News RSS",
                "title": clean_html(entry.get("title")),
                "link": entry.get("link"),
                "snippet": clean_html(entry.get("summary", "")),
                "published_dt": published_dt,
                "published": format_date(published_dt),
            }
        )
    return items


def is_within_days(dt, days):
    if not dt:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    return dt >= cutoff


def matches_keywords(item, keywords):
    if not keywords:
        return True
    text = f"{item.get('title', '')} {item.get('snippet', '')}".lower()
    return any(keyword.lower() in text for keyword in keywords)


def matches_grouped(item, industry_terms, company_terms):
    text = f"{item.get('title', '')} {item.get('snippet', '')}".lower()
    has_industry = any(term in text for term in industry_terms) if industry_terms else False
    has_company = any(term in text for term in company_terms) if company_terms else False

    if industry_terms and company_terms:
        return has_industry or has_company
    if industry_terms:
        return has_industry
    if company_terms:
        return has_company
    return True


def normalize_text(text: str) -> str:
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r"[^a-z0-9가-힣]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def impact_score(text: str) -> float:
    if not text:
        return 0.0
    text = text.lower()
    impact_terms = [
        "merger",
        "acquisition",
        "earnings",
        "results",
        "investment",
        "capacity",
        "expansion",
        "plant",
        "price",
        "regulation",
        "lawsuit",
        "sanction",
        "agreement",
        "mou",
        "joint venture",
        "strategic",
        "계약",
        "인수",
        "합병",
        "실적",
        "투자",
        "증설",
        "공장",
        "가격",
        "규제",
        "제재",
        "협약",
        "합의",
        "전략",
    ]
    hits = sum(1 for term in impact_terms if term in text)
    return min(1.0, hits / 5)


def novelty_score(dt: datetime, max_days: int) -> float:
    if not dt:
        return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    days_ago = (datetime.now(timezone.utc) - dt).days
    if max_days <= 0:
        return 0.0
    return max(0.0, 1.0 - (days_ago / max_days))


def relevance_score(text: str, keywords):
    if not text:
        return 0.0
    if not keywords:
        return 0.3
    text = text.lower()
    hits = sum(1 for keyword in keywords if keyword.lower() in text)
    return min(1.0, hits / max(1, len(keywords)))


def summarize_text(item):
    snippet = item.get("snippet") or ""
    snippet = clean_html(snippet)
    if not snippet:
        return ""
    if len(snippet) > 300:
        return snippet[:297].rstrip() + "..."
    return snippet




def dedupe_items(items):
    best = {}
    for item in items:
        title_key = normalize_text(item.get("title"))
        link = item.get("link") or ""
        key = title_key or link
        if not key:
            continue
        current = best.get(key)
        if not current:
            best[key] = item
            continue
        if (item.get("score") or 0) > (current.get("score") or 0):
            best[key] = item
    return list(best.values())


def matched_group_labels(item):
    text = f"{item.get('title', '')} {item.get('snippet', '')}".lower()
    industry_labels = []
    for group, terms in INDUSTRY_KEYWORDS.items():
        if any(term in text for term in terms):
            industry_labels.append(group)

    company_labels = []
    for group, terms in COMPANY_KEYWORDS.items():
        if any(term in text for term in terms):
            company_labels.append(group)

    labels = industry_labels + company_labels
    return ", ".join(labels)


def chunk_list(values, size):
    for i in range(0, len(values), size):
        yield values[i : i + size]


def fetch_custom_rss(url, timeout=10):
    feed = feedparser.parse(url)

    items = []
    for entry in feed.entries:
        published_raw = entry.get("published") or entry.get("updated")
        published_dt = parse_date(published_raw)
        items.append(
            {
                "source": feed.feed.get("title", "Custom RSS"),
                "title": clean_html(entry.get("title")),
                "link": entry.get("link"),
                "snippet": clean_html(entry.get("summary", "")),
                "published_dt": published_dt,
                "published": format_date(published_dt),
            }
        )
    return items


st.set_page_config(page_title="News Crawler MVP", layout="wide")

st.title("News Crawler MVP")

INDUSTRY_KEYWORDS = {
    "Base Oil": [
        "윤활기유",
        "base oil",
        "베이스유",
        "기유",
        "bright stock",
        "lube oil",
        "lube",
        "rrbo",
        "baseoil",
    ],
    "Finished Lubricants": [
        "엔진오일",
        "engine oil",
        "transmission oil",
        "transmission fluid",
        "atf",
        "유압유",
        "hydraulic fluid",
        "hydraulic oil",
        "industrial oil",
        "산업유",
        "윤활유",
        "marine lubricant",
        "lubricating oil",
        "lube oil",
        "process oil",
        "white oil",
        "gear oil",
        "ev fluid",
        "emersion cooling",
        "cooling fluid",
        "transfer fluid",
        "transfer oil",
        "insulating oil",
        "절연유",
        "transformer oil",
    ],
    "Mobility Industry": [
        "tesla",
        "byd",
        "rivian",
        "nio",
        "xpeng",
        "toyota",
        "volkswagen",
        "hyundai",
        "kia",
        "bmw",
        "mercedes-benz",
        "gm",
        "ford",
        "honda",
        "nissan",
        "stellantis",
        "renault",
        "waymo",
        "cruise",
        "mobileye",
        "uber",
        "didi",
        "grab",
        "catl",
        "lg energy solution",
        "samsung sdi",
    ],
    "Oil & Petrochemical Industry": [
        "oil",
        "petrochemical",
        "aramco",
        "exxonmobil",
        "shell",
        "bp",
        "chevron",
        "totalenergies",
        "adnoc",
        "qatar energy",
        "petronas",
        "petrobras",
        "cnpc",
        "sinopec",
        "cnooc",
        "sabic",
        "basf",
        "dow",
        "lyondellbasell",
        "ineos",
        "gazprom",
        "equinor",
        "cheniere",
        "woodside",
        "sk",
        "gs",
        "현대오일뱅크",
    ],
}

COMPANY_KEYWORDS = {
    "Aramco": [
        "aramco",
        "sabic",
        "motiva",
        "satorp",
        "samref",
        "yasref",
        "sasref",
        "luberef",
        "valvoline",
    ],
    "S-OIL": [
        "s-oil",
        "에쓰오일",
        "에쓰-오일",
        "aramcodura",
        "aramcoprima",
        "aramcoultra",
    ],
    "Domestic LBO Customers": [
        "stlc",
        "미창석유",
        "극동유화",
        "한국하우톤",
        "모빌코리아",
        "한국쉘",
        "범우화학",
        "제우스유화",
        "한유sk",
        "동남석유",
        "kd finechem",
        "케이디파인켐",
        "모빌 코리아",
        "mobil korea",
        "hanval",
        "에쓰오일토탈",
        "에쓰-오일토탈",
        "에쓰-오일 토탈",
        "dh케미칼",
        "디에이치케미칼",
        "서진화학",
        "에스씨피",
        "에스.씨.피",
    ],
    "Global LBO Customers": [
        "motiva",
        "savita",
        "apar",
        "luberef",
        "idemitsu",
        "gandhar oil",
        "columbia",
        "raj",
        "valvoline",
        "panama",
        "golil",
        "cipelia",
        "australasian solvents",
        "totalenergies",
        "토탈에너지스",
        "total energies",
        "토탈 에너지스",
        "gulf oil lubricant",
    ],
    "TotalEnergies": [
        "totalenergies",
        "토탈에너지스",
        "total energies",
        "토탈 에너지스",
    ],
    "HKMC": [
        "현대차",
        "현대자동차",
        "현대모터스",
        "기아",
        "기아차",
        "hyundai",
        "kia",
        "genesis",
        "hyundai mobis",
        "motional",
        "boston dynamics",
        "hyundai transys",
        "현대모비스",
        "현대트랜시스",
        "현대 모비스",
        "현대 트랜시스",
        "현대 트렌시스",
    ],
    "Domestic FL Competitors": [
        "sk 엔무브",
        "sk 루브리컨츠",
        "sk엔무브",
        "sk루브리컨츠",
        "sk enmove",
        "sk lubricants",
        "zic",
        "kixx",
        "x-teer",
        "지크",
        "킥스",
        "엑스티어",
        "한국쉘",
        "모빌원",
    ],
    "Global FL Competitors": [
        "shell",
        "totalenergies",
        "castrol",
        "mobil one",
        "valvoline",
        "motul",
        "liqui moly",
        "fuchs",
        "idemitsu",
        "eneos",
        "petronas",
        "sinopec",
        "pennzoil",
        "sk lubricants",
        "gs caltex",
    ],
}

ARAMCO_RSS_URL = "https://www.aramco.com/api/v1/com/rss/news"
FUELS_LUBES_RSS_URL = "https://www.fuelsandlubes.com/feed/"
GOOGLE_LOCALES = {
    "Korean (KR)": ("ko", "KR", "KR:ko"),
    "English (US)": ("en", "US", "US:en"),
}

with st.sidebar:
    st.subheader("Keywords")
    st.markdown("**Industry-wide**")
    industry_groups = st.multiselect(
        "Pick Industry groups",
        list(INDUSTRY_KEYWORDS.keys()),
        default=["Base Oil"],
    )

    st.markdown("**Company-wide**")
    company_groups = st.multiselect(
        "Pick Company groups",
        list(COMPANY_KEYWORDS.keys()),
        default=["Aramco", "S-OIL"],
    )

    st.subheader("Period")
    period_label = st.selectbox(
        "Recent period",
        ["Last 7 days", "Last 30 days", "Last 180 days", "Last 365 days"],
        index=0,
    )
    period_days = int(period_label.split()[1])
    today = date.today()
    default_start = today - timedelta(days=period_days)
    start_date, end_date = st.date_input(
        "Date range (adjustable)",
        value=(default_start, today),
        max_value=today,
    )
    st.caption(f"Selected range: {start_date.isoformat()} to {end_date.isoformat()}")

    st.subheader("Others")
    sources = st.multiselect(
        "Sources",
        ["Naver News API", "Google News RSS", "Aramco RSS", "F&L RSS"],
        default=["Naver News API", "Google News RSS"],
    )
    per_source_limit = st.slider("Max items per source", min_value=5, max_value=200, value=50)
    max_items = st.slider("Final results (Top N)", min_value=5, max_value=50, value=20)

    st.subheader("Keyword Details")
    with st.expander("View keyword details"):
        st.markdown("**Industry-wide**")
        for group, terms in INDUSTRY_KEYWORDS.items():
            st.write(f"{group}: {', '.join(terms)}")
        st.markdown("**Company-wide**")
        for group, terms in COMPANY_KEYWORDS.items():
            st.write(f"{group}: {', '.join(terms)}")

    run_search = st.button("Search")

client_id = os.getenv("NAVER_CLIENT_ID", "").strip()
client_secret = os.getenv("NAVER_CLIENT_SECRET", "").strip()

if not run_search:
    st.info("Set your options in the sidebar and click Search.")
    st.stop()

industry_terms = []
for group in industry_groups:
    industry_terms.extend(INDUSTRY_KEYWORDS.get(group, []))

company_terms = []
for group in company_groups:
    company_terms.extend(COMPANY_KEYWORDS.get(group, []))

industry_terms = [term.lower() for term in industry_terms]
company_terms = [term.lower() for term in company_terms]

search_terms = list(dict.fromkeys(industry_terms + company_terms))
if not search_terms:
    st.warning("Please select at least one Industry-wide or Company-wide group.")
    st.stop()

search_chunks = list(chunk_list(search_terms, 30))
google_locales = ["Korean (KR)", "English (US)"]
per_keyword_limit = min(5, per_source_limit)

items = []
errors = []
source_counts = {
    "Naver News API": 0,
    "Google News RSS": 0,
    "Aramco RSS": 0,
    "F&L RSS": 0,
}

with st.spinner("Fetching news..."):
    if "Naver News API" in sources:
        if not client_id or not client_secret:
            errors.append("Naver API keys are missing. Set NAVER_CLIENT_ID and NAVER_CLIENT_SECRET.")
        else:
            try:
                naver_limit = min(100, per_source_limit)
                for term in search_terms:
                    naver_items = fetch_naver_news(term, min(naver_limit, per_keyword_limit), "date", client_id, client_secret)
                    source_counts["Naver News API"] += len(naver_items)
                    items.extend(naver_items)
            except Exception as exc:
                errors.append(f"Naver API error: {exc}")

    if "Google News RSS" in sources:
        if not google_locales:
            errors.append("Google News RSS is selected but no locales were chosen.")
        else:
            for locale in google_locales:
                hl, gl, ceid = GOOGLE_LOCALES[locale]
                try:
                    for term in search_terms:
                        google_items = fetch_google_news_rss(term, hl, gl, ceid)
                        source_counts["Google News RSS"] += len(google_items[:per_keyword_limit])
                        items.extend(google_items[:per_keyword_limit])
                except Exception as exc:
                    errors.append(f"Google News RSS error ({locale}): {exc}")

    if "Aramco RSS" in sources:
        try:
            aramco_items = fetch_custom_rss(ARAMCO_RSS_URL)
            source_counts["Aramco RSS"] += len(aramco_items[:per_source_limit])
            items.extend(aramco_items[:per_source_limit])
        except Exception as exc:
            errors.append(f"Aramco RSS error: {exc}")

    if "F&L RSS" in sources:
        try:
            fl_items = fetch_custom_rss(FUELS_LUBES_RSS_URL)
            source_counts["F&L RSS"] += len(fl_items[:per_source_limit])
            items.extend(fl_items[:per_source_limit])
        except Exception as exc:
            errors.append(f"F&L RSS error: {exc}")

for err in errors:
    st.error(err)

start_dt = datetime.combine(start_date, datetime.min.time()).replace(tzinfo=timezone.utc)
end_dt = datetime.combine(end_date, datetime.max.time()).replace(tzinfo=timezone.utc)
total_fetched = len(items)
filtered = []
for item in items:
    dt = item.get("published_dt")
    if not dt:
        continue
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if start_dt <= dt <= end_dt:
        filtered.append(item)
items = filtered
after_date_count = len(items)
items = [item for item in items if matches_grouped(item, industry_terms, company_terms)]
after_group_count = len(items)

if not items:
    st.warning("No results.")
    st.caption(
        f"Fetched: {total_fetched} • After date filter: {after_date_count} "
        f"• After group filter: {after_group_count}"
    )
    st.caption(
        "Source counts: "
        + ", ".join(f"{k}={v}" for k, v in source_counts.items())
    )
    st.caption(f"Query chunks: {len(search_chunks)} (terms: {len(search_terms)})")
    st.caption(
        "Try widening the date range or selecting broader keyword groups."
    )
    st.stop()

for item in items:
    text = f"{item.get('title', '')} {item.get('snippet', '')}"
    keywords = industry_terms + company_terms
    rel = relevance_score(text, keywords)
    imp = impact_score(text)
    nov = novelty_score(item.get("published_dt"), (end_date - start_date).days or 1)
    item["score"] = (rel * 0.50) + (imp * 0.35) + (nov * 0.15)
    item["summary"] = summarize_text(item)

items = dedupe_items(items)
items.sort(key=lambda x: x.get("score") or 0, reverse=True)
items = items[:max_items]

st.subheader(f"Results ({len(items)})")

table_rows = []
for item in items:
    title = item.get("title") or "(No title)"
    link = item.get("link") or ""
    source = item.get("source") or ""
    published = item.get("published") or ""
    summary = item.get("summary") or ""
    link_md = "[뉴스기사 바로가기]({})".format(link) if link else ""
    labels = matched_group_labels(item)
    table_rows.append([title, summary, published, source, labels, link_md])

st.markdown(
    "| News Title | Summary (KR) | Published | Source | Matched Groups | Link |\n"
    "|---|---|---|---|---|---|\n"
    + "\n".join(
        "| {} | {} | {} | {} | {} | {} |".format(
            row[0].replace("|", "\\|"),
            row[1].replace("|", "\\|"),
            row[2].replace("|", "\\|"),
            row[3].replace("|", "\\|"),
            row[4].replace("|", "\\|"),
            row[5],
        )
        for row in table_rows
    ),
    unsafe_allow_html=False,
)
st.caption("Summaries are based on the RSS description.")

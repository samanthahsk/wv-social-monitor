#!/usr/bin/env python3
"""Zero-API-key monitor for:
  1. Hong Kong & Overseas Media coverage of World Vision's work in Mainland China
  2. World Vision Offices worldwide (Singapore, Hong Kong, China, International/East Asia,
     Malaysia, Canada, Australia, UK, US) mentioning China work on Instagram, LinkedIn,
     Facebook, and Official Office Websites.

Pure Python 3.12 standard library — zero pip dependencies, zero API keys required.
Outputs:
  - docs/data/news.json   (media articles + WV office posts + health)
  - docs/data/alerts.xml  (RSS 2.0 feed for Outlook / RSS readers)
"""

from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from classifier import (
    enrich_media_article,
    enrich_office_post,
    extract_host,
    has_stale_title_year,
    is_excluded_media_domain,
    is_excluded_outlet,
)

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "scripts" / "config.json"
MANUAL_CLIPPINGS_PATH = ROOT / "scripts" / "manual_clippings.json"
DATA_DIR = ROOT / "docs" / "data"
OUTPUT_PATH = DATA_DIR / "news.json"
ALERTS_RSS_PATH = DATA_DIR / "alerts.xml"

UTC = dt.timezone.utc
HKT = dt.timezone(dt.timedelta(hours=8))
DEFAULT_DASHBOARD_URL = "https://samanthahsk.github.io/wv-social-monitor/"

USER_AGENT = "Mozilla/5.0 (compatible; WorldVisionChinaMonitor/2.0; +https://github.com/)"
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
GNEWS_SUFFIX_RE = re.compile(r"\s+[-|–—]\s+[^-|–—]{1,45}$")
PUNCT_RE = re.compile(r"[^\w\u4e00-\u9fff]+")
GNEWS_HOST_RE = re.compile(r"^https?://news\.google\.com/rss/articles/", re.I)

NOISE_BLOCK_RE = re.compile(
    r"<(script|style|noscript|nav|footer|aside|header|svg|form)[^>]*>.*?</\1>",
    re.I | re.S,
)
ARTICLE_BLOCK_RE = re.compile(r"<(article|main)[^>]*>(.*?)</\1>", re.I | re.S)
P_TAG_RE = re.compile(r"<p[^>]*>(.*?)</p>", re.I | re.S)
META_DESC_RE = re.compile(
    r'<meta[^>]+(?:property=["\']og:description["\']|name=["\']description["\'])[^>]+content=["\']([^"\']+)["\']',
    re.I,
)
META_DESC_REV_RE = re.compile(
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property=["\']og:description["\']|name=["\']description["\'])',
    re.I,
)
META_PUB_RE = re.compile(
    r'(?:article:published_time|datePublished|og:updated_time|pubdate)["\']?\s*(?:content=|:)\s*["\'](20\d{2}-\d{2}-\d{2}[^"\']*)["\']',
    re.I,
)
URL_OLD_YEAR_RE = re.compile(r"/(200\d|201\d|202[0-3])(?:[/-]|$)")
PROMO_META_RE = re.compile(
    r"subscribe\.christiantimes\.org\.hk|訂閱《時代論壇》|盡覽印刷網上版|《信報》印刷版出報日|信報財經新聞有限公司版權所有",
    re.I,
)
ZH_DATE_RE = re.compile(r"(20\d{2})年(\d{1,2})月(\d{1,2})日")
HKEJ_BLOCK_RE = re.compile(
    r'<div class="result">(.*?)</div>\s*(?=<div class="result">|</div>)',
    re.I | re.S,
)
HKEJ_LINK_RE = re.compile(r'<h3>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>\s*</h3>', re.I | re.S)
HKEJ_RECAP_RE = re.compile(r'<p class="recap">(.*?)(?:<a\b|</p>)', re.I | re.S)
HKEJ_TIME_RE = re.compile(r'<span class="timeStamp">(.*?)</span>', re.I | re.S)


def clean_html(text: str | None) -> str:
    if not text:
        return ""
    unescaped = html.unescape(text)
    stripped = TAG_RE.sub(" ", unescaped)
    return WS_RE.sub(" ", html.unescape(stripped)).strip()


def clean_title(title: str) -> str:
    return GNEWS_SUFFIX_RE.sub("", clean_html(title)).strip()


def normalize_title(title: str) -> str:
    return PUNCT_RE.sub("", clean_title(title).lower())


def make_item_id(prefix: str, title: str, url: str) -> str:
    norm = normalize_title(title)
    key = f"{prefix}|{norm}" if norm else f"{prefix}|{url}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def parse_date(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        parsed = email.utils.parsedate_to_datetime(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except Exception:
        pass
    try:
        parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except Exception:
        return None


def local_name(tag: str) -> str:
    return tag.split("}", 1)[1].lower() if "}" in tag else tag.lower()


def build_gnews_url(source: dict[str, Any], lookback: str) -> str:
    q = str(source["query"]).strip()
    if lookback and lookback != "all" and "when:" not in q:
        q = f"{q} when:{lookback}"
    params = {
        "q": q,
        "hl": source.get("hl", "en-US"),
        "gl": source.get("gl", "US"),
        "ceid": source.get("ceid", "US:en"),
    }
    return "https://news.google.com/rss/search?" + urllib.parse.urlencode(params)


def fetch_xml(url: str, timeout: int = 18) -> bytes:
    last_exc: Exception | None = None
    for attempt in range(3):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.5",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            return data[3:] if data.startswith(b"\xef\xbb\xbf") else data
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in (429, 503) and attempt < 2:
                time.sleep(3.0 * (attempt + 1))
                continue
            raise
    assert last_exc is not None
    raise last_exc


def parse_zh_date(raw: str | None) -> dt.datetime | None:
    """Parse Chinese date string like '2026年11月21日' into UTC datetime (12:00 HKT)."""
    if not raw:
        return None
    m = ZH_DATE_RE.search(raw)
    if not m:
        return None
    try:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return dt.datetime(y, mo, d, 12, 0, tzinfo=HKT).astimezone(UTC)
    except Exception:
        return None


def fetch_hkej_search_items(source: dict[str, Any], now: dt.datetime, timeout: int = 18) -> list[dict[str, Any]]:
    """Fetch public full-text search results directly from HKEJ (信報網站)."""
    q = str(source.get("query") or "世界宣明會").strip()
    url = "https://search.hkej.com/template/fulltextsearch/php/search.php?" + urllib.parse.urlencode({"q": q})
    req = urllib.request.Request(
        url,
        headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", errors="ignore")

    items: list[dict[str, Any]] = []
    for block in HKEJ_BLOCK_RE.findall(body):
        m_link = HKEJ_LINK_RE.search(block)
        if not m_link:
            continue
        href = m_link.group(1).strip()
        if href.startswith("//"):
            href = "https:" + href
        elif href.startswith("/"):
            href = "https://www.hkej.com" + href
        title = clean_title(m_link.group(2))
        if not title or not href:
            continue
        m_recap = HKEJ_RECAP_RE.search(block)
        recap = clean_html(m_recap.group(1)) if m_recap else ""
        m_time = HKEJ_TIME_RE.search(block)
        pub_dt = parse_zh_date(m_time.group(1) if m_time else "") or now
        items.append(
            {
                "title": title,
                "url": href,
                "summary": recap[:300],
                "outlet": "信報",
                "outlet_url": "https://www.hkej.com",
                "source_id": source["id"],
                "source_name": source["name"],
                "source_group": source.get("group", "hk"),
                "channel": source.get("channel", ""),
                "office_hint": source.get("office_hint", ""),
                "language": source.get("language", "ZH"),
                "published_at": pub_dt.isoformat().replace("+00:00", "Z"),
                "fetched_at": now.isoformat().replace("+00:00", "Z"),
            }
        )
    return items


def decode_gnews_url(source_url: str, timeout: int = 10) -> str:
    if not GNEWS_HOST_RE.match(source_url or ""):
        return source_url
    try:
        parsed = urllib.parse.urlparse(source_url)
        parts = parsed.path.split("/")
        if "articles" not in parts:
            return source_url
        idx = parts.index("articles")
        if idx + 1 >= len(parts) or not parts[idx + 1]:
            return source_url
        art_id = parts[idx + 1]

        page_req = urllib.request.Request(
            f"https://news.google.com/rss/articles/{art_id}",
            headers={"User-Agent": BROWSER_UA, "Accept": "text/html,*/*;q=0.8"},
        )
        with urllib.request.urlopen(page_req, timeout=timeout) as resp:
            page_html = resp.read().decode("utf-8", errors="ignore")

        sg_m = re.search(r'data-n-a-sg="([^"]+)"', page_html)
        ts_m = re.search(r'data-n-a-ts="([^"]+)"', page_html)
        if not sg_m or not ts_m:
            return source_url
        sg, ts = sg_m.group(1), ts_m.group(1)

        inner_req = [
            "garturlreq",
            [
                ["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
                "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0,
            ],
            art_id,
            int(ts),
            sg,
        ]
        payload = [[["Fbv4je", json.dumps(inner_req), None, "generic"]]]
        body = urllib.parse.urlencode({"f.req": json.dumps(payload)}).encode("utf-8")
        rpc_req = urllib.request.Request(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                "User-Agent": BROWSER_UA,
            },
            method="POST",
        )
        with urllib.request.urlopen(rpc_req, timeout=timeout) as resp:
            rpc_text = resp.read().decode("utf-8", errors="ignore")

        for line in rpc_text.splitlines():
            if "garturlres" not in line:
                continue
            outer = json.loads(line)
            inner = json.loads(outer[0][2])
            if isinstance(inner, list) and len(inner) >= 2 and isinstance(inner[1], str):
                cand = inner[1].strip()
                if cand.startswith(("https://", "http://")):
                    return cand
    except Exception:
        return source_url
    return source_url


def fetch_page_details(url: str, timeout: int = 8) -> tuple[str, str, dt.datetime | None]:
    """Fetch clean (meta_description, article_body_lead, true_published_dt) without sidebar/footer pollution."""
    if not url or GNEWS_HOST_RE.match(url):
        return "", "", None
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "").lower()
            if "html" not in ctype and ctype != "":
                return "", "", None
            raw = resp.read(180_000).decode("utf-8", errors="ignore")

        # Extract true publication timestamp from meta/JSON-LD if available
        true_pub: dt.datetime | None = None
        pm = META_PUB_RE.search(raw)
        if pm:
            true_pub = parse_date(pm.group(1))

        # Meta description (skip boilerplate subscription ads)
        m = META_DESC_RE.search(raw) or META_DESC_REV_RE.search(raw)
        meta_desc = clean_html(m.group(1))[:320] if m else ""
        if meta_desc and PROMO_META_RE.search(meta_desc):
            meta_desc = ""

        # Strip nav/footer/aside/header/script/style BEFORE reading paragraphs
        cleaned_html = NOISE_BLOCK_RE.sub(" ", raw)
        art_m = ARTICLE_BLOCK_RE.search(cleaned_html)
        scope = art_m.group(2) if art_m else cleaned_html
        paras = [clean_html(p) for p in P_TAG_RE.findall(scope)[:14]]
        lead = " ".join(p for p in paras if len(p) >= 25 and not PROMO_META_RE.search(p))[:1100]
        return meta_desc, lead, true_pub
    except Exception:
        return "", "", None


def parse_rss_items(xml_bytes: bytes, source: dict[str, Any], now: dt.datetime) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_bytes)
    items: list[dict[str, Any]] = []
    for elem in root.iter():
        if local_name(elem.tag) not in ("item", "entry"):
            continue
        title = ""
        link = ""
        desc = ""
        pub_raw = ""
        outlet = ""
        outlet_url = ""

        for child in elem:
            cname = local_name(child.tag)
            if cname == "title" and not title:
                title = child.text or ""
            elif cname == "link" and not link:
                link = (child.text or "").strip() or (child.attrib.get("href") or "").strip()
            elif cname in ("description", "summary", "content") and not desc:
                desc = child.text or ""
            elif cname in ("pubdate", "published", "updated") and not pub_raw:
                pub_raw = child.text or ""
            elif cname == "source":
                outlet = (child.text or "").strip()
                outlet_url = (child.attrib.get("url") or "").strip()

        cleaned_title = clean_title(title)
        if not cleaned_title or not link:
            continue

        cleaned_desc = clean_html(desc)
        if cleaned_desc and normalize_title(cleaned_desc).startswith(normalize_title(cleaned_title)[:25]):
            cleaned_desc = ""

        pub_dt = parse_date(pub_raw) or now
        items.append(
            {
                "title": cleaned_title,
                "url": link,
                "summary": cleaned_desc[:300],
                "outlet": outlet or source.get("short") or source.get("name") or "Media",
                "outlet_url": outlet_url,
                "source_id": source["id"],
                "source_name": source["name"],
                "source_group": source.get("group", "overseas"),
                "channel": source.get("channel", ""),
                "office_hint": source.get("office_hint", ""),
                "language": source.get("language", "EN"),
                "published_at": pub_dt.isoformat().replace("+00:00", "Z"),
                "fetched_at": now.isoformat().replace("+00:00", "Z"),
            }
        )
    return items


def is_stale_url(url: str, min_year: int) -> bool:
    u = url or ""
    if URL_OLD_YEAR_RE.search(u):
        m = URL_OLD_YEAR_RE.search(u)
        if m and int(m.group(1)) < min_year:
            return True
    # Legacy Christian Times HK 2000s-2010s re-crawled archives use big5_hkscs or low 5-digit Nid
    if "christiantimes.org.hk" in u.lower():
        if "big5_hkscs" in u.lower():
            return True
        nid_m = re.search(r"Nid=(\d+)", u, re.I)
        if nid_m and int(nid_m.group(1)) < 68000:
            return True
    # Skip WVI staff biography profile pages (e.g. wvi.org/bio/...)
    if "/bio/" in u.lower():
        return True
    return False


def write_alerts_rss(articles: list[dict[str, Any]], office_posts: list[dict[str, Any]], dashboard_url: str, now: dt.datetime) -> None:
    alert_items = [a for a in articles if a.get("risk_level") in ("high", "watch")]
    if not alert_items:
        alert_items = (articles[:15] + office_posts[:15])
        alert_items.sort(key=lambda x: str(x.get("published_at", "")), reverse=True)

    link_base = dashboard_url.rstrip("/") or DEFAULT_DASHBOARD_URL.rstrip("/")
    build_date = email.utils.format_datetime(now)

    rows: list[str] = []
    for a in alert_items[:50]:
        pub_dt = parse_date(a.get("published_at")) or now
        pub_rfc = email.utils.format_datetime(pub_dt)
        tag = a.get("group_label") or f"{a.get('office_label', 'WV')} · {a.get('channel_label', '')}"
        title = f"[{a.get('risk_label_zh', '')} · {tag}] {a.get('title', '')}"
        pr = " / ".join(a.get("priority_labels") or [])
        desc_parts = [
            f"來源：{a.get('outlet') or a.get('office_label', '')}（{tag}）",
            f"重點省市：{pr}" if pr else "",
            a.get("summary", ""),
        ]
        desc = "\n".join(x for x in desc_parts if x)
        rows.append(
            "    <item>\n"
            f"      <title>{xml_escape(title)}</title>\n"
            f"      <link>{xml_escape(a.get('url') or link_base)}</link>\n"
            f"      <guid isPermaLink=\"false\">{xml_escape(str(a.get('id', '')))}</guid>\n"
            f"      <pubDate>{pub_rfc}</pubDate>\n"
            f"      <description>{xml_escape(desc)}</description>\n"
            "    </item>"
        )

    rss = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        "  <channel>\n"
        "    <title>World Vision China 港媒、海外傳媒及全球分會監察</title>\n"
        f"    <link>{xml_escape(link_base)}/</link>\n"
        "    <description>自動追蹤香港與海外傳媒及 World Vision 各國分會關於中國內地工作之最新報導與社媒動態。</description>\n"
        "    <language>zh-Hant</language>\n"
        f"    <lastBuildDate>{build_date}</lastBuildDate>\n"
        + ("\n".join(rows) + "\n" if rows else "")
        + "  </channel>\n"
        "</rss>\n"
    )
    ALERTS_RSS_PATH.write_text(rss, encoding="utf-8")


def main() -> int:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    now = dt.datetime.now(UTC)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    lookback = os.environ.get("LOOKBACK_WINDOW", cfg.get("default_lookback", "365d")).strip()
    dashboard_url = os.environ.get("DASHBOARD_URL", DEFAULT_DASHBOARD_URL)
    per_source_decode = int(os.environ.get("PER_SOURCE_DECODE", "12"))
    per_source_body = int(os.environ.get("PER_SOURCE_BODY", "10"))
    max_age_days = int(cfg.get("max_age_days", 730))
    min_year = int(cfg.get("min_publish_year", 2024))
    cutoff = now - dt.timedelta(days=max_age_days)

    existing_media: dict[str, dict[str, Any]] = {}
    existing_office: dict[str, dict[str, Any]] = {}
    if OUTPUT_PATH.exists():
        try:
            old = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
            for a in old.get("articles", []):
                nt = normalize_title(str(a.get("title") or ""))
                if nt:
                    existing_media[nt] = a
            for p in old.get("office_posts", []):
                nt = normalize_title(str(p.get("title") or ""))
                if nt:
                    existing_office[nt] = p
        except Exception:
            pass

    # ------------------------------------------------------------------
    # TAB 1: Hong Kong & Overseas Media on World Vision China work
    # ------------------------------------------------------------------
    media_health: list[dict[str, Any]] = []
    merged_media: dict[str, dict[str, Any]] = {}
    # Re-validate existing media articles against latest strict rules
    for nt, prev in existing_media.items():
        if has_stale_title_year(prev.get("title", ""), min_year) or is_stale_url(prev.get("url", ""), min_year):
            continue
        if is_excluded_media_domain(prev.get("url", ""), cfg) or is_excluded_outlet(prev.get("outlet", ""), cfg):
            continue
        if PROMO_META_RE.search(prev.get("summary", "")):
            prev = dict(prev)
            prev["summary"] = ""
        rechecked = enrich_media_article(prev, cfg)
        pub_dt = parse_date(rechecked.get("published_at")) or now
        if rechecked["china_work_relevant"] and pub_dt >= cutoff and pub_dt.year >= min_year:
            merged_media[nt] = rechecked

    checked_media_misses: set[str] = set()
    media_new = 0
    for src in cfg.get("sources", []):
        h: dict[str, Any] = {
            "id": src["id"],
            "name": src["name"],
            "short": src.get("short", src["name"]),
            "group": src.get("group", "overseas"),
            "language": src.get("language", "EN"),
            "note": src.get("note", "Google News RSS"),
            "status": "skipped",
            "fetched": 0,
            "matched": 0,
            "message": "",
        }
        if not src.get("enabled", True):
            media_health.append(h)
            continue

        time.sleep(1.1)
        try:
            if src.get("type") == "hkej_search":
                raw_items = fetch_hkej_search_items(src, now, timeout=18)
            else:
                raw_items = parse_rss_items(fetch_xml(build_gnews_url(src, lookback), timeout=18), src, now)
            h["status"] = "ok"
            h["fetched"] = len(raw_items)
        except Exception as exc:
            h["status"] = "error"
            h["message"] = str(exc)[:140]
            media_health.append(h)
            continue

        raw_items.sort(key=lambda x: str(x.get("published_at", "")), reverse=True)
        matched_here = 0
        src_dec = 0
        src_body = 0

        for item in raw_items:
            if is_excluded_media_domain(item.get("outlet_url", ""), cfg) or is_excluded_outlet(item.get("outlet", ""), cfg):
                continue
            if has_stale_title_year(item["title"], min_year):
                continue
            pub_dt = parse_date(item.get("published_at")) or now
            if pub_dt < cutoff or pub_dt.year < min_year:
                continue

            nt = normalize_title(item["title"])
            if not nt or nt in checked_media_misses:
                continue
            if nt in merged_media:
                matched_here += 1
                continue

            direct_url = item["url"]
            if GNEWS_HOST_RE.match(direct_url) and src_dec < per_source_decode:
                decoded = decode_gnews_url(direct_url, timeout=10)
                if decoded != direct_url:
                    direct_url = decoded
                    src_dec += 1
                    time.sleep(0.12)
            item["url"] = direct_url

            if is_excluded_media_domain(direct_url, cfg) or is_stale_url(direct_url, min_year):
                checked_media_misses.add(nt)
                continue

            body_lead = ""
            if not GNEWS_HOST_RE.match(direct_url) and src_body < per_source_body:
                meta_desc, lead, true_pub = fetch_page_details(direct_url, timeout=6)
                src_body += 1
                if true_pub and (true_pub < cutoff or true_pub.year < min_year):
                    checked_media_misses.add(nt)
                    continue
                if true_pub and true_pub < pub_dt:
                    item["published_at"] = true_pub.isoformat().replace("+00:00", "Z")
                if meta_desc and len(meta_desc) > len(item.get("summary", "")):
                    item["summary"] = meta_desc
                body_lead = f"{meta_desc} {lead}"

            item["id"] = make_item_id("media", item["title"], direct_url)
            enriched = enrich_media_article(item, cfg, body_lead=body_lead)
            if not enriched["china_work_relevant"]:
                checked_media_misses.add(nt)
                continue

            host = extract_host(direct_url)
            if host and host != "news.google.com":
                enriched["domain"] = host

            merged_media[nt] = enriched
            matched_here += 1
            media_new += 1

        h["matched"] = matched_here
        media_health.append(h)
        print(f"  [media] {src['id']:22s} ok fetched={h['fetched']:3d} matched={matched_here}", flush=True)

    # Merge manually curated press clippings (e.g. paywalled / WAF-protected HK outlets like HKET)
    if MANUAL_CLIPPINGS_PATH.exists():
        try:
            manual_rows = json.loads(MANUAL_CLIPPINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(manual_rows, list) and manual_rows:
                m_matched = 0
                for row in manual_rows:
                    title = clean_title(str(row.get("title") or ""))
                    url = str(row.get("url") or "").strip()
                    if not title or not url:
                        continue
                    nt = normalize_title(title)
                    pub_dt = parse_date(row.get("published_at")) or now
                    if pub_dt < cutoff or pub_dt.year < min_year:
                        continue
                    item = {
                        "title": title,
                        "url": url,
                        "summary": clean_html(str(row.get("summary") or ""))[:320],
                        "outlet": str(row.get("outlet") or "香港傳媒"),
                        "outlet_url": "",
                        "source_id": "manual_clippings",
                        "source_name": "手動補錄剪報（付費牆／報章補遺）",
                        "source_group": str(row.get("group") or "hk"),
                        "channel": "",
                        "office_hint": "",
                        "language": str(row.get("language") or "ZH"),
                        "published_at": pub_dt.isoformat().replace("+00:00", "Z"),
                        "fetched_at": now.isoformat().replace("+00:00", "Z"),
                        "id": make_item_id("media", title, url),
                    }
                    enriched = enrich_media_article(item, cfg)
                    enriched["china_work_relevant"] = True
                    enriched["manual_clipping"] = True
                    host = extract_host(url)
                    if host:
                        enriched["domain"] = host
                    if nt not in merged_media:
                        media_new += 1
                    merged_media[nt] = enriched
                    m_matched += 1
                media_health.append(
                    {
                        "id": "manual_clippings",
                        "name": "手動補錄剪報（付費牆／報章補遺）",
                        "short": "手動補錄",
                        "group": "hk",
                        "language": "ZH",
                        "note": "scripts/manual_clippings.json",
                        "status": "ok",
                        "fetched": len(manual_rows),
                        "matched": m_matched,
                        "message": "",
                    }
                )
        except Exception as exc:
            media_health.append(
                {
                    "id": "manual_clippings",
                    "name": "手動補錄剪報（付費牆／報章補遺）",
                    "short": "手動補錄",
                    "group": "hk",
                    "language": "ZH",
                    "note": "scripts/manual_clippings.json",
                    "status": "error",
                    "fetched": 0,
                    "matched": 0,
                    "message": str(exc)[:140],
                }
            )

    final_media = sorted(merged_media.values(), key=lambda x: str(x.get("published_at", "")), reverse=True)
    final_media = final_media[: int(cfg.get("max_articles", 800))]

    # ------------------------------------------------------------------
    # TAB 2: World Vision Offices (Instagram / LinkedIn / Facebook / Web)
    # ------------------------------------------------------------------
    office_health: list[dict[str, Any]] = []
    merged_office: dict[str, dict[str, Any]] = {}
    for nt, prev in existing_office.items():
        if has_stale_title_year(prev.get("title", ""), min_year) or is_stale_url(prev.get("url", ""), min_year):
            continue
        rechecked = enrich_office_post(prev, cfg)
        pub_dt = parse_date(rechecked.get("published_at")) or now
        if rechecked["china_work_relevant"] and pub_dt >= cutoff and pub_dt.year >= min_year:
            merged_office[nt] = rechecked

    checked_office_misses: set[str] = set()
    office_new = 0
    for src in cfg.get("office_sources", []):
        h = {
            "id": src["id"],
            "name": src["name"],
            "channel": src.get("channel", "website"),
            "language": src.get("language", "EN"),
            "note": src.get("note", "Google News RSS"),
            "status": "skipped",
            "fetched": 0,
            "matched": 0,
            "message": "",
        }
        if not src.get("enabled", True):
            office_health.append(h)
            continue

        time.sleep(1.1)
        try:
            raw_items = parse_rss_items(fetch_xml(build_gnews_url(src, lookback), timeout=18), src, now)
            h["status"] = "ok"
            h["fetched"] = len(raw_items)
        except Exception as exc:
            h["status"] = "error"
            h["message"] = str(exc)[:140]
            office_health.append(h)
            continue

        raw_items.sort(key=lambda x: str(x.get("published_at", "")), reverse=True)
        matched_here = 0
        src_dec = 0
        src_body = 0

        for item in raw_items:
            if has_stale_title_year(item["title"], min_year):
                continue
            pub_dt = parse_date(item.get("published_at")) or now
            if pub_dt < cutoff or pub_dt.year < min_year:
                continue

            nt = normalize_title(item["title"])
            if not nt or nt in checked_office_misses:
                continue
            if nt in merged_office:
                matched_here += 1
                continue

            direct_url = item["url"]
            if GNEWS_HOST_RE.match(direct_url) and src_dec < per_source_decode:
                decoded = decode_gnews_url(direct_url, timeout=10)
                if decoded != direct_url:
                    direct_url = decoded
                    src_dec += 1
                    time.sleep(0.12)
            item["url"] = direct_url

            if is_stale_url(direct_url, min_year):
                checked_office_misses.add(nt)
                continue

            # For social posts (IG/LI/FB), og:description often contains full post caption
            body_lead = ""
            if not GNEWS_HOST_RE.match(direct_url) and src_body < per_source_body:
                meta_desc, lead, true_pub = fetch_page_details(direct_url, timeout=6)
                src_body += 1
                if true_pub and (true_pub < cutoff or true_pub.year < min_year):
                    checked_office_misses.add(nt)
                    continue
                if true_pub and true_pub < pub_dt:
                    item["published_at"] = true_pub.isoformat().replace("+00:00", "Z")
                if meta_desc and len(meta_desc) > len(item.get("summary", "")):
                    item["summary"] = meta_desc
                body_lead = f"{meta_desc} {lead}"

            item["id"] = make_item_id("office", item["title"], direct_url)
            enriched = enrich_office_post(item, cfg, body_lead=body_lead)
            if not enriched["china_work_relevant"]:
                checked_office_misses.add(nt)
                continue

            host = extract_host(direct_url)
            if host and host != "news.google.com":
                enriched["domain"] = host

            merged_office[nt] = enriched
            matched_here += 1
            office_new += 1

        h["matched"] = matched_here
        office_health.append(h)
        print(f"  [office] {src['id']:21s} ok fetched={h['fetched']:3d} matched={matched_here}", flush=True)

    final_office = sorted(merged_office.values(), key=lambda x: str(x.get("published_at", "")), reverse=True)
    final_office = final_office[: int(cfg.get("max_office_posts", 800))]

    output = {
        "brand_name": cfg.get("brand_name", "World Vision China（世界宣明會・中國內地工作）"),
        "updated_at": now.isoformat().replace("+00:00", "Z"),
        "updated_at_hkt": now.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT"),
        "lookback_window": lookback,
        "priority_regions": [{"id": r["id"], "label": r["label"]} for r in cfg.get("priority_regions", [])],
        "wv_offices": [{"id": o["id"], "label": o["label"]} for o in cfg.get("wv_offices", [])],
        "risk_levels": {k: {"label_zh": v["label_zh"], "priority": v["priority"]} for k, v in cfg.get("risk_levels", {}).items()},
        "topics": {k: {"label_zh": v["label_zh"]} for k, v in cfg.get("topics", {}).items()},
        "source_health": media_health,
        "office_source_health": office_health,
        "total_articles": len(final_media),
        "total_office_posts": len(final_office),
        "articles": final_media,
        "office_posts": final_office,
    }

    OUTPUT_PATH.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_alerts_rss(final_media, final_office, dashboard_url, now)

    ok_m = sum(1 for s in media_health if s["status"] == "ok")
    ok_o = sum(1 for s in office_health if s["status"] == "ok")
    print(
        f"[fetch_media] done | media_ok={ok_m}/{len(media_health)} total_media={len(final_media)} (+{media_new}) "
        f"| office_ok={ok_o}/{len(office_health)} total_office={len(final_office)} (+{office_new})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Zero-API-key media monitor for Hong Kong & Overseas coverage of World Vision China.

Pure Python 3.12 standard library — zero pip dependencies, zero API keys required.
Fetches public Google News RSS feeds across Hong Kong and Overseas media, decodes
Google News redirect URLs to direct publisher URLs, extracts meta descriptions
to enrich summaries and verify World Vision + China relevance, excludes Mainland
state media & World Vision's own websites, classifies risk/sentiment & 6 priority
China regions, and writes:
  - docs/data/news.json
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
    enrich_article,
    extract_host,
    is_excluded_domain,
    is_excluded_outlet,
)

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "scripts" / "config.json"
DATA_DIR = ROOT / "docs" / "data"
OUTPUT_PATH = DATA_DIR / "news.json"
ALERTS_RSS_PATH = DATA_DIR / "alerts.xml"

UTC = dt.timezone.utc
HKT = dt.timezone(dt.timedelta(hours=8))
DEFAULT_DASHBOARD_URL = "https://samanthahsk.github.io/wv-social-monitor/"

USER_AGENT = "Mozilla/5.0 (compatible; WorldVisionChinaMediaMonitor/1.0; +https://github.com/)"
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
GNEWS_SUFFIX_RE = re.compile(r"\s+[-|–—]\s+[^-|–—]{1,45}$")
PUNCT_RE = re.compile(r"[^\w\u4e00-\u9fff]+")
GNEWS_HOST_RE = re.compile(r"^https?://news\.google\.com/rss/articles/", re.I)

META_DESC_RE = re.compile(
    r'<meta[^>]+(?:property=["\']og:description["\']|name=["\']description["\'])[^>]+content=["\']([^"\']+)["\']',
    re.I,
)
META_DESC_REV_RE = re.compile(
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property=["\']og:description["\']|name=["\']description["\'])',
    re.I,
)
P_TAG_RE = re.compile(r"<p[^>]*>(.*?)</p>", re.I | re.S)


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


def make_article_id(title: str, outlet: str, url: str) -> str:
    norm = normalize_title(title)
    key = f"{norm}|{outlet.lower()}" if norm else url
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


def build_source_url(source: dict[str, Any], lookback: str) -> str:
    stype = source.get("type", "gnews_custom")
    if stype == "rss":
        return str(source["url"])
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
    for attempt in range(2):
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
            if exc.code in (429, 503) and attempt == 0:
                time.sleep(2.5)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def decode_gnews_url(source_url: str, timeout: int = 10) -> str:
    """Resolve Google News RSS redirect URL to direct publisher URL (stdlib only)."""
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


def fetch_article_snippet(url: str, timeout: int = 8) -> tuple[str, str]:
    """Best-effort fetch of (meta_description, body_lead) from a direct article URL."""
    if not url or GNEWS_HOST_RE.match(url):
        return "", ""
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "").lower()
            if "html" not in ctype and ctype != "":
                return "", ""
            raw = resp.read(160_000).decode("utf-8", errors="ignore")
        m = META_DESC_RE.search(raw) or META_DESC_REV_RE.search(raw)
        meta_desc = clean_html(m.group(1))[:320] if m else ""
        paras = [clean_html(p) for p in P_TAG_RE.findall(raw)[:12]]
        lead = " ".join(p for p in paras if len(p) >= 25)[:900]
        return meta_desc, lead
    except Exception:
        return "", ""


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

        # Clean Google News boilerplate description (which often just repeats the title + outlet)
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
                "language": source.get("language", "EN"),
                "published_at": pub_dt.isoformat().replace("+00:00", "Z"),
                "fetched_at": now.isoformat().replace("+00:00", "Z"),
            }
        )
    return items


def write_alerts_rss(articles: list[dict[str, Any]], dashboard_url: str, now: dt.datetime) -> None:
    alert_items = [a for a in articles if a.get("risk_level") in ("high", "watch")]
    if not alert_items:
        alert_items = articles[:25]

    link_base = dashboard_url.rstrip("/") or DEFAULT_DASHBOARD_URL.rstrip("/")
    build_date = email.utils.format_datetime(now)

    rows: list[str] = []
    for a in alert_items[:50]:
        pub_dt = parse_date(a.get("published_at")) or now
        pub_rfc = email.utils.format_datetime(pub_dt)
        title = f"[{a.get('risk_label_zh', '')} · {a.get('group_label', '')}] {a.get('title', '')}"
        pr = " / ".join(a.get("priority_labels") or [])
        trigs = "、".join(a.get("risk_triggers") or [])
        desc_parts = [
            f"傳媒：{a.get('outlet', '')}（{a.get('group_label', '')}）",
            f"重點省市：{pr}" if pr else "",
            f"風險／情緒詞：{trigs}" if trigs else "",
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
        "    <title>World Vision China 港媒及海外傳媒監察預警</title>\n"
        f"    <link>{xml_escape(link_base)}/</link>\n"
        "    <description>自動追蹤香港傳媒及海外主要傳媒對 World Vision China（世界宣明會中國內地工作）的報導與風險動態。</description>\n"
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
    per_source_decode = int(os.environ.get("PER_SOURCE_DECODE", "18"))
    per_source_body = int(os.environ.get("PER_SOURCE_BODY", "15"))
    max_age_days = int(cfg.get("max_age_days", 730))
    cutoff = now - dt.timedelta(days=max_age_days)

    # Load existing articles so we preserve history and avoid re-decoding/re-fetching known URLs
    existing_by_norm: dict[str, dict[str, Any]] = {}
    if OUTPUT_PATH.exists():
        try:
            old = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
            for a in old.get("articles", []):
                nt = normalize_title(str(a.get("title") or ""))
                if nt:
                    existing_by_norm[nt] = a
        except Exception:
            pass

    source_health: list[dict[str, Any]] = []
    merged_by_norm: dict[str, dict[str, Any]] = dict(existing_by_norm)
    checked_misses: set[str] = set()
    decoded_count = 0
    body_read_count = 0
    new_matched_total = 0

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
            h["message"] = "已停用"
            source_health.append(h)
            continue

        feed_url = build_source_url(src, lookback)
        time.sleep(0.8)
        try:
            xml_bytes = fetch_xml(feed_url, timeout=18)
            raw_items = parse_rss_items(xml_bytes, src, now)
            h["status"] = "ok"
            h["fetched"] = len(raw_items)
        except Exception as exc:
            h["status"] = "error"
            h["message"] = str(exc)[:140]
            source_health.append(h)
            continue

        # Process newest articles first so recent coverage always gets decode priority
        raw_items.sort(key=lambda x: str(x.get("published_at", "")), reverse=True)
        matched_here = 0
        src_decoded = 0
        src_body = 0

        for item in raw_items:
            if is_excluded_domain(item.get("outlet_url", ""), cfg) or is_excluded_outlet(item.get("outlet", ""), cfg):
                continue

            pub_dt = parse_date(item.get("published_at")) or now
            if pub_dt < cutoff:
                continue

            nt = normalize_title(item["title"])
            if not nt or nt in checked_misses:
                continue

            # Reuse already-decoded / enriched article if seen before
            prev = merged_by_norm.get(nt)
            if prev:
                updated_prev = enrich_article(prev, cfg)
                if (
                    updated_prev["matched_keywords"]
                    and updated_prev["china_related"]
                    and not is_excluded_domain(updated_prev.get("url", ""), cfg)
                    and not is_excluded_outlet(updated_prev.get("outlet", ""), cfg)
                ):
                    merged_by_norm[nt] = updated_prev
                    matched_here += 1
                continue

            # Decode Google News redirect URL once per new article
            direct_url = item["url"]
            if GNEWS_HOST_RE.match(direct_url) and src_decoded < per_source_decode:
                decoded = decode_gnews_url(direct_url, timeout=10)
                if decoded != direct_url:
                    direct_url = decoded
                    src_decoded += 1
                    decoded_count += 1
                    time.sleep(0.12)
            item["url"] = direct_url

            if is_excluded_domain(direct_url, cfg):
                checked_misses.add(nt)
                continue

            # Optional meta/lead extraction for richer summary & World Vision + China verification
            extra_body = ""
            if not GNEWS_HOST_RE.match(direct_url) and src_body < per_source_body:
                meta_desc, lead = fetch_article_snippet(direct_url, timeout=8)
                src_body += 1
                body_read_count += 1
                if meta_desc and len(meta_desc) > len(item.get("summary", "")):
                    item["summary"] = meta_desc
                extra_body = f"{meta_desc} {lead}"

            item["id"] = make_article_id(item["title"], item["outlet"], direct_url)
            enriched = enrich_article(item, cfg, extra_body=extra_body)

            # Strict World Vision + China filter!
            if not enriched["matched_keywords"] or not enriched["china_related"]:
                checked_misses.add(nt)
                continue

            host = extract_host(direct_url)
            if host and host != "news.google.com":
                enriched["domain"] = host

            merged_by_norm[nt] = enriched
            matched_here += 1
            new_matched_total += 1

        h["matched"] = matched_here
        source_health.append(h)

    # Prune old articles & sort newest first
    final_articles: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for art in merged_by_norm.values():
        if is_excluded_domain(art.get("url", ""), cfg) or is_excluded_outlet(art.get("outlet", ""), cfg):
            continue
        if not art.get("matched_keywords") or not art.get("china_related"):
            continue
        aid = str(art.get("id") or "")
        if not aid or aid in seen_ids:
            continue
        pub_dt = parse_date(art.get("published_at")) or now
        if pub_dt < cutoff:
            continue
        seen_ids.add(aid)
        final_articles.append(art)

    final_articles.sort(key=lambda x: str(x.get("published_at", "")), reverse=True)
    final_articles = final_articles[: int(cfg.get("max_articles", 1000))]

    output = {
        "brand_name": cfg.get("brand_name", "World Vision China（世界宣明會・中國）"),
        "updated_at": now.isoformat().replace("+00:00", "Z"),
        "updated_at_hkt": now.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT"),
        "lookback_window": lookback,
        "brand_terms": cfg.get("brand_terms", []),
        "priority_regions": [
            {"id": r["id"], "label": r["label"]} for r in cfg.get("priority_regions", [])
        ],
        "risk_levels": {
            k: {"label_zh": v["label_zh"], "priority": v["priority"]}
            for k, v in cfg.get("risk_levels", {}).items()
        },
        "topics": {
            k: {"label_zh": v["label_zh"]}
            for k, v in cfg.get("topics", {}).items()
        },
        "source_health": source_health,
        "total_articles": len(final_articles),
        "articles": final_articles,
    }

    OUTPUT_PATH.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    write_alerts_rss(final_articles, dashboard_url, now)

    ok_sources = sum(1 for s in source_health if s["status"] == "ok")
    print(
        f"[fetch_media] done | sources_ok={ok_sources}/{len(source_health)} "
        f"| decoded={decoded_count} | body_reads={body_read_count} "
        f"| new={new_matched_total} | total={len(final_articles)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

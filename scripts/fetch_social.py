#!/usr/bin/env python3
"""Fetch WeChat Official Account articles & Weibo posts mentioning World Vision
via pluggable Apify (Free Tier friendly) and/or TikHub REST APIs.

Pure Python 3.12 standard library — zero external pip dependencies required.
Outputs:
  - docs/data/posts.json   (dashboard dataset + provider health + stats)
  - docs/data/alerts.xml   (RSS 2.0 feed of high-risk / watch mentions)

Environment variables:
  APIFY_API_TOKEN   Optional. Enables Apify WeChat + Weibo scrapers (US$5/mo free credit).
  TIKHUB_API_KEY    Optional. Enables TikHub WeChat Search V2 + Weibo Web V2 APIs.
  LOOKBACK_WINDOW   Optional. 'day' | 'week' | 'half_year' | 'all' (default: 'week').
  DASHBOARD_URL     Optional. Public URL for RSS feed links.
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
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from classifier import enrich_post

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "scripts" / "config.json"
DATA_DIR = ROOT / "docs" / "data"
POSTS_PATH = DATA_DIR / "posts.json"
ALERTS_RSS_PATH = DATA_DIR / "alerts.xml"

UTC = dt.timezone.utc
HKT = dt.timezone(dt.timedelta(hours=8))
USER_AGENT = "WorldVisionSocialMonitor/1.0 (+https://github.com/samanthahsk/wv-social-monitor)"


def load_config() -> dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", str(raw), flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clean_url(url: str | None) -> str:
    if not url:
        return ""
    u = str(url).strip()
    if u.startswith("//"):
        u = "https:" + u
    return u


def parse_timestamp(val: Any, fallback_now: dt.datetime) -> str:
    """Normalize diverse timestamp formats into UTC ISO-8601 string."""
    if val is None or val == "":
        return fallback_now.isoformat().replace("+00:00", "Z")

    # Numeric epoch (seconds or milliseconds)
    if isinstance(val, (int, float)) or (isinstance(val, str) and re.fullmatch(r"\d{10,13}", val.strip())):
        try:
            num = float(val)
            if num > 1e12:
                num /= 1000.0
            if 1_200_000_000 < num < 2_500_000_000:
                return dt.datetime.fromtimestamp(num, tz=UTC).isoformat().replace("+00:00", "Z")
        except Exception:
            pass

    raw = str(val).strip()
    if not raw:
        return fallback_now.isoformat().replace("+00:00", "Z")

    # ISO-8601
    try:
        iso = raw.replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(iso)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=HKT)
        return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")
    except Exception:
        pass

    # RFC 2822 / Weibo standard format ("Wed Dec 30 14:20:00 +0800 2026")
    for fmt in (
        "%a %b %d %H:%M:%S %z %Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
    ):
        try:
            parsed = dt.datetime.strptime(raw, fmt)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=HKT)
            return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")
        except Exception:
            pass

    # Chinese relative timestamps (e.g. "3分钟前", "2小时前", "刚刚", "昨天 14:30", "12月30日 10:15")
    now_hkt = fallback_now.astimezone(HKT)
    if "刚刚" in raw or "剛剛" in raw:
        return fallback_now.isoformat().replace("+00:00", "Z")
    m = re.search(r"(\d+)\s*(?:秒|sec)", raw, re.I)
    if m:
        return (fallback_now - dt.timedelta(seconds=int(m.group(1)))).isoformat().replace("+00:00", "Z")
    m = re.search(r"(\d+)\s*(?:分钟|分鐘|min)", raw, re.I)
    if m:
        return (fallback_now - dt.timedelta(minutes=int(m.group(1)))).isoformat().replace("+00:00", "Z")
    m = re.search(r"(\d+)\s*(?:小时|小時|hour|hr)", raw, re.I)
    if m:
        return (fallback_now - dt.timedelta(hours=int(m.group(1)))).isoformat().replace("+00:00", "Z")
    m = re.search(r"(\d+)\s*(?:天|日|day)", raw, re.I)
    if m:
        return (fallback_now - dt.timedelta(days=int(m.group(1)))).isoformat().replace("+00:00", "Z")
    m = re.search(r"(?:昨天|昨日)\s*(\d{1,2}):(\d{2})", raw)
    if m:
        y = now_hkt - dt.timedelta(days=1)
        t = y.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
        return t.astimezone(UTC).isoformat().replace("+00:00", "Z")
    m = re.search(r"(\d{1,2})[月\-/](\d{1,2})日?(?:\s*(\d{1,2}):(\d{2}))?", raw)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        hour = int(m.group(3)) if m.group(3) else 0
        minute = int(m.group(4)) if m.group(4) else 0
        year = now_hkt.year
        try:
            cand = dt.datetime(year, month, day, hour, minute, tzinfo=HKT)
            if cand > now_hkt + dt.timedelta(days=2):
                cand = cand.replace(year=year - 1)
            return cand.astimezone(UTC).isoformat().replace("+00:00", "Z")
        except Exception:
            pass

    return fallback_now.isoformat().replace("+00:00", "Z")


def safe_int(val: Any) -> int:
    if val is None or isinstance(val, bool):
        return 0
    if isinstance(val, (int, float)):
        return max(0, int(val))
    s = str(val).strip().replace(",", "").replace("+", "")
    if not s:
        return 0
    m = re.match(r"^([\d.]+)\s*[万萬wW]$", s)
    if m:
        return int(float(m.group(1)) * 10000)
    m = re.match(r"^([\d.]+)\s*[kK]$", s)
    if m:
        return int(float(m.group(1)) * 1000)
    try:
        return max(0, int(float(s)))
    except Exception:
        return 0


def make_post_id(platform: str, url: str, author: str, title_or_text: str, native_id: str = "") -> str:
    if native_id:
        basis = f"{platform}:id:{native_id}"
    elif url and "weixin.sogou.com/link" not in url:
        # Strip transient query params for stable dedup
        basis = f"{platform}:url:{url.split('#')[0]}"
    else:
        norm = re.sub(r"\s+", "", f"{author}|{title_or_text[:80]}").lower()
        basis = f"{platform}:hash:{norm}"
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]


def http_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: int = 45,
) -> Any:
    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    if headers:
        req_headers.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else []


# ---------------------------------------------------------------------------
# Provider 1: Apify (Free Tier friendly — US$5/month free credit)
# ---------------------------------------------------------------------------

def run_apify_actor(
    api_base: str,
    actor_id: str,
    token: str,
    actor_input: dict[str, Any],
    timeout: int = 180,
) -> list[dict[str, Any]]:
    """Run an Apify actor synchronously and return dataset items."""
    url = f"{api_base.rstrip('/')}/acts/{actor_id}/run-sync-get-dataset-items?format=json&clean=true"
    res = http_json(
        url,
        method="POST",
        headers={"Authorization": f"Bearer {token}"},
        payload=actor_input,
        timeout=timeout,
    )
    if isinstance(res, list):
        return [r for r in res if isinstance(r, dict)]
    if isinstance(res, dict) and isinstance(res.get("items"), list):
        return [r for r in res["items"] if isinstance(r, dict)]
    return []


def fetch_apify_wechat(
    token: str,
    queries: list[str],
    cfg: dict[str, Any],
    lookback: str,
    now: dt.datetime,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    apify_cfg = cfg["providers"]["apify"]
    wc_cfg = apify_cfg["wechat"]
    health: dict[str, Any] = {
        "id": "apify_wechat",
        "name": "微信公眾號（Apify）",
        "platform": "wechat",
        "provider": "apify",
        "status": "skipped",
        "fetched": 0,
        "matched": 0,
        "message": "",
    }
    if not wc_cfg.get("enabled", True):
        health["message"] = "已停用"
        return [], health

    search_source = wc_cfg.get("search_source", "wechat")
    publish_time = lookback if lookback in ("day", "week", "half_year", "all") else wc_cfg.get("search_publish_time", "week")

    def _build_input(source_mode: str) -> dict[str, Any]:
        inp: dict[str, Any] = {
            "keywords": queries,
            "searchSource": source_mode,
            "includeContent": bool(wc_cfg.get("include_content", False)),
            "includeStats": bool(wc_cfg.get("include_stats", False)),
            "maxItems": int(wc_cfg.get("max_items", 40)),
            "maxPages": int(wc_cfg.get("max_pages", 1)),
            "monitorMode": bool(wc_cfg.get("monitor_mode", True)),
            "monitorStateName": str(wc_cfg.get("monitor_state_name", "wv-wechat-watch")),
        }
        if source_mode == "wechat":
            inp["searchSort"] = wc_cfg.get("search_sort", "latest")
            inp["searchPublishTime"] = publish_time
        return inp

    rows: list[dict[str, Any]] = []
    used_source = search_source
    try:
        rows = run_apify_actor(
            apify_cfg["api_base"],
            wc_cfg["actor_id"],
            token,
            _build_input(search_source),
            timeout=int(apify_cfg.get("timeout_seconds", 180)),
        )
        if not rows and search_source == "wechat" and wc_cfg.get("fallback_to_sogou", True):
            used_source = "sogou"
            rows = run_apify_actor(
                apify_cfg["api_base"],
                wc_cfg["actor_id"],
                token,
                _build_input("sogou"),
                timeout=int(apify_cfg.get("timeout_seconds", 180)),
            )
    except Exception as exc:
        if search_source == "wechat" and wc_cfg.get("fallback_to_sogou", True):
            try:
                used_source = "sogou"
                rows = run_apify_actor(
                    apify_cfg["api_base"],
                    wc_cfg["actor_id"],
                    token,
                    _build_input("sogou"),
                    timeout=int(apify_cfg.get("timeout_seconds", 180)),
                )
            except Exception as exc2:
                health["status"] = "error"
                health["message"] = f"WeChat/Sogou 請求失敗：{str(exc2)[:160]}"
                return [], health
        else:
            health["status"] = "error"
            health["message"] = f"請求失敗：{str(exc)[:160]}"
            return [], health

    posts: list[dict[str, Any]] = []
    for r in rows:
        rtype = str(r.get("type", "article")).lower()
        if rtype not in ("article", "album-article", ""):
            continue
        title = strip_html(r.get("title"))
        snippet = strip_html(r.get("snippet") or r.get("digest") or r.get("contentText"))
        if not title and not snippet:
            continue
        author = strip_html(r.get("accountName") or r.get("author") or r.get("accountAlias") or "微信公眾號")
        url = clean_url(r.get("articleUrl") or r.get("url") or r.get("sogouUrl"))
        stats = r.get("stats") if isinstance(r.get("stats"), dict) else {}
        pub_iso = parse_timestamp(r.get("publishedAt") or r.get("publishedTs") or r.get("publishTime"), now)
        native_id = str(r.get("mid") or r.get("id") or "")
        posts.append(
            {
                "id": make_post_id("wechat", url, author, title or snippet, native_id),
                "platform": "wechat",
                "platform_label": "微信微文",
                "provider": "apify",
                "title": title or snippet[:60],
                "summary": snippet[:280] if snippet else title,
                "content": (strip_html(r.get("contentText")) or snippet)[:1000],
                "author": author,
                "author_id": str(r.get("accountId") or r.get("accountAlias") or ""),
                "author_verified": bool(r.get("verifiedEntity")),
                "author_verified_info": strip_html(r.get("verifiedEntity")),
                "url": url,
                "published_at": pub_iso,
                "fetched_at": now.isoformat().replace("+00:00", "Z"),
                "search_query": str(r.get("keyword") or ""),
                "metrics": {
                    "reads": safe_int(stats.get("reads") or r.get("readCount")),
                    "likes": safe_int(stats.get("likes") or r.get("likeCount")),
                    "comments": safe_int(stats.get("comments") or r.get("commentCount")),
                    "shares": safe_int(stats.get("shares") or stats.get("wows") or r.get("shareCount")),
                },
            }
        )

    health["status"] = "ok"
    health["fetched"] = len(posts)
    health["message"] = f"來源：{used_source}（monitorMode={'開' if wc_cfg.get('monitor_mode', True) else '關'}）"
    return posts, health


def fetch_apify_weibo(
    token: str,
    queries: list[str],
    cfg: dict[str, Any],
    now: dt.datetime,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    apify_cfg = cfg["providers"]["apify"]
    wb_cfg = apify_cfg["weibo"]
    health: dict[str, Any] = {
        "id": "apify_weibo",
        "name": "微博推文（Apify）",
        "platform": "weibo",
        "provider": "apify",
        "status": "skipped",
        "fetched": 0,
        "matched": 0,
        "message": "",
    }
    if not wb_cfg.get("enabled", True):
        health["message"] = "已停用"
        return [], health

    actor_input = {
        "searchKeywords": queries,
        "maxPostsPerKeyword": int(wb_cfg.get("max_posts_per_keyword", 30)),
        "maxPostsPerProfile": int(wb_cfg.get("max_posts_per_profile", 0)),
    }
    try:
        rows = run_apify_actor(
            apify_cfg["api_base"],
            wb_cfg["actor_id"],
            token,
            actor_input,
            timeout=int(apify_cfg.get("timeout_seconds", 180)),
        )
    except Exception as exc:
        health["status"] = "error"
        health["message"] = f"請求失敗：{str(exc)[:160]}"
        return [], health

    posts: list[dict[str, Any]] = []
    for r in rows:
        rec_type = str(r.get("record_type") or r.get("_type") or "").lower()
        if rec_type in ("summary", "info", "profile-scraped", "comment-scraped"):
            continue
        raw_text = (
            r.get("text")
            or r.get("full_text")
            or r.get("content")
            or r.get("mblog_text")
            or r.get("raw_text")
            or ""
        )
        text = strip_html(raw_text)
        if not text:
            continue
        author = strip_html(
            r.get("author_name")
            or r.get("screen_name")
            or r.get("user_name")
            or (r.get("user") or {}).get("screen_name")
            or "微博用戶"
        )
        author_uid = str(
            r.get("author_uid")
            or r.get("user_id")
            or (r.get("user") or {}).get("id")
            or ""
        )
        native_id = str(r.get("post_id") or r.get("mid") or r.get("id") or r.get("bid") or "")
        url = clean_url(r.get("post_url") or r.get("url") or r.get("mblog_url"))
        if not url and native_id:
            url = f"https://m.weibo.cn/detail/{native_id}"
        pub_iso = parse_timestamp(
            r.get("created_at") or r.get("published_at") or r.get("publish_time") or r.get("timestamp"),
            now,
        )
        # Use first line / concise excerpt as card headline
        first_line = text.split("\n")[0].strip()
        headline = first_line[:90] + ("…" if len(first_line) > 90 else "")
        posts.append(
            {
                "id": make_post_id("weibo", url, author, text, native_id),
                "platform": "weibo",
                "platform_label": "微博推文",
                "provider": "apify",
                "title": headline,
                "summary": text[:280],
                "content": text[:1000],
                "author": author,
                "author_id": author_uid,
                "author_verified": bool(r.get("author_verified") or r.get("verified")),
                "author_verified_info": strip_html(r.get("verified_reason") or r.get("source_client") or ""),
                "url": url,
                "published_at": pub_iso,
                "fetched_at": now.isoformat().replace("+00:00", "Z"),
                "search_query": str(r.get("keyword") or r.get("search_keyword") or ""),
                "metrics": {
                    "reads": 0,
                    "likes": safe_int(r.get("likes_count") or r.get("attitudes_count") or r.get("like_count")),
                    "comments": safe_int(r.get("comments_count") or r.get("comment_count")),
                    "shares": safe_int(r.get("reposts_count") or r.get("repost_count")),
                },
            }
        )

    health["status"] = "ok"
    health["fetched"] = len(posts)
    health["message"] = f"已掃描 {len(queries)} 組關鍵詞（綜合／實時／熱門分頁）"
    return posts, health


# ---------------------------------------------------------------------------
# Provider 2: TikHub (Optional — activates automatically if TIKHUB_API_KEY set)
# ---------------------------------------------------------------------------

def fetch_tikhub_wechat(
    api_key: str,
    queries: list[str],
    cfg: dict[str, Any],
    lookback: str,
    now: dt.datetime,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    th_cfg = cfg["providers"]["tikhub"]
    wc_cfg = th_cfg["wechat"]
    health: dict[str, Any] = {
        "id": "tikhub_wechat",
        "name": "微信搜一搜 V2（TikHub）",
        "platform": "wechat",
        "provider": "tikhub",
        "status": "skipped",
        "fetched": 0,
        "matched": 0,
        "message": "",
    }
    if not wc_cfg.get("enabled", True):
        health["message"] = "已停用"
        return [], health

    url = th_cfg["api_base"].rstrip("/") + wc_cfg["endpoint"]
    timeout = max(35, int(th_cfg.get("timeout_seconds", 45)))
    publish_time = lookback if lookback in ("day", "week", "half_year", "all") else wc_cfg.get("publish_time", "week")

    posts: list[dict[str, Any]] = []
    errors: list[str] = []

    for q in queries:
        body = {
            "keyword": q,
            "business_type": wc_cfg.get("business_type", "article"),
            "sort": wc_cfg.get("sort", "latest"),
            "publish_time": publish_time,
            "offset": 0,
            "raw": False,
        }
        try:
            res = http_json(
                url,
                method="POST",
                headers={"Authorization": f"Bearer {api_key}"},
                payload=body,
                timeout=timeout,
            )
            data = res.get("data") if isinstance(res, dict) else {}
            items = data.get("items") if isinstance(data, dict) else []
            if not isinstance(items, list):
                items = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                title = strip_html(item.get("title") or item.get("doc_title") or item.get("name"))
                snippet = strip_html(item.get("desc") or item.get("digest") or item.get("snippet") or item.get("content"))
                if not title and not snippet:
                    continue
                author = strip_html(
                    item.get("account_name")
                    or item.get("nickname")
                    or item.get("author")
                    or item.get("source")
                    or "微信公眾號"
                )
                link = clean_url(
                    item.get("url")
                    or item.get("doc_url")
                    or item.get("article_url")
                    or item.get("link")
                    or (item.get("jumpInfo") or {}).get("url")
                )
                pub_iso = parse_timestamp(
                    item.get("publish_time") or item.get("timestamp") or item.get("pub_time") or item.get("date"),
                    now,
                )
                native_id = str(item.get("docID") or item.get("doc_id") or item.get("id") or "")
                posts.append(
                    {
                        "id": make_post_id("wechat", link, author, title or snippet, native_id),
                        "platform": "wechat",
                        "platform_label": "微信微文",
                        "provider": "tikhub",
                        "title": title or snippet[:60],
                        "summary": snippet[:280] if snippet else title,
                        "content": (snippet or title)[:1000],
                        "author": author,
                        "author_id": str(item.get("userName") or item.get("account_id") or ""),
                        "author_verified": False,
                        "author_verified_info": "",
                        "url": link,
                        "published_at": pub_iso,
                        "fetched_at": now.isoformat().replace("+00:00", "Z"),
                        "search_query": q,
                        "metrics": {
                            "reads": safe_int(item.get("read_num") or item.get("reads")),
                            "likes": safe_int(item.get("like_num") or item.get("likes")),
                            "comments": safe_int(item.get("comment_num") or item.get("comments")),
                            "shares": safe_int(item.get("share_num") or item.get("shares")),
                        },
                    }
                )
        except Exception as exc:
            errors.append(f"{q}: {str(exc)[:80]}")

    health["fetched"] = len(posts)
    if errors and not posts:
        health["status"] = "error"
        health["message"] = "; ".join(errors[:2])
    elif errors:
        health["status"] = "warn"
        health["message"] = f"部分失敗：{'; '.join(errors[:2])}"
    else:
        health["status"] = "ok"
        health["message"] = f"已掃描 {len(queries)} 組關鍵詞（搜一搜 V2）"
    return posts, health


def _extract_weibo_objects(node: Any, out: list[dict[str, Any]]) -> None:
    """Recursively locate Weibo status/mblog dictionaries in TikHub Web V2 responses."""
    if isinstance(node, list):
        for elem in node:
            _extract_weibo_objects(elem, out)
    elif isinstance(node, dict):
        if isinstance(node.get("mblog"), dict):
            out.append(node["mblog"])
        elif any(k in node for k in ("text_raw", "text", "full_text")) and any(
            k in node for k in ("mid", "idstr", "bid", "mblogid", "user")
        ):
            out.append(node)
            return
        for v in node.values():
            if isinstance(v, (dict, list)):
                _extract_weibo_objects(v, out)


def fetch_tikhub_weibo(
    api_key: str,
    queries: list[str],
    cfg: dict[str, Any],
    now: dt.datetime,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    th_cfg = cfg["providers"]["tikhub"]
    wb_cfg = th_cfg["weibo"]
    health: dict[str, Any] = {
        "id": "tikhub_weibo",
        "name": "微博 Web V2（TikHub）",
        "platform": "weibo",
        "provider": "tikhub",
        "status": "skipped",
        "fetched": 0,
        "matched": 0,
        "message": "",
    }
    if not wb_cfg.get("enabled", True):
        health["message"] = "已停用"
        return [], health

    base = th_cfg["api_base"].rstrip("/")
    endpoint = wb_cfg["endpoint"]
    fallback = wb_cfg.get("fallback_endpoint", "")
    timeout = int(th_cfg.get("timeout_seconds", 45))

    posts: list[dict[str, Any]] = []
    errors: list[str] = []

    for q in queries:
        qs = urllib.parse.urlencode({"keyword": q, "page": 1})
        res = None
        last_err = None
        for ep in [ep for ep in (endpoint, fallback) if ep]:
            try:
                res = http_json(
                    f"{base}{ep}?{qs}",
                    method="GET",
                    headers={"Authorization": f"Bearer {api_key}"},
                    timeout=timeout,
                )
                break
            except Exception as exc:
                last_err = exc
        if res is None:
            errors.append(f"{q}: {str(last_err)[:80]}")
            continue

        raw_items: list[dict[str, Any]] = []
        _extract_weibo_objects(res.get("data") if isinstance(res, dict) else res, raw_items)
        for m in raw_items:
            text = strip_html(m.get("text_raw") or m.get("full_text") or m.get("text"))
            if not text:
                continue
            user = m.get("user") if isinstance(m.get("user"), dict) else {}
            author = strip_html(user.get("screen_name") or m.get("author_name") or "微博用戶")
            uid = str(user.get("idstr") or user.get("id") or "")
            mid = str(m.get("idstr") or m.get("mid") or m.get("id") or "")
            bid = str(m.get("mblogid") or m.get("bid") or "")
            url = clean_url(m.get("url"))
            if not url:
                if uid and bid:
                    url = f"https://weibo.com/{uid}/{bid}"
                elif mid:
                    url = f"https://m.weibo.cn/detail/{mid}"
            pub_iso = parse_timestamp(m.get("created_at") or m.get("publish_time"), now)
            first_line = text.split("\n")[0].strip()
            headline = first_line[:90] + ("…" if len(first_line) > 90 else "")
            posts.append(
                {
                    "id": make_post_id("weibo", url, author, text, mid or bid),
                    "platform": "weibo",
                    "platform_label": "微博推文",
                    "provider": "tikhub",
                    "title": headline,
                    "summary": text[:280],
                    "content": text[:1000],
                    "author": author,
                    "author_id": uid,
                    "author_verified": bool(user.get("verified")),
                    "author_verified_info": strip_html(user.get("verified_reason") or m.get("source") or ""),
                    "url": url,
                    "published_at": pub_iso,
                    "fetched_at": now.isoformat().replace("+00:00", "Z"),
                    "search_query": q,
                    "metrics": {
                        "reads": 0,
                        "likes": safe_int(m.get("attitudes_count") or m.get("likes_count")),
                        "comments": safe_int(m.get("comments_count")),
                        "shares": safe_int(m.get("reposts_count")),
                    },
                }
            )

    health["fetched"] = len(posts)
    if errors and not posts:
        health["status"] = "error"
        health["message"] = "; ".join(errors[:2])
    elif errors:
        health["status"] = "warn"
        health["message"] = f"部分失敗：{'; '.join(errors[:2])}"
    else:
        health["status"] = "ok"
        health["message"] = f"已掃描 {len(queries)} 組關鍵詞（Web V2）"
    return posts, health


# ---------------------------------------------------------------------------
# Demo preview dataset (only used before any API secret is configured)
# ---------------------------------------------------------------------------

def build_demo_posts(cfg: dict[str, Any], now: dt.datetime) -> list[dict[str, Any]]:
    samples = [
        {
            "id": "demo_wc_high_01",
            "platform": "wechat",
            "platform_label": "微信微文",
            "provider": "demo",
            "is_demo": True,
            "title": "【示例預覽】網民討論公益捐款行政費爭議，提及世界宣明會助養計劃透明度問題",
            "summary": "此為介面預覽示例。設定 APIFY_API_TOKEN 或 TIKHUB_API_KEY 後，系統會自動替換為真實微信公眾號文章，並自動標示高風險／投訴爭議字眼（例如「爭議」、「行政費」、「取消助養」）。",
            "content": "示例文章內容：討論世界宣明會與宣明会助養計劃的行政費透明度、善款去向與網民質疑聲音。",
            "author": "示例公眾號 · 公益觀察（Demo）",
            "author_id": "demo_wechat_1",
            "author_verified": True,
            "author_verified_info": "示例機構帳號",
            "url": "https://mp.weixin.qq.com/",
            "published_at": (now - dt.timedelta(hours=3)).isoformat().replace("+00:00", "Z"),
            "fetched_at": now.isoformat().replace("+00:00", "Z"),
            "search_query": "宣明会",
            "metrics": {"reads": 12400, "likes": 186, "comments": 42, "shares": 95},
        },
        {
            "id": "demo_wb_high_02",
            "platform": "weibo",
            "platform_label": "微博推文",
            "provider": "demo",
            "is_demo": True,
            "title": "【示例預覽】請問點樣取消助養？聯絡客服幾日都未回覆，想查詢扣款投訴流程 #世界宣明會#",
            "summary": "【示例預覽】請問點樣取消助養？聯絡客服幾日都未回覆，想查詢扣款投訴流程，有無人試過退捐？ #世界宣明會 #World Vision",
            "content": "【示例預覽】請問點樣取消助養？聯絡客服幾日都未回覆，想查詢扣款投訴流程，有無人試過退捐？ #世界宣明會 #World Vision",
            "author": "示例微博用戶_HK（Demo）",
            "author_id": "demo_weibo_1",
            "author_verified": False,
            "author_verified_info": "iPhone 客戶端",
            "url": "https://s.weibo.com/weibo?q=%E5%AE%A3%E6%98%8E%E4%BC%9A",
            "published_at": (now - dt.timedelta(hours=7)).isoformat().replace("+00:00", "Z"),
            "fetched_at": now.isoformat().replace("+00:00", "Z"),
            "search_query": "世界宣明會",
            "metrics": {"reads": 0, "likes": 64, "comments": 29, "shares": 18},
        },
        {
            "id": "demo_wc_pos_03",
            "platform": "wechat",
            "platform_label": "微信微文",
            "provider": "demo",
            "is_demo": True,
            "title": "【示例預覽】携手世界宣明会开展乡村儿童清洁饮水与校园卫生公益项目",
            "summary": "此為正面動態預覽示例：介紹愛心企業與世界宣明会合作夥伴在雲南及貴州鄉村學校推動潔淨食水與兒童保護公益項目，獲當地師生感謝。",
            "content": "携手世界宣明会开展乡村儿童清洁饮水与校园卫生公益项目，爱心捐赠与志愿者团队走进乡村学校。",
            "author": "示例公眾號 · 鄉村公益行（Demo）",
            "author_id": "demo_wechat_2",
            "author_verified": True,
            "author_verified_info": "示例公益媒體",
            "url": "https://mp.weixin.qq.com/",
            "published_at": (now - dt.timedelta(hours=18)).isoformat().replace("+00:00", "Z"),
            "fetched_at": now.isoformat().replace("+00:00", "Z"),
            "search_query": "宣明会",
            "metrics": {"reads": 5820, "likes": 143, "comments": 19, "shares": 76},
        },
        {
            "id": "demo_wb_pos_04",
            "platform": "weibo",
            "platform_label": "微博推文",
            "provider": "demo",
            "is_demo": True,
            "title": "【示例預覽】今日參加 Global 6K for Water 慈善跑！支持 World Vision 宣明會潔淨水籌款活動",
            "summary": "【示例預覽】今日參加 Global 6K for Water 慈善跑！好開心同一班義工一齊支持 World Vision 宣明會嘅非洲潔淨食水籌款活動，好有正能量！",
            "content": "【示例預覽】今日參加 Global 6K for Water 慈善跑！好開心同一班義工一齊支持 World Vision 宣明會嘅非洲潔淨食水籌款活動，好有正能量！",
            "author": "示例跑手日記（Demo）",
            "author_id": "demo_weibo_2",
            "author_verified": True,
            "author_verified_info": "公益博主",
            "url": "https://s.weibo.com/weibo?q=World+Vision",
            "published_at": (now - dt.timedelta(days=1, hours=4)).isoformat().replace("+00:00", "Z"),
            "fetched_at": now.isoformat().replace("+00:00", "Z"),
            "search_query": "World Vision",
            "metrics": {"reads": 0, "likes": 215, "comments": 31, "shares": 44},
        },
        {
            "id": "demo_wc_neu_05",
            "platform": "wechat",
            "platform_label": "微信微文",
            "provider": "demo",
            "is_demo": True,
            "title": "【示例預覽】2026 年度境外非政府组织在华项目动态汇编（含世界宣明会简介）",
            "summary": "此為中性資訊預覽示例：行業簡報收錄多間國際公益組織（包括 World Vision / 世界宣明会）於華南及西南地區的年度項目備案與聯絡資料。",
            "content": "2026 年度境外非政府组织在华项目动态汇编，提及 World Vision 世界宣明会项目备案信息。",
            "author": "示例公眾號 · 公益資訊周報（Demo）",
            "author_id": "demo_wechat_3",
            "author_verified": False,
            "author_verified_info": "",
            "url": "https://mp.weixin.qq.com/",
            "published_at": (now - dt.timedelta(days=2, hours=6)).isoformat().replace("+00:00", "Z"),
            "fetched_at": now.isoformat().replace("+00:00", "Z"),
            "search_query": "World Vision",
            "metrics": {"reads": 2190, "likes": 28, "comments": 4, "shares": 17},
        },
    ]
    return [enrich_post(item, cfg) for item in samples]


# ---------------------------------------------------------------------------
# Merge, prune, RSS output
# ---------------------------------------------------------------------------

def merge_posts(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
    cfg: dict[str, Any],
    now: dt.datetime,
    replace_demo: bool,
) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for p in existing:
        if replace_demo and p.get("is_demo"):
            continue
        pid = str(p.get("id") or "")
        if pid:
            by_id[pid] = p

    for p in incoming:
        pid = str(p.get("id") or "")
        if not pid:
            continue
        if pid in by_id:
            prev = by_id[pid]
            merged = dict(prev)
            # Prefer permanent mp.weixin.qq.com links over temporary sogou links
            if p.get("url") and ("mp.weixin.qq.com" in p["url"] or not prev.get("url")):
                merged["url"] = p["url"]
            if len(p.get("content", "")) > len(prev.get("content", "")):
                merged["content"] = p["content"]
            if len(p.get("summary", "")) > len(prev.get("summary", "")):
                merged["summary"] = p["summary"]
            # Keep max engagement metrics
            pm = prev.get("metrics") or {}
            nm = p.get("metrics") or {}
            merged["metrics"] = {
                k: max(safe_int(pm.get(k)), safe_int(nm.get(k)))
                for k in ("reads", "likes", "comments", "shares")
            }
            merged["matched_keywords"] = list(
                dict.fromkeys((prev.get("matched_keywords") or []) + (p.get("matched_keywords") or []))
            )
            merged["fetched_at"] = p.get("fetched_at", prev.get("fetched_at"))
            # Re-classify in case rules were updated
            by_id[pid] = enrich_post(merged, cfg)
        else:
            by_id[pid] = p

    max_age_days = int(cfg.get("max_age_days", 185))
    cutoff = now - dt.timedelta(days=max_age_days)
    kept: list[dict[str, Any]] = []
    for p in by_id.values():
        try:
            pub = dt.datetime.fromisoformat(str(p.get("published_at", "")).replace("Z", "+00:00"))
            if pub.tzinfo is None:
                pub = pub.replace(tzinfo=UTC)
            if pub >= cutoff or p.get("is_demo"):
                kept.append(p)
        except Exception:
            kept.append(p)

    kept.sort(key=lambda x: str(x.get("published_at", "")), reverse=True)
    return kept[: int(cfg.get("max_posts", 1500))]


def write_alerts_rss(
    posts: list[dict[str, Any]],
    dashboard_url: str,
    now: dt.datetime,
) -> None:
    """Write RSS 2.0 feed for high-risk & watch mentions (zero-password Outlook subscription)."""
    alert_posts = [p for p in posts if p.get("risk_level") in ("high", "watch") and not p.get("is_demo")]
    if not alert_posts:
        alert_posts = [p for p in posts if not p.get("is_demo")][:25]

    link_base = dashboard_url.rstrip("/") or "https://samanthahsk.github.io/wv-social-monitor"
    build_date = email.utils.format_datetime(now)

    items_xml: list[str] = []
    for p in alert_posts[:50]:
        try:
            pub_dt = dt.datetime.fromisoformat(str(p["published_at"]).replace("Z", "+00:00"))
            pub_rfc = email.utils.format_datetime(pub_dt)
        except Exception:
            pub_rfc = build_date
        title = f"[{p.get('risk_label_zh', '')} · {p.get('platform_label', '')}] {p.get('title', '')}"
        triggers = "、".join(p.get("risk_triggers") or [])
        kws = "、".join(p.get("matched_keywords") or [])
        desc_parts = [
            f"平台：{p.get('platform_label', '')}｜作者／公眾號：{p.get('author', '')}",
            f"命中關鍵詞：{kws}" if kws else "",
            f"觸發標籤：{triggers}" if triggers else "",
            p.get("summary", ""),
        ]
        desc = "\n".join(part for part in desc_parts if part)
        item_url = p.get("url") or link_base
        items_xml.append(
            "    <item>\n"
            f"      <title>{xml_escape(title)}</title>\n"
            f"      <link>{xml_escape(item_url)}</link>\n"
            f"      <guid isPermaLink=\"false\">{xml_escape(str(p.get('id', '')))}</guid>\n"
            f"      <pubDate>{pub_rfc}</pubDate>\n"
            f"      <description>{xml_escape(desc)}</description>\n"
            "    </item>"
        )

    rss = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        "  <channel>\n"
        "    <title>世界宣明會社媒輿情預警｜微信微文 × 微博</title>\n"
        f"    <link>{xml_escape(link_base)}/</link>\n"
        "    <description>自動追蹤微信公眾號微文與微博推文中提及世界宣明會／宣明會／World Vision 之高風險與關注貼文。</description>\n"
        "    <language>zh-Hant</language>\n"
        f"    <lastBuildDate>{build_date}</lastBuildDate>\n"
        + ("\n".join(items_xml) + "\n" if items_xml else "")
        + "  </channel>\n"
        "</rss>\n"
    )
    ALERTS_RSS_PATH.write_text(rss, encoding="utf-8")


def main() -> int:
    seed_demo = "--seed-demo" in sys.argv
    cfg = load_config()
    now = dt.datetime.now(UTC)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    apify_token = os.environ.get("APIFY_API_TOKEN", "").strip()
    tikhub_key = os.environ.get("TIKHUB_API_KEY", "").strip()
    lookback = os.environ.get("LOOKBACK_WINDOW", "week").strip().lower()
    dashboard_url = os.environ.get("DASHBOARD_URL", "https://samanthahsk.github.io/wv-social-monitor/")

    queries = cfg.get("keywords", {}).get("search_queries", ["宣明会", "宣明會", "World Vision"])

    existing_posts: list[dict[str, Any]] = []
    if POSTS_PATH.exists():
        try:
            old_data = json.loads(POSTS_PATH.read_text(encoding="utf-8"))
            existing_posts = old_data.get("posts", [])
        except Exception:
            existing_posts = []

    provider_health: list[dict[str, Any]] = []
    incoming_raw: list[dict[str, Any]] = []
    has_live_provider = bool(apify_token or tikhub_key)

    if apify_token and cfg["providers"]["apify"].get("enabled", True):
        wc_posts, wc_health = fetch_apify_wechat(apify_token, queries, cfg, lookback, now)
        wb_posts, wb_health = fetch_apify_weibo(apify_token, queries, cfg, now)
        incoming_raw.extend(wc_posts)
        incoming_raw.extend(wb_posts)
        provider_health.extend([wc_health, wb_health])
    else:
        provider_health.append(
            {
                "id": "apify_wechat",
                "name": "微信公眾號（Apify）",
                "platform": "wechat",
                "provider": "apify",
                "status": "unconfigured",
                "fetched": 0,
                "matched": 0,
                "message": "尚未設定 APIFY_API_TOKEN（免費版每月送 US$5 額度）",
            }
        )
        provider_health.append(
            {
                "id": "apify_weibo",
                "name": "微博推文（Apify）",
                "platform": "weibo",
                "provider": "apify",
                "status": "unconfigured",
                "fetched": 0,
                "matched": 0,
                "message": "尚未設定 APIFY_API_TOKEN（免登入微博搜尋）",
            }
        )

    if tikhub_key and cfg["providers"]["tikhub"].get("enabled", True):
        th_wc_posts, th_wc_health = fetch_tikhub_wechat(tikhub_key, queries, cfg, lookback, now)
        th_wb_posts, th_wb_health = fetch_tikhub_weibo(tikhub_key, queries, cfg, now)
        incoming_raw.extend(th_wc_posts)
        incoming_raw.extend(th_wb_posts)
        provider_health.extend([th_wc_health, th_wb_health])
    else:
        provider_health.append(
            {
                "id": "tikhub_wechat",
                "name": "微信搜一搜 V2（TikHub）",
                "platform": "wechat",
                "provider": "tikhub",
                "status": "standby",
                "fetched": 0,
                "matched": 0,
                "message": "可選擴充：加入 TIKHUB_API_KEY 即自動啟用",
            }
        )
        provider_health.append(
            {
                "id": "tikhub_weibo",
                "name": "微博 Web V2（TikHub）",
                "platform": "weibo",
                "provider": "tikhub",
                "status": "standby",
                "fetched": 0,
                "matched": 0,
                "message": "可選擴充：加入 TIKHUB_API_KEY 即自動啟用",
            }
        )

    # Enrich & filter strictly for brand keyword matches
    matched_incoming: list[dict[str, Any]] = []
    matched_counts: dict[str, int] = {}
    for raw_post in incoming_raw:
        enriched = enrich_post(raw_post, cfg)
        if enriched["matched_keywords"]:
            matched_incoming.append(enriched)
            key = f"{enriched['provider']}_{enriched['platform']}"
            matched_counts[key] = matched_counts.get(key, 0) + 1

    for h in provider_health:
        if h["id"] in matched_counts:
            h["matched"] = matched_counts[h["id"]]

    if has_live_provider:
        final_posts = merge_posts(existing_posts, matched_incoming, cfg, now, replace_demo=True)
        setup_required = False
    else:
        has_real_existing = any(not p.get("is_demo") for p in existing_posts)
        if has_real_existing and not seed_demo:
            final_posts = merge_posts(existing_posts, [], cfg, now, replace_demo=True)
            setup_required = False
        else:
            final_posts = build_demo_posts(cfg, now)
            setup_required = True

    output = {
        "brand_name": cfg.get("brand_name", "世界宣明會 World Vision"),
        "updated_at": now.isoformat().replace("+00:00", "Z"),
        "updated_at_hkt": now.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT"),
        "setup_required": setup_required,
        "active_providers": [
            name for name, active in (("apify", bool(apify_token)), ("tikhub", bool(tikhub_key))) if active
        ],
        "keywords": cfg.get("keywords", {}).get("match_terms", []),
        "risk_levels": {
            k: {"label_zh": v["label_zh"], "priority": v["priority"]}
            for k, v in cfg.get("risk_levels", {}).items()
        },
        "topics": {
            k: {"label_zh": v["label_zh"]}
            for k, v in cfg.get("topics", {}).items()
        },
        "provider_health": provider_health,
        "total_posts": len(final_posts),
        "posts": final_posts,
    }

    POSTS_PATH.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    write_alerts_rss(final_posts, dashboard_url, now)

    print(
        f"[fetch_social] done | live_providers={output['active_providers'] or ['none(demo)']} "
        f"| incoming={len(matched_incoming)} | total_saved={len(final_posts)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

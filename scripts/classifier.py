#!/usr/bin/env python3
"""Brand, China-relevance, HK/Overseas outlet classification, risk/sentiment
tagging, priority-region detection, and NGO topic classification for
World Vision China media monitoring.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any


def _contains_term(text: str, text_lower: str, term: str, case_sensitive: bool = False) -> bool:
    t = term.strip()
    if not t:
        return False
    if all(ord(ch) < 128 for ch in t):
        if case_sensitive:
            pattern = r"(?<![A-Za-z0-9])" + re.escape(t) + r"(?![A-Za-z0-9])"
            return bool(re.search(pattern, text)) or bool(re.search(pattern.upper(), text))
        pattern = r"(?<![a-z0-9])" + re.escape(t.lower()) + r"(?![a-z0-9])"
        return bool(re.search(pattern, text_lower))
    return t in text


def extract_host(url: str) -> str:
    if not url:
        return ""
    try:
        host = urllib.parse.urlparse(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def is_excluded_domain(url: str, config: dict[str, Any]) -> bool:
    host = extract_host(url)
    if not host or host == "news.google.com":
        return False
    for dom in config.get("exclude_domains", []):
        d = dom.lower().lstrip(".")
        if host == d or host.endswith("." + d):
            return True
    return False


def is_excluded_outlet(outlet_name: str, config: dict[str, Any]) -> bool:
    o = (outlet_name or "").strip().lower()
    if not o:
        return False
    for ex in config.get("exclude_outlets", []):
        e = ex.strip().lower()
        if not e:
            continue
        if o == e or e in o:
            return True
    return False


def classify_media_group(
    url: str,
    outlet_name: str,
    source_group: str,
    config: dict[str, Any],
) -> str:
    """Return 'hk' (香港傳媒) or 'overseas' (海外傳媒) based on domain and outlet name."""
    host = extract_host(url)
    outlet_lower = (outlet_name or "").lower()

    if host and host != "news.google.com":
        if host.endswith(".hk"):
            return "hk"
        for dom in config.get("hk_domains", []):
            d = dom.lower().lstrip(".")
            if host == d or host.endswith("." + d):
                # Distinguish hk.news.yahoo.com vs us yahoo
                if d == "yahoo.com" and not (host.startswith("hk.") or "香港" in outlet_lower):
                    continue
                return "hk"

    for hint in config.get("hk_outlet_hints", []):
        if hint.lower() in outlet_lower:
            return "hk"

    return "hk" if source_group == "hk" else "overseas"


def match_brand_terms(text: str, config: dict[str, Any]) -> list[str]:
    text_lower = text.lower()
    for excl in config.get("exclude_phrases", []):
        if _contains_term(text, text_lower, excl):
            return []
    hits = [
        item["term"]
        for item in config.get("brand_terms", [])
        if item.get("term")
        and _contains_term(text, text_lower, item["term"], bool(item.get("case_sensitive", False)))
    ]
    return list(dict.fromkeys(hits))


def is_china_related(text: str, config: dict[str, Any]) -> bool:
    cleaned = re.sub(r"south\s+china\s+morning\s+post|china\s+morning\s+post|china\s+daily", " ", text, flags=re.I)
    cleaned_lower = cleaned.lower()
    return any(_contains_term(cleaned, cleaned_lower, t) for t in config.get("china_terms", []))


def detect_priority_regions(text: str, config: dict[str, Any]) -> tuple[list[str], list[str]]:
    text_lower = text.lower()
    ids: list[str] = []
    labels: list[str] = []
    for reg in config.get("priority_regions", []):
        if any(_contains_term(text, text_lower, kw) for kw in reg.get("keywords", [])):
            ids.append(reg["id"])
            labels.append(reg["label"])
    return ids, labels


def classify_risk_and_sentiment(text: str, config: dict[str, Any]) -> dict[str, Any]:
    """Classify risk ('high' | 'watch' | 'positive' | 'neutral'); risk overrides positive."""
    risk_cfg = config.get("risk_levels", {})
    text_lower = text.lower()

    high_hits = [
        kw for kw in risk_cfg.get("high", {}).get("keywords", [])
        if _contains_term(text, text_lower, kw)
    ]
    watch_hits = [
        kw for kw in risk_cfg.get("watch", {}).get("keywords", [])
        if _contains_term(text, text_lower, kw)
    ]
    pos_hits = [
        kw for kw in risk_cfg.get("positive", {}).get("keywords", [])
        if _contains_term(text, text_lower, kw)
    ]

    if high_hits:
        level = "high"
        sentiment = "negative"
        triggers = list(dict.fromkeys(high_hits + watch_hits))[:6]
    elif watch_hits:
        level = "watch"
        sentiment = "mixed" if pos_hits else "negative"
        triggers = list(dict.fromkeys(watch_hits))[:6]
    elif pos_hits:
        level = "positive"
        sentiment = "positive"
        triggers = list(dict.fromkeys(pos_hits))[:5]
    else:
        level = "neutral"
        sentiment = "neutral"
        triggers = []

    return {
        "risk_level": level,
        "risk_label_zh": risk_cfg.get(level, {}).get("label_zh", level),
        "sentiment": sentiment,
        "risk_triggers": triggers,
    }


def classify_topics(text: str, risk_level: str, config: dict[str, Any]) -> tuple[str, list[str]]:
    topics_cfg = config.get("topics", {})
    text_lower = text.lower()
    scores: dict[str, int] = {}

    for topic_id, info in topics_cfg.items():
        if topic_id == "general":
            continue
        hits = [
            kw for kw in info.get("keywords", [])
            if _contains_term(text, text_lower, kw)
        ]
        if hits:
            scores[topic_id] = len(hits)

    if risk_level == "high":
        scores["crisis_risk"] = scores.get("crisis_risk", 0) + 3

    if not scores:
        return "general", ["general"]

    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    return ordered[0][0], [k for k, _ in ordered[:3]]


def enrich_article(article: dict[str, Any], config: dict[str, Any], extra_body: str = "") -> dict[str, Any]:
    """Attach brand terms, China flag, priority regions, HK/Overseas group, risk & topics."""
    # Do not include outlet name in content checks (e.g. 'South China Morning Post' contains 'China')
    combined = " ".join(
        str(x or "")
        for x in (
            article.get("title"),
            article.get("summary"),
            extra_body,
        )
    )
    matched = match_brand_terms(combined, config)
    china_ok = is_china_related(combined, config)
    pr_ids, pr_labels = detect_priority_regions(combined, config)
    if pr_ids:
        china_ok = True

    group = classify_media_group(
        str(article.get("url") or ""),
        str(article.get("outlet") or ""),
        str(article.get("source_group") or "overseas"),
        config,
    )
    risk = classify_risk_and_sentiment(combined, config)
    primary_topic, topics = classify_topics(combined, risk["risk_level"], config)

    out = dict(article)
    out["group"] = group
    out["group_label"] = "香港傳媒" if group == "hk" else "海外傳媒"
    out["matched_keywords"] = matched
    out["china_related"] = china_ok
    out["priority_regions"] = pr_ids
    out["priority_labels"] = pr_labels
    out["risk_level"] = risk["risk_level"]
    out["risk_label_zh"] = risk["risk_label_zh"]
    out["sentiment"] = risk["sentiment"]
    out["risk_triggers"] = risk["risk_triggers"]
    out["topic"] = primary_topic
    out["topics"] = topics
    return out

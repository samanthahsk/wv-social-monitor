#!/usr/bin/env python3
"""Strict Mainland-China-work relevance classifier, stale-archive detector,
HK/Overseas media classifier, World Vision Office & Social Channel detector,
and risk/sentiment/topic tagger.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

# Generic cultural/newspaper/language phrases that contain "China"/"廣東" but are NOT Mainland China work
BOILERPLATE_CHINA_RE = re.compile(
    r"south\s+china\s+morning\s+post|china\s+morning\s+post|china\s+daily|"
    r"chinese\s+new\s+year|chinese\s+methodist|chinese\s+church|chinese\s+christian|"
    r"china\s+sea|indochina|chinatown|bordering\s+(?:russia\s+and\s+)?china|"
    r"廣東話|广东话|廣東歌|广东歌|廣東話新聞",
    re.I,
)

# Event year in headline (e.g. "聖誕送暖童歡樂2015", "2008四川地震")
OLD_TITLE_YEAR_RE = re.compile(r"(?<!\d)(200\d|201\d|202[0-3])(?!\d)")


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


def is_excluded_media_domain(url: str, config: dict[str, Any]) -> bool:
    host = extract_host(url)
    if not host or host == "news.google.com":
        return False
    for dom in config.get("exclude_domains_media", []):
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
        if e and (o == e or e in o):
            return True
    return False


def has_stale_title_year(title: str, min_year: int = 2024) -> bool:
    """Return True if the headline explicitly dates an old archive event (e.g. 2014/2015)."""
    for m in OLD_TITLE_YEAR_RE.finditer(title or ""):
        yr = int(m.group(1))
        if yr < min_year:
            return True
    return False


def classify_media_group(
    url: str,
    outlet_name: str,
    source_group: str,
    config: dict[str, Any],
) -> str:
    host = extract_host(url)
    outlet_lower = (outlet_name or "").lower()

    if host and host != "news.google.com":
        if host.endswith(".hk"):
            return "hk"
        for dom in config.get("hk_domains", []):
            d = dom.lower().lstrip(".")
            if host == d or host.endswith("." + d):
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


def _strip_boilerplate_china(text: str) -> str:
    return BOILERPLATE_CHINA_RE.sub(" ", text or "")


def find_china_terms(text: str, config: dict[str, Any]) -> list[str]:
    cleaned = _strip_boilerplate_china(text)
    cleaned_lower = cleaned.lower()
    return [
        t for t in config.get("china_work_terms", [])
        if _contains_term(cleaned, cleaned_lower, t)
    ]


def has_non_china_focus(title: str, config: dict[str, Any]) -> bool:
    """Return True if the headline is primarily about another country/region (e.g. East Africa, Gaza, Ukraine)
    AND the headline itself does NOT mention Mainland China.
    """
    t = title or ""
    if find_china_terms(t, config):
        return False
    t_lower = t.lower()
    return any(_contains_term(t, t_lower, nc) for nc in config.get("non_china_focus_terms", []))


def is_china_work_relevant(
    title: str,
    summary: str,
    body_lead: str,
    config: dict[str, Any],
    *,
    require_brand: bool = True,
) -> tuple[bool, list[str]]:
    """Strict check that the article/post is genuinely about World Vision's work in Mainland China.

    Rejects:
      - Exclude phrases (celebrity childhood anecdotes, optical shops, Taiwan China Medical Univ)
      - Headlines explicitly focused on a non-China country/region (e.g. East Africa, Nepal, Gaza)
      - Articles where China only appears outside genuine Mainland China work context
    """
    full_text = f"{title}\n{summary}\n{body_lead}"
    full_lower = full_text.lower()
    for excl in config.get("exclude_phrases", []):
        if _contains_term(full_text, full_lower, excl):
            return False, []

    if has_non_china_focus(title, config):
        return False, []

    brand_hits = match_brand_terms(full_text, config)
    if require_brand and not brand_hits:
        return False, []

    title_china = find_china_terms(title, config)
    summary_china = find_china_terms(summary, config)
    body_china = find_china_terms(body_lead, config)
    all_china = list(dict.fromkeys(title_china + summary_china + body_china))
    if not all_china:
        return False, brand_hits

    # Must also reflect actual humanitarian / charity / NGO work context (not pure entertainment gossip)
    work_ok = any(
        _contains_term(full_text, full_lower, w)
        for w in config.get("work_context_terms", [])
    )
    if not work_ok:
        return False, brand_hits

    # Strong match if China appears right in title or summary
    if title_china or summary_china:
        return True, brand_hits

    # If China only appeared in body_lead (neither title nor summary mentions China),
    # require China + work context (+ brand for media) within the SAME sentence so passing
    # side-remarks (e.g. "香港和內地採用「殘奧」") never trigger false positives.
    cleaned_body = _strip_boilerplate_china(body_lead)
    for sent in re.split(r"[。！？!?；;\n]+", cleaned_body):
        if not sent.strip():
            continue
        if not find_china_terms(sent, config):
            continue
        s_lower = sent.lower()
        near_brand = bool(match_brand_terms(sent, config))
        near_work = any(_contains_term(sent, s_lower, w) for w in config.get("work_context_terms", []))
        if near_work and (near_brand or not require_brand):
            return True, brand_hits

    return False, brand_hits


def detect_priority_regions(text: str, config: dict[str, Any]) -> tuple[list[str], list[str]]:
    cleaned = _strip_boilerplate_china(text)
    cleaned_lower = cleaned.lower()
    ids: list[str] = []
    labels: list[str] = []
    for reg in config.get("priority_regions", []):
        if any(_contains_term(cleaned, cleaned_lower, kw) for kw in reg.get("keywords", [])):
            ids.append(reg["id"])
            labels.append(reg["label"])
    return ids, labels


def detect_wv_office(
    url: str,
    title: str,
    summary: str,
    source_hint: str,
    config: dict[str, Any],
) -> tuple[str, str]:
    """Identify which World Vision Office published a social post or website page."""
    hay = f"{url} {title} {summary}".lower()
    for off in config.get("wv_offices", []):
        if any(p.lower() in hay for p in off.get("patterns", [])):
            return off["id"], off["label"]
    if source_hint:
        for off in config.get("wv_offices", []):
            if off["id"] == source_hint:
                return off["id"], off["label"]
    return "wv_other", "World Vision 其他分會"


def detect_social_channel(url: str, fallback_channel: str) -> tuple[str, str]:
    host = extract_host(url)
    if "instagram.com" in host:
        return "instagram", "Instagram"
    if "linkedin.com" in host:
        return "linkedin", "LinkedIn"
    if "facebook.com" in host or "fb.com" in host:
        return "facebook", "Facebook"
    if fallback_channel == "instagram":
        return "instagram", "Instagram"
    if fallback_channel == "linkedin":
        return "linkedin", "LinkedIn"
    if fallback_channel == "facebook":
        return "facebook", "Facebook"
    return "website", "分會官網"


def classify_risk_and_sentiment(text: str, config: dict[str, Any]) -> dict[str, Any]:
    risk_cfg = config.get("risk_levels", {})
    text_lower = text.lower()

    high_hits = [kw for kw in risk_cfg.get("high", {}).get("keywords", []) if _contains_term(text, text_lower, kw)]
    watch_hits = [kw for kw in risk_cfg.get("watch", {}).get("keywords", []) if _contains_term(text, text_lower, kw)]
    pos_hits = [kw for kw in risk_cfg.get("positive", {}).get("keywords", []) if _contains_term(text, text_lower, kw)]

    if high_hits:
        level, sentiment = "high", "negative"
        triggers = list(dict.fromkeys(high_hits + watch_hits))[:6]
    elif watch_hits:
        level = "watch"
        sentiment = "mixed" if pos_hits else "negative"
        triggers = list(dict.fromkeys(watch_hits))[:6]
    elif pos_hits:
        level, sentiment = "positive", "positive"
        triggers = list(dict.fromkeys(pos_hits))[:5]
    else:
        level, sentiment, triggers = "neutral", "neutral", []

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
        hits = [kw for kw in info.get("keywords", []) if _contains_term(text, text_lower, kw)]
        if hits:
            scores[topic_id] = len(hits)

    if risk_level == "high":
        scores["crisis_risk"] = scores.get("crisis_risk", 0) + 3

    if not scores:
        return "general", ["general"]

    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    return ordered[0][0], [k for k, _ in ordered[:3]]


def enrich_media_article(article: dict[str, Any], config: dict[str, Any], body_lead: str = "") -> dict[str, Any]:
    title = str(article.get("title") or "")
    summary = str(article.get("summary") or "")
    ok, brand_hits = is_china_work_relevant(title, summary, body_lead, config, require_brand=True)
    combined = f"{title} {summary} {body_lead}"
    pr_ids, pr_labels = detect_priority_regions(combined, config)
    group = classify_media_group(str(article.get("url") or ""), str(article.get("outlet") or ""), str(article.get("source_group") or "overseas"), config)
    risk = classify_risk_and_sentiment(combined, config)
    primary_topic, topics = classify_topics(combined, risk["risk_level"], config)

    out = dict(article)
    out["group"] = group
    out["group_label"] = "香港傳媒" if group == "hk" else "海外傳媒"
    out["matched_keywords"] = brand_hits
    out["china_work_relevant"] = ok
    out["priority_regions"] = pr_ids
    out["priority_labels"] = pr_labels
    out["risk_level"] = risk["risk_level"]
    out["risk_label_zh"] = risk["risk_label_zh"]
    out["sentiment"] = risk["sentiment"]
    out["risk_triggers"] = risk["risk_triggers"]
    out["topic"] = primary_topic
    out["topics"] = topics
    return out


def enrich_office_post(post: dict[str, Any], config: dict[str, Any], body_lead: str = "") -> dict[str, Any]:
    title = str(post.get("title") or "")
    summary = str(post.get("summary") or "")
    url = str(post.get("url") or "")
    url_lower = url.lower()
    is_excluded_self = any(
        p.lower() in url_lower for p in config.get("exclude_office_patterns", [])
    )
    channel_id, channel_label = detect_social_channel(url, str(post.get("channel") or "website"))
    office_id, office_label = detect_wv_office(url, title, summary, str(post.get("office_hint") or ""), config)

    # Verify the post actually belongs to a World Vision office (excluding World Vision China itself)
    hay = f"{url} {title} {summary} {body_lead}".lower()
    is_wv_office_source = (
        any(d in extract_host(url) for d in ("worldvision.", "wvi.org"))
        or any(
            p.lower() in hay
            for off in config.get("wv_offices", [])
            for p in off.get("patterns", [])
        )
        or bool(match_brand_terms(f"{title} {summary}", config))
    )

    ok, brand_hits = is_china_work_relevant(
        title, summary, body_lead, config, require_brand=False
    )
    ok = ok and is_wv_office_source and not is_excluded_self

    combined = f"{title} {summary} {body_lead}"
    pr_ids, pr_labels = detect_priority_regions(combined, config)
    risk = classify_risk_and_sentiment(combined, config)
    primary_topic, topics = classify_topics(combined, risk["risk_level"], config)

    out = dict(post)
    out["channel"] = channel_id
    out["channel_label"] = channel_label
    out["office_id"] = office_id
    out["office_label"] = office_label
    out["matched_keywords"] = brand_hits or ["World Vision"]
    out["china_work_relevant"] = ok
    out["priority_regions"] = pr_ids
    out["priority_labels"] = pr_labels
    out["risk_level"] = risk["risk_level"]
    out["risk_label_zh"] = risk["risk_label_zh"]
    out["sentiment"] = risk["sentiment"]
    out["risk_triggers"] = risk["risk_triggers"]
    out["topic"] = primary_topic
    out["topics"] = topics
    return out

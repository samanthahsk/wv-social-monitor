#!/usr/bin/env python3
"""Keyword matching, risk/sentiment classification, and topic tagging
for World Vision WeChat & Weibo social media monitoring.
"""

from __future__ import annotations

import re
from typing import Any


def _contains_term(text: str, text_lower: str, term: str) -> bool:
    """Case-insensitive substring match with ASCII word boundaries for English terms."""
    t = term.strip()
    if not t:
        return False
    # If purely ASCII letters/spaces/digits, enforce light word boundary so partial words don't match
    if all(ord(ch) < 128 for ch in t):
        pattern = r"(?<![a-z0-9])" + re.escape(t.lower()) + r"(?![a-z0-9])"
        return bool(re.search(pattern, text_lower))
    return t in text


def match_brand_keywords(text: str, config: dict[str, Any]) -> list[str]:
    """Return list of matched brand keyword strings (e.g. 世界宣明會, 宣明会, World Vision)."""
    kw_cfg = config.get("keywords", {})
    exclude_phrases = kw_cfg.get("exclude_phrases", [])
    text_lower = text.lower()

    for excl in exclude_phrases:
        if _contains_term(text, text_lower, excl):
            return []

    matched: list[str] = []
    for item in kw_cfg.get("match_terms", []):
        term = item.get("term", "")
        if term and _contains_term(text, text_lower, term):
            matched.append(term)

    # Deduplicate redundant short/full pairs? Keep all exact matched terms so user can filter
    # by exact keyword (e.g. "世界宣明會" vs "宣明會"), while preserving order.
    return list(dict.fromkeys(matched))


def classify_risk_and_sentiment(
    text: str, config: dict[str, Any]
) -> dict[str, Any]:
    """Classify risk level ('high' | 'watch' | 'positive' | 'neutral') and return matched triggers.

    Risk always takes priority over positive words so negative mentions containing
    terms like '助養兒童' + '取消助養' are accurately escalated.
    """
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

    label_zh = risk_cfg.get(level, {}).get("label_zh", level)
    return {
        "risk_level": level,
        "risk_label_zh": label_zh,
        "sentiment": sentiment,
        "risk_triggers": triggers,
    }


def classify_topics(
    text: str, risk_level: str, config: dict[str, Any]
) -> tuple[str, list[str]]:
    """Return (primary_topic, all_topics) based on configured NGO topic keywords."""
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

    # Ensure high-risk posts always include crisis_risk topic
    if risk_level == "high":
        scores["crisis_risk"] = scores.get("crisis_risk", 0) + 3

    if not scores:
        return "general", ["general"]

    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    primary = ordered[0][0]
    all_topics = [k for k, _ in ordered[:3]]
    return primary, all_topics


def enrich_post(post: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """Attach matched keywords, risk level, sentiment, triggers, and topics to a post dict."""
    combined_text = " ".join(
        str(x or "")
        for x in (
            post.get("title"),
            post.get("content"),
            post.get("summary"),
            post.get("author"),
        )
    )
    matched = match_brand_keywords(combined_text, config)
    # If the provider returned the post via a search query and text is truncated, keep the query hit if valid
    if not matched and post.get("search_query"):
        q = str(post["search_query"])
        if not any(
            _contains_term(combined_text, combined_text.lower(), excl)
            for excl in config.get("keywords", {}).get("exclude_phrases", [])
        ):
            matched = [q]

    risk_info = classify_risk_and_sentiment(combined_text, config)
    primary_topic, topics = classify_topics(combined_text, risk_info["risk_level"], config)

    enriched = dict(post)
    enriched["matched_keywords"] = matched
    enriched["risk_level"] = risk_info["risk_level"]
    enriched["risk_label_zh"] = risk_info["risk_label_zh"]
    enriched["sentiment"] = risk_info["sentiment"]
    enriched["risk_triggers"] = risk_info["risk_triggers"]
    enriched["topic"] = primary_topic
    enriched["topics"] = topics
    return enriched

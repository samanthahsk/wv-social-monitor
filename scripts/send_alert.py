#!/usr/bin/env python3
"""Instant alert sender for newly detected high-risk / watch social media mentions
of World Vision on WeChat Official Accounts and Weibo.

Delivery options:
  1. Zero-password GitHub Issue (default when GITHUB_TOKEN + GITHUB_REPOSITORY are set):
     Creates a GitHub Issue tagging the repository owner so GitHub emails you immediately.
  2. Optional SMTP email (only when SMTP_HOST/USER/PASS + ALERT_TO are configured).

Tracks alerted post IDs in scripts/alert_state.json to avoid duplicate notifications.
Demo preview posts (is_demo=True) are never alerted.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import smtplib
import sys
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "scripts" / "config.json"
DATA_PATH = ROOT / "docs" / "data" / "posts.json"
STATE_PATH = ROOT / "scripts" / "alert_state.json"

UTC = dt.timezone.utc
HKT = dt.timezone(dt.timedelta(hours=8))
MAX_STATE_IDS = 800


def load_state() -> list[str]:
    if not STATE_PATH.exists():
        return []
    try:
        raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return [str(x) for x in raw.get("alerted_ids", []) if x]
    except Exception:
        return []


def save_state(ids: list[str]) -> None:
    deduped = list(dict.fromkeys(ids))[-MAX_STATE_IDS:]
    STATE_PATH.write_text(
        json.dumps({"alerted_ids": deduped}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def parse_iso(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except Exception:
        return None


def create_github_issue(
    repo: str,
    token: str,
    title: str,
    body_md: str,
    labels: list[str],
) -> str:
    url = f"https://api.github.com/repos/{repo}/issues"
    payload = json.dumps(
        {"title": title, "body": body_md, "labels": labels},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "WorldVisionSocialMonitor/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        return str(res.get("html_url", ""))


def build_issue_markdown(
    pending: list[tuple[dt.datetime, dict[str, Any]]],
    dashboard_url: str,
    mention: str,
) -> str:
    high_cnt = sum(1 for _, p in pending if p.get("risk_level") == "high")
    watch_cnt = sum(1 for _, p in pending if p.get("risk_level") == "watch")
    lines = [
        f"系統於定時社媒監測中偵測到 **{len(pending)}** 則新增提及世界宣明會之重點帖文"
        f"（高風險預警：**{high_cnt}**｜需關注爭議：**{watch_cnt}**）：",
        "",
    ]
    for i, (pub, post) in enumerate(pending, 1):
        pub_hkt = pub.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT")
        badge = "🚨 高風險預警" if post.get("risk_level") == "high" else (
            "⚠️ 需關注爭議" if post.get("risk_level") == "watch" else "ℹ️ 新提及"
        )
        kws = " / ".join(post.get("matched_keywords") or [])
        triggers = "、".join(post.get("risk_triggers") or [])
        lines.append(f"### {i}. [{badge}] {post.get('title', '')}")
        lines.append(
            f"- **平台**：{post.get('platform_label', '')}　｜　**帳號／公眾號**：{post.get('author', '')}　｜　**時間**：{pub_hkt}"
        )
        if kws:
            lines.append(f"- **命中關鍵詞**：{kws}" + (f"　｜　**風險觸發詞**：`{triggers}`" if triggers else ""))
        if post.get("summary"):
            lines.append(f"- **內容摘要**：{post['summary']}")
        if post.get("url"):
            lines.append(f"- **原文連結**：{post['url']}")
        lines.append("")

    if dashboard_url:
        lines.append("---")
        lines.append(
            f"🔗 [打開完整輿情監測 Dashboard]({dashboard_url})　｜　📡 [訂閱預警 RSS (`alerts.xml`)]({dashboard_url.rstrip('/')}/data/alerts.xml)"
        )
    if mention:
        lines.append("")
        lines.append(f"cc @{mention.lstrip('@')}（閱畢可直接 Close 此 Issue 作為跟進紀錄）")
    return "\n".join(lines)


def send_smtp_email(
    pending: list[tuple[dt.datetime, dict[str, Any]]],
    subject: str,
    dashboard_url: str,
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_pass: str,
    alert_to: str,
) -> None:
    cards: list[str] = []
    for pub, post in pending:
        pub_hkt = pub.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT")
        is_high = post.get("risk_level") == "high"
        border_col = "#b91c1c" if is_high else "#b45309"
        badge_txt = "高風險預警" if is_high else post.get("risk_label_zh", "關注")
        triggers = "、".join(post.get("risk_triggers") or [])
        cards.append(
            f"<div style='padding:14px 16px;border:1px solid #e1ddd2;border-left:4px solid {border_col};border-radius:4px;margin-bottom:12px;background:#fff;'>"
            f"<div style='font-size:12px;margin-bottom:6px;'>"
            f"<span style='display:inline-block;background:{border_col};color:#fff;font-weight:700;padding:2px 7px;border-radius:3px;margin-right:6px;'>{html.escape(badge_txt)}</span>"
            f"<span style='display:inline-block;background:#efece4;color:#161618;font-weight:600;padding:2px 7px;border-radius:3px;margin-right:6px;'>{html.escape(post.get('platform_label', ''))}</span>"
            f"<span style='color:#78756e;'>{html.escape(post.get('author', ''))} · {pub_hkt}</span>"
            f"</div>"
            f"<div style='font-size:15px;font-weight:700;line-height:1.4;'>"
            f"<a href='{html.escape(post.get('url', ''))}' style='color:#161618;text-decoration:none;'>{html.escape(post.get('title', ''))}</a>"
            f"</div>"
            f"<p style='margin:6px 0 0;font-size:13px;color:#52514d;line-height:1.5;'>{html.escape(post.get('summary', ''))}</p>"
            + (
                f"<div style='margin-top:6px;font-size:12px;color:{border_col};'>觸發詞：{html.escape(triggers)}</div>"
                if triggers
                else ""
            )
            + "</div>"
        )

    html_body = (
        "<html><body style='font-family:-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;background:#f6f4ee;padding:20px;'>"
        "<div style='max-width:680px;margin:0 auto;'>"
        "<h2 style='margin:0 0 12px;color:#161618;'>世界宣明會社媒輿情即時預警</h2>"
        + "".join(cards)
        + f"<p style='font-size:13px;'><a href='{html.escape(dashboard_url)}'>前往完整 Dashboard 查看全部提及 →</a></p>"
        + "</div></body></html>"
    )

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = alert_to
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
        server.starttls()
        server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_user, [r.strip() for r in alert_to.split(",") if r.strip()], msg.as_string())


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    if not DATA_PATH.exists():
        print("[send_alert] posts.json not found; skipping.")
        return 0

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    if data.get("setup_required"):
        print("[send_alert] Demo/setup_required mode active; skipping alerts.")
        return 0

    alert_cfg = cfg.get("alerts", {})
    allowed_levels = set(alert_cfg.get("risk_levels_to_alert", ["high", "watch"]))
    alert_all = bool(alert_cfg.get("alert_on_all_new_mentions", False))
    max_age_hours = int(alert_cfg.get("max_alert_age_hours", 72))

    now = dt.datetime.now(UTC)
    cutoff = now - dt.timedelta(hours=max_age_hours)
    seen = set(load_state())

    pending: list[tuple[dt.datetime, dict[str, Any]]] = []
    for post in data.get("posts", []):
        if post.get("is_demo"):
            continue
        pid = str(post.get("id") or "")
        if not pid or pid in seen:
            continue
        if not alert_all and post.get("risk_level") not in allowed_levels:
            continue
        pub = parse_iso(post.get("published_at")) or now
        if pub < cutoff:
            continue
        pending.append((pub, post))

    if not pending:
        print("[send_alert] No new high-risk / watch mentions to alert.")
        return 0

    # Sort high risk first, then newest
    pending.sort(key=lambda item: (0 if item[1].get("risk_level") == "high" else 1, -item[0].timestamp()))

    high_cnt = sum(1 for _, p in pending if p.get("risk_level") == "high")
    prefix = "🚨 高風險輿情預警" if high_cnt > 0 else "⚠️ 社媒關注提及"
    subject = f"{prefix}｜世界宣明會新增 {len(pending)} 則微信／微博貼文"
    dashboard_url = os.environ.get("DASHBOARD_URL", "https://samanthahsk.github.io/wv-social-monitor/")
    mention = os.environ.get("ISSUE_MENTION", "")

    body_md = build_issue_markdown(pending, dashboard_url, mention)
    if dry_run:
        print(f"[send_alert --dry-run] {subject}\n\n{body_md}")
        return 0

    delivered = False
    gh_token = os.environ.get("GITHUB_TOKEN", "").strip()
    gh_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if gh_token and gh_repo:
        labels = ["risk-alert"] if high_cnt > 0 else ["watch-alert"]
        try:
            issue_url = create_github_issue(gh_repo, gh_token, subject, body_md, labels)
            print(f"[send_alert] Created GitHub Issue: {issue_url}")
            delivered = True
        except Exception as exc:
            # Retry without labels in case labels don't exist yet on a brand-new repo
            try:
                issue_url = create_github_issue(gh_repo, gh_token, subject, body_md, [])
                print(f"[send_alert] Created GitHub Issue (no labels): {issue_url}")
                delivered = True
            except Exception as exc2:
                print(f"[send_alert] GitHub Issue failed: {exc} / {exc2}", file=sys.stderr)

    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    smtp_user = os.environ.get("SMTP_USER", "").strip()
    smtp_pass = os.environ.get("SMTP_PASS", "").strip()
    alert_to = os.environ.get("ALERT_TO", "").strip() or os.environ.get("DIGEST_TO", "").strip()
    if smtp_host and smtp_user and smtp_pass and alert_to:
        try:
            send_smtp_email(
                pending,
                subject,
                dashboard_url,
                smtp_host,
                int(os.environ.get("SMTP_PORT", "587")),
                smtp_user,
                smtp_pass,
                alert_to,
            )
            print(f"[send_alert] Sent SMTP alert email to {alert_to}")
            delivered = True
        except Exception as exc:
            print(f"[send_alert] SMTP send failed: {exc}", file=sys.stderr)

    if delivered:
        new_ids = list(seen) + [str(p["id"]) for _, p in pending]
        save_state(new_ids)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

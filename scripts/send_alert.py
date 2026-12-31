#!/usr/bin/env python3
"""Instant alert sender for newly detected high-risk / watch Hong Kong & Overseas
media articles on World Vision China.

Zero-password GitHub Issue delivery (default via GITHUB_TOKEN) + optional SMTP email.
Tracks alerted article IDs in scripts/alert_state.json to prevent duplicates.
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
DATA_PATH = ROOT / "docs" / "data" / "news.json"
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


def create_github_issue(repo: str, token: str, title: str, body_md: str, labels: list[str]) -> str:
    url = f"https://api.github.com/repos/{repo}/issues"
    payload = json.dumps({"title": title, "body": body_md, "labels": labels}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "WorldVisionChinaMediaMonitor/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return str(json.loads(resp.read().decode("utf-8")).get("html_url", ""))


def build_issue_markdown(
    pending: list[tuple[dt.datetime, dict[str, Any]]],
    dashboard_url: str,
    mention: str,
) -> str:
    high_cnt = sum(1 for _, a in pending if a.get("risk_level") == "high")
    watch_cnt = sum(1 for _, a in pending if a.get("risk_level") == "watch")
    lines = [
        f"系統於自動監察中偵測到 **{len(pending)}** 則香港／海外傳媒關於 **World Vision China** 之新增重點報導"
        f"（高風險預警：**{high_cnt}**｜需關注爭議：**{watch_cnt}**）：",
        "",
    ]
    for i, (pub, art) in enumerate(pending, 1):
        pub_hkt = pub.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT")
        badge = "🚨 高風險預警" if art.get("risk_level") == "high" else (
            "⚠️ 需關注爭議" if art.get("risk_level") == "watch" else "📰 新增報導"
        )
        pr = " / ".join(art.get("priority_labels") or [])
        trigs = "、".join(art.get("risk_triggers") or [])
        lines.append(f"### {i}. [{badge}] {art.get('title', '')}")
        meta = f"- **傳媒**：{art.get('outlet', '')}（{art.get('group_label', '')}）　｜　**發佈時間**：{pub_hkt}"
        if pr:
            meta += f"　｜　**重點省市**：{pr}"
        lines.append(meta)
        if trigs:
            lines.append(f"- **風險觸發詞**：`{trigs}`")
        if art.get("summary"):
            lines.append(f"- **摘要**：{art['summary']}")
        if art.get("url"):
            lines.append(f"- **原文連結**：{art['url']}")
        lines.append("")

    if dashboard_url:
        lines.append("---")
        lines.append(
            f"🔗 [打開完整傳媒監察 Dashboard]({dashboard_url})　｜　📡 [訂閱預警 RSS (`alerts.xml`)]({dashboard_url.rstrip('/')}/data/alerts.xml)"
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
    for pub, art in pending:
        pub_hkt = pub.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT")
        is_high = art.get("risk_level") == "high"
        border_col = "#b91c1c" if is_high else "#b45309"
        badge_txt = "高風險預警" if is_high else art.get("risk_label_zh", "關注")
        cards.append(
            f"<div style='padding:14px 16px;border:1px solid #e1ddd2;border-left:4px solid {border_col};border-radius:4px;margin-bottom:12px;background:#fff;'>"
            f"<div style='font-size:12px;margin-bottom:6px;'>"
            f"<span style='display:inline-block;background:{border_col};color:#fff;font-weight:700;padding:2px 7px;border-radius:3px;margin-right:6px;'>{html.escape(badge_txt)}</span>"
            f"<span style='display:inline-block;background:#efece4;color:#161618;font-weight:600;padding:2px 7px;border-radius:3px;margin-right:6px;'>{html.escape(art.get('group_label', ''))}</span>"
            f"<span style='color:#78756e;'>{html.escape(art.get('outlet', ''))} · {pub_hkt}</span>"
            f"</div>"
            f"<div style='font-size:15px;font-weight:700;line-height:1.4;'>"
            f"<a href='{html.escape(art.get('url', ''))}' style='color:#161618;text-decoration:none;'>{html.escape(art.get('title', ''))}</a>"
            f"</div>"
            f"<p style='margin:6px 0 0;font-size:13px;color:#52514d;line-height:1.5;'>{html.escape(art.get('summary', ''))}</p>"
            "</div>"
        )

    html_body = (
        "<html><body style='font-family:-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;background:#f6f4ee;padding:20px;'>"
        "<div style='max-width:680px;margin:0 auto;'>"
        "<h2 style='margin:0 0 12px;color:#161618;'>World Vision China 傳媒監察即時預警</h2>"
        + "".join(cards)
        + f"<p style='font-size:13px;'><a href='{html.escape(dashboard_url)}'>前往完整 Dashboard 查看全部報導 →</a></p>"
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
        print("[send_alert] news.json not found; skipping.")
        return 0

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    alert_cfg = cfg.get("alerts", {})
    allowed_levels = set(alert_cfg.get("risk_levels_to_alert", ["high", "watch"]))
    alert_all = bool(alert_cfg.get("alert_on_all_new_articles", False))
    max_age_hours = int(alert_cfg.get("max_alert_age_hours", 72))

    now = dt.datetime.now(UTC)
    cutoff = now - dt.timedelta(hours=max_age_hours)
    seen = set(load_state())

    pending: list[tuple[dt.datetime, dict[str, Any]]] = []
    for art in data.get("articles", []):
        aid = str(art.get("id") or "")
        if not aid or aid in seen:
            continue
        if not alert_all and art.get("risk_level") not in allowed_levels:
            continue
        pub = parse_iso(art.get("published_at")) or now
        if pub < cutoff:
            continue
        pending.append((pub, art))

    if not pending:
        print("[send_alert] No new high-risk / watch articles to alert.")
        return 0

    pending.sort(key=lambda item: (0 if item[1].get("risk_level") == "high" else 1, -item[0].timestamp()))
    high_cnt = sum(1 for _, a in pending if a.get("risk_level") == "high")
    prefix = "🚨 高風險報導預警" if high_cnt > 0 else "⚠️ 傳媒關注報導"
    subject = f"{prefix}｜World Vision China 新增 {len(pending)} 則港媒／海外報導"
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
            url = create_github_issue(gh_repo, gh_token, subject, body_md, labels)
            print(f"[send_alert] Created GitHub Issue: {url}")
            delivered = True
        except Exception:
            try:
                url = create_github_issue(gh_repo, gh_token, subject, body_md, [])
                print(f"[send_alert] Created GitHub Issue (no labels): {url}")
                delivered = True
            except Exception as exc2:
                print(f"[send_alert] GitHub Issue failed: {exc2}", file=sys.stderr)

    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    smtp_user = os.environ.get("SMTP_USER", "").strip()
    smtp_pass = os.environ.get("SMTP_PASS", "").strip()
    alert_to = os.environ.get("ALERT_TO", "").strip() or os.environ.get("DIGEST_TO", "").strip()
    if smtp_host and smtp_user and smtp_pass and alert_to:
        try:
            send_smtp_email(
                pending, subject, dashboard_url, smtp_host,
                int(os.environ.get("SMTP_PORT", "587")), smtp_user, smtp_pass, alert_to,
            )
            print(f"[send_alert] Sent SMTP alert email to {alert_to}")
            delivered = True
        except Exception as exc:
            print(f"[send_alert] SMTP send failed: {exc}", file=sys.stderr)

    if delivered:
        save_state(list(seen) + [str(a["id"]) for _, a in pending])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

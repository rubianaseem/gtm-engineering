"""Config-driven lead and account scoring with recency decay and stored score snapshots.

Separates ICP fit from behavioural engagement and recency-weighted intent signals so
a non-ICP visitor downloading whitepapers cannot outrank a high-fit buyer.

Ported from gtm-lead-scoring-engine, account-signal-scoring-agent, and signal-to-action-router.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from gtm_engineering.identity.resolver import PERSONAL_DOMAINS


def _parse_iso(ts: str) -> datetime | None:
    s = (ts or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def decay_multiplier(age_days: float, half_life_days: float) -> float:
    """Exponential recency decay: 1.0 at age 0, 0.5 at half_life_days."""
    if age_days <= 0:
        return 1.0
    if half_life_days <= 0:
        return 1.0
    return math.pow(0.5, age_days / half_life_days)


def _match_band(value: int, bands: list[dict[str, Any]]) -> int:
    for b in bands:
        low = int(b.get("min", 0))
        high = int(b.get("max", 10**12))
        if low <= value <= high:
            return int(b.get("points", 0))
    return 0


def score_lead(
    lead: dict[str, Any],
    account: dict[str, Any] | None,
    signals: list[dict[str, Any]],
    rules: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    """Compute component scores, total score, tier, and a snapshot for weekly learning."""
    scfg = rules.get("scoring", {})
    domain = (lead.get("domain") or "").lower()

    # Source score (capped at 10)
    src_weights = scfg.get("source_weights", {})
    source_score = min(int(src_weights.get(lead.get("signup_source", ""), src_weights.get("default", 2))), 10)

    # ICP fit (capped at 40; personal email domains score 0)
    industry = lead.get("industry") or (account.get("industry", "") if account else "")
    employees = int(lead.get("employee_count") or (account.get("employee_count", 0) if account else 0) or 0)
    revenue = int(lead.get("annual_revenue_usd") or (account.get("annual_revenue_usd", 0) if account else 0) or 0)
    title = (lead.get("job_title") or "").lower()

    if domain in PERSONAL_DOMAINS:
        icp_score = 0
    else:
        icp_score = 0
        icp_score += int(scfg.get("industry_weights", {}).get(industry, 0))
        icp_score += _match_band(employees, scfg.get("employee_bands", []))
        icp_score += _match_band(revenue, scfg.get("revenue_bands", []))
        dm_keywords = scfg.get("decision_maker_keywords", [])
        if any(k in title for k in dm_keywords):
            icp_score += int(scfg.get("decision_maker_bonus", 10))
        icp_score = min(icp_score, 40)

    # Engagement score (capped at 20)
    eng_w = scfg.get("engagement_weights", {})
    engagement = 0.0
    engagement += int(lead.get("pageviews_30d", 0)) * float(eng_w.get("pageviews_30d", 0.5))
    engagement += int(lead.get("content_downloads", 0)) * float(eng_w.get("content_downloads", 3))
    if lead.get("webinar_attended"):
        engagement += float(eng_w.get("webinar_attended", 5))
    engagement_score = min(round(engagement), 20)

    # Intent score from lead fields + recency-weighted account signals (capped at 30)
    sig_weights = scfg.get("signal_weights", {})
    half_life = float(scfg.get("signal_half_life_days", 14))
    max_age = int(scfg.get("signal_max_age_days", 45))

    signal_contributions: dict[str, float] = {}
    intent_raw = 0.0

    if lead.get("demo_requested"):
        w = float(sig_weights.get("demo_requested", 15))
        intent_raw += w
        signal_contributions["demo_requested"] = round(w, 2)
    if int(lead.get("pricing_page_visits", 0)) > 0:
        w = float(sig_weights.get("pricing_page_visit", 8)) * min(int(lead["pricing_page_visits"]), 3)
        intent_raw += w
        signal_contributions["pricing_page_visit"] = round(w, 2)
    if lead.get("free_trial_active"):
        w = float(sig_weights.get("product_trial", 10))
        intent_raw += w
        signal_contributions["product_trial"] = round(w, 2)

    for sig in signals:
        stype = (sig.get("signal_type") or "").strip().lower()
        base_w = float(sig_weights.get(stype, 0))
        if base_w <= 0:
            continue
        obs = _parse_iso(str(sig.get("observed_at") or ""))
        if obs is None or obs > now:
            continue
        age_days = (now - obs).total_seconds() / 86400.0
        if age_days > max_age:
            continue
        pts = base_w * decay_multiplier(age_days, half_life)
        intent_raw += pts
        signal_contributions[stype] = round(signal_contributions.get(stype, 0.0) + pts, 2)

    intent_score = min(round(intent_raw), 30)
    total = source_score + icp_score + engagement_score + intent_score

    thresholds = scfg.get("tiers", {"hot": 70, "warm": 45})
    if icp_score == 0:
        tier = "NURTURE"
    elif total >= int(thresholds.get("hot", 70)):
        tier = "HOT"
    elif total >= int(thresholds.get("warm", 45)):
        tier = "WARM"
    else:
        tier = "NURTURE"

    return {
        "rules_version": rules.get("version", "1.0.0"),
        "source_score": source_score,
        "icp_score": icp_score,
        "engagement_score": engagement_score,
        "intent_score": intent_score,
        "total_score": total,
        "tier": tier,
        "signals_present": sorted(signal_contributions.keys()),
        "signal_contributions": signal_contributions,
        "scored_at": now.isoformat(),
    }

"""Inbound lead intake: normalise fields, screen junk, and dedupe in batch.

Ported and refactored from inbound-lead-router-n8n-to-python.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$")


def normalise_country(value: str, aliases: dict[str, str]) -> str:
    v = (value or "").strip().lower()
    if not v:
        return ""
    if v in aliases:
        return aliases[v]
    if len(v) == 2 and v.isalpha():
        return v.upper()
    return ""


def _to_int(val: Any) -> int:
    try:
        return int(float(str(val).strip() or "0"))
    except (ValueError, TypeError):
        return 0


def _to_bool(val: Any) -> bool:
    return str(val or "").strip().lower() in ("true", "1", "yes", "y")


def normalise_lead(raw: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    """Clean and standardise raw inbound form or CRM lead fields."""
    intake_cfg = rules.get("intake", {})
    aliases = intake_cfg.get("country_aliases", {})
    email = (raw.get("email") or raw.get("Email") or "").strip().lower()
    country_raw = (raw.get("country") or raw.get("Country") or "").strip()
    domain = email.split("@", 1)[1] if "@" in email else ""
    lead = {
        "lead_id": (raw.get("lead_id") or "").strip(),
        "submitted_at": (raw.get("submitted_at") or "").strip(),
        "form_id": (raw.get("form_id") or "").strip(),
        "first_name": (raw.get("first_name") or raw.get("First Name") or "").strip().title(),
        "last_name": (raw.get("last_name") or raw.get("Last Name") or "").strip().title(),
        "email": email,
        "domain": domain,
        "job_title": (raw.get("job_title") or raw.get("Job Title") or "").strip(),
        "company": (raw.get("company") or raw.get("Company") or "").strip(),
        "country": normalise_country(country_raw, aliases),
        "country_raw": country_raw,
        "phone": re.sub(r"[^\d+]", "", str(raw.get("phone") or raw.get("Phone") or "")),
        "message": (raw.get("message") or raw.get("Message") or "").strip(),
        "signup_source": (raw.get("signup_source") or raw.get("utm_source") or "unknown").strip().lower(),
        "industry": (raw.get("industry") or "").strip(),
        "employee_count": _to_int(raw.get("employee_count")),
        "annual_revenue_usd": _to_int(raw.get("annual_revenue_usd")),
        "pageviews_30d": _to_int(raw.get("pageviews_30d")),
        "content_downloads": _to_int(raw.get("content_downloads")),
        "pricing_page_visits": _to_int(raw.get("pricing_page_visits")),
        "demo_requested": _to_bool(raw.get("demo_requested")),
        "free_trial_active": _to_bool(raw.get("free_trial_active")),
        "webinar_attended": _to_bool(raw.get("webinar_attended")),
        "email_opt_out": _to_bool(raw.get("email_opt_out")),
        "hard_bounced": _to_bool(raw.get("hard_bounced")),
        "account_id": (raw.get("account_id") or "").strip(),
        "owner_id": (raw.get("owner_id") or "").strip(),
    }
    lead["submission_key"] = submission_key(lead)
    return lead


def submission_key(lead: dict[str, Any]) -> str:
    """Deterministic idempotency key for a single submission."""
    raw = f"{lead.get('email', '')}|{lead.get('form_id', '')}|{lead.get('submitted_at', '')}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def flag_junk(lead: dict[str, Any], rules: dict[str, Any]) -> list[str]:
    """Return a list of junk reasons. Empty list means the lead passes intake."""
    intake_cfg = rules.get("intake", {})
    junk_domains = set(intake_cfg.get("junk_domains", []))
    junk_tokens = intake_cfg.get("junk_tokens", [])
    reasons: list[str] = []
    if not EMAIL_RE.match(lead["email"]):
        reasons.append("invalid_email")
    if lead["domain"] in junk_domains:
        reasons.append(f"junk_domain:{lead['domain']}")
    text = " ".join([lead["first_name"], lead["last_name"], lead["company"], lead["job_title"]]).lower()
    hits = [t for t in junk_tokens if re.search(rf"\b{re.escape(t)}\b", text)]
    if hits:
        reasons.append("junk_tokens:" + ",".join(hits))
    if lead["phone"] and set(lead["phone"].lstrip("+")) <= {"0"}:
        reasons.append("placeholder_phone")
    return reasons


def dedupe_in_batch(leads: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep the first submission per email; merge missing fields and log duplicates explicitly."""
    kept: list[dict[str, Any]] = []
    dupes: list[dict[str, Any]] = []
    seen: dict[str, dict[str, Any]] = {}
    for lead in leads:
        first = seen.get(lead["email"])
        if first is None:
            lead["also_submitted"] = []
            seen[lead["email"]] = lead
            kept.append(lead)
        else:
            first["also_submitted"].append(lead["form_id"])
            for field in ("phone", "company", "job_title", "country", "message", "industry"):
                if not first.get(field) and lead.get(field):
                    first[field] = lead[field]
            # Preserve restrictive consent flags across duplicate rows.
            first["email_opt_out"] = first["email_opt_out"] or lead["email_opt_out"]
            first["hard_bounced"] = first["hard_bounced"] or lead["hard_bounced"]
            dupes.append({**lead, "duplicate_of": first["email"]})
    return kept, dupes


def run_intake(raw_leads: list[dict[str, Any]], rules: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Normalise, quarantine junk, and dedupe a batch of raw leads."""
    valid: list[dict[str, Any]] = []
    quarantined: list[dict[str, Any]] = []
    for raw in raw_leads:
        lead = normalise_lead(raw, rules)
        reasons = flag_junk(lead, rules)
        if reasons:
            quarantined.append({**lead, "junk_reasons": reasons})
        else:
            valid.append(lead)
    kept, dupes = dedupe_in_batch(valid)
    return {"leads": kept, "duplicates": dupes, "quarantined": quarantined}

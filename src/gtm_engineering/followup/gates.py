"""Deterministic enrolment and stop-contacting gates before any follow-up is drafted.

Decision codes follow <ACTION>:<REASON> where ACTION is ENROL, EXCLUDE, HOLD, or REVIEW.
The first failing gate decides; every failed gate is still recorded.

Ported from sales-engagement-enrolment-gong-agent (enrol_agent/planner.py).
"""

from __future__ import annotations

import re
from typing import Any

DEFER_RE = re.compile(
    r"\b(reach out (again )?in \d+|not right now|revisit in q\d|call back next quarter|check back in)\b",
    re.IGNORECASE,
)
OPT_OUT_RE = re.compile(r"\b(unsubscribe|remove me|stop emailing|do not contact|opt out)\b", re.IGNORECASE)


def evaluate_enrolment(
    lead: dict[str, Any],
    account: dict[str, Any] | None,
    score: dict[str, Any],
) -> dict[str, Any]:
    """Check whether a contact is eligible for follow-up drafting and enrolment."""
    failed: list[str] = []
    msg = (lead.get("message") or "").strip()

    if lead.get("email_opt_out") or OPT_OUT_RE.search(msg):
        failed.append("EXCLUDE:OPT_OUT")
    if lead.get("hard_bounced"):
        failed.append("EXCLUDE:HARD_BOUNCED")
    if account and account.get("is_customer"):
        failed.append("EXCLUDE:EXISTING_CUSTOMER")
    if DEFER_RE.search(msg):
        failed.append("EXCLUDE:DEFER_REQUESTED")
    if account and account.get("open_opportunity"):
        failed.append("HOLD:OPEN_OPPORTUNITY")
    if score.get("tier") == "NURTURE":
        failed.append("HOLD:BELOW_THRESHOLD")

    if failed:
        decision = failed[0]
        eligible = False
    else:
        decision = "ENROL:ELIGIBLE"
        eligible = True

    return {
        "email": lead.get("email", ""),
        "eligible": eligible,
        "decision": decision,
        "gates_failed": failed,
    }

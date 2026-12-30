"""Grounded follow-up email drafting and deterministic output validation.

Every claim sentence must cite an evidence ID (E*) from the account's own pack and
quote its value verbatim. Drafts are checked for cross-account company name leaks,
unresolved placeholders, banned phrases, PII, and copied injection text.

Ported from abm-personalisation-agent (abm/drafting.py & abm/validate.py).
"""

from __future__ import annotations

import re
from typing import Any

from gtm_engineering.llm import maybe_rewrite

PLACEHOLDER_RE = re.compile(r"\{\{|\}\}|\[(first ?name|company|name|account)\]|<first_?name>", re.IGNORECASE)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{8,}\d)(?!\d)")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def validate_draft(
    draft: dict[str, Any],
    evidence_pack: dict[str, Any],
    company_name: str,
    other_company_names: list[str],
    rules: dict[str, Any],
) -> list[str]:
    """Return a list of validation error codes. Empty list means the draft is safe to queue."""
    fcfg = rules.get("followup", {})
    banned = [b.lower() for b in fcfg.get("banned_phrases", [])]
    max_words = int(fcfg.get("max_body_words", 120))
    errs: list[str] = []

    sentences = draft.get("sentences") or []
    if not sentences:
        return ["NO_SENTENCES"]

    ev_by_id = {item["id"]: item for item in evidence_pack.get("items", [])}
    full_text = " ".join([draft.get("subject", ""), *[s.get("text", "") for s in sentences]])
    low = full_text.lower()

    if PLACEHOLDER_RE.search(full_text):
        errs.append("UNRESOLVED_PLACEHOLDER")
    if EMAIL_RE.search(full_text):
        errs.append("PII_EMAIL_IN_BODY")
    if PHONE_RE.search(full_text):
        errs.append("PII_PHONE_IN_BODY")

    for phrase in banned:
        if phrase and phrase in low:
            errs.append(f"BANNED_PHRASE:{phrase}")

    target_low = (company_name or "").strip().lower()
    for other in other_company_names:
        o = (other or "").strip().lower()
        if o and o != target_low and re.search(rf"(?<![\w-]){re.escape(o)}(?![\w-])", low):
            errs.append(f"CROSS_ACCOUNT_LEAK:{other}")

    for q in evidence_pack.get("quarantined_texts", []):
        if q and _norm(q)[:30] in _norm(full_text):
            errs.append("COPIED_QUARANTINED_TEXT")

    claim_count = 0
    for s in sentences:
        if s.get("kind") == "claim":
            claim_count += 1
            cites = s.get("cites") or []
            if not cites:
                errs.append("UNCITED_CLAIM")
                continue
            for cid in cites:
                if cid not in ev_by_id:
                    errs.append(f"UNKNOWN_CITATION:{cid}")
                elif _norm(ev_by_id[cid]["value"]) not in _norm(s.get("text", "")):
                    errs.append(f"UNGROUNDED_QUOTE:{cid}")

    if claim_count == 0 and ev_by_id:
        errs.append("NO_EVIDENCE_CLAIM")

    body_words = len(" ".join(s.get("text", "") for s in sentences).split())
    if body_words > max_words:
        errs.append(f"BODY_TOO_LONG:{body_words}")

    return errs


def draft_followup(
    lead: dict[str, Any],
    company_name: str,
    evidence_pack: dict[str, Any],
    other_company_names: list[str],
    rules: dict[str, Any],
) -> dict[str, Any]:
    """Build a grounded follow-up draft for human review. Never sends email."""
    first = lead.get("first_name") or "there"
    items = evidence_pack.get("items", [])

    if items:
        top = items[0]
        subject = f"{company_name}: {top['signal_type'].replace('_', ' ')}"
        claim_text = f"I saw {company_name} recently logged: {top['value']}."
        cites = [top["id"]]
    else:
        subject = f"Following up on your enquiry, {company_name}"
        claim_text = f"Thanks for getting in touch from {company_name}."
        cites = []

    cta_text = "If this is on your roadmap this quarter, happy to share a 15-minute walkthrough."
    template_draft = {
        "to_email": lead.get("email", ""),
        "company": company_name,
        "subject": subject,
        "sentences": [
            {"kind": "greeting", "text": f"Hi {first},", "cites": []},
            {"kind": "claim" if cites else "context", "text": claim_text, "cites": cites},
            {"kind": "cta", "text": cta_text, "cites": []},
            {"kind": "signoff", "text": "Best regards,", "cites": []},
        ],
    }

    mode = "template"
    draft = template_draft
    if cites:
        rewritten, mode = maybe_rewrite(
            system_prompt=(
                "Rewrite this single sentence to sound plain and direct. "
                f"You must keep the exact phrase '{items[0]['value']}' verbatim. Do not add claims."
            ),
            user_prompt=claim_text,
            fallback=claim_text,
            max_tokens=80,
        )
        if mode == "anthropic":
            candidate = {
                **template_draft,
                "sentences": [
                    template_draft["sentences"][0],
                    {"kind": "claim", "text": rewritten, "cites": cites},
                    *template_draft["sentences"][2:],
                ],
            }
            if not validate_draft(candidate, evidence_pack, company_name, other_company_names, rules):
                draft = candidate
            else:
                mode = "template_fallback"

    errors = validate_draft(draft, evidence_pack, company_name, other_company_names, rules)
    return {
        **draft,
        "mode": mode,
        "validation_errors": errors,
        "status": "READY_FOR_REVIEW" if not errors else "NEEDS_MANUAL_EDIT",
    }

"""SDR-to-AE handoff evaluation and brief generation.

Extracts handoff facts from messy SDR notes, scores a 7-item weighted checklist (100 pts),
routes weak handoffs back to the SDR with targeted questions, and drafts a one-page AE brief
for ready meetings. Runs with templates by default; optionally rewrites the opener with
Anthropic if ANTHROPIC_API_KEY is set.

Ported from sdr-ae-handoff-brief-agent.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from gtm_engineering.llm import maybe_rewrite

CHECKLIST_WEIGHTS = {
    "why_now": 20,
    "confirmed_pain": 20,
    "reply_context": 10,
    "stakeholders": 15,
    "current_tools": 10,
    "promised_agenda": 15,
    "risks_known": 10,
}

KNOWN_TOOLS = [
    "salesforce",
    "hubspot",
    "gong",
    "outreach",
    "salesloft",
    "chili piper",
    "leandata",
    "zoominfo",
    "apollo",
    "clay",
    "spreadsheets",
    "excel",
    "marketo",
    "pipedrive",
    "n8n",
]

OBJECTION_PATTERNS = {
    "price": r"\b(price|pricing|expensive|too much|cost)\b",
    "existing_contract": r"\b(just signed|contract|renewal|locked in)\b",
    "timing": r"\b(next year|not now|not right now|later|after q\d)\b",
    "implementation": r"\b(implementation|rollout|migration risk)\b",
}

NEGATIVE_INTENT_RE = re.compile(r"\b(not interested|no budget|no need|unsubscribe)\b", re.IGNORECASE)
TIMING_RE = re.compile(r"\b(by|before|deadline|end of|go live|this quarter|q[1-4]|planning)\b", re.IGNORECASE)

MISSING_QUESTIONS = {
    "why_now": "What timing event or deadline is driving this call now?",
    "confirmed_pain": "What specific problem did the buyer confirm in their own words?",
    "reply_context": "Which outreach message or inbound action did they reply to?",
    "stakeholders": "Who else is involved in the decision or signs off on budget?",
    "current_tools": "What CRM or GTM tools are they using around this problem today?",
    "promised_agenda": "What did you promise the AE would cover on the first call?",
    "risks_known": "Did they mention any objections, competitors, or contract dates?",
}


def _split_sentences(notes: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", notes or "")
    return [p.strip().rstrip(".") for p in parts if p.strip()]


def _labelled(sentences: list[str], labels: list[str]) -> str:
    pat = re.compile(rf"\s*({'|'.join(labels)})\s*:\s*(.+)", re.IGNORECASE)
    for s in sentences:
        m = pat.match(s)
        if m:
            return m.group(2).strip()
    return ""


def _parse_meeting_dt(raw: str) -> datetime | None:
    s = (raw or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def extract_facts(meeting: dict[str, Any]) -> dict[str, Any]:
    notes = meeting.get("sdr_notes", "")
    low = notes.lower()
    sentences = _split_sentences(notes)

    confirmed_pain = _labelled(sentences, ["pain", "problem"])
    promised_agenda = _labelled(sentences, ["promised", "agenda", "next step"])
    timing = [
        re.sub(r"^\w+\s*:\s*", "", s)
        for s in sentences
        if TIMING_RE.search(s) and not re.match(r"\s*(pain|promised|agenda|next step)\s*:", s, re.IGNORECASE)
    ]
    why_now = "; ".join(x for x in [meeting.get("trigger_signal", "").strip(), *timing] if x)

    reply_context = ""
    if meeting.get("outreach_line") and meeting.get("prospect_reply"):
        reply_context = f'Replied "{meeting["prospect_reply"]}" to "{meeting["outreach_line"]}"'
    elif meeting.get("prospect_reply"):
        reply_context = f'Prospect said: "{meeting["prospect_reply"]}"'

    stakeholders = [p.strip() for p in (meeting.get("other_stakeholders") or "").split(",") if p.strip()]
    for s in sentences:
        m = re.search(r"^(.+?)\s+(signs|owns budget|approves)\b(.*)$", s, re.IGNORECASE)
        if m:
            stakeholders.append(f"{m.group(1)} {m.group(2)}{m.group(3)}".strip())

    tools = [t for t in KNOWN_TOOLS if re.search(rf"\b{re.escape(t)}\b", low)]
    risks = [k for k, pat in OBJECTION_PATTERNS.items() if re.search(pat, low)]
    if any(w in low for w in ("competitor", "evaluating", "also looking at", "vs ")):
        risks.append("competitor_mentioned")

    return {
        "why_now": why_now,
        "confirmed_pain": confirmed_pain,
        "reply_context": reply_context,
        "stakeholders": stakeholders,
        "current_tools": tools,
        "promised_agenda": promised_agenda,
        "risks_known": risks,
    }


def evaluate_handoff(
    meeting: dict[str, Any],
    rules: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    """Score one SDR-to-AE handoff and produce either an AE brief or SDR send-back questions."""
    hcfg = rules.get("handoff", {})
    ready_score = int(hcfg.get("ready_score", 70))
    send_back_score = int(hcfg.get("send_back_score", 40))
    short_notice_hours = int(hcfg.get("short_notice_hours", 24))

    facts = extract_facts(meeting)
    present: dict[str, bool] = {
        "why_now": bool(facts["why_now"]),
        "confirmed_pain": bool(facts["confirmed_pain"]),
        "reply_context": bool(facts["reply_context"]),
        "stakeholders": bool(facts["stakeholders"]),
        "current_tools": bool(facts["current_tools"]),
        "promised_agenda": bool(facts["promised_agenda"]),
        "risks_known": bool(facts["risks_known"]),
    }

    score = sum(w for k, w in CHECKLIST_WEIGHTS.items() if present[k])
    missing = [k for k in CHECKLIST_WEIGHTS if not present[k]]

    neg_intent = bool(
        NEGATIVE_INTENT_RE.search(meeting.get("prospect_reply", "") + " " + meeting.get("sdr_notes", ""))
    )

    if neg_intent:
        status = "REQUALIFY"
    elif score >= ready_score:
        status = "READY_FOR_AE"
    elif score >= send_back_score:
        status = "SEND_BACK_TO_SDR"
    else:
        status = "REQUALIFY"

    meeting_dt = _parse_meeting_dt(meeting.get("meeting_at", ""))
    hours_until = (meeting_dt - now).total_seconds() / 3600.0 if meeting_dt else None
    urgent = bool(hours_until is not None and 0 <= hours_until <= short_notice_hours and status != "READY_FOR_AE")

    questions = [MISSING_QUESTIONS[m] for m in missing]
    brief_md = ""
    brief_mode = "template"
    if status == "READY_FOR_AE":
        fallback_opener = (
            f"Thanks for making time. {meeting.get('sdr_name', 'Our team')} mentioned "
            f"{facts['confirmed_pain'] or 'your current workflow'} and asked that we cover "
            f"{facts['promised_agenda'] or 'your goals'} today. Does that still match your priority?"
        )
        opener, brief_mode = maybe_rewrite(
            system_prompt="Rewrite this first-call AE opener in two plain sentences. Do not invent facts.",
            user_prompt=fallback_opener,
            fallback=fallback_opener,
            max_tokens=120,
        )
        brief_md = (
            f"# AE Handoff Brief: {meeting.get('company', '')}\n"
            f"- Contact: {meeting.get('contact_name', '')} ({meeting.get('contact_title', '')})\n"
            f"- Meeting: {meeting.get('meeting_at', '')} | SDR: {meeting.get('sdr_name', '')} -> AE: {meeting.get('ae_name', '')}\n"
            f"- Checklist score: {score}/100\n"
            f"- Why now: {facts['why_now'] or 'Not logged'}\n"
            f"- Confirmed pain: {facts['confirmed_pain'] or 'Not logged'}\n"
            f"- Stakeholders: {', '.join(facts['stakeholders']) or 'Not logged'}\n"
            f"- Current tools: {', '.join(facts['current_tools']) or 'Not logged'}\n"
            f"- Promised agenda: {facts['promised_agenda'] or 'Not logged'}\n"
            f"- Risks: {', '.join(facts['risks_known']) or 'None noted'}\n"
            f"- Suggested opener: {opener}\n"
        )

    return {
        "meeting_id": meeting.get("meeting_id", ""),
        "company": meeting.get("company", ""),
        "contact_name": meeting.get("contact_name", ""),
        "sdr_name": meeting.get("sdr_name", ""),
        "ae_name": meeting.get("ae_name", ""),
        "score": score,
        "status": status,
        "urgent": urgent,
        "missing_items": missing,
        "sdr_questions": questions,
        "facts": facts,
        "brief_markdown": brief_md,
        "brief_mode": brief_mode,
    }


def run_handoffs(
    meetings: list[dict[str, Any]],
    rules: dict[str, Any],
    now: datetime,
) -> list[dict[str, Any]]:
    return [evaluate_handoff(m, rules, now) for m in meetings]

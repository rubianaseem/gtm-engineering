"""Handoff tests ported from sdr-ae-handoff-brief-agent (full handoff, empty notes, negative intent)."""

import csv
from datetime import timedelta
from pathlib import Path

import pytest

from gtm_engineering.handoff import evaluate_handoff, run_handoffs
from gtm_engineering.handoff.brief import CHECKLIST_WEIGHTS

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def meetings():
    with (ROOT / "seeds" / "meetings.csv").open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_checklist_weights_sum_to_100():
    assert sum(CHECKLIST_WEIGHTS.values()) == 100


def test_sample_meetings_cover_each_status(rules, now, meetings):
    out = run_handoffs(meetings, rules, now)
    statuses = {h["status"] for h in out}
    assert statuses == {"READY_FOR_AE", "SEND_BACK_TO_SDR", "REQUALIFY"}


def test_full_handoff_is_ready_and_has_brief(rules, now, meetings):
    ready = [h for h in run_handoffs(meetings, rules, now) if h["status"] == "READY_FOR_AE"]
    assert ready
    h = ready[0]
    assert h["score"] >= 70
    assert h["brief_markdown"].startswith("# AE Handoff Brief")
    assert h["urgent"] is False


def test_empty_notes_not_ready(rules, now):
    m = {"meeting_id": "M-X", "company": "X", "meeting_at": (now + timedelta(days=5)).isoformat(),
         "sdr_notes": "", "prospect_reply": ""}
    h = evaluate_handoff(m, rules, now)
    assert h["score"] == 0
    assert h["status"] == "REQUALIFY"
    assert h["missing_items"] == list(CHECKLIST_WEIGHTS)
    assert len(h["sdr_questions"]) == len(CHECKLIST_WEIGHTS)
    assert h["brief_markdown"] == ""


def test_negative_intent_overrides_score(rules, now, meetings):
    full = next(m for m in meetings if evaluate_handoff(m, rules, now)["status"] == "READY_FOR_AE")
    neg = {**full, "prospect_reply": full.get("prospect_reply", "") + " Not interested, please stop."}
    h = evaluate_handoff(neg, rules, now)
    assert h["status"] == "REQUALIFY"


def test_short_notice_meeting_with_gaps_is_urgent(rules, now):
    m = {"meeting_id": "M-U", "meeting_at": (now + timedelta(hours=6)).isoformat(), "sdr_notes": "", "prospect_reply": ""}
    assert evaluate_handoff(m, rules, now)["urgent"] is True
    past = {**m, "meeting_at": (now - timedelta(hours=6)).isoformat()}
    assert evaluate_handoff(past, rules, now)["urgent"] is False
    bad = {**m, "meeting_at": "not a date"}
    assert evaluate_handoff(bad, rules, now)["urgent"] is False


def test_send_back_band_from_sample(rules, now, meetings):
    m = next(m for m in meetings if m["meeting_id"] == "MTG-02")
    h = evaluate_handoff(m, rules, now)
    assert h["score"] == 40
    assert h["status"] == "SEND_BACK_TO_SDR"
    assert h["sdr_questions"]
    assert h["brief_markdown"] == ""


def test_requalify_from_sample(rules, now, meetings):
    m = next(m for m in meetings if m["meeting_id"] == "MTG-03")
    h = evaluate_handoff(m, rules, now)
    assert h["status"] == "REQUALIFY"

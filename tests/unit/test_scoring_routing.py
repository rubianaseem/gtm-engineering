"""Unit tests for scoring, recency decay, and territory/parent/capacity routing."""

from datetime import UTC, datetime
from pathlib import Path

from gtm_engineering.config import load_yaml
from gtm_engineering.routing import route_leads
from gtm_engineering.scoring import decay_multiplier, score_lead

RULES = load_yaml(Path(__file__).resolve().parents[2] / "config" / "rules.yaml")
NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def test_decay_multiplier_half_life():
    assert decay_multiplier(0, 14) == 1.0
    assert abs(decay_multiplier(14, 14) - 0.5) < 1e-6
    assert abs(decay_multiplier(28, 14) - 0.25) < 1e-6


def test_personal_domain_never_scores_hot():
    lead = {
        "email": "student@gmail.com",
        "domain": "gmail.com",
        "signup_source": "organic_search",
        "job_title": "VP",
        "pageviews_30d": 40,
        "content_downloads": 10,
        "pricing_page_visits": 3,
        "demo_requested": True,
    }
    res = score_lead(lead, None, [], RULES, NOW)
    assert res["icp_score"] == 0
    assert res["tier"] == "NURTURE"


def test_recency_weighted_signals_ignore_stale_and_future():
    lead = {
        "email": "vp@copperleaf.example",
        "domain": "copperleaf.example",
        "signup_source": "demo_request",
        "job_title": "VP Revenue",
        "industry": "B2B SaaS",
        "employee_count": 300,
        "annual_revenue_usd": 30000000,
        "pageviews_30d": 6,
        "content_downloads": 1,
        "pricing_page_visits": 0,
        "demo_requested": False,
    }
    signals = [
        {"signal_type": "g2_comparison", "observed_at": "2026-12-29T12:00:00Z"},
        {"signal_type": "product_trial", "observed_at": "2026-01-01T12:00:00Z"},  # stale
        {"signal_type": "demo_requested", "observed_at": "2027-02-01T12:00:00Z"},  # future
    ]
    res = score_lead(lead, None, signals, RULES, NOW)
    assert res["signals_present"] == ["g2_comparison"]
    assert res["intent_score"] > 0


def test_routing_preserves_parent_owner_and_skips_ooo_and_full_capacity():
    reps = [
        {"rep_id": "R1", "name": "Parent Owner", "email": "r1@x.example", "region": "EMEA", "segment": "ENTERPRISE", "out_of_office": "false", "capacity_max": "10", "active_leads": "2"},
        {"rep_id": "R2", "name": "OOO Rep", "email": "r2@x.example", "region": "NA", "segment": "MID_MARKET", "out_of_office": "true", "capacity_max": "10", "active_leads": "0"},
        {"rep_id": "R3", "name": "Full Rep", "email": "r3@x.example", "region": "NA", "segment": "MID_MARKET", "out_of_office": "false", "capacity_max": "5", "active_leads": "5"},
        {"rep_id": "R4", "name": "Available NA", "email": "r4@x.example", "region": "NA", "segment": "MID_MARKET", "out_of_office": "false", "capacity_max": "10", "active_leads": "1"},
    ]
    scored = [
        {
            "lead": {"lead_id": "L1", "email": "a@child.example", "company": "Child", "country": "GB", "employee_count": 100, "owner_id": ""},
            "identity": {"account_id": "A2", "account": {"owner_id": ""}, "parent_account": {"account_id": "A1", "company_name": "Parent", "owner_id": "R1"}},
            "score": {"tier": "HOT", "total_score": 85},
        },
        {
            "lead": {"lead_id": "L2", "email": "b@usfirm.example", "company": "US Firm", "country": "US", "employee_count": 150, "owner_id": ""},
            "identity": {"account_id": "A3", "account": {}, "parent_account": None},
            "score": {"tier": "WARM", "total_score": 60},
        },
    ]
    assignments = route_leads(scored, reps, RULES)
    assert assignments[0]["assigned_rep_id"] == "R1"
    assert "Parent account owner" in assignments[0]["route_reason"]
    assert assignments[1]["assigned_rep_id"] == "R4"

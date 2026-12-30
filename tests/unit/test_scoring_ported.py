"""Scoring tests ported from gtm-lead-scoring-engine and signal-to-action-router decay/cap tests."""

from datetime import timedelta

import pytest

from gtm_engineering.scoring import decay_multiplier, score_lead


def make_lead(**overrides):
    base = {
        "email": "person@testco.example",
        "domain": "testco.example",
        "industry": "B2B SaaS",
        "employee_count": 150,
        "annual_revenue_usd": 20_000_000,
        "job_title": "VP Sales",
        "signup_source": "demo_request",
        "pageviews_30d": 10,
        "content_downloads": 1,
        "webinar_attended": True,
        "pricing_page_visits": 2,
        "demo_requested": False,
        "free_trial_active": True,
    }
    base.update(overrides)
    return base


def test_consumer_email_domain_zeroes_icp_and_forces_nurture(rules, now):
    s = score_lead(make_lead(domain="gmail.com"), None, [], rules, now)
    assert s["icp_score"] == 0
    assert s["tier"] == "NURTURE"


def test_strong_icp_lead_scores_high(rules, now):
    s = score_lead(make_lead(), None, [], rules, now)
    # industry 15 + employees 10 + revenue 5 + decision maker 10
    assert s["icp_score"] == 40


def test_icp_falls_back_to_account_fields(rules, now):
    lead = make_lead(industry="", employee_count=0, annual_revenue_usd=0, job_title="")
    acct = {"industry": "Logistics", "employee_count": "300", "annual_revenue_usd": "60000000"}
    s = score_lead(lead, acct, [], rules, now)
    assert s["icp_score"] == 12 + 15 + 10


def test_source_scoring_and_default(rules, now):
    demo = score_lead(make_lead(signup_source="demo_request"), None, [], rules, now)["source_score"]
    webinar = score_lead(make_lead(signup_source="webinar"), None, [], rules, now)["source_score"]
    unknown = score_lead(make_lead(signup_source="some_unmapped"), None, [], rules, now)["source_score"]
    assert demo == 10 and webinar == 4 and unknown == 2
    assert max(demo, webinar, unknown) <= 10


def test_engagement_score_capped_at_20(rules, now):
    s = score_lead(make_lead(pageviews_30d=5000, content_downloads=500), None, [], rules, now)
    assert s["engagement_score"] == 20


def test_engagement_score_zero_for_no_activity(rules, now):
    s = score_lead(make_lead(pageviews_30d=0, content_downloads=0, webinar_attended=False), None, [], rules, now)
    assert s["engagement_score"] == 0


def test_intent_score_capped_at_30(rules, now):
    s = score_lead(
        make_lead(pricing_page_visits=100, demo_requested=True, free_trial_active=True), None, [], rules, now
    )
    assert s["intent_score"] == 30


def test_pricing_visits_count_at_most_three(rules, now):
    three = score_lead(make_lead(pricing_page_visits=3, free_trial_active=False), None, [], rules, now)
    ten = score_lead(make_lead(pricing_page_visits=10, free_trial_active=False), None, [], rules, now)
    assert three["intent_score"] == ten["intent_score"] == 24


def test_totals_are_additive_and_bounded(rules, now):
    s = score_lead(make_lead(), None, [], rules, now)
    assert s["total_score"] == s["source_score"] + s["icp_score"] + s["engagement_score"] + s["intent_score"]
    assert s["total_score"] <= 100


def test_decay_halves_at_half_life():
    assert decay_multiplier(0, 14) == 1.0
    assert decay_multiplier(-3, 14) == 1.0
    assert decay_multiplier(14, 14) == pytest.approx(0.5)
    assert decay_multiplier(28, 14) == pytest.approx(0.25)
    assert decay_multiplier(5, 0) == 1.0


def test_account_signal_decays_with_age(rules, now):
    fresh = [{"signal_type": "g2_comparison", "observed_at": now.isoformat(), "value": "x"}]
    old = [{"signal_type": "g2_comparison", "observed_at": (now - timedelta(days=14)).isoformat(), "value": "x"}]
    lead = make_lead(pricing_page_visits=0, free_trial_active=False)
    a = score_lead(lead, None, fresh, rules, now)["signal_contributions"]["g2_comparison"]
    b = score_lead(lead, None, old, rules, now)["signal_contributions"]["g2_comparison"]
    assert a == pytest.approx(7.0)
    assert b == pytest.approx(3.5, abs=0.01)


def test_stale_future_undated_and_unknown_signals_ignored(rules, now):
    lead = make_lead(pricing_page_visits=0, free_trial_active=False)
    signals = [
        {"signal_type": "g2_comparison", "observed_at": (now - timedelta(days=60)).isoformat()},
        {"signal_type": "g2_comparison", "observed_at": (now + timedelta(days=1)).isoformat()},
        {"signal_type": "g2_comparison", "observed_at": ""},
        {"signal_type": "not_a_signal", "observed_at": now.isoformat()},
    ]
    s = score_lead(lead, None, signals, rules, now)
    assert s["intent_score"] == 0 and s["signals_present"] == []


@pytest.mark.parametrize(
    ("total_fields", "expected"),
    [
        ({}, "HOT"),
        ({"demo_requested": False, "pricing_page_visits": 0, "free_trial_active": False, "pageviews_30d": 0,
          "content_downloads": 0, "webinar_attended": False, "job_title": "analyst", "signup_source": "webinar"},
         "NURTURE"),
    ],
)
def test_tier_assignment(rules, now, total_fields, expected):
    s = score_lead(make_lead(**total_fields), None, [], rules, now)
    assert s["tier"] == expected


def test_tier_boundaries_use_configured_thresholds(rules, now):
    # Warm band: total between 45 and 69 with ICP > 0.
    lead = make_lead(demo_requested=False, pricing_page_visits=0, free_trial_active=False, pageviews_30d=0,
                     content_downloads=1, webinar_attended=False, signup_source="webinar")
    s = score_lead(lead, None, [], rules, now)
    assert s["total_score"] == 4 + 40 + 3
    assert s["tier"] == "WARM"


def test_snapshot_records_rules_version(rules, now):
    s = score_lead(make_lead(), None, [], rules, now)
    assert s["rules_version"] == rules["version"]
    assert s["scored_at"] == now.isoformat()

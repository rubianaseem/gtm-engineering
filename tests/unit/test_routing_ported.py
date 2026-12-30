"""Routing tests ported from inbound-lead-router (owner kept, OOO fallback, round robin, capacity)
and signal-to-action-router assignment ledger (territory skips OOO and full, catch-all review)."""

import csv
from pathlib import Path

import pytest

from gtm_engineering.routing import route_leads
from gtm_engineering.routing.router import _region_for_country, _segment_for_employees

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def reps():
    with (ROOT / "seeds" / "reps.csv").open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def item(lead_id, tier="HOT", country="GB", employees=200, owner_id="", account=None, parent=None):
    return {
        "lead": {"lead_id": lead_id, "email": f"{lead_id}@x.example", "company": "X", "country": country,
                 "employee_count": employees, "owner_id": owner_id},
        "identity": {"account_id": (account or {}).get("account_id", ""), "account": account, "parent_account": parent},
        "score": {"tier": tier, "total_score": 75 if tier == "HOT" else 50 if tier == "WARM" else 20},
    }


def rep(rep_id, region="EMEA", segment="MID_MARKET", ooo=False, cap=25, active=0):
    return {"rep_id": rep_id, "name": rep_id.upper(), "email": f"{rep_id}@x.example", "region": region,
            "segment": segment, "out_of_office": str(ooo).lower(), "capacity_max": str(cap), "active_leads": str(active)}


def test_segment_and_region_mapping(rules):
    assert _segment_for_employees(500, 500, 50) == "ENTERPRISE"
    assert _segment_for_employees(50, 500, 50) == "MID_MARKET"
    assert _segment_for_employees(10, 500, 50) == "SMB"
    rmap = rules["routing"]["country_to_region"]
    assert _region_for_country("gb", rmap) == "EMEA"
    assert _region_for_country("US", rmap) == "NA"
    assert _region_for_country("JP", rmap) == "GLOBAL"
    assert _region_for_country("", rmap) == "GLOBAL"


def test_nurture_goes_to_marketing_not_a_rep(rules, reps):
    out = route_leads([item("L1", tier="NURTURE")], reps, rules)
    assert out[0]["assigned_rep_name"] == "MARKETING_NURTURE"
    assert out[0]["assigned_rep_id"] == ""


def test_existing_contact_owner_kept_when_available(rules, reps):
    out = route_leads([item("L1", owner_id="REP-03")], reps, rules)
    assert out[0]["assigned_rep_id"] == "REP-03"
    assert "Existing contact owner" in out[0]["route_reason"]


def test_ooo_owner_falls_back_to_pool(rules, reps):
    acct = {"account_id": "A", "owner_id": "REP-02"}  # REP-02 is OOO in seeds
    out = route_leads([item("L1", employees=900, account=acct)], reps, rules)
    assert out[0]["assigned_rep_id"] == "REP-01"
    assert "Round robin" in out[0]["route_reason"]


def test_account_owner_beats_round_robin(rules, reps):
    acct = {"account_id": "A", "owner_id": "REP-06", "company_name": "Acct"}
    out = route_leads([item("L1", country="US", employees=900, account=acct)], reps, rules)
    assert out[0]["assigned_rep_id"] == "REP-06"
    assert "account owner" in out[0]["route_reason"]


def test_parent_account_owner_keeps_family_together(rules, reps):
    acct = {"account_id": "ACC-101", "owner_id": ""}
    parent = {"account_id": "ACC-100", "owner_id": "REP-01", "company_name": "Northbridge Group"}
    out = route_leads([item("L1", employees=280, account=acct, parent=parent)], reps, rules)
    assert out[0]["assigned_rep_id"] == "REP-01"
    assert "Parent account owner" in out[0]["route_reason"]


def test_contact_owner_beats_account_owner(rules):
    reps = [rep("r1"), rep("r2")]
    acct = {"account_id": "A", "owner_id": "r2"}
    out = route_leads([item("L1", owner_id="r1", account=acct)], reps, rules)
    assert out[0]["assigned_rep_id"] == "r1"


def test_round_robin_rotates_and_skips_full_reps(rules):
    reps = [rep("r1", active=5), rep("r2", active=5), rep("r3", active=25, cap=25)]
    out = route_leads([item(f"L{i}") for i in range(4)], reps, rules)
    assigned = [o["assigned_rep_id"] for o in out]
    assert "r3" not in assigned
    # Least-loaded available rep wins; the full rep r3 is never chosen.
    assert assigned == ["r1", "r1", "r2", "r1"]


def test_regional_fallback_when_segment_pool_unavailable(rules):
    reps = [rep("r1", segment="ENTERPRISE", ooo=True), rep("r2", segment="MID_MARKET")]
    out = route_leads([item("L1", employees=900)], reps, rules)
    assert out[0]["assigned_rep_id"] == "r2"
    assert "Fallback to EMEA pool" in out[0]["route_reason"]


def test_global_fallback_when_region_unavailable(rules):
    reps = [rep("r1", region="EMEA", ooo=True), rep("r2", region="NA")]
    out = route_leads([item("L1")], reps, rules)
    assert out[0]["assigned_rep_id"] == "r2"
    assert "Global fallback" in out[0]["route_reason"]


def test_catch_all_review_when_nobody_available(rules):
    reps = [rep("r1", ooo=True), rep("r2", active=25, cap=25)]
    out = route_leads([item("L1")], reps, rules)
    assert out[0]["assigned_rep_name"] == "UNASSIGNED_REVIEW"
    assert out[0]["assigned_rep_id"] == ""


def test_capacity_is_consumed_within_a_batch(rules):
    reps = [rep("r1", cap=2, active=1), rep("r2", ooo=True)]
    out = route_leads([item("L1"), item("L2")], reps, rules)
    assert out[0]["assigned_rep_id"] == "r1"
    assert out[1]["assigned_rep_name"] == "UNASSIGNED_REVIEW"


def test_routing_is_deterministic(rules, reps):
    items = [item(f"L{i}", country=c) for i, c in enumerate(["GB", "US", "DE", "CA", "JP"])]
    assert route_leads(items, reps, rules) == route_leads(items, reps, rules)

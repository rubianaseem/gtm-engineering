"""Unit tests for intake normalisation, junk filtering, dedupe, and identity resolution."""

from pathlib import Path

from gtm_engineering.config import load_yaml
from gtm_engineering.identity import AccountResolver, norm_host, registrable_domain
from gtm_engineering.intake import dedupe_in_batch, flag_junk, normalise_lead, run_intake

RULES = load_yaml(Path(__file__).resolve().parents[2] / "config" / "rules.yaml")


def test_normalise_country_aliases():
    lead = normalise_lead({"email": "a@acme.example", "country": "United Kingdom"}, RULES)
    assert lead["country"] == "GB"
    lead_us = normalise_lead({"email": "b@acme.example", "country": "usa"}, RULES)
    assert lead_us["country"] == "US"


def test_flag_junk_catches_disposable_tokens_and_placeholder_phone():
    lead = normalise_lead(
        {
            "email": "bot@mailinator.com",
            "first_name": "Test",
            "last_name": "User",
            "company": "asdf",
            "phone": "0000000000",
        },
        RULES,
    )
    reasons = flag_junk(lead, RULES)
    assert any("junk_domain" in r for r in reasons)
    assert any("junk_tokens" in r for r in reasons)
    assert "placeholder_phone" in reasons


def test_dedupe_in_batch_fills_gaps_and_preserves_opt_out():
    l1 = normalise_lead({"email": "sam@acme.example", "form_id": "f1", "phone": ""}, RULES)
    l2 = normalise_lead(
        {"email": "sam@acme.example", "form_id": "f2", "phone": "+441234", "email_opt_out": "true"},
        RULES,
    )
    kept, dupes = dedupe_in_batch([l1, l2])
    assert len(kept) == 1
    assert len(dupes) == 1
    assert kept[0]["phone"] == "+441234"
    assert kept[0]["email_opt_out"] is True
    assert kept[0]["also_submitted"] == ["f2"]


def test_run_intake_splits_kept_dupes_and_quarantined():
    res = run_intake(
        [
            {"email": "real@northbridge.example", "form_id": "f1"},
            {"email": "real@northbridge.example", "form_id": "f2"},
            {"email": "bad-email", "form_id": "f1"},
        ],
        RULES,
    )
    assert len(res["leads"]) == 1
    assert len(res["duplicates"]) == 1
    assert len(res["quarantined"]) == 1


def test_identity_resolution_precedence_and_parent():
    accounts = [
        {"account_id": "A1", "company_name": "Parent Co", "domain": "parent.example", "domain_aliases": "parent-hq.example", "parent_account_id": ""},
        {"account_id": "A2", "company_name": "Child Co", "domain": "child.example", "domain_aliases": "", "parent_account_id": "A1"},
    ]
    resolver = AccountResolver(accounts)

    assert resolver.resolve({"account_id": "A2", "email": "x@gmail.com"})["match_method"] == "crm_id"
    child = resolver.resolve({"email": "u@child.example"})
    assert child["matched"] is True
    assert child["parent_account_id"] == "A1"

    alias = resolver.resolve({"email": "u@parent-hq.example"})
    assert alias["match_method"] == "alias"
    assert alias["account_id"] == "A1"

    sub = resolver.resolve({"email": "u@app.parent.example"})
    assert sub["match_method"] == "subdomain"
    assert sub["account_id"] == "A1"

    personal = resolver.resolve({"email": "u@gmail.com"})
    assert personal["matched"] is False
    assert personal["match_method"] == "unresolved:personal_email"

    unknown = resolver.resolve({"email": "u@unknown-firm.example"})
    assert unknown["matched"] is False
    assert unknown["match_method"] == "unresolved:unknown_domain"


def test_norm_host_and_registrable_domain():
    assert norm_host("https://www.App.Example.co.uk/pricing") == "app.example.co.uk"
    assert registrable_domain("app.example.co.uk") == "example.co.uk"

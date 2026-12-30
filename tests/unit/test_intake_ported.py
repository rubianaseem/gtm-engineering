"""Intake tests ported from inbound-lead-router-n8n-to-python and enrolment duplicate-merge tests."""

from gtm_engineering.intake import (
    dedupe_in_batch,
    flag_junk,
    normalise_lead,
    run_intake,
    submission_key,
)
from gtm_engineering.intake.pipeline import normalise_country


def test_normalise_cleans_case_and_country(rules):
    lead = normalise_lead({"Email": " PRIYA@Acme.IO ", "First Name": "priya", "Country": "UK"}, rules)
    assert lead["email"] == "priya@acme.io" and lead["domain"] == "acme.io"
    assert lead["first_name"] == "Priya"
    assert lead["country"] == "GB"  # alias wins over the 2-letter shortcut


def test_country_aliases_two_letter_and_unknown(rules):
    aliases = rules["intake"]["country_aliases"]
    assert normalise_country("Deutschland", aliases) == ""
    assert normalise_country("de", aliases) == "DE"
    assert normalise_country("Atlantis", aliases) == ""
    assert normalise_country("", aliases) == ""


def test_numeric_and_boolean_fields_are_coerced(rules):
    lead = normalise_lead(
        {"email": "a@acme.example", "employee_count": "1200", "pageviews_30d": "bad", "demo_requested": "YES",
         "webinar_attended": "0", "phone": "+44 (20) 7946-0101"},
        rules,
    )
    assert lead["employee_count"] == 1200
    assert lead["pageviews_30d"] == 0
    assert lead["demo_requested"] is True and lead["webinar_attended"] is False
    assert lead["phone"] == "+442079460101"


def test_junk_flags_test_entries_but_not_real_leads(rules):
    junk = normalise_lead({"email": "bot@mailinator.com", "first_name": "Test", "company": "asdf"}, rules)
    assert flag_junk(junk, rules)
    real = normalise_lead(
        {"email": "a.b@acme.example", "first_name": "Ann", "last_name": "Bee", "company": "Acme", "job_title": "Director"},
        rules,
    )
    assert flag_junk(real, rules) == []


def test_invalid_email_and_placeholder_phone_are_junk(rules):
    bad = normalise_lead({"email": "not-an-email"}, rules)
    assert "invalid_email" in flag_junk(bad, rules)
    phone = normalise_lead({"email": "ok@acme.example", "phone": "0000000"}, rules)
    assert "placeholder_phone" in flag_junk(phone, rules)


def test_junk_token_matches_whole_words_only(rules):
    lead = normalise_lead({"email": "t@acme.example", "company": "Testimony Labs"}, rules)
    assert flag_junk(lead, rules) == []


def test_dedupe_keeps_first_and_fills_gaps(rules):
    first = normalise_lead({"email": "x@acme.example", "phone": "", "form_id": "demo"}, rules)
    second = normalise_lead(
        {"email": "X@ACME.example", "phone": "+1 555", "form_id": "content_download", "company": "Acme"}, rules
    )
    kept, dupes = dedupe_in_batch([first, second])
    assert len(kept) == 1 and len(dupes) == 1
    assert kept[0]["phone"] == "+1555" and kept[0]["company"] == "Acme"
    assert kept[0]["also_submitted"] == ["content_download"]
    assert dupes[0]["duplicate_of"] == "x@acme.example"


def test_duplicate_rows_merge_most_restrictive_consent(rules):
    a = normalise_lead({"email": "a@x.example", "email_opt_out": "false"}, rules)
    b = normalise_lead({"email": "a@x.example", "email_opt_out": "TRUE", "hard_bounced": "yes"}, rules)
    kept, _ = dedupe_in_batch([a, b])
    assert kept[0]["email_opt_out"] is True
    assert kept[0]["hard_bounced"] is True


def test_submission_key_is_stable_and_changes_with_form(rules):
    a = normalise_lead({"email": "a@x.example", "form_id": "f1", "submitted_at": "t1"}, rules)
    b = normalise_lead({"email": "a@x.example", "form_id": "f1", "submitted_at": "t1"}, rules)
    c = normalise_lead({"email": "a@x.example", "form_id": "f2", "submitted_at": "t1"}, rules)
    assert submission_key(a) == submission_key(b) == a["submission_key"]
    assert submission_key(a) != submission_key(c)
    assert len(a["submission_key"]) == 16


def test_run_intake_quarantines_before_dedupe(rules):
    res = run_intake(
        [
            {"email": "junk@mailinator.com"},
            {"email": "junk@mailinator.com"},
            {"email": "real@acme.example"},
        ],
        rules,
    )
    assert len(res["quarantined"]) == 2
    assert len(res["leads"]) == 1 and res["duplicates"] == []
    assert all(q["junk_reasons"] for q in res["quarantined"])

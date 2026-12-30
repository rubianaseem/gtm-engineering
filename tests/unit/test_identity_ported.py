"""Identity tests ported from signal-to-action-router (TestIdentity, resolver methods) and abm domain normalisation."""

import csv
from pathlib import Path

import pytest

from gtm_engineering.identity.resolver import AccountResolver, norm_host, registrable_domain

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def resolver():
    with (ROOT / "seeds" / "accounts.csv").open(encoding="utf-8") as fh:
        return AccountResolver(list(csv.DictReader(fh)))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://WWW.Calder.example./pricing?x=1", "calder.example"),
        ("Ops@App.Calder.Example", "app.calder.example"),
        ("http://calder.example:8080/x", "calder.example"),
        ("", ""),
    ],
)
def test_norm_host(raw, expected):
    assert norm_host(raw) == expected


def test_registrable_second_level():
    assert registrable_domain("eu.app.example.co.uk") == "example.co.uk"
    assert registrable_domain("app.calder.example") == "calder.example"
    assert registrable_domain("calder") == "calder"


def test_exact_domain_match(resolver):
    res = resolver.resolve({"email": "a@cedarline.example"})
    assert (res["account_id"], res["match_method"]) == ("ACC-102", "domain")
    assert resolver.resolve({"domain": "www.copperleaf.example"})["account_id"] == "ACC-104"


def test_alias_and_subdomain(resolver):
    assert resolver.resolve({"domain": "northbridge-hq.example"})["match_method"] == "alias"
    res = resolver.resolve({"email": "a@app.cedarline.example"})
    assert (res["account_id"], res["match_method"]) == ("ACC-102", "subdomain")
    res = resolver.resolve({"email": "a@eu.cedarlinehealth.example"})
    assert (res["account_id"], res["match_method"]) == ("ACC-102", "subdomain_alias")


def test_personal_and_unknown(resolver):
    assert resolver.resolve({"email": "x@gmail.com"})["match_method"] == "unresolved:personal_email"
    assert resolver.resolve({"email": "x@nowhere.example"})["match_method"] == "unresolved:unknown_domain"
    assert resolver.resolve({})["match_method"] == "unresolved:unknown_domain"


def test_crm_id_wins_over_personal_email(resolver):
    res = resolver.resolve({"account_id": "ACC-103", "email": "x@gmail.com"})
    assert (res["account_id"], res["match_method"]) == ("ACC-103", "crm_id")


def test_unknown_crm_id_falls_back_to_domain(resolver):
    res = resolver.resolve({"account_id": "ACC-999", "email": "x@cedarline.example"})
    assert (res["account_id"], res["match_method"]) == ("ACC-102", "domain")
    assert resolver.resolve({"account_id": "ACC-999"})["matched"] is False


def test_no_fuzzy_company_name_matching(resolver):
    res = resolver.resolve({"company": "Cedarline Health", "email": "x@other-domain.example"})
    assert res["matched"] is False


def test_parent_account(resolver):
    parent = resolver.parent_account("ACC-101")
    assert parent is not None and parent["account_id"] == "ACC-100"
    assert resolver.parent_account("ACC-100") is None
    assert resolver.parent_account("ACC-999") is None
    res = resolver.resolve({"email": "a@northbridge-uk.example"})
    assert res["parent_account_id"] == "ACC-100"
    assert res["parent_account"]["owner_id"] == "REP-01"


def test_account_flags_are_booleans(resolver):
    assert resolver.accounts["ACC-103"]["open_opportunity"] is True
    assert resolver.accounts["ACC-105"]["is_customer"] is True
    assert resolver.accounts["ACC-100"]["is_customer"] is False


def test_accounts_without_id_are_ignored():
    r = AccountResolver([{"account_id": "", "domain": "x.example"}, {"account_id": "A1", "domain": "y.example"}])
    assert list(r.accounts) == ["A1"]

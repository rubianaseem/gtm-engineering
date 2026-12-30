"""Integration contract tests for read-only HubSpot and Salesforce connectors on recorded fixtures."""

import json
from pathlib import Path

from gtm_engineering.connectors import (
    CSVConnector,
    HubSpotReadOnlyConnector,
    SalesforceReadOnlyConnector,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"


def test_hubspot_connector_paginates_recorded_fixtures():
    p1 = json.loads((FIXTURES / "hubspot_contacts_page1.json").read_text(encoding="utf-8"))
    p2 = json.loads((FIXTURES / "hubspot_contacts_page2.json").read_text(encoding="utf-8"))
    calls = []

    def fake_get(url, headers):
        calls.append((url, headers))
        return p2 if "after=cursor-2" in url else p1

    conn = HubSpotReadOnlyConnector(token="test-token", http_get=fake_get)
    leads = conn.list_leads()
    assert len(leads) == 2
    assert len(calls) == 2
    assert leads[0]["email"] == "elena.kovacs@northbridge-uk.example"
    assert leads[1]["company"] == "Copperleaf Analytics"


def test_salesforce_connector_parses_soql_fixture():
    sf = json.loads((FIXTURES / "salesforce_leads_page1.json").read_text(encoding="utf-8"))

    def fake_get(url, headers):
        assert "Bearer test-sf-token" == headers["Authorization"]
        return sf

    conn = SalesforceReadOnlyConnector(
        instance_url="https://example.my.salesforce.com",
        access_token="test-sf-token",
        http_get=fake_get,
    )
    leads = conn.list_leads()
    assert len(leads) == 1
    assert leads[0]["email"] == "rkim@cedarline.example"
    assert leads[0]["signup_source"] == "organic_search"


def test_connectors_without_tokens_report_stub_mode_and_never_crash():
    hs = HubSpotReadOnlyConnector(token="")
    sf = SalesforceReadOnlyConnector(instance_url="", access_token="")
    assert hs.check().ok is False
    assert hs.check().mode == "stub"
    assert sf.check().ok is False
    assert sf.check().mode == "stub"


def test_csv_connector_reads_bundled_seeds():
    conn = CSVConnector(ROOT / "seeds")
    assert conn.check().ok is True
    assert len(conn.list_leads()) == 10
    assert len(conn.list_accounts()) == 8
    assert len(conn.list_closed_deals()) == 20

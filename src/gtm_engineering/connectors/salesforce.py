"""Read-only Salesforce SOQL connector stub with nextRecordsUrl pagination.

Required env vars for live reads:
  - SF_INSTANCE_URL (e.g. https://your-org.my.salesforce.com)
  - SF_ACCESS_TOKEN

This connector uses GET /services/data/v61.0/query only and never writes to Salesforce.
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from .base import ConnectorHealth

API_VERSION = "v61.0"


class SalesforceReadOnlyConnector:
    provider = "salesforce"

    def __init__(
        self,
        instance_url: str | None = None,
        access_token: str | None = None,
        http_get: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
        max_pages: int = 10,
    ):
        self.instance_url = (
            instance_url if instance_url is not None else os.getenv("SF_INSTANCE_URL", "")
        ).strip().rstrip("/")
        self.access_token = (
            access_token if access_token is not None else os.getenv("SF_ACCESS_TOKEN", "")
        ).strip()
        self._http_get = http_get or self._default_get
        self.max_pages = max_pages

    def _default_get(self, url: str, headers: dict[str, str]) -> dict[str, Any]:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _headers(self) -> dict[str, str]:
        if not self.instance_url or not self.access_token:
            raise RuntimeError("SF_INSTANCE_URL and SF_ACCESS_TOKEN are required. See docs/connectors.md.")
        return {"Authorization": f"Bearer {self.access_token}", "Accept": "application/json"}

    def _query(self, soql: str) -> list[dict[str, Any]]:
        url = f"{self.instance_url}/services/data/{API_VERSION}/query?{urllib.parse.urlencode({'q': soql})}"
        records: list[dict[str, Any]] = []
        for _ in range(self.max_pages):
            payload = self._http_get(url, self._headers())
            records.extend(payload.get("records", []))
            next_url = payload.get("nextRecordsUrl")
            if not next_url or payload.get("done", True):
                break
            url = f"{self.instance_url}{next_url}"
        return records

    def check(self) -> ConnectorHealth:
        if not self.instance_url or not self.access_token:
            return ConnectorHealth(
                provider=self.provider,
                ok=False,
                mode="stub",
                detail="SF_INSTANCE_URL or SF_ACCESS_TOKEN is not set; read-only stub only.",
            )
        try:
            self._query("SELECT Id FROM Account LIMIT 1")
            return ConnectorHealth(
                provider=self.provider,
                ok=True,
                mode="read-only",
                detail="Salesforce SOQL read-only access verified.",
            )
        except Exception as exc:  # noqa: BLE001
            return ConnectorHealth(
                provider=self.provider,
                ok=False,
                mode="read-only",
                detail=f"Salesforce check failed: {exc}",
            )

    def list_leads(self) -> list[dict[str, Any]]:
        soql = (
            "SELECT Id, FirstName, LastName, Email, Title, Company, Country, Phone, "
            "LeadSource, OwnerId, CreatedDate FROM Lead WHERE IsConverted = false "
            "ORDER BY CreatedDate DESC LIMIT 200"
        )
        return [
            {
                "lead_id": r.get("Id", ""),
                "submitted_at": r.get("CreatedDate", ""),
                "form_id": "salesforce_lead",
                "first_name": r.get("FirstName", ""),
                "last_name": r.get("LastName", ""),
                "email": r.get("Email", ""),
                "job_title": r.get("Title", ""),
                "company": r.get("Company", ""),
                "country": r.get("Country", ""),
                "phone": r.get("Phone", ""),
                "signup_source": r.get("LeadSource", "unknown"),
                "owner_id": r.get("OwnerId", ""),
            }
            for r in self._query(soql)
        ]

    def list_accounts(self) -> list[dict[str, Any]]:
        soql = (
            "SELECT Id, Name, Website, ParentId, Industry, NumberOfEmployees, "
            "AnnualRevenue, OwnerId, BillingCountry FROM Account LIMIT 500"
        )
        return [
            {
                "account_id": r.get("Id", ""),
                "company_name": r.get("Name", ""),
                "domain": r.get("Website", ""),
                "domain_aliases": "",
                "parent_account_id": r.get("ParentId", "") or "",
                "industry": r.get("Industry", ""),
                "employee_count": str(r.get("NumberOfEmployees") or 0),
                "annual_revenue_usd": str(r.get("AnnualRevenue") or 0),
                "owner_id": r.get("OwnerId", ""),
                "country": r.get("BillingCountry", ""),
                "open_opportunity": "false",
                "is_customer": "false",
            }
            for r in self._query(soql)
        ]

    def list_reps(self) -> list[dict[str, Any]]:
        return []

    def list_signals(self) -> list[dict[str, Any]]:
        return []

    def list_meetings(self) -> list[dict[str, Any]]:
        return []

    def list_closed_deals(self) -> list[dict[str, Any]]:
        soql = (
            "SELECT Id, Name, AccountId, IsWon, CloseDate, Amount "
            "FROM Opportunity WHERE IsClosed = true ORDER BY CloseDate DESC LIMIT 500"
        )
        return [
            {
                "deal_id": r.get("Id", ""),
                "account_id": r.get("AccountId", ""),
                "company_name": r.get("Name", ""),
                "outcome": "won" if r.get("IsWon") else "lost",
                "closed_at": r.get("CloseDate", ""),
                "amount_usd": str(r.get("Amount") or 0),
                "loss_reason": "",
            }
            for r in self._query(soql)
        ]

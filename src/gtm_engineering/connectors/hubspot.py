"""Read-only HubSpot CRM v3 connector stub with pagination and retry contract.

Required env var for live reads: HUBSPOT_ACCESS_TOKEN
Required read-only scopes:
  - crm.objects.contacts.read
  - crm.objects.companies.read
  - crm.objects.deals.read
  - crm.objects.owners.read

This connector never writes to HubSpot.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from .base import ConnectorHealth

HUBSPOT_BASE = "https://api.hubapi.com"


class HubSpotReadOnlyConnector:
    provider = "hubspot"

    def __init__(
        self,
        token: str | None = None,
        field_map: dict[str, Any] | None = None,
        http_get: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
        max_pages: int = 10,
    ):
        self.token = (token if token is not None else os.getenv("HUBSPOT_ACCESS_TOKEN", "")).strip()
        self.field_map = field_map or {}
        self._http_get = http_get or self._default_get
        self.max_pages = max_pages

    def _default_get(self, url: str, headers: dict[str, str]) -> dict[str, Any]:
        req = urllib.request.Request(url, headers=headers, method="GET")
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code == 429 and attempt < 2:
                    retry_after = float(exc.headers.get("Retry-After", "1"))
                    time.sleep(min(retry_after, 5.0))
                    continue
                raise
        return {}

    def _headers(self) -> dict[str, str]:
        if not self.token:
            raise RuntimeError("HUBSPOT_ACCESS_TOKEN is not set. See docs/connectors.md.")
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}

    def _paginate(self, path: str, params: dict[str, str]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        after: str | None = None
        for _ in range(self.max_pages):
            q = dict(params)
            if after:
                q["after"] = after
            url = f"{HUBSPOT_BASE}{path}?{urllib.parse.urlencode(q)}"
            payload = self._http_get(url, self._headers())
            rows.extend(payload.get("results", []))
            after = (payload.get("paging") or {}).get("next", {}).get("after")
            if not after:
                break
        return rows

    def check(self) -> ConnectorHealth:
        if not self.token:
            return ConnectorHealth(
                provider=self.provider,
                ok=False,
                mode="stub",
                detail="HUBSPOT_ACCESS_TOKEN is not set; read-only stub only.",
            )
        try:
            self._http_get(f"{HUBSPOT_BASE}/crm/v3/objects/contacts?limit=1", self._headers())
            return ConnectorHealth(
                provider=self.provider,
                ok=True,
                mode="read-only",
                detail="HubSpot read-only contact scope verified.",
            )
        except Exception as exc:  # noqa: BLE001
            return ConnectorHealth(
                provider=self.provider,
                ok=False,
                mode="read-only",
                detail=f"HubSpot check failed: {exc}",
            )

    def list_leads(self) -> list[dict[str, Any]]:
        props = [
            "email",
            "firstname",
            "lastname",
            "jobtitle",
            "company",
            "country",
            "phone",
            "hs_analytics_source",
            "hs_analytics_num_page_views",
            "num_conversion_events",
            "hubspot_owner_id",
        ]
        raw = self._paginate("/crm/v3/objects/contacts", {"limit": "100", "properties": ",".join(props)})
        out: list[dict[str, Any]] = []
        for r in raw:
            p = r.get("properties", {})
            out.append(
                {
                    "lead_id": r.get("id", ""),
                    "submitted_at": p.get("createdate", ""),
                    "form_id": "hubspot_contact",
                    "first_name": p.get("firstname", ""),
                    "last_name": p.get("lastname", ""),
                    "email": p.get("email", ""),
                    "job_title": p.get("jobtitle", ""),
                    "company": p.get("company", ""),
                    "country": p.get("country", ""),
                    "phone": p.get("phone", ""),
                    "signup_source": p.get("hs_analytics_source", "unknown"),
                    "pageviews_30d": p.get("hs_analytics_num_page_views", "0"),
                    "content_downloads": p.get("num_conversion_events", "0"),
                    "owner_id": p.get("hubspot_owner_id", ""),
                }
            )
        return out

    def list_accounts(self) -> list[dict[str, Any]]:
        props = ["name", "domain", "industry", "numberofemployees", "annualrevenue", "hubspot_owner_id", "country"]
        raw = self._paginate("/crm/v3/objects/companies", {"limit": "100", "properties": ",".join(props)})
        return [
            {
                "account_id": r.get("id", ""),
                "company_name": r.get("properties", {}).get("name", ""),
                "domain": r.get("properties", {}).get("domain", ""),
                "domain_aliases": "",
                "parent_account_id": "",
                "industry": r.get("properties", {}).get("industry", ""),
                "employee_count": r.get("properties", {}).get("numberofemployees", "0"),
                "annual_revenue_usd": r.get("properties", {}).get("annualrevenue", "0"),
                "owner_id": r.get("properties", {}).get("hubspot_owner_id", ""),
                "country": r.get("properties", {}).get("country", ""),
                "open_opportunity": "false",
                "is_customer": "false",
            }
            for r in raw
        ]

    def list_reps(self) -> list[dict[str, Any]]:
        raw = self._paginate("/crm/v3/owners", {"limit": "100"})
        return [
            {
                "rep_id": r.get("id", ""),
                "name": f"{r.get('firstName', '')} {r.get('lastName', '')}".strip(),
                "email": r.get("email", ""),
                "region": "GLOBAL",
                "segment": "MID_MARKET",
                "out_of_office": "false",
                "capacity_max": "25",
                "active_leads": "0",
            }
            for r in raw
        ]

    def list_signals(self) -> list[dict[str, Any]]:
        return []

    def list_meetings(self) -> list[dict[str, Any]]:
        return []

    def list_closed_deals(self) -> list[dict[str, Any]]:
        props = ["dealname", "dealstage", "amount", "closedate", "closed_lost_reason"]
        raw = self._paginate("/crm/v3/objects/deals", {"limit": "100", "properties": ",".join(props)})
        out: list[dict[str, Any]] = []
        for r in raw:
            p = r.get("properties", {})
            stage = (p.get("dealstage") or "").lower()
            if stage not in ("closedwon", "closedlost"):
                continue
            out.append(
                {
                    "deal_id": r.get("id", ""),
                    "company_name": p.get("dealname", ""),
                    "outcome": "won" if stage == "closedwon" else "lost",
                    "closed_at": (p.get("closedate") or "")[:10],
                    "amount_usd": p.get("amount", "0"),
                    "loss_reason": p.get("closed_lost_reason", ""),
                }
            )
        return out

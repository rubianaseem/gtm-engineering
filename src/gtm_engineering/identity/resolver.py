"""Deterministic identity resolution: lead or signal -> CRM account, or -> human review.

Resolution order (first match wins, method recorded):
  1. Explicit CRM account_id, if present in accounts        -> crm_id
  2. Business email domain or company domain, exact host    -> domain
  3. Exact match on an account's domain_aliases list        -> alias
  4. Registrable domain of a subdomain (app.acme.io -> acme.io) -> subdomain / subdomain_alias
  5. Personal email domain with no account_id               -> unresolved:personal_email
  6. Anything else                                          -> unresolved:unknown_domain

No fuzzy name matching: a wrong account link is worse than a review item.
Parent/child account hierarchy is resolved from parent_account_id.

Ported from signal-to-action-router (rsr/identity.py).
"""

from __future__ import annotations

import re
from typing import Any

PERSONAL_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "yahoo.co.uk",
    "hotmail.com",
    "hotmail.co.uk",
    "outlook.com",
    "live.com",
    "icloud.com",
    "me.com",
    "aol.com",
    "proton.me",
    "protonmail.com",
    "gmx.de",
    "web.de",
    "mail.com",
}

SECOND_LEVEL_TLDS = {
    "co.uk",
    "org.uk",
    "ac.uk",
    "com.au",
    "co.nz",
    "co.jp",
    "com.br",
    "co.in",
    "co.za",
    "com.sg",
}


def norm_host(value: str) -> str:
    s = (value or "").strip().lower()
    s = re.sub(r"^[a-z][a-z0-9+.-]*://", "", s)
    s = s.split("@")[-1]
    s = re.split(r"[/?#]", s, maxsplit=1)[0]
    s = s.split(":")[0].strip().strip(".")
    s = s.removeprefix("www.")
    return s


def registrable_domain(host: str) -> str:
    parts = [p for p in host.split(".") if p]
    if len(parts) >= 3 and ".".join(parts[-2:]) in SECOND_LEVEL_TLDS:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


class AccountResolver:
    def __init__(self, accounts: list[dict[str, Any]]):
        self.accounts: dict[str, dict[str, Any]] = {}
        self.by_domain: dict[str, str] = {}
        self.by_alias: dict[str, str] = {}
        for raw in accounts:
            a = dict(raw)
            aid = (a.get("account_id") or "").strip()
            if not aid:
                continue
            aliases = [norm_host(x) for x in str(a.get("domain_aliases") or "").split(";") if x.strip()]
            a["aliases"] = aliases
            a["open_opportunity"] = str(a.get("open_opportunity", "")).lower() == "true"
            a["is_customer"] = str(a.get("is_customer", "")).lower() == "true"
            self.accounts[aid] = a
            if a.get("domain"):
                self.by_domain[norm_host(a["domain"])] = aid
            for al in aliases:
                self.by_alias[al] = aid

    def _lookup_host(self, host: str) -> tuple[str | None, str | None]:
        if not host:
            return None, None
        if host in self.by_domain:
            return self.by_domain[host], "domain"
        if host in self.by_alias:
            return self.by_alias[host], "alias"
        reg = registrable_domain(host)
        if reg != host:
            if reg in self.by_domain:
                return self.by_domain[reg], "subdomain"
            if reg in self.by_alias:
                return self.by_alias[reg], "subdomain_alias"
        return None, None

    def parent_account(self, account_id: str) -> dict[str, Any] | None:
        acct = self.accounts.get(account_id)
        if not acct:
            return None
        pid = (acct.get("parent_account_id") or "").strip()
        return self.accounts.get(pid) if pid else None

    def resolve(self, record: dict[str, Any]) -> dict[str, Any]:
        """Match a lead or signal to an account. Never guesses by company name."""
        aid = str(record.get("account_id") or "").strip()
        if aid and aid in self.accounts:
            acct = self.accounts[aid]
            return self._matched(acct, "crm_id")

        email = str(record.get("email") or "").strip()
        host = norm_host(email) if "@" in email else ""
        dom = norm_host(str(record.get("domain") or ""))

        if host and host in PERSONAL_DOMAINS:
            return {
                "matched": False,
                "account_id": "",
                "parent_account_id": "",
                "match_method": "unresolved:personal_email",
                "account": None,
            }

        for candidate in (host, dom):
            if candidate and candidate not in PERSONAL_DOMAINS:
                found_id, method = self._lookup_host(candidate)
                if found_id:
                    return self._matched(self.accounts[found_id], method or "domain")

        return {
            "matched": False,
            "account_id": "",
            "parent_account_id": "",
            "match_method": "unresolved:unknown_domain",
            "account": None,
        }

    def _matched(self, acct: dict[str, Any], method: str) -> dict[str, Any]:
        parent = self.parent_account(acct["account_id"])
        return {
            "matched": True,
            "account_id": acct["account_id"],
            "parent_account_id": parent["account_id"] if parent else "",
            "match_method": method,
            "account": acct,
            "parent_account": parent,
        }

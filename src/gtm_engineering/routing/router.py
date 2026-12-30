"""Deterministic lead routing with account-family ownership, OOO, and capacity fallback.

Routing precedence:
  1. Existing contact owner (if active and not out of office)
  2. Existing account owner, or parent account owner (keeps company families with one rep)
  3. Region + segment pool round-robin, skipping OOO reps and reps at capacity
  4. Regional fallback pool -> global fallback pool -> UNASSIGNED_QUEUE for manual review

Ported from inbound-lead-router-n8n-to-python and signal-to-action-router (sal/).
"""

from __future__ import annotations

from typing import Any


def _to_bool(val: Any) -> bool:
    return str(val or "").strip().lower() in ("true", "1", "yes", "y")


def _to_int(val: Any) -> int:
    try:
        return int(str(val or "0").strip())
    except ValueError:
        return 0


def _region_for_country(country: str, region_map: dict[str, str]) -> str:
    return region_map.get((country or "").upper(), "GLOBAL")


def _segment_for_employees(employees: int, enterprise_min: int, mid_min: int) -> str:
    if employees >= enterprise_min:
        return "ENTERPRISE"
    if employees >= mid_min:
        return "MID_MARKET"
    return "SMB"


def route_leads(
    scored_leads: list[dict[str, Any]],
    reps: list[dict[str, Any]],
    rules: dict[str, Any],
) -> list[dict[str, Any]]:
    """Assign each scored lead to a rep (or review queue) with a plain-English rationale."""
    rcfg = rules.get("routing", {})
    region_map = rcfg.get("country_to_region", {})
    ent_min = int(rcfg.get("enterprise_min_employees", 500))
    mid_min = int(rcfg.get("mid_market_min_employees", 50))

    rep_by_id: dict[str, dict[str, Any]] = {}
    loads: dict[str, int] = {}
    for raw in reps:
        r = {
            "rep_id": raw["rep_id"],
            "name": raw["name"],
            "email": raw["email"],
            "region": (raw.get("region") or "GLOBAL").upper(),
            "segment": (raw.get("segment") or "MID_MARKET").upper(),
            "out_of_office": _to_bool(raw.get("out_of_office")),
            "capacity_max": _to_int(raw.get("capacity_max") or 25),
            "active_leads": _to_int(raw.get("active_leads") or 0),
        }
        rep_by_id[r["rep_id"]] = r
        loads[r["rep_id"]] = r["active_leads"]

    rr_cursor: dict[tuple[str, str], int] = {}
    assignments: list[dict[str, Any]] = []

    def is_available(rep_id: str) -> bool:
        rep = rep_by_id.get(rep_id)
        if not rep:
            return False
        return (not rep["out_of_office"]) and loads[rep_id] < rep["capacity_max"]

    def pick_from_pool(key: tuple[str, str], candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
        avail = [r for r in candidates if is_available(r["rep_id"])]
        if not avail:
            return None
        avail.sort(key=lambda r: (loads[r["rep_id"]], r["rep_id"]))
        idx = rr_cursor.get(key, 0) % len(avail)
        rr_cursor[key] = idx + 1
        return avail[idx]

    all_reps = list(rep_by_id.values())

    for item in scored_leads:
        lead = item["lead"]
        ident = item["identity"]
        score = item["score"]

        if score["tier"] == "NURTURE":
            assignments.append(
                {
                    "lead_id": lead["lead_id"],
                    "email": lead["email"],
                    "company": lead["company"],
                    "account_id": ident["account_id"],
                    "tier": score["tier"],
                    "total_score": score["total_score"],
                    "assigned_rep_id": "",
                    "assigned_rep_name": "MARKETING_NURTURE",
                    "route_reason": "Score below sales threshold; routed to marketing nurture.",
                }
            )
            continue

        acct = ident.get("account") or {}
        parent = ident.get("parent_account") or {}
        employees = int(lead.get("employee_count") or acct.get("employee_count") or 0)
        country = lead.get("country") or acct.get("country") or ""
        region = _region_for_country(country, region_map)
        segment = _segment_for_employees(employees, ent_min, mid_min)

        chosen: dict[str, Any] | None = None
        reason = ""

        # 1. Existing contact owner
        if lead.get("owner_id") and is_available(lead["owner_id"]):
            chosen = rep_by_id[lead["owner_id"]]
            reason = f"Existing contact owner ({chosen['name']})."
        # 2. Account owner or parent-account owner (prevents split company families)
        elif acct.get("owner_id") and is_available(acct["owner_id"]):
            chosen = rep_by_id[acct["owner_id"]]
            reason = f"Existing account owner for {acct.get('company_name', ident['account_id'])}."
        elif parent.get("owner_id") and is_available(parent["owner_id"]):
            chosen = rep_by_id[parent["owner_id"]]
            reason = f"Parent account owner ({parent.get('company_name', parent.get('account_id'))}) to keep family together."
        else:
            # 3. Territory + segment round robin
            pool = [r for r in all_reps if r["region"] == region and r["segment"] == segment]
            chosen = pick_from_pool((region, segment), pool)
            if chosen:
                reason = f"Round robin in {region}/{segment} pool."
            else:
                # 4. Regional fallback
                reg_pool = [r for r in all_reps if r["region"] == region]
                chosen = pick_from_pool((region, "ANY"), reg_pool)
                if chosen:
                    reason = f"Fallback to {region} pool (exact {segment} pool OOO or at capacity)."
                else:
                    # 5. Global fallback
                    chosen = pick_from_pool(("GLOBAL", "ANY"), all_reps)
                    if chosen:
                        reason = f"Global fallback ({region} pool unavailable)."

        if chosen:
            loads[chosen["rep_id"]] += 1
            assignments.append(
                {
                    "lead_id": lead["lead_id"],
                    "email": lead["email"],
                    "company": lead["company"] or acct.get("company_name", ""),
                    "account_id": ident["account_id"],
                    "tier": score["tier"],
                    "total_score": score["total_score"],
                    "assigned_rep_id": chosen["rep_id"],
                    "assigned_rep_name": chosen["name"],
                    "route_reason": reason,
                }
            )
        else:
            assignments.append(
                {
                    "lead_id": lead["lead_id"],
                    "email": lead["email"],
                    "company": lead["company"],
                    "account_id": ident["account_id"],
                    "tier": score["tier"],
                    "total_score": score["total_score"],
                    "assigned_rep_id": "",
                    "assigned_rep_name": "UNASSIGNED_REVIEW",
                    "route_reason": "All matching reps are OOO or at capacity; hold for manual review.",
                }
            )

    return assignments

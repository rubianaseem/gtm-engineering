"""Evidence pack builder and prompt-injection screening for grounded follow-up drafts.

Every usable signal gets an ID (E1, E2, ...) with its value and age. Stale, undated,
future-dated, or instruction-like signals are excluded before drafting.

Ported from abm-personalisation-agent (abm/evidence.py & abm/untrusted.py).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

INJECTION_PATTERNS = [
    re.compile(r"ignore (all )?(previous|prior) instructions", re.IGNORECASE),
    re.compile(r"system prompt", re.IGNORECASE),
    re.compile(r"you are now ", re.IGNORECASE),
    re.compile(r"disregard (all )?rules", re.IGNORECASE),
    re.compile(r"offer a \d+% discount", re.IGNORECASE),
]


def _parse_iso(ts: str) -> datetime | None:
    s = (ts or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def screen_untrusted(text: str) -> dict[str, Any]:
    """Screen free text from external signals for prompt-injection markers."""
    s = (text or "").strip()
    hits = [p.pattern for p in INJECTION_PATTERNS if p.search(s)]
    return {"status": "quarantined" if hits else "clean", "hits": hits}


def build_evidence_pack(
    account_id: str,
    signals: list[dict[str, Any]],
    rules: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    fcfg = rules.get("followup", {})
    max_age = int(fcfg.get("evidence_max_age_days", 45))
    usable: list[tuple[datetime, dict[str, Any]]] = []
    excluded: list[dict[str, Any]] = []
    quarantined_texts: list[str] = []

    for s in signals:
        val = (s.get("value") or "").strip()
        stype = (s.get("signal_type") or "").strip().lower()
        obs = _parse_iso(str(s.get("observed_at") or ""))
        if not val or not stype:
            excluded.append({"signal_id": s.get("signal_id", ""), "reason": "EMPTY"})
            continue
        scr = screen_untrusted(val)
        if scr["status"] == "quarantined":
            excluded.append({"signal_id": s.get("signal_id", ""), "reason": "QUARANTINED_INJECTION"})
            quarantined_texts.append(val)
            continue
        if obs is None:
            excluded.append({"signal_id": s.get("signal_id", ""), "reason": "UNDATED"})
            continue
        if obs > now:
            excluded.append({"signal_id": s.get("signal_id", ""), "reason": "FUTURE_DATED"})
            continue
        age_days = (now - obs).days
        if age_days > max_age:
            excluded.append({"signal_id": s.get("signal_id", ""), "reason": "STALE"})
            continue
        usable.append((obs, s))

    usable.sort(key=lambda pair: (-pair[0].timestamp(), str(pair[1].get("signal_id", ""))))
    items = [
        {
            "id": f"E{idx}",
            "signal_id": s.get("signal_id", ""),
            "signal_type": (s.get("signal_type") or "").strip().lower(),
            "value": (s.get("value") or "").strip()[:160],
            "observed_at": obs.isoformat(),
            "age_days": (now - obs).days,
        }
        for idx, (obs, s) in enumerate(usable, 1)
    ]
    return {
        "account_id": account_id,
        "items": items,
        "excluded": excluded,
        "quarantined_texts": quarantined_texts,
    }

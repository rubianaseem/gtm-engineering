"""Read-only connector protocol shared by CSV, HubSpot, and Salesforce loaders.

No connector in this repository exposes a write method. All outputs are written
to local review files (CSV/JSON) for a human or downstream approved process.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ConnectorHealth:
    provider: str
    ok: bool
    mode: str
    detail: str


class CRMConnector(Protocol):
    provider: str

    def check(self) -> ConnectorHealth: ...
    def list_leads(self) -> list[dict[str, Any]]: ...
    def list_accounts(self) -> list[dict[str, Any]]: ...
    def list_reps(self) -> list[dict[str, Any]]: ...
    def list_signals(self) -> list[dict[str, Any]]: ...
    def list_meetings(self) -> list[dict[str, Any]]: ...
    def list_closed_deals(self) -> list[dict[str, Any]]: ...

"""Local CSV connector for bundled synthetic seeds and exported CRM CSVs."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from .base import ConnectorHealth


def _read_csv(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(fh)]


class CSVConnector:
    provider = "csv"

    def __init__(self, data_dir: Path | str):
        self.data_dir = Path(data_dir)

    def check(self) -> ConnectorHealth:
        required = ["leads.csv", "accounts.csv", "reps.csv"]
        missing = [f for f in required if not (self.data_dir / f).exists()]
        if missing:
            return ConnectorHealth(
                provider=self.provider,
                ok=False,
                mode="local",
                detail=f"Missing required CSV files in {self.data_dir}: {', '.join(missing)}",
            )
        return ConnectorHealth(
            provider=self.provider,
            ok=True,
            mode="local",
            detail=f"Local CSV directory ready: {self.data_dir}",
        )

    def list_leads(self) -> list[dict[str, Any]]:
        return _read_csv(self.data_dir / "leads.csv")

    def list_accounts(self) -> list[dict[str, Any]]:
        return _read_csv(self.data_dir / "accounts.csv")

    def list_reps(self) -> list[dict[str, Any]]:
        return _read_csv(self.data_dir / "reps.csv")

    def list_signals(self) -> list[dict[str, Any]]:
        return _read_csv(self.data_dir / "signals.csv")

    def list_meetings(self) -> list[dict[str, Any]]:
        return _read_csv(self.data_dir / "meetings.csv")

    def list_closed_deals(self) -> list[dict[str, Any]]:
        return _read_csv(self.data_dir / "closed_deals.csv")

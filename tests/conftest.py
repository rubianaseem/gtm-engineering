"""Shared fixtures for unit and integration tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from gtm_engineering.config import load_json, load_yaml

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _no_llm_key(monkeypatch):
    """Tests never call a model: the template path is the default."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture
def rules():
    return load_yaml(ROOT / "config" / "rules.yaml")


@pytest.fixture
def approvers():
    return load_json(ROOT / "config" / "approvers.example.json")


@pytest.fixture
def now():
    return NOW

"""CLI, connector, and repository checks ported from the source repos' output and docs tests."""

import csv
import hashlib
import json
import re
from pathlib import Path

import pytest

from gtm_engineering.cli import main
from gtm_engineering.connectors import (
    CSVConnector,
    HubSpotReadOnlyConnector,
    SalesforceReadOnlyConnector,
)
from gtm_engineering.llm import llm_available, maybe_rewrite

ROOT = Path(__file__).resolve().parents[2]


def test_cli_run_writes_all_outputs(tmp_path, capsys):
    assert main(["run", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Intake:   10 raw -> 8 kept, 1 dupes, 1 quarantined" in out
    names = {p.name for p in tmp_path.iterdir()}
    assert "summary.json" in names
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["intake"] == {"raw": 10, "kept": 8, "duplicates": 1, "quarantined": 1}


def test_cli_run_is_deterministic(tmp_path):
    main(["run", "--out", str(tmp_path / "a")])
    main(["run", "--out", str(tmp_path / "b")])
    for p in sorted((tmp_path / "a").iterdir()):
        if p.is_file() and p.name != "summary.json":
            assert p.read_bytes() == (tmp_path / "b" / p.name).read_bytes(), p.name
    a = json.loads((tmp_path / "a" / "summary.json").read_text())
    b = json.loads((tmp_path / "b" / "summary.json").read_text())
    a.pop("output_dir"), b.pop("output_dir")
    assert a == b


def test_cli_check_csv_ok_and_missing(tmp_path, capsys):
    assert main(["check", "--provider", "csv"]) == 0
    assert "ok=True" in capsys.readouterr().out
    assert main(["check", "--provider", "csv", "--data-dir", str(tmp_path)]) == 1
    assert main(["check", "--provider", "hubspot"]) == 1
    assert main(["check", "--provider", "salesforce"]) == 1


def test_cli_learn_then_approve(tmp_path, capsys):
    out = tmp_path / "learning"
    assert main(["learn", "--out", str(out)]) == 0
    sha = hashlib.sha256((out / "ruleset_change.json").read_bytes()).hexdigest()
    assert sha in capsys.readouterr().out
    assert main(["approve", "--proposal-dir", str(out), "--sha256", sha, "--approver", "claude-bot"]) == 1
    assert "rejected" in capsys.readouterr().out
    assert main(["approve", "--proposal-dir", str(out), "--sha256", sha, "--approver", "revops-lead"]) == 0
    assert "Approved" in capsys.readouterr().out


def test_cli_requires_subcommand():
    with pytest.raises(SystemExit):
        main([])


def test_cli_has_no_auto_approve_or_execute_flag(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    help_text = capsys.readouterr().out.lower()
    assert "auto-approve" not in help_text and "execute" not in help_text


def test_examples_run(tmp_path):
    import runpy
    import sys

    for ex in sorted((ROOT / "examples").glob("0*/run.py")):
        sys.argv = [str(ex)]
        runpy.run_path(str(ex), run_name="__main__")


def test_llm_falls_back_without_key():
    assert llm_available() is False
    assert maybe_rewrite("s", "u", "fallback text") == ("fallback text", "template")


def test_csv_connector_missing_files_and_optional_files(tmp_path):
    conn = CSVConnector(tmp_path)
    h = conn.check()
    assert h.ok is False and "leads.csv" in h.detail
    assert conn.list_signals() == [] and conn.list_meetings() == []


def test_csv_connector_strips_bom_and_whitespace(tmp_path):
    (tmp_path / "leads.csv").write_text("\ufeffemail,company\n a@x.example , X \n", encoding="utf-8")
    rows = CSVConnector(tmp_path).list_leads()
    assert rows == [{"email": "a@x.example", "company": "X"}]


def test_hubspot_accounts_reps_and_closed_deals_mapping():
    pages = {
        "/companies": {"results": [{"id": "C1", "properties": {"name": "Acme", "domain": "acme.example",
                                                                "numberofemployees": "120"}}]},
        "/owners": {"results": [{"id": "O1", "firstName": "Ann", "lastName": "Lee", "email": "ann@x.example"}]},
        "/deals": {"results": [
            {"id": "D1", "properties": {"dealname": "Acme", "dealstage": "closedwon", "closedate": "2026-10-01T00:00:00Z"}},
            {"id": "D2", "properties": {"dealname": "Beta", "dealstage": "closedlost", "closed_lost_reason": "price"}},
            {"id": "D3", "properties": {"dealname": "Open", "dealstage": "appointmentscheduled"}},
        ]},
    }

    def fake_get(url, headers):
        for key, page in pages.items():
            if key in url:
                return page
        return {"results": []}

    conn = HubSpotReadOnlyConnector(token="t", http_get=fake_get)
    assert conn.check().ok is True
    acct = conn.list_accounts()[0]
    assert (acct["account_id"], acct["company_name"], acct["employee_count"]) == ("C1", "Acme", "120")
    assert conn.list_reps()[0]["name"] == "Ann Lee"
    deals = conn.list_closed_deals()
    assert [(d["deal_id"], d["outcome"]) for d in deals] == [("D1", "won"), ("D2", "lost")]
    assert deals[0]["closed_at"] == "2026-10-01"
    assert conn.list_signals() == [] and conn.list_meetings() == []


def test_hubspot_pagination_stops_at_max_pages():
    calls = []

    def fake_get(url, headers):
        calls.append(url)
        return {"results": [{"id": str(len(calls)), "properties": {}}], "paging": {"next": {"after": "more"}}}

    conn = HubSpotReadOnlyConnector(token="t", http_get=fake_get, max_pages=3)
    assert len(conn.list_leads()) == 3


def test_hubspot_check_failure_is_reported():
    def boom(url, headers):
        raise RuntimeError("401")

    h = HubSpotReadOnlyConnector(token="t", http_get=boom).check()
    assert h.ok is False and "401" in h.detail


def test_hubspot_without_token_raises_on_read():
    with pytest.raises(RuntimeError, match="HUBSPOT_ACCESS_TOKEN"):
        HubSpotReadOnlyConnector(token="").list_leads()


def test_salesforce_pagination_and_mappings():
    seen = []

    def fake_get(url, headers):
        seen.append(url)
        if "next-1" in url:
            return {"done": True, "records": [{"Id": "001B", "Name": "B", "Website": "https://www.b.example"}]}
        if "FROM+Account" in url:
            return {"done": False, "nextRecordsUrl": "/services/data/v61.0/query/next-1",
                    "records": [{"Id": "001A", "Name": "A", "Website": "a.example"}]}
        if "FROM+User" in url:
            return {"done": True, "records": [{"Id": "U1", "Name": "Rep", "Email": "rep@x.example"}]}
        if "FROM+Opportunity" in url:
            return {"done": True, "records": [
                {"Id": "O1", "Name": "A deal", "IsWon": True, "CloseDate": "2026-10-02", "Amount": 10},
                {"Id": "O2", "Name": "B deal", "IsWon": False, "CloseDate": "2026-10-03"},
            ]}
        return {"done": True, "records": []}

    conn = SalesforceReadOnlyConnector(instance_url="https://example.my.salesforce.com", access_token="t",
                                       http_get=fake_get)
    assert conn.check().ok is True
    accounts = conn.list_accounts()
    assert [a["account_id"] for a in accounts] == ["001A", "001B"]
    assert any("next-1" in u for u in seen)  # followed nextRecordsUrl
    assert conn.list_reps() == []  # reps come from seeds/reps.csv
    deals = conn.list_closed_deals()
    assert [d["outcome"] for d in deals] == ["won", "lost"]


def test_connectors_expose_no_write_methods():
    for cls in (CSVConnector, HubSpotReadOnlyConnector, SalesforceReadOnlyConnector):
        names = [n for n in dir(cls) if not n.startswith("_")]
        assert not [n for n in names if re.match(r"(create|update|delete|upsert|post|patch|put|write)", n)], cls


# --- repository hygiene ---

TEXT_SUFFIXES = {".md", ".py", ".yaml", ".yml", ".csv", ".json", ".toml", ".txt", ".example"}


def _text_files():
    for p in ROOT.rglob("*"):
        if p.is_file() and p.suffix in TEXT_SUFFIXES and ".git" not in p.parts and "__pycache__" not in p.parts \
                and ".venv" not in p.parts and not p.name.endswith(".egg-info"):
            yield p


def test_no_emojis_in_docs():
    emoji = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    hits = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*.md") if ".git" not in p.parts
            and emoji.search(p.read_text(encoding="utf-8"))]
    assert hits == []


def test_readme_length_within_limit():
    words = len((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert words <= 900


def test_seed_domains_are_reserved_example_domains():
    for name in ("accounts.csv", "leads.csv", "signals.csv"):
        with (ROOT / "seeds" / name).open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                for key in ("domain", "email"):
                    val = (row.get(key) or "").strip().lower()
                    if not val:
                        continue
                    host = val.split("@")[-1]
                    assert host.endswith(".example") or host in {"gmail.com", "mailinator.com", "test.com"}, (name, val)

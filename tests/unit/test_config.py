"""Config loader: YAML subset parsing and deterministic round trip (from signal-to-action-router miniyaml tests)."""

from pathlib import Path

import pytest

from gtm_engineering.config import default_repo_root, dump_yaml, load_yaml

ROOT = Path(__file__).resolve().parents[2]


def test_shipped_rules_parse_with_expected_types(rules):
    assert rules["version"] == "0.1.0"
    assert rules["intake"]["country_aliases"]["uk"] == "GB"
    assert "mailinator.com" in rules["intake"]["junk_domains"]
    assert rules["scoring"]["tiers"] == {"hot": 70, "warm": 45}
    assert rules["scoring"]["employee_bands"][0] == {"min": 50, "max": 249, "points": 10}
    assert rules["learning"]["holdout_ratio"] == 0.3


def test_comments_quotes_and_inline_lists(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(
        '# leading comment\n'
        'name: "a: b"  # trailing comment\n'
        'flag: true\n'
        'off: false\n'
        'nothing: null\n'
        'ratio: 0.25\n'
        'items: [x, y, 3]\n'
        'empty_list: []\n'
        'hash_in_value: "keep # here"\n',
        encoding="utf-8",
    )
    cfg = load_yaml(p)
    assert cfg["name"] == "a: b"
    assert cfg["flag"] is True and cfg["off"] is False and cfg["nothing"] is None
    assert cfg["ratio"] == 0.25
    assert cfg["items"] == ["x", "y", 3]
    assert cfg["empty_list"] == []
    assert cfg["hash_in_value"] == "keep # here"


def test_nested_mappings_and_list_of_mappings(tmp_path):
    p = tmp_path / "n.yaml"
    p.write_text("a:\n  b:\n    c: 1\n  d: 2\nbands:\n  - min: 1\n    max: 5\n  - min: 6\n    max: 9\n", encoding="utf-8")
    cfg = load_yaml(p)
    assert cfg["a"]["b"]["c"] == 1 and cfg["a"]["d"] == 2
    assert cfg["bands"] == [{"min": 1, "max": 5}, {"min": 6, "max": 9}]


def test_dump_yaml_round_trips_shipped_rules(rules, tmp_path):
    p = tmp_path / "rt.yaml"
    p.write_text(dump_yaml(rules) + "\n", encoding="utf-8")
    assert load_yaml(p) == rules


def test_dump_yaml_quotes_values_with_special_characters(tmp_path):
    data = {"a": "x: y", "b": "true", "c": [], "e": "a, b"}
    p = tmp_path / "s.yaml"
    p.write_text(dump_yaml(data) + "\n", encoding="utf-8")
    assert load_yaml(p) == data


def test_top_level_list_is_rejected(tmp_path):
    p = tmp_path / "l.yaml"
    p.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(TypeError):
        load_yaml(p)


def test_load_json_and_default_repo_root(approvers):
    assert "revops-lead" in approvers["approvers"]
    assert (default_repo_root() / "config" / "rules.yaml").exists()

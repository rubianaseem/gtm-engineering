"""Configuration loader for rules.yaml and approvers.json (stdlib only)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _parse_scalar(raw: str) -> Any:
    s = raw.strip()
    if not s:
        return ""
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "none", "~"):
        return None
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in inner.split(",")]
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        pass
    return s


def _strip_comment(line: str) -> str:
    in_single = False
    in_double = False
    for i, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return line[:i]
    return line


def load_yaml(path: Path | str) -> dict[str, Any]:
    """Parse a clean indentation-based YAML subset (mappings, lists, scalars) with no third-party deps."""
    text = Path(path).read_text(encoding="utf-8")
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        cleaned = _strip_comment(raw).rstrip()
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        lines.append((indent, cleaned.lstrip(" ")))

    def parse_block(idx: int, min_indent: int) -> tuple[Any, int]:
        if idx >= len(lines):
            return {}, idx
        first_indent, first_text = lines[idx]
        if first_text.startswith("- "):
            items: list[Any] = []
            while idx < len(lines):
                ind, txt = lines[idx]
                if ind < min_indent or ind != first_indent or not txt.startswith("- "):
                    break
                rest = txt[2:].strip()
                if ":" in rest and not rest.startswith(('"', "'")):
                    key, val = rest.split(":", 1)
                    obj: dict[str, Any] = {key.strip(): _parse_scalar(val)} if val.strip() else {}
                    idx += 1
                    if idx < len(lines) and lines[idx][0] > ind:
                        extra, idx = parse_block(idx, lines[idx][0])
                        if isinstance(extra, dict):
                            if not val.strip():
                                obj[key.strip()] = extra
                            else:
                                obj.update(extra)
                    items.append(obj)
                else:
                    items.append(_parse_scalar(rest))
                    idx += 1
            return items, idx

        mapping: dict[str, Any] = {}
        while idx < len(lines):
            ind, txt = lines[idx]
            if ind < min_indent or ind != first_indent or txt.startswith("- "):
                break
            key, _, val = txt.partition(":")
            key = key.strip()
            val = val.strip()
            idx += 1
            if val:
                mapping[key] = _parse_scalar(val)
            elif idx < len(lines) and lines[idx][0] > ind:
                child, idx = parse_block(idx, lines[idx][0])
                mapping[key] = child
            else:
                mapping[key] = {}
        return mapping, idx

    parsed, _ = parse_block(0, 0)
    if not isinstance(parsed, dict):
        raise TypeError(f"Expected top-level mapping in {path}")
    return parsed


def dump_yaml(data: Any, indent: int = 0) -> str:
    """Serialise nested dicts, lists, and scalars to deterministic YAML."""
    pad = " " * indent
    if isinstance(data, dict):
        out: list[str] = []
        for k, v in data.items():
            if isinstance(v, (dict, list)) and v:
                out.append(f"{pad}{k}:")
                out.append(dump_yaml(v, indent + 2))
            elif isinstance(v, list):
                out.append(f"{pad}{k}: []")
            elif isinstance(v, dict):
                out.append(f"{pad}{k}: {{}}")
            else:
                out.append(f"{pad}{k}: {_format_scalar(v)}")
        return "\n".join(out)
    if isinstance(data, list):
        out = []
        for item in data:
            if isinstance(item, dict):
                keys = list(item.keys())
                first_k = keys[0]
                out.append(f"{pad}- {first_k}: {_format_scalar(item[first_k])}")
                for k in keys[1:]:
                    out.append(f"{pad}  {k}: {_format_scalar(item[k])}")
            else:
                out.append(f"{pad}- {_format_scalar(item)}")
        return "\n".join(out)
    return f"{pad}{_format_scalar(data)}"


def _format_scalar(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if val is None:
        return "null"
    if isinstance(val, (int, float)):
        return str(val)
    s = str(val)
    if any(ch in s for ch in (":", "#", ",", "[", "]")) or s.lower() in ("true", "false", "null"):
        return json.dumps(s)
    return s


def load_json(path: Path | str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def default_repo_root() -> Path:
    """Locate the repository root containing config/ and seeds/."""
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        if (parent / "config" / "rules.yaml").exists():
            return parent
    return Path.cwd()

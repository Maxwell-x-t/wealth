"""监控清单读写：名称与红利分组。"""

from __future__ import annotations

import json
from pathlib import Path


def load_watchlist_raw(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict):
        raise ValueError("监控清单须为对象")
    return raw


def normalize_entry(code: str, value) -> dict:
    if isinstance(value, dict):
        name = str(value.get("name") or code)
        group = str(value.get("group") or "default").strip() or "default"
        entry = {"name": name, "group": group}
        if value.get("weight") is not None:
            entry["weight"] = float(value["weight"])
        return entry
    return {"name": str(value), "group": "default"}


def watchlist_items(path: Path) -> list[dict]:
    raw = load_watchlist_raw(path)
    items = []
    for code, value in raw.items():
        entry = normalize_entry(str(code), value)
        items.append({"code": str(code), **entry})
    return items


def watchlist_group_map(path: Path) -> dict[str, str]:
    return {item["code"]: item["group"] for item in watchlist_items(path)}


def update_watchlist_group(path: Path, code: str, group: str, name: str | None = None) -> dict:
    group = (group or "default").strip() or "default"
    if len(group) > 40:
        raise ValueError("分组名过长")
    raw = load_watchlist_raw(path)
    if code not in raw:
        raise KeyError(code)
    entry = normalize_entry(code, raw[code])
    entry["group"] = group
    if name:
        entry["name"] = name
    raw[code] = entry
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    return {"code": code, **entry}

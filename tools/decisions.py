"""Structured editorial decisions: print overrides and ignored upstream entries.

Modeled on ygjson/tools/decisions.py:
- mappings/print_overrides.json: verified field-level overrides for individual printings
  where upstream sources omit or misreport a fact (rarity, finishes, block, artist,
  treatments, stamp, hasParallelStar, isFullArt, isReprint). Each entry cites `why` and
  optional `evidence`.
- mappings/ignore.json: intentionally ignored upstream product/card IDs with rationale.
"""
from __future__ import annotations

import json
from pathlib import Path

import opjson

PRINT_OVERRIDES = opjson.ROOT / "mappings" / "print_overrides.json"
IGNORE = opjson.ROOT / "mappings" / "ignore.json"

ALLOWED_OVERRIDE_FIELDS = frozenset({
    "rarity",
    "finishes",
    "block",
    "artist",
    "treatments",
    "promoTypes",
    "hasParallelStar",
    "stamp",
    "isFullArt",
    "isReprint",
})


def load_print_overrides(path: Path = PRINT_OVERRIDES) -> dict[str, dict]:
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def load_ignore(path: Path = IGNORE) -> dict[str, dict]:
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def broken_images(ignore: dict[str, dict] | None = None) -> dict[str, str]:
    """Known upstream broken Bandai image URLs keyed by printing id from mappings/ignore.json."""
    raw = (load_ignore() if ignore is None else ignore).get("brokenImages", {})
    return {pid: spec["image"] for pid, spec in raw.items()
            if isinstance(spec, dict) and isinstance(spec.get("image"), str) and spec["image"]}


def validate_broken_images(files: dict[str, dict], ignore: dict[str, dict]) -> list[str]:
    """Check that every brokenImages entry names a live printing, an image URL, and a rationale."""
    known = {p["id"] for body in files.values() for c in body["cards"] for p in c["printings"]}
    raw = ignore.get("brokenImages", {})
    if not isinstance(raw, dict):
        return ["mappings/ignore.json: brokenImages must be an object"]
    errors = []
    for pid, spec in sorted(raw.items()):
        if pid not in known:
            errors.append(f"mappings/ignore.json: brokenImages.{pid} is not a live printing")
        if not isinstance(spec, dict):
            errors.append(f"mappings/ignore.json: brokenImages.{pid} must be an object")
            continue
        if not isinstance(spec.get("image"), str) or not spec["image"]:
            errors.append(f"mappings/ignore.json: brokenImages.{pid} needs a non-empty 'image' URL")
        if not isinstance(spec.get("why"), str) or not spec["why"]:
            errors.append(f"mappings/ignore.json: brokenImages.{pid} needs a 'why' explanation")
    return errors


def apply_print_overrides(files: dict[str, dict], overrides: dict[str, dict]) -> int:
    """Apply print_overrides in place. Returns count of printings modified."""
    by_id = {p["id"]: p for body in files.values() for c in body["cards"] for p in c["printings"]}
    changed = 0
    for pid, spec in overrides.items():
        p = by_id.get(pid)
        if p is None:
            continue
        fields = spec.get("fields", {})
        did_change = False
        for key, val in fields.items():
            if key not in ALLOWED_OVERRIDE_FIELDS:
                raise ValueError(f"print_overrides.json: {pid}: disallowed override field {key!r}")
            if val is None:
                if key in p:
                    del p[key]
                    did_change = True
            elif p.get(key) != val:
                p[key] = val
                did_change = True
        if did_change:
            changed += 1
    return changed


def validate_overrides(files: dict[str, dict], overrides: dict[str, dict]) -> list[str]:
    """Check that every print_override names a live printing and valid fields with rationale."""
    known = {p["id"] for body in files.values() for c in body["cards"] for p in c["printings"]}
    errors = []
    for pid, spec in sorted(overrides.items()):
        if pid not in known:
            errors.append(f"mappings/print_overrides.json: {pid} is not a live printing")
        if not spec.get("why"):
            errors.append(f"mappings/print_overrides.json: {pid} needs a 'why' explanation")
        fields = spec.get("fields")
        if not isinstance(fields, dict) or not fields:
            errors.append(f"mappings/print_overrides.json: {pid} needs a non-empty 'fields' object")
            continue
        for key in fields:
            if key not in ALLOWED_OVERRIDE_FIELDS:
                errors.append(f"mappings/print_overrides.json: {pid}: unknown override field {key!r}")
    return errors

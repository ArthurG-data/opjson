"""Upstream source snapshot provenance manifest (sources.json).

    uv run python tools/sources.py

Records the snapshot of each authoritative upstream source the committed data was built from:
- bandai: per-portal card list page counts and newest cache date (en, ja, fr, asia-en, zh-cn, ko)
- tcgcsv: category 68 group count and newest modifiedOn date
- cardmarket: S3 product catalog snapshot date and singles/nonsingles product counts
- limitless: newest cache date and artist index size
- rules: official Bandai rules/errata/FAQ fetch metadata

build.py embeds sources.json into meta.sources of every release file; validate.py checks it
against schema/sources.schema.json.
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

import opjson

PATH = opjson.ROOT / "sources.json"
CACHE = opjson.ROOT / ".cache"

BANDAI_PORTALS = ("en", "ja", "fr", "asia-en", "zh-cn", "ko", "asia-tc", "asia-th")


def _newest_utc_date(paths: list[Path]) -> str | None:
    if not paths:
        return None
    ts = max(p.stat().st_mtime for p in paths)
    return datetime.datetime.fromtimestamp(ts, datetime.UTC).date().isoformat()


def _bandai_snapshot(cache: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    base = cache / "bandai"
    if not base.is_dir():
        return out
    en_pages = sorted(base.glob("*cardlist_series_*.html"))
    if en_pages:
        out["en"] = {"pages": len(en_pages), "fetchedThrough": _newest_utc_date(en_pages)}
    for portal in BANDAI_PORTALS:
        if portal == "en":
            continue
        pdir = base / portal
        if not pdir.is_dir():
            continue
        pages = sorted({
            *pdir.glob("*cardlist*"),
            *pdir.glob("page_*.html"),
            *pdir.glob("*.json"),
            *pdir.glob("*.jsonl"),
        })
        pages = [p for p in pages if p.is_file()]
        if pages:
            out[portal] = {"pages": len(pages), "fetchedThrough": _newest_utc_date(pages)}
    return out


def _tcgcsv_snapshot(cache: Path) -> dict | None:
    groups_file = next(
        (p for p in (cache / "tcgcsv" / "68_groups.json", cache / "tcgcsv" / "groups.json") if p.is_file()),
        None,
    )
    if groups_file is None:
        return None
    raw = json.loads(groups_file.read_text(encoding="utf-8"))
    results = raw.get("results", raw) if isinstance(raw, dict) else raw
    if not isinstance(results, list) or not results:
        return None
    dates = [g["modifiedOn"][:10] for g in results if isinstance(g, dict) and g.get("modifiedOn")]
    if not dates:
        return None
    return {"modifiedOn": max(dates), "groups": len(results)}


def _cardmarket_snapshot(cache: Path) -> dict | None:
    cdir = cache / "cardmarket"
    if not cdir.is_dir():
        return None
    singles_path = cdir / "products_singles_18.json"
    nonsingles_path = cdir / "products_nonsingles_18.json"
    present = [p for p in (singles_path, nonsingles_path) if p.is_file()]
    if not present:
        return None
    dates: list[str] = []
    snap: dict = {}
    for key, path in (("singles", singles_path), ("nonsingles", nonsingles_path)):
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(raw, dict):
            if isinstance(raw.get("createdAt"), str) and len(raw["createdAt"]) >= 10:
                dates.append(raw["createdAt"][:10])
            products = raw.get("products")
            if isinstance(products, list):
                snap[key] = len(products)
    fetched = max(dates) if dates else _newest_utc_date(present)
    if not fetched:
        return None
    return {"fetchedThrough": fetched, **snap}


def _limitless_snapshot(cache: Path) -> dict | None:
    ldir = cache / "limitless"
    if not ldir.is_dir():
        return None
    files = [p for p in ldir.iterdir() if p.is_file()]
    if not files:
        return None
    snap: dict = {"fetchedThrough": _newest_utc_date(files)}
    artists_files = sorted(ldir.glob("api_cards_artists*"))
    if artists_files:
        try:
            artists = json.loads(artists_files[0].read_text(encoding="utf-8"))
            if isinstance(artists, list):
                snap["artists"] = len(artists)
        except json.JSONDecodeError:
            pass
    return snap


def _rules_snapshot(root: Path = opjson.ROOT) -> dict | None:
    rules_path = root / "rules" / "rules.json"
    if not rules_path.is_file():
        return None
    data = json.loads(rules_path.read_text(encoding="utf-8"))
    snap: dict = {}
    if fetched := data.get("fetchedThrough"):
        snap["fetchedThrough"] = fetched
    for doc in data.get("documents", []):
        if doc.get("id") == "comprehensive_rules" and doc.get("updated"):
            snap["comprehensiveRulesDate"] = doc["updated"]
    errata_path = root / "rules" / "errata.json"
    if errata_path.is_file():
        err = json.loads(errata_path.read_text(encoding="utf-8"))
        if err.get("updated"):
            snap["errataDate"] = err["updated"]
    rulings_path = root / "rules" / "rulings.json"
    if rulings_path.is_file():
        rul = json.loads(rulings_path.read_text(encoding="utf-8"))
        snap["faqCount"] = len(rul.get("documents", []))
    return snap if "fetchedThrough" in snap else None


def from_cache(cache: Path = CACHE, root: Path = opjson.ROOT) -> dict:
    """Build a sources manifest snapshot from the current local cache and rules/ directory."""
    out: dict = {}
    if b := _bandai_snapshot(cache):
        out["bandai"] = b
    if t := _tcgcsv_snapshot(cache):
        out["tcgcsv"] = t
    if cm := _cardmarket_snapshot(cache):
        out["cardmarket"] = cm
    if lim := _limitless_snapshot(cache):
        out["limitless"] = lim
    if rules := _rules_snapshot(root):
        out["rules"] = rules
    return out


def load(path: Path = PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save(manifest: dict, path: Path = PATH) -> None:
    opjson.write_atomic(path, json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def record(name: str, snapshot: dict, path: Path = PATH) -> None:
    manifest = load(path)
    if name == "bandai" and isinstance(manifest.get("bandai"), dict):
        manifest["bandai"] = {**manifest["bandai"], **snapshot}
    else:
        manifest[name] = snapshot
    save(manifest, path)


def update_from_cache(cache: Path = CACHE, path: Path = PATH, root: Path = opjson.ROOT) -> dict:
    """Merge any cached source snapshots into sources.json, preserving entries whose cache is absent."""
    manifest = load(path)
    fresh = from_cache(cache, root)
    for k, v in fresh.items():
        if k == "bandai" and isinstance(manifest.get("bandai"), dict):
            manifest["bandai"] = {**manifest["bandai"], **v}
        else:
            manifest[k] = v
    save(manifest, path)
    return manifest


def problems(manifest: dict) -> list[str]:
    schema = json.loads((opjson.SCHEMAS / "sources.schema.json").read_text(encoding="utf-8"))
    v = Draft202012Validator(schema, format_checker=FormatChecker())
    return [f"sources.json: {e.json_path}: {e.message}" for e in v.iter_errors(manifest)]


validate = problems


def meta_sources(manifest: dict) -> dict:
    """Return a clean copy of sources.json suitable for embedding in release meta.sources."""
    return json.loads(json.dumps(manifest))


if __name__ == "__main__":
    m = update_from_cache()
    errs = problems(m)
    if errs:
        raise SystemExit("\n".join(errs))
    print(f"sources.json updated: {', '.join(sorted(m))}")

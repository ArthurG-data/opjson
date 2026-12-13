"""Package opjson release JSON files into an indexed SQLite database (opjson.sqlite.gz) and update SHA256SUMS.

    uv run python tools/package.py [--dist dist]

Builds opjson.sqlite purely from the JSON files already written in dist/ so SQLite and JSON cannot drift apart,
compresses it deterministically to opjson.sqlite.gz (mtime=0), and updates dist/SHA256SUMS.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sqlite3
from pathlib import Path

import opjson

DIST = opjson.ROOT / "dist"
DATABASE = "opjson.sqlite"
SUMS = "SHA256SUMS"
EXTRA_RELEASE_FILES = ("Changes.json", "Changes.json.gz", "CHANGES.md", f"{DATABASE}.gz")

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE sets (
    id TEXT PRIMARY KEY,
    uuid TEXT,
    type TEXT NOT NULL,
    series TEXT,
    block TEXT,
    parent TEXT,
    card_count_base INTEGER NOT NULL,
    card_count_total INTEGER NOT NULL,
    data TEXT NOT NULL
);
CREATE TABLE set_releases (
    set_id TEXT NOT NULL REFERENCES sets(id),
    language TEXT NOT NULL,
    name TEXT NOT NULL,
    release_date TEXT,
    bandai_series_id TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (set_id, language)
) WITHOUT ROWID;
CREATE TABLE cards (
    id TEXT PRIMARY KEY,
    uuid TEXT,
    oracle_id TEXT,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    cost INTEGER,
    power INTEGER,
    counter INTEGER,
    life INTEGER,
    has_errata INTEGER NOT NULL DEFAULT 0,
    data TEXT NOT NULL
);
CREATE TABLE card_names (
    card TEXT NOT NULL REFERENCES cards(id),
    language TEXT NOT NULL,
    name TEXT NOT NULL,
    PRIMARY KEY (card, language)
) WITHOUT ROWID;
CREATE TABLE card_texts (
    card TEXT NOT NULL REFERENCES cards(id),
    language TEXT NOT NULL,
    effect TEXT,
    trigger_text TEXT,
    PRIMARY KEY (card, language)
) WITHOUT ROWID;
CREATE TABLE card_legalities (
    card TEXT NOT NULL REFERENCES cards(id),
    format TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (card, format)
) WITHOUT ROWID;
CREATE TABLE printings (
    id TEXT PRIMARY KEY,
    uuid TEXT,
    oracle_id TEXT,
    version_id TEXT,
    illustration_id TEXT,
    card TEXT NOT NULL REFERENCES cards(id),
    "set" TEXT NOT NULL REFERENCES sets(id),
    language TEXT NOT NULL,
    rarity TEXT NOT NULL,
    rarity_tier INTEGER,
    block TEXT,
    artist TEXT,
    twin_of TEXT,
    art_of TEXT,
    image_status TEXT,
    source TEXT NOT NULL,
    tcgplayer_product_id INTEGER,
    cardmarket_product_id INTEGER,
    data TEXT NOT NULL
);
CREATE TABLE products (
    id TEXT PRIMARY KEY,
    uuid TEXT,
    "set" TEXT REFERENCES sets(id),
    category TEXT NOT NULL,
    language TEXT NOT NULL,
    name TEXT NOT NULL,
    contents_status TEXT NOT NULL,
    release_date TEXT,
    tcgplayer_product_id INTEGER,
    cardmarket_product_id INTEGER,
    data TEXT NOT NULL
);
CREATE TABLE formats (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    region TEXT,
    data TEXT NOT NULL
);
CREATE TABLE ban_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    effective TEXT NOT NULL,
    status TEXT NOT NULL,
    region TEXT,
    source TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE TABLE errata (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    card TEXT NOT NULL,
    date TEXT,
    kind TEXT,
    before_text TEXT,
    after_text TEXT,
    source TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE TABLE rulings (
    id TEXT PRIMARY KEY,
    card TEXT,
    document TEXT NOT NULL,
    date TEXT,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    source TEXT NOT NULL
);
CREATE TABLE uuids (
    kind TEXT NOT NULL,
    uuid TEXT NOT NULL,
    id TEXT,
    status TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (kind, uuid)
) WITHOUT ROWID;

CREATE INDEX sets_type ON sets(type);
CREATE INDEX sets_block ON sets(block);
CREATE INDEX cards_category ON cards(category);
CREATE INDEX card_names_name ON card_names(name);
CREATE INDEX card_legalities_format ON card_legalities(format, status);
CREATE INDEX printings_card ON printings(card);
CREATE INDEX printings_set ON printings("set");
CREATE INDEX printings_language ON printings(language);
CREATE INDEX printings_rarity ON printings(rarity);
CREATE INDEX printings_block ON printings(block);
CREATE INDEX printings_artist ON printings(artist);
CREATE INDEX printings_illustration ON printings(illustration_id);
CREATE INDEX printings_tcgplayer ON printings(tcgplayer_product_id);
CREATE INDEX printings_cardmarket ON printings(cardmarket_product_id);
CREATE INDEX products_set ON products("set");
CREATE INDEX products_tcgplayer ON products(tcgplayer_product_id);
CREATE INDEX products_cardmarket ON products(cardmarket_product_id);
CREATE INDEX errata_card ON errata(card);
CREATE INDEX rulings_card ON rulings(card);
CREATE INDEX uuids_id ON uuids(kind, id);
"""


def _j(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _load(dist: Path, name: str) -> dict | None:
    p = dist / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def build_sqlite(dist: Path, out_path: Path | None = None) -> Path:
    """Create a fresh deterministic SQLite database from the JSON release files in `dist`."""
    target = out_path or (dist / DATABASE)
    tmp = target.with_name(f".{target.name}.tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    try:
        con.executescript(SCHEMA)
        sets_doc = _load(dist, "AllSets.json") or {"meta": {}, "data": {}}
        cards_doc = _load(dist, "AllCards.json") or {"meta": {}, "data": {}}
        printings_doc = _load(dist, "AllPrintings.json") or {"meta": {}, "data": {}}
        products_doc = _load(dist, "AllProducts.json") or {"meta": {}, "data": {}}
        legality_doc = _load(dist, "Legality.json") or {"data": {}}
        rules_doc = _load(dist, "AllRules.json") or {"data": {}}
        uuids_doc = _load(dist, "Uuids.json") or {"data": {}}

        for k, v in sorted(sets_doc.get("meta", {}).items()):
            con.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (k, _j(v)))

        for sid, s in sorted(sets_doc.get("data", {}).items()):
            cc = s.get("cardCount") or {"base": 0, "total": 0}
            con.execute(
                "INSERT INTO sets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (sid, s.get("uuid"), s["type"], s.get("series"), s.get("block"), s.get("parent"),
                 cc["base"], cc["total"], _j(s)),
            )
            for rel in s.get("releases", []):
                con.execute(
                    "INSERT INTO set_releases VALUES (?, ?, ?, ?, ?, ?)",
                    (sid, rel["language"], rel["name"], rel.get("releaseDate"),
                     rel.get("bandaiSeriesId"), rel["source"]),
                )

        for cid, c in sorted(cards_doc.get("data", {}).items()):
            con.execute(
                "INSERT INTO cards VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (cid, c.get("uuid"), c.get("oracleId"), c["name"], c["category"],
                 c.get("cost"), c.get("power"), c.get("counter"), c.get("life"),
                 1 if c.get("hasErrata") else 0, _j(c)),
            )
            for lang, name in sorted((c.get("names") or {}).items()):
                con.execute("INSERT INTO card_names VALUES (?, ?, ?)", (cid, lang, name))
            for lang, tb in sorted((c.get("texts") or {}).items()):
                con.execute("INSERT INTO card_texts VALUES (?, ?, ?, ?)",
                            (cid, lang, tb.get("effect"), tb.get("trigger")))
            for fmt, status in sorted((c.get("legalities") or {}).items()):
                con.execute("INSERT INTO card_legalities VALUES (?, ?, ?)", (cid, fmt, status))

        for pid, p in sorted(printings_doc.get("data", {}).items()):
            idents = p.get("identifiers") or {}
            tcg_ids = idents.get("tcgplayerProductIds") or []
            con.execute(
                "INSERT INTO printings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (pid, p.get("uuid"), p.get("oracleId"), p.get("versionId"), p.get("illustrationId"),
                 p["card"], p["set"], p.get("language", "en"), p["rarity"], p.get("rarityTier"),
                 p.get("block"), p.get("artist"), p.get("twinOf"), p.get("artOf"),
                 p.get("imageStatus"), p["source"], tcg_ids[0] if tcg_ids else None,
                 idents.get("cardmarketProductId"), _j(p)),
            )

        for prod_id, prod in sorted(products_doc.get("data", {}).items()):
            idents = prod.get("identifiers") or {}
            tcg_ids = idents.get("tcgplayerProductIds") or []
            con.execute(
                "INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (prod_id, prod.get("uuid"), prod.get("set"), prod["category"],
                 prod.get("language", "en"), prod["name"], prod["contentsStatus"],
                 prod.get("releaseDate"), tcg_ids[0] if tcg_ids else None,
                 idents.get("cardmarketProductId"), _j(prod)),
            )

        leg_data = legality_doc.get("data") or {}
        for fmt in leg_data.get("formats") or []:
            con.execute("INSERT INTO formats VALUES (?, ?, ?, ?)",
                        (fmt["id"], fmt["name"], fmt.get("region"), _j(fmt)))
        for ev in leg_data.get("bans") or []:
            effective = ev.get("effective") or ev.get("inForceBy") or ""
            con.execute("INSERT INTO ban_events (effective, status, region, source, data) VALUES (?, ?, ?, ?, ?)",
                        (effective, ev["status"], ev.get("region"), ev["source"], _j(ev)))

        rules_data = rules_doc.get("data") or {}
        for err in (rules_data.get("errata") or {}).get("entries") or []:
            con.execute(
                "INSERT INTO errata (card, date, kind, before_text, after_text, source, data) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (err["card"], err.get("date"), err.get("kind"), err.get("before"),
                 err.get("after"), err["source"], _j(err)),
            )
        for rul in (rules_data.get("rulings") or {}).get("rulings") or []:
            con.execute(
                "INSERT INTO rulings VALUES (?, ?, ?, ?, ?, ?, ?)",
                (rul["id"], rul.get("card"), rul["document"], rul.get("date"),
                 rul["question"], rul["answer"], rul["source"]),
            )

        for kind, entries in sorted((uuids_doc.get("data") or {}).items()):
            for uid, entry in sorted(entries.items()):
                con.execute(
                    "INSERT INTO uuids VALUES (?, ?, ?, ?, ?)",
                    (kind, uid, entry.get("id"), entry.get("status", "live"), _j(entry)),
                )

        con.commit()
    finally:
        con.close()
    tmp.replace(target)
    return target


def write_checksums(dist: Path) -> Path:
    """Recompute SHA256SUMS. When SHA256SUMS already exists (from build.py), keep its listed assets and add any
    extra packaging/changelog files present so stale files left in dist/ are never included."""
    sums_path = dist / SUMS
    if sums_path.is_file():
        names: set[str] = set()
        for line in sums_path.read_text(encoding="utf-8").splitlines():
            parts = line.split("  ", 1)
            if len(parts) == 2 and (dist / parts[1]).is_file():
                names.add(parts[1])
        for name in EXTRA_RELEASE_FILES:
            if (dist / name).is_file():
                names.add(name)
        entries = [dist / name for name in sorted(names)]
    else:
        entries = sorted(p for p in dist.iterdir() if p.is_file() and p.name != SUMS and not p.name.startswith("."))
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in entries]
    opjson.write_atomic(sums_path, "".join(lines))
    return sums_path


def package(dist: Path = DIST) -> list[str]:
    """Build opjson.sqlite, gzip it to opjson.sqlite.gz (mtime=0), and update SHA256SUMS."""
    db_path = build_sqlite(dist)
    gz_path = dist / f"{DATABASE}.gz"
    opjson.write_atomic(gz_path, gzip.compress(db_path.read_bytes(), mtime=0))
    db_path.unlink()
    write_checksums(dist)
    return [gz_path.name, SUMS]


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Package dist/ JSON files into opjson.sqlite.gz and update SHA256SUMS.")
    ap.add_argument("--dist", type=Path, default=DIST)
    args = ap.parse_args(argv)
    written = package(args.dist)
    print(f"packaged {args.dist}: {', '.join(written)}")


if __name__ == "__main__":
    main()

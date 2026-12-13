import copy
import gzip
import hashlib
import sqlite3

import build
import changelog
import package
import uuids
from test_build import BANS, DESIG, FORMATS, META, SEALED
from test_opjson import CARDS, SETS

import opjson


def _rules_fixture():
    real = opjson.load_rules()
    return {
        "rules": real["rules"],
        "errata": {
            "updated": "2025-05-16",
            "source": "https://en.onepiece-cardgame.com/rules/errata_card/",
            "entries": [{
                "card": "OP01-120", "name": "Shanks", "set": "OP01", "date": "2025-05-16",
                "kind": "text", "before": "old", "after": "new",
                "source": "https://en.onepiece-cardgame.com/rules/errata_card/#e1",
            }],
        },
        "rulings": {
            "fetchedThrough": "2026-08-28",
            "source": "https://en.onepiece-cardgame.com/rules/qa/",
            "documents": [{"id": "qa_op01", "title": "OP01 QA", "url": "https://example.com/qa.pdf",
                           "updated": "2025-05-16"}],
            "rulings": [{
                "id": "qa_op01-001", "card": "OP01-120", "document": "qa_op01", "date": "2025-05-16",
                "question": "Q?", "answer": "A.", "source": "https://example.com/qa.pdf",
            }],
        },
    }


def _build_dist(tmp_path):
    sets, cards, sealed, registry = copy.deepcopy(SETS), copy.deepcopy(CARDS), copy.deepcopy(SEALED), uuids.empty()
    cards["OP01"]["cards"][0]["printings"][0]["identifiers"] = {"cardmarketProductId": 777001}
    sealed["OP01"]["products"][0]["identifiers"] = {"tcgplayerProductIds": [999001], "cardmarketProductId": 888001}
    uuids.assign(sets, cards, sealed, registry)
    docs = build.outputs(sets, cards, sealed, FORMATS, DESIG, BANS, META, registry, rules=_rules_fixture())
    build.write(build.assets(docs), tmp_path)
    return registry


def test_package_builds_indexed_deterministic_sqlite_and_updates_checksums(tmp_path):
    registry = _build_dist(tmp_path)
    # Stale leftover file should never be swept into SHA256SUMS when SHA256SUMS already exists.
    (tmp_path / "Old.json").write_text("{}")
    changelog.write(uuids.empty(), registry, since=None, version=META["version"], date=META["date"], dist=tmp_path)

    written = package.package(tmp_path)
    assert written == ["opjson.sqlite.gz", "SHA256SUMS"]
    assert not (tmp_path / "opjson.sqlite").exists()

    gz_bytes = (tmp_path / "opjson.sqlite.gz").read_bytes()
    assert gz_bytes[4:8] == bytes(4) and not (gz_bytes[3] & 0x08)  # deterministic mtime=0

    # Byte-for-byte determinism across repeated runs
    package.package(tmp_path)
    assert (tmp_path / "opjson.sqlite.gz").read_bytes() == gz_bytes

    db_file = tmp_path / "check.sqlite"
    db_file.write_bytes(gzip.decompress(gz_bytes))
    con = sqlite3.connect(db_file)
    try:
        assert con.execute("SELECT COUNT(*) FROM sets").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM cards").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM printings").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM formats").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM ban_events").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM errata").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM rulings").fetchone()[0] == 1
        row = con.execute(
            "SELECT illustration_id, cardmarket_product_id, image_status FROM printings WHERE id = 'OP01-120'"
        ).fetchone()
        assert row[0] and row[1] == 777001 and row[2]
        prod_row = con.execute(
            "SELECT tcgplayer_product_id, cardmarket_product_id FROM products WHERE id = 'op01-starter'"
        ).fetchone()
        assert prod_row == (999001, 888001)
        indexes = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert {"printings_language", "printings_illustration", "printings_cardmarket",
                "printings_card", "card_legalities_format", "products_cardmarket"} <= indexes
    finally:
        con.close()

    sums = dict(
        reversed(line.split("  ", 1))
        for line in (tmp_path / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    )
    assert "opjson.sqlite.gz" in sums
    assert "Changes.json" in sums and "Changes.json.gz" in sums and "CHANGES.md" in sums
    assert "Old.json" not in sums
    for name, digest in sums.items():
        assert hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() == digest

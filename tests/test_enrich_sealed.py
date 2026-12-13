"""Tests for sealed product enrichment (tools/enrich_sealed.py) and contents.other validation."""
from __future__ import annotations

import collections
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import enrich_sealed
import opjson


def test_enrich_sealed_idempotent_on_repo_data() -> None:
    """Running enrich() on current repo sealed data produces zero diffs (already converged)."""
    sets = opjson.load_sets()
    card_files = opjson.load_cards()
    sealed_files = opjson.load_sealed()
    before = copy.deepcopy(sealed_files)
    enrich_sealed.enrich(sets, card_files, sealed_files)
    assert sealed_files == before
    status_counts = collections.Counter(
        p["contentsStatus"] for b in sealed_files.values() for p in b["products"]
    )
    assert status_counts["complete"] >= 240
    assert sum(status_counts.values()) == sum(len(b["products"]) for b in sealed_files.values())


def test_complete_sealed_validation_enforces_other_and_pool_counts() -> None:
    """opjson.validate() rejects complete status when pool or other items lack counts."""
    sets = [
        {
            "id": "OP01",
            "type": "booster",
            "releases": [{"language": "en", "name": "Romance Dawn", "source": "https://example.com"}],
        }
    ]
    files = {"OP01": {"cards": []}}

    def _check(product: dict) -> list[str]:
        return opjson.validate(sets, files, {"OP01": {"products": [product]}})

    valid_complete = {
        "id": "booster-pack",
        "set": "OP01",
        "name": "OP01 Booster Pack",
        "category": "booster_pack",
        "sources": ["https://example.com/op01"],
        "contentsStatus": "complete",
        "contents": {
            "pool": [{"set": "OP01", "count": 12}],
            "other": [{"name": "Bandai Card Sleeve", "count": 1}],
        },
    }
    assert _check(valid_complete) == []

    missing_other_count = copy.deepcopy(valid_complete)
    missing_other_count["contents"]["other"] = [{"name": "Bandai Card Sleeve"}]
    assert _check(missing_other_count), "expected error when complete sealed product has other item without count"

    missing_pool_count = copy.deepcopy(valid_complete)
    missing_pool_count["contents"]["pool"] = [{"set": "OP01"}]
    assert _check(missing_pool_count), "expected error when complete sealed product has pool item without count"

    empty_complete = copy.deepcopy(valid_complete)
    empty_complete["contents"] = {}
    assert _check(empty_complete), "complete with empty contents must fail"

import json

import sources


def test_from_cache_collects_all_upstream_sources(tmp_path):
    cache = tmp_path / ".cache"
    root = tmp_path / "repo"

    # Bandai portals (en, ja, fr, asia-en, zh-cn, ko)
    (cache / "bandai").mkdir(parents=True)
    (cache / "bandai" / "en_cardlist_series_569101.html").write_text("<html/>")
    (cache / "bandai" / "en_cardlist_series_569102.html").write_text("<html/>")
    for portal, names in (
        ("ja", ["ja_cardlist_1.html", "products_op01.html"]),
        ("fr", ["fr_cardlist_1.html"]),
        ("asia-en", ["asia_cardlist_1.html"]),
        ("zh-cn", ["details.jsonl", "series.json", "weblist.json"]),
        ("ko", ["cardlist_all.html", "page_000.html", "page_001.html"]),
    ):
        pdir = cache / "bandai" / portal
        pdir.mkdir(parents=True)
        for name in names:
            (pdir / name).write_text("{}")

    # TCGCSV
    (cache / "tcgcsv").mkdir(parents=True)
    (cache / "tcgcsv" / "68_groups.json").write_text(json.dumps({
        "results": [
            {"groupId": 1, "modifiedOn": "2026-10-01T12:00:00"},
            {"groupId": 2, "modifiedOn": "2026-11-25T08:00:00"},
        ]
    }))

    # Cardmarket
    (cache / "cardmarket").mkdir(parents=True)
    (cache / "cardmarket" / "products_singles_18.json").write_text(json.dumps({
        "createdAt": "2026-12-11T13:23:24+0100",
        "products": [{"idProduct": 1}, {"idProduct": 2}],
    }))
    (cache / "cardmarket" / "products_nonsingles_18.json").write_text(json.dumps({
        "createdAt": "2026-12-11T13:23:25+0100",
        "products": [{"idProduct": 10}],
    }))

    # Limitless
    (cache / "limitless").mkdir(parents=True)
    (cache / "limitless" / "api_cards_artists.json").write_text(json.dumps(["Artist A", "Artist B"]))

    # Rules
    (root / "rules").mkdir(parents=True)
    (root / "rules" / "rules.json").write_text(json.dumps({
        "fetchedThrough": "2026-08-28",
        "documents": [{"id": "comprehensive_rules", "updated": "2026-08-28"}],
    }))
    (root / "rules" / "errata.json").write_text(json.dumps({"updated": "2025-05-16", "entries": []}))
    (root / "rules" / "rulings.json").write_text(json.dumps({"documents": [{"id": "qa_1"}, {"id": "qa_2"}]}))

    snap = sources.from_cache(cache=cache, root=root)
    assert sources.problems(snap) == []
    assert snap["bandai"]["en"]["pages"] == 2
    assert snap["bandai"]["ja"]["pages"] == 1  # product page excluded
    assert snap["bandai"]["fr"]["pages"] == 1
    assert snap["bandai"]["asia-en"]["pages"] == 1
    assert snap["bandai"]["zh-cn"]["pages"] == 3
    assert snap["bandai"]["ko"]["pages"] == 3
    assert snap["tcgcsv"] == {"modifiedOn": "2026-11-25", "groups": 2}
    assert snap["cardmarket"] == {"fetchedThrough": "2026-12-11", "singles": 2, "nonsingles": 1}
    assert snap["limitless"]["artists"] == 2
    assert snap["rules"] == {
        "fetchedThrough": "2026-08-28",
        "comprehensiveRulesDate": "2026-08-28",
        "errataDate": "2025-05-16",
        "faqCount": 2,
    }


def test_update_from_cache_preserves_existing_entries_when_cache_is_missing(tmp_path):
    manifest_path = tmp_path / "sources.json"
    existing = {
        "bandai": {"en": {"pages": 62, "fetchedThrough": "2026-11-28"}},
        "tcgcsv": {"modifiedOn": "2026-11-25", "groups": 90},
    }
    sources.save(existing, manifest_path)

    cache = tmp_path / ".cache"
    (cache / "bandai" / "fr").mkdir(parents=True)
    (cache / "bandai" / "fr" / "fr_cardlist_1.html").write_text("<html/>")

    updated = sources.update_from_cache(cache=cache, path=manifest_path, root=tmp_path)
    assert updated["bandai"]["en"] == existing["bandai"]["en"]
    assert updated["bandai"]["fr"]["pages"] == 1
    assert updated["tcgcsv"] == existing["tcgcsv"]
    assert sources.problems(updated) == []


def test_problems_rejects_invalid_manifest():
    bad = {"bandai": {"zz": {"pages": 0, "fetchedThrough": "not-a-date"}}, "unknown": {}}
    errs = sources.problems(bad)
    assert errs
    assert any("unknown" in e for e in errs)

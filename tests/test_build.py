import copy
import gzip
import hashlib
import os
import shutil
import subprocess

import pytest

import build
import opjson
import release_schema
import uuids
import uuids_file
from test_opjson import CARDS, SETS

META = {"version": "1.2.3", "date": "2026-01-01"}
FORMATS = {"formats": [{
    "id": "standard", "name": "Standard Regulation", "region": "west",
    "allowedLanguages": ["en", "fr"],
    "deckRules": {"leaders": 1, "deckSize": 50, "donDeckSize": 10, "maxCopiesPerCardNumber": 4,
                  "colorIdentity": True, "usesBanList": True},
    "windows": [{"from": "2022-12-02", "blocks": "all", "source": "https://example.com/std"}]}]}
DESIG = {"source": "https://example.com/blocks", "designations": []}
BANS = {"events": [{"effective": "2024-06-21", "status": "banned", "cards": ["OP01-120"],
                    "source": "https://example.com/bans"}]}
SEALED = {"OP01": {"products": [{"id": "op01-starter", "set": "OP01", "category": "starter_deck", "name": "Starter",
                                 "contentsStatus": "partial", "contents": {"cards": [{"printing": "OP01-120"}]},
                                 "sources": ["https://example.com/starter"]}]}}


def stamped():
    """SETS, CARDS and SEALED with their UUIDs, and the registry that gave them."""
    sets, cards, sealed, registry = copy.deepcopy(SETS), copy.deepcopy(CARDS), copy.deepcopy(SEALED), uuids.empty()
    uuids.assign(sets, cards, sealed, registry)
    return sets, cards, sealed, registry


def outputs(sets, cards, sealed, registry, bans=BANS):
    return build.outputs(sets, cards, sealed, FORMATS, DESIG, bans, META, registry)


JSON_ASSETS = ["AllCards.json", "AllCards.schema.json", "AllPrintings.json", "AllPrintings.schema.json",
               "AllProducts.json", "AllProducts.schema.json", "AllSets.json", "AllSets.schema.json", "AllUuids.json",
               "Legality.json", "Legality.schema.json", "Uuids.json", "dataset_release.schema.json",
               "dataset_uuids.schema.json"]
RECORD_FILES = ["AllSets.json", "AllCards.json", "AllPrintings.json", "AllProducts.json"]


def test_a_build_writes_every_release_asset(tmp_path):
    build.write(build.assets(outputs(*stamped())), tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        JSON_ASSETS + [f"{name}.gz" for name in JSON_ASSETS] + ["SHA256SUMS"])


def test_the_data_files_share_one_version_and_date_and_the_record_files_say_contract_version_2():
    docs = outputs(*stamped())
    assert all(docs[name]["meta"] == {**META, "contractVersion": 2} for name in RECORD_FILES)
    assert docs["Uuids.json"]["meta"] == {**META, "uuidsVersion": 1}
    assert docs["AllUuids.json"]["meta"] == docs["Legality.json"]["meta"] == META
    assert set(docs["AllPrintings.json"]["data"]) == {"OP01-120", "OP01-120~tcg9"}
    assert docs["Legality.json"]["data"]["bans"] == BANS["events"]


def test_the_shared_schemas_ship_as_copied():
    assets = build.assets(outputs(*stamped()))
    for name in release_schema.SHARED_FILES:
        assert assets[name] == (release_schema.SHARED / name).read_bytes()


def test_a_gzip_copy_holds_the_same_bytes_and_no_time_or_file_name():
    assets = build.assets(outputs(*stamped()))
    for name in JSON_ASSETS:
        packed = assets[f"{name}.gz"]
        assert gzip.decompress(packed) == assets[name]
        assert packed[4:8] == bytes(4) and not packed[3] & 0x08  # MTIME 0, and no FNAME flag


def test_sha256sums_lists_every_other_asset_and_checks(tmp_path):
    build.write(build.assets(outputs(*stamped())), tmp_path)
    lines = (tmp_path / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    sums = dict(reversed(line.split("  ", 1)) for line in lines)
    assert sorted(sums) == sorted(p.name for p in tmp_path.iterdir() if p.name != "SHA256SUMS")
    assert all(hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() == digest for name, digest in sums.items())
    if shutil.which("sha256sum"):
        subprocess.run(["sha256sum", "--check", "--quiet", "SHA256SUMS"], cwd=tmp_path, check=True)


def git_commit(repo, path, when):
    """Commit a change to path, with committer date when and an author date that is never the answer."""
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(when, encoding="utf-8")
    env = {**os.environ, "GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": "2020-01-01T12:00:00+00:00"}
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", when],
                   env=env, check=True)


def git_repo(path):
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def test_meta_date_is_the_utc_day_of_the_last_commit_that_changed_the_data(tmp_path):
    repo = git_repo(tmp_path)
    git_commit(repo, "data/cards/OP01.json", "2026-03-01T22:30:00-05:00")  # 03:30 on 2 March in UTC
    git_commit(repo, "tools/build.py", "2026-03-05T12:00:00+00:00")  # code only: the date stays
    assert build.data_date(repo) == "2026-03-02"
    git_commit(repo, "sets/sets.json", "2026-03-06T12:00:00+00:00")
    assert build.data_date(repo) == "2026-03-06"
    git_commit(repo, "legality/bans.json", "2026-03-07T23:59:00+00:00")
    assert build.data_date(repo) == "2026-03-07"


def test_meta_date_refuses_a_history_without_a_data_commit(tmp_path):
    repo = git_repo(tmp_path)
    git_commit(repo, "tools/build.py", "2026-03-05T12:00:00+00:00")
    with pytest.raises(build.Invalid, match="no commit changed sets/, data/, legality/ or rules/"):
        build.data_date(repo)


def test_meta_date_refuses_a_shallow_clone(tmp_path):
    origin = git_repo(tmp_path / "origin")
    git_commit(origin, "data/cards/OP01.json", "2026-03-01T12:00:00+00:00")
    git_commit(origin, "tools/build.py", "2026-03-05T12:00:00+00:00")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", "--depth=1", f"file://{origin}", str(clone)], check=True)
    with pytest.raises(build.Invalid, match="shallow"):
        build.data_date(clone)


def test_invalid_legality_data_stops_the_build_before_any_file_is_written(tmp_path):
    bans = {"events": [{"effective": "2024-06-21", "status": "banned", "cards": ["OP99-999"],
                        "source": "https://example.com/bans"}]}
    with pytest.raises(build.Invalid, match="OP99-999 is not a card"):
        build.write(outputs(*stamped(), bans=bans), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_invalid_cards_stop_the_build(tmp_path):
    sets, cards, sealed, registry = stamped()
    sets[0]["id"] = "OP02"
    with pytest.raises(build.Invalid, match="not in sets.json"):
        outputs(sets, cards, sealed, registry)


def test_a_printing_carries_its_card_uuid_and_oracle_id():
    sets, cards, sealed, registry = stamped()
    printing = outputs(sets, cards, sealed, registry)["AllPrintings.json"]["data"]["OP01-120~tcg9"]
    card = cards["OP01"]["cards"][0]
    assert printing["cardUuid"] == card["uuid"] and printing["oracleId"] == card["oracleId"]
    assert printing["uuid"] == card["printings"][1]["uuid"]


def test_a_product_card_item_carries_its_printing_uuid():
    sets, cards, sealed, registry = stamped()
    product = outputs(sets, cards, sealed, registry)["AllProducts.json"]["data"]["op01-starter"]
    assert product["contents"]["cards"] == [{"printing": "OP01-120",
                                             "printingUuid": cards["OP01"]["cards"][0]["printings"][0]["uuid"]}]
    assert sealed["OP01"]["products"][0]["contents"]["cards"] == [{"printing": "OP01-120"}]  # the input is untouched


def test_outputs_include_all_uuids_and_refuse_a_wrong_uuid():
    sets, cards, sealed, registry = stamped()
    assert outputs(sets, cards, sealed, registry)["AllUuids.json"]["data"] == registry
    cards["OP01"]["cards"][0]["uuid"] = cards["OP01"]["cards"][0]["printings"][0]["uuid"]
    with pytest.raises(build.Invalid, match="card OP01-120: uuid"):
        outputs(sets, cards, sealed, registry)


def test_uuids_json_is_built_from_the_records_and_validates_against_the_shipped_schema():
    sets, cards, sealed, registry = stamped()
    docs = outputs(sets, cards, sealed, registry)
    flat = opjson.flatten(sets, cards, sealed)
    assert uuids_file.errors(docs["Uuids.json"], flat) == []
    assert docs["Uuids.json"] == uuids_file.document(flat, registry, META)
    printing = docs["Uuids.json"]["data"]["printings"][cards["OP01"]["cards"][0]["printings"][1]["uuid"]]
    assert printing == {"id": "OP01-120~tcg9", "oracleId": cards["OP01"]["cards"][0]["oracleId"]}


def test_all_uuids_json_keeps_its_shape_and_holds_the_registry_unchanged():
    registry = stamped()[3]
    docs = outputs(*stamped())
    assert docs["AllUuids.json"] == {"meta": META, "data": registry}
    assert set(docs["AllUuids.json"]["data"]) == set(uuids.KINDS)


def test_a_uuids_json_that_does_not_describe_the_records_stops_the_build(monkeypatch):
    monkeypatch.setattr(build.uuids_file, "document", lambda flat, registry, meta: {"meta": {**meta, "uuidsVersion": 1},
                                                                                 "data": {"printings": {}, "oracles": {},
                                                                                          "sets": {}, "products": {}}})
    with pytest.raises(build.Invalid, match="not in Uuids.json"):
        outputs(*stamped())


def test_build_embeds_meta_sources_and_rejects_invalid_manifest():
    manifest = {
        "bandai": {"en": {"pages": 62, "fetchedThrough": "2026-11-28"}},
        "tcgcsv": {"modifiedOn": "2026-11-25", "groups": 90},
    }
    sets, cards, sealed, registry = stamped()
    docs = build.outputs(sets, cards, sealed, FORMATS, DESIG, BANS, META, registry, sources_manifest=manifest)
    for name in (*RECORD_FILES, "Uuids.json", "AllUuids.json", "Legality.json"):
        assert docs[name]["meta"]["sources"] == manifest
    with pytest.raises(build.Invalid, match="sources.json"):
        build.outputs(sets, cards, sealed, FORMATS, DESIG, BANS, META, registry,
                      sources_manifest={"bogus": {}})


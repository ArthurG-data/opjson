import copy
import uuid

import opjson
import release_schema
import uuids
import uuids_file
from test_uuids import SETS, bandai, card, cards, minted, printing_of, product, run, sealed

META = {"version": "1.0.0", "date": "2026-12-06"}


def world():
    """One set, two cards (three printings, one of them minted from TCGplayer) and a sealed product, all stamped."""
    return run(cards(card("OP01-001", bandai("OP01-001", [1]), minted("OP01-001~tcg9", 9)),
                     card("OP01-002", bandai("OP01-002"))), sealed_=sealed(product("op01-box", 5)))


def doc_of(sets, files, sealed_, registry):
    flat = opjson.flatten(sets, files, sealed_)
    return uuids_file.document(flat, registry, META), flat


def test_the_document_validates_and_holds_the_required_kinds_and_illustrations():
    doc, flat = doc_of(*world())
    assert uuids_file.errors(doc, flat) == []
    assert doc["meta"] == {**META, "uuidsVersion": 1}
    assert set(doc) == {"meta", "data"}
    assert set(doc["data"]) == {"printings", "oracles", "sets", "products", "illustrations"}


def test_every_live_record_is_in_it_once_with_its_id_and_a_printing_with_its_oracle_id():
    sets, files, sealed_, registry = world()
    doc, _ = doc_of(sets, files, sealed_, registry)
    card1 = files["OP01"]["cards"][0]
    assert doc["data"]["sets"] == {sets[0]["uuid"]: {"id": "OP01"}}
    assert doc["data"]["products"] == {sealed_["OP01"]["products"][0]["uuid"]: {"id": "op01-box"}}
    assert doc["data"]["printings"][printing_of(files, "OP01-001~tcg9")["uuid"]] == {
        "id": "OP01-001~tcg9", "oracleId": card1["oracleId"]}
    assert len(doc["data"]["printings"]) == 3 and len(doc["data"]["oracles"]) == 2
    assert all("status" not in e for kind in doc["data"].values() for e in kind.values())


def test_an_oracles_id_is_the_card_number():
    sets, files, sealed_, registry = world()
    doc, _ = doc_of(sets, files, sealed_, registry)
    assert doc["data"]["oracles"][files["OP01"]["cards"][1]["oracleId"]] == {"id": "OP01-002"}


def test_no_uuid_is_in_two_kinds():
    doc, _ = doc_of(*world())
    seen = [u for kind in doc["data"].values() for u in kind]
    assert len(seen) == len(set(seen))


def test_an_id_a_printing_had_before_is_an_alias():
    _, files, _, registry = run(cards(card("OP01-001", minted("OP01-001~tcg9", 9))))
    old = printing_of(files, "OP01-001~tcg9")["uuid"]
    sets, files, sealed_, _ = run(cards(card("OP01-001", minted("OP01-001~tcg9b", 9))), registry)
    doc, flat = doc_of(sets, files, sealed_, registry)
    assert doc["data"]["printings"][old]["id"] == "OP01-001~tcg9b"
    assert doc["data"]["printings"][old]["aliases"] == ["OP01-001~tcg9"]
    assert uuids_file.errors(doc, flat) == []


def test_a_record_that_left_is_retired_with_its_last_id_and_oracle_and_its_cards_oracle_is_retired_too():
    _, files, _, registry = run(cards(card("OP01-001", bandai("OP01-001")), card("OP01-002", bandai("OP01-002"))))
    gone, oracle = printing_of(files, "OP01-002")["uuid"], files["OP01"]["cards"][1]["oracleId"]
    sets, files, sealed_, _ = run(cards(card("OP01-001", bandai("OP01-001"))), registry)
    doc, flat = doc_of(sets, files, sealed_, registry)
    assert doc["data"]["printings"][gone] == {"status": "retired", "successors": [], "id": "OP01-002",
                                              "oracleId": oracle}
    assert doc["data"]["oracles"][oracle] == {"status": "retired", "successors": [], "id": "OP01-002"}
    assert uuids_file.errors(doc, flat) == []


def test_a_retired_uuid_names_as_successors_the_live_uuids_its_keys_are_bridged_to():
    sets, files, sealed_, registry = world()
    dormant, other = str(uuid.uuid4()), str(uuid.uuid4())
    live = printing_of(files, "OP01-002")["uuid"]
    registry["printings"]["keys"].update({"tcgplayer:77": dormant, "tcgplayer:78": dormant})
    registry["printings"]["bridges"].update({"tcgplayer:77": live, "tcgplayer:78": dormant,
                                             f"id:OP01-770": dormant})
    registry["printings"]["keys"]["tcgplayer:79"] = other  # no bridge: retired with no successor
    doc, flat = doc_of(sets, files, sealed_, registry)
    assert doc["data"]["printings"][dormant] == {"status": "retired", "successors": [live], "id": "OP01-770"}
    assert doc["data"]["printings"][other] == {"status": "retired", "successors": []}
    assert uuids_file.errors(doc, flat) == []


def test_a_bridge_to_a_uuid_of_another_kind_is_no_successor():
    sets, files, sealed_, registry = world()
    dormant = str(uuid.uuid4())
    registry["products"]["keys"]["tcgplayer:55"] = dormant
    registry["products"]["bridges"]["tcgplayer:55"] = sets[0]["uuid"]
    doc, _ = doc_of(sets, files, sealed_, registry)
    assert doc["data"]["products"][dormant] == {"status": "retired", "successors": []}


def test_a_retired_uuid_known_only_by_bridges_takes_the_first_sorted_id_and_the_rest_as_aliases():
    sets, files, sealed_, registry = world()
    dormant = str(uuid.uuid4())
    registry["printings"]["bridges"].update({"id:OP01-900": dormant, "id:OP01-800": dormant})
    doc, _ = doc_of(sets, files, sealed_, registry)
    assert doc["data"]["printings"][dormant] == {"status": "retired", "successors": [], "id": "OP01-800",
                                                 "aliases": ["OP01-900"]}


def test_a_retired_printings_oracle_comes_from_the_oracle_bridges_when_its_card_is_gone_too():
    sets, files, sealed_, registry = world()
    dormant, oracle, card_u = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    registry["printings"]["bridges"]["id:OP01-777"] = dormant
    registry["cards"]["bridges"][f"printing:{dormant}"] = card_u
    registry["oracles"]["bridges"][f"card:{card_u}"] = oracle
    doc, _ = doc_of(sets, files, sealed_, registry)
    assert doc["data"]["printings"][dormant] == {"status": "retired", "successors": [], "id": "OP01-777",
                                                 "oracleId": oracle}


def test_building_the_document_leaves_the_registry_as_it_was():
    sets, files, sealed_, registry = world()
    before = copy.deepcopy(registry)
    doc_of(sets, files, sealed_, registry)
    assert registry == before


def test_the_check_names_a_wrong_id_a_missing_live_uuid_and_a_wrong_oracle_id():
    sets, files, sealed_, registry = world()
    doc, flat = doc_of(sets, files, sealed_, registry)
    bad = copy.deepcopy(doc)
    bad["data"]["printings"][printing_of(files, "OP01-001")["uuid"]]["id"] = "OP01-009"
    bad["data"]["printings"][printing_of(files, "OP01-002")["uuid"]]["oracleId"] = str(uuid.uuid4())
    del bad["data"]["sets"][sets[0]["uuid"]]
    found = uuids_file.errors(bad, flat)
    assert any("printing OP01-001" in e and "OP01-009" in e for e in found)
    assert any("printing OP01-002" in e and "oracleId" in e for e in found)
    assert any("set OP01" in e and "not in Uuids.json" in e for e in found)


def test_the_check_names_a_live_record_marked_retired_and_a_live_entry_no_record_has():
    sets, files, sealed_, registry = world()
    doc, flat = doc_of(sets, files, sealed_, registry)
    bad = copy.deepcopy(doc)
    bad["data"]["sets"][sets[0]["uuid"]] = {"status": "retired", "successors": []}
    stray = str(uuid.uuid4())
    bad["data"]["products"][stray] = {"id": "ghost"}
    found = uuids_file.errors(bad, flat)
    assert any("set OP01" in e and "retired" in e for e in found)
    assert any("ghost" in e and "no record has it" in e for e in found)


def test_the_check_names_a_uuid_in_two_kinds_a_successor_of_another_kind_and_an_id_listed_twice():
    sets, files, sealed_, registry = world()
    doc, flat = doc_of(sets, files, sealed_, registry)
    two = copy.deepcopy(doc)
    two["data"]["oracles"][sets[0]["uuid"]] = {"id": "x"}
    assert any(f"{sets[0]['uuid']} is in oracles and sets" in e for e in uuids_file.errors(two, flat))
    wrong = copy.deepcopy(doc)
    dormant = str(uuid.uuid4())
    wrong["data"]["sets"][dormant] = {"status": "retired", "successors": [printing_of(files, "OP01-001")["uuid"]]}
    assert any("successor" in e and dormant in e for e in uuids_file.errors(wrong, flat))
    twice = copy.deepcopy(doc)
    twice["data"]["sets"][str(uuid.uuid4())] = {"status": "retired", "successors": [], "id": "OP01"}
    assert any("id OP01 is on 2 entries of sets" in e for e in uuids_file.errors(twice, flat))


def test_the_check_validates_the_document_against_the_shipped_schema():
    sets, files, sealed_, registry = world()
    doc, flat = doc_of(sets, files, sealed_, registry)
    bad = copy.deepcopy(doc)
    bad["meta"]["uuidsVersion"] = 2
    del bad["data"]["oracles"]
    found = uuids_file.errors(bad, flat)
    assert any("uuidsVersion" in e for e in found) and any("oracles" in e for e in found)


def test_retired_illustration_names_current_live_illustration_as_successor():
    _, files1, _, registry = run(cards(card("OP01-001", bandai("OP01-001"), bandai("OP01-001~ja", language="ja"))))
    old_ja_illus = printing_of(files1, "OP01-001~ja")["illustrationId"]
    en_illus = printing_of(files1, "OP01-001")["illustrationId"]
    assert old_ja_illus != en_illus

    ja_twinned = {**bandai("OP01-001~ja", language="ja"), "twinOf": "OP01-001"}
    sets2, files2, sealed2, _ = run(cards(card("OP01-001", bandai("OP01-001"), ja_twinned)), registry)
    doc, flat = doc_of(sets2, files2, sealed2, registry)
    assert doc["data"]["illustrations"][old_ja_illus] == {"status": "retired", "successors": [en_illus]}
    assert uuids_file.errors(doc, flat) == []


def test_the_committed_registry_builds_a_document_that_passes_its_own_check():
    sets, files, sealed_ = opjson.load_sets(), opjson.load_cards(), opjson.load_sealed()
    flat = opjson.flatten(sets, files, sealed_)
    doc = uuids_file.document(flat, uuids.load(), META)
    assert uuids_file.errors(doc, flat) == []
    assert release_schema.registry()
    retired_illus = [e for e in doc["data"]["illustrations"].values() if e.get("status") == "retired"]
    assert all(e["successors"] for e in retired_illus)

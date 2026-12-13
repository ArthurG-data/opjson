import pytest

import infer_finishes as inf


def printing(pid, rarity="C", finishes=None, treatments=None, source="bandai", set_="OP01", **extra):
    p = {"id": pid, "rarity": rarity, "source": source, "set": set_, **extra}
    if finishes:
        p["finishes"] = finishes
    if treatments:
        p["treatments"] = treatments
    return p


def test_an_unpriced_common_reprint_becomes_nonfoil():
    ps = [printing("OP03-009_r1"), printing("OP02-034_r1", "UC")]
    filled = inf.infer(ps)
    assert [p["finishes"] for p in ps] == [["nonfoil"], ["nonfoil"]]
    assert filled[0] == {"printing": "OP03-009_r1", "finishes": ["nonfoil"], "rule": "plain_common_reprint"}


def test_a_japanese_common_reprint_becomes_nonfoil_too():
    ps = [printing("OP01-006_r1~ja"), printing("OP01-006_p1~ja")]
    assert [f["printing"] for f in inf.infer(ps)] == ["OP01-006_r1~ja"]
    assert "finishes" not in ps[1]


def test_other_printings_are_left_without_a_finish():
    ps = [printing("OP01-086_r1", "R"), printing("OP02-028_p1"), printing("P-001", "P", set_="P"),
          printing("OP03-009~tcg1", source="tcgplayer")]
    assert inf.infer(ps) == []
    assert not any("finishes" in p for p in ps)


def test_expanded_rules_and_twin_inheritance():
    ps = [
        printing("OP05-001_r1", treatments=["manga"]),
        printing("ST01-001", "L", set_="ST01"),
        printing("ST10-004", "C", set_="ST10"),
        printing("OP01-001", "L", set_="OP01"),
        printing("OP01-006", "C", set_="OP01"),
        printing("P-010", "P", set_="P", finishes=["foil"]),
        printing("P-010~ja", "P", set_="P", language="ja", twinOf="P-010"),
    ]
    filled = {f["printing"]: (f["finishes"], f["rule"]) for f in inf.infer(ps)}
    assert filled["OP05-001_r1"] == (["foil"], "foil_treatment")
    assert filled["ST01-001"] == (["foil"], "starter_leader")
    assert filled["ST10-004"] == (["foil"], "ultra_deck_foil")
    assert filled["OP01-001"] == (["nonfoil"], "booster_base_leader")
    assert filled["OP01-006"] == (["nonfoil"], "booster_base_common_uncommon")
    assert filled["P-010~ja"] == (["foil"], "twin_inherited")


def test_a_priced_printing_keeps_its_finish():
    ps = [printing("OP03-009_r1", finishes=["nonfoil"]), printing("OP03-010_r1", treatments=["reprint"])]
    assert [f["printing"] for f in inf.infer(ps)] == ["OP03-010_r1"]


def test_a_priced_printing_that_disagrees_stops_the_run_before_any_change():
    ps = [printing("OP03-009_r1", finishes=["foil"]), printing("OP03-010_r1")]
    with pytest.raises(inf.RuleContradicted, match="OP03-009_r1"):
        inf.infer(ps)
    assert "finishes" not in ps[1]


def test_a_rerun_keeps_the_earlier_review_entries_that_still_hold():
    ps = [printing("OP03-009_r1", finishes=["nonfoil"]), printing("OP03-010_r1", finishes=["foil"]),
          printing("OP03-011_r1")]
    earlier = [{"printing": "OP03-009_r1", "finishes": ["nonfoil"], "rule": "plain_common_reprint"},
               {"printing": "OP03-010_r1", "finishes": ["nonfoil"], "rule": "plain_common_reprint"},
               {"printing": "OP99-001_r1", "finishes": ["nonfoil"], "rule": "plain_common_reprint"}]
    filled = [{"printing": "OP03-011_r1", "finishes": ["nonfoil"], "rule": "plain_common_reprint"}]
    # OP03-010_r1 is priced foil now and OP99-001_r1 is gone: neither entry holds any more.
    assert [e["printing"] for e in inf.merge_review(earlier, filled, ps)] == ["OP03-009_r1", "OP03-011_r1"]

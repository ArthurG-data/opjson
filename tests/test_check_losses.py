import copy

import check_losses
from test_opjson import CARDS, SETS


def tally(sets=SETS, cards=CARDS, sealed=None):
    return check_losses.tally(sets, cards, sealed or {})


def big_set(n: int, artists: int) -> dict:
    printings = [{"id": f"OP01-{i:03d}", "set": "OP01", "image": "x", "source": "bandai",
                  **({"artist": "A"} if i < artists else {})} for i in range(n)]
    return {"OP01": {"cards": [{"number": p["id"], "name": "N", "names": {"en": "N"}, "printings": [p]}
                               for p in printings]}}


def test_unchanged_data_has_no_loss():
    assert check_losses.losses(tally(), tally()) == []


def test_a_set_that_loses_its_printings_is_a_loss_and_a_gain_never_is():
    base, now = check_losses.tally(SETS, big_set(100, 0), {}), check_losses.tally(SETS, big_set(90, 0), {})
    assert check_losses.losses(base, now) == ["cards: 100 -> 90 (lost 10)", "en printings in OP01: 100 -> 90 (lost 10)"]
    assert check_losses.losses(now, base) == []


def test_a_few_lost_or_a_small_share_lost_is_not_a_loss():
    # 2 of 100 is under MIN_LOSS; 4 of 100 is over MIN_LOSS but under LOSS_SHARE.
    assert check_losses.losses(check_losses.tally(SETS, big_set(100, 0), {}),
                               check_losses.tally(SETS, big_set(98, 0), {})) == []
    assert check_losses.losses(check_losses.tally(SETS, big_set(100, 0), {}),
                               check_losses.tally(SETS, big_set(96, 0), {})) == []


def test_printings_that_lose_a_field_are_a_loss():
    base, now = check_losses.tally(SETS, big_set(50, 40), {}), check_losses.tally(SETS, big_set(50, 10), {})
    assert check_losses.losses(base, now) == ["en printings in OP01 with artist: 40 -> 10 (lost 30)",
                                              "en printings with artist: 40 -> 10 (lost 30)",
                                              "printings credited to A: 40 -> 10 (lost 30)"]


def test_releases_that_lose_their_logo_are_a_loss():
    sets = copy.deepcopy(SETS)
    with_logo = [dict(s, id=f"S{i}", releases=[dict(s["releases"][0], logo={"url": "u", "source": "s"})])
                 for i, s in enumerate(sets * 5)]
    without = [dict(s, releases=[{k: v for k, v in s["releases"][0].items() if k != "logo"}]) for s in with_logo]
    assert check_losses.losses(tally(sets=with_logo), tally(sets=without)) == [
        "en releases with logo: 10 -> 0 (lost 10)"]


def test_the_data_at_head_loads_and_tallies(tmp_path):
    sets, cards, sealed = check_losses.load_at("HEAD", tmp_path)
    count = check_losses.tally(sets, cards, sealed)
    assert count["sets"] > 0 and count["cards"] > 0 and count["en printings in OP01"] > 0


def promos(**facts_by_number) -> dict:
    return {"P": {"cards": [{"number": n, "name": "N", "names": {"en": "N"}, "category": "Character", **facts,
                             "printings": [{"id": n, "set": "P", "image": "x", "source": "bandai"}]}
                            for n, facts in facts_by_number.items()]}}


def test_a_card_that_loses_a_fact_is_a_loss_even_alone():
    # import_tcgplayer once rebuilt P-160 from its TCGplayer listing, which gave it a name and nothing else. That is one
    # card of 145 in its file, under every count's threshold.
    base = promos(**{"P-160": {"cost": 2, "power": 3000, "colors": ["Yellow"]}, "P-001": {"cost": 1}})
    now = promos(**{"P-160": {"colors": ["Yellow"]}, "P-001": {"cost": 1}})
    assert check_losses.lost_facts(base, now) == ["P-160 lost cost, power"]
    assert check_losses.lost_facts(now, base) == []


def test_a_card_that_is_gone_loses_no_facts():
    # The count of a set's printings catches cards gone missing; the facts of one withdrawn card are not a loss.
    base = promos(**{"P-160": {"cost": 2}, "P-001": {"cost": 1}})
    assert check_losses.lost_facts(base, promos(**{"P-001": {"cost": 1}})) == []


def test_compare_reports_the_counts_and_the_lost_facts():
    base = promos(**{f"P-{i:03d}": {"cost": 1} for i in range(100)})
    now = promos(**{f"P-{i:03d}": {} for i in range(1)}, **{f"P-{i:03d}": {"cost": 1} for i in range(1, 90)})
    assert check_losses.compare((SETS, base, {}), (SETS, now, {})) == [
        "cards: 100 -> 90 (lost 10)", "en printings in P: 100 -> 90 (lost 10)", "P-000 lost cost"]


def test_single_set_losing_tcgplayer_or_cardmarket_ids_is_a_loss():
    def make_cards(st37_ids: bool, st37_cm: bool) -> dict:
        op01 = [{"number": f"OP01-{i:03d}", "name": "N", "names": {"en": "N"},
                 "printings": [{"id": f"OP01-{i:03d}", "set": "OP01", "image": "x", "source": "bandai",
                                "identifiers": {"tcgplayerProductIds": [i + 1], "cardmarketProductId": i + 1}}]}
                for i in range(200)]
        st37 = [{"number": f"ST37-{i:03d}", "name": "N", "names": {"en": "N"},
                 "printings": [{"id": f"ST37-{i:03d}", "set": "ST37", "image": "x", "source": "bandai",
                                **({"identifiers": {
                                    **({"tcgplayerProductIds": [1000 + i]} if st37_ids else {}),
                                    **({"cardmarketProductId": 2000 + i} if st37_cm else {}),
                                }} if (st37_ids or st37_cm) else {})}]}
                for i in range(10)]
        return {"OP01": {"cards": op01}, "ST37": {"cards": st37}}

    base = check_losses.tally(SETS, make_cards(True, True), {})
    lost_tcg = check_losses.tally(SETS, make_cards(False, True), {})
    lost_cm = check_losses.tally(SETS, make_cards(True, False), {})
    assert check_losses.losses(base, lost_tcg) == ["en printings in ST37 with a TCGplayer product: 10 -> 0 (lost 10)"]
    assert check_losses.losses(base, lost_cm) == ["en printings in ST37 with a Cardmarket product: 10 -> 0 (lost 10)"]

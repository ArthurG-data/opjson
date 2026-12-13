import build
import check_blocks
import legality
import release_schema
from test_build import stamped

FORMATS = {"formats": [{"id": "standard", "windows": [
    {"from": "2022-12-02", "to": "2026-03-31", "blocks": "all"},
    {"from": "2026-04-01", "to": "2027-03-31", "minBlock": 2, "maxBlock": 5}]}]}
STD = FORMATS["formats"][0]
DESIG = {"designations": [
    {"kind": "always", "from": "2026-04-01", "cards": ["OP01-120"]},
    {"kind": "block", "block": "4", "from": "2026-04-01", "to": "2029-03-31", "cards": ["OP01-039"]},
    {"kind": "reprinted", "from": "2026-04-01", "cards": ["OP01-016"]}]}
BANS = {"events": [
    {"effective": "2024-06-21", "status": "banned", "cards": ["OP05-041"]},
    {"effective": "2025-08-30", "status": "legal", "cards": ["OP05-041"]},
    {"effective": "2025-08-30", "status": "banned", "pairs": [["OP11-040", "OP11-067"]]}]}


def legal(number, block, as_of, card_blocks=None, bans=BANS):
    state = legality.ban_state(bans, as_of)
    return legality.printing_legality({"card": number, "block": block}, card_blocks or [block], DESIG, STD, state,
                                      as_of)


def test_ban_replay_bans_then_unbans():
    assert legal("OP05-041", "2", "2025-01-01") == "banned"
    assert legal("OP05-041", "2", "2025-09-01") == "legal"
    assert legality.ban_state(BANS, "2025-09-01").pairs == {frozenset(("OP11-040", "OP11-067"))}


def test_block_window_after_rotation():
    assert legal("OP02-001", "1", "2026-03-31") == "legal"  # before the block system everything is allowed
    assert legal("OP02-001", "1", "2026-04-01") == "not_legal"
    assert legal("OP05-001", "2", "2026-04-01") == "legal"
    assert legal("OP02-001", "X", "2026-04-01") == "legal"


def test_designations_override_the_printed_block():
    assert legal("OP01-120", "1", "2026-04-01") == "legal"          # super parallel rare number
    assert legal("OP01-039", "1", "2026-04-01") == "legal"          # treated as block 4
    assert legal("OP01-016", "1", "2026-04-01", ["1", "3"]) == "legal"  # reprinted with a newer block
    assert legal("OP01-016", "1", "2026-04-01", ["1"]) == "not_legal"


def test_bandai_page_parser_reads_lists_and_pairs():
    page = ("Cards with Active Restrictions <h3>Banned Cards</h3><ul><li><a href='?freewords=OP06-047'>x</a></li>"
            "</ul><h3>Restricted Cards</h3><p>none</p><h3>Banned Pair Cards</h3>"
            "<ul><li><a href='?freewords=OP11-040'></a></li><li><a href='?freewords=OP11-067'></a></li></ul>"
            "<ul><li><a href='?freewords=OP11-040'></a></li><li><a href='?freewords=OP08-069'></a></li></ul>"
            "Banned/Restricted Cards effective from April 1, 2026")
    page = page.replace("'", '"')
    state = legality.bandai_current(page)
    assert state.status == {"OP06-047": "banned"}
    assert state.pairs == {frozenset(("OP11-040", "OP11-067")), frozenset(("OP11-040", "OP08-069"))}


def test_bandai_jp_page_parser_reads_lists_and_pairs():
    page = (
        "<h3>施行済みの禁止・制限カード</h3>"
        "<h4>禁止カード</h4><ul><li><a href='?freewords=OP06-047'>プリン</a></li>"
        "<li><a href='?freewords=OP14-020'>ミホーク</a></li></ul>"
        "<h4>制限カード</h4><p>該当カード無し</p>"
        "<h4>禁止ペア</h4>"
        "<ul><li><a href='?freewords=OP07-115'>x</a></li><li><a href='?freewords=EB04-058'>y</a></li></ul>"
        "<ul><li><a href='?freewords=EB05-001'>a</a></li><li><a href='?freewords=OP13-001'>b</a></li></ul>"
        "<div class='opcg-button-list'><a href='archive.html'>archive</a></div>"
    ).replace("'", '"')
    state = legality.bandai_current_jp(page)
    assert state.status == {"OP06-047": "banned", "OP14-020": "banned"}
    assert state.pairs == {frozenset(("OP07-115", "EB04-058")), frozenset(("EB05-001", "OP13-001"))}


def test_validate_flags_unknown_cards_and_overlapping_windows():
    bad = {"formats": [{"id": "s", "windows": [{"from": "2026-01-01", "to": "2026-12-31", "blocks": "all"},
                                               {"from": "2026-06-01", "blocks": "all"}]}]}
    errors = legality.validate(bad, DESIG, BANS, {"OP01-120", "OP01-039", "OP01-016", "OP05-041", "OP11-040"})
    assert any("overlap" in e for e in errors)
    assert any("OP11-067 is not a card" in e for e in errors)


def test_real_legality_files_pass_schema_and_have_five_official_formats():
    formats, designations, bans = legality.load()
    assert legality.schema_errors(formats, designations, bans) == []
    by_id = {f["id"]: f for f in formats["formats"]}
    assert set(by_id) == {"standard", "extra", "east_standard", "east_extra", "sealed"}
    assert by_id["standard"]["allowedLanguages"] == ["en", "fr"]
    assert by_id["east_standard"]["allowedLanguages"] == ["ja", "en"]
    assert set(by_id["sealed"]["allowedLanguages"]) == {"en", "ja", "fr", "zh-cn", "ko"}
    legality_doc = {
        "meta": {"version": "0.6.0-dev", "date": "2026-12-13"},
        "data": {
            "formats": formats["formats"],
            "blockDesignations": [{"source": designations["source"], **d} for d in designations["designations"]],
            "bans": bans["events"],
        },
    }
    assert release_schema.legality_errors(legality_doc) == []


def test_real_east_and_west_historical_ban_dates_and_active_state():
    formats, _, bans = legality.load()
    by_id = {f["id"]: f for f in formats["formats"]}
    west, east, sealed = by_id["standard"], by_id["east_standard"], by_id["sealed"]

    # OP02-024 (Moby Dick) was banned in Japan on 2023-04-01, West on 2023-12-08.
    assert legality.ban_state(bans, "2023-05-01", east).status.get("OP02-024") == "banned"
    assert legality.ban_state(bans, "2023-05-01", west).status.get("OP02-024") is None

    # Late-2023 West-only red restrictions/bans never applied in Japan.
    assert legality.ban_state(bans, "2023-12-02", west).status.get("OP01-016") == "banned"
    assert legality.ban_state(bans, "2023-12-02", east).status.get("OP01-016") is None

    # OP05-041 (Sakazuki) banned East 2024-04-01, West 2024-06-21.
    assert legality.ban_state(bans, "2024-05-01", east).status.get("OP05-041") == "banned"
    assert legality.ban_state(bans, "2024-05-01", west).status.get("OP05-041") is None

    # [OP07-115, EB04-058] East effective 2026-05-01.
    assert frozenset(("OP07-115", "EB04-058")) in legality.ban_state(bans, "2026-05-01", east).pairs
    assert frozenset(("OP07-115", "EB04-058")) not in legality.ban_state(bans, "2026-05-01", west).pairs

    # [EB05-001, OP13-001] West effective 2026-11-27, East effective 2026-11-28.
    assert frozenset(("EB05-001", "OP13-001")) in legality.ban_state(bans, "2026-11-27", west).pairs
    assert frozenset(("EB05-001", "OP13-001")) not in legality.ban_state(bans, "2026-11-27", east).pairs
    assert frozenset(("EB05-001", "OP13-001")) in legality.ban_state(bans, "2026-11-28", east).pairs

    # Sealed ignores the ban list.
    assert legality.ban_state(bans, "2026-12-13", sealed).status == {}
    assert legality.ban_state(bans, "2026-12-13", sealed).pairs == set()

    # Current active state matches across East and West (6 banned cards, 5 banned pairs).
    west_now = legality.ban_state(bans, "2026-12-13", west)
    east_now = legality.ban_state(bans, "2026-12-13", east)
    assert west_now == east_now
    assert set(west_now.status) == {"OP06-116", "ST10-001", "OP06-086", "OP03-040", "OP06-047", "OP14-020"}
    assert len(west_now.pairs) == 5


def test_real_block_designations_nov_2026_and_language_legality():
    formats, designations, bans = legality.load()
    flat = {
        "cards": {
            "OP01-001": {},      # Block 1, rotated out of Standard
            "OP18-031": {},      # Nov 2026 'always' designation
            "OP01-039": {},      # Treated as Block 4 through 2029-03-31
            "OP06-047": {},      # Banned card
            "OP11-040": {},      # Active banned pair partner
            "P-999": {},         # JP-only promo (no EN/FR printing)
            "DON": {},           # DON!! card
        },
        "printings": {
            "OP01-001": {"id": "OP01-001", "card": "OP01-001", "block": "1"},
            "OP01-001~fr": {"id": "OP01-001~fr", "card": "OP01-001", "language": "fr", "block": "1"},
            "OP01-001~ja": {"id": "OP01-001~ja", "card": "OP01-001", "language": "ja", "block": "1"},
            "OP01-001~ko": {"id": "OP01-001~ko", "card": "OP01-001", "language": "ko", "block": "1"},
            "OP18-031": {"id": "OP18-031", "card": "OP18-031", "block": "1"},
            "OP01-039": {"id": "OP01-039", "card": "OP01-039", "block": "1"},
            "OP06-047": {"id": "OP06-047", "card": "OP06-047", "block": "2"},
            "OP06-047~ja": {"id": "OP06-047~ja", "card": "OP06-047", "language": "ja", "block": "2"},
            "OP11-040": {"id": "OP11-040", "card": "OP11-040", "block": "3"},
            "P-999~ja": {"id": "P-999~ja", "card": "P-999", "language": "ja", "block": "4"},
            "DON~tcg1": {"id": "DON~tcg1", "card": "DON"},
        },
    }
    c_leg, c_pairs, p_leg = legality.compute_legalities(flat, formats, designations, bans, "2026-12-13")

    # Block 1 rotated out of Standard / East Standard, still legal in Extra / East Extra.
    assert p_leg["OP01-001"] == {"standard": "not_legal", "extra": "legal", "east_standard": "not_legal",
                                 "east_extra": "legal", "sealed": "legal"}
    # French printing legal in West Extra, not legal in East formats.
    assert p_leg["OP01-001~fr"]["extra"] == "legal"
    assert p_leg["OP01-001~fr"]["east_extra"] == "not_legal"
    # Japanese printing legal in East Extra, not legal in West formats.
    assert p_leg["OP01-001~ja"]["east_extra"] == "legal"
    assert p_leg["OP01-001~ja"]["extra"] == "not_legal"
    # Korean printing legal in Sealed only among the 5 formats.
    assert p_leg["OP01-001~ko"] == {"standard": "not_legal", "extra": "not_legal", "east_standard": "not_legal",
                                    "east_extra": "not_legal", "sealed": "legal"}

    # Nov 2026 'always' designation and Block-4 designation stay legal in Standard.
    assert c_leg["OP18-031"]["standard"] == "legal"
    assert c_leg["OP01-039"]["standard"] == "legal"

    # Banned card is banned in constructed formats and legal in Sealed.
    assert c_leg["OP06-047"] == {"standard": "banned", "extra": "banned", "east_standard": "banned",
                                 "east_extra": "banned", "sealed": "legal"}
    assert p_leg["OP06-047~ja"]["standard"] == "not_legal"
    assert p_leg["OP06-047~ja"]["east_standard"] == "banned"

    # JP-only card is legal in East Standard, not_legal in West Standard.
    assert c_leg["P-999"]["east_standard"] == "legal"
    assert c_leg["P-999"]["standard"] == "not_legal"

    # DON!! is legal in West/East/Sealed for an EN printing.
    assert p_leg["DON~tcg1"]["standard"] == "legal"
    assert p_leg["DON~tcg1"]["east_standard"] == "legal"

    # Banned pair partners emitted symmetrically.
    assert c_pairs["OP11-040"] == ["OP08-069", "OP11-067"]
    assert "OP01-001" not in c_pairs


def test_build_outputs_attaches_precomputed_legalities_and_banned_pairs():
    sets, cards, sealed, registry = stamped()
    formats = {"formats": [{
        "id": "standard", "name": "Standard", "region": "west", "allowedLanguages": ["en", "fr"],
        "deckRules": {"leaders": 1, "deckSize": 50, "donDeckSize": 10, "colorIdentity": True, "usesBanList": True},
        "windows": [{"from": "2022-12-02", "blocks": "all", "source": "https://example.com/std"}],
    }]}
    desig = {"source": "https://example.com/blocks", "designations": []}
    bans = {"events": [{"effective": "2024-06-21", "status": "banned", "cards": ["OP01-120"],
                        "source": "https://example.com/bans"}]}
    docs = build.outputs(sets, cards, sealed, formats, desig, bans, {"version": "0.6.0-dev", "date": "2026-12-13"},
                         registry)
    assert "Legality.schema.json" in docs
    assert docs["AllCards.json"]["data"]["OP01-120"]["legalities"] == {"standard": "banned"}
    assert docs["AllPrintings.json"]["data"]["OP01-120"]["legalities"] == {"standard": "banned"}


def test_fill_missing_blocks_propagates_safely_without_guessing_multi_block_promos():
    files = {
        "OP01": {"cards": [
            {"number": "OP01-001", "printings": [
                {"id": "OP01-001", "set": "OP01", "block": "1"},
                {"id": "OP01-001~tcg1", "set": "OP01-PRE", "artOf": "OP01-001"},
                {"id": "OP01-001~tcg2", "set": "P"},
            ]},
            {"number": "OP01-002", "printings": [
                {"id": "OP01-002", "set": "OP01", "block": "1"},
                {"id": "OP01-002_p1", "set": "P", "block": "4"},
                {"id": "OP01-002~tcg3", "set": "P"},  # ambiguous: card has EN blocks 1 and 4, set P ignored
            ]},
        ]},
        "DON": {"cards": [{"number": "DON", "printings": [{"id": "DON~tcg1", "set": "OP01"}]}]},
    }
    stats, still = check_blocks.fill_missing_blocks(files, refs=None)
    by_id = {p["id"]: p for c in files["OP01"]["cards"] for p in c["printings"]}
    assert by_id["OP01-001~tcg1"]["block"] == "1"
    assert by_id["OP01-001~tcg2"]["block"] == "1"
    assert "block" not in by_id["OP01-002~tcg3"]
    assert still == ["OP01-002~tcg3"]
    assert stats["chain"] == 1 and stats["card_lang"] == 1
    assert "block" not in files["DON"]["cards"][0]["printings"][0]

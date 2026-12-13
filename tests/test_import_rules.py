import copy

import pytest
from jsonschema import Draft202012Validator, FormatChecker

import bandai
import build
import import_rules
import import_texts
import opjson
import release_schema
from test_build import BANS, DESIG, FORMATS, META, stamped

SAMPLE_RULES_DOC = {
    "fetchedThrough": "2026-08-28",
    "source": "https://en.onepiece-cardgame.com/rules/",
    "coreRules": import_rules.CORE_RULES,
    "documents": [
        {
            "id": "comprehensive_rules",
            "title": "Comprehensive Rules",
            "url": "https://en.onepiece-cardgame.com/pdf/rule_comprehensive.pdf?20260828",
            "language": "en",
            "updated": "2026-08-28",
        }
    ],
    "languageRules": import_rules.LANGUAGE_RULES,
}

SAMPLE_ERRATA_DOC = {
    "updated": "2024-06-21",
    "source": "https://en.onepiece-cardgame.com/rules/errata_card/",
    "entries": [
        {
            "card": "OP01-120",
            "name": "Shanks",
            "set": "OP01",
            "date": "2024-06-21",
            "kind": "text",
            "before": "[Rush] Old text.",
            "after": "[Rush] Corrected text.",
            "source": "https://en.onepiece-cardgame.com/rules/errata_card/#errata_1",
        }
    ],
}

SAMPLE_RULINGS_DOC = {
    "fetchedThrough": "2026-08-28",
    "source": "https://en.onepiece-cardgame.com/rules/faq/",
    "documents": [
        {
            "id": "qa_rules",
            "title": "General Rules Q&A",
            "updated": "2026-08-28",
            "url": "https://en.onepiece-cardgame.com/pdf/qa_rules.pdf",
        },
        {
            "id": "qa_op01",
            "title": "OP-01 Q&A",
            "set": "OP01",
            "updated": "2026-08-28",
            "url": "https://en.onepiece-cardgame.com/pdf/qa_op01.pdf",
        },
    ],
    "rulings": [
        {
            "id": "qa_rules-001",
            "category": "Basic Rules",
            "document": "qa_rules",
            "date": "2026-08-28",
            "question": "Is there a hand size limit?",
            "answer": "No, there is not.",
            "source": "https://en.onepiece-cardgame.com/pdf/qa_rules.pdf",
        },
        {
            "id": "qa_op01-001",
            "card": "OP01-120",
            "document": "qa_op01",
            "date": "2026-08-28",
            "question": "Can Shanks attack on the turn it is played?",
            "answer": "Yes, because it has [Rush].",
            "source": "https://en.onepiece-cardgame.com/pdf/qa_op01.pdf",
        },
    ],
}


def sample_rules() -> dict[str, dict]:
    return {
        "rules": copy.deepcopy(SAMPLE_RULES_DOC),
        "errata": copy.deepcopy(SAMPLE_ERRATA_DOC),
        "rulings": copy.deepcopy(SAMPLE_RULINGS_DOC),
    }


def test_parse_rule_documents_and_errata_and_faq():
    rules_html = """
    <a href="/pdf/rule_comprehensive.pdf?20260828">Comp</a>
    <a href="/pdf/rule_overview_sheet_fr.pdf?20250401">FR</a>
    """
    docs = import_rules.parse_rule_documents(rules_html)
    assert [d["id"] for d in docs] == ["comprehensive_rules", "overview_fr"]
    assert docs[0]["updated"] == "2026-08-28"
    assert docs[1]["language"] == "fr"

    errata_html = """
    <h4>May 16, 2025</h4>
    <div id="errata_15" class="detailCol">
      <h5>OP07-097 Vegapunk</h5>
      <dl><dt>Before:</dt><dd>Old<br>Line</dd><dt>After:</dt><dd>New<br>Line</dd></dl>
    </div>
    """
    entries = import_rules.parse_errata(errata_html)
    assert len(entries) == 1
    assert entries[0]["card"] == "OP07-097"
    assert entries[0]["date"] == "2025-05-16"
    assert entries[0]["before"] == "Old\nLine"
    assert entries[0]["after"] == "New\nLine"
    assert entries[0]["source"].endswith("#errata_15")

    faq_html = """
    <a href="/pdf/qa_rules.pdf?20260828"><h4>General Rules Q&amp;A</h4><time datetime="2026-08-28"></time></a>
    <a href="/pdf/qa_op01.pdf"><h4>OP01 FAQ</h4><time datetime="2025-01-10"></time></a>
    """
    faq_docs = import_rules.parse_faq_documents(faq_html)
    assert [d["id"] for d in faq_docs] == ["qa_rules", "qa_op01"]
    assert "set" not in faq_docs[0]
    assert faq_docs[1]["set"] == "OP01"


def test_join_words_strips_br_tags_into_newlines():
    words = [(10.0, 10.0, "Yes,<br>Place"), (10.0, 60.0, "the"), (10.0, 80.0, "card.")]
    assert import_rules._join_words(words) == "Yes,\nPlace the card."


def test_validate_rules_catches_unknown_cards_and_documents():
    rules = sample_rules()
    assert opjson.validate_rules(rules, {"OP01-120"}) == []

    bad_card = sample_rules()
    bad_card["errata"]["entries"][0]["card"] = "OP99-999"
    assert any("OP99-999" in e for e in opjson.validate_rules(bad_card, {"OP01-120"}))

    bad_doc = sample_rules()
    bad_doc["rulings"]["rulings"][0]["document"] = "qa_missing"
    assert any("qa_missing" in e for e in opjson.validate_rules(bad_doc, {"OP01-120"}))


def test_build_outputs_emits_and_validates_all_rules_and_schema():
    sets, cards, sealed, registry = stamped()
    docs = build.outputs(sets, cards, sealed, FORMATS, DESIG, BANS, META, registry, rules=sample_rules())
    assert "AllRules.json" in docs
    assert "AllRules.schema.json" in docs
    assert docs["AllRules.json"]["meta"] == META
    validator = Draft202012Validator(docs["AllRules.schema.json"], format_checker=FormatChecker())
    assert list(validator.iter_errors(docs["AllRules.json"])) == []

    bad = sample_rules()
    bad["rulings"]["rulings"][1]["card"] = "OP99-999"
    with pytest.raises(build.Invalid, match="OP99-999"):
        build.outputs(sets, cards, sealed, FORMATS, DESIG, BANS, META, registry, rules=bad)


def test_apply_texts_enriches_oracle_text_asia_en_corrections_and_pre_errata_printed_text():
    sets = [
        {"id": "OP01", "type": "booster", "releases": [{"language": "en", "name": "OP01", "releaseDate": "2022-12-02"}]},
        {"id": "PRB01", "type": "premium_booster", "releases": [{"language": "en", "name": "PRB01", "releaseDate": "2024-11-08"}]},
    ]
    files = {
        "OP01": {
            "cards": [
                {
                    "number": "OP01-120",
                    "name": "Shanks",
                    "names": {"en": "Shanks", "ja": "シャンクス"},
                    "category": "Character",
                    "attributes": ["Slash"],
                    "printings": [
                        {"id": "OP01-120", "set": "OP01", "image": "https://example.com/1.png", "source": "bandai"},
                        {"id": "OP01-120_r1", "set": "PRB01", "image": "https://example.com/2.png", "source": "bandai"},
                        {"id": "OP01-120~ja", "language": "ja", "set": "OP01", "image": "https://example.com/3.png", "source": "bandai"},
                    ],
                },
                {
                    "number": "OP01-999",
                    "name": "テスト",
                    "names": {"ja": "テスト"},
                    "category": "Event",
                    "printings": [
                        {"id": "OP01-999~ja", "language": "ja", "set": "OP01", "image": "https://example.com/4.png", "source": "bandai"},
                    ],
                },
            ]
        }
    }
    en_p = bandai.Printing("OP01-120", "OP01-120", None, None, "SEC", "Character", "Shanks", "", "569101", None,
                           effect="[Rush] Corrected text.")
    ja_p = bandai.Printing("OP01-120", "OP01-120", None, None, "SEC", "Character", "シャンクス", "", "550101", None,
                           effect="【速攻】テキスト")
    aen_p = bandai.Printing("OP01-999", "OP01-999", None, None, "C", "Event", "Test Event", "", "556101", None,
                            effect="[Main] Draw 1 card.", trigger="[Trigger] Draw 1 card.")
    corrections = {"OP01-120": {"facts": {"attributes": ["Ranged"]}}}

    stats = import_texts.apply_texts(
        sets,
        files,
        en_cards={"OP01-120": en_p},
        ja_cards={"OP01-120": ja_p},
        asia_en_cards={"OP01-999": aen_p},
        corrections=corrections,
        errata_doc=SAMPLE_ERRATA_DOC,
    )
    shanks, east_card = files["OP01"]["cards"]
    assert shanks["attributes"] == ["Ranged"]
    assert shanks["texts"] == {"en": {"effect": "[Rush] Corrected text."}, "ja": {"effect": "【速攻】テキスト"}}
    assert shanks["keywords"] == ["Rush"]
    # OP01 released 2022-12-02 < erratum 2024-06-21 -> gets pre-errata printedText
    assert shanks["printings"][0]["printedText"] == "[Rush] Old text."
    # PRB01 released 2024-11-08 > erratum 2024-06-21 -> printed with corrected text
    assert "printedText" not in shanks["printings"][1]
    # JA printing -> not annotated with English erratum
    assert "printedText" not in shanks["printings"][2]

    # East-only card gets official EN name and text from Asia-EN
    assert east_card["name"] == "Test Event"
    assert east_card["names"] == {"ja": "テスト", "en": "Test Event"}
    assert east_card["texts"]["en"] == {"effect": "[Main] Draw 1 card.", "trigger": "[Trigger] Draw 1 card."}
    assert east_card["keywords"] == ["Main", "Trigger"]
    assert stats["names_en_from_asia_en"] == 1
    assert stats["texts_en_from_asia_en"] == 1
    assert stats["facts_corrected"] == 1
    assert stats["printings_with_printed_text"] == 1

"""Tests for 5-language support (en, ja, fr, zh-cn, ko), Asia-EN enrichment, and AllTranslations.json."""
from __future__ import annotations

import copy

import bandai
import build
import build_translations
import import_bandai_cn
import import_bandai_kr
import import_bandai_lang
import opjson
import uuids

FR_SAMPLE_HTML = """
<select id="series">
  <option value="622101">BOOSTER -ROMANCE DAWN- [OP-01]</option>
  <option value="622901">Cartes promotionnelles</option>
</select>
<dl class="modalCol" id="OP01-001">
  <div class="infoCol"><span>OP01-001</span> | <span>L</span> | <span>LEADER</span></div>
  <div class="cardName">Roronoa Zoro</div>
  <div class="frontCol"><img data-src="../images/cardlist/card/OP01-001.png?251010"></div>
  <div class="cost"><h3>Vie</h3>5</div>
  <div class="attribute"><h3>Attribut</h3><i>Tranche</i></div>
  <div class="power"><h3>Puissance</h3>5000</div>
  <div class="counter"><h3>Contre</h3>-</div>
  <div class="color"><h3>Couleur</h3>Rouge</div>
  <div class="block"><h3>Bloc</h3>1</div>
  <div class="feature"><h3>Type</h3>Supernovae/Équipage de Chapeau de Paille</div>
  <div class="text"><h3>Effet</h3>[DON!! x1] [Votre tour] Tous vos Personnages gagnent +1000&amp;apos; de puissance.</div>
  <div class="trigger"><h3>Déclenchement</h3>-</div>
  <div class="getInfo"><h3>Obtention</h3>-ROMANCE DAWN- [OP01]</div>
</dl>
<dl class="modalCol" id="OP01-006_p1">
  <div class="infoCol"><span>OP01-006</span> | <span>SP SEC</span> | <span>PERSONNAGE</span></div>
  <div class="cardName">Otama</div>
  <div class="frontCol"><img data-src="../images/cardlist/card/OP01-006_p1.png"></div>
  <div class="cost"><h3>Coût</h3>1</div>
  <div class="attribute"><h3>Attribut</h3><i>Spécial</i></div>
  <div class="power"><h3>Puissance</h3>0</div>
  <div class="counter"><h3>Contre</h3>2000</div>
  <div class="color"><h3>Couleur</h3>Rouge</div>
  <div class="block"><h3>Bloc</h3>1</div>
  <div class="feature"><h3>Type</h3>Pays des Wa</div>
  <div class="text"><h3>Effet</h3>[En jeu] Donnez jusqu'à 1 Personnage adverse -2000.</div>
  <div class="getInfo"><h3>Obtention</h3>-ROMANCE DAWN- [OP01]</div>
</dl>
"""

FR_PRODUCTS_HTML = """
<ul>
  <li class="linkListColBox" data-cat="boosters">
    <a href="https://fr.onepiece-cardgame.com/products/op01.html" class="linkListColItem">
      <div class="linkListColDetail">
        <h4 class="linkListColTitle">BOOSTER -ROMANCE DAWN- [OP-01]</h4>
        <p class="linkListColDate"><span class="head">Date de sortie</span><time class="newsDate" datetime="">20 novembre 2026</time></p>
      </div>
    </a>
  </li>
</ul>
"""

KR_SAMPLE_HTML = """
<select>
  <option value="all">전체</option>
  <option value="[OPK-01] 부스터 팩 ROMANCE DAWN">[OPK-01] 부스터 팩 ROMANCE DAWN</option>
</select>
<div class="card_sch_list">
  <button class="item">
    <img class="image" src="/fileDownload?downname=abc123" alt="image">
    <p class="cardGet">[OPK-01] 부스터 팩 ROMANCE DAWN
    <p class="cardType">리더
    <p class="cardColor">적색
    <p class="life">5
    <p class="cardPoint">초신성/밀짚모자 일당
    <p class="cardCounter">-
    <p class="cardTrigger">
    <p class="cardAttr">참격
    <p class="power">5000
    <p class="cardNumber">OP01-001
    <p class="rarity">L
    <p class="cardText">【두웅!!×1】【자신의 턴 중】자신의 모든 캐릭터의 파워 +1000.
    <p class="blockNumber">1
    <p class="cardName">롤로노아 조로
  </button>
  <button class="item">
    <img class="image" src="/fileDownload?downname=def456" alt="image">
    <p class="cardGet">【프로모션】 프로모션 팩 Vol.1
    <p class="cardType">
    <p class="cardColor">적색,녹색,다색
    <p class="life">4
    <p class="cardPoint">초신성
    <p class="cardCounter">-
    <p class="cardTrigger">
    <p class="cardAttr">참격/특수
    <p class="power">5000
    <p class="cardNumber">OP01-001_P1
    <p class="rarity">L
    <p class="cardText">테스트 효과
    <p class="blockNumber">1
    <p class="cardName">롤로노아 조로
  </button>
</div>
"""


def _base_dataset() -> tuple[list[dict], dict[str, dict]]:
    sets = [
        {
            "id": "OP01",
            "type": "booster",
            "bandaiSeriesId": "569101",
            "block": "1",
            "releases": [
                {
                    "language": "en",
                    "name": "ROMANCE DAWN",
                    "releaseDate": "2022-12-02",
                    "source": "https://en.onepiece-cardgame.com/cardlist/?series=569101",
                }
            ],
        },
        {
            "id": "P",
            "type": "promo",
            "releases": [
                {
                    "language": "en",
                    "name": "Promotion Cards",
                    "source": "https://en.onepiece-cardgame.com/cardlist/?series=569901",
                }
            ],
        },
    ]
    files = {
        "OP01": {
            "cards": [
                {
                    "number": "OP01-001",
                    "name": "Roronoa Zoro",
                    "names": {"en": "Roronoa Zoro"},
                    "category": "Leader",
                    "life": 5,
                    "power": 5000,
                    "attributes": ["Slash"],
                    "colors": ["Red"],
                    "types": ["Supernovas", "Straw Hat Crew"],
                    "printings": [
                        {
                            "id": "OP01-001",
                            "set": "OP01",
                            "rarity": "L",
                            "block": "1",
                            "image": "https://en.onepiece-cardgame.com/images/cardlist/card/OP01-001.png",
                            "source": "bandai",
                            "finishes": ["foil"],
                        }
                    ],
                },
                {
                    "number": "OP01-006",
                    "name": "Otama",
                    "names": {"en": "Otama"},
                    "category": "Character",
                    "cost": 1,
                    "power": 0,
                    "counter": 2000,
                    "attributes": ["Special"],
                    "colors": ["Red"],
                    "types": ["Land of Wano"],
                    "printings": [
                        {
                            "id": "OP01-006_p1",
                            "set": "OP01",
                            "rarity": "SP CARD",
                            "block": "1",
                            "image": "https://en.onepiece-cardgame.com/images/cardlist/card/OP01-006_p1.png",
                            "source": "bandai",
                            "finishes": ["foil"],
                        }
                    ],
                },
            ]
        }
    }
    return sets, files


def test_bandai_fr_parsing_and_dates() -> None:
    series = bandai.parse_series(FR_SAMPLE_HTML, "fr")
    assert [s.series_id for s in series] == ["622101", "622901"]
    assert series[0].code == "OP-01"
    cards = bandai.parse_cards(FR_SAMPLE_HTML, "622101", "fr")
    assert len(cards) == 2
    assert cards[0].category == "Leader"
    assert cards[0].facts["life"] == 5
    assert cards[0].facts["colors"] == ["Red"]
    assert cards[0].facts["attributes"] == ["Slash"]
    assert "&apos;" not in (cards[0].effect or "")
    assert cards[1].rarity == "SP CARD"
    assert cards[1].category == "Character"

    assert bandai.parse_fr_date("20 novembre 2026") == "2026-11-20"
    assert bandai.parse_fr_date("28 août 2026") == "2026-08-28"
    assert bandai.parse_fr_product_dates(FR_PRODUCTS_HTML) == {"OP01": "2026-11-20"}


def test_merge_fr_and_asia_en() -> None:
    sets, files = _base_dataset()
    series = bandai.parse_series(FR_SAMPLE_HTML, "fr")
    printings = bandai.parse_cards(FR_SAMPLE_HTML, "622101", "fr")
    stats = import_bandai_lang.merge_fr(sets, files, series, printings, dates={"OP01": "2026-11-20"})
    assert stats["printings"] == 2
    assert stats["twins"] == 2
    fr_rel = next(r for r in sets[0]["releases"] if r["language"] == "fr")
    assert fr_rel["releaseDate"] == "2026-11-20"
    assert fr_rel["bandaiSeriesId"] == "622101"
    assert opjson.validate(sets, files) == []

    # Asia-EN fills official EN name, text, keywords, and ASCII types on a JP-only card.
    jp_only = {
        "OP14": {
            "cards": [
                {
                    "number": "OP14-001",
                    "name": "モンキー・D・ルフィ",
                    "names": {"ja": "モンキー・D・ルフィ"},
                    "category": "Leader",
                    "types": ["麦わらの一味"],
                    "printings": [
                        {
                            "id": "OP14-001~ja",
                            "language": "ja",
                            "set": "OP01",
                            "rarity": "L",
                            "image": "https://www.onepiece-cardgame.com/images/cardlist/card/OP14-001.png",
                            "source": "bandai",
                        }
                    ],
                }
            ]
        }
    }
    asia_p = bandai.Printing(
        printing_id="OP14-001",
        number="OP14-001",
        variant_kind=None,
        variant_n=None,
        rarity="L",
        category="Leader",
        name="Monkey.D.Luffy",
        image="https://asia-en.onepiece-cardgame.com/images/cardlist/card/OP14-001.png",
        series_id="556114",
        card_set="OP14",
        facts={"types": ["Straw Hat Crew"]},
        effect="[Rush] [On Play] Draw 1 card.",
        trigger=None,
    )
    a_stats = import_bandai_lang.merge_asia_en(jp_only, [asia_p])
    assert a_stats == {"names_en": 1, "texts_en": 1, "keywords": 1, "types_en": 1}
    card = jp_only["OP14"]["cards"][0]
    assert card["name"] == "Monkey.D.Luffy"
    assert card["names"]["en"] == "Monkey.D.Luffy"
    assert card["types"] == ["Straw Hat Crew"]
    assert "Rush" in card["keywords"]


def test_import_bandai_kr_parse_and_merge() -> None:
    assert import_bandai_kr.kr_set_code("[OPK-15] 부스터 팩 신의 섬 모험") == "OP15"
    assert import_bandai_kr.kr_set_code("[EBK-04] 엑스트라 부스터 팩") == "EB04"
    assert import_bandai_kr.kr_set_code("【프로모션】 프로모션 팩 Vol.1") == "P"

    series_labels = import_bandai_kr.parse_series_options(KR_SAMPLE_HTML)
    printings = import_bandai_kr.parse_page(KR_SAMPLE_HTML)
    assert len(printings) == 2
    assert printings[0].printing_id == "OP01-001"
    assert printings[1].printing_id == "OP01-001_p1"
    assert printings[1].category == "Leader"  # inferred from rarity L when cardType is blank
    assert printings[1].facts["colors"] == ["Red", "Green"]

    sets, files = _base_dataset()
    stats = import_bandai_kr.merge(sets, files, series_labels, printings)
    assert stats["printings"] == 2
    assert stats["twins"] == 1
    assert opjson.validate(sets, files) == []


def test_import_bandai_cn_parse_and_merge() -> None:
    assert import_bandai_cn.cn_set_code("补充包 苍海七杰【OPC-14】") == "OP14"
    assert import_bandai_cn.cn_set_code("豪华补充包 历代典藏合集Vol.2【PRBC-02】") == "PRB02"
    assert import_bandai_cn.cn_set_code("基本卡组 红黑萨波&蓝色库赞【STC35&33】") == "ST33-ST35"
    assert import_bandai_cn.cn_set_code("宣传卡") == "P"
    assert import_bandai_cn.parse_rarity("隐藏稀有（sec）") == "SEC"
    assert import_bandai_cn.parse_rarity("SP") == "SP CARD"

    detail = {
        "id": 7287,
        "cardNumber": "OP01-001",
        "cardName": "罗罗诺亚·佐罗",
        "cardType": "领袖",
        "cardRarity": "领袖（L）",
        "cardOfferType": "补充包 冒险的黎明【OPC-01】",
        "cardLife": "5",
        "cardAttribute": ["斩"],
        "cardColor": "红",
        "cardPower": "5000",
        "cardAttack": "-",
        "cardFeatures": "超新星,草帽一伙",
        "cardTextDesc": "【咚!!×1】【我方回合中】我方所有角色卡力量+1000。",
        "cardTrigger": "",
        "subscript": 1,
        "cardImg": "https://source.windoent.com/OnePiecePc/Picture/x/OP01-001.png",
    }
    parsed = import_bandai_cn.parse_detail(detail)
    assert parsed is not None
    assert parsed.printing_id == "OP01-001_c7287"
    assert parsed.rarity == "L"
    assert parsed.set_code == "OP01"
    assert parsed.facts["types"] == ["超新星", "草帽一伙"]

    sets, files = _base_dataset()
    stats = import_bandai_cn.merge(sets, files, [{"id": 68, "name": "补充包 冒险的黎明【OPC-01】"}], [parsed])
    assert stats["printings"] == 1
    assert stats["twins"] == 1
    assert opjson.validate(sets, files) == []


def test_multilingual_twins_share_version_id_and_validate() -> None:
    sets, files = _base_dataset()
    # Add FR, KO, and ZH-CN twins pointing to the SAME English printing OP01-001.
    import_bandai_lang.merge_fr(
        sets, files,
        bandai.parse_series(FR_SAMPLE_HTML, "fr"),
        bandai.parse_cards(FR_SAMPLE_HTML, "622101", "fr"),
    )
    import_bandai_kr.merge(
        sets, files,
        import_bandai_kr.parse_series_options(KR_SAMPLE_HTML),
        import_bandai_kr.parse_page(KR_SAMPLE_HTML),
    )
    cn_p = import_bandai_cn.parse_detail({
        "id": 7287,
        "cardNumber": "OP01-001",
        "cardName": "罗罗诺亚·佐罗",
        "cardType": "领袖",
        "cardRarity": "L",
        "cardOfferType": "补充包 冒险的黎明【OPC-01】",
        "cardLife": "5",
        "cardAttribute": ["斩"],
        "cardColor": "红",
        "cardPower": "5000",
        "cardAttack": "-",
        "cardFeatures": "草帽一伙",
        "cardTextDesc": "效果",
        "subscript": 1,
        "cardImg": "https://source.windoent.com/OnePiecePc/Picture/x/OP01-001.png",
    })
    assert cn_p is not None
    import_bandai_cn.merge(sets, files, [{"id": 68, "name": "补充包 冒险的黎明【OPC-01】"}], [cn_p])
    assert opjson.validate(sets, files) == []

    # Assign UUIDs: EN, FR, KO, and ZH-CN twins of OP01-001 must share one versionId.
    reg = uuids.empty()
    uuids.assign(sets, files, {}, reg)
    card = files["OP01"]["cards"][0]
    by_id = {p["id"]: p for p in card["printings"]}
    vids = {by_id[pid]["versionId"] for pid in ("OP01-001", "OP01-001~fr", "OP01-001~ko", "OP01-001_c7287~zh-cn")}
    assert len(vids) == 1
    assert by_id["OP01-001_p1~ko"]["versionId"] != next(iter(vids))

    # Duplicate twinOf within the SAME language is rejected.
    bad = copy.deepcopy(files)
    bad["OP01"]["cards"][0]["printings"][-1]["twinOf"] = "OP01-001"  # make _p1~ko also claim OP01-001
    for p in bad["OP01"]["cards"][0]["printings"]:
        if p["id"] == "OP01-001_p1~ko":
            p["twinOf"] = "OP01-001"
    errs = opjson.twin_errors(bad)
    assert any("ko twin" in e for e in errs)


def test_build_translations_and_release_output() -> None:
    en = {"OP01-001": ["Supernovas", "Straw Hat Crew"], "OP01-002": ["Straw Hat Crew"]}
    ja = {"OP01-001": ["超新星", "麦わらの一味"], "OP01-002": ["麦わらの一味"]}
    assert build_translations.mine_type_translations(en, ja) == {
        "Straw Hat Crew": "麦わらの一味",
        "Supernovas": "超新星",
    }

    doc = build_translations.build()
    assert set(doc) == set(opjson.LANGUAGES)
    for lang in opjson.LANGUAGES:
        for vocab in ("category", "colors", "attributes", "rarity", "keywords", "finishes", "treatments", "setType", "legalityStatus"):
            assert vocab in doc[lang], f"missing {vocab} for {lang}"
    assert opjson.validate_translations(doc) == []

    # Verify build.outputs emits AllTranslations.json and AllTranslations.schema.json.
    sets, files = _base_dataset()
    reg = uuids.empty()
    uuids.assign(sets, files, {}, reg)
    formats = {"formats": [{
        "id": "standard", "name": "Standard", "region": "west",
        "allowedLanguages": ["en", "fr"],
        "deckRules": {"leaders": 1, "deckSize": 50, "donDeckSize": 10, "colorIdentity": True, "usesBanList": True},
        "windows": [{"from": "2022-12-02", "blocks": "all", "source": "https://example.com/std"}],
    }]}
    designations = {"source": "https://en.onepiece-cardgame.com/rules/blockicon-card/", "designations": []}
    bans = {"events": []}
    docs = build.outputs(sets, files, {}, formats, designations, bans, {"version": "0.6.0-dev", "date": "2026-12-13"},
                         reg, translations=doc)
    assert "AllTranslations.json" in docs
    assert "AllTranslations.schema.json" in docs
    assert docs["AllTranslations.json"]["data"]["ko"]["colors"]["Red"] == "적색"

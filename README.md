# opjson

An open, Scryfall/MTGJSON-grade reference dataset of One Piece Card Game sets, cards, printings, sealed products,
official card text, rules/errata/Q&A rulings, translations, and format legality across all five officially printed
Bandai languages (`en`, `ja`, `fr`, `zh-cn`, `ko`). Each printing carries Bandai's printing id alongside matched
TCGplayer and Cardmarket product ids. Bandai's official card list gives every printing an id but no product links,
and marketplaces list products with no printing ids; opjson ties them together card by card using card numbers and
perceptual/RGB image comparisons rather than name order, sending unresolved items to `review/` files instead of
guessing.

The data holds 99 sets, 3,055 cards, 25,149 printings across 5 languages (7,808 English, 5,342 Japanese, 3,213
French, 5,332 Simplified Chinese and 3,454 Korean) and 540 sealed products (476 English and 64 Japanese).

## Using the data

Each release attaches eleven data/distribution files to a GitHub release:

```
https://github.com/ArthurG-data/opjson/releases/latest/download/AllSets.json
https://github.com/ArthurG-data/opjson/releases/latest/download/AllCards.json
https://github.com/ArthurG-data/opjson/releases/latest/download/AllPrintings.json
https://github.com/ArthurG-data/opjson/releases/latest/download/AllProducts.json
https://github.com/ArthurG-data/opjson/releases/latest/download/Uuids.json
https://github.com/ArthurG-data/opjson/releases/latest/download/AllUuids.json
https://github.com/ArthurG-data/opjson/releases/latest/download/Legality.json
https://github.com/ArthurG-data/opjson/releases/latest/download/AllRules.json
https://github.com/ArthurG-data/opjson/releases/latest/download/AllTranslations.json
https://github.com/ArthurG-data/opjson/releases/latest/download/Changes.json
https://github.com/ArthurG-data/opjson/releases/latest/download/opjson.sqlite.gz
```

The four record files are `{"meta": {"version": "0.6.0", "date": "2026-12-13", "contractVersion": 2, "sources": {...}}, "data": {...}}`,
and the companion JSON files share the same `meta` without `contractVersion` (`Uuids.json` adds `uuidsVersion: 1`),
with no other top-level key. `meta.version` is the release version without its `v`. `meta.date` is the day, in UTC,
of the last commit that changed `sets/`, `data/`, `legality/` or `rules/`, so a release that changes only code keeps
the date before it and building the same commit twice gives the same bytes. `meta.sources` copies `sources.json`,
recording the upstream Bandai, TCGCSV, Cardmarket, Limitless, and Rules snapshots that produced the build. All files
come from one build, so a reader that downloads them separately can check that the versions agree. In the four record
files (`AllSets`, `AllCards`, `AllPrintings`, `AllProducts`), every record has an `id` equal to its key.

| File | Keyed by | Holds |
|---|---|---|
| `AllSets.json` | set id (`OP01`, `OP02-PRE`) | type, series, Bandai series ids, block, regional counterparts, `cardCount` (`base`, `total`), TCGplayer group ids, and per release (`en`, `ja`, `fr`, `zh-cn`, `ko`) the name, date, logo and key art |
| `AllCards.json` | card number (`OP03-055`) | the card number again as `id`, the card's UUID and `oracleId`, the facts every printing shares, localized `names` and `texts` (`effect`, `trigger`), extracted `keywords`, pre-errata `printedText`, `hasErrata`, and precomputed `legalities` / `bannedPairs` |
| `AllPrintings.json` | printing id (`OP03-055_p2`, `OP03-055_p2~ja`, `OP03-055~fr`, …) | the printing's UUID, `versionId`, `illustrationId`, its card's UUID and `oracleId`, language, set, canonical rarity (`SP CARD` → `SP`), `rarityTier` (`1..5`), block, finishes, treatments, promo types, frame flags, `image`, `imageStatus`, `imageUris`, artist, TCGplayer and Cardmarket product ids, precomputed `legalities`, and for non-English printings its English twin (`twinOf`) |
| `AllProducts.json` | product id (`romance-dawn-booster-box-wave-1-blue`) | the product's UUID, category, set, TCGplayer and Cardmarket product ids, release date, `contentsStatus` (`complete`, `partial`, `unknown`), contents (`cards` with `printingUuid`, `pool` with counts, `sealed`, `other`), and sources |
| `Uuids.json` | kind, then UUID | every UUID opjson has given, live or retired, with the id of its record, the ids it had before and what replaced it (see [UUIDs](#uuids)) |
| `AllUuids.json` | kind, then `keys` and `bridges` | the raw registry (`sets`, `printings`, `versions`, `illustrations`, `cards`, `oracles`, `products`) with identity keys and bridges |
| `Legality.json` | `formats`, `bans`, `blockDesignations` | all 5 official formats (`standard`, `extra`, `east_standard`, `east_extra`, `sealed`), their block windows, dated East/West ban and restriction events, and Bandai's per-card block exceptions |
| `AllRules.json` | `rules`, `errata`, `rulings` | official Bandai rules documents, core rules, language rules, dated errata notices, and official card Q&A rulings |
| `AllTranslations.json` | vocabulary tables (`categories`, `colors`, `attributes`, `rarities`, `keywords`, `types`, …) | official localized labels across `en`, `ja`, `fr`, `zh-cn`, `ko` |
| `Changes.json`, `CHANGES.md` | UUID kind | machine-readable and Markdown diff of added, retired, and rekeyed UUIDs since the previous release tag |
| `opjson.sqlite.gz` | indexed SQLite tables | complete relational bundle (`sets`, `set_releases`, `cards`, `card_names`, `card_texts`, `card_legalities`, `printings`, `products`, `formats`, `ban_events`, `errata`, `rulings`, `uuids`, `meta`) built directly from the release JSON files |

All five languages are in the same files. A reader that wants one language filters printings on `language` (absent
means `en`) and sets on their `releases`.

The release also attaches:

| File | Holds |
|---|---|
| `AllSets.schema.json`, `AllCards.schema.json`, `AllPrintings.schema.json`, `AllProducts.schema.json` | the JSON Schema the build checked each record file against. Every field is declared |
| `Legality.schema.json`, `AllRules.schema.json`, `AllTranslations.schema.json` | the JSON Schema the build checked each companion file against |
| `dataset_release.schema.json`, `dataset_uuids.schema.json` | unchanged copies of the two schemas opjson, rbjson, ygjson and pkmjson share (`schema/release/`). The four record schemas above extend `dataset_release.schema.json` |
| `<file>.gz`, for each JSON file | deterministic gzip copy (`mtime=0`) |
| `SHA256SUMS` | the SHA-256 of every other file: `sha256sum -c SHA256SUMS` checks a download |

The schemas have no `$id` and refer to `dataset_release.schema.json` by its file name. To check a download in
Python, register the two shared copies under their file names:

```python
import json
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

def load(name):
    with open(name, encoding="utf-8") as f:
        return json.load(f)

registry = Registry().with_resources((name, Resource.from_contents(load(name)))
                                     for name in ("dataset_release.schema.json", "dataset_uuids.schema.json"))
Draft202012Validator(load("AllPrintings.schema.json"), registry=registry).validate(load("AllPrintings.json"))
```

`Uuids.json` is checked against `dataset_uuids.schema.json` the same way:

```python
Draft202012Validator(load("dataset_uuids.schema.json"), registry=registry).validate(load("Uuids.json"))
```

The files, the wrapper and the record ids follow version 2 of the contract the four datasets share, which is why
`meta.contractVersion` is `2` in the four record files, and `Uuids.json` follows version 1 of its registry.

## Layout

- `sets/sets.json` lists every set. That covers Bandai's series (`OP01`, `ST01`, `EB01`, `PRB01`, `OP14-EB04`,
  `P` for promos, `OTHER` for cards from other products). It also covers TCGplayer groups that are not a Bandai
  series: pre-release, release-event and anniversary stamp sets (`OP02-PRE`, `OP10-RE`, `OP05-ANN`) and promo
  lines (`OP-DD`, `OP-RP`, `LT01`, `SD01`, `OP-CS`). Each set has a `type` and, for a stamp set, a `parent`.

  Each set has one release per language it is sold in. A set on Bandai's Japanese card list has a `ja` release
  with its Japanese name, release date and series page. The Japanese list sells some sets the English one does
  not, and these have only a `ja` release: OP-14, OP-15 and EB-04 are boosters of their own in Japan (`OP14`,
  `OP15`, `EB04`), which the English list combines as `OP14-EB04` and `OP15-EB04`, and the Family Deck Set
  (`FAMILY`) is sold only in Japan. `bandaiSeriesId` is the English list's series id; the Japanese one is in the
  `ja` release's `source`.

  | type | AutoMana / MTG set type |
  |---|---|
  | booster | expansion |
  | extra_booster | extra_booster |
  | premium_booster | masters |
  | starter_deck, starter_deck_ex, ultra_deck | starter |
  | promo | promo |
  | box_set | box |

- `sets/blocks.json` defines the official rotation blocks (`1`..`5` plus `promo`) with dates and member sets.
- `data/cards/<prefix>.json` holds the cards by number prefix (`OP01-120` lives in `OP01.json`). A card holds
  the facts every printing shares (including localized `names`, official `texts`, extracted `keywords`, and
  pre-errata `printedText`), and its `printings` list every printing of it across all 5 languages.
- `data/translations.json` holds localized closed-vocabulary and card trait tables across `en`, `ja`, `fr`, `zh-cn`,
  and `ko` (built by `tools/build_translations.py`, shipped as `AllTranslations.json`).
- `data/sealed/<set>.json` holds the sealed products of a set. A product's `language` is `en` or `ja`;
  absent means `en`. Each product's cards, booster pool and child products use that language only.
  Japanese packs and decks have independent ids (`op01-booster-pack-ja`, `st01-starter-deck-ja`) and no
  borrowed English TCGplayer identifiers. `uv run python tools/import_sealed_ja.py`, after the Japanese
  card import, builds them from the Japanese card list's own product links and records them in
  `mappings/sealed_curated.json`. `tools/enrich_sealed.py` applies verified pack/box/case counts and
  accessories (`contents.other`) so products with fully known contents carry `contentsStatus: "complete"`.
- `legality/` holds `formats.json`, `bans.json` and `block_designations.json`. Each entry cites the Bandai page or
  announcement it comes from.
- `rules/` holds `rules.json`, `errata.json`, and `rulings.json` (imported from Bandai's official rules, errata,
  and FAQ PDFs by `tools/import_rules.py`, shipped as `AllRules.json`).
- `sources.json` records the upstream Bandai, TCGCSV, Cardmarket, Limitless, and Rules snapshot metadata embedded
  in `meta.sources` of every release file (`tools/sources.py`).
- `mappings/` holds hand-kept inputs to the tools: `bandai_corrections.json`, `bandai_ja_corrections.json`,
  `print_overrides.json`, `ignore.json`, `twin_corrections.json`, `cardmarket_expansions.json`,
  `sealed_curated.json`, `tcgplayer_tags.json`, and `uuid_settlements.json`.
- `review/` lists what the tools could not decide, file by file (see [Review files](#review-files)).

The source schemas live under `schema/` (`sets`, `blocks`, `cards`, `sealed`, `formats`, `bans`,
`block_designations`, `rules`, `errata`, `rulings`, `translations`, `sources`).

### Cards and printings

```json
{
  "number": "OP03-055",
  "uuid": "…",
  "oracleId": "…",
  "name": "Gum-Gum Giant Gavel",
  "category": "Event",
  "cost": 1,
  "colors": ["Blue"],
  "types": ["East Blue", "Straw Hat Crew"],
  "printings": [
    {"id": "OP03-055", "uuid": "…", "versionId": "…", "illustrationId": "…", "set": "OP03", "rarity": "C", "block": "1", "source": "bandai",
     "image": "https://en.onepiece-cardgame.com/images/cardlist/card/OP03-055.png",
     "cardSet": "-PILLARS OF STRENGTH- [OP03]", "finishes": ["nonfoil"],
     "identifiers": {"tcgplayerProductIds": [499985], "cardmarketProductId": 719874},
     "tcgplayer": {"name": "Gum-Gum Giant Gavel", "match": "image-only-candidate", "distance": 3}},
    {"id": "OP03-055_p3", "uuid": "…", "versionId": "…", "illustrationId": "…", "set": "PRB01", "rarity": "C", "block": "1", "source": "bandai",
     "finishes": ["foil"], "promoTypes": [{"type": "textured", "category": "foil-pattern"}],
     "identifiers": {"tcgplayerProductIds": [593886]}, "artist": "Studio Vigor Co. Ltd",
     "tcgplayer": {"name": "Gum-Gum Giant Gavel (Textured Foil)", "match": "image+order", "distance": 4}},
    {"id": "OP03-055~tcg501666", "uuid": "…", "versionId": "…", "illustrationId": "…", "set": "OP03-PRE", "rarity": "C", "source": "tcgplayer", "artOf": "OP03-055",
     "finishes": ["nonfoil"], "promoTypes": [{"type": "prerelease", "category": "event"}],
     "identifiers": {"tcgplayerProductIds": [501666]}}
  ]
}
```

- **Printing ids.** Bandai's English printings keep Bandai's id: `OP01-120` is the base, `OP01-120_p1` a parallel or
  alternate art, `OP01-120_r1` a reprint. Printings only TCGplayer sells, which covers stamps and most promos,
  get an id minted from the card number and the product id (`OP03-055~tcg501666`). Non-English Bandai printings
  carry their portal suffix: `~ja`, `~fr`, `~zh-cn`, `~ko` (e.g. `OP01-120_p1~ja`, `OP01-120~fr`).
- **Languages.** A printing's `language` is `en`, `ja`, `fr`, `zh-cn`, or `ko` (absent means `en`). A card's `names`
  and `texts` hold its official name and effect/trigger text in every language it has printings in, and `name` is the
  English name (or Japanese for JP-exclusive cards). Non-English Bandai printings inherit block, artist, treatments,
  and finishes from their matched English twin (`twinOf`) when present, and carry no TCGplayer product id.
- **`uuid`** is the key a catalogue should store: a printing's never changes and never goes to another printing
  (see [UUIDs](#uuids)). Each language's printing has its own, as each language's card has its own `id` on Scryfall.
- **`twinOf`**, on a non-English printing, names the English printing it is the same printing as. `versionId` is the
  same on a printing and all its cross-language twins. See [Twins](#twins).
- **`artOf` & `illustrationId`.** `artOf` names the printing whose art a printing carries, verified by perceptual hash
  and interior art-box RGB correlation. `illustrationId` is a persistent UUID shared by every printing across all
  languages that depicts the same artwork.
- **`imageStatus` & `imageUris`.** In `AllPrintings.json`, every printing carries `imageStatus` (`official_sample`,
  `official_clean`, `highres_scan`, `placeholder`, `missing`) and `imageUris` (`official` and/or `tcgplayer`) so
  consumers can choose watermark-free TCGplayer scans or official Bandai art.
- **`rarity` & `rarityTier`.** Rarities are canonical (`SP CARD` is normalised to `SP`, `PR` to `P`, DON!! printings
  to `DON!!`). `AllPrintings.json` adds `rarityTier` (`1..5`).
- **`treatments`** are the art treatment: parallel, alternate_art, manga, sp, full_art, wanted_poster, reprint,
  gold or serial. Visual frame flags (`hasParallelStar`, `stamp`, `isFullArt`, `isReprint`) are derived by `tools/enrich.py`.
- **`promoTypes`** are the programs a printing comes from, each with a `category` (event, championship, retail,
  foil-pattern and so on).
- **`finishes`** are nonfoil and/or foil, from TCGplayer's price subtypes (`data/tcgplayer_finishes.json`) plus 18
  empirically verified zero-contradiction rules in `tools/infer_finishes.py` (`review/inferred-finishes.json`),
  propagated across `twinOf`. Named foils are promo types with the category `foil-pattern`, not finishes.
- **`tcgplayer` & `identifiers`.** `identifiers.tcgplayerProductIds` links TCGplayer singles, `identifiers.cardmarketProductId`
  links Cardmarket S3 catalog entries (singles and sealed products), and `tcgplayer` records the matching evidence
  and image hash distance (see [TCGplayer products](#tcgplayer-products)).
- **`block`** is the block icon printed on the card, used for Standard legality.
- **`artist`** is the illustrator, from Limitless TCG and verified OCR overrides in `mappings/print_overrides.json`.

DON!! cards are one card, `DON`, with one printing per art.

### Sealed products

```json
{
  "id": "tournament-kit-vol-7",
  "set": "P",
  "category": "tournament_kit",
  "name": "Tournament Kit Vol. 7",
  "contentsStatus": "partial",
  "contents": {"sealed": [{"product": "tournament-pack-vol-7"}, {"product": "winner-pack-vol-7"},
                          {"product": "judge-pack-vol-3"}]},
  "sources": ["https://en.onepiece-cardgame.com/events/2024/store_tournament_vol7/"]
}
```

- **`category`** is one of booster_pack, sleeved_booster_pack, booster_box, case, display, double_pack,
  starter_deck, ultra_deck, premium_card_collection, gift_collection, tin, illustration_box, collection,
  promo_pack, tournament_kit or other.
- **`contents`** lists only what a source states: `cards` (with `printingUuid` in `AllProducts.json`), `pool`
  (booster pack set pools with card `count`), `sealed` (child products with `count`), and `other` (non-card
  accessories like playmats, sleeves, deck boxes, and DON!! cards).
- **`contentsStatus`** is `complete` when every item and count is known (e.g. standard booster packs/boxes/cases,
  double packs, tins, illustration boxes, and starter/ultra decks enriched by `tools/enrich_sealed.py`), `partial`
  when contents are known but incomplete, and `unknown` when no source states them.
- **Tournament kits.** The kit Bandai sends a store for each Store Tournament, holding its participation, winner
  and judge packs, is a product of its own (`mappings/sealed_curated.json`), citing Bandai's event page.

## UUIDs

`tools/uuids.py` gives every set, card, printing and sealed product a `uuid`, every card an `oracleId` and every
printing a `versionId`, and `data/uuids.json` records them. A UUID is given once, never changes and never goes to
another record. The namespace is `uuid5(NAMESPACE_URL, "https://github.com/ArthurG-data/opjson")`, and a record
seen for the first time gets `uuid5(NAMESPACE, "<kind>:<record id>")`, so a rebuild from nothing gives the same
UUIDs. rbjson and pkmjson do the same.

A UUID belongs to what a record is, its identity key, and a record whose key changes takes the UUID of the one it
replaces through its other keys:

| Kind | Identity key | Other keys |
|---|---|---|
| set | `id:<set id>` | its TCGplayer groups, its Bandai series |
| printing from Bandai | `bandai:<language>:<Bandai id>` (`bandai:ja:OP01-001_p1`) | its id, its TCGplayer products |
| printing from TCGplayer | `tcgplayer:<product id>` | its id |
| version | `en:<the English printing's UUID>`, or `ja:<the Japanese printing's UUID>` for a Japanese printing with no twin | none: the key follows its printing's UUID |
| card | `id:<number>` | its printings' UUIDs |
| oracle | `number:<number>` | its card's UUID |
| sealed product | `tcgplayer:<lowest product id>`, else `id:<product id>` | its id, its TCGplayer products |

So a printing TCGplayer sold before Bandai listed it (`OP01-001~tcg602789`) keeps its UUID when Bandai lists it and
the TCGplayer product moves onto the Bandai printing. Two printings that swap products, as PRB-01's Jolly Roger and
Textured Foils did, each keep their own. A record that leaves keeps its key, so it gets its UUID back if it returns.
Two live records whose keys hold one UUID stop the tool: a printing TCGplayer sold, then Bandai listed, then
TCGplayer sold apart again once the matcher stopped pairing them. A person settles it in
`mappings/uuid_settlements.json` by naming, under the kind, the identity key that gives the UUID up and why. That key
gets a new UUID once, and `validate.py --since` accepts the change.

An oracle is one card for the game's rules, as Scryfall's `oracle_id`, and in One Piece that is the card number. A
reprint keeps its number (`OP01-120_r1`), and "a deck can contain no more than 4 cards with the same card number"
(Comprehensive Rules 1.2.1, 5-1-2-3), so two numbers are two cards even with the same text (`OP01-016` and
`EB02-017`). `oracleId` is therefore one per card. It is a kind of its own so a card Bandai renumbers can keep it.

`tools/uuids.py` runs once, after every import tool. An import tool run alone can rebuild records without their
UUIDs, and `validate.py` then says to run the chain and then `uuids.py`. Running it in the middle of the chain would
give a printing Bandai just listed a new UUID before `import_tcgplayer.py` moves a minted printing's product onto
it, so `uuids.py` refuses when the data lost records since the last commit, the way `check_losses.py` counts them
(`--allow-loss` for a loss that is meant). `validate.py --since
<ref>` refuses a registry that dropped or changed a UUID the registry at `<ref>` gave. CI runs it against the branch
a pull request targets, and against where a pushed branch was.

### Uuids.json

`Uuids.json` lists the UUIDs of each kind in the shape the four datasets share, `{"meta": {"version", "date",
"uuidsVersion": 1}, "data": {kind: {uuid: entry}}}`, for the four required contract kinds (`printings`, `oracles`,
`sets`, `products`) plus `illustrations` (`opjson`'s artwork identity kind). Cards and versions stay in `AllUuids.json`:
they are not part of the contract, and no reader needs them.

```json
"printings": {
  "<uuid>": {"id": "OP01-001_p5", "oracleId": "<uuid>", "aliases": ["OP01-001~tcg602789"]},
  "<uuid>": {"status": "retired", "successors": ["<uuid>"], "id": "OP01-002~tcg9", "oracleId": "<uuid>"}
},
"oracles": {"<uuid>": {"id": "OP01-001"}}
```

A live entry has the `id` its record has as a key in the matching file (`AllPrintings.json`, `AllSets.json`,
`AllProducts.json`), a printing its `oracleId` too, and an oracle the card number, since an oracle has no record of
its own. `aliases` are the ids the record had before: the ids `data/uuids.json` holds under `id:` that no live
record has now. A UUID no live record holds is retired, with `"status": "retired"`, the `id` and `oracleId` it had
when they are known, and `successors`. `data/uuids.json` records no successors, so they are read from its bridges:
when the identity key of a retired UUID (a minted printing's `tcgplayer:<product>`) now leads, by a bridge, to the UUID
of another record of the same kind, that record took its place; for a retired `illustrations` UUID whose root printing
later gained a `twinOf` or `artOf` link, its successor is that printing's current live `illustrationId`. A successor may
be retired itself, so a reader follows the chain. A retired UUID with no bridge or live printing has no successor.

To resolve a UUID, look it up in its kind. To resolve an id a reader stored, find the entry whose `id` or `aliases`
holds it. `build.py` and `validate.py` check that every live record is in the file once, live, under its kind, with
its `id` (and a printing its `oracleId`), that no UUID is in two kinds, and that the file matches
`dataset_uuids.schema.json` (`tools/uuids_file.py`).

### Twins

A Japanese printing's `twinOf` comes from, in this order:

1. `mappings/twin_corrections.json`, kept by hand. A `null` says the printing has no English twin.
2. Bandai's ids: the English printing with the same Bandai id, set and rarity (4,450 printings).
3. `data/twins.json`, written by `tools/link_twins.py` from the card images: an English Bandai printing of the same
   card, set and rarity whose image hash is within 20 bits, with no other within 40 (96 printings).

An image shows that two printings share art, not that they are one printing, and a Japanese card can share its art
with several English printings (a reprint, PRB-01's two foils). So nothing is matched in `P` or `OTHER`, which hold
unrelated promotions (a Flagship Battle prize and a Treasure Cup promo can share art), and anything less clear goes
to `review/twins.json`. A match whose images are not downloaded on the machine running `link_twins.py` is kept as
it is. The thresholds come from `link_twins.py --calibrate`: on 297 twins from Bandai's ids, half
are within 5 bits, and different art is about 120 bits apart. It also found twins from Bandai's ids whose images
are far apart, and some of them are a few bits from another English printing (`OP05-081_p2~ja` is 77 bits from
`OP05-081_p2` and 6 from `OP05-081_p3`). `review/twins.json` lists them as suspects. They stay as they are until a
correction settles them, and their block and finishes, which come from the twin, may be wrong too.

## Where the data comes from

- **Cards, printings, sets and official card text.** `tools/crawl_bandai.py` caches every English series page of
  Bandai's official card list (`en.onepiece-cardgame.com/cardlist/`), one page every 2 seconds. `tools/import_bandai.py`
  writes the sets, cards and Bandai printings from that cache, and `tools/import_texts.py` extracts official card
  effect/trigger text, structured keywords, and pre-errata `printedText` (see `NOTICE`).
- **Japanese, French, Asia-English, Simplified Chinese and Korean cards.** `tools/crawl_bandai.py --language <lang>`
  caches Bandai's Japanese (`www.onepiece-cardgame.com`), French (`fr.onepiece-cardgame.com`), and Asia-English
  (`asia-en.onepiece-cardgame.com`) portals; `tools/import_bandai_ja.py` and `tools/import_bandai_lang.py` import
  their releases, localized names/texts, and printings. `tools/import_bandai_cn.py` imports Simplified Chinese from
  Bandai China's API (`www.onepiece-cardgame.cn`), and `tools/import_bandai_kr.py` imports Korean from
  `onepiece-cardgame.kr`. `tools/build_translations.py` builds `data/translations.json` (`AllTranslations.json`)
  across all five languages.
- **Official rules, errata and Q&A rulings.** `tools/import_rules.py` parses Bandai's official rules index, errata
  list, and card Q&A FAQ PDFs into `rules/rules.json`, `rules/errata.json`, and `rules/rulings.json` (`AllRules.json`).
- **Block icons.** Bandai's list sometimes gives a printing a different block from the one printed on it. Every
  OP-05 card prints block 2, while the list gives 1 for most of them. `tools/check_blocks.py --fill-missing` reads
  the icon on each card image, compares it with reference icons, and fills or corrects the printed block.
- **TCGplayer & Cardmarket products.** `tools/import_tcgplayer.py` reads TCGplayer's category 68 through tcgcsv.com
  (see [TCGplayer products](#tcgplayer-products)). `tools/import_cardmarket.py` matches Cardmarket's public S3
  One Piece singles and sealed catalogs (`identifiers.cardmarketProductId`) using `mappings/cardmarket_expansions.json`.
- **Shared art & illustrations.** `tools/link_reprint_art.py` uses perceptual hashing and interior art-box RGB
  correlation to link reprints and parallels that reuse earlier artwork (`artOf`), and `tools/uuids.py` assigns a
  persistent `illustrationId` UUID shared by every printing with that artwork across all languages.
- **Logos and key art.** `tools/import_logos.py` takes each set's logo from its Bandai product page, where the page
  shows one. Older pages have only a banner. `tools/import_key_art.py` takes the main visual of each booster and
  starter deck page, cropped to the artwork. A booster whose page has no single main visual takes its pack's
  TCGplayer picture instead. Both are links, never copies.
- **Sealed products.** `tools/import_sealed.py` writes TCGplayer's sealed products, classified by an ordered list
  of name rules, then adds the curated products and contents in `mappings/sealed_curated.json`. `tools/enrich_sealed.py`
  populates verified pack/box/case counts and non-card accessories (`contents.other`).
- **Illustrators.** `tools/import_limitless.py` credits each printing's artist from Limitless TCG, which lists the
  printings of every artist by Bandai's own id. Verified OCR credits live in `mappings/print_overrides.json`
  (`tools/decisions.py`). Disagreements go to `review/limitless-crosscheck.json` with structural offset buckets in
  `reconciledSummary`.
- **Legality.** `legality/` is kept by hand from Bandai's announcements and its Banned/Restricted page.
  - `formats.json` defines all 5 official formats (`standard`, `extra`, `east_standard`, `east_extra`, `sealed`)
    with their block windows, allowed languages, and deck rules.
  - `bans.json` records each ban, restriction, and banned pair with East/West split effective dates.
  - `block_designations.json` holds Bandai's per-card exceptions to the block rule.

  `tools/legality.py --online` replays the list to today and checks it against the "Cards with Active
  Restrictions" section of Bandai's current page. `build.py` precomputes `legalities` and `bannedPairs` on every
  card and printing as of `meta.date`.

### TCGplayer products

A single is matched to a Bandai printing only when its card number agrees and the two images agree. The images
are compared by perceptual hash over the top band of the card, because Bandai's scans carry a "SAMPLE" mark
across the middle. The hash distance must be at most 28 bits, and the next-best candidate must be at least 20 bits
further away. When the images are too close to call, the evidence goes in this order:

1. The whole card is compared, since its lower half carries the stamps the top band ignores (`whole-card`).
2. The product's name tag picks between Bandai's kinds: "(Reprint)" is a `_rN` printing, and a parallel,
   alternate-art or foil-pattern tag is a `_pN` one (`image+name`).
3. Foil-pattern copies of one card that are still tied take its `_pN` printings in Bandai's order, Jolly Roger
   Foil then Textured Foil (`image+order`). A copy only has to be within 28 bits of the printing it takes: on
   `OP05-115` the two foils are 30 bits apart, and the Jolly Roger Foil is 1 bit nearer the plain reprint `_r1`
   than its own `_p2`.
4. A promo whose art is shared by two printings is settled by Bandai's "Card Set(s)" field when a tag names exactly
   one of them (`image+cardset`). A tag names a card set when it is the same text, or the same event spelt another
   way: `[Participant]` and "Participation Pack" are one role, `OP-06` is `OP06`, `ST15-20` is `ST15` and `ST20`, and
   a Tournament only dresses the name, so "OP-06 Pre-Release Tournament" names "Pre-Release OP06". Online and
   Offline, and the years, stay different words. At least two words of the event must be in the card set's, and a
   role the card set names must be the product's. The first sweep reads only the plain text, so no claim in it
   depends on the variants; the variants are applied afterwards, to the products still tied, over the printings
   still free (see below).
5. Products of one card still tied, with at least as many printings in reach as products, are assigned together
   (`image+pairing`). The Gold Shanks (SP) is 2 bits from `OP09-004_p5` and 15 from `_p6`; the Silver one is 12
   from `_p5` and 1 from `_p6`. One at a time each product sees both printings. Together only one pairing is
   close: 3 bits in total against 27. The pairing is kept when it beats every other by at least 20 bits in
   total, every pair is within 28 bits and every product has a printing. When products outnumber the printings in
   reach, some product has none of its own and the images cannot say which, so nothing is assigned.

A product TCGplayer lists without an image is matched by name, but only where the name leaves no choice (`name`).
The name also settles a product the images rejected on distance, when all of these hold (`name-sole-plain`):

- it has no tag, so it is the plain card, and it is the only such product of its number in the set's TCGplayer group;
- the base printing of that number in the set (`OP01-046`) is still unclaimed;
- no other printing of the number in the set is as close to the product as the base printing is.

This is for scans that sit far from Bandai's although they show the same card: TCGplayer crops some scans to the
card frame where Bandai keeps the pale border around it, and photographs a few Leaders and Super Rares as holo
foil. Denjiro (`OP01-046`) is 89 bits from its own printing, Gecko Moria 102, Black Maria 76, X.Drake 64,
Monkey.D.Luffy (`OP07-109`) 54 and the ST-01 Leader 29, the last just above the limit of 28. The printing keeps the
distance, so a reader can see how little the image said.

A promo never takes a printing Bandai files in a set that has its own TCGplayer group, unless a tag names that
printing's card set. Pre-release, release-event, anniversary and most promo products are not on Bandai's list.
They become printings of their own (`minted`), with `artOf` naming the printing whose art they carry.

Two more routes end in a printing of its own:

- A promo tied between several printings, when such promos outnumber the free printings in reach, is minted with
  `artOf` naming the nearest (`minted-nearest`), after the card sets have had their say. Of Sanji's six 2024
  Regional prizes, the one whose event the card set of `OP03-102_p1` names ("Offline Regional Participation Pack
  2024 Vol. 1": the Offline Participant) takes it, and the other five are minted. Where promos and printings pair
  up one to one, as the five Regional 2025 Vol.1 prizes of a card do with five printings within 2 bits of each,
  nothing says which is which. Those products stay in review rather than becoming copies of printings Bandai
  lists.
- TCGplayer files the Dash Packs (OP03 cards in OP04's group, OP15 cards in OP15-EB04's) and a Regionals prize in a
  booster's group, though none is a card of that set. A product there that carries a promo tag other than a foil
  pattern, and that no printing of its set matches, becomes a promo printing in set `P`, with `artOf` only where a
  printing of its number is a clear match (`minted`). The Dash Pack scans sit 81 to 146 bits from every printing
  of their number, so none has `artOf`. A Dash Pack is not a stamp or a reissue, which carry a printing's art. It
  is a retail promo (`retail_product`).

A role TCGplayer adds after the tags of a prize card (`[Participant]`, `[Finalist]`, `[Winner]`) gives the printing
its promo types: a Regional prize is a `championship` and a `placement`. It plays no part in matching.

A tied product also takes a printing another product holds, when all of these hold, and the tool prints each move
(`moved:`) because the printing's product id changes:

- the product's image is within 28 bits of the printing and no farther than the holder's;
- the holder took the printing only as the one left for its image (evidence `image`), not on a card set or a
  whole-card comparison;
- the printing's card set names the product's event and not the holder's.

The holder is then settled again: the free printing its own card set names, else the clear image winner among the
free ones, else a printing of its own with `artOf` naming the nearest. The Pre-Release Participant Zoro (537438) is
5 bits from `P-045`, whose card set is "Pre-Release OP06". The ST15-ST20 Release Event Winner Pack (588179) held it
at 12 bits, so it moves to a printing of its own with `artOf` `P-045`.

Each printing's `tcgplayer.match` names the evidence that settled it:

| `match` | Evidence |
|---|---|
| `image`, `image-only-candidate` | within 28 bits and 20 bits clear of the next printing, or the only printing of that number |
| `whole-card` | tied on the top band, settled on the whole card |
| `image+name` | tied, settled by the tag's kind: `(Reprint)` is `_rN`, a parallel or foil-pattern tag is `_pN` |
| `image+order` | foil-pattern copies still tied, placed in Bandai's order |
| `image+cardset` | a promo tied between printings, settled by the card set a tag names, event-name variants included |
| `image+pairing` | products of one card tied on the same printings, kept in the one pairing that is 20 bits better in total |
| `image-other-set` | a reprint filed in another set's TCGplayer group, matched to the printing of its number |
| `name` | no image on TCGplayer; the name leaves no choice |
| `name-sole-plain` | images rejected on distance; the only plain product of the number takes the unclaimed base |
| `minted` | no Bandai printing: a printing of its own |
| `minted-nearest` | promos tied between more printings than are free: a printing of its own, `artOf` the nearest |

## Review files

| File | Lists |
|---|---|
| `review/tcgplayer-68.json` | TCGplayer products no evidence could match with confidence |
| `review/limitless-crosscheck.json` | printings where Limitless's TCGplayer product and the image match disagree |
| `review/blocks.json` | block corrections, and icons that did not read clearly |
| `review/reprint-art.json` | printings whose art is close to an earlier one but not close enough to link |
| `review/logos.json`, `review/key_art.json` | logos and visuals that name no set, or several |
| `review/artists.json` | printings whose artist credit, read from the card edge, gave readings that disagree |
| `review/cardmarket.json` | Cardmarket singles and sealed products that were multi-variant, ambiguous, or unmatched |
| `review/japanese.json` | cards whose two lists give different attributes, Japanese types with no English word yet, and Japanese printings given a finish by rule |
| `review/twins.json` | non-English printings whose English twin the images could not settle (`close`, `ambiguous`, `contested`, `catchAll`, `noImage`), and twins from Bandai's ids whose images are far apart (`suspect`) |

`uv run python tools/stats.py` prints a complete dataset coverage, sealed completeness, UUID registry, and review
queue health report (with `--json` for CI/automation). `uv run python tools/coverage_report.py` reports where every
TCGplayer product in category 68 ended up (`--strict` exits 1 if any product is unaccounted for or still in review).

## Building

`tools/refresh.py` runs the full import, enrichment, translation, provenance, UUID, and README-count chain in order
and stops at the first failure. `--weekly` also refreshes slow sources, `--cached` reads cached pages instead of
crawling, and `--fresh-tcgcsv` moves `.cache/tcgcsv` aside to fetch a new snapshot.

```sh
uv sync --group dev
uv run python tools/refresh.py [--weekly] [--cached] [--fresh-tcgcsv]
uv run python tools/validate.py [--since main] [--online [--images]]
uv run python tools/check_losses.py                  # nothing lost against the last commit (see below)
uv run python tools/legality.py [--online]           # ban list replayed and checked against Bandai's
uv run python tools/stats.py                         # coverage, sealed completeness, and review queue dashboard
uv run python tools/build.py --version 0.6.0         # dist/: JSON files, release schemas, gzip copies, SHA256SUMS
uv run python tools/changelog.py --since v0.5.4 --version 0.6.0  # dist/Changes.json, Changes.json.gz, CHANGES.md
uv run python tools/package.py                       # dist/opjson.sqlite.gz and updated dist/SHA256SUMS
uv run python tools/readme_counts.py                 # the counts paragraph above, from the data
```

`build.py` dates the release from git (`sets/`, `data/`, `legality/`, `rules/`), so it needs the whole history and
refuses a shallow clone. It builds the release schemas from `schema/` (`tools/release_schema.py`), embeds
`sources.json` into `meta.sources`, builds `Uuids.json` (`tools/uuids_file.py`), and validates every release file
before writing `dist/`. `changelog.py` diffs `data/uuids.json` against the previous release tag to emit
`Changes.json` and `CHANGES.md`, and `package.py` compiles `dist/` into an indexed deterministic `opjson.sqlite.gz`
and refreshes `SHA256SUMS`.

The pages and images the tools download are cached under `.cache/`, which is never committed. A rebuild reads the
cache and does not crawl again unless a tool is given `--refresh`. To take a newer TCGCSV snapshot, move
`.cache/tcgcsv` aside and rebuild. `data/tcgplayer_finishes.json` is committed: `import_tcgplayer.py` adds the
snapshot's finishes to it and never removes one.

`validate.py` checks every file against its schema (including `sets/blocks.json`, `rules/`, `data/translations.json`,
`mappings/print_overrides.json`, and `sources.json`), every id and reference, and that no TCGplayer product sits on
two printings. It checks language invariants across all 5 languages (`en`, `ja`, `fr`, `zh-cn`, `ko`), every `twinOf`
link, and every UUID against `data/uuids.json`. It also builds the release documents in memory and checks them against
their release schemas and `dataset_uuids.schema.json`. `--online` checks every TCGplayer product id against live
TCGCSV category 68, and `--images` adds a HEAD check for every Bandai printing image. Each image host has 45 minutes
to answer. One that stalls fails the check with a line that says how many of its images are unchecked; run the job
again when the host answers.

Data that is only missing something passes every check above, and a page a site serves wrong can make an importer
drop a set's cards, its logo or an artist's credits. The fetchers refuse to cache a page that lacks what every page
of its kind holds, and `check_losses.py` compares what the data holds with a git ref (`--base`, `HEAD` by
default): the printings and sealed products of each set, the printings with each field, each artist's credits and
the releases with a logo or key art. A count that falls by more than 2 and by more than 5% fails it. It
compares a card's printed facts (cost, power, counter, life, colors, attributes and types) card by card instead, so
a single card that loses one fails it too. A fact Bandai's list had wrong can go for good, when Bandai fixes the list
or a correction removes it. `--allow-loss` reports a loss that is meant without failing.

## Development

```sh
uv sync --group dev
uv run pytest
uv run python tools/validate.py --online
uv run python tools/legality.py --online
uv run python tools/stats.py
```

CI runs those checks on every pull request and push to `main`, and on a pull request also runs `check_losses.py`
against the branch it targets; "[allow-loss]" in the pull request's title skips it. A `v*` tag also runs the image check
(`--online --images`), then builds the release files (JSON, schemas, `Changes.json`/`CHANGES.md`, `opjson.sqlite.gz`,
`SHA256SUMS`) with the tag's version and attaches them to a GitHub release.

`.github/workflows/refresh.yml` keeps the data current. Every day at 04:23 UTC it runs `tools/probe.py`, which
fetches one file known to exist from each image host and from Limitless. A host that refuses the runner would
otherwise look like a run of missing scans, so the probe fails the run before anything is rebuilt. The job then runs
`tools/refresh.py` and checks the result with `validate.py --since`, `check_losses.py` and the tests. The Monday run
passes `--weekly`, and a run started by hand can ask for it. When anything changed under `sets/`, `data/`, `review/`,
`mappings/` or this README, the job opens a pull request from the branch `data/refresh`, or updates the one already
open, and starts CI on it. The job never merges. A person reads the `review/` diffs and merges it. If someone has
committed to `data/refresh` by hand, the job leaves the branch and its pull request as they are. The images and the
Bandai and Limitless pages are kept in the Actions cache between runs. The images are two entries, Bandai's (about
2 GB) and TCGplayer's (about 300 MB), and a run saves one only when it downloaded an image into it. With an empty
cache, downloading every image can take more than one run. Each run keeps what it downloaded, and the next one picks
up where it stopped.

A refresh run that fails is the notice that something needs a person: a host that refuses the runner, a UUID
conflict, a loss, or a page a fetcher refused to cache. The run's log says which.

- **A merge into `main` that leaves `sets/`, `data/`, `legality/` or `rules/` different from the latest release** is
  released as the next patch version (`tools/next_version.sh`) by CI's `publish` job, through `tools/release.sh`.
  Because it compares with the latest release and not with the commit before, the next merge releases the data of
  a merge whose release failed. Merging a refresh pull request that changes only `review/`, `mappings/` or the README
  releases nothing unless an earlier release failed, and its body says which.
- **A minor version** is a tag pushed by hand (`git tag -a v0.6.0`, then `git push origin v0.6.0`). CI builds it and
  attaches the files.

The refresh needs one repository setting: Settings > Actions > General > "Allow GitHub Actions to create and approve
pull requests".

## Adding a product or fixing a card

- **A sealed product TCGplayer does not sell.** Add it to `products` in `mappings/sealed_curated.json`, with the
  page that states it in `sources`, and run `tools/import_sealed.py` and `tools/enrich_sealed.py`.
- **Contents a page states for a TCGplayer product.** Add them to `contents` in `mappings/sealed_curated.json`, with the page.
- **A printing-level override (artist, block, finishes, treatments, rarity).** Add it to `mappings/print_overrides.json`
  with a `reason` and run `tools/enrich.py`.
- **A marketplace product to ignore permanently.** Add it to `mappings/ignore.json` with a `reason`.
- **A card Bandai's list gets wrong.** Add the fix to `mappings/bandai_corrections.json` (the English list) or
  `mappings/bandai_ja_corrections.json` (the Japanese list), with the card image that shows the right value.
- **A ban or a new format window.** Add it to `legality/`, with the announcement it comes from, and run
  `tools/legality.py --online`.

Do not copy marketing descriptions or raw card image files into the repository (see `NOTICE`).

Card Kingdom sells no One Piece cards today; `identifiers.cardkingdomId` is reserved for when it does.

## Licence

The tools and tests are MIT (`LICENSE`). The data and schemas are CC BY 4.0 (`LICENSE-DATA`). See `NOTICE` for
what is and is not copied from the sources. One Piece and its marks belong to Eiichiro Oda/Shueisha, Toei
Animation and Bandai. opjson is not affiliated with them, TCGplayer, or Cardmarket.

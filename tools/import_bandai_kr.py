"""Import Bandai's official Korean card list (onepiece-cardgame.kr) into sets/sets.json and data/cards/*.json.

    uv run python tools/import_bandai_kr.py [--refresh]

Fetches and caches paginated cardlist pages from https://onepiece-cardgame.kr/cardlist.do into
.cache/bandai/ko/, normalizes Korean closed vocabularies (categories, colors, attributes, series codes
OPK/EBK/STK/PRBK -> OP/EB/ST/PRB), merges localized names/texts and ~ko printings, and links twins.
"""
from __future__ import annotations

import argparse
import collections
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import html
import json
from pathlib import Path
import re
import sys
import time
import urllib.request

import import_bandai
import import_bandai_lang
import infer_finishes
import opjson
import twins

BASE = "https://onepiece-cardgame.kr"
CARDLIST_URL = (
    BASE + "/cardlist.do?page={page}&size=20&freewords=&categories=&illustrations=&colors=&blockIcons=&series=all"
)
CACHE = opjson.ROOT / ".cache" / "bandai" / "ko"

KO_COLORS = {
    "적색": "Red",
    "녹색": "Green",
    "청색": "Blue",
    "자색": "Purple",
    "흑색": "Black",
    "황색": "Yellow",
}
KO_ATTRIBUTES = {
    "타격": "Strike",
    "참격": "Slash",
    "특수": "Special",
    "사격": "Ranged",
    "지혜": "Wisdom",
    "?": "?",
}
KO_CATEGORIES = {
    "리더": "Leader",
    "캐릭터": "Character",
    "이벤트": "Event",
    "스테이지": "Stage",
}
KO_SET_PREFIXES = (
    ("프리미엄 부스터", "premium_booster"),
    ("엑스트라 부스터 팩", "extra_booster"),
    ("엑스트라 부스터", "extra_booster"),
    ("부스터 팩", "booster"),
    ("얼티밋 덱", "ultra_deck"),
    ("스타트 덱", "starter_deck"),
)
_ITEM_RE = re.compile(r'<button class="item">(.*?)</button>', re.S)
_IMG_RE = re.compile(r'<img[^>]*class="image"[^>]*src="([^"]+)"')
_CARD_NUM_RE = re.compile(r"^(?P<number>[A-Z]+[0-9]*-[0-9]{3})(?:_(?P<kind>[pPrR])(?P<n>\d+))?$")
_SET_CODE_RE = re.compile(r"\[(OP|EB|ST|PRB)K?-(\d+)\]")


@dataclass
class KrPrinting:
    printing_id: str  # normalized lowercase _pN/_rN, without ~ko
    number: str
    variant_kind: str | None
    variant_n: int | None
    rarity: str
    category: str | None
    name: str
    image: str
    card_set: str | None
    set_code: str
    series_label: str
    facts: dict = field(default_factory=dict)
    effect: str | None = None
    trigger: str | None = None


def _clean_text(raw: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", "", raw)).replace("\u00a0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _field(block: str, css: str) -> str:
    m = re.search(rf'<p class="{css}">(.*?)(?=<p class=|</button>|$)', block, re.S)
    return _clean_text(m.group(1)) if m else ""


def _int(value: str) -> int | None:
    digits = re.sub(r"[^0-9]", "", value)
    return int(digits) if digits else None


def kr_set_code(card_get: str) -> str:
    """Map Korean cardGet string like '[OPK-15] 부스터 팩 신의 섬 모험' to canonical set id 'OP15' or 'P'."""
    m = _SET_CODE_RE.search(card_get)
    if m:
        return f"{m.group(1)}{m.group(2)}"
    if "프로모션" in card_get:
        return "P"
    return "OTHER"


def kr_release_name(series_label: str, set_code: str) -> str:
    if set_code == "P":
        return "프로모션 카드"
    if set_code == "OTHER":
        return "기타 상품 카드"
    name = re.sub(r"^\[[^\]]+\]\s*", "", series_label).strip()
    for prefix, _ in KO_SET_PREFIXES:
        if name.startswith(prefix) and name[len(prefix):].strip():
            return name[len(prefix):].strip(" -")
    return name or series_label


def kr_kind(series_label: str, set_code: str) -> str:
    if set_code == "P":
        return "promo"
    if set_code == "OTHER":
        return "box_set"
    name = re.sub(r"^\[[^\]]+\]\s*", "", series_label).strip()
    for prefix, kind in KO_SET_PREFIXES:
        if name.startswith(prefix):
            return kind
    if set_code.startswith("OP"):
        return "booster"
    if set_code.startswith("EB"):
        return "extra_booster"
    if set_code.startswith("PRB"):
        return "premium_booster"
    if set_code.startswith("ST"):
        return "starter_deck"
    return "box_set"


def parse_series_options(page: str) -> dict[str, str]:
    """Parse {set_code: full Korean series option label} from the series <select> dropdown."""
    out: dict[str, str] = {}
    for val in re.findall(r'<option value="([^"]+)"', page):
        label = html.unescape(val).strip()
        if not label or label == "all":
            continue
        code = kr_set_code(label)
        out.setdefault(code, label)
    return out


def parse_page(page: str) -> list[KrPrinting]:
    """Parse all <button class='item'> card entries from one Bandai Korea HTML page."""
    out: list[KrPrinting] = []
    for block in _ITEM_RE.findall(page):
        raw_num = _field(block, "cardNumber")
        m = _CARD_NUM_RE.match(raw_num)
        if not m:
            continue
        number = m.group("number")
        kind = m.group("kind").lower() if m.group("kind") else None
        n = int(m.group("n")) if m.group("n") else None
        printing_id = f"{number}_{kind}{n}" if kind else number

        raw_rarity = _field(block, "rarity").upper()
        rarity = "SP" if raw_rarity in ("SP", "SP CARD") else raw_rarity

        raw_cat = _field(block, "cardType")
        category = KO_CATEGORIES.get(raw_cat)
        if category is None and rarity == "L":
            category = "Leader"

        raw_colors = _field(block, "cardColor")
        colors = [KO_COLORS[c.strip()] for c in raw_colors.split(",") if c.strip() in KO_COLORS]

        raw_attrs = _field(block, "cardAttr")
        attrs = [KO_ATTRIBUTES[a.strip()] for a in raw_attrs.split("/") if a.strip() in KO_ATTRIBUTES]

        raw_types = _field(block, "cardPoint")
        types = [t.strip() for t in raw_types.split("/") if t.strip() and t.strip() != "-"]

        cost_val = _int(_field(block, "life"))
        is_leader = category == "Leader"
        raw_block = _field(block, "blockNumber")
        block_val = raw_block if re.match(r"^([0-9]+|X)$", raw_block) else None

        card_get = _field(block, "cardGet")
        set_code = kr_set_code(card_get)
        img_m = _IMG_RE.search(block)
        image = (BASE + img_m.group(1)) if img_m and img_m.group(1).startswith("/") else (img_m.group(1) if img_m else "")

        effect = _field(block, "cardText") or None
        if effect in ("-", "－"):
            effect = None
        trigger = _field(block, "cardTrigger") or None
        if trigger in ("-", "－"):
            trigger = None

        out.append(KrPrinting(
            printing_id=printing_id,
            number=number,
            variant_kind=kind,
            variant_n=n,
            rarity=rarity,
            category=category,
            name=_field(block, "cardName"),
            image=image,
            card_set=card_get or None,
            set_code=set_code,
            series_label=card_get,
            facts={
                "cost": None if is_leader else cost_val,
                "power": _int(_field(block, "power")),
                "counter": _int(_field(block, "cardCounter")),
                "life": cost_val if is_leader else None,
                "attributes": attrs,
                "colors": colors,
                "block": block_val,
                "types": types,
            },
            effect=effect,
            trigger=trigger,
        ))
    return out


def fetch_page(page_num: int, cache: Path = CACHE, refresh: bool = False) -> str:
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / f"page_{page_num:03d}.html"
    if path.exists() and not refresh:
        return path.read_text(encoding="utf-8")
    url = CARDLIST_URL.format(page=page_num)
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": opjson.USER_AGENT})
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            if "card_sch_list" in body:
                opjson.write_atomic(path, body)
                return body
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1.0 * (attempt + 1))
    raise ValueError(f"Bandai Korea page {page_num} returned no card_sch_list")


def crawl(cache: Path = CACHE, refresh: bool = False, workers: int = 8) -> tuple[dict[str, str], list[KrPrinting]]:
    """Fetch/read all Bandai Korea cardlist pages and return ({set_code: label}, [KrPrinting])."""
    first = fetch_page(0, cache=cache, refresh=refresh)
    series_labels = parse_series_options(first)
    m = re.search(r'href="/cardlist\.do\?page=(\d+)[^"]*"[^>]*class="pagi_last"', first)
    last_page = int(m.group(1)) if m else 0
    pages = [first]
    if last_page > 0:
        with ThreadPoolExecutor(workers) as ex:
            pages.extend(ex.map(lambda p: fetch_page(p, cache=cache, refresh=refresh), range(1, last_page + 1)))
    printings: list[KrPrinting] = []
    for html_page in pages:
        printings.extend(parse_page(html_page))
    return series_labels, printings


def _order(p: KrPrinting) -> tuple:
    return ({None: 0, "p": 1, "r": 2}[p.variant_kind], p.variant_n or 0)


def merge(
    sets: list[dict],
    files: dict[str, dict],
    series_labels: dict[str, str],
    printings: list[KrPrinting],
    settled: dict[str, dict] | None = None,
    twin_corrections: dict[str, str | None] | None = None,
) -> dict[str, int]:
    """Merge Bandai Korea printings, names, texts, and set releases into sets and files in place."""
    import_bandai_lang.strip_language(sets, files, "ko")
    by_set = {s["id"]: s for s in sets}
    stats: collections.Counter[str] = collections.Counter()

    # Deduplicate printings by normalized printing_id (first occurrence wins, e.g. set before promo).
    seen: set[str] = set()
    by_number: dict[str, list[KrPrinting]] = collections.defaultdict(list)
    used_sets: dict[str, str] = {}
    for p in printings:
        if p.printing_id in seen:
            continue
        seen.add(p.printing_id)
        by_number[p.number].append(p)
        used_sets.setdefault(p.set_code, series_labels.get(p.set_code, p.series_label))

    for code, label in sorted(used_sets.items()):
        release = {
            "language": "ko",
            "name": kr_release_name(label, code),
            "bandaiSeriesId": label,
            "source": BASE + "/cardlist.do",
        }
        if code in by_set:
            by_set[code]["releases"].append(release)
        else:
            entry = {"id": code, "type": kr_kind(label, code), "releases": [release]}
            sets.append(entry)
            by_set[code] = entry
            stats["new_sets"] += 1
        stats["releases"] += 1

    cards = {c["number"]: c for body in files.values() for c in body["cards"]}
    english = {p["id"]: p for c in cards.values() for p in c["printings"] if opjson.language(p) == "en"}

    ko_printings: list[dict] = []
    for number, group in sorted(by_number.items()):
        group = sorted(group, key=_order)
        base = group[0]
        card = cards.get(number)
        ko_text = {k: v for k, v in (("effect", base.effect), ("trigger", base.trigger)) if v}
        if card is None:
            facts = {
                "category": base.category or "Character",
                "cost": base.facts.get("cost"),
                "power": base.facts.get("power"),
                "counter": base.facts.get("counter"),
                "life": base.facts.get("life"),
                "attributes": base.facts.get("attributes") or None,
                "colors": base.facts.get("colors") or None,
                "types": base.facts.get("types") or None,
            }
            facts = {k: v for k, v in facts.items() if v not in (None, [])}
            extra = {"texts": {"ko": ko_text}} if ko_text else {}
            card = {"number": number, "name": base.name, "names": {"ko": base.name}, **facts, **extra, "printings": []}
            body = files.setdefault(import_bandai.card_file(number), {"cards": []})
            body["cards"].append(card)
            body["cards"].sort(key=lambda c: c["number"])
            cards[number] = card
            stats["new_cards"] += 1
        else:
            if base.name:
                card["names"]["ko"] = base.name
            if ko_text:
                texts = dict(card.get("texts") or {})
                texts["ko"] = ko_text
                import_bandai_lang._insert_before_printings(card, "texts", texts)

        for p in group:
            twin = import_bandai_lang._twin(english.get(p.printing_id), p.set_code, p.rarity)
            printing_id = f"{p.printing_id}~ko"
            twin_id = twins.twin_of(
                printing_id,
                twin["id"] if twin else None,
                settled or {},
                twin_corrections or {},
            )
            printing = {
                "id": printing_id,
                "language": "ko",
                "set": p.set_code,
                "rarity": p.rarity,
                "block": twin.get("block") if twin else p.facts["block"],
                "image": p.image,
                "cardSet": p.card_set,
                "source": "bandai",
                "twinOf": twin_id,
                "finishes": list(twin["finishes"]) if twin and twin.get("finishes") else None,
            }
            printing = {k: v for k, v in printing.items() if v is not None}
            card["printings"].append(printing)
            ko_printings.append(printing)
            stats["printings"] += 1
            if twin_id:
                stats["twins"] += 1

    infer_finishes.infer(ko_printings)
    return dict(stats)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Import Bandai Korea card list into sets and cards.")
    ap.add_argument("--refresh", action="store_true", help="re-fetch all Korean cardlist pages")
    args = ap.parse_args(argv)
    series_labels, printings = crawl(refresh=args.refresh)
    sets, files = opjson.load_sets(), opjson.load_cards()
    stats = merge(sets, files, series_labels, printings, twins.load_settled(), twins.load_corrections())
    opjson.write_atomic(opjson.SETS, json.dumps(sets, indent=2, ensure_ascii=False) + "\n")
    for stem, body in files.items():
        opjson.write_atomic(opjson.CARDS / f"{stem}.json", json.dumps(body, indent=2, ensure_ascii=False) + "\n")
    print("import_bandai_kr:", stats)


if __name__ == "__main__":
    main(sys.argv[1:])

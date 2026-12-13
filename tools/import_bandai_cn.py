"""Import Bandai's official Simplified Chinese card list (webadmin.windoent.com/front/op-public/) into
sets/sets.json and data/cards/*.json.

    uv run python tools/import_bandai_cn.py [--refresh]

Caches series.json, weblist.json, and per-card webInfo details (details.jsonl) in .cache/bandai/zh-cn/.
Normalizes Chinese closed vocabularies, maps regional set codes (OPC/EBC/PRBC/STC -> OP/EB/PRB/ST, plus
combined starter decks STC31&34 -> ST31-ST34 and CN box sets), merges names/texts and ~zh-cn printings
with stable id `<card_number>_c<cn_id>~zh-cn`, and links twins to English printings.
"""
from __future__ import annotations

import argparse
import collections
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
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

API_BASE = "https://webadmin.windoent.com/front/op-public/"
PORTAL_URL = "https://www.onepiece-cardgame.cn/cardlist"
CACHE = opjson.ROOT / ".cache" / "bandai" / "zh-cn"

CN_COLORS = {
    "红": "Red",
    "绿": "Green",
    "蓝": "Blue",
    "紫": "Purple",
    "黑": "Black",
    "黄": "Yellow",
}
CN_ATTRIBUTES = {
    "打": "Strike",
    "斩": "Slash",
    "特": "Special",
    "射": "Ranged",
    "知": "Wisdom",
    "？": "?",
    "?": "?",
}
CN_CATEGORIES = {
    "领袖": "Leader",
    "领航": "Leader",
    "角色": "Character",
    "事件": "Event",
    "舞台": "Stage",
}
CN_SPECIAL_SETS = {
    "宣传卡": ("P", "promo", "宣传卡"),
    "限定商品收录卡牌": ("OTHER", "box_set", "限定商品收录卡牌"),
    "对战进阶套组2025": ("CN-BATTLE-2025", "box_set", "对战进阶套组2025"),
    "豪华训练套装": ("CN-TRAINING", "box_set", "豪华训练套装"),
}
CN_SET_PREFIXES = (
    ("豪华补充包", "premium_booster"),
    ("特别补充包", "extra_booster"),
    ("补充包", "booster"),
    ("究极进阶卡组", "ultra_deck"),
    ("进阶卡组", "starter_deck"),
    ("基本卡组", "starter_deck"),
)
_BASE_NUM_RE = re.compile(r"^(?P<number>[A-Z]+[0-9]*-[0-9]{3})")
_SET_CODE_RE = re.compile(r"【(OP|EB|ST|PRB)C?-(\d+)】")
_COMBINED_ST_RE = re.compile(r"【STC(\d+)&(\d+)】")
_PARENS_RARITY_RE = re.compile(r"[（(]([A-Za-z]+)[）)]")


@dataclass
class CnPrinting:
    cn_id: int
    printing_id: str  # "<number>_c<cn_id>", without ~zh-cn
    number: str
    raw_card_number: str
    rarity: str
    category: str | None
    name: str
    image: str
    card_set: str | None
    set_code: str
    series_name: str
    facts: dict = field(default_factory=dict)
    effect: str | None = None
    trigger: str | None = None


def cn_set_code(offer_type: str) -> str:
    """Map Chinese cardOfferType like '补充包 苍海七杰【OPC-14】' to canonical set id 'OP14'."""
    text = (offer_type or "").strip()
    if text in CN_SPECIAL_SETS:
        return CN_SPECIAL_SETS[text][0]
    m = _SET_CODE_RE.search(text)
    if m:
        return f"{m.group(1)}{m.group(2)}"
    m2 = _COMBINED_ST_RE.search(text)
    if m2:
        a, b = sorted((int(m2.group(1)), int(m2.group(2))))
        return f"ST{a:02d}-ST{b:02d}"
    return "OTHER"


def cn_release_name(offer_type: str, set_code: str) -> str:
    text = (offer_type or "").strip()
    if text in CN_SPECIAL_SETS:
        return CN_SPECIAL_SETS[text][2]
    name = re.sub(r"\s*【[^】]+】\s*$", "", text).strip()
    for prefix, _ in CN_SET_PREFIXES:
        if name.startswith(prefix) and name[len(prefix):].strip():
            return name[len(prefix):].strip(" -")
    return name or text or set_code


def cn_kind(offer_type: str, set_code: str) -> str:
    text = (offer_type or "").strip()
    if text in CN_SPECIAL_SETS:
        return CN_SPECIAL_SETS[text][1]
    for prefix, kind in CN_SET_PREFIXES:
        if text.startswith(prefix):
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


VALID_RARITIES = {"L", "C", "UC", "R", "SR", "SEC", "SP CARD", "TR", "P", "SP", "DON!!"}


def parse_rarity(raw: str) -> str:
    val = (raw or "").strip()
    m = _PARENS_RARITY_RE.search(val)
    code = (m.group(1) if m else val).strip().upper()
    if code == "SP":
        return "SP CARD"
    if code == "U":
        return "UC"
    return code


def _int(value) -> int | None:
    if value is None:
        return None
    digits = re.sub(r"[^0-9]", "", str(value))
    return int(digits) if digits else None


def parse_detail(info: dict, weblist_row: dict | None = None) -> CnPrinting | None:
    """Parse one Bandai China webInfo JSON object into a CnPrinting."""
    cn_id = int(info["id"])
    raw_num = str(info.get("cardNumber") or (weblist_row or {}).get("cardNumber") or "").strip().upper()
    m = _BASE_NUM_RE.match(raw_num)
    if not m:
        return None
    number = m.group("number")
    printing_id = f"{number}_c{cn_id}"

    raw_rarity = (info.get("cardRarity") or "").strip()
    raw_type = (info.get("cardType") or "").strip()
    # Bandai China occasionally swaps cardType and cardRarity on a row (e.g. ST29: type='稀有（R）', rarity='角色').
    if raw_rarity in CN_CATEGORIES and raw_type not in CN_CATEGORIES:
        raw_rarity, raw_type = raw_type, raw_rarity

    rarity = parse_rarity(raw_rarity)
    if rarity not in VALID_RARITIES:
        rarity = ""
    category = CN_CATEGORIES.get(raw_type)
    if category is None and rarity == "L":
        category = "Leader"

    raw_colors = str(info.get("cardColor") or "")
    colors = [CN_COLORS[c.strip()] for c in re.split(r"[/,、]", raw_colors) if c.strip() in CN_COLORS]

    attrs: list[str] = []
    for item in info.get("cardAttribute") or []:
        for token in re.split(r"[/,、]", str(item)):
            tok = token.strip()
            if tok in CN_ATTRIBUTES and CN_ATTRIBUTES[tok] not in attrs:
                attrs.append(CN_ATTRIBUTES[tok])

    raw_features = str(info.get("cardFeatures") or "").strip()
    types = [t.strip() for t in re.split(r"[,/、]", raw_features) if t.strip() and t.strip() not in ("-", "－")]

    cost_val = _int(info.get("cardLife"))
    is_leader = category == "Leader"

    sub = info.get("subscript")
    block_val: str | None = None
    if sub is not None:
        s = str(sub).strip().upper()
        if s == "X" or (s.isdigit() and int(s) > 0):
            block_val = s

    offer_type = str(info.get("cardOfferType") or (weblist_row or {}).get("cardOfferType") or "").strip()
    set_code = cn_set_code(offer_type)
    image = str(info.get("cardImg") or (weblist_row or {}).get("cardImg") or "").strip()

    effect = str(info.get("cardTextDesc") or "").strip()
    effect = None if effect in ("", "-", "－") else effect
    trigger = str(info.get("cardTrigger") or "").strip()
    trigger = None if trigger in ("", "-", "－") else trigger

    return CnPrinting(
        cn_id=cn_id,
        printing_id=printing_id,
        number=number,
        raw_card_number=str((weblist_row or {}).get("cardNumber") or raw_num),
        rarity=rarity,
        category=category,
        name=str(info.get("cardName") or "").strip(),
        image=image,
        card_set=offer_type or None,
        set_code=set_code,
        series_name=offer_type,
        facts={
            "cost": None if is_leader else cost_val,
            "power": _int(info.get("cardPower")),
            "counter": _int(info.get("cardAttack")),
            "life": cost_val if is_leader else None,
            "attributes": attrs,
            "colors": colors,
            "block": block_val,
            "types": types,
        },
        effect=effect,
        trigger=trigger,
    )


def _api_get(endpoint: str) -> dict:
    url = API_BASE + endpoint
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": opjson.USER_AGENT})
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except OSError:
            if attempt == 3:
                raise
            time.sleep(0.5 * (attempt + 1))
    raise OSError(f"Failed to fetch {url}")


def crawl(cache: Path = CACHE, refresh: bool = False, workers: int = 16) -> tuple[list[dict], list[CnPrinting]]:
    """Fetch/read Bandai China series, weblist, and card webInfo details from cache or API."""
    cache.mkdir(parents=True, exist_ok=True)
    series_path = cache / "series.json"
    weblist_path = cache / "weblist.json"
    details_path = cache / "details.jsonl"

    if series_path.exists() and not refresh:
        series = json.loads(series_path.read_text(encoding="utf-8"))
    else:
        series = _api_get("cardType/cardofferingtype/cachelist")["list"]
        opjson.write_atomic(series_path, json.dumps(series, ensure_ascii=False, indent=2) + "\n")

    if weblist_path.exists() and not refresh:
        weblist = json.loads(weblist_path.read_text(encoding="utf-8"))
    else:
        first = _api_get("cardList/cardlist/weblist?page=1&limit=200")["page"]
        total_pages = int(first["totalPage"])
        weblist = list(first["list"])
        if total_pages > 1:
            with ThreadPoolExecutor(min(8, workers)) as ex:
                for page_rows in ex.map(
                    lambda p: _api_get(f"cardList/cardlist/weblist?page={p}&limit=200")["page"]["list"],
                    range(2, total_pages + 1),
                ):
                    weblist.extend(page_rows)
        opjson.write_atomic(weblist_path, json.dumps(weblist, ensure_ascii=False, indent=2) + "\n")

    details_by_id: dict[int, dict] = {}
    if details_path.exists() and not refresh:
        for line in details_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                details_by_id[int(obj["id"])] = obj

    todo = [int(row["id"]) for row in weblist if int(row["id"]) not in details_by_id]
    if todo:
        def _fetch_detail(cid: int) -> dict | None:
            data = _api_get(f"cardList/cardlist/webInfo/{cid}")
            return data.get("info") if data.get("code") == 0 else None

        mode = "w" if refresh else "a"
        with open(details_path, mode, encoding="utf-8") as fh, ThreadPoolExecutor(workers) as ex:
            for info in ex.map(_fetch_detail, todo):
                if info:
                    details_by_id[int(info["id"])] = info
                    fh.write(json.dumps(info, ensure_ascii=False) + "\n")

    weblist_by_id = {int(row["id"]): row for row in weblist}
    printings: list[CnPrinting] = []
    for row in weblist:
        cid = int(row["id"])
        info = details_by_id.get(cid)
        if not info:
            continue
        parsed = parse_detail(info, weblist_by_id.get(cid))
        if parsed and parsed.image and parsed.rarity:
            printings.append(parsed)
    return series, printings


def _is_base_cn(p: CnPrinting) -> bool:
    """True when the Chinese printing is likely the card's base (non-parallel) printing."""
    raw = p.raw_card_number.strip().upper()
    if raw == p.number:
        return True
    return False


def _order(p: CnPrinting) -> tuple:
    # Prefer base printings from the card's home set, then lowest cn_id.
    home = p.number.split("-", 1)[0]
    return (0 if p.set_code == home else 1, 0 if _is_base_cn(p) else 1, p.cn_id)


def merge(
    sets: list[dict],
    files: dict[str, dict],
    series: list[dict],
    printings: list[CnPrinting],
    settled: dict[str, dict] | None = None,
    twin_corrections: dict[str, str | None] | None = None,
) -> dict[str, int]:
    """Merge Bandai China printings, names, texts, and set releases into sets and files in place."""
    import_bandai_lang.strip_language(sets, files, "zh-cn")
    by_set = {s["id"]: s for s in sets}
    stats: collections.Counter[str] = collections.Counter()

    series_id_by_name = {str(s.get("name", "")).strip(): str(s["id"]) for s in series}
    used_sets: dict[str, str] = {}
    by_number: dict[str, list[CnPrinting]] = collections.defaultdict(list)
    seen_ids: set[str] = set()
    for p in printings:
        if p.printing_id in seen_ids:
            continue
        seen_ids.add(p.printing_id)
        by_number[p.number].append(p)
        used_sets.setdefault(p.set_code, p.series_name)

    for code, name in sorted(used_sets.items()):
        release = {
            "language": "zh-cn",
            "name": cn_release_name(name, code),
            "bandaiSeriesId": series_id_by_name.get(name),
            "source": PORTAL_URL,
        }
        release = {k: v for k, v in release.items() if v is not None}
        if code in by_set:
            by_set[code]["releases"].append(release)
        else:
            entry = {"id": code, "type": cn_kind(name, code), "releases": [release]}
            sets.append(entry)
            by_set[code] = entry
            stats["new_sets"] += 1
        stats["releases"] += 1

    cards = {c["number"]: c for body in files.values() for c in body["cards"]}
    english = {p["id"]: p for c in cards.values() for p in c["printings"] if opjson.language(p) == "en"}

    cn_printings: list[dict] = []
    for number, group in sorted(by_number.items()):
        group = sorted(group, key=_order)
        base = group[0]
        card = cards.get(number)
        cn_text = {k: v for k, v in (("effect", base.effect), ("trigger", base.trigger)) if v}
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
            extra = {"texts": {"zh-cn": cn_text}} if cn_text else {}
            card = {"number": number, "name": base.name, "names": {"zh-cn": base.name}, **facts, **extra, "printings": []}
            body = files.setdefault(import_bandai.card_file(number), {"cards": []})
            body["cards"].append(card)
            body["cards"].sort(key=lambda c: c["number"])
            cards[number] = card
            stats["new_cards"] += 1
        else:
            if base.name:
                card["names"]["zh-cn"] = base.name
            if cn_text:
                texts = dict(card.get("texts") or {})
                texts["zh-cn"] = cn_text
                import_bandai_lang._insert_before_printings(card, "texts", texts)

        # Match the single clear base printing (home set + base rarity + unique base row) to English base printing.
        base_candidates = [
            p for p in group
            if _is_base_cn(p) and import_bandai_lang._twin(english.get(p.number), p.set_code, p.rarity) is not None
        ]
        claimed_base_id = base_candidates[0].printing_id if len(base_candidates) == 1 else None

        for p in group:
            rule_twin = english.get(p.number) if p.printing_id == claimed_base_id else None
            printing_id = f"{p.printing_id}~zh-cn"
            twin_id = twins.twin_of(
                printing_id,
                rule_twin["id"] if rule_twin else None,
                settled or {},
                twin_corrections or {},
            )
            printing = {
                "id": printing_id,
                "language": "zh-cn",
                "set": p.set_code,
                "rarity": p.rarity,
                "block": rule_twin.get("block") if rule_twin else p.facts["block"],
                "image": p.image,
                "cardSet": p.card_set,
                "source": "bandai",
                "twinOf": twin_id,
                "finishes": list(rule_twin["finishes"]) if rule_twin and rule_twin.get("finishes") else None,
            }
            printing = {k: v for k, v in printing.items() if v is not None}
            card["printings"].append(printing)
            cn_printings.append(printing)
            stats["printings"] += 1
            if twin_id:
                stats["twins"] += 1

    infer_finishes.infer(cn_printings)
    return dict(stats)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Import Bandai China card list into sets and cards.")
    ap.add_argument("--refresh", action="store_true", help="re-fetch Bandai China API data")
    args = ap.parse_args(argv)
    series, printings = crawl(refresh=args.refresh)
    sets, files = opjson.load_sets(), opjson.load_cards()
    stats = merge(sets, files, series, printings, twins.load_settled(), twins.load_corrections())
    opjson.write_atomic(opjson.SETS, json.dumps(sets, indent=2, ensure_ascii=False) + "\n")
    for stem, body in files.items():
        opjson.write_atomic(opjson.CARDS / f"{stem}.json", json.dumps(body, indent=2, ensure_ascii=False) + "\n")
    print("import_bandai_cn:", stats)


if __name__ == "__main__":
    main(sys.argv[1:])

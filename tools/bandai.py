"""Read the official card list, English (en.onepiece-cardgame.com) or Japanese (www.onepiece-cardgame.com), into
series, cards and printings.

The card list has one page per series. Each printing is a `<dl class="modalCol">` whose id is Bandai's
printing id: the card number for the base printing (`OP01-006`), with `_pN` for a parallel or alternate art
and `_rN` for a reprint. Only facts are read: number, rarity, category, name, cost, power, counter, life,
attribute, colour, block icon, types and the set the page says the printing comes from. Effect text and
art are not copied; the image is kept as a link.

The Japanese list uses the same page template. Its set codes are in full-width brackets (【OP-17】), and its
labels and values are in Japanese: colours, attributes and the SP CARD rarity are read into the English words,
while names, types and card sets stay as Bandai prints them.
"""
from __future__ import annotations

import html
import re
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import opjson
import rarities

SITES = {
    "en": "https://en.onepiece-cardgame.com",
    "ja": "https://www.onepiece-cardgame.com",
    "fr": "https://fr.onepiece-cardgame.com",
    "asia-en": "https://asia-en.onepiece-cardgame.com",
}
BASE = SITES["en"]
CARDLIST = BASE + "/cardlist/?series={series}"
USER_AGENT = opjson.USER_AGENT
# One request every two seconds keeps a full crawl (about 75 pages) under three minutes.
CRAWL_DELAY_S = 2.0

_OPTION = re.compile(r'<option value="(\d{6})"[^>]*>(.*?)(?=<option|</select>)', re.S)
_CARD = re.compile(r'<dl class="modalCol" id="([^"]+)">(.*?)</dl>', re.S)
_INFO = re.compile(r'<div class="infoCol">\s*<span>([^<]*)</span>\s*\|\s*<span>([^<]*)</span>\s*\|\s*<span>([^<]*)</span>')
_NAME = re.compile(r'<div class="cardName">(.*?)</div>', re.S)
_IMAGE = re.compile(r'data-src="\.\./images/cardlist/card/([^"?]+)')
_SET_CODE_ASCII = re.compile(r"\[([A-Z0-9-]+)\]\s*$")
_SET_CODE_JP = re.compile(r"【([A-Z0-9-]+)】\s*$")
_SET_CODE = {
    "en": _SET_CODE_ASCII,
    "fr": _SET_CODE_ASCII,
    "asia-en": _SET_CODE_ASCII,
    "ja": _SET_CODE_JP,
}
_PRODUCT = re.compile(r'<a href="(/products/[^"]+)" class="getInfoBtn">')
# Localized closed-vocabulary tables -> canonical English codes.
JA_COLORS = {"赤": "Red", "緑": "Green", "青": "Blue", "紫": "Purple", "黒": "Black", "黄": "Yellow"}
FR_COLORS = {"Rouge": "Red", "Vert": "Green", "Bleu": "Blue", "Violet": "Purple", "Noir": "Black", "Jaune": "Yellow"}
JA_ATTRIBUTES = {"打": "Strike", "斬": "Slash", "特": "Special", "射": "Ranged", "知": "Wisdom", "？": "?"}
FR_ATTRIBUTES = {"Frappe": "Strike", "Tranche": "Slash", "Spécial": "Special", "Distance": "Ranged", "Sagesse": "Wisdom", "?": "?"}
JA_RARITIES = {"SPカード": "SP"}
CATEGORY_MAP = {
    "LEADER": "Leader",
    "CHARACTER": "Character",
    "EVENT": "Event",
    "STAGE": "Stage",
    "DON": "DON",
    "PERSONNAGE": "Character",
    "ÉVÉNEMENT": "Event",
    "ÉVÉNEMENTS": "Event",
    "EVENEMENT": "Event",
    "EVENEMENTS": "Event",
    "LIEU": "Stage",
    "SCÈNE": "Stage",
    "リーダー": "Leader",
    "キャラクター": "Character",
    "イベント": "Event",
    "ステージ": "Stage",
}
_COST_LABELS = {
    "Cost": "Cost", "Life": "Life",
    "コスト": "Cost", "ライフ": "Life",
    "Coût": "Cost", "Vie": "Life",
}
# Bandai's printing id: card number, then _pN (parallel/alternate art) or _rN (reprint). Anything else is
# refused: the id becomes a file name and a cache key.
_VARIANT = re.compile(r"^(?P<number>[A-Z]+[0-9]*-[0-9]{3})(?:_(?P<kind>[pr])(?P<n>\d+))?$")


@dataclass(frozen=True)
class Series:
    series_id: str
    title: str
    code: str | None  # the bracketed code, e.g. "OP-01"; None for "Promotion card" and "Other Product Card"
    language: str = "en"


@dataclass
class Printing:
    printing_id: str
    number: str
    variant_kind: str | None  # "p" (parallel/alternate art), "r" (reprint) or None (base)
    variant_n: int | None
    rarity: str
    category: str
    name: str
    image: str
    series_id: str
    card_set: str | None  # what "Card Set(s)" says, e.g. "-ROMANCE DAWN- [OP01]"
    facts: dict = field(default_factory=dict)
    product: str | None = None  # the Japanese/French list's link to the product page of the printing's set
    effect: str | None = None  # official rules/effect text from Bandai's card list
    trigger: str | None = None  # official Trigger text from Bandai's card list


def _text(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>", " ", fragment)
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).replace("\u00a0", " ").strip()


def _multiline_text(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", fragment)).replace("\u00a0", " ")
    # Some FR/EN entries double-escape entities (e.g. &amp;apos;).
    if "&apos;" in text or "&quot;" in text or "&amp;" in text:
        text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def cardlist(series: str, language: str = "en") -> str:
    return SITES[language] + "/cardlist/?series=" + series


def parse_series(page: str, language: str = "en") -> list[Series]:
    """Every series offered by the card list's series selector, in page order."""
    select = page[page.find('id="series"'):]
    select = select[:select.find("</select>") + len("</select>")]
    out = []
    for series_id, raw in _OPTION.findall(select):
        title = re.sub(r"\s+", " ", _text(raw.replace("&lt;br", " &lt;br")))
        title = re.sub(r"<br[^>]*>", " ", title)
        title = re.sub(r"\s+", " ", title).strip()
        m = _SET_CODE[language].search(title) or _SET_CODE_ASCII.search(title) or _SET_CODE_JP.search(title)
        out.append(Series(series_id, title, m.group(1) if m else None, language))
    return out


def _field(block: str, css: str) -> str | None:
    m = re.search(rf'<div class="{css}">\s*<h3>.*?</h3>(.*?)</div>', block, re.S)
    if not m:
        return None
    # The Japanese card set is followed by its buttons (カードリスト, 商品情報), which are not part of it.
    value = _text(m.group(1).split('<div class="getInfoBtnCol">')[0])
    return None if value in ("", "-", "－") else value


def _multiline_field(block: str, css: str) -> str | None:
    m = re.search(rf'<div class="{css}">\s*<h3>.*?</h3>(.*?)</div>', block, re.S)
    if not m:
        return None
    value = _multiline_text(m.group(1))
    return None if value in ("", "-", "－") else value


def _split(value: str | None) -> list[str]:
    return [v.strip() for v in value.split("/") if v.strip()] if value else []


def _int(value: str | None) -> int | None:
    return int(value) if value is not None and value.isdigit() else None


def _attributes(block: str, language: str) -> list[str]:
    """The English/French list names the attribute in <i>; the Japanese one only in its icon's alt text."""
    m = re.search(r'<div class="attribute">(.*?)</div>', block, re.S)
    if not m:
        return []
    named = re.search(r"<i>(.*?)</i>", m.group(1), re.S)
    raw = _text(named.group(1)) if named else "/".join(re.findall(r'alt="([^"]*)"', m.group(1)))
    names = [n for n in _split(raw) if n not in ("-", "－")]
    if language == "ja":
        return [JA_ATTRIBUTES.get(a, a) for a in names]
    if language == "fr":
        return [FR_ATTRIBUTES.get(a, a) for a in names]
    return names


def _colors(block: str, language: str) -> list[str]:
    raw = _split(_field(block, "color"))
    if language == "ja":
        return [JA_COLORS[c] for c in "".join(raw) if c in JA_COLORS]
    if language == "fr":
        return [FR_COLORS.get(c, c) for c in raw]
    return raw


def _rarity(raw: str, language: str) -> str:
    val = re.sub(r"\s+", " ", raw.strip())
    if language == "ja":
        val = JA_RARITIES.get(val, val)
    return rarities.normalise(val) or val


def _category(raw: str) -> str:
    upper = raw.strip().upper()
    return CATEGORY_MAP.get(upper, raw.strip().title())


def parse_cards(page: str, series_id: str, language: str = "en") -> list[Printing]:
    """Every printing on one series page, in page order."""
    out = []
    for printing_id, block in _CARD.findall(page):
        info = _INFO.search(block)
        if not info:
            raise ValueError(f"series {series_id}: {printing_id} has no infoCol")
        number, rarity, category = (_text(x) for x in info.groups())
        v = _VARIANT.match(printing_id)
        if v is None:
            raise ValueError(f"series {series_id}: {printing_id!r} is not a Bandai printing id")
        if v.group("number") != number:
            raise ValueError(f"series {series_id}: id {printing_id} does not start with its number {number}")
        image = _IMAGE.search(block)
        # A Leader's "cost" box holds its Life instead; the box's heading says which.
        cost_box = re.search(r'<div class="cost"><h3>([^<]*)</h3>([^<]*)</div>', block)
        cost_label = _COST_LABELS.get(cost_box.group(1).strip(), "Cost") if cost_box else "Cost"
        cost_value = cost_box.group(2).strip() if cost_box else None
        product = _PRODUCT.search(block)
        out.append(Printing(
            printing_id=printing_id,
            number=number,
            variant_kind=v.group("kind"),
            variant_n=int(v.group("n")) if v.group("n") else None,
            rarity=_rarity(rarity, language),
            category=_category(category),
            name=_text(_NAME.search(block).group(1)),
            image=f"{SITES[language]}/images/cardlist/card/{image.group(1)}" if image else "",
            series_id=series_id,
            card_set=_field(block, "getInfo"),
            facts={
                "cost": _int(cost_value) if cost_label == "Cost" else None,
                "power": _int(_field(block, "power")),
                "counter": _int(_field(block, "counter")),
                "life": _int(cost_value) if cost_label == "Life" else None,
                "attributes": _attributes(block, language),
                "colors": _colors(block, language),
                "block": _field(block, "block"),
                "types": _split(_field(block, "feature")),
            },
            product=SITES[language] + product.group(1) if product and language in ("ja", "fr") else None,
            effect=_multiline_field(block, "text"),
            trigger=_multiline_field(block, "trigger"),
        ))
    return out


# The product pages come in several templates: 発売日 in a <dt> or an <h4>, then the date as 2025年7月26日 or
# 2024.07.27, a few times without its 日 (2026年7月11(土)). Newer CMS pages (e.g. st38.html) may omit the spec
# table and state the release date only in the hero banner (<div class="mvColDate">...2026年12月19日[土]発売).
_RELEASE_DATE = re.compile(r"発売日</(?:dt|h4)>(?:\s+|<[^>]*>){0,8}(\d{4})[年.](\d{1,2})[月.](\d{1,2})")
_RELEASE_DATE_BANNER = re.compile(r'class="mvColDate"[^>]*>(?:\s+|<[^>]*>){0,4}(\d{4})[年.](\d{1,2})[月.](\d{1,2})')

_FR_MONTHS = {
    "janvier": 1, "january": 1,
    "février": 2, "fevrier": 2, "february": 2,
    "mars": 3, "march": 3,
    "avril": 4, "april": 4,
    "mai": 5, "may": 5,
    "juin": 6, "june": 6,
    "juillet": 7, "july": 7,
    "août": 8, "aout": 8, "august": 8,
    "septembre": 9, "september": 9,
    "octobre": 10, "october": 10,
    "novembre": 11, "november": 11,
    "décembre": 12, "decembre": 12, "december": 12,
}
_FR_DATE = re.compile(r"(\d{1,2})\s+([A-Za-zÀ-ÿ]+)\s+(\d{4})")


def parse_release_date(page: str) -> str | None:
    """The 発売日 (release date) a Japanese product page states, as YYYY-MM-DD."""
    m = _RELEASE_DATE.search(page) or _RELEASE_DATE_BANNER.search(page)
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


def parse_fr_date(text: str) -> str | None:
    """Parse a French (or English) release date string like '20 novembre 2026' into YYYY-MM-DD."""
    m = _FR_DATE.search(text)
    if not m:
        return None
    month = _FR_MONTHS.get(m.group(2).lower())
    if not month:
        return None
    return f"{int(m.group(3)):04d}-{month:02d}-{int(m.group(1)):02d}"


def parse_fr_product_dates(page: str) -> dict[str, str]:
    """Extract {set_code: YYYY-MM-DD} from a Bandai FR products index page."""
    out: dict[str, str] = {}
    for block in re.findall(r'<li class="linkListColBox"[^>]*>.*?</li>', page, re.S):
        title_m = re.search(r'<h4 class="linkListColTitle">(.*?)</h4>', block, re.S)
        date_m = re.search(r'<time class="newsDate"[^>]*>(.*?)</time>', block, re.S)
        if not title_m or not date_m:
            continue
        title = _text(title_m.group(1))
        code_m = re.search(r"\[([A-Z0-9-]+)\]", title)
        iso = parse_fr_date(_text(date_m.group(1)))
        if code_m and iso:
            code = re.sub(r"^([A-Z]+)-(\d+)$", r"\1\2", code_m.group(1))
            out.setdefault(code, iso)
    return out


# Every card list page holds the series selector, which a maintenance or error page served with a 200 does not.
CARDLIST_MARKER = 'id="series"'
# Every English product page lists what the product holds, under a Contents heading or in a block of class
# prodStatusContents, depending on its template. The products index, the card list and an error page do not.
PRODUCT_MARKER_EN = "Contents"
# Every Japanese product page states its 発売日 (release date) or carries a mvColDate hero date banner, which
# the card list and an error page do not.
PRODUCT_MARKER_JA = "発売日"
PRODUCT_MARKERS_JA = (PRODUCT_MARKER_JA, "mvColDate")
PRODUCT_MARKER_FR = "linkListColBox"


class UnexpectedPage(ValueError):
    """A page that came back without what every page of its kind holds. It is not cached."""


def cache_path(url: str, cache: Path) -> Path:
    """Local cache file path for a fetched Bandai URL."""
    return cache / (re.sub(r"[^A-Za-z0-9]+", "_", url.split("//", 1)[1]) + ".html")


def fetch(url: str, cache: Path, refresh: bool = False, expect: str | tuple[str, ...] | None = None) -> str:
    """The page at url, from cache when present. A fetch waits CRAWL_DELAY_S first. With expect (a marker string
    or tuple of accepted markers), a fetched page containing none of them raises UnexpectedPage and is not cached,
    so a rerun asks again instead of reading an error page as a page with nothing on it."""
    cache.mkdir(parents=True, exist_ok=True)
    path = cache_path(url, cache)
    if path.exists() and not refresh:
        return path.read_text(encoding="utf-8")
    time.sleep(CRAWL_DELAY_S)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        page = resp.read().decode("utf-8")
    if expect is not None:
        markers = (expect,) if isinstance(expect, str) else expect
        if not any(m in page for m in markers):
            raise UnexpectedPage(f"{url}: the page has no {expect!r}; not cached")
    opjson.write_atomic(path, page)
    return page

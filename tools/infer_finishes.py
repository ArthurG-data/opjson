"""Give a finish to Bandai printings TCGplayer does not price, where an empirically verified rule decides it.

    uv run python tools/infer_finishes.py

`finishes` come from TCGplayer's price subtypes (import_tcgplayer.py, which keeps every one it has seen in
data/tcgplayer_finishes.json), so a printing TCGplayer does not sell or has never priced has none. A rule here
fills that gap only for a kind of printing whose priced copies ALL share one finish. Each run checks this first:
if any priced printing of the kind disagrees, the tool raises RuleContradicted and changes nothing.

After the rules run, any non-English printing without finishes inherits its English twin's finishes via twinOf.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import opjson

ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / "review" / "inferred-finishes.json"
_REPRINT = re.compile(r"_r\d+$")
_PARALLEL = re.compile(r"_p\d+$")
_CN_VARIANT = re.compile(r"_c\d+$")
_FOIL_TREATMENTS = frozenset({"parallel", "manga", "sp", "full_art", "wanted_poster", "gold", "serial"})


@dataclass(frozen=True)
class Rule:
    name: str
    applies: Callable[[dict], bool]
    finishes: tuple[str, ...]


_LANG_SUFFIX = re.compile(r"~(?:ja|fr|zh-cn|ko)$")


def _base_id(p: dict) -> str:
    return _LANG_SUFFIX.sub("", p["id"])


def _is_bandai(p: dict) -> bool:
    return p["source"] == "bandai"


def _is_starter(p: dict) -> bool:
    return p.get("set", "").startswith("ST")


def _is_prb(p: dict) -> bool:
    return p.get("set", "").startswith("PRB")


def _is_regular_set(p: dict) -> bool:
    sid = p.get("set", "")
    return bool(sid) and not _is_starter(p) and sid not in ("P", "OTHER", "FAMILY") and not sid.startswith("CN-")


def _is_base(p: dict) -> bool:
    bid = _base_id(p)
    return not _REPRINT.search(bid) and not _PARALLEL.search(bid) and not _CN_VARIANT.search(bid)


def _is_reprint(p: dict) -> bool:
    return bool(_REPRINT.search(_base_id(p)))


def _is_parallel(p: dict) -> bool:
    return bool(_PARALLEL.search(_base_id(p)))


def _no_art_treatment(p: dict) -> bool:
    return not (set(p.get("treatments") or []) - {"reprint"})


def _has_foil_treatment(p: dict) -> bool:
    return bool(set(p.get("treatments") or []) & _FOIL_TREATMENTS)


def _has_foil_promo(p: dict) -> bool:
    return any(
        pt.get("category") == "foil-pattern" or pt.get("type") == "judgegift"
        for pt in (p.get("promoTypes") or [])
    )


_ULTRA_DECKS = frozenset({"ST10", "ST13"})
_ALL_FOIL_EX_DECKS = frozenset({"ST21", "ST30"})
_STARTER_DECK_EX = frozenset({"ST21", "ST22", "ST30"})


def _is_plain_starter(p: dict) -> bool:
    sid = p.get("set", "")
    return _is_starter(p) and sid not in _ULTRA_DECKS and sid not in _STARTER_DECK_EX


# Every rule below has 0 contradictions across all priced printings in the dataset.
RULES: tuple[Rule, ...] = (
    Rule(
        "foil_treatment",
        lambda p: _has_foil_treatment(p),
        ("foil",),
    ),
    Rule(
        "foil_pattern_or_judge_promo",
        lambda p: _has_foil_promo(p),
        ("foil",),
    ),
    Rule(
        "ultra_deck_foil",
        lambda p: _is_bandai(p) and p.get("set", "") in _ULTRA_DECKS,
        ("foil",),
    ),
    Rule(
        "all_foil_ex_deck",
        lambda p: _is_bandai(p) and p.get("set", "") in _ALL_FOIL_EX_DECKS,
        ("foil",),
    ),
    Rule(
        "starter_ex_parallel_or_sr",
        lambda p: _is_bandai(p) and p.get("set", "") in _STARTER_DECK_EX and (_is_parallel(p) or p.get("rarity") in ("SR", "L")),
        ("foil",),
    ),
    Rule(
        "starter_base_common",
        lambda p: _is_bandai(p) and _is_base(p) and _is_plain_starter(p) and p.get("rarity") == "C" and _no_art_treatment(p),
        ("nonfoil",),
    ),
    Rule(
        "plain_common_reprint",
        lambda p: _is_bandai(p) and _is_reprint(p) and p.get("rarity") in ("C", "UC", "P") and _no_art_treatment(p),
        ("nonfoil",),
    ),
    Rule(
        "starter_reprint_rare",
        lambda p: _is_bandai(p) and _is_reprint(p) and _is_starter(p) and p.get("rarity") == "R" and _no_art_treatment(p),
        ("nonfoil",),
    ),
    Rule(
        "booster_base_common_uncommon",
        lambda p: _is_bandai(p) and _is_base(p) and _is_regular_set(p) and not _is_prb(p) and p.get("rarity") in ("C", "UC") and _no_art_treatment(p),
        ("nonfoil",),
    ),
    Rule(
        "booster_base_leader",
        lambda p: _is_bandai(p) and _is_base(p) and _is_regular_set(p) and p.get("rarity") == "L" and _no_art_treatment(p),
        ("nonfoil",),
    ),
    Rule(
        "starter_leader",
        lambda p: _is_bandai(p) and _is_starter(p) and p.get("rarity") == "L",
        ("foil",),
    ),
    Rule(
        "parallel_leader",
        lambda p: _is_bandai(p) and _is_parallel(p) and p.get("rarity") == "L",
        ("foil",),
    ),
    Rule(
        "booster_sr",
        lambda p: _is_bandai(p) and _is_regular_set(p) and p.get("rarity") == "SR",
        ("foil",),
    ),
    Rule(
        "booster_parallel_rare",
        lambda p: _is_bandai(p) and _is_parallel(p) and _is_regular_set(p) and p.get("rarity") == "R",
        ("foil",),
    ),
    Rule(
        "prb_parallel_common_uncommon_promo",
        lambda p: _is_bandai(p) and _is_parallel(p) and _is_prb(p) and p.get("rarity") in ("C", "UC", "P"),
        ("foil",),
    ),
    Rule(
        "sec_non_reprint",
        lambda p: _is_bandai(p) and not _is_reprint(p) and p.get("rarity") == "SEC",
        ("foil",),
    ),
    Rule(
        "sp_card",
        lambda p: _is_bandai(p) and p.get("rarity") in ("SP", "SP CARD"),
        ("foil",),
    ),
    Rule(
        "treasure_rare",
        lambda p: _is_bandai(p) and p.get("rarity") == "TR",
        ("foil",),
    ),
)


class RuleContradicted(Exception):
    pass


def infer(printings: list[dict], rules=RULES) -> list[dict]:
    """Fill the finishes of printings that have none, in place. Returns one review entry per printing filled.

    Raises RuleContradicted, before changing anything, when a priced printing a rule covers has other finishes.
    """
    for rule in rules:
        wrong = [p["id"] for p in printings
                 if rule.applies(p) and p.get("finishes") and tuple(sorted(p["finishes"])) != rule.finishes]
        if wrong:
            raise RuleContradicted(f"{rule.name}: {len(wrong)} priced printings disagree, e.g. {wrong[:5]}")
    filled = []
    for p in printings:
        if p.get("finishes"):
            continue
        rule = next((r for r in rules if r.applies(p)), None)
        if rule:
            p["finishes"] = list(rule.finishes)
            filled.append({"printing": p["id"], "finishes": list(rule.finishes), "rule": rule.name})
    # Propagate finishes from English twin to any non-English twin still lacking finishes.
    by_id = {p["id"]: p for p in printings}
    for p in printings:
        if p.get("finishes") or "twinOf" not in p:
            continue
        en = by_id.get(p["twinOf"])
        if en and en.get("finishes"):
            p["finishes"] = list(en["finishes"])
            filled.append({"printing": p["id"], "finishes": list(en["finishes"]), "rule": "twin_inherited"})
    return filled


def merge_review(earlier: list[dict], filled: list[dict], printings: list[dict]) -> list[dict]:
    """Keep review entries whose printing still carries the inferred finishes, sorted by printing id."""
    finishes = {p["id"]: sorted(p.get("finishes") or []) for p in printings}
    kept = {e["printing"]: e for e in earlier if finishes.get(e["printing"]) == sorted(e["finishes"])}
    kept.update((e["printing"], e) for e in filled)
    return [kept[pid] for pid in sorted(kept)]


def main() -> None:
    files = opjson.load_cards()
    printings = [p for body in files.values() for card in body["cards"] for p in card["printings"]]
    earlier = json.loads(REVIEW.read_text(encoding="utf-8"))["inferred"] if REVIEW.exists() else []
    filled = infer(printings)
    for stem, body in files.items():
        opjson.write_atomic(opjson.CARDS / f"{stem}.json", json.dumps(body, indent=2, ensure_ascii=False) + "\n")
    REVIEW.parent.mkdir(parents=True, exist_ok=True)
    review = merge_review(earlier, filled, printings)
    opjson.write_atomic(REVIEW, json.dumps({"inferred": review}, indent=2) + "\n")
    left = sum(not p.get("finishes") for p in printings)
    print(f"{len(filled)} printings given a finish by rule; {left} still have none")


if __name__ == "__main__":
    main()

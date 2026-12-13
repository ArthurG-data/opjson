"""Format legality from legality/*.json: schema validation, East/West ban list replay, per-card/per-printing
precomputed legalities, and online cross-checks against Bandai's EN/JP restriction pages and block designations.

    uv run python tools/legality.py [--as-of YYYY-MM-DD] [--online]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

import opjson

ROOT = Path(__file__).resolve().parents[1]
LEGALITY = ROOT / "legality"
BANDAI_LIST = "https://en.onepiece-cardgame.com/news/restriction.html"
BANDAI_LIST_JP = "https://www.onepiece-cardgame.com/rules/restriction/"
BANDAI_BLOCKICON = "https://en.onepiece-cardgame.com/news/blockicon-card.html"
USER_AGENT = opjson.USER_AGENT
STATUSES = ("legal", "banned", "restricted", "not_legal")
# Precedence when aggregating printing legalities up to a card (higher wins).
_STATUS_RANK = {"not_legal": 0, "banned": 1, "restricted": 2, "legal": 3}


@dataclass
class BanState:
    status: dict[str, str] = field(default_factory=dict)  # card number -> banned | restricted
    pairs: set[frozenset[str]] = field(default_factory=set)


def load(legality_dir: Path = LEGALITY) -> tuple[dict, dict, dict]:
    return tuple(json.loads((legality_dir / f"{n}.json").read_text(encoding="utf-8"))
                 for n in ("formats", "block_designations", "bans"))


def event_date(event: dict) -> str:
    return event.get("effective") or event["inForceBy"]


def _event_applies(event: dict, fmt: dict | None, region: str | None = None) -> bool:
    if fmt is not None:
        if fmt.get("deckRules", {}).get("usesBanList") is False:
            return False
        if "formats" in event and fmt["id"] not in event["formats"]:
            return False
        target_region = fmt.get("region")
    else:
        target_region = region or "west"
    event_region = event.get("region")
    if event_region and event_region != "global" and target_region not in (None, "global", event_region):
        return False
    return True


def ban_state(bans: dict, as_of: str, fmt: dict | None = None, region: str | None = None) -> BanState:
    state = BanState()
    for e in sorted(bans["events"], key=event_date):
        if event_date(e) > as_of:
            break
        if not _event_applies(e, fmt, region):
            continue
        for card in e.get("cards", []):
            if e["status"] == "legal":
                state.status.pop(card, None)
            else:
                state.status[card] = e["status"]
        for a, b in e.get("pairs", []):
            pair = frozenset((a, b))
            if e["status"] == "legal":
                state.pairs.discard(pair)
            else:
                state.pairs.add(pair)
    return state


def _window(fmt: dict, as_of: str) -> dict | None:
    return next((w for w in fmt["windows"] if w["from"] <= as_of and as_of <= w.get("to", "9999-12-31")), None)


def _block_rank(block: str | None) -> int | None:
    return int(block) if block and block.isdigit() else None


def printing_legality(printing: dict, card_blocks: list[str | None], designations: dict, fmt: dict, state: BanState,
                      as_of: str, check_language: bool = False) -> str:
    """legal | banned | restricted | not_legal for one printing in one format on one date.

    card_blocks is every block printed on any printing of the card (for 'reprinted' designations).
    DON!! cards are always legal in formats with an active window (they live in the DON!! deck).
    """
    window = _window(fmt, as_of)
    if window is None:
        return "not_legal"
    if check_language and "allowedLanguages" in fmt:
        if opjson.language(printing) not in fmt["allowedLanguages"]:
            return "not_legal"
    number = printing["card"]
    if number == "DON":
        return "legal"
    if fmt.get("deckRules", {}).get("usesBanList", True) and number in state.status:
        return state.status[number]
    if window.get("blocks") == "all":
        return "legal"
    lo, hi = window["minBlock"], window["maxBlock"]
    block = printing.get("block")
    if block == "X":
        return "legal"
    for d in designations["designations"]:
        if number not in d["cards"] or not (d["from"] <= as_of <= d.get("to", "9999-12-31")):
            continue
        if d["kind"] == "always":
            return "legal"
        if d["kind"] == "block" and lo <= int(d["block"]) <= hi:
            return "legal"
        if d["kind"] == "reprinted":
            newest = max(filter(None, map(_block_rank, card_blocks)), default=None)
            if newest is not None and lo <= newest <= hi:
                return "legal"
    rank = _block_rank(block)
    return "legal" if rank is not None and lo <= rank <= hi else "not_legal"


def compute_legalities(flat: dict[str, dict], formats: dict, designations: dict, bans: dict,
                       as_of: str) -> tuple[dict[str, dict[str, str]], dict[str, list[str]], dict[str, dict[str, str]]]:
    """Compute Scryfall-style legalities maps as of `as_of`:
    - card_legalities: {card number: {format_id: status}}
    - card_banned_pairs: {card number: sorted list of partner card numbers banned with it}
    - printing_legalities: {printing id: {format_id: status}} (enforces allowedLanguages and printed block)
    """
    states = {f["id"]: ban_state(bans, as_of, f) for f in formats["formats"]}
    blocks_by_card: dict[str, list[str | None]] = {}
    printings_by_card: dict[str, list[dict]] = {}
    for p in flat["printings"].values():
        blocks_by_card.setdefault(p["card"], []).append(p.get("block"))
        printings_by_card.setdefault(p["card"], []).append(p)

    p_leg: dict[str, dict[str, str]] = {}
    c_leg: dict[str, dict[str, str]] = {}
    for number in flat["cards"]:
        plist = printings_by_card.get(number, [])
        cblocks = blocks_by_card.get(number, [])
        card_map: dict[str, str] = {}
        for fmt in formats["formats"]:
            fid = fmt["id"]
            st = states[fid]
            best = "not_legal"
            for p in plist:
                p_status = printing_legality(p, cblocks, designations, fmt, st, as_of, check_language=True)
                p_leg.setdefault(p["id"], {})[fid] = p_status
                if _STATUS_RANK[p_status] > _STATUS_RANK[best]:
                    best = p_status
            card_map[fid] = best
        c_leg[number] = card_map

    pair_map: dict[str, set[str]] = {}
    for fmt in formats["formats"]:
        if fmt.get("deckRules", {}).get("usesBanList", True) is False:
            continue
        for pair in states[fmt["id"]].pairs:
            a, b = sorted(pair)
            pair_map.setdefault(a, set()).add(b)
            pair_map.setdefault(b, set()).add(a)
    c_pairs = {k: sorted(v) for k, v in pair_map.items()}
    return c_leg, c_pairs, p_leg


def schema_errors(formats: dict, designations: dict, bans: dict) -> list[str]:
    """Validate legality/*.json documents against their JSON Schemas."""
    errors = []
    for name, schema_name, doc in (
        ("legality/formats.json", "formats.schema.json", formats),
        ("legality/block_designations.json", "block_designations.schema.json", designations),
        ("legality/bans.json", "bans.schema.json", bans),
    ):
        schema_path = opjson.SCHEMAS / schema_name
        if not schema_path.exists():
            continue
        validator = Draft202012Validator(json.loads(schema_path.read_text(encoding="utf-8")),
                                         format_checker=FormatChecker())
        errors += [f"{name}: {e.json_path}: {e.message}" for e in validator.iter_errors(doc)]
    return errors


def validate(formats: dict, designations: dict, bans: dict, card_numbers: set[str],
             check_schemas: bool = False) -> list[str]:
    errors = schema_errors(formats, designations, bans) if check_schemas else []
    format_ids = {f["id"] for f in formats["formats"]}
    for e in bans["events"]:
        if ("effective" in e) == ("inForceBy" in e):
            errors.append(f"ban event {e}: needs exactly one of effective or inForceBy")
        if e["status"] not in ("banned", "restricted", "legal"):
            errors.append(f"ban event {e}: unknown status {e['status']}")
        for fid in e.get("formats", []):
            if fid not in format_ids:
                errors.append(f"ban event on {event_date(e)}: unknown format {fid}")
        for card in e.get("cards", []) + [c for p in e.get("pairs", []) for c in p]:
            if card not in card_numbers:
                errors.append(f"ban event on {event_date(e)}: {card} is not a card")
    for d in designations["designations"]:
        for card in d["cards"]:
            if card not in card_numbers:
                errors.append(f"block designation {d['kind']}: {card} is not a card")
    for fmt in formats["formats"]:
        windows = sorted(fmt["windows"], key=lambda w: w["from"])
        for a, b in zip(windows, windows[1:]):
            if a.get("to", "9999-12-31") >= b["from"]:
                errors.append(f"format {fmt['id']}: windows starting {a['from']} and {b['from']} overlap")
    return errors


def bandai_current(page: str) -> BanState:
    """The list as Bandai's EN page states it now: the section after "Cards with Active Restrictions"."""
    start = page.find("Cards with Active Restrictions")
    if start < 0:
        raise ValueError("Bandai EN restriction page missing 'Cards with Active Restrictions'")
    section = page[start:]
    end = section.find("Banned/Restricted Cards effective")
    if end >= 0:
        section = section[:end]
    state = BanState()
    parts = re.split(r"(Banned Pair Cards|Banned Cards|Restricted Cards)", section)
    for label, body in zip(parts[1::2], parts[2::2]):
        lists = [re.findall(r"freewords=([A-Z0-9-]+)", ul) for ul in re.findall(r"<ul>(.*?)</ul>", body, re.S)]
        if label == "Banned Pair Cards":
            for ul in lists:
                if len(ul) != 2:
                    raise ValueError(f"a banned pair lists {ul}, not two cards")
                state.pairs.add(frozenset(ul))
        else:
            for card in (c for ul in lists for c in ul):
                state.status[card] = "banned" if label == "Banned Cards" else "restricted"
    return state


def bandai_current_jp(page: str) -> BanState:
    """The list as Bandai's JP page states it now: the section after '施行済みの禁止・制限カード'."""
    start = page.find("施行済みの禁止・制限カード")
    if start < 0:
        raise ValueError("Bandai JP restriction page missing '施行済みの禁止・制限カード'")
    section = page[start:]
    end = section.find("opcg-button-list")
    if end >= 0:
        section = section[:end]
    state = BanState()
    parts = re.split(r"(禁止ペア|禁止カード|制限カード)", section)
    for label, body in zip(parts[1::2], parts[2::2]):
        lists = [re.findall(r"freewords=([A-Z0-9-]+)", ul) for ul in re.findall(r"<ul>(.*?)</ul>", body, re.S)]
        if label == "禁止ペア":
            for ul in lists:
                if len(ul) != 2:
                    raise ValueError(f"a JP banned pair lists {ul}, not two cards")
                state.pairs.add(frozenset(ul))
        else:
            for card in (c for ul in lists for c in ul):
                state.status[card] = "banned" if label == "禁止カード" else "restricted"
    return state


def bandai_blockicon_cards(page: str) -> set[str]:
    """Card numbers cited on Bandai's blockicon-card.html page."""
    return set(re.findall(r"\b(?:OP|ST|EB|PRB)[0-9]{2}-[0-9]{3}\b", page))


def _fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read().decode("utf-8", errors="replace")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default=dt.date.today().isoformat())
    ap.add_argument("--online", action="store_true")
    args = ap.parse_args()
    formats, designations, bans = load()
    flat = opjson.flatten(opjson.load_sets(), opjson.load_cards())
    errors = validate(formats, designations, bans, set(flat["cards"]), check_schemas=True)
    by_id = {f["id"]: f for f in formats["formats"]}
    west_state = ban_state(bans, args.as_of, by_id.get("standard"))
    east_state = ban_state(bans, args.as_of, by_id.get("east_standard"))
    if args.online:
        live_en = bandai_current(_fetch(BANDAI_LIST))
        if live_en.status != west_state.status:
            errors.append(f"West ban list differs from Bandai EN: opjson {sorted(west_state.status.items())}, "
                          f"Bandai EN {sorted(live_en.status.items())}")
        if live_en.pairs != west_state.pairs:
            errors.append(f"West banned pairs differ from Bandai EN: opjson {sorted(map(sorted, west_state.pairs))}, "
                          f"Bandai EN {sorted(map(sorted, live_en.pairs))}")
        live_jp = bandai_current_jp(_fetch(BANDAI_LIST_JP))
        if live_jp.status != east_state.status:
            errors.append(f"East ban list differs from Bandai JP: opjson {sorted(east_state.status.items())}, "
                          f"Bandai JP {sorted(live_jp.status.items())}")
        if live_jp.pairs != east_state.pairs:
            errors.append(f"East banned pairs differ from Bandai JP: opjson {sorted(map(sorted, east_state.pairs))}, "
                          f"Bandai JP {sorted(map(sorted, live_jp.pairs))}")
        live_block_cards = bandai_blockicon_cards(_fetch(BANDAI_BLOCKICON))
        local_block_cards = {c for d in designations["designations"] for c in d["cards"]}
        missing_designations = sorted(live_block_cards - local_block_cards)
        if missing_designations:
            errors.append(f"blockicon-card.html lists {len(missing_designations)} cards not in "
                          f"block_designations.json: {missing_designations[:10]}")
    for e in errors:
        print(e)
    c_leg, _, p_leg = compute_legalities(flat, formats, designations, bans, args.as_of)
    counts = {f["id"]: {s: 0 for s in STATUSES} for f in formats["formats"]}
    for pmap in p_leg.values():
        for fid, st in pmap.items():
            counts[fid][st] += 1
    print(f"as of {args.as_of}: West={len(west_state.status)} cards/{len(west_state.pairs)} pairs, "
          f"East={len(east_state.status)} cards/{len(east_state.pairs)} pairs; "
          f"printings by format: {counts}")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()

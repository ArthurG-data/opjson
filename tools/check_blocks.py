"""Read the block icon printed on each Bandai printing's image and correct the block the card list gives.

    uv run --group dev python tools/check_blocks.py

Bandai's card list states a block per printing, but it is not always the number printed on the card: every OP-05
card prints block 2, while the list gives 1 for most of them. The icon sits in the same corner on every frame, so
each image's icon is compared with reference icons averaged from sets whose list block nobody disputes (OP01-OP04
are block 1, and so on). Every icon is a disc with a digit on it, so the block is chosen on what the references do
not share (each reference minus their mean); the plain correlation only checks that the crop looks like an icon. A printing whose icon reads clearly as another block takes that block; an icon that does
not read clearly keeps the list's block and goes to review/blocks.json with the corrections. Run after images.py
fetch and before link_reprint_art; printings without a downloaded image are skipped and reported.

It then gives each Bandai set its block: the block of its own base printings (cards numbered in the set, not
reprints or parallels), X aside, when SET_SHARE of them agree. Blocks follow Bandai's release year, not a count of
boosters (block 4 is OP-13 to OP-15, block 5 starts at OP-16), so no booster number rule is applied. Promo and
other-product sets span blocks and get none; a
stamp set added later by import_tcgplayer has a parent and takes the parent's block where it is loaded.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image

import images
import opjson

ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / "review" / "blocks.json"
SIZE = (600, 838)
CENTER = (555, 797)  # the icon's centre on a 600x838 Bandai image
HALF = 8  # half the crop's side: the digit and the disc just around it
SHIFT = 3  # the icon moves a pixel or two between frames
# Sets whose list block is the block printed on their own base printings (checked by eye on samples).
REFERENCE = {"1": ("OP01", "OP02", "OP03", "OP04"), "2": ("OP06", "OP07", "OP08"),
             "3": ("OP09", "OP10", "OP11", "OP12"), "4": ("OP13",), "5": ("OP16", "OP17"), "X": ("OP16", "OP17")}
MIN_SCORE = 0.8  # correlation with the nearest reference icon; correct corrections score 0.9+, an SP frame 0.61
SET_SHARE = 0.9  # of a set's own base printings that must share its block
MIN_MARGIN = 0.15  # lead of the best block over the runner-up; reference cards all lead by 0.2 or more


def _normalise(patch: np.ndarray) -> np.ndarray | None:
    """Zero-mean, unit-norm patch with the digit always darker than the disc behind it."""
    z = patch - np.median(patch)
    if np.mean(z ** 3) > 0:  # a few bright pixels on a dark disc: a light digit
        z = -z
    norm = np.linalg.norm(z)
    return z / norm if norm else None


def icon_patches(path: Path) -> dict[tuple[int, int], np.ndarray]:
    """The normalised icon crop at each shift around CENTER, keyed by the shift."""
    gray = np.asarray(Image.open(path).convert("L").resize(SIZE), dtype=np.float64)
    out = {}
    for dx in range(-SHIFT, SHIFT + 1):
        for dy in range(-SHIFT, SHIFT + 1):
            x, y = CENTER[0] + dx, CENTER[1] + dy
            p = _normalise(gray[y - HALF:y + HALF, x - HALF:x + HALF])
            if p is not None:
                out[(dx, dy)] = p
    return out


def read(patches: dict[tuple[int, int], np.ndarray], refs: dict[str, np.ndarray]) -> tuple[str, float, float]:
    """(block, how much the crop looks like an icon, the block's lead over the runner-up), taken at the shift
    where the best block scores highest."""
    mean = sum(refs.values()) / len(refs)
    distinct = {b: (r - mean) / np.linalg.norm(r - mean) for b, r in refs.items()}
    best = None
    for patch in patches.values():
        scores = sorted(((float(np.sum(patch * d)), b) for b, d in distinct.items()), reverse=True)
        if best is None or scores[0][0] > best[0]:
            looks = max(float(np.sum(patch * r)) for r in refs.values())
            best = (scores[0][0], scores[0][1], looks, scores[0][0] - scores[1][0])
    _, block, looks, margin = best
    return block, looks, margin


def build_references(printings: list[dict]) -> dict[str, np.ndarray]:
    sums: dict[str, np.ndarray] = {}
    counts = collections.Counter()
    for p in printings:
        block = p.get("block")
        if p["id"] != p["card"] or block not in REFERENCE or p["set"] not in REFERENCE[block]:
            continue
        path = images.path_for("bandai", p["id"])
        if not path.exists():
            continue
        patch = icon_patches(path)[(0, 0)]
        sums[block] = sums.get(block, 0) + patch
        counts[block] += 1
    missing = set(REFERENCE) - set(sums)
    if missing:
        raise SystemExit(f"no reference icons for block {sorted(missing)}: download the images first")
    return {b: s / np.linalg.norm(s) for b, s in sums.items()}


def set_blocks(sets: list[dict], printings: list[dict]) -> list[dict]:
    """Write each Bandai set's block onto it, or drop it; return the sets left without one, with why."""
    own = collections.defaultdict(collections.Counter)
    for p in printings:
        if p["source"] == "bandai" and opjson.language(p) == "en" and p["id"] == p["card"] and p["card"].split("-")[0] == p["set"].split("-")[0] \
                and p.get("block") not in (None, "X"):
            own[p["set"]][p["block"]] += 1
    left = []
    for s in sets:
        if not opjson.has_release(s, "en"):
            continue  # a Japanese-only set takes its block from import_bandai_ja
        block = None
        if s.get("source") != "tcgplayer" and s["type"] not in ("promo", "box_set"):
            counts = own.get(s["id"])
            if not counts:
                left.append({"set": s["id"], "reason": "no base printings with a block"})
            elif (top := counts.most_common(1)[0])[1] < SET_SHARE * sum(counts.values()):
                left.append({"set": s["id"], "reason": "base printings disagree", "blocks": dict(counts)})
            else:
                block = top[0]
        if block:
            s["block"] = block  # in place, so that a rerun leaves the key where it was
        else:
            s.pop("block", None)
    return left


def merge_corrected(earlier: list[dict], corrected: list[dict], blocks: dict[str, str | None]) -> list[dict]:
    """The corrections after a run: this run's, and an earlier run's whose printing still carries the block it was
    corrected to. A rerun finds those blocks already corrected, so without them the evidence for each would be lost.
    Sorted by printing id."""
    kept = {e["printing"]: e for e in earlier if blocks.get(e["printing"]) == e["printed"]}
    kept.update((e["printing"], e) for e in corrected)
    return [kept[pid] for pid in sorted(kept)]


def fill_missing_blocks(files: dict[str, dict], refs: dict[str, np.ndarray] | None = None) -> tuple[collections.Counter, list[str]]:
    """Fill missing `block` on non-DON printings using, in order:
    1. High-confidence icon OCR on a cached TCGplayer scan (when `refs` is given),
    2. Direct `twinOf` / `artOf` / `parent` chain to a printing that carries a block,
    3. Unique `(card, set)` block among non-promo sets (excluding P and OTHER),
    4. Unique `(card, language)` block across all printings of the card in that language,
    5. Unique cross-language card block when the card only ever printed with one block.
    Returns `(counts_by_method, still_missing_printing_ids)`.
    """
    by_id: dict[str, dict] = {}
    card_of: dict[str, str] = {}
    card_set_blocks: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    card_lang_blocks: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    card_blocks: dict[str, set[str]] = collections.defaultdict(set)
    for stem, body in files.items():
        if stem == "DON":
            continue
        for card in body["cards"]:
            num = card["number"]
            for p in card["printings"]:
                by_id[p["id"]] = p
                card_of[p["id"]] = num
                blk = p.get("block")
                if blk:
                    if p["set"] not in ("P", "OTHER"):
                        card_set_blocks[(num, p["set"])].add(blk)
                    card_lang_blocks[(num, opjson.language(p))].add(blk)
                    card_blocks[num].add(blk)

    stats: collections.Counter = collections.Counter()
    still_missing: list[str] = []
    for stem, body in sorted(files.items()):
        if stem == "DON":
            continue
        for card in body["cards"]:
            num = card["number"]
            for p in card["printings"]:
                if p.get("block"):
                    continue
                blk = None
                if refs:
                    tids = p.get("identifiers", {}).get("tcgplayerProductIds", [])
                    path = images.path_for("tcgplayer", str(tids[0])) if tids else None
                    if path and path.exists():
                        try:
                            ob, score, margin = read(icon_patches(path), refs)
                            if score >= MIN_SCORE and margin >= MIN_MARGIN:
                                blk = ob
                                stats["ocr"] += 1
                        except Exception:
                            pass
                if not blk:
                    cur, seen = p, set()
                    while cur and cur["id"] not in seen:
                        seen.add(cur["id"])
                        if cur.get("block"):
                            blk = cur["block"]
                            stats["chain"] += 1
                            break
                        nxt = cur.get("twinOf") or cur.get("artOf") or cur.get("parent")
                        cur = by_id.get(nxt) if nxt else None
                if not blk:
                    bs = card_set_blocks.get((num, p["set"]), set())
                    if len(bs) == 1:
                        blk = next(iter(bs))
                        stats["card_set"] += 1
                if not blk:
                    bl = card_lang_blocks.get((num, opjson.language(p)), set())
                    if len(bl) == 1:
                        blk = next(iter(bl))
                        stats["card_lang"] += 1
                if not blk:
                    bc = card_blocks.get(num, set())
                    if len(bc) == 1:
                        blk = next(iter(bc))
                        stats["card_all"] += 1
                if blk:
                    p["block"] = blk
                else:
                    still_missing.append(p["id"])
    return stats, still_missing


def align_twins(files: dict[str, dict]) -> int:
    """Give each printing the block of the English printing it is the twin of, and return how many changed. An
    importer copies the English block, which is wrong when it runs before this tool corrects that block."""
    by_id = {p["id"]: p for body in files.values() for card in body["cards"] for p in card["printings"]}
    changed = 0
    for p in by_id.values():
        block = by_id.get(p.get("twinOf"), {}).get("block")
        if block and p.get("block") != block:
            p["block"] = block
            changed += 1
    return changed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fill-missing", action="store_true",
                    help="only fill missing blocks on non-DON printings via TCGplayer OCR and propagation")
    args = ap.parse_args()
    files = opjson.load_cards()
    sets = opjson.load_sets()
    flat = opjson.flatten(sets, files)
    bandai = [p for p in flat["printings"].values() if p["source"] == "bandai" and opjson.language(p) == "en"]
    refs = build_references(bandai)
    if args.fill_missing:
        aligned = align_twins(files)
        stats, still = fill_missing_blocks(files, refs)
        for stem, body in files.items():
            (opjson.CARDS / f"{stem}.json").write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n",
                                                       encoding="utf-8")
        print(f"filled {sum(stats.values())} missing blocks {dict(stats)}; {len(still)} still missing; "
              f"{aligned} set to their English twin's")
        return
    earlier = json.loads(REVIEW.read_text(encoding="utf-8"))["corrected"] if REVIEW.exists() else []
    reading: dict[str, tuple[str, float, float]] = {}
    no_image = []
    for p in bandai:
        path = images.path_for("bandai", p["id"])
        if path.exists():
            reading[p["id"]] = read(icon_patches(path), refs)
        else:
            no_image.append(p["id"])
    corrected, unclear = [], []
    for body in files.values():
        for card in body["cards"]:
            for p in card["printings"]:
                if p["id"] not in reading:
                    continue
                block, score, margin = reading[p["id"]]
                if score < MIN_SCORE or margin < MIN_MARGIN:
                    if p.get("block") is None or (block != p.get("block") and score >= 0.45):
                        unclear.append({"printing": p["id"], "listed": p.get("block"), "read": block,
                                        "score": round(score, 3), "margin": round(margin, 3)})
                elif block != p.get("block"):
                    corrected.append({"printing": p["id"], "listed": p.get("block"), "printed": block,
                                      "score": round(score, 3), "evidence": p["image"]})
                    p["block"] = block
    align_twins(files)
    fill_stats, still_missing = fill_missing_blocks(files, refs)
    corrected = merge_corrected(earlier, corrected, {p["id"]: p.get("block") for body in files.values()
                                                     for c in body["cards"] for p in c["printings"]})
    no_block = set_blocks(sets, list(opjson.flatten(sets, files)["printings"].values()))
    opjson.SETS.write_text(json.dumps(sets, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for stem, body in files.items():
        (opjson.CARDS / f"{stem}.json").write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n",
                                                   encoding="utf-8")
    REVIEW.parent.mkdir(parents=True, exist_ok=True)
    REVIEW.write_text(json.dumps({"corrected": corrected, "unclear": unclear, "noImage": no_image, "setsWithoutBlock": no_block}, indent=2,
                                 ensure_ascii=False) + "\n", encoding="utf-8")
    by_set = collections.Counter(re.sub(r"-\d+.*$", "", c["printing"]) for c in corrected)
    print(f"{len(reading)} icons read: {len(corrected)} blocks corrected {dict(by_set.most_common(12))}; "
          f"{len(unclear)} unclear; {len(no_image)} printings without a downloaded image; "
          f"{sum(fill_stats.values())} missing blocks filled ({len(still_missing)} left); "
          f"{sum('block' in s for s in sets)} sets given a block, {len(no_block)} left without")


if __name__ == "__main__":
    main()

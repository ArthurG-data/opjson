"""Point each Bandai printing that reuses an earlier printing's art at it, through `artOf`.

    uv run --group dev python tools/link_reprint_art.py

Bandai lists a reprint (OP01-120_r1) and some parallels as printings of their own, though many carry the art of
an earlier printing of the same card. Within each card, printings are taken in order (the base, then _pN, then
_rN). A printing whose top-band image hash is at most SAME_ART bits from an earlier art owner gets `artOf` naming
that owner. For close pairs (SAME_ART < d < REVIEW_BELOW), an interior art-box Pearson correlation >= SAME_ART_CORR
confirms the exact same illustration under a different border, frame, or foil treatment (e.g. Jolly Roger or
borderless reprints) and links it; unresolved pairs go to review/reprint-art.json.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import images
import opjson

ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / "review" / "reprint-art.json"
# Two Bandai scans of the same art land a few bits apart; different art of one card lands 70+ apart.
SAME_ART = 12
REVIEW_BELOW = 40
# Interior art-box RGB correlation threshold for close top-band hash pairs (different art median ~0.18, max ~0.75).
SAME_ART_CORR = 0.80
_ORDER = re.compile(r"_(?P<kind>[pr])(?P<n>\d+)$")


def order_key(printing_id: str) -> tuple[int, int]:
    m = _ORDER.search(printing_id)
    if not m:
        return (0, 0)
    return (1 if m.group("kind") == "p" else 2, int(m.group("n")))


def _art_vector(pid: str, cache: dict[str, object]):
    """Zero-mean unit-norm RGB vector of the interior art box (avoids border, cost/power icons, and SAMPLE mark)."""
    if pid in cache:
        return cache[pid]
    path = images.path_for("bandai", pid)
    if not path.exists():
        cache[pid] = None
        return None
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        arr = np.asarray(im.convert("RGB").resize((600, 838)), dtype=np.float64)[110:390, 90:510, :]
    arr = arr - arr.mean()
    norm = float(np.linalg.norm(arr))
    vec = arr / norm if norm else None
    cache[pid] = vec
    return vec


def make_art_corr():
    """Return a cached callable(pid_a, pid_b) -> float | None computing interior art-box Pearson correlation."""
    cache: dict[str, object] = {}

    def corr(pid_a: str, pid_b: str) -> float | None:
        import numpy as np

        va, vb = _art_vector(pid_a, cache), _art_vector(pid_b, cache)
        if va is None or vb is None:
            return None
        return float(np.sum(va * vb))

    return corr


def link(printings: list[dict], hash_of, art_corr=None) -> tuple[dict[str, str], list[dict], list[str]]:
    """({printing id: art owner id}, close pairs for review, ids with no hash) for one card's Bandai printings."""
    owners: list[tuple[str, int]] = []
    links, close, missing = {}, [], []
    for p in sorted(printings, key=lambda p: order_key(p["id"])):
        h = hash_of(p)
        if h is None:
            missing.append(p["id"])
            continue
        scored = sorted((images.distance(h, oh), oid) for oid, oh in owners)
        if scored and scored[0][0] <= SAME_ART:
            links[p["id"]] = scored[0][1]
            continue
        if scored and scored[0][0] < REVIEW_BELOW:
            best_d, best_oid = scored[0]
            c = art_corr(p["id"], best_oid) if art_corr is not None else None
            if c is not None and c >= SAME_ART_CORR:
                links[p["id"]] = best_oid
                continue
            entry = {"printing": p["id"], "nearest": best_oid, "distance": best_d}
            if c is not None:
                entry["correlation"] = round(c, 3)
            close.append(entry)
        owners.append((p["id"], h))
    return links, close, missing


def main() -> None:
    files = opjson.load_cards()
    hashes = images.HashCache()
    art_corr = make_art_corr()

    def hash_of(p: dict) -> int | None:
        path = images.path_for("bandai", p["id"])
        if not path.exists():
            return None  # not downloaded yet; never fetch from here
        return hashes.get("bandai", p["id"], p["image"])

    linked, close, missing = 0, [], []
    for body in files.values():
        for card in body["cards"]:
            bandai = [p for p in card["printings"] if p["source"] == "bandai" and opjson.language(p) == "en"]
            for p in bandai:
                p.pop("artOf", None)
            links, c, m = link(bandai, hash_of, art_corr=art_corr)
            for p in bandai:
                if p["id"] in links:
                    p["artOf"] = links[p["id"]]
            # A minted copy of a printing that now shares art follows it to the art owner: artOf never chains.
            for p in card["printings"]:
                if p["source"] != "bandai" and p.get("artOf") in links:
                    p["artOf"] = links[p["artOf"]]
            linked += len(links)
            close += c
            missing += m
    hashes.save()
    for stem, body in files.items():
        (opjson.CARDS / f"{stem}.json").write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n",
                                                   encoding="utf-8")
    REVIEW.parent.mkdir(parents=True, exist_ok=True)
    REVIEW.write_text(json.dumps({"close": close, "noImage": missing}, indent=2) + "\n", encoding="utf-8")
    print(f"{linked} Bandai printings share an earlier printing's art; {len(close)} close pairs to review; "
          f"{len(missing)} printings without a downloaded image")


if __name__ == "__main__":
    main()

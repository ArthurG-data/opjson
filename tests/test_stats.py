"""Tests for the dataset coverage & review queue dashboard (tools/stats.py)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import stats


def test_collect_stats_structure_and_ranges() -> None:
    data = stats.collect_stats()
    for section in ("sets", "cards", "printings", "sealed", "rulesAndLegality", "uuids", "review"):
        assert section in data

    assert data["sets"]["total"] >= 90
    assert data["sets"]["withCardmarketExpansion"]["count"] > 0
    assert data["sets"]["withLogo"]["count"] > 0
    assert data["sets"]["withKeyArt"]["count"] > 0

    cov = data["printings"]["coverage"]
    for key, metric in cov.items():
        assert 0 <= metric["count"] <= metric["total"], key
        assert 0.0 <= metric["pct"] <= 100.0, key
    assert cov["rarity"]["pct"] == 100.0
    assert cov["illustrationId"]["pct"] == 100.0
    assert cov["finishesEnNonPromo"]["pct"] >= 99.0
    assert cov["blockNonDon"]["pct"] >= 99.0

    # Sealed completeness & review backlog burn-down gates
    assert data["sealed"]["contentsStatus"]["complete"]["count"] >= 240
    logos_review = json.loads((ROOT / "review" / "logos.json").read_text(encoding="utf-8"))
    key_art_review = json.loads((ROOT / "review" / "key_art.json").read_text(encoding="utf-8"))
    assert [e for e in logos_review if e.get("reason") != "set not in sets.json"] == []
    assert [e for e in key_art_review if e.get("reason") != "set not in sets.json"] == []
    assert data["review"]["blocks"]["unclear"] <= 5
    assert data["review"]["twins"]["ambiguous"] == 0
    assert data["review"]["twins"]["suspect"] <= 2
    assert data["review"]["artists"] <= 30
    assert data["review"]["tcgplayer"]["unmatched"] <= 15


def test_render_markdown_and_cli_json() -> None:
    data = stats.collect_stats()
    md = stats.render_markdown(data)
    assert "# opjson Dataset Statistics" in md
    assert "## Sealed Products" in md
    assert "## Review Queues" in md

    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "stats.py"), "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    parsed = json.loads(proc.stdout)
    assert parsed["printings"]["total"] == data["printings"]["total"]

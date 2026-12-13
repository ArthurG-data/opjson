"""Write the counts paragraph of the README from the data, so it never goes stale.

    uv run --group dev python tools/readme_counts.py

The paragraph that starts with "The data holds " (or the older "Release ") is replaced with counts taken from
sets/, data/ and sealed/. It names no release version. Nothing is printed when the README is already current.
"""
from __future__ import annotations

import collections
import re
import textwrap

import opjson

README = opjson.ROOT / "README.md"
PARAGRAPH = re.compile(r"^(?:The data holds |Release )[^\n]*(?:\n[^\n]+)*", re.MULTILINE)

LANG_ORDER = ("en", "ja", "fr", "zh-cn", "ko")
LANG_NAMES = {
    "en": "English",
    "ja": "Japanese",
    "fr": "French",
    "zh-cn": "Simplified Chinese",
    "ko": "Korean",
}


def _join_list(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + f" and {parts[-1]}"


def _lang_breakdown(counts: dict[str, int]) -> str:
    order = [*LANG_ORDER, *sorted(k for k in counts if k not in LANG_ORDER)]
    parts = [f"{counts[k]:,} {LANG_NAMES.get(k, k)}" for k in order if counts.get(k)]
    return _join_list(parts)


def paragraph(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict]) -> str:
    """The counts as one unwrapped line."""
    cards = [c for body in files.values() for c in body["cards"]]
    printings = [p for c in cards for p in c["printings"]]
    products = [p for body in sealed.values() for p in body["products"]]

    printing_langs = collections.Counter(opjson.language(p) for p in printings)
    product_langs = collections.Counter(p.get("language", "en") for p in products)
    n_langs = len(printing_langs)
    lang_word = "language" if n_langs == 1 else "languages"

    p_detail = f" ({_lang_breakdown(printing_langs)})" if printing_langs else ""
    s_detail = f" ({_lang_breakdown(product_langs)})" if product_langs else ""
    return (
        f"The data holds {len(sets):,} sets, {len(cards):,} cards, {len(printings):,} printings across "
        f"{n_langs} {lang_word}{p_detail} and {len(products):,} sealed products{s_detail}."
    )


def rewrite(readme: str, text: str) -> str:
    """Replace the counts paragraph, wrapped to the README's width. Raises ValueError when it is missing."""
    if not PARAGRAPH.search(readme):
        raise ValueError("README.md has no paragraph starting with 'The data holds ' or 'Release '")
    return PARAGRAPH.sub(lambda _: textwrap.fill(text, width=115), readme, count=1)


def main() -> None:
    old = README.read_text(encoding="utf-8")
    new = rewrite(old, paragraph(opjson.load_sets(), opjson.load_cards(), opjson.load_sealed()))
    if new != old:
        opjson.write_atomic(README, new)


if __name__ == "__main__":
    main()

"""Fetch and parse Bandai's official One Piece Card Game rules, errata, and Card Q&A rulings.

    uv run python tools/import_rules.py [--refresh] [--no-pdfs]

Writes:
  - rules/rules.json    (official rulebooks, tournament manual, core game constants, language rules)
  - rules/errata.json   (dated official Bandai card before/after errata)
  - rules/rulings.json  (official FAQ / Card Q&A document index and extracted Q&A rulings)

All fetched HTML and PDFs are cached under .cache/rules/ so repeated runs are offline and deterministic.
"""
from __future__ import annotations

import argparse
import datetime
import html
import json
import re
import shutil
import subprocess
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

import opjson

ROOT = opjson.ROOT
CACHE = ROOT / ".cache" / "rules"
PDF_CACHE = CACHE / "pdfs"
RULES_DIR = opjson.RULES_DIR
BASE_URL = "https://en.onepiece-cardgame.com"

RULES_URL = f"{BASE_URL}/rules/"
ERRATA_URL = f"{BASE_URL}/rules/errata_card/"
FAQ_URL = f"{BASE_URL}/rules/faq/"
LANG_RULE_URL = f"{BASE_URL}/rules/announcements/lang_card_rule.php"

CARD_NO_RE = re.compile(r"\b([A-Z]+[0-9]*-[0-9]{3})\b")
DATE_TEXT_RE = re.compile(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})")
QUERY_DATE_RE = re.compile(r"\?(\d{4})(\d{2})(\d{2})")
PDF_DELAY_S = 0.25

CORE_RULES = {
    "deckConstruction": {
        "leaders": 1,
        "mainDeckSize": 50,
        "donDeckSize": 10,
        "maxCopiesPerCardNumber": 4,
        "colorIdentityRule": "Every card in the main deck may only include colors present on the chosen Leader card.",
    },
    "turnPhases": [
        "Refresh Phase",
        "Draw Phase",
        "DON!! Phase",
        "Main Phase",
        "End Phase",
    ],
    "zones": [
        "Deck",
        "DON!! Deck",
        "Hand",
        "Leader Area",
        "Character Area",
        "Stage Area",
        "Cost Area",
        "Life",
        "Trash",
    ],
    "victoryConditions": [
        "Deal damage to the opponent's Leader while the opponent has 0 Life cards.",
        "Opponent has 0 cards remaining in their Deck.",
        "A card effect explicitly states that a player wins or loses the game.",
    ],
}

# Official Bandai Rules for Different Languages (updated November 7, 2025).
LANGUAGE_RULES = {
    "updated": "2025-11-07",
    "source": LANG_RULE_URL,
    "languages": {
        "en": {
            "territories": ["North America", "Latin America", "Europe", "Oceania", "Asia (English edition events)"],
            "mixableWith": ["en"],
            "note": "English cards are legal in all Western territories and English-edition events; cannot be mixed with other languages in the same deck except where Bandai explicitly permits French/English in France.",
        },
        "ja": {
            "territories": ["Japan", "Asia (Japanese edition events)"],
            "mixableWith": ["ja"],
            "note": "Japanese cards are legal in Japan and Asia Japanese-edition events; not legal in Western events.",
        },
        "fr": {
            "territories": ["France", "Belgium", "Switzerland", "Luxembourg", "Quebec (Canada)"],
            "mixableWith": ["en", "fr"],
            "note": "French cards are legal in French-speaking Western territories; French and English cards may be mixed in decks at officially designated French-region tournaments.",
        },
        "zh-cn": {
            "territories": ["Mainland China"],
            "mixableWith": ["zh-cn"],
            "note": "Simplified Chinese cards are legal only in Mainland China official events.",
        },
        "ko": {
            "territories": ["South Korea"],
            "mixableWith": ["ko"],
            "note": "Korean cards are legal only in South Korea official events.",
        },
    },
}


def _clean_html(fragment: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\u00a0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _parse_date(text: str) -> str | None:
    m = DATE_TEXT_RE.search(text)
    if not m:
        return None
    try:
        return datetime.datetime.strptime(m.group(1), "%B %d, %Y").date().isoformat()
    except ValueError:
        return None


def _query_date(url: str) -> str | None:
    m = QUERY_DATE_RE.search(url)
    if not m:
        return None
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def fetch_cached(url: str, dest: Path, refresh: bool = False, delay: float = 0.0) -> bytes:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not refresh:
        return dest.read_bytes()
    if delay:
        time.sleep(delay)
    req = urllib.request.Request(url, headers={"User-Agent": opjson.USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    opjson.write_atomic(dest, data)
    return data


def _abs_url(href: str) -> str:
    if href.startswith("http"):
        return href
    if href.startswith("/"):
        return BASE_URL + href
    return f"{BASE_URL}/rules/{href.lstrip('./')}"


def parse_rule_documents(rules_html: str) -> list[dict]:
    """Extract official rulebook/manual PDF documents from en.onepiece-cardgame.com/rules/."""
    known_titles = {
        "rule_comprehensive": ("comprehensive_rules", "Comprehensive Rules", "en"),
        "rule_manual": ("official_rule_manual", "Official Rule Manual", "en"),
        "tournament_rules_manual": ("tournament_rules_manual", "Tournament Rules Manual", "en"),
        "playsheet": ("playsheet", "Official Playsheet", "en"),
        "rule_overview_sheet_en": ("overview_en", "Rule Overview Sheet (English)", "en"),
        "rule_overview_sheet_fr": ("overview_fr", "Rule Overview Sheet (French)", "fr"),
        "rule_overview_sheet_de": ("overview_de", "Rule Overview Sheet (German)", "de"),
        "rule_overview_sheet_es": ("overview_es", "Rule Overview Sheet (Spanish)", "es"),
        "rule_overview_sheet_it": ("overview_it", "Rule Overview Sheet (Italian)", "it"),
        "rule_overview_sheet_pt": ("overview_pt", "Rule Overview Sheet (Portuguese)", "pt"),
    }
    seen: dict[str, dict] = {}
    for href in re.findall(r'href="([^"]+\.pdf(?:\?[^"]*)?)"', rules_html):
        stem = Path(href.split("?", 1)[0]).stem
        if stem in known_titles:
            doc_id, title, lang = known_titles[stem]
        else:
            doc_id = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_")
            title = stem.replace("_", " ").title()
            lang = "en"
        if doc_id in seen:
            continue
        doc = {
            "id": doc_id,
            "title": title,
            "url": _abs_url(href),
            "language": lang,
        }
        updated = _query_date(href)
        if updated:
            doc["updated"] = updated
        seen[doc_id] = doc
    # Stable order: core manuals first, then overview sheets alphabetically
    order = ["comprehensive_rules", "official_rule_manual", "tournament_rules_manual", "playsheet"]
    return sorted(seen.values(), key=lambda d: (order.index(d["id"]) if d["id"] in order else 99, d["id"]))


def parse_errata(errata_html: str) -> list[dict]:
    """Parse all dated errata blocks (detailCol and errataModal) from Bandai's official errata page."""
    chunks = re.split(r'(?=<h4[^>]*>|<div[^>]*class="[^"]*(?:detailCol|errataModal)[^"]*")', errata_html)
    cur_date: str | None = None
    entries: list[dict] = []
    seen_keys: set[tuple] = set()

    for ch in chunks:
        h4 = re.match(r"<h4[^>]*>(.*?)</h4>", ch, re.S)
        if h4:
            parsed_d = _parse_date(_clean_html(h4.group(1)))
            if parsed_d:
                cur_date = parsed_d
            continue
        h5 = re.search(r"<h5[^>]*>(.*?)</h5>", ch, re.S)
        if not h5:
            continue
        title = _clean_html(h5.group(1))
        card_m = CARD_NO_RE.search(title)
        if not card_m:
            continue
        card_no = card_m.group(1)
        entry_date = _parse_date(title) or cur_date
        # Extract card name after the card number
        after_no = title[card_m.end():].strip()
        # Strip trailing "(Parallel)" from modal titles when recording card name
        name = re.sub(r"\s*\(Parallel\)\s*$", "", after_no, flags=re.I).strip() or None

        dts = re.findall(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", ch, re.S)
        fields: dict[str, str] = {}
        for k, v in dts:
            key = _clean_html(k).rstrip(":").lower()
            val = _clean_html(v)
            if val:
                fields[key] = val
        before = fields.get("before") or fields.get("incorrect") or fields.get("pre-errata")
        after = fields.get("after") or fields.get("correct") or fields.get("post-errata")
        note = fields.get("note")
        if not (before or after or note):
            continue

        # Classify errata kind
        kind = "text"
        combined = f"{before or ''} {after or ''}".lower()
        if any(tok in combined for tok in ("cost:", "power:", "counter:", "life:")):
            kind = "stat"
        elif "type:" in combined and "[" not in (after or ""):
            kind = "type"

        dedup_key = (card_no, entry_date, before, after)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        anchor_m = re.search(r'id="([^"]+)"', ch[:200])
        source = f"{ERRATA_URL}#{anchor_m.group(1)}" if anchor_m else ERRATA_URL
        entry = {
            "card": card_no,
            "name": name,
            "set": card_no.split("-", 1)[0],
            "date": entry_date,
            "kind": kind,
            "before": before,
            "after": after,
            "note": note,
            "source": source,
        }
        entries.append({k: v for k, v in entry.items() if v is not None})

    entries.sort(key=lambda e: (e.get("date") or "", e["card"]), reverse=True)
    return entries


def _set_from_qa_stem(stem: str) -> str | None:
    m = re.match(r"(?:qa|faq)_([a-z0-9-]+)$", stem.lower())
    if not m:
        return None
    raw = m.group(1).upper()
    if raw in ("RULES", "PROMO", "PROMOTION", "OTHER"):
        return "P" if raw.startswith("PROMO") else None
    return raw


def parse_faq_documents(faq_html: str) -> list[dict]:
    """Extract all official FAQ / Card Q&A PDF links and metadata from en.onepiece-cardgame.com/rules/faq/."""
    docs: list[dict] = []
    seen: set[str] = set()
    for m in re.finditer(r'<a[^>]*href="([^"]+\.pdf(?:\?[^"]*)?)"[^>]*>(.*?)</a>', faq_html, re.S):
        href, inner = m.group(1), m.group(2)
        stem = Path(href.split("?", 1)[0]).stem.lower()
        if stem in seen:
            continue
        seen.add(stem)
        h4 = re.search(r"<h4[^>]*>(.*?)</h4>", inner, re.S)
        title = _clean_html(h4.group(1)) if h4 else _clean_html(inner) or stem
        time_m = re.search(r'<time[^>]*datetime="(\d{4}-\d{2}-\d{2})"', inner)
        updated = time_m.group(1) if time_m else _query_date(href)
        doc = {
            "id": stem,
            "title": title,
            "set": _set_from_qa_stem(stem),
            "updated": updated,
            "url": _abs_url(href),
        }
        docs.append({k: v for k, v in doc.items() if v is not None})
    return docs


def _join_words(words: list[tuple[float, float, str]]) -> str:
    """Join (y, x, text) words into readable lines/sentences."""
    if not words:
        return ""
    # Group into lines where y differs by <= 4pt
    words = sorted(words, key=lambda w: (round(w[0] / 4.0), w[1]))
    lines: list[list[tuple[float, float, str]]] = []
    for w in words:
        if not lines or abs(w[0] - lines[-1][0][0]) > 4.5:
            lines.append([w])
        else:
            lines[-1].append(w)
    out_lines = []
    for line in lines:
        line.sort(key=lambda w: w[1])
        out_lines.append(" ".join(t for _, _, t in line))
    text = " ".join(out_lines)
    text = re.sub(r"\s*<br\s*/?>\s*", "\n", text, flags=re.I)
    text = "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines())
    return text.strip()


def parse_rules_qa_pdf(pdf_path: Path, doc: dict) -> list[dict]:
    """Extract tabular (Category, Question, Answer) rows from Bandai's General Rules FAQ (qa_rules.pdf)."""
    if not shutil.which("pdftotext"):
        return []
    try:
        xml_bytes = subprocess.check_output(["pdftotext", "-bbox", str(pdf_path), "-"], stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        return []
    root = ET.fromstring(xml_bytes)
    ns = {"x": "http://www.w3.org/1999/xhtml"}

    rulings: list[dict] = []
    seq = 0
    saved_cols: tuple[float, float] | None = None
    for page in root.findall(".//x:page", ns):
        words = [
            (float(w.attrib["xMin"]), float(w.attrib["yMin"]), float(w.attrib["xMax"]), float(w.attrib["yMax"]), w.text)
            for w in page.findall(".//x:word", ns)
            if w.text
        ]
        if not words:
            continue

        q_hdr = [w for w in words if w[4] == "Question" and w[1] < 140]
        a_hdr = [w for w in words if w[4] == "Answer" and w[1] < 140]
        c_hdr = [w for w in words if w[4] == "Category" and w[1] < 140]
        if q_hdr and a_hdr and c_hdr:
            header_y = max(q_hdr[0][3], a_hdr[0][3], c_hdr[0][3])
            body = [w for w in words if w[1] > header_y + 4.0]
            q_col_x = c_hdr[0][2] + 30.0  # ~129pt (Category ~59..105, Question starts ~136.6)
            lines_by_y: dict[int, list[tuple]] = {}
            for w in body:
                lines_by_y.setdefault(round(w[1] / 4.0), []).append(w)
            splits = []
            for line in lines_by_y.values():
                line.sort(key=lambda w: w[0])
                for a, b in zip(line, line[1:]):
                    if b[0] - a[2] >= 6.0 and 340.0 <= b[0] <= a_hdr[0][0] + 10.0:
                        splits.append(b[0])
            a_col_x = min(splits) - 3.0 if splits else 350.0
            saved_cols = (q_col_x, a_col_x)
        elif saved_cols is not None:
            header_y = 0.0
            q_col_x, a_col_x = saved_cols
            body = words
        else:
            continue

        cat_words = [w for w in body if w[0] < q_col_x]
        q_words = [w for w in body if q_col_x <= w[0] < a_col_x]
        a_words = [w for w in body if w[0] >= a_col_x]
        if not q_words:
            continue

        q_lines: list[tuple[float, float, list[tuple]]] = []
        for w in sorted(q_words, key=lambda w: (w[1], w[0])):
            if not q_lines or w[1] - q_lines[-1][1] > 10.0:
                q_lines.append((w[1], w[3], [w]))
            else:
                ymin, ymax, ws = q_lines[-1]
                ws.append(w)
                q_lines[-1] = (ymin, max(ymax, w[3]), ws)

        for idx, (qy0, qy1, qws) in enumerate(q_lines):
            prev_mid = (q_lines[idx - 1][1] + qy0) / 2.0 if idx > 0 else header_y
            next_mid = (qy1 + q_lines[idx + 1][0]) / 2.0 if idx + 1 < len(q_lines) else 9999.0
            aws = [w for w in a_words if prev_mid <= w[1] < next_mid]
            cws = [w for w in cat_words if prev_mid <= w[1] < next_mid + 12.0]
            q_text = _join_words([(w[1], w[0], w[4]) for w in qws])
            a_text = _join_words([(w[1], w[0], w[4]) for w in aws])
            cat_text = _join_words([(w[1], w[0], w[4]) for w in cws]) or "General Rules"
            if not q_text or not a_text:
                continue
            seq += 1
            ruling = {
                "id": f"{doc['id']}-{seq:03d}",
                "category": cat_text,
                "document": doc["id"],
                "date": doc.get("updated"),
                "question": q_text,
                "answer": a_text,
                "source": doc["url"],
            }
            rulings.append({k: v for k, v in ruling.items() if v is not None})
    return rulings


def parse_qa_pdf(pdf_path: Path, doc: dict) -> list[dict]:
    """Extract tabular (Card No., Question, Answer) rows from an official Bandai Card Q&A PDF via pdftotext -bbox."""
    if not shutil.which("pdftotext"):
        return []
    try:
        xml_bytes = subprocess.check_output(["pdftotext", "-bbox", str(pdf_path), "-"], stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        return []
    root = ET.fromstring(xml_bytes)
    ns = {"x": "http://www.w3.org/1999/xhtml"}

    rulings: list[dict] = []
    seq = 0
    saved_q_col_x: float | None = None
    saved_a_col_x: float | None = None
    for page in root.findall(".//x:page", ns):
        words = []
        for w in page.findall(".//x:word", ns):
            if not w.text:
                continue
            words.append((
                float(w.attrib["xMin"]),
                float(w.attrib["yMin"]),
                float(w.attrib["xMax"]),
                float(w.attrib["yMax"]),
                w.text,
            ))
        if not words:
            continue

        # Detect table header ("Question" and "Answer" column headers); continuation pages reuse page 1's columns.
        q_hdr = [w for w in words if w[4] == "Question" and w[1] < 140]
        a_hdr = [w for w in words if w[4] == "Answer" and w[1] < 140]
        if q_hdr and a_hdr:
            header_y = max(q_hdr[0][3], a_hdr[0][3])
            name_hdr = [w for w in words if w[4] == "Name" and w[1] < 140]
            q_col_x = (name_hdr[0][2] + 18.0) if name_hdr else 155.0
            body = [w for w in words if w[1] > header_y + 4.0]
            if not body:
                continue
            lines_by_y: dict[int, list[tuple]] = {}
            for w in body:
                lines_by_y.setdefault(round(w[1] / 4.0), []).append(w)
            splits = []
            for line in lines_by_y.values():
                line.sort(key=lambda w: w[0])
                for a, b in zip(line, line[1:]):
                    if b[0] - a[2] >= 12.0 and 300.0 <= b[0] <= a_hdr[0][0] + 10.0:
                        splits.append(b[0])
            a_col_x = min(splits) - 3.0 if splits else (q_hdr[0][0] + a_hdr[0][0]) / 2.0 + 15.0
            saved_q_col_x, saved_a_col_x = q_col_x, a_col_x
        elif saved_q_col_x is not None and saved_a_col_x is not None:
            header_y = 0.0
            q_col_x, a_col_x = saved_q_col_x, saved_a_col_x
            body = words
        else:
            continue

        # Partition body words into columns
        card_words = [w for w in body if w[0] < 90.0 and CARD_NO_RE.fullmatch(w[4])]
        q_words = [w for w in body if q_col_x <= w[0] < a_col_x]
        a_words = [w for w in body if w[0] >= a_col_x]
        if not card_words or not q_words:
            continue

        # Sort card anchors top-to-bottom. Each Q&A row in Bandai's PDF has one card_no anchor.
        # Wait: Card No. sits near the vertical middle/bottom of its row, while Question starts at top of row.
        # Compute vertical clusters of Question lines (gaps > 22pt start a new Q&A row!).
        q_lines: list[tuple[float, float, list[tuple]]] = []  # (y_min, y_max, words)
        for w in sorted(q_words, key=lambda w: (w[1], w[0])):
            if not q_lines or w[1] - q_lines[-1][1] > 10.0:
                q_lines.append((w[1], w[3], [w]))
            else:
                ymin, ymax, ws = q_lines[-1]
                ws.append(w)
                q_lines[-1] = (ymin, max(ymax, w[3]), ws)

        # Pair each Q block with the Answer words in its vertical band and the nearest Card No. anchor!
        for idx, (qy0, qy1, qws) in enumerate(q_lines):
            prev_mid = (q_lines[idx - 1][1] + qy0) / 2.0 if idx > 0 else header_y
            next_mid = (qy1 + q_lines[idx + 1][0]) / 2.0 if idx + 1 < len(q_lines) else 9999.0
            aws = [w for w in a_words if prev_mid <= w[1] < next_mid]
            # Card No. sits anywhere from qy0 - 5 down to next_mid (often vertically centered or slightly below qy1)
            cands = [w for w in card_words if prev_mid <= w[1] <= next_mid + 10.0]
            if not cands:
                # Fallback: closest card_word within 80pt
                cands = sorted(card_words, key=lambda w: abs(w[1] - (qy0 + qy1) / 2.0))[:1]
            card_no = cands[0][4] if cands else None
            q_text = _join_words([(w[1], w[0], w[4]) for w in qws])
            a_text = _join_words([(w[1], w[0], w[4]) for w in aws])
            if not q_text or not a_text:
                continue
            seq += 1
            ruling = {
                "id": f"{doc['id']}-{seq:03d}",
                "card": card_no,
                "document": doc["id"],
                "date": doc.get("updated"),
                "question": q_text,
                "answer": a_text,
                "source": doc["url"],
            }
            rulings.append({k: v for k, v in ruling.items() if v is not None})
    return rulings


def _validate(name: str, data: dict) -> None:
    schema = json.loads((opjson.SCHEMAS / name).read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(data))
    if errors:
        raise ValueError(f"{name} validation failed:\n" + "\n".join(f"{e.json_path}: {e.message}" for e in errors[:15]))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Fetch and parse Bandai official rules, errata, and Q&A rulings.")
    ap.add_argument("--refresh", action="store_true", help="re-fetch cached HTML and PDFs")
    ap.add_argument("--no-pdfs", action="store_true", help="skip downloading/parsing FAQ PDFs")
    args = ap.parse_args(argv)

    rules_html = fetch_cached(RULES_URL, CACHE / "rules.html", args.refresh).decode("utf-8", errors="replace")
    errata_html = fetch_cached(ERRATA_URL, CACHE / "errata.html", args.refresh).decode("utf-8", errors="replace")
    faq_html = fetch_cached(FAQ_URL, CACHE / "faq.html", args.refresh).decode("utf-8", errors="replace")

    rule_docs = parse_rule_documents(rules_html)
    dates = [d["updated"] for d in rule_docs if "updated" in d] + [LANGUAGE_RULES["updated"]]
    rules_doc = {
        "fetchedThrough": max(dates),
        "source": RULES_URL,
        "coreRules": CORE_RULES,
        "documents": rule_docs,
        "languageRules": LANGUAGE_RULES,
    }

    errata_entries = parse_errata(errata_html)
    errata_dates = [e["date"] for e in errata_entries if "date" in e]
    errata_doc = {
        "updated": max(errata_dates) if errata_dates else rules_doc["fetchedThrough"],
        "source": ERRATA_URL,
        "entries": errata_entries,
    }

    faq_docs = parse_faq_documents(faq_html)
    all_rulings: list[dict] = []
    if not args.no_pdfs:
        for doc in faq_docs:
            pdf_file = PDF_CACHE / f"{doc['id']}.pdf"
            try:
                fetch_cached(doc["url"], pdf_file, args.refresh, delay=PDF_DELAY_S)
            except Exception as exc:
                print(f"warn: failed to fetch {doc['url']}: {exc}")
                continue
            if doc["id"] == "qa_rules":
                all_rulings.extend(parse_rules_qa_pdf(pdf_file, doc))
            else:
                all_rulings.extend(parse_qa_pdf(pdf_file, doc))

    faq_dates = [d["updated"] for d in faq_docs if "updated" in d]
    rulings_doc = {
        "fetchedThrough": max(faq_dates) if faq_dates else rules_doc["fetchedThrough"],
        "source": FAQ_URL,
        "documents": faq_docs,
        "rulings": all_rulings,
    }

    _validate("rules.schema.json", rules_doc)
    _validate("errata.schema.json", errata_doc)
    _validate("rulings.schema.json", rulings_doc)

    RULES_DIR.mkdir(parents=True, exist_ok=True)
    opjson.write_atomic(RULES_DIR / "rules.json", json.dumps(rules_doc, indent=2, ensure_ascii=False) + "\n")
    opjson.write_atomic(RULES_DIR / "errata.json", json.dumps(errata_doc, indent=2, ensure_ascii=False) + "\n")
    opjson.write_atomic(RULES_DIR / "rulings.json", json.dumps(rulings_doc, indent=2, ensure_ascii=False) + "\n")
    print(f"rules: {len(rule_docs)} documents (through {rules_doc['fetchedThrough']})")
    print(f"errata: {len(errata_entries)} entries across {len({e['card'] for e in errata_entries})} cards (updated {errata_doc['updated']})")
    print(f"rulings: {len(all_rulings)} Q&A rulings from {len(faq_docs)} FAQ documents across {len({r['card'] for r in all_rulings if 'card' in r})} cards")


if __name__ == "__main__":
    main()

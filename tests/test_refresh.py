import collections
import re
from pathlib import Path

import images
import refresh

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "refresh.yml"


def stems(commands):
    return [(Path(c[1]).stem, c[2:]) for c in commands]


def test_a_daily_run_crawls_again_and_refreshes_nothing_weekly():
    got = stems(refresh.commands(weekly=False, cached=False))
    assert [s for s, _ in got] == [
        "crawl_bandai", "import_bandai", "import_texts", "images", "check_blocks", "import_tcgplayer",
        "link_reprint_art", "import_logos", "import_sealed", "import_key_art", "import_limitless",
        "crawl_bandai", "import_bandai_ja", "import_sealed_ja",
        "crawl_bandai", "import_bandai_lang",
        "crawl_bandai", "import_bandai_lang",
        "import_bandai_cn", "import_bandai_kr", "import_rules", "import_cardmarket",
        "images", "link_twins", "enrich", "check_blocks", "enrich_sealed", "infer_finishes",
        "build_translations", "sources", "uuids", "readme_counts",
    ]
    assert got[0] == ("crawl_bandai", ["--refresh"])
    assert got[3] == ("images", ["fetch"]) and got[22] == ("images", ["fetch"])
    assert ("check_blocks", []) in got
    assert ("check_blocks", ["--fill-missing"]) in got
    assert ("crawl_bandai", ["--language", "ja", "--refresh"]) in got
    assert ("crawl_bandai", ["--language", "fr", "--refresh"]) in got
    assert ("crawl_bandai", ["--language", "asia-en", "--refresh"]) in got
    assert ("import_logos", []) in got and ("import_bandai_ja", []) in got
    assert ("import_bandai_cn", []) in got and ("import_bandai_kr", []) in got
    assert ("import_rules", []) in got and ("import_cardmarket", []) in got


def test_a_weekly_run_refreshes_slow_sources_once():
    got = stems(refresh.commands(weekly=True, cached=False))
    assert ("import_logos", ["--refresh"]) in got
    assert ("import_bandai_ja", ["--refresh-products"]) in got
    assert ("import_bandai_lang", ["--language", "fr", "--refresh-products"]) in got
    assert ("import_bandai_lang", ["--language", "asia-en"]) in got
    assert ("import_bandai_cn", ["--refresh"]) in got
    assert ("import_bandai_kr", ["--refresh"]) in got
    assert ("import_rules", ["--refresh"]) in got
    assert ("import_cardmarket", ["--fetch"]) in got
    # import_logos has just fetched the pages import_key_art reads, into the same cache.
    assert ("import_key_art", []) in got


def test_a_cached_run_reads_cached_pages_without_crawling():
    got = stems(refresh.commands(weekly=True, cached=True))
    assert ("crawl_bandai", []) in got
    assert ("crawl_bandai", ["--language", "ja"]) in got
    assert ("crawl_bandai", ["--language", "fr"]) in got
    assert ("crawl_bandai", ["--language", "asia-en"]) in got
    assert ("import_bandai_cn", []) in got
    assert ("import_bandai_kr", []) in got
    assert ("import_rules", []) in got
    assert ("import_cardmarket", []) in got


def test_prepare_forgets_misses_clears_limitless_weekly_and_moves_tcgcsv_aside(tmp_path):
    (tmp_path / "images" / "tcgplayer").mkdir(parents=True)
    (tmp_path / "images" / "tcgplayer" / "1.img").write_bytes(b"")
    (tmp_path / "limitless").mkdir()
    (tmp_path / "tcgcsv").mkdir()
    refresh.prepare(weekly=False, fresh_tcgcsv=False, cache=tmp_path)
    assert not (tmp_path / "images" / "tcgplayer" / "1.img").exists()
    assert (tmp_path / "limitless").exists() and (tmp_path / "tcgcsv").exists()
    refresh.prepare(weekly=True, fresh_tcgcsv=True, cache=tmp_path, today="2026-11-30")
    assert not (tmp_path / "limitless").exists()
    assert not (tmp_path / "tcgcsv").exists() and (tmp_path / "tcgcsv.2026-11-30").is_dir()


def test_prepare_does_nothing_for_a_cache_with_no_images_limitless_or_tcgcsv(tmp_path):
    refresh.prepare(weekly=True, fresh_tcgcsv=True, cache=tmp_path, today="2026-11-30")
    assert list(tmp_path.iterdir()) == []


def test_prepare_replaces_an_earlier_move_aside_of_the_same_day(tmp_path):
    (tmp_path / "tcgcsv").mkdir()
    (tmp_path / "tcgcsv.2026-11-30").mkdir()
    (tmp_path / "tcgcsv.2026-11-30" / "old").write_text("x")
    refresh.prepare(weekly=False, fresh_tcgcsv=True, cache=tmp_path, today="2026-11-30")
    assert not (tmp_path / "tcgcsv.2026-11-30" / "old").exists()


def test_the_refresh_job_keeps_the_images_of_every_source():
    # The job keeps .cache/images as two Actions cache entries. Each entry's restore and save must list the same paths,
    # since a restore finds only an entry saved with the same paths. A source in neither entry would be downloaded
    # again by every run.
    lists = collections.defaultdict(list)
    for paths, key in re.findall(r"path: \|\n((?: +\.cache/images/\S+\n)+) +key: (images-[a-z]+)-", WORKFLOW.read_text()):
        lists[key].append(paths.split())
    assert sorted(lists) == ["images-bandai", "images-tcgplayer"]
    for key, (restore, save) in lists.items():
        assert restore == save, key
    assert {Path(p).name for restore, _ in lists.values() for p in restore} == {*images.DELAY_S, "hashes.json"}

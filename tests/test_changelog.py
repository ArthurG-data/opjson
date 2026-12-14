import gzip
import json

import changelog
import uuids


def _reg(**by_kind):
    r = uuids.empty()
    for kind, keys in by_kind.items():
        r[kind]["keys"] = dict(keys)
    return r


def test_changes_detects_added_retired_and_rekeyed_uuids():
    before = _reg(
        sets={"id:OP01": "u-set-1"},
        printings={
            "tcgplayer:100": "u-p-rekey",
            "bandai:en:OP01-001": "u-p-keep",
            "bandai:en:OP01-999": "u-p-retire",
        },
    )
    after = _reg(
        sets={"id:OP01": "u-set-1", "id:OP02": "u-set-2"},
        printings={
            "bandai:en:OP01-002": "u-p-rekey",
            "bandai:en:OP01-001": "u-p-keep",
            "bandai:ja:OP01-001": "u-p-add",
        },
        illustrations={"art:1": "u-art-1"},
    )
    diff = changelog.changes(before, after)
    assert diff["sets"] == {"added": ["u-set-2"], "retired": [], "rekeyed": []}
    assert diff["printings"] == {
        "added": ["u-p-add"],
        "retired": ["u-p-retire"],
        "rekeyed": [{"uuid": "u-p-rekey", "from": "tcgplayer:100", "to": "bandai:en:OP01-002"}],
    }
    assert diff["illustrations"] == {"added": ["u-art-1"], "retired": [], "rekeyed": []}


def test_write_emits_changes_json_gzip_and_markdown(tmp_path):
    before = _reg(sets={"id:OP01": "u-set-1"})
    after = _reg(sets={"id:OP01": "u-set-1", "id:OP02": "u-set-2"})

    changelog.write(before, after, since="v0.5.4", version="0.6.0", date="2026-12-13", dist=tmp_path)
    raw = (tmp_path / "Changes.json").read_bytes()
    gz = (tmp_path / "Changes.json.gz").read_bytes()
    assert gzip.decompress(gz) == raw
    assert gz[4:8] == bytes(4) and not (gz[3] & 0x08)

    doc = json.loads(raw.decode("utf-8"))
    assert doc["meta"] == {"version": "0.6.0", "date": "2026-12-13", "since": "v0.5.4"}
    assert doc["data"]["sets"]["added"] == ["u-set-2"]

    md = (tmp_path / "CHANGES.md").read_text(encoding="utf-8")
    assert "## Changes since v0.5.4" in md
    assert "| sets | 1 | 0 | 0 |" in md


def test_write_first_release_summary_when_before_is_empty(tmp_path):
    after = _reg(sets={"id:OP01": "u-set-1"}, cards={"id:OP01-001": "u-card-1"})
    changelog.write(uuids.empty(), after, since="v0.0.0", version="0.6.0", date="2026-12-13", dist=tmp_path)
    doc = json.loads((tmp_path / "Changes.json").read_text(encoding="utf-8"))
    assert doc["meta"]["since"] is None
    md = (tmp_path / "CHANGES.md").read_text(encoding="utf-8")
    assert "Initial UUID changelog: 2 live UUIDs" in md


def test_live_by_uuid_reports_retired_uuids_when_ja_printing_gains_twin():
    from test_uuids import bandai, card, cards, run

    sets1, files1, sealed1, reg = run(cards(card("OP01-001", bandai("OP01-001"), bandai("OP01-001~ja", language="ja"))))
    live1 = changelog.live_by_uuid(sets1, files1, sealed1)

    ja_twinned = {**bandai("OP01-001~ja", language="ja"), "twinOf": "OP01-001"}
    sets2, files2, sealed2, _ = run(cards(card("OP01-001", bandai("OP01-001"), ja_twinned)), reg)
    live2 = changelog.live_by_uuid(sets2, files2, sealed2)

    diff = changelog.changes(live1, live2)
    assert len(diff["versions"]["retired"]) == 1
    assert len(diff["illustrations"]["retired"]) == 1
    assert diff["versions"]["added"] == []
    assert diff["illustrations"]["added"] == []
    assert diff["printings"] == {"added": [], "retired": [], "rekeyed": []}

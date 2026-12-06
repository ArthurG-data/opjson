# Handoff to AutoMana: opjson's Uuids.json and meta.contractVersion (contract versions 1 and 2)

For the session working in the AutoMana repository. It covers opjson issue 16 (`Uuids.json`, contract version 1) and
the last item of issue 21 (`meta.contractVersion`, contract version 2). AutoMana has nothing to change first: every
change is a new file or a new `meta` key. `AllUuids.json` and the other files do not change.

AutoMana paths and lines are on `origin/dev` at `5d81fc9eb`, the merge of pull request 3839 (`feat(datasets): read
Uuids.json and resolve retired dataset UUIDs`) on 2026-12-06. Read them with `git show 5d81fc9eb:<path>`; a line may
have moved since.

## Which release carries it

The next opjson release after v0.5.1. Nothing is tagged yet for it, and merging this branch releases nothing by itself:
CI's `publish` job releases the next patch only when `sets/`, `data/` or `legality/` differ from the latest release,
and today they do not. It ships by either of these:

- the next daily refresh pull request that changes data, when the owner merges it: `publish` then builds with this
  code and attaches `Uuids.json` (v0.5.2 if nothing else is tagged first);
- a `v0.5.2` tag the owner pushes by hand after the merge: the `release` job runs `tools/release.sh`, which attaches
  every file `dist/SHA256SUMS` lists.

Neither needs a workflow change: `tools/release.sh` attaches whatever `SHA256SUMS` lists, and `Uuids.json` and its
gzip copy are listed there.

## What changes in the release

New files:

- `Uuids.json` and `Uuids.json.gz`: `{"meta": {"version", "date", "uuidsVersion": 1}, "data": {kind: {uuid: entry}}}`
  for the kinds `printings`, `oracles`, `sets` and `products`, and no other kind. The build validates it against
  `dataset_uuids.schema.json` (the copy opjson already ships) before it writes. `meta.version` and `meta.date` are the
  record files', so the file is always at the release's version.
  - A live entry is `{"id": <the record's key in AllPrintings/AllSets/AllProducts>}`; a printing also has `oracleId`
    (its card's); an oracle's `id` is the card number (its key in `AllCards.json`). `aliases` are former ids.
  - A UUID no live record holds is `{"status": "retired", "successors": [...]}`, with `id` and, for a printing,
    `oracleId` when known. `data/uuids.json` records no successors, so they are read from its bridges (the retired
    UUID's key now bridged to another UUID of the same kind). A successor may itself be retired.
  - Counts on `main` at `72c02d6`: 13,006 printings, 3,019 oracles, 92 sets and 532 products, all live. There is no
    retired UUID today, and no alias. No UUID is in two kinds.
- `SHA256SUMS` lists both new files.

Changed, and only this: `meta.contractVersion` is `2` in `AllSets.json`, `AllCards.json`, `AllPrintings.json` and
`AllProducts.json`. Their `data` is the same as v0.5.1's. `Legality.json` and `AllUuids.json` keep their `meta`.

Unchanged byte for byte: `AllUuids.json`, `Legality.json`, the four release schemas and the two shared schema copies.
opjson keeps `AllUuids.json` until AutoMana reads `Uuids.json` in prod.

## What AutoMana reads, and what moves

- `src/automana/core/services/app_integration/shared/release_loader.py:279` (`fetch_uuids_registry`) downloads the
  optional `Uuids.json` with `get_release_document(UUIDS_STEM)` (`release_files_api.py:52`) and answers None on a 404, so
  today's nightly load, which gets a 404, reads no registry. From the release on it finds the file, and
  `release_loader.py:315` (`read_uuids_registry`) parses it.
- `src/automana/core/services/app_integration/shared/dataset_uuids.py:212` (`parse_uuids_document`) rejects the file when
  `meta.uuidsVersion` is not 1, a UUID is in two kinds, or a successor is not a UUID of the same kind in the file.
  opjson's build checks each of these, so a rejection would mean the file changed shape.
- `release_loader.py:341` (`load_retired_uuids`) writes the retired UUIDs and skips retired sets. With no retired UUID
  in this release it writes nothing, and the pipeline reports no work.
- `src/automana/core/services/onepiece_catalog/opjson_service.py:160` (`ingest_retired_uuids`) is the step, and
  `src/automana/worker/tasks/pipelines.py:1057` puts it last in the opjson pipeline, so an outage cannot stop the
  catalogue.
- The four record files gain a `meta` key. `src/automana/core/services/app_integration/shared/release_files.py:86` reads `meta.version` and nothing else.
- AutoMana's loaders for `AllUuids.json` are untouched.
- In `docs/architecture/DATASET_UUID_CONTRACT.md` § Status per dataset, once the release is out and checked, delete the
  opjson rows that remain after pull request 22: "No `Uuids.json`...", "No retired entries with `successors`..." (opjson
  part), "The published registries come in three shapes..." (opjson part), and "The release has no
  `meta.contractVersion`" (opjson part), then change the date line. The other gaps in those rows are other datasets'.

## Order

1. Pull request 3839 merged into AutoMana's `dev` on 2026-12-06. It can reach prod before or after the release. Before
   the release, the loader gets a 404 for `Uuids.json` and does nothing. After the release and before 3839 is on prod,
   the file is a file the loader never asks for.
2. The owner merges opjson's `feat/uuids-file` and then releases (see above). Check
   `gh release view --repo ArthurG-data/opjson` lists `Uuids.json`, and that `meta.version` in `Uuids.json` equals the
   other files'.
3. AutoMana reads the file on the next nightly load, after both are deployed.

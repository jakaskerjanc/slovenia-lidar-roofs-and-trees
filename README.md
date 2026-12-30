# Slovenia Roofs

Makes 3D models of all buildings in Slovenia, with real roof shapes, and finds the trees, from the national laser scan. Meant for Sightline first, and for
anyone else later.

The country is cut into 912 chunks of 5 × 5 km. A chunk is done as a whole and gives one folder of results, so the work can stop,
go on, and be spread over machines. How it works and why: [design](docs/2026-12-28-national-design.md). An earlier trial on 17 km²:
[results](docs/2026-12-28-trial-results.md).

See them on a map: [demo](https://jakaskerjanc.github.io/slovenia-roofs/).

## With Docker

Needs Docker on Linux with an Intel or AMD processor, about 10 GB of free disk, and 4 GB of memory for each worker.
Everything is kept in the folder `data`.

    docker build -t slovenia-roofs .
    mkdir -p data
    alias roofs='docker run --rm -it --user $(id -u):$(id -g) -v $PWD/data:/data slovenia-roofs'

    roofs get              # building outlines, 200 MB
    roofs prepare          # cut the country into chunks, about 2 minutes; only once
    roofs run --limit 3    # do three chunks
    roofs run              # do all that are left
    roofs status           # what is done, failed and left, and how long it may take
    roofs finish           # put the results together in data/dist

For a long run in the background, which also goes on after the machine restarts:

    docker run -d --name roofs --restart on-failure:20 --user $(id -u):$(id -g) -v $PWD/data:/data slovenia-roofs run --workers 2
    docker logs -f roofs
    docker stop roofs      # safe at any time

## Without Docker

Needs [uv](https://docs.astral.sh/uv/). Then the same commands, as `uv run python -m roofs get` and so on. `uv run pytest` runs the tests.

## Trees

`run` also finds the trees: a middle, a height and a crown for each, for Sightline's shadows, map and 3D view. The trees of a chunk are work of
their own beside its buildings, called `E450N120-trees`. They need neither outlines nor Roofer, and cover the whole scan, also where there are no buildings.
Only the first levels of a scan file are fetched, about a sixth of it. `run --only trees` or `--only buildings` does one kind; so do `status` and `check`.
How it works, how well, and the layout of the files: [design](docs/2026-12-29-trees-national-design.md).

## On several machines

1. Copy the folder `data/plan` (140 MB) to each machine, so that all have the same chunks. Nothing else is needed.
2. Give each its part: `roofs run --part 1/3`, `--part 2/3`, `--part 3/3`. Or name chunks: `roofs run E450N120 E455N120`.
3. Collect the results: `rsync -a other:slovenia-roofs/data/results/ data/results/`, then `roofs check`.

To move a run that has begun, copy `data/plan` and `data/results`; `run` skips what is there. Do not let two machines share one data folder
over a network. On one machine any number of runs can share it.

If the machines see a common folder, such as a network drive, copy `data/plan` to it and use `roofs run --share <folder> --part 1/3`: the plan is
taken from there, chunks that are done there are skipped, and results are put there. The work itself stays on each machine's own disk.
`roofs collect <folder>/results` takes such results over, those that are missing here or newer.

## On Azure

`azure.sh` runs many parts at the same time on Azure Container Apps, each in a container with 1 core and 2 GB. It needs `az` (signed in), `jq`
and `curl` here, and a Container Apps environment that exists already: a student subscription may have only one. The one used is named at
the top of the script, with the other settings.

    ./azure.sh create      # storage and job; uploads the plan and the results so far, about 5 minutes
    ./azure.sh start       # 50 runs, each with its own part; `start 3 E560N175 ...` for a trial
    ./azure.sh status      # what runs, what is done, what failed
    ./azure.sh fetch       # copy new results to data/results and check them; also while it runs
    ./azure.sh stop        # finished chunks stay; `start` goes on with the rest
    ./azure.sh delete      # remove it all, so that it costs nothing more

A run that breaks off is tried twice more by Azure. After that, or for chunks that failed, use `start` again when all runs have ended.
The container comes from `ghcr.io/jakaskerjanc/slovenia-roofs`. GitHub tests and publishes it when the code changes: `latest` is `main`, and
each branch has a tag of its own, to be used with `ROOFS_IMAGE=... ./azure.sh create`.

## When something goes wrong

- **It was stopped or lost the network**: run the same command again. Scan squares that were fetched are kept.
- **A chunk failed**: the reason is in `data/failed`. The run goes on with the next chunk, and stops after three failures in a row.
- **A building failed**: it is marked so in the results, and does not hold up the others.
- **The outlines or the program changed**: `status` lists chunks that are out of date, `run --again` redoes them.

## Results

`data/results/<chunk>/` has `models.city.jsonl.gz` (CityJSON, LoD 2.2), `buildings.parquet` (a row for each building), `sightline.json.gz` and
`chunk.json` (counts, times and checksums). `data/results/<chunk>-trees/` has the trees of the chunk, one file for each map tile it touches, and a
`chunk.json` too. `finish` makes `data/dist` from them: `sightline/*.bin` (roofs), `trees/*.bin`, `buildings.parquet` and `cityjson.tar`.

The results are published as [GitHub Releases](https://github.com/jakaskerjanc/slovenia-roofs/releases), as the whole country would be over 1 GB in git:

    ./release.sh get        # bring the chunks of the newest release to data/results, to go on from
    ./release.sh publish    # check, put together, publish as results-<today>, and build the demo page anew

Both need `gh`, signed in, and `publish` also `jq`. With a tag such as `results-2026-12-28`, `publish` puts new files in a release that exists. It
refuses if the newest release has chunks that are not here. The buildings are made with EUBUCCO's outlines, so they are under ODbL 1.0
(share-alike), with the sources named below. The trees come from the scan alone and are under CC BY 4.0. In a release they are `trees.tar`, for
Sightline, and `tree-chunks.tar`, to go on from; `ONLY=buildings ./release.sh get` leaves them out.

The `status` of a building:

| | |
|---|---|
| `measured` | the model typically lies within 0.5 m of the scan |
| `uncertain` | there is a model, but it fits badly, is a plain block, rises over 2 m above the scan, or could not be measured |
| `failed` | the building is in the scan, but Roofer could not model it |
| `not on scan` | the outline has building points on less than half of it: underground, gone, or not recognised in the scan |
| `no scan` | nothing to work with |

`height` is the top of the model above the ground, `scan_height` the top of anything in the scan there, such as a church tower the model lacks.
`scan` says which survey was used. `LSS_2011-2015` is the old one, used for about a tenth of the country that the open copy of the new scan lacks.
To replace it, put the GKOT file of a square from GURS in `data/scan` and use `run --better`.

## The demo page

`uv run python -m roofs page` builds it in `build/page` from `site` and `data/results`; look at it with
`python3 -m http.server --directory build/page`. Every push to `main` that passes the tests publishes it, and so does `release.sh publish`,
always with the chunks of the newest release.
It draws the ground flat, so each building and tree stands at height 0. Clicking a building shows its numbers and where its CityJSON is.
The page keeps its own compact files of models, described in `roofs/page.py`; to use the models elsewhere, take the CityJSON. The trees are not
stored with it: the page reads them from [Sightline](https://sightline.jakas.si/), which publishes the files of `trees.tar`. Both together would take about
1 GB for the whole country, the most that GitHub Pages allows; the models alone take about half. **After a new release, trees that Sightline does not have
yet are missing on the page** until its `country.json` names that release.

## Outlines from GURS

EUBUCCO's outlines come with a share-alike licence. To use GURS's own file of above-ground outlines instead, download it by hand, put it in
`data/outlines/gurs` before `prepare`, and use `prepare --outlines gurs`. **This has only been tried with a small extract from GURS, not with
the national file.**

## Sources

Scan: Geodetska uprava Republike Slovenije, CLSS 2023–2025 and LSS 2011–2015, CC BY 4.0, from Flai's open copy.
Demo page: [MapLibre](https://maplibre.org), map by OpenFreeMap from OpenStreetMap, aerial photo by Esri.
Outlines: EUBUCCO v0.2, ODbL 1.0, from GURS and others; or GURS, CC BY 4.0. Models: [Roofer](https://github.com/3DBAG/roofer) v1.1.0-beta.2.

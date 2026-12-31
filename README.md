# Slovenia LiDAR Roofs and Trees

3D models of all buildings in Slovenia, with real roof shapes, and all its trees, made from the national laser scan.

**1,429,348 buildings** and **115 million trees**, covering the whole country.
[See them on a map](https://jakaskerjanc.github.io/slovenia-lidar-roofs-and-trees/) ·
[Download](https://github.com/jakaskerjanc/slovenia-lidar-roofs-and-trees/releases/latest)

## Motivation

[Sightline](https://sightline.jakas.si/) plans photos with the sun, the moon and golden light, using real terrain and buildings. Whether
a spot is in the sun at a given minute depends on what stands in the way, and a flat-topped block or a missing tree casts the wrong shadow.
The laser scan of Slovenia is open and has both the roofs and the trees, so this project turns it into data small enough to publish and draw.
It was made for Sightline first, but anyone can use it.

## Input data

| | What | Licence |
|---|---|---|
| Laser scan | Point clouds of Geodetska uprava Republike Slovenije (GURS) in 21,419 squares of 1 × 1 km, from [Flai](https://flai.ai)'s open copy. 19,244 squares are from CLSS 2023–2025. The other 2,175, which that copy lacks, are from the older and thinner LSS 2011–2015. | CC BY 4.0 |
| Building outlines | [EUBUCCO](https://eubucco.com) v0.2, gathered from GURS and others | ODbL 1.0 |

Roofs are modelled from the scan and outlines with [Roofer](https://github.com/3DBAG/roofer) v1.1.0-beta.2. Trees come from the scan alone.

## The release

The data is in [GitHub Releases](https://github.com/jakaskerjanc/slovenia-lidar-roofs-and-trees/releases), not in git. The country is cut into
chunks of 5 × 5 km, named by their south-west corner in kilometres of EPSG:3794, such as `E450N120`.

| File | Size | What is in it |
|---|---|---|
| `cityjson.tar` | 883 MB | Building models: CityJSON 2.0, LoD 2.2, in EPSG:3794, one `<chunk>.city.jsonl.gz` for each of the 912 chunks with buildings |
| `buildings.parquet` | 60 MB | A row for each building: id, scan used, status, area, heights and fit |
| `sightline.tar` | 101 MB | Roofs for Sightline, one file for each map tile of zoom 14 |
| `trees.tar` | 499 MB | Trees for Sightline, one file for each map tile of zoom 14: place, ground, height, crown ([layout](docs/2026-12-29-trees-national-design.md#the-files)) |
| `chunks.tar` | 1.1 GB | Building results by chunk, to go on from |
| `tree-chunks.tar` | 512 MB | Tree results by chunk, to go on from |
| `about.json`, `SHA256SUMS` | | Counts, sources and checksums |

The building files are under **ODbL 1.0** (share-alike), because of the outlines. The trees are under **CC BY 4.0**. Name the sources in both cases.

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

## Running it

See [running it](docs/running.md): setup, running on one or many machines, and publishing. How it works and why:
[buildings](docs/2026-12-28-national-design.md), [trees](docs/2026-12-29-trees-national-design.md), [trial](docs/2026-12-28-trial-results.md).

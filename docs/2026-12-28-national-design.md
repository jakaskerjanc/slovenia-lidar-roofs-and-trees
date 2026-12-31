# All of Slovenia, in chunks: design

28 December 2026. Asked for: a pipeline for the whole country that runs on other machines too, and can be split into chunks to go on
elsewhere or after a failure. The rest is the builder's choice. It follows the [trial](2026-12-28-trial-results.md). How to use it is in
the [running it](running.md).

## The chunk

A chunk is 5 × 5 km, 25 squares of the scan, up to 21,600 buildings (Ljubljana) and mostly far fewer. There are 912 with buildings.

- Smaller chunks would fetch more twice: a building at the edge needs the square next door, and even one building there costs 5 to 20 MB,
  as the coarse layers of a scan file cannot be cut.
- Larger ones lose more when something fails, and are harder to spread.

A building belongs to the chunk its middle lies in, so chunks need nothing from each other, and their results only have to be put
side by side.

## Steps

| Command | Does | Where |
|---|---|---|
| `get` | fetches outlines and Roofer, checked by checksum | once |
| `prepare` | cleans outlines, cuts them into chunks, lists the scan files | once, then copied |
| `run` | per chunk: scan, Roofer, measuring | anywhere |
| `status`, `check` | what is done, and whether copies are whole | anywhere |
| `finish` | Sightline's files, one table, CityJSON | where all results are |

## Why it can be stopped and moved

- A result folder appears only when its chunk is finished, by renaming. There is no list of done chunks that could disagree with the results.
- Inside a chunk each fetched square and each modelled square is kept until the chunk is done, so a new try goes on from there.
- A chunk is locked by the system while a process works on it. The lock goes away with the process, so none is left behind by a crash.
  This does not work across a network folder, hence one data folder for each machine.
- `--part 2/5` is worked out from the plan alone, so machines need not talk to each other.
- Results carry a stamp: pipeline version, Roofer version, checksum of the chunk's outlines. If one changes, the result counts as out of
  date, but is only redone when asked.
- The same chunk gives the same bytes here and in Docker.

## When something fails

- Network: each request is tried six times, over a minute. Then the chunk fails, the run goes on, and stops after three failures in a row.
- Roofer drops a whole square for one bad outline and reports success. What is left out is tried again in halves until the bad outline
  is found; only that building is marked `failed`. If more than one in twenty fail this way, the fault is taken to be elsewhere and the chunk fails.
- The run stops when less than 5 GB is free on the disk.

## The old scan

2,175 squares are missing from the open copy of the new scan. The same copy has all of them from 2011-2015: thinner, and up to 15 years old.
They are used, and marked in the results. GURS's site refuses scripts, so the new scan of these squares has to be downloaded by hand; `run --better`
then redoes the chunks concerned.

## First chunks

Eight chunks with 4,542 buildings were done on 28 December 2026, in Docker with two workers. They were stopped twice on the way.

- 3,729 measured, 195 uncertain, 21 failed, 597 not on the scan.
- The Piran squares give the same 1,638 models as the trial; heights are within 1 cm for 99.9%.
- 1.6 MB/s, and 3.1 GB fetched where the plan guessed 4.3. So the 1.7 TB guessed for the country is rather too much; all eight are at
  the western border or in the old scan, so this is no firm figure. At that speed the country takes 10 to 13 days here.
- Sightline's own reader reads the first 3,054 models from `finish` without errors.

## Not in here

- Renting a server, publishing the results or the image: to be decided.
- The final outlines. With EUBUCCO's, the results fall under its share-alike licence. Using GURS's file changes all outlines, so it
  should be settled **before** the long run, or everything is done twice.

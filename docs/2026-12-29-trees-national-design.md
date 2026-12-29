# Trees for all of Slovenia

The trees of Ljubljana ([design](2026-12-28-trees-design.md)) were found in full scan files on one computer. This is how the same is done
for the country, in the pipeline that makes the buildings. Its aim: at least 90% of the open ground gets the same shade from the trees as from the scan, in
files small enough to publish and to draw.

## What is done

- **Trees are work of their own**, beside the buildings of a chunk and named `E450N120-trees`. So chunks of buildings that are done stay valid,
  chunks without buildings get trees too, and the trees do not fall under the licence of the outlines. The list comes from `data/plan/scan.json`, so a
  plan that is already on a share needs no change.
- **Only levels 0 to 2 of a scan file are fetched**, about 17% of its bytes. Cells without a point are taken to be like the nearest one within 2.5 m.
- **A square is seen with 20 m around it**, also over the edge of the chunk. A tree belongs to the square that its middle lies in.
- **Trees well inside a wood are fewer**: more than 12 m from a clearing of 5 m, tops stand at least 4.5 m apart. No shadow of theirs reaches open ground that the trees in front do
  not shade already.
- **The files have coarser units** (below).

`finish` puts the parts of a map tile together where it lies in several chunks.

## How well

Share of open ground with the right shade, for the sun at 12°, 22° and 40°, against the whole scan of the same place:

| Square | | Whole scan, all trees | As built |
|---|---|---|---|
| 464_98 | Ljubljana, city | 93.0 / 93.3 / 94.8 | 92.3 / 92.8 / 94.5 |
| 460_101 | Ljubljana, Rožnik | 93.1 / 91.8 / 90.5 | 92.7 / 91.7 / 91.2 |
| 590_185 | Goričko | 95.0 / 94.8 / 96.1 | 94.9 / 95.0 / 96.2 |
| 510_58 | dense forest, Bela krajina | 99.1 / 98.5 / 93.8 | 99.1 / 98.6 / 92.8 |
| 460_50 | dense forest, old scan | 100 / 100 / 99.4 | 99.9 / 100 / 99.1 |

Tried and not used: one pass instead of two (a quarter fewer trees in the city, but Rožnik falls to 89.7) and wider crowns
(no gain), leaving out trees that others cover (no gain), and levels 0 and 1 only (heights come out 1.4 m too low).

The last column is of the files that the test run below made, or of the same steps on this computer (464_98 and 590_185).

## The test run on Azure

Seven chunks of trees on 29 December 2026, each in a container with 1 core and 2 GB:

| Chunk | | Squares | Trees | Fetched | Time |
|---|---|---|---|---|---|
| E460N100 | Ljubljana | 25 | 98,258 | 0.8 GB | 152 s |
| E505N55, E505N60, E510N55, E510N60 | dense forest | 100 | 692,712 | 6.4 GB | 184 to 260 s each |
| E460N50 | old scan | 20 | 151,227 | 0.9 GB | 200 s |
| E410N130 | high mountains, large scan files | 25 | 189,201 | 3.8 GB | 421 s |

Together 1.13 million trees in 4.9 MB, or 4.35 bytes each. None ran out of memory, but the largest of them, E410N130, is only 63rd of 950 by the size of its scan
files. So five of the heaviest were done the same way after that. Memory is the highest value that Azure shows, one for each minute:

| Chunk | | Trees | Fetched | Time | Memory |
|---|---|---|---|---|---|
| E410N115 | the most scan in the country | 132,543 | 5.9 GB | 523 s | 1.04 GB |
| E400N120 | the largest single square | 136,447 | 4.1 GB | 467 s | 0.97 GB |
| E395N130 | | 171,865 | 4.4 GB | 495 s | 0.87 GB |
| E405N115 | | 137,443 | 4.7 GB | 448 s | 0.93 GB |
| E480N145 | | 192,935 | 3.3 GB | 378 s | 0.85 GB |

What takes memory is the size of the scan, not the number of trees. For the whole country, from this and from 24 random squares:

- about 120 million trees in **about 0.5 GB**, and as much again in the release for the same by chunk;
- 60 to 80 hours of containers for the trees, and about 100 for the buildings that are left. With 50 containers that is 3 to 4 hours, and
  about 17 to 20 dollars at the list price, less what Azure gives free each month.

After that the trees of all 202 chunks whose buildings were done were found in one go: 197 chunks in 50 containers took 36 minutes, about 22 container hours,
and none failed. With the tests before, 209 chunks hold 27.8 million trees in 117 MB, or 4.2 bytes each. The highest memory was 1.12 GB.

Sightline drew the dense forest, 526,000 trees in view, at 17 ms a frame, the same as Ljubljana with 304,000.

## The files

`<x>-<y>.bin`, a map tile of zoom 14, packed with gzip. After one byte with the format, 2, come varints (seven bits in a byte, the lowest
first):

1. 128 counts: how many trees each row has. A row is 32 steps high; the tile is 4096 steps wide and high, 0.4 m each. Rows go from north to south, and trees in a
   row from west to east.
2. For all trees, one column after another: x as the step from the tree before, in each row from 0; y within the row; the ground above the sea in 0.5 m, as the
   zigzag step from the tree before; height in 0.5 m; radius in 0.25 m; start of the crown in 2 m; how far the top may be off, in whole metres.

That is about 4.5 bytes for a tree; format 1, with 0.1 m everywhere, took 6.6. A tile without trees has a file too: a missing file means that nothing is known there.

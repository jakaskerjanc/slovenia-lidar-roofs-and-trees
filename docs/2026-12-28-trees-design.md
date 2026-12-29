# Trees for Sightline: design

> Ljubljana only, and the command `roofs trees` for it is gone. The whole country: [design](2026-12-29-trees-national-design.md).

28 December 2026. Approved the same day. Items marked **(my call)** were filled in by the builder, not asked for.

## Why

Sightline works out where shadows land from terrain and buildings. It knows no trees, so it shows open sun where a row of trees stands
in the way. The laser scan this project already uses for roofs has the trees too.

## Goals

1. Every tree in the prepared area, with the height the scan measured, as a file Sightline can read.
2. Trees in Sightline's 3D and camera views, casting shadows, and on its map.
3. Trees in every check: whether the sun or moon can be seen, and light on the subject and the backdrop.

## Decided by the owner

- A tree is **solid**, like a building, all year.
- Its height comes from the lidar.
- Trees are **separate objects**, not a grid of heights.

## Not in this work

Kinds of trees, bare trees in winter, growth since the scan, bushes under 3 m, the rest of the country.

It fails if the picture and the checks disagree, if a tree file that does not load gives "clear", or if anything changes outside the
prepared area.

## Approaches

| | What | Trade-off |
|---|---|---|
| 1. Height grid | The measured height of every 2 × 2 m | Follows the scan best; a lumpy mass, larger files |
| **2. Separate trees** | Place, height and width of each tree, drawn as a simple crown | Recognisable trees, small files; single trees in dense forest are partly guesswork |
| 3. Trees in the picture only | Nothing in the checks | Least work, but picture and verdict disagree |

The owner chose **2**. The builder had recommended 1.

## Tried beforehand

Three squares of 1 km², from the scans of ljubljana-driver, with the sun at 22°. A rounded crown was best of three shapes.

| Square | Trees found | Open ground with the right shade: no trees at all | with separate trees |
|---|---|---|---|
| 461_101, centre and Tivoli | 1,821 | 67% | 91% |
| 460_101, Rožnik | 4,019 | 47% | 88% |
| 465_100, east | 2,776 | 79% | 96% |

"Right" is the same as with the measured grid at 1 m. Where they differ, it is mostly too little shade. The circles cover only 54 to 75%
of the measured crown area, so there is room to improve. Tree tops are exact; elsewhere on a crown the height is typically 3 m off.

Sightline's terrain in Slovenia is bare ground: under tall trees on Rožnik it lies 0.3 m from the ground points of the scan. So trees are not
counted twice.

## As built

368,451 trees in 39 files, 2.3 MB. The same comparison with the finished program, on the middle 440 m of six squares, for three heights of the sun.
Each figure is the share of open ground with the right shade, with separate trees and, in brackets, with no trees at all.

| Square | Sun at 12° | Sun at 22° | Sun at 40° |
|---|---|---|---|
| 460_101, Rožnik | 93.0 (25.7) | 91.8 (40.4) | 90.5 (57.5) |
| 461_101, centre and Tivoli | 93.3 (63.8) | 94.9 (66.2) | 95.4 (81.7) |
| 465_100, east | 97.2 (83.4) | 97.6 (84.8) | 98.6 (93.6) |
| 459_99, not used while building | 93.8 (50.8) | 94.1 (70.5) | 95.2 (83.7) |
| 463_99, not used while building | 98.1 (66.7) | 95.3 (42.4) | 94.2 (42.8) |
| 464_98, not used while building | 93.0 (64.1) | 93.3 (77.9) | 94.8 (85.3) |

So the goal of 90% is met on all of them, by the least on Rožnik. The missing and the surplus shade are now about equal. About one tree in 400 has a
crown over 12 m in radius, up to 18.8 m: those are neighbours the scan does not tell apart.

## In this project

A new command, `trees`, apart from `run`. It needs no outlines and no Roofer, so the choice of outlines does not affect it, the results
are not under the share-alike licence, and finished building chunks stay valid. **(my call)**

1. **Read** ground, buildings and vegetation from full scan files in a folder. First that is `ljubljana-driver/data/lidar`, read only.
2. **Heights:** highest vegetation over ground on 1 m cells, without buildings, single stray points, and anything under 3 m or over 50 m.
3. **Split** into trees at their tops. Squares are read with a margin of 20 m, and a tree belongs to the square its top is in.
4. **Describe** each tree: middle, height, crown radius, height where the crown starts, and how far the real top may be above or below.
5. **Write** one file per map tile of zoom 14, `<x>-<y>.bin`, for the same 39 tiles as the measured roofs. By the trial that is 200,000 to
   450,000 trees in 1 to 3 MB.

## In Sightline

- **Files** in `src/data/trees`, read by a new `src/data/trees.ts`. A file that fails to load counts as missing data, so never "clear".
- **3D and camera views:** a green rounded crown on a thin trunk, all from one shared shape, so that thousands are cheap to draw. Fewer
  corners far away. The colour varies a little and says nothing about the kind of tree. **(my call)**
- **Solid means down to the ground**, in the shadows as well as in the checks, so the two agree. The trunk is only for looks: no sun comes
  through under a crown. **(my call)**
- **Checks:** trees count within 3 km, like buildings. "Tree" is a new reason beside terrain and building. Within the error of a tree's
  top the answer is "uncertain", as near a roof edge.
- **Standing under a tree:** that one tree is left out, as a building one stands in is now, and a note says so. **(my call)**
- **Trees near the subject** count as obstacles. Buildings within 60 m of it are taken as part of it; trees are not, or a tree in front of a
  house would be missed. Only a tree at the subject's very point is the subject. **(my call)**
- **Map:** small pale green circles from zoom 15, darker for taller trees, under paths and buildings. **(my call)**
- **Words:** the note "Trees are not modelled" says instead where they are, when they were scanned, and that they count as solid all year.
- `DESIGN.md` forbids invented trees. Measured ones are allowed, as measured roofs are; the rule is changed to say so.
- **Credit:** GURS, CC BY 4.0.

## How we know it works

- On the three squares above, the shade is right on at least 90% of open ground each. If Rožnik stays under that, the owner is told the
  figure, and the limit is not moved quietly.
- Made-up scans give the right trees: one alone, two that touch, one beside a wall, one on the edge of two squares.
- A shadow in the 3D view and the check for the same spot and time agree.
- Time to load, to check, and to draw a frame in the centre and beside Rožnik, before and after. Slower must not mean jerky time scrubbing.

## Afterwards: the whole country

To be decided when Ljubljana can be looked at. The coarse part of the scan files is enough, about 1.3 TB of 8.4. In two city squares and four
small forest patches it showed at least 96% of the tree cells of 2 m, with heights typically within 0.4 m. Finding single trees in it has not
been tried. The files would come to some hundreds of MB, by a rough guess from three squares, so they need a place other than Sightline's repository.

## Order

The files first, then the checks, then the views and the map. Each can be looked at by itself.

# Trees Implementation Plan

> Done, and since replaced by the [design for the whole country](2026-12-29-trees-national-design.md).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task by task.

**Goal:** Separate, solid, measured trees in Ljubljana: made here, and drawn and checked in Sightline.

**Architecture:** `roofs/trees.py` turns full scan files into one small file of trees per map tile. Sightline reads them into
`Surroundings.trees`, which the skyline and the sunlight check use, and draws the same trees in 3D and on the map.

**Tech Stack:** Python with numpy, scipy, laspy; TypeScript, three.js, MapLibre, Vitest.

**Spec:** [2026-12-28-trees-design.md](2026-12-28-trees-design.md)

**Where:** this project's worktree (branch `trees`), and `~/.t3/worktrees/Sideline/trees` (branch `trees`, from `origin/main`).

## Global Constraints

- A tree is solid down to the ground, all year. Heights come from the scan. Trees from 3 m to 50 m.
- The 39 map tiles of zoom 14 that have measured roofs, and no others. Outside them nothing changes.
- The scans in `ljubljana-driver/data/lidar` are only read.
- A tree file that does not load never gives "clear".
- Trees count within 3 km. "Uncertain" within a tree's error, never less than 2 m in height and 1 m sideways.
- Shade is right on at least 90% of open ground in 460_101, 461_101 and 465_100. A miss is reported, and the limit stays.
- Credit: GURS, CC BY 4.0.

## The file

`<x>-<y>.bin`, gzip. A version byte (1), the number of trees, then one column after another, all as varints: x and y in 1/16384 of the tile,
the ground above the sea, height, crown radius, height of the crown's start above the ground, error up and down (one number). Metres are in
tenths. x, y and ground are differences from the tree before, zigzag; trees are sorted so that neighbours follow each other.

## The shape

Height at distance `r` from the middle, up to the radius `R`: `mid + (top - mid) * sqrt(1 - (r/R)^2)`, `mid` halfway between the crown's start
and the top. Everything under it down to the ground is solid. Every check, shadow and drawing uses this one shape.

## Review Focus

- Standing or aiming under a crown: that tree is left out and a note says so (Task 3, 4).
- A tree in the yard behind a front wall must not hide that wall (Task 3).
- A wooded hill as subject: its treetops are what the sun lights, not the ground under them (Task 3).
- A tree on the seam of two squares or tiles: there once (Task 1, 2).
- A tap on a tree in 3D: hits the tree, and stays quick with 200,000 trees (Task 5).

## Tasks

### Task 1: Trees from a scan

**Files:** Create `roofs/trees.py`, `tests/test_trees.py`; modify `roofs/__main__.py`

**Produces:** `heights_of(folder: Path, square: str) -> tuple[ground, tall, built, start]`, grids of 1 m cells with a margin of 20 m, row 0 south;
`find(ground, tall, built, low) -> Trees` with arrays `x, y, ground, height, radius, start, error`, in cells;
`encode(tile, rows) -> bytes`; `trees(source: Path, out: Path, tiles: Path, jobs: int)`; command
`roofs trees <folder of scans> <folder for the files> --like <folder whose file names say which tiles>`.

- [ ] Tests: one tree alone gives one tree of its height within 0.5 m and radius within 1 m; two that touch give two; one beside a wall keeps its
      height; a tree on the seam of two squares is found once; nothing under 3 m; encoded rows come back the same.
- [ ] Implement, run `uv run pytest`.
- [ ] Measure shade on the three squares and on others not used for tuning; adjust the finding of trees; write the figures in the design.
- [ ] Make the 39 files.

### Task 2: Reading them in Sightline

**Files:** Create `src/data/trees.ts`, `src/data/trees/*.bin`, `test/trees.test.ts`, `test/treefiles.test.ts`; modify `src/data/surroundings.ts`

**Produces:** in `src/core/trees.ts` `interface Tree { lat; lon; ground; top; radius; start; error }`; in `src/data/trees.ts`
`readTrees(bytes, x, y): Tree[]`, `treesIn(x, y): Promise<Tree[]>` (empty where there is no file), `hasTrees(x, y)`; `Surroundings.trees?: Tree[]`.

- [ ] Tests: a made-up file is read; unknown version and cut file throw; every published file has trees of the right place and height; a file that
      fails to load puts `trees` in `problems` and makes that tile unknown.

### Task 3: Checks

**Files:** Create `src/core/trees.ts`; modify `src/core/skyline.ts`, `sunlit.ts`, `face.ts`, `visibility.ts`, `src/ui/logic.ts`

**Produces:** `crestSlope(tree, d, off, eye, grow): number`, the slope to the highest seen part of a tree whose middle is `d` metres ahead and `off`
metres aside, `-Infinity` when missed; `Skyline.tree: Uint8Array`; `Cause` gains `'tree'`; `underTree(trees, p): boolean`.

- [ ] Tests: `crestSlope` equals a brute-force look at the shape; a tree hides the sun low behind it and not high above; near its top "uncertain", cause `tree`;
      a tree one stands under is left out; a tree 30 m before the subject hides it though buildings that near do not; a tree in a yard does not hide the
      wall in front; a spot in a tree's shade is not lit; a wooded hill is lit on its treetops; without trees every result is as before.

### Task 4: Words and the under-a-tree note

**Files:** Modify `src/workers/skyline.ts`, `src/ui/Plan.tsx`, `Stage.tsx`, `test/ui.test.ts`

- [ ] `SkylineResult.underTree`; the note: "You are standing under a tree. It is left out here." The list of what can be missed and the credits speak of trees.

### Task 5: 3D and camera views

**Files:** Create `src/views/treemesh.ts`; modify `src/views/world.ts`, `scene3d.ts`; test `test/treemesh.test.ts`

- [ ] Crowns and trunks as instances in groups of a sixteenth of a tile, detailed near what is looked at. An unseen solid part casts the shadow
      down to the ground. Checked by picture and by frame times, before and after.

### Task 6: Map, and the documents

**Files:** Modify `src/views/map2d.ts`, `DESIGN.md`, `README.md`, `product.md`, `docs/plan.md`; add browser checks in `test/browser/run.mjs`

- [ ] Pale green circles from zoom 15, under paths and buildings. All tests, the build, and all browser checks.

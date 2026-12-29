import gzip
import json

import numpy as np
import pytest
import shapely

from roofs import build, pack, run
from roofs.plan import Building
from roofs.roofer import PATIENCE, RooferError, patience, reconstruct


def buildings(n):
    return [Building(str(i), shapely.box(i * 20, 0, i * 20 + 10, 10), "0_0", None, None) for i in range(n)]


def test_one_bad_outline_does_not_cost_the_others():
    calls = []

    def roofer(group, *_):  # like the real one, gives up on everything because of one
        calls.append(len(group))
        return ({}, "feature not valid") if {"17", "60"} & {b.id for b in group} else ({b.id: {} for b in group}, "")

    made, bad = reconstruct(buildings(100), [], None, None, 1, roofer)
    assert len(made) == 98 and bad == {"17": "feature not valid", "60": "feature not valid"} and len(calls) < 30


def test_an_outline_that_never_ends_costs_little_more_than_its_own_time():
    spent = []

    def roofer(group, *_):
        endless = "17" in {b.id for b in group}
        spent.append(patience(len(group)) if endless else len(group))
        return ({}, "took too long") if endless else ({b.id: {} for b in group}, "")

    made, bad = reconstruct(buildings(1000), [], None, None, 1, roofer)
    assert len(made) == 999 and list(bad) == ["17"]
    # Only alone is it given the full time, so that a slow building is not lost.
    assert PATIENCE < sum(spent) < 3 * PATIENCE


def test_a_fault_of_the_machine_is_not_blamed_on_the_outlines():
    with pytest.raises(RooferError):
        reconstruct(buildings(100), [], None, None, 1, lambda *_: ({}, "out of memory"))


def test_parts_hold_every_chunk_once_and_weigh_about_the_same():
    chunks = {f"E{e}N{n}": {"download_MB": (e * 7 + n * 13) % 900} for e in range(400, 500, 5) for n in range(50, 100, 5)}
    parts = [run.part_of(chunks, i, 3) for i in (1, 2, 3)]
    assert sorted(sum(parts, [])) == sorted(chunks)
    weights = [sum(chunks[c]["download_MB"] for c in p) for p in parts]
    assert max(weights) - min(weights) < 900


@pytest.fixture
def folder(tmp_path, monkeypatch):
    for name in ("WORK", "RESULTS", "FAILED"):
        monkeypatch.setattr(run, name, tmp_path / name.lower())
    monkeypatch.setattr(run, "DATA", tmp_path)
    monkeypatch.setattr(run, "LEAST_ROOM", 0)
    chunks = {f"E{e}N100": {"buildings": 1, "download_MB": 1, "outlines": "x"} for e in range(400, 450, 5)}
    monkeypatch.setattr(run, "plan", lambda: {"chunks": chunks})
    monkeypatch.setattr(run.trees, "chunks", lambda: {"E400N100-trees": {"squares": 2, "download_MB": 1, "scan": "a"}})
    monkeypatch.setattr(run.roofer, "version", lambda: "1")
    return tmp_path


def finished(chunk, about, version, *_):
    (run.RESULTS / chunk).mkdir(parents=True)
    (run.RESULTS / chunk / "chunk.json").write_text(json.dumps({"stamp": build.stamp(chunk, about, version)}))


def test_a_run_goes_on_after_a_failure_and_later_does_only_what_is_left(folder, monkeypatch):
    def sometimes(chunk, *rest):
        if chunk == "E405N100":
            raise OSError("no network")
        finished(chunk, *rest)

    monkeypatch.setattr(run.build, "build", sometimes)
    names = ["E400N100", "E405N100", "E410N100"]
    with pytest.raises(SystemExit):
        run.work_through(run.to_do(names), 1)
    assert run.to_do(names) == ["E405N100"] and "no network" in (run.FAILED / "E405N100.txt").read_text()
    monkeypatch.setattr(run.build, "build", finished)
    run.work_through(run.to_do(names), 1)
    assert run.to_do(names) == [] and not list(run.FAILED.iterdir())


def test_trees_are_work_of_their_own(folder, monkeypatch):
    def planted(name, about, say):
        (run.RESULTS / name).mkdir(parents=True)
        (run.RESULTS / name / "chunk.json").write_text(json.dumps({"stamp": run.trees.stamp(about), "trees": 7, "files": {}}))

    monkeypatch.setattr(run.build, "build", finished)
    monkeypatch.setattr(run.trees, "build", planted)
    assert run.choose([], None, "trees") == ["E400N100-trees"] and len(run.choose([], None)) == 11
    assert sorted(run.choose([], "1/2") + run.choose([], "2/2")) == sorted(run.work())
    named = ["E400N100", "E400N100-trees"]
    assert sorted(run.choose(named, "1/2") + run.choose(named, "2/2")) == named and len(run.choose(named, "1/2")) == 1
    run.work_through(run.to_do(["E400N100"]), 1)
    assert run.to_do(run.choose([], None, "trees")) == ["E400N100-trees"]
    run.work_through(["E400N100-trees"], 1)
    assert run.to_do(["E400N100", "E400N100-trees"], again=True) == []
    run.check(["E400N100-trees"])


def test_a_run_stops_when_everything_fails(folder, monkeypatch):
    tried = []

    def never(chunk, *_):
        tried.append(chunk)
        raise OSError("no network")

    monkeypatch.setattr(run.build, "build", never)
    with pytest.raises(SystemExit, match="in a row"):
        run.work_through(run.to_do(run.choose([], None)), 1)
    assert len(tried) == 3


def test_a_chunk_is_done_by_one_process_only(folder, monkeypatch):
    monkeypatch.setattr(run.build, "build", finished)
    with run.lock("E400N100") as ours:
        assert ours
        run.work_through(["E400N100", "E405N100"], 1)
    assert run.result("E400N100") is None and run.result("E405N100")


def test_a_chunk_of_other_outlines_is_out_of_date_but_kept(folder, monkeypatch):
    monkeypatch.setattr(run.build, "build", finished)
    run.work_through(["E400N100"], 1)
    run.plan()["chunks"]["E400N100"]["outlines"] = "y"
    assert run.to_do(["E400N100"]) == [] and run.to_do(["E400N100"], again=True) == ["E400N100"]


def feature(name, top, **about):
    """A block of 20 by 20 m on 300 m, as Roofer gives it."""
    corners = [[50000, 30000], [70000, 30000], [70000, 50000], [50000, 50000]]
    return {"type": "CityJSONFeature", "id": name, "vertices": [[x, y, 300000] for x, y in corners] + [[x, y, round(top * 1000)] for x, y in corners], "CityObjects": {
        name: {"type": "Building", "attributes": {"rf_success": True, "rf_extrusion_mode": "standard", "rf_h_ground": 300.0, "rf_h_roof_max": None} | about,
               "geometry": [{"type": "MultiSurface", "lod": "0", "boundaries": [[[0, 1, 2, 3]]]}]},
        name + "-0": {"type": "BuildingPart", "geometry": [{"type": "Solid", "lod": "2.2", "boundaries": [[[[4, 5, 6, 7]]]],
                                                            "semantics": {"surfaces": [{"type": "RoofSurface"}], "values": [[0]]}}]}}}


def test_every_building_gets_a_status_also_when_roofer_leaves_figures_out(tmp_path):
    grid = np.full((2000, 2000), np.nan, np.float32)
    grid[1900:1940, 100:140] = 312.2
    grid[1910:1914, 110:114] = 320  # a tower
    pack.write_grid(tmp_path / "450_122.npz", grid)
    here, away = shapely.box(450050, 122030, 450070, 122050), shapely.box(450500, 122500, 450520, 122520)
    group = [Building(n, away if n == "gone" else here, "450_122", None, None) for n in ("good", "block", "high", "skipped", "bad", "gone")]
    made = {"good": feature("good", 312), "block": feature("block", 312, rf_extrusion_mode="lod11_fallback"), "high": feature("high", 325),
            "skipped": feature("skipped", 312, rf_extrusion_mode="skip"), "gone": feature("gone", 312, rf_extrusion_mode="skip")}
    (tmp_path / "m.json.gz").write_bytes(gzip.compress(json.dumps({"made": made, "bad": {"bad": "feature not valid"}}).encode()))
    rows, models, packed = build.measure((group, tmp_path / "m.json.gz", tmp_path, np.array([450000.0, 122000, 0]), "CLSS_2024"))
    assert {r["id"]: r["status"] for r in rows} == {"good": "measured", "block": "uncertain", "high": "uncertain", "skipped": "failed", "bad": "failed", "gone": "not on scan"}
    assert rows[0]["height"] == 12 and rows[0]["scan_height"] == pytest.approx(20) and rows[4]["problem"] == "feature not valid"
    assert len(models) == len(packed) == 3


def test_a_model_is_measured_against_the_scan(tmp_path):
    grid = np.full((2000, 2000), np.nan, np.float32)
    grid[1900:1940, 100:140] = 312.2  # 20 by 20 m, from 50 m east and 30 m north of the corner
    pack.write_grid(tmp_path / "450_122.npz", grid)
    ring = np.array([[450050, 122030, 312], [450070, 122030, 312], [450070, 122050, 312], [450050, 122050, 312]], float)
    middle, highest = pack.fit(tmp_path, [ring], [[ring]])
    assert middle == pytest.approx(0.2, abs=0.01) and highest == pytest.approx(312.2)
    assert build.covered(shapely.box(450050, 122030, 450070, 122050), tmp_path) == 1
    assert build.covered(shapely.box(450050, 122030, 450090, 122050), tmp_path) == pytest.approx(0.5, abs=0.03)
    assert build.covered(shapely.box(450500, 122500, 450520, 122520), tmp_path) == 0


def test_time_is_not_counted_twice_when_chunks_are_done_together():
    assert run.time_spent([(100, 200), (150, 260), (120, 130), (400, 410)]) == 170

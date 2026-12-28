import json

import numpy as np
import pytest
import shapely

from roofs import build, pack, run
from roofs.plan import Building
from roofs.roofer import RooferError, reconstruct


def buildings(n):
    return [Building(str(i), shapely.box(i * 20, 0, i * 20 + 10, 10), "0_0", None, None) for i in range(n)]


def test_one_bad_outline_does_not_cost_the_others():
    calls = []

    def roofer(group, *_):  # like the real one, gives up on everything because of one
        calls.append(len(group))
        return ({}, "feature not valid") if {"17", "60"} & {b.id for b in group} else ({b.id: {} for b in group}, "")

    made, bad = reconstruct(buildings(100), [], None, None, 1, roofer)
    assert len(made) == 98 and bad == {"17": "feature not valid", "60": "feature not valid"} and len(calls) < 30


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


def test_a_model_is_measured_against_the_scan(tmp_path):
    grid = np.full((2000, 2000), np.nan, np.float32)
    grid[1900:1940, 100:140] = 312.2  # 20 by 20 m, from 50 m east and 30 m north of the corner
    pack.write_grid(tmp_path / "450_122.npz", grid)
    ring = np.array([[450050, 122030, 312], [450070, 122030, 312], [450070, 122050, 312], [450050, 122050, 312]], float)
    middle, share = pack.fit(tmp_path, [ring], [[ring]])
    assert middle == pytest.approx(0.2, abs=0.01) and share == 1
    assert build.covered(shapely.box(450050, 122030, 450070, 122050), tmp_path) == 1
    assert build.covered(shapely.box(450050, 122030, 450090, 122050), tmp_path) == pytest.approx(0.5, abs=0.03)
    assert build.covered(shapely.box(450500, 122500, 450520, 122520), tmp_path) == 0

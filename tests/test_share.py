import json
import shutil

import pytest

from roofs import build, run, share

PLAN = {"chunks": {f"E{e}N100": {"buildings": 1, "download_MB": 1, "outlines": "x"} for e in (400, 405, 410)}}


def give(folder, chunk, ended=1, body="models"):
    (folder / chunk).mkdir(parents=True, exist_ok=True)
    (folder / chunk / "models").write_text(body)
    (folder / chunk / "chunk.json").write_text(json.dumps({"stamp": build.stamp(chunk, PLAN["chunks"][chunk], "1"), "ended": ended}))


@pytest.fixture
def places(tmp_path, monkeypatch):
    """A machine of its own and a share with a plan."""
    here, there = tmp_path / "here", tmp_path / "there"
    for name in ("WORK", "RESULTS", "FAILED"):
        monkeypatch.setattr(run, name, here / name.lower())
    monkeypatch.setattr(run, "DATA", tmp_path)
    monkeypatch.setattr(run, "LEAST_ROOM", 0)
    monkeypatch.setattr(share, "PLAN", here / "plan")
    monkeypatch.setattr(run.trees, "PLAN", here / "plan")
    monkeypatch.setattr(run, "plan", lambda: PLAN)
    monkeypatch.setattr(run.roofer, "version", lambda: "1")
    (there / "plan/chunks").mkdir(parents=True)
    (there / "plan/plan.json").write_text(json.dumps(PLAN))
    (there / "plan/scan.json").write_text("{}")
    for c in PLAN["chunks"]:
        (there / "plan/chunks" / f"{c}.parquet").write_text(c)
    return here, there


def test_the_plan_comes_from_the_share_with_only_the_chunks_needed(places):
    here, there = places
    share.bring_plan(there)
    share.bring_chunks(there, ["E405N100"])
    assert sorted(f.name for f in (here / "plan").rglob("*") if f.is_file()) == ["E405N100.parquet", "plan.json", "scan.json"]
    share.bring_plan(there)  # the same one again is fine


def test_another_plan_is_not_mixed_with_the_one_here(places):
    here, there = places
    (here / "plan").mkdir(parents=True)
    (here / "plan/plan.json").write_text("{}")
    with pytest.raises(SystemExit, match="another plan"):
        share.bring_plan(there)


def test_a_share_that_is_not_there_is_said_so(places, tmp_path):
    with pytest.raises(SystemExit, match="no plan"):
        share.bring_plan(tmp_path / "nowhere")


def test_a_run_skips_what_is_on_the_share_and_puts_the_rest_there(places, monkeypatch):
    here, there = places
    give(there / "results", "E400N100")
    built = []

    def fake(chunk, *_):
        built.append(chunk)
        if chunk == "E410N100":
            raise OSError("no network")
        give(run.RESULTS, chunk)

    monkeypatch.setattr(run.build, "build", fake)
    todo = run.to_do(list(PLAN["chunks"]), results=there / "results")
    with pytest.raises(SystemExit):
        run.work_through(todo, 1, there)
    assert built == ["E405N100", "E410N100"]
    assert (there / "results/E405N100/models").read_text() == "models" and run.result("E405N100", there / "results")
    assert "no network" in (there / "failed/E410N100.txt").read_text()
    monkeypatch.setattr(run.build, "build", lambda chunk, *_: give(run.RESULTS, chunk))
    run.work_through(run.to_do(list(PLAN["chunks"]), results=there / "results"), 1, there)
    assert run.to_do(list(PLAN["chunks"]), results=there / "results") == [] and not list((there / "failed").iterdir())


def test_a_chunk_that_could_not_be_copied_is_copied_by_the_next_try_without_doing_it_again(places, monkeypatch):
    here, there = places
    monkeypatch.setattr(run.build, "build", lambda chunk, *_: give(run.RESULTS, chunk))
    copy = share.put
    monkeypatch.setattr(share, "put", lambda *_: (_ for _ in ()).throw(OSError("share gone")))
    with pytest.raises(SystemExit):
        run.work_through(["E400N100"], 1, there)
    monkeypatch.setattr(share, "put", copy)
    monkeypatch.setattr(run.build, "build", lambda *_: pytest.fail("done twice"))
    run.work_through(["E400N100"], 1, there)
    assert run.result("E400N100", there / "results")


def test_a_copy_counts_only_when_it_is_whole(places, monkeypatch):
    here, there = places
    give(there / "results", "E400N100", body="old")
    give(run.RESULTS, "E400N100", ended=2, body="new")
    real = shutil.copyfile

    def breaks(a, b):
        real(a, b)
        raise OSError("cut off")

    monkeypatch.setattr(shutil, "copyfile", breaks)
    with pytest.raises(OSError):
        share.put(run.RESULTS / "E400N100", there / "results")
    assert run.result("E400N100", there / "results") is None
    monkeypatch.setattr(shutil, "copyfile", real)
    share.put(run.RESULTS / "E400N100", there / "results")
    assert (there / "results/E400N100/models").read_text() == "new" and run.result("E400N100", there / "results")["ended"] == 2


def test_collecting_takes_what_is_missing_or_newer(places):
    here, there = places
    give(there / "results", "E400N100", ended=5, body="theirs")
    give(there / "results", "E405N100", ended=5, body="theirs")
    give(there / "results", "E410N100", ended=5, body="theirs")
    (there / "results/E410N100/chunk.json").unlink()  # still being written
    give(run.RESULTS, "E405N100", ended=9, body="ours")
    assert run.collect(there / "results") == ["E400N100"]
    assert (run.RESULTS / "E405N100/models").read_text() == "ours" and run.result("E410N100") is None


def test_a_chunk_that_killed_the_machine_is_told_and_comes_last_the_next_time(places, monkeypatch):
    here, there = places

    def killed(chunk, *_):
        raise KeyboardInterrupt  # not an error of the chunk, so nothing is written afterwards

    monkeypatch.setattr(run.build, "build", killed)
    with pytest.raises(KeyboardInterrupt):
        run.work_through(["E400N100", "E405N100"], 1, there)
    assert "not ended" in (there / "failed/E400N100.txt").read_text()
    built = []
    monkeypatch.setattr(run.build, "build", lambda chunk, *_: (built.append(chunk), give(run.RESULTS, chunk)))
    run.work_through(["E400N100", "E405N100"], 1, there)
    assert built == ["E405N100", "E400N100"] and not list((there / "failed").iterdir())

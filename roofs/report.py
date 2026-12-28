"""Numbers from the trial: python -m roofs.report [../ljubljana-driver]. Writes build/report.json and prints tables."""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from .pack import fit, pack, read_models
from .places import TRIAL
from .trial import BUILD

ON_SCAN = 0.5  # an outline with building points on less than half of it is taken not to lie on a building


def attributes(square: str) -> dict:
    lines = (BUILD / "models" / f"{square}.city.jsonl").read_text().splitlines()
    return {k: a for line in lines[1:] for k, o in json.loads(line)["CityObjects"].items() if "rf_success" in (a := o.get("attributes", {}))}


def made_of(square: str) -> dict:
    """The buildings Roofer really modelled. It also calls the ones it skipped a success."""
    return {k: a for k, a in attributes(square).items() if a["rf_success"] and a.get("rf_extrusion_mode") != "skip"}


def fits(models: list[Path], grids: Path) -> dict:
    f = [x for m in models for b in read_models(m) if (x := fit(grids, *b))]
    if not f:
        return {}
    middle, share = np.array(f).T
    return {"fit_measured": len(f), "fit_50_90_95": pct(middle, 50, 90, 95), "fit_within_half": round(float((middle <= 0.5).mean()), 3),
            "roof_within_half": pct(share, 50, 10)}


def pct(values, *q):
    return [round(float(v), 2) for v in np.percentile(values, q)] if len(values) else None


def place_report(place: str, squares: list[str]) -> dict:
    stats = BUILD / "stats"
    fetched = [json.loads(p.read_text()) for s in squares if (p := stats / f"{s}.fetch.json").exists()]
    missing = [f["square"] for f in fetched if f.get("missing")]
    fetched = [f for f in fetched if not f.get("missing")]
    done = [json.loads(p.read_text()) for s in squares if (p := stats / f"{s}.roofs.json").exists()]
    rows = [r for d in done for r in d["buildings"]]
    made = {k: a for d in done for k, a in made_of(d["square"]).items()}
    out = {"place": place, "squares": len(squares), "not_in_copy": missing, "buildings": len(rows),
           "fetched_MB": round(sum(f["fetched_bytes"] for f in fetched) / 1e6), "files_MB": round(sum(f["file_bytes"] for f in fetched) / 1e6),
           "roofer_s": round(sum(d["seconds"] for d in done))}
    on = [r for r in rows if r["covered"] >= ON_SCAN]
    good = [r for r in on if r["id"] in made]
    rms = [made[r["id"]]["rf_rmse_lod22"] for r in good if made[r["id"]].get("rf_rmse_lod22") is not None]
    out |= {"on_scan": len(on), "with_model": len(good), "model_off_scan": sum(r["id"] in made for r in rows if r["covered"] < ON_SCAN),
            "modes": dict(Counter(a.get("rf_extrusion_mode") for d in done for a in attributes(d["square"]).values())),
            "rms_50_90_95": pct(rms, 50, 90, 95), "rms_within_half": round(float(np.mean(np.array(rms) <= 0.5)), 3) if rms else None, "rms_known": len(rms),
            "covered_half_to_80": sum(ON_SCAN <= r["covered"] < 0.8 for r in rows)}
    off = [r["height"] - (made[r["id"]]["rf_h_roof_max"] - made[r["id"]]["rf_h_ground"]) for r in good
           if r["height"] is not None and made[r["id"]].get("rf_h_roof_max") is not None]
    out |= {"record_compared": len(off), "record_within_2": round(float(np.mean(np.abs(off) <= 2)), 3) if off else None,
            "record_over_3_low": round(float(np.mean(np.array(off) < -3)), 3) if off else None, "record_over_3_high": round(float(np.mean(np.array(off) > 3)), 3) if off else None}
    for k in ("sample_points", "sample_outside", "maybe_missing"):
        out[k] = sum(f.get(k, 0) for f in fetched)
    models = [BUILD / "models" / f"{d['square']}.city.jsonl" for d in done]
    if models:
        out |= fits(models, BUILD / "grids")
        out |= pack(models, BUILD / "grids", BUILD / "packed" / place)
        out["cityjson_MB"] = round(sum(m.stat().st_size for m in models) / 1e6, 1)
    return out


def control(driver: Path, square="461_101") -> dict:
    """The models of this trial against those made earlier from the full scan of the same square."""
    old = {}
    for line in (driver / "build/work/roofer" / f"{square}.city.jsonl").read_text().splitlines()[1:]:
        for k, o in json.loads(line)["CityObjects"].items():
            a = o.get("attributes", {})
            if a.get("rf_success") and a.get("rf_extrusion_mode") != "skip" and "~" not in k:
                old[k[9:17]] = a
    rows = json.loads((BUILD / "stats" / f"{square}.roofs.json").read_text())["buildings"]
    new, pairs = made_of(square), []
    for r in rows:
        a, b = new.get(r["id"], {}), old.get(r["record"])
        if a and b:
            pairs.append([a[k] - b[k] for k in ("rf_h_roof_max", "rf_h_roof_50p", "rf_h_ground")] + [a["rf_volume_lod22"] / max(b["rf_volume_lod22"], 1) - 1])
    d = np.abs(np.array(pairs))
    return {"earlier": len(old), "now": len(new), "compared": len(d),
            "within_0.2m": dict(zip(("top", "middle", "ground"), (d[:, :3] <= 0.2).mean(0).round(3).tolist())), "volume_within_5%": round(float((d[:, 3] <= 0.05).mean()), 3),
            "earlier_models": fits([driver / "build/work/roofer" / f"{square}.city.jsonl"], BUILD / "grids")}


if __name__ == "__main__":
    out = [place_report(p, s) for p, s in TRIAL.items()]
    for r in out:
        print(json.dumps(r, ensure_ascii=False))
    if len(sys.argv) > 1:
        out.append({"control": control(Path(sys.argv[1]))})
        print(json.dumps(out[-1]))
    (BUILD / "report.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))

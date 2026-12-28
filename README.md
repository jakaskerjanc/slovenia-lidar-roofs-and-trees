# Slovenia Roofs

Makes 3D models of buildings in Slovenia, with real roof shapes, from the national laser scan. Meant for Sightline first, and for anyone else later.

At the moment this is a trial on 17 km². The plan and its limits are in [docs/2026-12-28-trial-design.md](docs/2026-12-28-trial-design.md). Results: [trial results](docs/2026-12-28-trial-results.md).

    uv sync
    uv run python -m roofs.trial          # fetch scans, build roofs; can stop and go on
    uv run python -m roofs.report         # print the numbers
    uv run pytest

It needs Roofer v1.1.0-beta.2 unpacked in `data/tools/roofer`, and the two EUBUCCO v0.2 files for Slovenia (`SI03`, `SI04`) in `data/outlines`.

Scan: Geodetska uprava Republike Slovenije, CLSS 2023–2025, CC BY 4.0, from Flai's open copy. Outlines in the trial: EUBUCCO v0.2, ODbL. Nothing made with them is published.
